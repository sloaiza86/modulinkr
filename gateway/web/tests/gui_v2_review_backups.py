"""Copias de demostración aisladas. Los datos y los destinos viven solo en memoria."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
from threading import Lock

from backup_schedule import DEFAULTS, _slot, _validate
from backup_store import archive_passphrase
from shared.backup.archive import create_archive, inspect_archive


class ReviewBackups:
    def __init__(self):
        self.lock = Lock()
        self.recovery_configured = False
        self.schedules = {name: dict(DEFAULTS, timezone='Europe/Madrid') for name in ('gateway', 'server')}
        self.archives = {}
        self.authorizations = {}
        self.checked = set()

    def schedule(self, component, values=None):
        config = self.schedules[component]
        if values is not None:
            config = _validate(values, config)
            # La validación posterior solo necesita saber si ya se proporcionó un secreto.
            if config['destination']:
                config['destination']['credential'] = 'simulated'
            if config['encrypted']:
                config['passphrase'] = 'simulated'
            self.schedules[component] = config
        target = config['destination']
        return dict(config, destination={k: v for k, v in target.items() if k != 'credential'} if target else None,
                    passphrase=None, credential_saved=bool(target), passphrase_saved=config['encrypted'],
                    source_available=True, last_created_at=None, last_delivered_at=None, error=None,
                    next_run_at=_slot(config, datetime.now(timezone.utc))[1].isoformat() if config['enabled'] else None)

    def create(self, component, password):
        if component not in self.schedules:
            raise ValueError('backup_component_mismatch')
        identifier = secrets.token_hex(16)
        with TemporaryDirectory() as root:
            data = Path(root) / 'review.json'
            data.write_text(json.dumps(dict(simulation=True, component=component, backup_id=identifier)))
            path = Path(root) / 'archive'
            manifest = create_archive(path, {component + '/review.json': data}, components={component: '0.51.0+review'},
                                      passphrase=archive_passphrase(password))
            content = path.read_bytes()
        record = dict(backup_id=identifier, component=component, created_at=manifest['created_at'],
                      size_bytes=len(content), encrypted=password is not None)
        if component == 'server':
            record['backup_fingerprint'] = sha256(content).hexdigest()
        if len(self.archives) >= 20:
            oldest = next(iter(self.archives))
            self.archives.pop(oldest)
            self.checked.discard(oldest)
        self.archives[identifier] = record, content
        return record

    @staticmethod
    def filename(record):
        return 'modulinkr-{component}-{backup_id}.mlbackup'.format(**record)

    def get(self, path):
        with self.lock:
            if path == '/recovery-code':
                return dict(configured=self.recovery_configured)
            if path == '/access/source':
                return dict(host='api.example.test', mode='native')
            if not path:
                return dict(backups=[record for record, _ in reversed(self.archives.values())],
                            gateway_has_pending_node_configurations=False,
                            server=dict(host='api.example.test', address='server.example.test',
                                        mode='native', source_available=True))
            if path in ('/schedule/server', '/schedule/gateway'):
                return self.schedule(path.split('/')[-1])
            match = re.fullmatch('/([a-f0-9]{32})/download', path)
            if match and match[1] in self.archives:
                return self.archives[match[1]][1]
            return None

    def post(self, path, raw):
        with self.lock:
            if path == '/recovery-code':
                if self.recovery_configured and json.loads(raw).get('rotate') is not True:
                    raise ValueError('already_configured')
                self.recovery_configured = True
                return dict(recovery_code=secrets.token_urlsafe(32))
            if path == '/uploads':
                # Solo se reconoce el archivo exacto creado en esta sesión de la demostración.
                for record, content in self.archives.values():
                    if raw == content:
                        return dict(upload_id=record['backup_id'], encrypted=record['encrypted'])
                raise ValueError('backup_unknown')
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError('backup_request_invalid')
            component = body.get('component')
            if path in ('/schedule/server', '/schedule/gateway'):
                return self.schedule(path.split('/')[-1], body)
            if path == '/create':
                return self.create(component, body.get('passphrase'))
            if path in ('/destinations/backups', '/destinations/import'):
                if component not in self.schedules or not (body.get('destination') or self.schedules[component]['destination']):
                    raise ValueError('backup_destination_invalid')
                items = [record for record, _ in reversed(self.archives.values()) if record['component'] == component]
                if path == '/destinations/backups':
                    return dict(backups=[dict(filename=self.filename(record), modified_at=record['created_at'],
                                              size_bytes=record['size_bytes']) for record in items])
                for record in items:
                    if self.filename(record) == body.get('filename'):
                        return dict(upload_id=record['backup_id'], encrypted=record['encrypted'])
                raise ValueError('backup_unknown')
            if path == '/access/key':
                return dict(public_key='ModuLinkr · SSH · simulation')
            if path == '/access/host':
                return dict(host=body['address'], port=22, algorithm='ssh-ed25519', fingerprint='SHA256:' + 'A'*43,
                            trust='known' if body['address'] == 'server.example.test' else 'new')
            if path == '/access/check':
                access_id = secrets.token_hex(16)
                receipt = dict(job_id=secrets.token_hex(16), operation_access=secrets.token_urlsafe(32))
                if len(self.authorizations) >= 20:
                    self.authorizations.pop(next(iter(self.authorizations)))
                self.authorizations[access_id] = receipt['job_id']
                return dict(verified=True, access_id=access_id, restore_status=receipt)
            if path in ('/inspect', '/restore'):
                identifier = body.get('upload_id')
                if identifier not in self.archives:
                    raise ValueError('backup_unknown')
                record, content = self.archives[identifier]
                if record['component'] != component or component != 'server':
                    raise ValueError('backup_component_mismatch')
                if path == '/inspect':
                    with TemporaryDirectory() as root:
                        archive = Path(root) / 'archive'
                        archive.write_bytes(content)
                        manifest = inspect_archive(archive, passphrase=archive_passphrase(body.get('passphrase')))
                    self.checked.add(identifier)
                    return dict(upload_id=identifier, component=component, created_at=record['created_at'],
                                version=manifest['components'][component])
                if identifier not in self.checked or body.get('backup_fingerprint') != record['backup_fingerprint']:
                    raise ValueError('backup_fingerprint_invalid')
                job = self.authorizations.pop(body.get('access_id'), None)
                if job is None:
                    raise ValueError('setup_ssh_check_required')
                return dict(job_id=job, state='completed')
            raise ValueError('backup_request_invalid')
