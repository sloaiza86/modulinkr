"""Acceso SSH administrativo temporal para copias y restauraciones."""

from threading import Lock
from secrets import compare_digest, token_hex

from backup_jobs import new_job_access
from server_backup_transport import detect_backup_mode
from setup_ssh import FINGERPRINT, InstallAccess, discover_host, host_address
from setup_state import SetupError


class BackupAccess:
    def __init__(self):
        self._temporary = InstallAccess()
        self._checked = None
        self._hosts = {}
        self._lock = Lock()

    def public_key(self, owner):
        return self._temporary.public_key(owner)

    def host(self, owner, address):
        host = host_address(address)
        with self._lock:
            known = self._hosts.get(owner, {}).get(host)
        return discover_host(host, known)

    def check_source(self, owner, values):
        return self._check(owner, dict(values, mode='detect'), source=True)

    def check(self, owner, values):
        return self._check(owner, values, source=False)

    def _check(self, owner, values, *, source):
        fields = ('address', 'ssh_user', 'ssh_fingerprint', 'sudo_password', 'mode')
        if (any(not isinstance(values.get(name), str) for name in fields)
                or (not source and values['mode'] not in ('native', 'compose'))
                or not FINGERPRINT.fullmatch(values['ssh_fingerprint'])):
            raise SetupError('setup_request_invalid')
        address = host_address(values['address'])
        kind = 'detect' if source else {'native': 'native', 'compose': 'container'}[values['mode']]
        payload = dict(address=address, sshUser=values['ssh_user'], sshFingerprint=values['ssh_fingerprint'],
                       sudoPassword=values['sudo_password'], mode=kind)
        with self._lock:
            self._temporary.destination(owner, payload, values['ssh_fingerprint'])
            self._checked = None
            mode = values['mode']
            if source:
                remote = self._temporary.checked_remote(owner, payload)
                try:
                    mode = detect_backup_mode(remote)
                except Exception:
                    self._temporary.release(owner, remote)
                    raise
            identifier = token_hex(16)
            job_access = None if source else new_job_access()
            connection_fields = {name: item for name, item in payload.items() if name != 'sudoPassword'}
            self._checked = (owner, identifier, connection_fields, mode, job_access)
            self._hosts = {owner: {address: values['ssh_fingerprint']}}
        if source:
            return {'verified': True, 'access_id': identifier, 'mode': mode}
        return {'verified': True, 'access_id': identifier, 'restore_status': job_access.copy()}

    def take(self, owner, identifier):
        connection, mode, _ = self._take(owner, identifier, restore=False)
        return connection, mode

    def take_for_restore(self, owner, identifier):
        return self._take(owner, identifier, restore=True)

    def _take(self, owner, identifier, *, restore):
        with self._lock:
            if (not self._checked or self._checked[0] != owner or not isinstance(identifier, str)
                    or not compare_digest(identifier, self._checked[1])):
                raise SetupError('setup_ssh_check_required')
            _, _, payload, mode, job_access = self._checked
            if restore and job_access is None:
                raise SetupError('setup_ssh_check_required')
            connection = self._temporary.checked_remote(owner, payload)
            self._temporary.release(owner, connection)
            self._checked = None
        return connection, mode, job_access
