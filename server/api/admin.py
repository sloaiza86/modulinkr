"""Alta administrativa inicial de Gateways mediante la CA local del despliegue."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sqlite3
import sys
from pathlib import Path

from cryptography import x509

from .configuration import Settings
from .equipment_recovery_checkpoint import verify_equipment_recovery_checkpoint
from .errors import ApiError
from . import gateway_radio_sessions
from .gateway_replacement import (ReplacementActivation, ReplacementPreparation, activate_replacement,
                                  inspect_radio_recovery, parse_input, prepare_replacement)
from .identities import IdentityRegistry, latest_gateway_replacement, valid_uid
from .issuer import StepIssuer


def _verified_equipment_registry(request):
    if not isinstance(request, dict) or set(request) != {
        'proof', 'pinned_public_key', 'challenge', 'deployment_id', 'operation_id', 'snapshot_id', 'now',
    }:
        raise ValueError('equipment_recovery_checkpoint_invalid')
    proof = request['proof']
    if not isinstance(proof, dict) or set(proof) != {'checkpoint', 'attestation', 'signature'}:
        raise ValueError('equipment_recovery_checkpoint_invalid')
    values = {}
    for field in ('checkpoint', 'attestation', 'signature'):
        encoded = proof[field]
        if not isinstance(encoded, str):
            raise ValueError('equipment_recovery_checkpoint_invalid')
        value = base64.b64decode(encoded, validate=True)
        if base64.b64encode(value).decode('ascii') != encoded:
            raise ValueError('equipment_recovery_checkpoint_invalid')
        values[field] = value
    return verify_equipment_recovery_checkpoint(**values, pinned_public_key=bytes.fromhex(request['pinned_public_key']),
        challenge=bytes.fromhex(request['challenge']), deployment_id=request['deployment_id'],
        operation_id=request['operation_id'], snapshot_id=request['snapshot_id'], now=request['now'])


def _equipment_request(stream):
    raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('equipment_recovery_checkpoint_invalid')
    return json.loads(raw)


def _read_equipment_registry_proof(stream):
    result = _verified_equipment_registry(_equipment_request(stream))
    return {name: getattr(result, name) for name in ('epoch', 'generation', 'checkpoint_sha256', 'expires_at')}


def _export_equipment_registry(stream):
    from .database import Database
    from .equipment_recovery_export import export_equipment_registry
    from .node_replacement_authority import ReplacementAuthority

    request = _equipment_request(stream)
    fields = {'deployment_id', 'epoch', 'generation'}
    if not isinstance(request, dict) or request.keys() not in (fields, fields | {'gateway_uid', 'radio_profile_sha256'}):
        raise ValueError('equipment_recovery_export_invalid')
    settings = Settings.from_environment()
    registry = IdentityRegistry(settings.registry_path)
    authority = ReplacementAuthority(registry, Path(settings.registry_path).with_name('node-replacement.key'))
    database = Database(settings)
    try:
        return export_equipment_registry(registry, database, authority, **request)
    finally:
        database.close()


def _record_equipment_change(settings, registry, deployment, action, *, gateway_activation=False):
    from .database import Database
    from .equipment_registry_runtime import EquipmentRegistryRuntime
    from .node_replacement_authority import ReplacementAuthority

    database = Database(settings)
    authority = ReplacementAuthority(registry, Path(settings.registry_path).with_name('node-replacement.key'))
    try:
        runtime = EquipmentRegistryRuntime.installed(settings, registry, database, authority)
        record = runtime.gateway_activation if gateway_activation else runtime.run
        return record(deployment, action)
    finally:
        database.close()


def activate_equipment_registry_from_backup(stream, mode):
    from dataclasses import replace
    import pwd
    import stat

    import psycopg2
    from psycopg2.pool import SimpleConnectionPool

    from .database import Database
    from .equipment_recovery_activation import activate_equipment_registry
    from .node_replacement_authority import ReplacementAuthority

    failure = 'server_backup_trust_recovery_required'
    try:
        request = _equipment_request(stream)
        if (os.getuid() != 0 or mode not in ('native', 'compose') or not isinstance(request, dict)
                or set(request) != {'verification', 'challenge_expires_at', 'gateway_uid',
                                    'archived_seed', 'archived_scoped_key'}):
            raise ValueError(failure)
        verified = _verified_equipment_registry(request['verification'])
        challenge_expires_at = request['challenge_expires_at']
        if type(challenge_expires_at) is not int or challenge_expires_at <= verified.issued_at:
            raise ValueError(failure)
        verified = replace(verified, expires_at=min(verified.expires_at, challenge_expires_at))
        gateway_uid = request['gateway_uid']
        seed = bytes.fromhex(request['archived_seed'])
        scoped = request['archived_scoped_key']
        scoped = None if scoped is None else bytes.fromhex(scoped)
        if len(seed) != 32 or scoped is not None and len(scoped) != 60 or not valid_uid(gateway_uid):
            raise ValueError(failure)
        postgres = pwd.getpwnam('postgres')
        operator = pwd.getpwnam('modulinkr-api')
        if not postgres.pw_uid or not operator.pw_uid or postgres.pw_uid == operator.pw_uid:
            raise ValueError(failure)
        registry_path = Path('/var/lib/modulinkr-api/identities.sqlite' if mode == 'native'
                             else '/var/lib/modulinkr/api/identities.sqlite')
        # La sesión de mantenimiento retiene los bloqueos sin ampliar el rol ordinario del API.
        os.setegid(postgres.pw_gid)
        os.seteuid(postgres.pw_uid)
        try:
            pool = SimpleConnectionPool(1, 1, host='/var/run/postgresql', port=5432,
                                        dbname='modulinkr', user='postgres', connect_timeout=5)
        finally:
            os.seteuid(0)
            os.setegid(0)
        try:
            os.initgroups(operator.pw_name, operator.pw_gid)
            os.setgid(operator.pw_gid)
            os.setuid(operator.pw_uid)
            info = registry_path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != operator.pw_uid or info.st_mode & 0o022:
                raise ValueError(failure)
            settings = replace(Settings.from_environment(), registry_path=str(registry_path), pool_size=1)
            registry = IdentityRegistry(settings.registry_path)
            with registry.connection() as conn:
                current = latest_gateway_replacement(conn, verified.deployment_id)
            if current is None or current[1] != gateway_uid:
                raise ValueError(failure)
            authority = ReplacementAuthority(registry, registry_path.with_name('node-replacement.key'))
            result = activate_equipment_registry(registry, Database(settings, pool=pool), authority, verified,
                deployment_id=verified.deployment_id, operation_id=verified.operation_id,
                snapshot_id=verified.snapshot_id, gateway_uid=gateway_uid, anchor_operation=current[0],
                archived_seed=seed, archived_scoped_key=scoped)
        finally:
            pool.closeall()
    except (ApiError, KeyError, OSError, TypeError, ValueError, RecursionError, psycopg2.Error, sqlite3.Error):
        print(failure, file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(',', ':')))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest='action', required=True)
    issue = actions.add_parser('enroll-gateway')
    issue.add_argument('--uid', required=True)
    issue.add_argument('--deployment', required=True)
    issue.add_argument('--csr', required=True)
    issue.add_argument('--output', required=True)
    issue.add_argument('--purpose', choices=('gateway_api', 'gateway_mqtt'), default='gateway_api')
    actions.add_parser('prepare-gateway-replacement')
    actions.add_parser('activate-gateway-replacement')
    actions.add_parser('reserve-gateway-radio-sessions')
    actions.add_parser('inspect-gateway-radio-recovery')
    actions.add_parser('verify-equipment-registry-proof')
    actions.add_parser('export-equipment-registry')
    revoke = actions.add_parser('revoke-api')
    revoke.add_argument('--fingerprint', required=True)
    revoke_identity = actions.add_parser('revoke-identity')
    revoke_identity.add_argument('--uid', required=True)
    revoke_identity.add_argument('--purpose', required=True,
        choices=('gateway_api','gateway_mqtt','gateway_probe_mqtt','consumer_mqtt','supernode_mqtt'))
    arguments = parser.parse_args(argv)
    if arguments.action == 'export-equipment-registry':
        try:
            data = _export_equipment_registry(sys.stdin.buffer)
        except (ApiError, OSError, TypeError, ValueError, RecursionError):
            print('server_backup_trust_recovery_required', file=sys.stderr)
            return 1
        sys.stdout.buffer.write(data)
        return 0
    if arguments.action == 'verify-equipment-registry-proof':
        try:
            result = _read_equipment_registry_proof(sys.stdin.buffer)
        except (ValueError, TypeError, RecursionError):
            print('server_backup_trust_recovery_required', file=sys.stderr)
            return 1
        print(json.dumps(result, separators=(',', ':')))
        return 0
    settings = Settings.from_environment()
    registry = IdentityRegistry(settings.registry_path)
    if arguments.action == 'inspect-gateway-radio-recovery':
        try:
            raw = sys.stdin.buffer.read(2049)
            if len(raw) > 2048:
                raise ApiError(413, 'gateway_replacement_request_invalid')
            result = inspect_radio_recovery(registry, raw)
        except ApiError as error:
            print(json.dumps({'error': {'code': error.detail}}, separators=(',', ':')))
            return 1
        print(json.dumps(result, separators=(',', ':')))
        return 0
    if arguments.action == 'reserve-gateway-radio-sessions':
        try:
            raw = sys.stdin.buffer.read(2049)
            if len(raw) > 2048:
                raise ApiError(413, gateway_radio_sessions.INVALID)
            request = gateway_radio_sessions.parse_restore(raw)
            writer = gateway_radio_sessions.configured_writer(settings, request.deployment_id)
            result = gateway_radio_sessions.reserve(registry, request, writer=writer)
        except ApiError as error:
            print(json.dumps({'error': {'code': error.detail}}, separators=(',', ':')))
            return 1
        print(json.dumps(result, separators=(',', ':')))
        return 0
    if arguments.action in ('prepare-gateway-replacement', 'activate-gateway-replacement'):
        mode = ReplacementPreparation if arguments.action == 'prepare-gateway-replacement' else ReplacementActivation
        try:
            raw = sys.stdin.buffer.read(40_001)
            if len(raw) > 40_000:
                raise ApiError(413, 'gateway_replacement_request_invalid')
            request = parse_input(raw, mode)
            if mode is ReplacementPreparation:
                issuer = StepIssuer(settings)
                try:
                    result = prepare_replacement(registry, settings, issuer, request)
                finally:
                    issuer.close()
            else:
                result = _record_equipment_change(settings, registry, request.deployment_id,
                                                  lambda: activate_replacement(registry, settings, request),
                                                  gateway_activation=True)
            print(json.dumps(result, separators=(',', ':')))
        except ApiError as error:
            print(json.dumps({'error': {'code': error.detail}}, separators=(',', ':')))
            return 1
        return 0
    if arguments.action == 'revoke-identity':
        if not valid_uid(arguments.uid): parser.error('uid_invalid')
        with registry.connection() as conn:
            scopes = conn.execute('''SELECT DISTINCT deployment_id FROM certificates
                WHERE device_uid=? AND purpose=? AND revoked_at IS NULL''', (arguments.uid, arguments.purpose)).fetchall()
        try:
            count = 0
            for (deployment,) in scopes:
                count += _record_equipment_change(settings, registry, deployment, lambda: registry.revoke_identity(
                    arguments.uid, arguments.purpose, deployment_id=deployment))
        except ApiError as error:
            print(json.dumps({'error': {'code': error.detail}}))
            return 1
        print(json.dumps({'revoked': count}))
        return
    if arguments.action == 'revoke-api':
        if len(arguments.fingerprint) != 64 or any(value not in '0123456789abcdef' for value in arguments.fingerprint):
            parser.error('fingerprint_invalid')
        with registry.connection() as conn:
            active = conn.execute('SELECT deployment_id FROM certificates WHERE fingerprint=? AND revoked_at IS NULL',
                                  (arguments.fingerprint,)).fetchone()
        try:
            count = 0 if active is None else _record_equipment_change(settings, registry, active[0],
                                                                     lambda: registry.revoke(arguments.fingerprint))
        except ApiError as error:
            print(json.dumps({'error': {'code': error.detail}}))
            return 1
        print(json.dumps({'revoked': count}))
        return
    if not valid_uid(arguments.uid) or not valid_uid(arguments.deployment):
        parser.error('uid_invalid')
    destination = Path(arguments.output)
    if destination.exists() or destination.is_symlink():
        parser.error('output_already_exists')
    issuer = StepIssuer(settings)
    try:
        certificate = issuer.issue(Path(arguments.csr).read_text(), arguments.uid, arguments.purpose)
        # Se abre sin reemplazo para no sobrescribir la credencial pública de otro equipo.
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(descriptor, 'w') as output:
            output.write(certificate)
        fingerprint = registry.register(certificate, arguments.uid, arguments.deployment, arguments.purpose)
        cert = x509.load_pem_x509_certificate(certificate.encode())
        print(json.dumps({'device_uid': arguments.uid, 'purpose': arguments.purpose,
                          'fingerprint': fingerprint, 'expires_at': cert.not_valid_after_utc.isoformat(),
                          'certificate_file': str(destination)}))
    finally:
        issuer.close()


if __name__ == '__main__':
    raise SystemExit(main())
