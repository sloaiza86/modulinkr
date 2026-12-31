"""Aprovisiona y prepara el certificado HTTPS del visor desde el Gateway."""
from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import stat
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import httpx

from cloud_client import CloudClient, CloudError, CloudSettings
from cloud_identity import private_directory, write_atomic
from cloud_renewal import renewal_lock


DIRECTORY = Path('/var/lib/modulinkr-web/tls')
LEGACY_DIRECTORY = Path(__file__).resolve().parent / '.tls'
CERTIFICATE = 'web-cert.pem'
PRIVATE_KEY = 'web-key.pem'
ISSUER_ROOT = 'issuer-root.pem'
MAX_PEM_SIZE = 32768
LOCAL_VALIDITY_DAYS = 3650
ISSUER_MODES = ('modulinkr_private', 'organization', 'public_acme')
UNREACHABLE_ERRNOS = frozenset((errno.ECONNREFUSED, errno.ECONNRESET, errno.ENETDOWN, errno.ENETUNREACH,
                               errno.EHOSTUNREACH, errno.ETIMEDOUT))


def _name(value):
    if '%' in value:
        raise ValueError('viewer_certificate_name_invalid')
    try:
        return x509.IPAddress(ipaddress.ip_address(value))
    except ValueError:
        name = value.lower().removesuffix('.')
        if len(name) > 253 or any(not re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                  for label in name.split('.')):
            raise ValueError('viewer_certificate_name_invalid') from None
        return x509.DNSName(name)


def _origin_host(origin):
    parsed = urlsplit(origin)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.path or parsed.query or parsed.fragment or any(ord(character) <= 32 for character in origin)
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)):
        raise ValueError('viewer_https_origin_invalid')
    return str(_name(parsed.hostname).value)


def local_names():
    """El nombre mDNS se obtiene del equipo, nunca de la petición del navegador."""
    host = socket.gethostname().split('.')[0].lower()
    if host == 'localhost' or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', host):
        return ()
    return (host + '.local',)


def certificate_alias(certificate, host, primary):
    """Solo se admite un nombre alternativo explícito para volver al origen configurado."""
    try:
        leaf = _public_chain(_read(certificate))[0]
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return (host in (value.lower() for value in names.get_values_for_type(x509.DNSName))
                and _covers_host(names, primary))
    except (OSError, ValueError, x509.ExtensionNotFound, x509.DuplicateExtension):
        return False


def recovery_names(host):
    """Conserva las direcciones de arranque al incorporar el DNS de una copia."""
    certificate = Path(os.environ['MODULINKR_WEB_CERT'])
    leaf = _public_chain(_read(certificate))[0]
    try:
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension):
        raise ValueError('viewer_certificate_san_required') from None
    if _covers_host(names, host):
        return None
    live = DIRECTORY / 'live'
    if (certificate != live / CERTIFICATE or os.environ.get('MODULINKR_WEB_KEY') != str(live / PRIVATE_KEY)
            or live.is_symlink() or _read(live / 'mode') != b'local'):
        raise ValueError('viewer_certificate_san_mismatch')
    return tuple(str(name.value) for name in names if isinstance(name, (x509.IPAddress, x509.DNSName)))


def _read(path, *, private=False):
    path = Path(path)
    if private and path.is_symlink():
        raise ValueError('viewer_key_permissions_invalid')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_PEM_SIZE:
        raise ValueError('viewer_material_file_invalid')
    if private and info.st_mode & 0o077:
        raise ValueError('viewer_key_permissions_invalid')
    with path.open('rb') as stream:
        data = stream.read(MAX_PEM_SIZE + 1)
    if len(data) > MAX_PEM_SIZE:
        raise ValueError('viewer_material_file_invalid')
    return data


def _public_chain(pem):
    if not isinstance(pem, bytes) or not 0 < len(pem) <= MAX_PEM_SIZE:
        raise ValueError('viewer_public_certificate_invalid')
    items = x509.load_pem_x509_certificates(pem)
    if not items or pem.count(b'-----BEGIN ') != len(items) or pem.count(b'-----END ') != len(items):
        raise ValueError('viewer_public_certificate_invalid')
    return items


def _pem(certificate):
    return certificate.public_bytes(serialization.Encoding.PEM)


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _spki(key):
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _covers_host(names, host):
    expected = _name(host)
    if expected in names:
        return True
    if isinstance(expected, x509.DNSName):
        suffix = expected.value.partition('.')[2]
        allowed = (expected.value, '*.' + suffix) if '.' in suffix else (expected.value,)
        return any(value.lower() in allowed for value in names.get_values_for_type(x509.DNSName))
    return False


def _verify_chain(chain, root, now):
    with tempfile.TemporaryDirectory(prefix='modulinkr-viewer-verify-') as directory:
        path = Path(directory)
        leaf_path = path / 'leaf.pem'
        leaf_path.write_bytes(_pem(chain[0]))
        command = ['openssl', 'verify', '-purpose', 'sslserver', '-attime', str(int(now.timestamp()))]
        if root is not None:
            root_path = path / 'root.pem'
            root_path.write_bytes(_pem(root))
            command.extend(['-trusted', str(root_path)])
        if len(chain) > 1:
            issuer_path = path / 'issuers.pem'
            issuer_path.write_bytes(b''.join(map(_pem, chain[1:])))
            command.extend(['-untrusted', str(issuer_path)])
        if subprocess.run([*command, str(leaf_path)], capture_output=True, timeout=10).returncode:
            raise ValueError('viewer_certificate_chain_invalid')


def validate_material(host, mode, certificate_pem, key_pem, issuer_root=None, *, system_trust=False, now=None):
    now = now or datetime.now(timezone.utc)
    chain = _public_chain(certificate_pem)
    leaf = chain[0]
    key = serialization.load_pem_private_key(key_pem, password=None)
    if _spki(key.public_key()) != _spki(leaf.public_key()):
        raise ValueError('viewer_certificate_key_mismatch')
    if not leaf.not_valid_before_utc <= now < leaf.not_valid_after_utc:
        raise ValueError('viewer_certificate_not_current')
    try:
        usages = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        raise ValueError('viewer_certificate_server_auth_required') from None
    if ExtendedKeyUsageOID.SERVER_AUTH not in usages or ExtendedKeyUsageOID.CLIENT_AUTH in usages:
        raise ValueError('viewer_certificate_server_auth_required')
    try:
        if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError('viewer_certificate_leaf_required')
    except x509.ExtensionNotFound:
        pass
    try:
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        raise ValueError('viewer_certificate_san_required') from None
    management = os.getenv('MODULINKR_MANAGEMENT_IPV4', '')
    required = {host}
    # Una autoridad externa puede emitir para el DNS sin certificar las IP privadas.
    if mode == 'local' or isinstance(_name(host), x509.IPAddress):
        if management:
            required.update(str(ipaddress.IPv4Address(item.strip())) for item in management.split(','))
        setup_origin = os.getenv('MODULINKR_SETUP_ORIGIN')
        if setup_origin:
            required.add(_origin_host(setup_origin))
    if any(not _covers_host(names, item) for item in required):
        raise ValueError('viewer_certificate_san_mismatch')

    if mode == 'local':
        if len(chain) != 1 or issuer_root is not None:
            raise ValueError('viewer_local_leaf_invalid')
        leaf.verify_directly_issued_by(leaf)
    elif mode in ('modulinkr_private', 'organization') and issuer_root is not None:
        roots = _public_chain(issuer_root)
        if len(roots) != 1 or not roots[0].extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError('viewer_issuer_root_invalid')
        roots[0].verify_directly_issued_by(roots[0])
        _verify_chain(chain, roots[0], now)
    elif issuer_root is None and (mode == 'public_acme' or mode == 'organization' and system_trust):
        _verify_chain(chain, None, now)
    else:
        raise ValueError('viewer_issuer_mode_invalid')
    return b''.join(map(_pem, chain))


def _pair(certificate, key):
    if certificate.is_file() and key.is_file():
        return certificate, key
    if any(path.exists() or path.is_symlink() for path in (certificate, key)):
        raise ValueError('viewer_tls_pair_incomplete')
    return None


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publish(directory, files):
    directory.parent.mkdir(mode=0o700, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.viewer-', dir=directory.parent))
    try:
        for name, (data, mode) in files.items():
            write_atomic(temporary / name, data, mode)
        _sync_directory(temporary)
        if directory.exists() or directory.is_symlink():
            raise ValueError('viewer_tls_destination_exists')
        temporary.rename(directory)
        _sync_directory(directory.parent)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def _result(state, mode, certificate, key):
    trust = certificate.parent / ISSUER_ROOT
    return dict(state=state, mode=mode, certificate_file=str(certificate), key_file=str(key),
                issuer_root_file=str(trust) if trust.is_file() else None)


def _install(directory, mode, certificate, key, trust=None, *, staged=False):
    files = {CERTIFICATE: (certificate, 0o644), PRIVATE_KEY: (key, 0o600), 'mode': (mode.encode(), 0o600)}
    if trust is not None:
        files[ISSUER_ROOT] = (trust, 0o644)
    if directory.exists() or directory.is_symlink():
        if (directory.is_symlink() or (directory / ISSUER_ROOT).is_file() != (trust is not None)
                or any(_read(directory / name, private=name == PRIVATE_KEY) != data for name, (data, _) in files.items())):
            raise ValueError('viewer_tls_destination_exists')
    else:
        _publish(directory, files)
    return _result('staged' if staged else 'installed', mode, directory / CERTIFICATE, directory / PRIVATE_KEY)


def _local_pair(directory, host, extra_names):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_data = _key_pem(key)
    attributes = [x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'ModuLinkr')]
    if len(host) <= 64:
        attributes.append(x509.NameAttribute(NameOID.COMMON_NAME, host))
    subject = x509.Name(attributes)
    now = datetime.now(timezone.utc)
    begin = now - timedelta(minutes=5)
    names = tuple(dict.fromkeys(_name(name) for name in (host, *extra_names)))
    leaf = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(begin)
            .not_valid_after(begin + timedelta(days=LOCAL_VALIDITY_DAYS))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return _install(directory / 'live', 'local', validate_material(host, 'local', _pem(leaf), key_data, now=now), key_data)


def _request_subject(host):
    # El nombre completo se conserva en el SAN aunque exceda el límite de 64 caracteres del CN.
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)] if len(host) <= 64 else [])


def request_matches(csr, host):
    subject = _request_subject(host)
    if not csr.is_signature_valid or csr.subject != subject or len(csr.extensions) != 1:
        return False
    names = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    return (bool(subject) or names.critical) and names.value == x509.SubjectAlternativeName([_name(host)])


def _request(directory, request_id, host, key_path):
    if not re.fullmatch('[0-9a-f]{32}', request_id):
        raise ValueError('viewer_request_id_invalid')
    resource = directory / 'requests' / request_id
    supplied = _read(key_path, private=True) if key_path else None
    subject = _request_subject(host)
    sans = x509.SubjectAlternativeName([_name(host)])
    if resource.exists() or resource.is_symlink():
        if resource.is_symlink() or _read(resource / 'host').decode() != host:
            raise ValueError('viewer_request_identity_changed')
        key_data = _read(resource / PRIVATE_KEY, private=True)
        csr_data = _read(resource / 'request.csr')
        private_key = serialization.load_pem_private_key(key_data, password=None)
        csr = x509.load_pem_x509_csr(csr_data)
        if (not request_matches(csr, host) or _spki(csr.public_key()) != _spki(private_key.public_key())
                or (supplied is not None and supplied != key_data)):
            raise ValueError('viewer_request_identity_changed')
        return key_data, csr_data
    private_key = (serialization.load_pem_private_key(supplied, password=None) if supplied is not None
                   else rsa.generate_private_key(public_exponent=65537, key_size=2048))
    key_data = supplied if supplied is not None else _key_pem(private_key)
    csr = (x509.CertificateSigningRequestBuilder().subject_name(subject)
           .add_extension(sans, critical=not subject).sign(private_key, hashes.SHA256()))
    csr_data = _pem(csr)
    _publish(resource, {PRIVATE_KEY: (key_data, 0o600), 'request.csr': (csr_data, 0o644), 'host': (host.encode(), 0o600)})
    return key_data, csr_data


def _from_vm(client, directory, request_id, host, key_path, issuer_root, system_trust, expected_mode=None):
    key, csr = _request(directory, request_id, host, key_path)
    body = {'request_id': request_id, 'csr': csr.decode()}
    deadline = time.monotonic() + 120
    pending = False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('viewer_issuance_pending')
        try:
            reply = client.request('POST', 'certificates/viewer/requests', body=body, timeout=min(20, remaining))
        except CloudError as error:
            if pending and _network_unreachable(error):
                raise ValueError('viewer_issuance_pending') from None
            raise
        if not isinstance(reply, dict) or reply.get('state') != 'pending':
            break
        if reply.get('mode') != 'public_acme' or reply.get('request_id') != request_id:
            raise ValueError('viewer_issuance_response_invalid')
        if expected_mode is not None and reply['mode'] != expected_mode:
            raise ValueError('viewer_certificate_mode_changed')
        pending = True
        time.sleep(min(3, max(0, deadline - time.monotonic())))
    if (not isinstance(reply, dict) or reply.get('state') != 'issued' or reply.get('mode') not in ISSUER_MODES
            or reply.get('request_id', request_id) != request_id or (pending and reply.get('mode') != 'public_acme')
            or not isinstance(reply.get('certificate'), str) or 'issuer_root' not in reply):
        raise ValueError('viewer_issuance_response_invalid')
    mode = reply['mode']
    if expected_mode is not None and mode != expected_mode:
        raise ValueError('viewer_certificate_mode_changed')
    trust = None
    if mode == 'public_acme':
        if reply['issuer_root'] is not None:
            raise ValueError('viewer_issuer_root_mismatch')
    elif mode != 'organization' or not system_trust:
        if not issuer_root or not isinstance(reply['issuer_root'], str):
            raise ValueError('viewer_issuer_root_unavailable')
        roots = _public_chain(_read(issuer_root))
        returned = _public_chain(reply['issuer_root'].encode())
        if len(roots) != 1 or len(returned) != 1 or roots[0].fingerprint(hashes.SHA256()) != returned[0].fingerprint(hashes.SHA256()):
            raise ValueError('viewer_issuer_root_mismatch')
        trust = _pem(roots[0])
    chain = validate_material(host, mode, reply['certificate'].encode(), key, trust, system_trust=system_trust)
    return mode, chain, key, trust


def _network_unreachable(error):
    cause = error.__context__
    unreachable = False
    while cause is not None:
        if isinstance(cause, (ssl.SSLError, ValueError)):
            return False
        if (isinstance(cause, (httpx.TimeoutException, socket.gaierror))
                or isinstance(cause, OSError) and cause.errno in UNREACHABLE_ERRNOS):
            unreachable = True
        cause = cause.__cause__ or cause.__context__
    return error.code == 'api_unavailable' and unreachable


def provision(args, configuration, *, client_factory=CloudClient):
    directory = private_directory(args.directory)
    with renewal_lock(directory) as acquired:
        if not acquired:
            raise ValueError('viewer_identity_busy')
        legacy = _pair(Path(args.active_certificate), Path(args.active_key))
        stored = _pair(directory / 'live' / CERTIFICATE, directory / 'live' / PRIVATE_KEY)
        active = legacy or stored
        if args.action in ('bootstrap', 'bootstrap-local') and active:
            return _result('preserved', None, *active)

        origin = args.origin
        if args.identity_config:
            with Path(args.identity_config).open('r') as source:
                configured = json.load(source)['public_origin']
            if origin is not None and origin.lower().removesuffix(':443') != configured.lower().removesuffix(':443'):
                raise ValueError('viewer_https_origin_changed')
            origin = configured
        host = _origin_host(origin or '')
        if args.action == 'bootstrap-local' or args.action == 'bootstrap' and not configuration.url:
            return _local_pair(directory, host, (*args.san, *local_names()))

        if args.action == 'provision':
            mode, key = args.mode, _read(args.key, private=True)
            trust = _read(args.issuer_root) if args.issuer_root else None
            certificate = validate_material(host, mode, _read(args.certificate), key, trust, system_trust=args.system_trust)
            if trust is not None:
                trust = _pem(_public_chain(trust)[0])
        else:
            try:
                client = client_factory(configuration)
                try:
                    request_id = args.request_id
                    if args.action == 'bootstrap':
                        request_file = directory / 'bootstrap-id'
                        if not request_file.is_file():
                            write_atomic(request_file, uuid4().hex.encode(), 0o600)
                        request_id = _read(request_file).decode()
                    default_root = Path(configuration.certificate).parent / ISSUER_ROOT
                    mode, certificate, key, trust = _from_vm(client, directory, request_id, host, args.key,
                                                              args.issuer_root or default_root, args.system_trust,
                                                              getattr(args, 'expected_mode', None))
                finally:
                    client.close()
            except CloudError as error:
                if args.action == 'bootstrap' and (error.code == 'api_client_identity_missing' or _network_unreachable(error)):
                    return _local_pair(directory, host, (*args.san, *local_names()))
                raise

        if args.action == 'bootstrap' or args.bootstrap and not active:
            return _install(directory / 'live', mode, certificate, key, trust)
        return _install(directory / 'staged' / args.request_id, mode, certificate, key, trust, staged=True)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, default=DIRECTORY)
    parser.add_argument('--origin')
    parser.add_argument('--identity-config', default=os.environ.get('MODULINKR_IDENTITY_CONFIG'))
    parser.add_argument('--api-url')
    parser.add_argument('--active-certificate', default=os.environ.get('MODULINKR_WEB_CERT') or None)
    parser.add_argument('--active-key', default=os.environ.get('MODULINKR_WEB_KEY') or None)
    actions = parser.add_subparsers(dest='action', required=True)
    bootstrap = actions.add_parser('bootstrap')
    local = actions.add_parser('bootstrap-local')
    for action in (bootstrap, local):
        action.add_argument('--san', action='append', default=[])
        action.set_defaults(key=None, request_id=None, bootstrap=False)
    request = actions.add_parser('request-vm')
    request.add_argument('--key')
    supplied = actions.add_parser('provision')
    supplied.add_argument('--mode', choices=ISSUER_MODES, required=True)
    supplied.add_argument('--certificate', required=True)
    supplied.add_argument('--key', required=True)
    for action in (request, supplied):
        action.add_argument('--request-id', required=True, type=lambda value: value if re.fullmatch('[0-9a-f]{32}', value) else parser.error('viewer_request_id_invalid'))
        action.add_argument('--bootstrap', action='store_true')
    for action in (bootstrap, request, supplied):
        trust = action.add_mutually_exclusive_group()
        trust.add_argument('--issuer-root')
        trust.add_argument('--system-trust', action='store_true')
    args = parser.parse_args(argv)
    if bool(args.active_certificate) != bool(args.active_key):
        parser.exit(1, 'ERROR: viewer_tls_pair_incomplete\n')
    if not args.active_certificate:
        args.active_certificate, args.active_key = LEGACY_DIRECTORY / CERTIFICATE, LEGACY_DIRECTORY / PRIVATE_KEY
    configuration = CloudSettings.from_environment()
    if args.api_url is not None:
        configuration = replace(configuration, url=args.api_url)
    default_ca = Path(configuration.certificate).parent / 'server-ca.pem'
    if not configuration.ca_file and default_ca.is_file():
        configuration = replace(configuration, ca_file=str(default_ca))
    try:
        result = provision(args, configuration)
    except CloudError as error:
        parser.exit(1, f'ERROR: {error.code}\n')
    except ValueError as error:
        code = str(error)
        parser.exit(1, 'ERROR: ' + (code if re.fullmatch('viewer_[a-z_]+', code) else 'viewer_material_invalid') + '\n')
    except (OSError, TypeError, KeyError, InvalidSignature, x509.ExtensionNotFound, subprocess.TimeoutExpired):
        parser.exit(1, 'ERROR: viewer_material_unavailable\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
