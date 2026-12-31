"""Prepara y verifica los certificados TLS de la instalación."""

import ipaddress
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit, urlunsplit


MODES = frozenset(('local', 'organization', 'public_acme'))
FIELDS = {'mode', 'host', 'certificate', 'key', 'authority'}
DNS_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
NON_PUBLIC_SUFFIXES = ('.local', '.localhost', '.test', '.invalid', '.example', '.onion')
PEM = re.compile(r'-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+?-----END CERTIFICATE-----')
ACME_CONFIG = Path('/etc/modulinkr/acme/certbot.ini')
EMPTY_CHOICE = dict(mode='local', host='', certificate='', key='', authority='')
MAX_REQUEST_BYTES = 262144


def normalize_host(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 253:
        raise ValueError('setup_certificate_host_invalid')
    try:
        result = ipaddress.ip_address(value)
    except ValueError:
        host = value.lower()
        if any(not DNS_LABEL.fullmatch(label) for label in host.split('.')):
            raise ValueError('setup_certificate_host_invalid') from None
        if re.fullmatch(r'[0-9.]+', host):
            raise ValueError('setup_certificate_host_invalid') from None
        return host
    if result.version == 6 or result.is_unspecified or result.is_multicast or result.is_link_local:
        raise ValueError('setup_certificate_host_invalid')
    return str(result)


def public_name(host):
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if '.' in host and not host.endswith(NON_PUBLIC_SUFFIXES):
            return True
    return False


def choice(value, default_host):
    if (not isinstance(value, dict) or value.keys() != FIELDS or any(not isinstance(item, str) for item in value.values())
            or value['mode'] not in MODES or any(len(value[name]) > 32768 or not value[name].isascii()
                                                for name in ('certificate', 'key', 'authority'))):
        raise ValueError('setup_certificate_invalid')
    host = normalize_host(value['host'] or default_host)
    mode = value['mode']
    if mode == 'public_acme' and not public_name(host):
        raise ValueError('setup_acme_public_name_required')
    if mode == 'organization' and (not value['certificate'] or not value['key']):
        raise ValueError('setup_certificate_files_required')
    if mode != 'organization' and any(value[name] for name in ('certificate', 'key', 'authority')):
        raise ValueError('setup_certificate_invalid')
    return {**value, 'host': host}


def origin_for_host(origin, host):
    parsed = urlsplit(origin)
    return urlunsplit(('https', host + (f':{parsed.port}' if parsed.port is not None else ''), '', '', ''))


def openssl(*args, data=None, reason='setup_certificate_invalid'):
    try:
        return subprocess.run(['openssl', *map(str, args)], input=data, capture_output=True, check=True, timeout=16).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError(reason) from None


def pem_blocks(value):
    blocks = PEM.findall(value)
    if not blocks or PEM.sub('', value).strip():
        raise ValueError('setup_certificate_invalid')
    return [block.encode() + b'\n' for block in blocks]


def check_material(host, certificate, key, authority):
    blocks = pem_blocks(certificate)
    roots = pem_blocks(authority) if authority else []
    with TemporaryDirectory(prefix='modulinkr-tls-verify-') as temporary:
        root = Path(temporary)
        leaf = root / 'leaf.pem'
        leaf.write_bytes(blocks[0])
        public = openssl('x509', '-pubkey', '-noout', '-in', leaf)
        if openssl('pkey', '-passin', 'pass:', '-pubout', data=key.encode()) != public:
            raise ValueError('setup_certificate_key_mismatch')
        name_flag = '-verify_ip' if re.fullmatch(r'[0-9.]+', host) else '-verify_hostname'
        verify = ['verify', '-x509_strict', '-purpose', 'sslserver', name_flag, host]
        if roots:
            trust = root / 'authority.pem'
            trust.write_bytes(b''.join(roots))
            verify += ['-CAfile', trust]
        if len(blocks) > 1:
            chain = root / 'intermediate.pem'
            chain.write_bytes(b''.join(blocks[1:]))
            verify += ['-untrusted', chain]
        openssl(*verify, leaf, reason='setup_certificate_chain_invalid')
    return b''.join(blocks), key.encode(), b''.join(roots)


def local_material(host, extra_hosts=()):
    with TemporaryDirectory(prefix='modulinkr-local-tls-') as temporary:
        root = Path(temporary)
        ca, ca_key, leaf, leaf_key, request, profile = [root / name for name in
            ('ca.pem', 'ca.key', 'leaf.pem', 'leaf.key', 'request.csr', 'certificate.ext')]
        openssl('req', '-x509', '-newkey', 'rsa:3072', '-nodes', '-days', '3650', '-sha256',
                '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign,cRLSign',
                '-addext', 'subjectKeyIdentifier=hash', '-subj', '/O=ModuLinkr/CN=ModuLinkr Local CA',
                '-keyout', ca_key, '-out', ca)
        subject = '/CN=' + host if len(host) <= 64 else '/O=ModuLinkr'
        openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', subject, '-keyout', leaf_key, '-out', request)
        names = dict.fromkeys(normalize_host(item) for item in (host, *extra_hosts))
        name = ','.join(('IP:' if re.fullmatch(r'[0-9.]+', item) else 'DNS:') + item for item in names)
        profile.write_text('subjectAltName=' + name + '\nbasicConstraints=CA:FALSE\n'
                           'keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n'
                           'authorityKeyIdentifier=keyid:always\n')
        openssl('x509', '-req', '-in', request, '-CA', ca, '-CAkey', ca_key, '-CAcreateserial',
                '-days', '397', '-sha256', '-extfile', profile, '-out', leaf)
        return check_material(host, leaf.read_text(), leaf_key.read_text(), ca.read_text())


def acme_material(host, workspace, role, *, config=ACME_CONFIG, renew=False, force=False):
    binary = shutil.which('certbot')
    try:
        info = config.lstat()
        if not binary or not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('setup_acme_provider_unavailable')
    except FileNotFoundError:
        raise ValueError('setup_acme_provider_unavailable') from None
    workspace = Path(workspace)
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = 'modulinkr-' + role
    base = [binary, 'renew' if renew else 'certonly', '--non-interactive', '--config', str(config),
            '--cert-name', name, '--config-dir', str(workspace / 'accounts'), '--work-dir', str(workspace / 'work'),
            '--logs-dir', str(workspace / 'logs'), '--no-directory-hooks']
    if force and renew:
        base += ['--force-renewal']
    if not renew:
        base += ['--agree-tos', '--keep-until-expiring', '--preferred-challenges', 'dns', '-d', host]
    try:
        subprocess.run(base, capture_output=True, check=True, timeout=230)
        live = workspace / 'accounts' / 'live' / name
        return check_material(host, (live / 'fullchain.pem').read_text(), (live / 'privkey.pem').read_text(), '')
    except (OSError, subprocess.SubprocessError):
        raise ValueError('setup_acme_issuance_failed') from None


def material(config, workspace, role, *, extra_hosts=()):
    mode, host = config['mode'], config['host']
    if mode == 'local':
        return local_material(host, extra_hosts)
    if mode == 'organization':
        for alternative in set(extra_hosts) - {host}:
            check_material(alternative, config['certificate'], config['key'], config['authority'])
        return check_material(host, config['certificate'], config['key'], config['authority'])
    return acme_material(host, workspace, role)


def server_material(config, workspace, *, renew=False, force=False):
    certificate, key, authority = (acme_material(config['host'], workspace, 'server', renew=True, force=force)
                                   if renew else material(config, workspace, 'server'))
    if authority:
        return certificate, key, authority
    last = pem_blocks(certificate.decode())[-1]
    issuer_hash = openssl('x509', '-noout', '-issuer_hash', data=last).decode().strip()
    for root in Path(ssl.get_default_verify_paths().capath or '/etc/ssl/certs').glob(issuer_hash + '.[0-9]*'):
        if root.is_file():
            try:
                return check_material(config['host'], certificate.decode(), key.decode(), root.read_text())
            except ValueError:
                continue
    raise ValueError('setup_certificate_chain_invalid')


def due_for_renewal(certificate):
    inspection = subprocess.run(['openssl', 'x509', '-checkend', str(30 * 86400), '-noout', '-in', str(certificate)],
                                capture_output=True, check=False, timeout=10)
    if inspection.returncode and b'Certificate will expire' not in inspection.stdout:
        raise ValueError('setup_certificate_invalid')
    return bool(inspection.returncode)


def viewer_policy(host, uid, config=ACME_CONFIG):
    if not public_name(host):
        raise ValueError('setup_acme_public_name_required')
    try:
        info = config.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not 0 < info.st_size <= 8192:
            raise ValueError('setup_acme_provider_unavailable')
        contents = config.read_bytes()
    except FileNotFoundError:
        raise ValueError('setup_acme_provider_unavailable') from None
    policy = dict(mode='public_acme', deployment_id=uid, dns_names=[host], ip_addresses=[])
    return policy, contents


def trusted_context(authority):
    context = ssl.create_default_context()
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    if authority:
        context.load_verify_locations(cadata=authority)
    return context
