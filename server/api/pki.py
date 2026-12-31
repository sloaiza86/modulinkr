"""Preparación inicial de step-ca y respaldo cifrado de la raíz del despliegue."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from .certificate_policy import CLIENT_RENEWAL_DAYS, CLIENT_VALIDITY_DAYS, CLIENT_VALIDITY_STEP
from .consumer_authority import initialize as initialize_consumer_authority

CLIENT_CRL_URL = 'http://127.0.0.1:9001/1.0/crl'

CLIENT_TEMPLATE = '''{
  "subject": {"commonName": {{ toJson .Subject.CommonName }}},
  "sans": [],
  "keyUsage": ["digitalSignature"],
  "extKeyUsage": ["clientAuth"],
  "crlDistributionPoints": ["http://127.0.0.1:9001/1.0/crl"],
  "basicConstraints": {"isCA": false}
}
'''


def configure_client_profile(state):
    state = Path(state).resolve()
    path = state / 'config/ca.json'
    if not (state / 'initialized.json').is_file() or path.is_symlink():
        raise ValueError('authority_state_invalid')
    config = json.loads(path.read_text())
    if config.get('address') != '127.0.0.1:9000':
        raise ValueError('authority_must_be_local')
    claims = config['authority'].setdefault('claims', {})
    claims.update(minTLSCertDuration='1h', maxTLSCertDuration=CLIENT_VALIDITY_STEP,
                  defaultTLSCertDuration=CLIENT_VALIDITY_STEP, allowRenewalAfterExpiry=False)
    config['insecureAddress'] = '127.0.0.1:9001'
    config['crl'] = {'enabled': True, 'generateOnRevoke': True, 'cacheDuration': '24h', 'renewPeriod': '1h',
                     'idpURL': CLIENT_CRL_URL}
    template = state / 'config/client.tpl'
    if template.is_symlink() or not template.is_file():
        raise ValueError('authority_client_template_invalid')
    changed = False
    for target, content in ((template, CLIENT_TEMPLATE.encode()), (path, (json.dumps(config, indent=2) + '\n').encode())):
        if target.read_bytes() == content:
            continue
        descriptor, temporary = tempfile.mkstemp(prefix='.ca-profile-', dir=target.parent)
        try:
            with os.fdopen(descriptor, 'wb') as output:
                os.fchmod(output.fileno(), 0o600)
                os.fchown(output.fileno(), target.stat().st_uid, target.stat().st_gid)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, target)
            changed = True
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
    return changed


def write_new(path, value, mode=0o600):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, 'wb') as output:
        os.fchmod(output.fileno(), mode)
        output.write(value if isinstance(value, bytes) else value.encode())
        output.flush()
        os.fsync(output.fileno())


def initialize_authority(state, public_dir, root_backup, root_password, step='step'):
    state, public_dir = Path(state).resolve(), Path(public_dir).resolve()
    backup = Path(root_backup)
    if backup.is_symlink() or not backup.is_dir() or backup.stat().st_mode & 0o077:
        raise ValueError('root_backup_directory_must_be_private')
    backup = backup.resolve()
    package = Path(__file__).resolve().parent
    repository = package.parents[1] if package.parents[1].name == 'firmware' else package
    for target in (state, public_dir, backup):
        if target == repository or repository in target.parents:
            raise ValueError('operational_secrets_outside_repository_required')
    if state == backup or state in backup.parents or public_dir == backup or public_dir in backup.parents:
        raise ValueError('root_backup_must_be_separate')
    if len(root_password) < 16 or b'\n' in root_password or b'\r' in root_password:
        raise ValueError('root_backup_password_invalid')
    if state.exists() and any(state.iterdir()):
        raise ValueError('authority_state_already_exists')
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    public_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
    for name in ('root_ca_key.pem', 'root_ca.crt', 'intermediate_ca.crt', 'consumer_issuer.crt', 'manifest.json'):
        if (backup / name).exists():
            raise ValueError('root_backup_already_exists')
    password = secrets.token_urlsafe(48).encode()
    provisioner = public_dir / 'provisioner-password'
    password_file = state / 'intermediate-password'
    write_new(password_file, password)
    write_new(provisioner, secrets.token_urlsafe(48))
    result = subprocess.run([
        step, 'ca', 'init', '--deployment-type', 'standalone', '--name', 'ModuLinkr Deployment CA',
        '--dns', 'localhost', '--dns', '127.0.0.1', '--address', '127.0.0.1:9000',
        '--provisioner', 'modulinkr', '--password-file', str(password_file),
        '--provisioner-password-file', str(provisioner), '--with-ca-url', 'https://localhost:9000',
    ], env={**os.environ, 'STEPPATH': str(state)}, capture_output=True, timeout=120, check=False)
    if result.returncode:
        raise ValueError('authority_initialization_failed')
    root_path = state / 'certs/root_ca.crt'
    root = x509.load_pem_x509_certificate(root_path.read_bytes())
    root_key_path = state / 'secrets/root_ca_key'
    root_key = serialization.load_pem_private_key(root_key_path.read_bytes(), password=password)
    encrypted = root_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.BestAvailableEncryption(root_password))
    write_new(backup / 'root_ca_key.pem', encrypted)
    for name in ('root_ca.crt', 'intermediate_ca.crt'):
        write_new(backup / name, (state / 'certs' / name).read_bytes())
    recovered = serialization.load_pem_private_key((backup / 'root_ca_key.pem').read_bytes(), password=root_password)
    encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    if recovered.public_key().public_bytes(encoding, form) != root.public_key().public_bytes(encoding, form):
        raise ValueError('root_backup_verification_failed')
    consumer_directory = public_dir / 'consumer-issuer'
    initialize_consumer_authority(consumer_directory, root, root_key)
    write_new(backup / 'consumer_issuer.crt', (consumer_directory / 'certificate.pem').read_bytes())
    fingerprint = root.fingerprint(hashes.SHA256()).hex()
    write_new(backup / 'manifest.json', json.dumps({'root_fingerprint': fingerprint, 'format': 'encrypted_pkcs8'}, indent=2))
    descriptor = os.open(backup, os.O_RDONLY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)
    write_new(public_dir / 'root_ca.crt', root_path.read_bytes(), 0o644)
    write_new(public_dir / 'client_ca.pem', root_path.read_bytes(), 0o644)
    template = state / 'config/client.tpl'
    write_new(template, CLIENT_TEMPLATE)
    config_path = state / 'config/ca.json'
    config = json.loads(config_path.read_text())
    config['logger'] = {'format': 'json'}
    config['authority']['claims'] = {'minTLSCertDuration': '1h', 'maxTLSCertDuration': CLIENT_VALIDITY_STEP,
                                    'defaultTLSCertDuration': CLIENT_VALIDITY_STEP, 'allowRenewalAfterExpiry': False}
    config['authority']['provisioners'][0]['options'] = {'x509': {'templateFile': str(template)}}
    config_path.write_text(json.dumps(config, indent=2) + '\n')
    config_path.chmod(0o600)
    # El respaldo se comprueba antes de retirar la copia de la raíz creada por step.
    root_key_path.unlink()
    write_new(state / 'initialized.json', json.dumps({'root_fingerprint': fingerprint, 'root_key_present': False}))
    configure_client_profile(state)
    return fingerprint


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', default='/var/lib/modulinkr-pki')
    parser.add_argument('--public-dir', default='/etc/modulinkr/pki')
    parser.add_argument('--root-backup-dir')
    parser.add_argument('--root-backup-passphrase-file')
    parser.add_argument('--configure-client-profile', action='store_true')
    arguments = parser.parse_args(argv)
    if arguments.configure_client_profile:
        try:
            changed = configure_client_profile(arguments.state)
        except (ValueError, KeyError, OSError) as error:
            parser.exit(1, f'ERROR: {error}\n')
        print(json.dumps({'client_validity_days': CLIENT_VALIDITY_DAYS, 'renewal_before_days': CLIENT_RENEWAL_DAYS, 'changed': changed}))
        return
    if not arguments.root_backup_dir:
        parser.error('root_backup_directory_required')
    try:
        if arguments.root_backup_passphrase_file:
            from .configuration import protected_value
            first = protected_value(arguments.root_backup_passphrase_file).encode()
        else:
            first = getpass.getpass('Root backup passphrase: ').encode()
            if first != getpass.getpass('Repeat root backup passphrase: ').encode():
                parser.error('root_backup_passphrases_do_not_match')
        fingerprint = initialize_authority(arguments.state, arguments.public_dir, arguments.root_backup_dir, first)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f'ERROR: {error}\n')
    print(json.dumps({'root_fingerprint': fingerprint, 'root_backup_directory': str(Path(arguments.root_backup_dir).resolve()),
                      'root_key_on_authority': False}))


if __name__ == '__main__': main()
