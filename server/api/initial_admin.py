import json
import os
from pathlib import Path
import pwd
import re
import stat
import tempfile


ROOT = Path('/')
ROOT_UID = 0
CONFIG = Path('/etc/modulinkr/user-management.json')
REALM = Path('/var/lib/modulinkr-keycloak/realm.json')
RECOVERY = Path('/etc/modulinkr-keycloak/recovery.json')
RUNTIME = Path('/run/modulinkr-management/user-management.json')


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            if key != 'initial_admin_id':
                raise ValueError('duplicate_identity_field')
            value = None
        result[key] = value
    return result


def _read(path, owner):
    for directory in path.parents:
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & 0o022:
            raise ValueError('unsafe_identity_directory')
        if directory == ROOT:
            break
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != owner
                or info.st_mode & 0o077 or info.st_size > 1024 * 1024):
            raise ValueError('unsafe_identity_file')
        value = json.loads(stream.read(1024 * 1024 + 1), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError('invalid_identity_file')
    return value


def _administrator(config):
    state = _read(REALM, ROOT_UID)
    recovery = _read(RECOVERY, ROOT_UID)
    installation = _read(REALM.with_name('install.json'), ROOT_UID)
    uid = state.get('admin_user_id')
    host, port = installation.get('hostname'), installation.get('http_port')
    if (type(state.get('schema_version')) is not int or state['schema_version'] != 1
            or state.get('state') != 'ready' or state.get('realm') != 'modulinkr'
            or not re.fullmatch(r'[a-z][a-z0-9._-]{0,63}', state.get('admin_username', ''))
            or state['admin_username'].startswith('service-account-')
            or not re.fullmatch(r'[0-9a-f]{32}', state.get('installation_id', ''))
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', state.get('realm_id', ''))
            or not isinstance(uid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', uid)
            or uid == state['realm_id'] or config.get('initial_admin_id', uid) != uid
            or recovery.get('installation_id') != state['installation_id']
            or recovery.get('realm') != state['realm'] or recovery.get('client_id') != 'modulinkr-recovery'
            or not re.fullmatch(r'[0-9a-f]{64}', recovery.get('secret', ''))
            or installation.get('state') != 'runtime_installed' or not isinstance(host, str) or not host
            or type(port) is not int or not 1024 <= port <= 65535
            or config.get('issuer') != f'https://{host}/realms/modulinkr'
            or config.get('local_url') != f'http://127.0.0.1:{port}'
            or config.get('client_id') != 'modulinkr-management'):
        return None
    return uid


def prepare():
    account = pwd.getpwnam('modulinkr-api')
    RUNTIME.unlink(missing_ok=True)
    try:
        config = _read(CONFIG, account.pw_uid)
    except (OSError, ValueError, TypeError, RecursionError):
        return
    try:
        uid = _administrator(config)
    except (OSError, ValueError, TypeError, RecursionError):
        uid = None
    if uid is None:
        config.pop('initial_admin_id', None)
    else:
        config['initial_admin_id'] = uid
    with tempfile.NamedTemporaryFile(mode='w', dir=RUNTIME.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(config, output)
            output.flush()
            os.fchmod(output.fileno(), 0o600)
            os.fchown(output.fileno(), account.pw_uid, account.pw_gid)
            temporary.replace(RUNTIME)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    prepare()
