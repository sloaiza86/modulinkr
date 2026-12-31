"""Aprovisiona el custodio y atiende sus comandos SSH restringidos."""

import argparse
import base64
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from unicodedata import category

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.api.equipment_recovery_checkpoint import MAX_CHECKPOINT_BYTES

from .equipment_registry_custody import (
    _DATABASE,
    _private_directory,
    _valid_hex,
    EquipmentRegistryCustody,
    EquipmentRegistryCustodyError,
)


READ_COMMAND = 'modulinkr-equipment-registry attest'
RESERVE_COMMAND = 'modulinkr-equipment-registry reserve'
COMMIT_COMMAND = 'modulinkr-equipment-registry commit'
RADIO_SESSIONS_COMMAND = 'modulinkr-equipment-registry reserve-radio-sessions'
REQUEST_LIMIT = 8192
COMMIT_LIMIT = 1024 * 1024
REQUEST_FIELDS = {'destination_path', 'deployment_id', 'mode', 'operation_id', 'snapshot_id', 'challenge', 'expires_at'}
MUTATION_FIELDS = {'destination_path', 'deployment_id', 'epoch', 'expected_generation', 'operation_id'}
RADIO_SESSION_FIELDS = {'destination_path', 'deployment_id', 'device_uid', 'installation_id', 'request_id',
                        'mode', 'minimum_boot', 'known_local_floor'}
REQUEST_INVALID = 'equipment_registry_request_invalid'
_ACTIONS = {READ_COMMAND: ('reader', 'attest'), RESERVE_COMMAND: ('writer', 'reserve'),
            COMMIT_COMMAND: ('writer', 'commit'), RADIO_SESSIONS_COMMAND: ('writer', 'reserve-radio-sessions')}


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    return result


def _read_request(stream, fields, limit, destination_path, deployment_id):
    raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    try:
        request = json.loads(raw, object_pairs_hook=_object)
        if (type(request) is not dict or request.keys() != fields
                or request['destination_path'] != destination_path or request['deployment_id'] != deployment_id):
            raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    except (ValueError, RecursionError):
        raise EquipmentRegistryCustodyError(REQUEST_INVALID) from None
    return request


def attest_request(custody, stream, *, destination_path, deployment_id):
    request = _read_request(stream, REQUEST_FIELDS, REQUEST_LIMIT, destination_path, deployment_id)
    if (request['mode'] not in ('native', 'compose') or type(request['challenge']) is not str
            or not re.fullmatch(r'[0-9a-f]{64}', request['challenge'])):
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    return custody.attest(deployment_id=deployment_id, operation_id=request['operation_id'],
                         snapshot_id=request['snapshot_id'], challenge=bytes.fromhex(request['challenge']),
                         expires_at=request['expires_at'])


def _read_checkpoint(encoded):
    try:
        if type(encoded) is not str or not encoded or len(encoded) > 4 * ((MAX_CHECKPOINT_BYTES + 2) // 3):
            raise ValueError()
        checkpoint = base64.b64decode(encoded, validate=True)
        if len(checkpoint) > MAX_CHECKPOINT_BYTES or base64.b64encode(checkpoint).decode('ascii') != encoded:
            raise ValueError()
    except ValueError:
        raise EquipmentRegistryCustodyError(REQUEST_INVALID) from None
    return checkpoint


def _authorized_action(role, original_command):
    allowed = _ACTIONS.get(original_command) if type(original_command) is str else None
    if allowed is None or allowed[0] != role:
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    return allowed[1]


def handle_request(custody, stream, *, role, original_command, destination_path, deployment_id):
    action = _authorized_action(role, original_command)
    if action == 'attest':
        return attest_request(custody, stream, destination_path=destination_path, deployment_id=deployment_id)
    if action == 'reserve-radio-sessions':
        request = _read_request(stream, RADIO_SESSION_FIELDS, REQUEST_LIMIT, destination_path, deployment_id)
        del request['destination_path']
        grant = custody.reserve_radio_sessions(**request)
        del request['known_local_floor']
        return {**request, **grant, 'destination_path': destination_path}
    fields = MUTATION_FIELDS if action == 'reserve' else MUTATION_FIELDS | {'checkpoint'}
    limit = REQUEST_LIMIT if action == 'reserve' else COMMIT_LIMIT
    request = _read_request(stream, fields, limit, destination_path, deployment_id)
    scope = {name: request[name] for name in ('deployment_id', 'epoch', 'expected_generation', 'operation_id')}
    receipt = {**scope, 'destination_path': destination_path}
    if action == 'reserve':
        reservation = custody.reserve(**scope)
        return {**receipt, 'generation': reservation.generation, 'committed': reservation.committed}
    checkpoint = _read_checkpoint(request['checkpoint'])
    generation = custody.commit(checkpoint, **scope)
    return {**receipt, 'generation': generation, 'checkpoint_sha256': sha256(checkpoint).hexdigest()}


def _read_key(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or info.st_size != 32):
            raise EquipmentRegistryCustodyError(REQUEST_INVALID)
        seed = stream.read(33)
    return Ed25519PrivateKey.from_private_bytes(seed)


def _initialize_custody(state, signing_key, *, destination_path, deployment_id):
    if ('SSH_ORIGINAL_COMMAND' in os.environ or not _valid_hex(deployment_id, 12)
            or not destination_path.startswith('/') or len(destination_path) > 1024 or '\\' in destination_path
            or any(category(character) in {'Cc', 'Cf', 'Cs'} for character in destination_path)
            or destination_path != '/' and any(part in ('', '.', '..') for part in destination_path[1:].split('/'))):
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)
    state, signing_key = state.absolute(), signing_key.absolute()
    _private_directory(state)
    _private_directory(signing_key.parent)
    database = state / _DATABASE
    if signing_key.parent.samefile(state) and (signing_key.name == _DATABASE or signing_key.name.startswith(_DATABASE + '-')):
        raise EquipmentRegistryCustodyError(REQUEST_INVALID)

    directory = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        found_key = os.path.lexists(signing_key)
        if found_key != os.path.lexists(database):
            raise EquipmentRegistryCustodyError(REQUEST_INVALID)
        if found_key:
            custody = EquipmentRegistryCustody(state, _read_key(signing_key))
        else:
            key = Ed25519PrivateKey.generate()
            descriptor = os.open(signing_key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(key.private_bytes_raw())
                stream.flush()
                os.fsync(stream.fileno())
            parent = os.open(signing_key.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
            custody = EquipmentRegistryCustody.initialize(state, key)
    finally:
        os.close(directory)
    return dict(state=str(state), deployment_id=deployment_id, destination_path=destination_path,
                public_key=custody.public_key.hex(), created=not found_key)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', choices=('initialize', 'attest', 'reserve', 'commit', 'reserve-radio-sessions'))
    parser.add_argument('--role', choices=('reader', 'writer'), default='reader')
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--signing-key', required=True, type=Path)
    parser.add_argument('--destination-path', required=True)
    parser.add_argument('--deployment-id', required=True)
    args = parser.parse_args(argv)
    try:
        scope = dict(destination_path=args.destination_path, deployment_id=args.deployment_id)
        if args.action == 'initialize':
            reply = _initialize_custody(args.state, args.signing_key, **scope)
        else:
            command = os.environ.get('SSH_ORIGINAL_COMMAND')
            action = _authorized_action(args.role, command)
            if args.action is not None and args.action != action:
                raise EquipmentRegistryCustodyError(REQUEST_INVALID)
            custody = EquipmentRegistryCustody(args.state, _read_key(args.signing_key))
            reply = handle_request(custody, sys.stdin.buffer, role=args.role, original_command=command, **scope)
    except (OSError, ValueError):
        print('equipment_registry_custody_unavailable', file=sys.stderr)
        return 1
    print(json.dumps(reply, sort_keys=True, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
