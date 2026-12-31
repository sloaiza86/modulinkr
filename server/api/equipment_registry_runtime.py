"""Coordina la publicación protegida con los cambios del despliegue."""

import json
import logging
import os
from pathlib import Path
import secrets
import stat

from .context import principal, registry_context
from .equipment_recovery_checkpoint import _counter, _nonzero_hex
from .equipment_recovery_export import export_equipment_registry
from .equipment_registry_publication import EquipmentRegistryPublication, EquipmentRegistryPublicationError
from .equipment_registry_writer import load_equipment_registry_writer
from .errors import ApiError
from .gateway_radio_sessions import ensure_protected_floor
from .identities import authoritative_gateway, gateway_uid_for_deployment, valid_uid
from .mqtt_policy import atomic_public


LOG = logging.getLogger(__name__)
UNAVAILABLE = 'equipment_registry_publication_unavailable'
CONFLICT = 'equipment_registry_publication_conflict'


def _read_private(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or not 1 <= info.st_size <= 8192):
            raise ValueError(UNAVAILABLE)
        return json.loads(stream.read(8193))


def _save_private(path, value):
    atomic_public(path, json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii'), mode=0o600)
    descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class EquipmentRegistryRuntime:
    def __init__(self, registry, database, authority, config_root, state_root):
        self.registry = registry
        self.database = database
        self.authority = authority
        self.config_root = Path(config_root) if config_root else None
        self.state_root = Path(state_root)

    @classmethod
    def installed(cls, settings, registry, database, authority):
        root = Path(settings.registry_path).parent
        return cls(registry, database, authority, root / 'registry-custody-writers', root / 'registry-publication')

    def _publication(self, deployment):
        try:
            state = self.state_root / (deployment + '.sqlite')
            writer = load_equipment_registry_writer(self.config_root, deployment)
            if writer is None:
                if os.path.lexists(state):
                    raise ApiError(503, UNAVAILABLE)
                return None
            manifest = _read_private(self.config_root / deployment / 'publication.json')
            if (type(manifest) is not dict or set(manifest) != {'epoch', 'initial_generation'}
                    or not _nonzero_hex(manifest['epoch'], 32) or type(manifest['initial_generation']) is not int
                    or not 0 <= manifest['initial_generation'] < 2**63 - 1):
                raise ValueError(UNAVAILABLE)
            self.state_root.mkdir(mode=0o700, exist_ok=True)
            if manifest['initial_generation'] and not os.path.lexists(state):
                self._require_restored_publication(deployment, manifest['epoch'], manifest['initial_generation'])
            return EquipmentRegistryPublication(state, writer,
                deployment_id=deployment, epoch=manifest['epoch'], initial_generation=manifest['initial_generation'])
        except (OSError, ValueError, EquipmentRegistryPublicationError):
            raise ApiError(503, UNAVAILABLE) from None

    def _require_restored_publication(self, deployment, epoch, generation):
        with self.registry.connection() as conn:
            table = conn.execute('''SELECT 1 FROM sqlite_schema
                WHERE type='table' AND name='equipment_recovery_activations' ''').fetchone()
            record = (conn.execute('SELECT receipt FROM equipment_recovery_activations WHERE deployment_id=?',
                                   (deployment,)).fetchone() if table else None)
        receipt = json.loads(record[0]) if record is not None else {}
        if (type(receipt) is not dict or receipt.get('deployment_id') != deployment
                or receipt.get('state') != 'activated' or receipt.get('epoch') != epoch
                or receipt.get('generation') != generation
                or not valid_uid(receipt.get('gateway_uid')) or not valid_uid(receipt.get('previous_gateway_uid'))
                or 'radio_profile_sha256' not in receipt or receipt['radio_profile_sha256'] is not None
                and not _nonzero_hex(receipt['radio_profile_sha256'], 64)):
            raise ApiError(409, CONFLICT)
        return receipt

    def _restore_profile(self, publication, session, deployment):
        _, epoch, initial_generation = publication.scope
        if (initial_generation and session.confirmed_generation() == initial_generation
                and self._read_record(deployment, 'profile') is None):
            receipt = self._require_restored_publication(deployment, epoch, initial_generation)
            if receipt['gateway_uid'] == receipt['previous_gateway_uid']:
                self._write_record(deployment, 'profile', dict(gateway_uid=receipt['gateway_uid'],
                                   sha256=receipt['radio_profile_sha256']))

    def gateway_activation(self, deployment, action):
        # La acreditación provisional del Servidor nuevo precede a la importación del registro protegido.
        if not valid_uid(deployment):
            raise ApiError(403, 'deployment_invalid')
        if not os.path.lexists(self.state_root / (deployment + '.sqlite')):
            return action()
        return self.run(deployment, action)

    def _read_record(self, deployment, name):
        try:
            return _read_private(self.state_root / (deployment + '.' + name + '.json'))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise ApiError(503, UNAVAILABLE) from None

    def _write_record(self, deployment, name, value):
        try:
            _save_private(self.state_root / (deployment + '.' + name + '.json'), value)
        except (OSError, ValueError):
            raise ApiError(503, UNAVAILABLE) from None

    def _profile(self, deployment, gateway_uid):
        profile = self._read_record(deployment, 'profile')
        if profile is None:
            return None
        if (type(profile) is not dict or set(profile) != {'gateway_uid', 'sha256'}
                or not valid_uid(profile['gateway_uid'])
                or profile['sha256'] is not None and not _nonzero_hex(profile['sha256'], 64)):
            raise ApiError(503, UNAVAILABLE)
        return profile['sha256'] if profile['gateway_uid'] == gateway_uid else None

    def _project(self, deployment, epoch, generation):
        with self.registry.connection() as conn:
            active = gateway_uid_for_deployment(conn, deployment)
        commitment = self._profile(deployment, active)
        profile = {} if commitment is None else dict(gateway_uid=active, radio_profile_sha256=commitment)
        return export_equipment_registry(self.registry, self.database, self.authority, deployment_id=deployment,
                                         epoch=epoch, generation=generation, **profile)

    def _finish(self, session, operation, deployment):
        return session.finish(operation, lambda generation: self._project(deployment, session.epoch, generation))

    def _resume(self, session, operation, deployment):
        plan = self._read_record(deployment, 'radio')
        if plan is not None and type(plan) is not dict:
            raise ApiError(503, UNAVAILABLE)
        if plan is not None and plan.get('operation_id') == operation and plan.get('ready') is not True:
            return None
        return self._finish(session, operation, deployment)

    def run(self, deployment, action, *, require_writer=False, needs_publication=None):
        if not valid_uid(deployment):
            raise ApiError(403, 'deployment_invalid')
        publication = self._publication(deployment)
        if publication is None:
            if require_writer:
                raise ApiError(503, UNAVAILABLE)
            return action()
        try:
            with publication.using() as session:
                if needs_publication is not None and not needs_publication():
                    return action()
                self._restore_profile(publication, session, deployment)
                operation = session.pending() or secrets.token_hex(16)
                reservation = session.begin(operation)
                if reservation.committed or reservation.checkpoint_saved:
                    if not reservation.committed and self._resume(session, operation, deployment) is None:
                        raise ApiError(409, CONFLICT)
                    operation = secrets.token_hex(16)
                    session.begin(operation)
                result = action()
                try:
                    self._resume(session, operation, deployment)
                except (ApiError, EquipmentRegistryPublicationError):
                    LOG.info('event=equipment_registry_publication_pending deployment_id=%s', deployment)
                return result
        except EquipmentRegistryPublicationError:
            raise ApiError(503, UNAVAILABLE) from None

    def resume_pending(self):
        if self.config_root is None or not self.state_root.is_dir():
            return
        for path in self.state_root.glob('*.sqlite'):
            deployment = path.stem
            if not valid_uid(deployment):
                continue
            try:
                publication = self._publication(deployment)
                if publication is not None:
                    with publication.using() as session:
                        operation = session.pending()
                        if operation is not None:
                            self._resume(session, operation, deployment)
            except (ApiError, EquipmentRegistryPublicationError):
                continue

    def radio(self, gateway, *, action, operation_id=None, expected_generation=None, radio_profile_sha256=None,
              outcome=None):
        deployment, uid = gateway.deployment_id, gateway.device_uid
        publication = self._publication(deployment)
        if publication is None:
            if action == 'status':
                return {'enabled': False}
            raise ApiError(409, CONFLICT)
        scope = dict(deployment_id=deployment, gateway_uid=uid)
        try:
            with publication.using() as session:
                self._restore_profile(publication, session, deployment)
                with self.registry.connection() as conn:
                    if gateway_uid_for_deployment(conn, deployment) != uid:
                        raise ApiError(403, 'gateway_identity_retired')
                profile = self._profile(deployment, uid)
                generation = session.confirmed_generation()
                plan = self._read_record(deployment, 'radio')
                if plan is not None and type(plan) is not dict:
                    raise ApiError(503, UNAVAILABLE)
                if action == 'status':
                    if plan is not None and plan.get('operation_id') == session.pending():
                        if plan.get('gateway_uid') != uid:
                            raise ApiError(409, CONFLICT)
                        profile = plan.get('previous')
                    return dict(enabled=True, generation=generation, radio_profile_sha256=profile, **scope)
                if (action not in ('reserve', 'commit') or not _nonzero_hex(operation_id, 32)
                        or radio_profile_sha256 is not None and not _nonzero_hex(radio_profile_sha256, 64)):
                    raise ApiError(422, 'request_invalid')
                current = plan is not None and plan.get('operation_id') == operation_id
                if current and plan.get('gateway_uid') != uid:
                    raise ApiError(409, CONFLICT)
                if action == 'reserve':
                    if (type(expected_generation) is not int or expected_generation < 0
                            or expected_generation and not _counter(expected_generation) or outcome is not None):
                        raise ApiError(422, 'request_invalid')
                    if current:
                        if (plan.get('expected_generation'), plan.get('requested')) != (expected_generation,
                                                                                       radio_profile_sha256):
                            raise ApiError(409, CONFLICT)
                        if (session.pending() is None and plan.get('ready') is not True
                                and generation != expected_generation):
                            raise ApiError(409, CONFLICT)
                        reservation = session.begin(operation_id)
                    else:
                        if generation != expected_generation or session.pending() is not None:
                            raise ApiError(409, CONFLICT)
                        plan = dict(operation_id=operation_id, gateway_uid=uid, expected_generation=expected_generation,
                                    previous=profile, requested=radio_profile_sha256, ready=False)
                        self._write_record(deployment, 'radio', plan)
                        reservation = session.begin(operation_id)
                        if reservation.committed or reservation.checkpoint_saved:
                            raise ApiError(409, CONFLICT)
                    state = 'committed' if reservation.committed else 'reserved'
                else:
                    if expected_generation is not None or not current or outcome not in ('applied', 'unchanged'):
                        raise ApiError(409, CONFLICT)
                    expected = plan.get('requested' if outcome == 'applied' else 'previous')
                    if (expected != radio_profile_sha256 or plan.get('ready') is True
                            and (plan.get('outcome') != outcome or plan.get('confirmed') != radio_profile_sha256)):
                        raise ApiError(409, CONFLICT)
                    reservation = session.begin(operation_id)
                    if not reservation.committed:
                        if plan.get('ready') is not True:
                            if (plan['previous'] is None and radio_profile_sha256 is not None
                                    and not ensure_protected_floor(self.registry, gateway, publication.writer,
                                                                   operation_id)):
                                raise ApiError(409, 'gateway_radio_sessions_continuity_required')
                            self._write_record(deployment, 'profile', dict(gateway_uid=uid, sha256=radio_profile_sha256))
                            plan.update(ready=True, outcome=outcome, confirmed=radio_profile_sha256)
                            self._write_record(deployment, 'radio', plan)
                        self._finish(session, operation_id, deployment)
                    state = 'committed'
        except EquipmentRegistryPublicationError:
            raise ApiError(503, UNAVAILABLE) from None
        return dict(state=state, operation_id=operation_id, radio_profile_sha256=radio_profile_sha256, **scope)


def record_equipment_change(request, deployment, action):
    gateway = principal()
    with registry_context.get().connection() as conn:
        if gateway.deployment_id != deployment:
            raise ApiError(403, 'permission_denied')
        if not authoritative_gateway(conn, gateway):
            raise ApiError(403, 'gateway_identity_retired')
    return request.app.state.equipment_registry.run(deployment, action)
