"""Solicitud local de identidad API y activación de la respuesta pública firmada."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from contextlib import closing
import sqlite3
import subprocess
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from cloud_client import IDENTITY_DIRECTORY, CloudError, CloudSettings, certificate_identity


def local_uid(database):
    path = Path(database).resolve()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)) as conn, conn:
        row = conn.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
    if not row or not re.fullmatch('[0-9a-f]{12}', row[0] or '') or row[0] == '000000000000' or row[1]:
        raise ValueError('api_gateway_identity_unavailable')
    return row[0]


def private_directory(directory):
    path = Path(directory)
    source = next((parent for parent in Path(__file__).resolve().parents if parent.name == 'firmware'), Path(__file__).resolve().parent)
    if path.is_symlink() or path.resolve() == source or source in path.resolve().parents:
        raise ValueError('identity_directory_outside_source_required')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        raise ValueError('identity_directory_must_be_private')
    return path


def write_atomic(path, content, mode=0o644):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            os.fchmod(output.fileno(), mode)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def create_request(directory, uid, purpose='gateway_api'):
    if not re.fullmatch('[0-9a-f]{12}', uid) or uid == '000000000000': raise ValueError('device_uid_invalid')
    if purpose not in ('gateway_api', 'gateway_mqtt', 'gateway_probe_mqtt', 'consumer_mqtt'):
        raise ValueError('certificate_purpose_invalid')
    directory = private_directory(directory)
    key_path = directory / 'client.key'
    request_path = directory / 'request.csr'
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, purpose.replace('_', '-') + '-' + uid)])
    if key_path.exists():
        if key_path.is_symlink() or key_path.stat().st_mode & 0o077: raise ValueError('private_key_permissions_invalid')
        key = serialization.load_pem_private_key(key_path.read_bytes(), None)
        if request_path.is_file():
            content = request_path.read_bytes()
            csr = x509.load_pem_x509_csr(content)
            encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            if not csr.is_signature_valid or csr.subject != subject or csr.public_key().public_bytes(encoding,form) != key.public_key().public_bytes(encoding,form):
                raise ValueError('certificate_request_identity_mismatch')
            return dict(device_uid=uid, csr_file=str(request_path), csr_sha256=hashlib.sha256(content).hexdigest())
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        content = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
    content = csr.public_bytes(serialization.Encoding.PEM)
    write_atomic(request_path, content)
    return dict(device_uid=uid, csr_file=str(request_path), csr_sha256=hashlib.sha256(content).hexdigest())


def validate_client_certificate(certificate, key, issuer_root, uid, purpose='gateway_api'):
    certificate, issuer_root = Path(certificate).resolve(), Path(issuer_root).resolve()
    if certificate.stat().st_size > 32768 or issuer_root.stat().st_size > 32768:
        raise ValueError('certificate_file_too_large')
    public = certificate_identity(CloudSettings('https://identity.example.test', str(certificate), str(key)), purpose=purpose)
    if public['device_uid'] != uid: raise ValueError('api_gateway_identity_mismatch')
    result = subprocess.run(['openssl','verify','-purpose','sslclient','-trusted',str(issuer_root),
                             '-untrusted',str(certificate),str(certificate)], capture_output=True, text=True, timeout=10, check=False)
    if result.returncode: raise ValueError('client_certificate_chain_invalid')
    return public


def activate_certificate(directory, uid, certificate, issuer_root, server_ca=None):
    directory = private_directory(directory)
    certificate, issuer_root = Path(certificate).resolve(), Path(issuer_root).resolve()
    public = validate_client_certificate(certificate, directory / 'client.key', issuer_root, uid)
    ca_content = None
    if server_ca is not None:
        path = Path(server_ca)
        if path.stat().st_size > 32768: raise ValueError('server_ca_file_too_large')
        ca_content = path.read_bytes()
        if not x509.load_pem_x509_certificates(ca_content): raise ValueError('server_ca_invalid')
    write_atomic(directory / 'issuer-root.pem', issuer_root.read_bytes())
    if ca_content is not None: write_atomic(directory / 'server-ca.pem', ca_content)
    write_atomic(directory / 'client.pem', certificate.read_bytes())
    return dict(device_uid=uid, fingerprint=public['fingerprint'], expires_at=public['expires_at'],
                certificate_file=str(directory / 'client.pem'))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', default=os.environ.get('MODULINKR_DB'))
    parser.add_argument('--directory', default=str(IDENTITY_DIRECTORY))
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('create-request')
    install = actions.add_parser('activate-certificate')
    install.add_argument('--certificate', required=True)
    install.add_argument('--issuer-root', required=True)
    install.add_argument('--server-ca')
    args = parser.parse_args(argv)
    if not args.database: parser.error('gateway_database_required')
    try:
        uid = local_uid(args.database)
        result = create_request(args.directory, uid) if args.action == 'create-request' else activate_certificate(
            args.directory, uid, args.certificate, args.issuer_root, args.server_ca)
    except (CloudError, ValueError, OSError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        parser.exit(1, 'ERROR: ' + str(error) + '\n')
    print(json.dumps(result))


if __name__ == '__main__': main()
