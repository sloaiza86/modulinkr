"""Prepara el perfil HTTPS del visor en la autoridad privada de la VM."""

import argparse
from contextlib import contextmanager
import copy
import fcntl
import json
import os
from pathlib import Path
import pwd
import secrets
import stat
import subprocess
import tempfile

PROVISIONER = 'viewer_https'
VIEWER_VALIDITY_STEP = '8760h'
VIEWER_POLICY = Path('/etc/modulinkr/viewer-certificate-policy.json')
_PROFILE = '''{
  "subject": %s,
  "sans": {{ toJson .SANs }},
  "keyUsage": ["digitalSignature"],
  "extKeyUsage": ["serverAuth"],
  "basicConstraints": {"isCA": false}
}
'''
_COMMON_NAME = '{"commonName": {{ toJson .Subject.CommonName }}}'
_ORIGINAL_TEMPLATE = _PROFILE % _COMMON_NAME
TEMPLATE = _PROFILE % ('{{ if gt (len .Subject.CommonName) 64 }}{}{{ else }}' + _COMMON_NAME + '{{ end }}')
CLAIMS = {
    'minTLSCertDuration': '1h',
    'maxTLSCertDuration': VIEWER_VALIDITY_STEP,
    'defaultTLSCertDuration': VIEWER_VALIDITY_STEP,
    'disableRenewal': True,
    'allowRenewalAfterExpiry': False,
}


@contextmanager
def _lock(state):
    descriptor = os.open(state / 'config/.viewer-provisioner.lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _atomic(path, data, *, mode, uid, gid):
    descriptor, temporary = tempfile.mkstemp(prefix='.viewer-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            os.fchown(output.fileno(), uid, gid)
            os.fchmod(output.fileno(), mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_state(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('viewer_authority_state_invalid')
    return json.loads(path.read_text())


def _provisioner(state, config, template, password, step):
    with tempfile.TemporaryDirectory(prefix='.viewer-step-', dir=state) as temporary:
        staging = Path(temporary)
        candidate = staging / 'ca.json'
        candidate.write_text(json.dumps(config))
        staged_password = staging / 'password'
        staged_password.write_bytes(password)
        staged_password.chmod(0o600)
        result = subprocess.run([
            step, 'ca', 'provisioner', 'add', PROVISIONER, '--type', 'JWK', '--create',
            '--password-file', str(staged_password), '--ca-config', str(candidate),
        ], env={**os.environ, 'STEPPATH': str(state)}, capture_output=True, timeout=45, check=False)
        if result.returncode:
            raise ValueError('viewer_provisioner_creation_failed')
        prepared = _read_state(candidate)
    entries = prepared.get('authority', {}).get('provisioners', [])
    additions = [entry for entry in entries if entry.get('name') == PROVISIONER]
    if len(additions) != 1 or additions[0].get('type') != 'JWK' or not additions[0].get('encryptedKey') or not additions[0].get('key'):
        raise ValueError('viewer_provisioner_candidate_invalid')
    entry = additions[0]
    entry['claims'] = CLAIMS.copy()
    entry['options'] = {'x509': {'templateFile': str(template)}}
    result = copy.deepcopy(config)
    result['authority']['provisioners'].append(entry)
    return result


def configure(state, public_dir, *, api_uid, api_gid, step='step'):
    state, public_dir = Path(state).resolve(strict=True), Path(public_dir).resolve(strict=True)
    if state == public_dir:
        raise ValueError('viewer_authority_state_invalid')
    config_path = state / 'config/ca.json'
    template = state / 'config/viewer.tpl'
    password_file = public_dir / 'viewer-provisioner-password'
    _read_state(state / 'initialized.json')
    with _lock(state):
        config = _read_state(config_path)
        if config.get('address') != '127.0.0.1:9000':
            raise ValueError('viewer_authority_loopback_required')
        entries = config.get('authority', {}).get('provisioners', [])
        installed = [entry for entry in entries if entry.get('name') == PROVISIONER]
        current = template.read_text() if not template.is_symlink() and template.is_file() else None
        if installed:
            if (len(installed) != 1 or installed[0].get('type') != 'JWK' or
                    installed[0].get('claims') != CLAIMS or
                    installed[0].get('options') != {'x509': {'templateFile': str(template)}} or
                    current not in (TEMPLATE, _ORIGINAL_TEMPLATE) or
                    password_file.is_symlink() or not password_file.is_file() or
                    password_file.stat().st_uid != api_uid or password_file.stat().st_mode & 0o077):
                raise ValueError('viewer_provisioner_existing_invalid')
            if current == _ORIGINAL_TEMPLATE:
                info = template.stat()
                _atomic(template, TEMPLATE.encode(), uid=info.st_uid, gid=info.st_gid, mode=info.st_mode & 0o777)
                return True
            return False
        if not isinstance(entries, list) or not any(entry.get('name') == 'modulinkr' for entry in entries):
            raise ValueError('viewer_authority_client_profile_missing')
        template_present = template.exists() or template.is_symlink()
        password_present = password_file.exists() or password_file.is_symlink()
        if template_present and current not in (TEMPLATE, _ORIGINAL_TEMPLATE):
            raise ValueError('viewer_provisioner_partial_state')
        if password_present:
            info = password_file.lstat()
            if not password_file.is_file() or password_file.is_symlink() or info.st_uid != api_uid or info.st_mode & 0o077 or not 32 <= info.st_size <= 128:
                raise ValueError('viewer_provisioner_partial_state')
            password = password_file.read_bytes()
        else:
            password = secrets.token_urlsafe(48).encode()
        prepared = _provisioner(state, config, template, password, step)
        existing = config_path.stat()
        created = []
        try:
            if current != TEMPLATE:
                _atomic(template, TEMPLATE.encode(), uid=existing.st_uid, gid=existing.st_gid, mode=0o600)
                if not template_present:
                    created.append(template)
            if not password_present:
                _atomic(password_file, password, uid=api_uid, gid=api_gid, mode=0o600)
                created.append(password_file)
            _atomic(config_path, (json.dumps(prepared, indent=2) + '\n').encode(),
                    uid=existing.st_uid, gid=existing.st_gid, mode=existing.st_mode & 0o777)
        except BaseException:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', default='/var/lib/modulinkr-pki')
    parser.add_argument('--public-dir', default='/etc/modulinkr/pki')
    parser.add_argument('--if-configured', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('viewer_provisioner_root_required')
    try:
        if args.if_configured:
            if not VIEWER_POLICY.exists() and not VIEWER_POLICY.is_symlink():
                return
            info = VIEWER_POLICY.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError('viewer_policy_permissions_invalid')
            if json.loads(VIEWER_POLICY.read_text())['mode'] != 'modulinkr_private':
                return
        account = pwd.getpwnam('modulinkr-api')
        changed = configure(args.state, args.public_dir, api_uid=account.pw_uid, api_gid=account.pw_gid)
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f'ERROR: {error}\n')
    print(json.dumps({'changed': changed, 'provisioner': PROVISIONER, 'validity': VIEWER_VALIDITY_STEP}))


if __name__ == '__main__':
    main()
