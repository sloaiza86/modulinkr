"""Publica copias públicas de hojas TLS configuradas sin cambiar los servicios."""
from __future__ import annotations

import argparse
import hashlib
from contextlib import closing
import fcntl
import grp
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

from cryptography.hazmat.primitives import hashes, serialization

from .certificate_inventory import AUTO_INVENTORY_FILE, MANUAL_INVENTORY_FILE, MODES, parse_leaf, read_public_chain, signed_by
from .identities import valid_uid
from .mqtt_policy import atomic_public

NGINX_CONFIGURATION = '/etc/nginx/conf.d/modulinkr-api.conf'
KEYCLOAK_CONFIGURATION = '/etc/nginx/conf.d/modulinkr-keycloak.conf'
BOOTSTRAP_TLS = Path('/etc/modulinkr-bootstrap/tls.pem')
MQTT_CONFIGURATION = '/etc/mosquitto/conf.d/modulinkr.conf'
CONSUMER_CERTIFICATE = '/etc/modulinkr/mqtt-consumer/client.pem'
REGISTRY = '/var/lib/modulinkr-api/identities.sqlite'
MAX_CONFIGURATION_BYTES = 65536
TLS_PATH = re.compile(r'/[A-Za-z0-9_./-]+')
TLS_DIRECTIVE = re.compile(r'ssl_certificate\s+([^;\s]+)\s*;(?:\s*#.*)?')


def protected_path(path, owner, boundary):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError()
    resolved = path.resolve(strict=True)
    for candidate in {path, resolved}:
        if not candidate.is_relative_to(boundary):
            raise ValueError()
        while candidate != boundary:
            info = candidate.lstat()
            if info.st_uid != owner or (not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022):
                raise ValueError()
            candidate = candidate.parent
    info = boundary.stat()
    if info.st_uid != owner or info.st_mode & 0o022:
        raise ValueError()
    return resolved


def configuration_lines(filename, owner, boundary):
    try:
        path = protected_path(filename, owner, boundary)
    except FileNotFoundError:
        return []
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError()
    with path.open('rb') as file:
        contents = file.read(MAX_CONFIGURATION_BYTES + 1)
    if len(contents) > MAX_CONFIGURATION_BYTES:
        raise ValueError()
    return contents.decode().splitlines()


def nginx_leaf(filename, owner, boundary):
    candidates = []
    for line in configuration_lines(filename, owner, boundary):
        text = line.strip()
        if not re.match(r'ssl_certificate\s', text):
            continue
        directive = TLS_DIRECTIVE.fullmatch(text)
        if directive is None or not TLS_PATH.fullmatch(directive[1]):
            raise ValueError()
        candidates.append(directive[1])
    if len(candidates) > 1:
        raise ValueError()
    return candidates[0] if candidates else None


def mqtt_leaves(filename, owner, boundary):
    listener = None
    sources = {}
    for line in configuration_lines(filename, owner, boundary):
        fields = line.split('#', 1)[0].split()
        if not fields:
            continue
        if fields[0] == 'listener':
            if len(fields) not in (2, 3) or not fields[1].isascii() or not fields[1].isdecimal():
                raise ValueError()
            listener = ('mqtt_local_server' if fields in (['listener', '8884', '127.0.0.1'],
                                                         ['listener', '8884', '::1']) else 'mqtt_server')
        elif fields[0] == 'certfile':
            if listener is None or listener in sources or len(fields) != 2 or not TLS_PATH.fullmatch(fields[1]):
                raise ValueError()
            sources[listener] = fields[1]
    return sources


def current_deployment(registry, now):
    path = Path(registry)
    if path.is_symlink() or not path.is_file():
        raise ValueError()
    deployments = set()
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)) as connection:
        rows = connection.execute('''SELECT device_uid,deployment_id,certificate FROM certificates
            WHERE purpose='gateway_api' AND revoked_at IS NULL AND expires_at>?''', (now,))
        for uid, deployment, certificate in rows:
            if not valid_uid(uid) or not valid_uid(deployment):
                raise ValueError()
            leaf = parse_leaf(certificate)
            if leaf.not_valid_before_utc.timestamp() <= now < leaf.not_valid_after_utc.timestamp():
                deployments.add(deployment)
    if len(deployments) != 1:
        raise ValueError()
    return deployments.pop()


def prepare_directory(path, owner, group, boundary):
    protected_path(path.parent, owner, boundary)
    try:
        path.mkdir(mode=0o750)
    except FileExistsError:
        pass
    else:
        os.chown(path, owner, group)
        path.chmod(0o750)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (owner, group, 0o750):
        raise ValueError()


def write_public(path, contents, owner, group):
    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode) or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (owner, group, 0o640):
            raise ValueError()
        if info.st_size == len(contents) and path.read_bytes() == contents:
            return
    atomic_public(path, contents, mode=0o640, group=group)


def publish(*, registry, nginx_configuration, mqtt_configuration, consumer_certificate,
            manual_file, manifest, owner, group, api_mode=None, mqtt_mode=None, boundary=Path('/'), keycloak_configuration=None):
    manual = Path(manual_file)
    manifest = Path(manifest)
    if manual != manifest and (manual.exists() or manual.is_symlink()):
        return dict(state='manual')
    deployment = current_deployment(registry, time.time())
    sources = mqtt_leaves(mqtt_configuration, owner, boundary)
    sources.update(api_server=nginx_leaf(nginx_configuration, owner, boundary),
                   consumer_mqtt=consumer_certificate)
    if keycloak_configuration is not None:
        sources['keycloak_server'] = nginx_leaf(keycloak_configuration, owner, boundary)
    explicit_modes = {'api_server': api_mode, 'mqtt_server': mqtt_mode,
                      'mqtt_local_server': 'local', 'consumer_mqtt': 'modulinkr_private', 'keycloak_server': None}
    records = {}
    public_files = {}
    for kind, filename in sources.items():
        if filename is None:
            continue
        try:
            chain = read_public_chain(protected_path(filename, owner, boundary))
            leaf = chain[0]
        except FileNotFoundError:
            continue
        fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
        path = manifest.parent / (kind + '-' + fingerprint + '.pem')
        mode = explicit_modes[kind]
        filename = Path(filename)
        if mode is None and (filename.is_relative_to('/etc/letsencrypt/live')
                             or filename.name == 'fullchain.pem' and '/acme/live/' in str(filename)
                             or filename == BOOTSTRAP_TLS and (filename.parent / 'renewal-host').is_file()):
            mode = 'public_acme'
        record = dict(certificate=str(path), mode=mode)
        records[kind] = record
        public_files[path] = leaf.public_bytes(serialization.Encoding.PEM)
        if filename == BOOTSTRAP_TLS and mode != 'public_acme':
            try:
                authority = read_public_chain(protected_path(filename.with_name('tls-ca.pem'), owner, boundary))
                if signed_by(chain[-1], authority[0]):
                    chain.append(authority[0])
            except FileNotFoundError:
                pass
        if len(chain) > 1:
            public_chain = b''.join(certificate.public_bytes(serialization.Encoding.PEM) for certificate in chain)
            chain_path = manifest.parent / (kind + '-chain-' + hashlib.sha256(public_chain).hexdigest() + '.pem')
            record['chain'] = str(chain_path)
            public_files[chain_path] = public_chain
    prepare_directory(manifest.parent, owner, group, boundary)
    lock = os.open(manifest.parent / '.publish.lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path, contents in public_files.items():
            write_public(path, contents, owner, group)
        result = dict(deployment_id=deployment, sources=records)
        contents = (json.dumps(result, sort_keys=True) + '\n').encode()
        write_public(manifest, contents, owner, group)
        directory = os.open(manifest.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.close(lock)
    supported = {'api_server', 'mqtt_server', 'mqtt_local_server', 'consumer_mqtt'}
    if keycloak_configuration is not None:
        supported.add('keycloak_server')
    return dict(state='published', deployment_id=deployment, sources=sorted(records),
                unavailable=sorted(supported - records.keys()))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--registry', default=os.environ.get('MODULINKR_API_REGISTRY', REGISTRY))
    parser.add_argument('--manual-file', default=os.environ.get('MODULINKR_CERTIFICATE_INVENTORY', MANUAL_INVENTORY_FILE))
    parser.add_argument('--manifest', default=AUTO_INVENTORY_FILE)
    parser.add_argument('--api-mode', choices=sorted(MODES))
    parser.add_argument('--mqtt-mode', choices=sorted(MODES))
    arguments = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error('root_required')
    try:
        result = publish(registry=arguments.registry, nginx_configuration=NGINX_CONFIGURATION,
                         mqtt_configuration=MQTT_CONFIGURATION, consumer_certificate=CONSUMER_CERTIFICATE,
                         manual_file=arguments.manual_file, manifest=arguments.manifest, owner=0,
                         group=grp.getgrnam('modulinkr-api').gr_gid,
                         api_mode=arguments.api_mode, mqtt_mode=arguments.mqtt_mode,
                         keycloak_configuration=KEYCLOAK_CONFIGURATION)
    except (OSError, KeyError, ValueError, sqlite3.Error):
        parser.exit(1, 'ERROR: certificate_inventory_publication_unavailable\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
