"""Lee o publica el registro protegido en el anfitrión SFTP de la copia."""

import base64
from contextlib import suppress
from hashlib import sha256
import hmac
from io import StringIO
import json
import logging
from threading import Timer

from backup_destinations import (AUTHENTICATION, FINGERPRINT, INVALID, TRUST, UNAVAILABLE, UNSUPPORTED,
                                 BackupDestinationError, _host, _path, _text)
from server_backup_transport import (DEPLOYMENT_ID, FINGERPRINT as DIGEST, OPERATION_ID, REGISTRY_PROOF_LIMIT,
                                     _registry_proof)


COMMAND = 'modulinkr-equipment-registry attest'
RESERVE_COMMAND = 'modulinkr-equipment-registry reserve'
COMMIT_COMMAND = 'modulinkr-equipment-registry commit'
CONNECTION_TIMEOUT = 12
REQUEST_TIMEOUT = 30
_MUTATION_REPLY_LIMIT = 8192
_MAX_CHECKPOINT_BYTES = 512 * 1024
_LOG_CHANNEL = 'modulinkr.backup_destination.registry'
_CHALLENGE_FIELDS = frozenset(('deployment_id', 'operation_id', 'snapshot_id', 'mode', 'challenge', 'expires_at'))
_ATTESTATION_FIELDS = frozenset(('version', 'deployment_id', 'operation_id', 'snapshot_id', 'challenge',
                                'epoch', 'generation', 'checkpoint_sha256', 'issued_at', 'expires_at', 'pending'))


def _identifier(pattern, value):
    return type(value) is str and pattern.fullmatch(value) and any(character != '0' for character in value)


def _counter(value):
    return type(value) is int and 1 <= value <= 2**63 - 1


def _request(challenge):
    if (type(challenge) is not dict or challenge.keys() != _CHALLENGE_FIELDS
            or not _identifier(DEPLOYMENT_ID, challenge['deployment_id'])
            or not _identifier(OPERATION_ID, challenge['operation_id'])
            or not _identifier(DIGEST, challenge['snapshot_id']) or not _identifier(DIGEST, challenge['challenge'])
            or challenge['mode'] not in ('native', 'compose') or not _counter(challenge['expires_at'])):
        raise BackupDestinationError(INVALID)
    return challenge.copy()


def _unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError()
    return value


def _proof(raw, challenge):
    try:
        proof = json.loads(raw.decode('ascii'), object_pairs_hook=_unique_fields)
        _, digest = _registry_proof(proof)
        raw_attestation = base64.b64decode(proof['attestation'], validate=True)
        attestation = json.loads(raw_attestation.decode('ascii'), object_pairs_hook=_unique_fields)
        if (type(attestation) is not dict or attestation.keys() != _ATTESTATION_FIELDS
                or type(attestation['version']) is not int or attestation['version'] != 1
                or attestation['pending'] is not False or not _identifier(OPERATION_ID, attestation['epoch'])
                or not _counter(attestation['generation']) or not _counter(attestation['issued_at'])
                or not _counter(attestation['expires_at']) or not 0 < attestation['expires_at'] - attestation['issued_at']
                <= 300 or attestation['expires_at'] > challenge['expires_at']
                or not hmac.compare_digest(attestation['checkpoint_sha256'], digest)
                or any(attestation[name] != challenge[name] for name in ('deployment_id', 'operation_id', 'snapshot_id',
                                                                          'challenge'))):
            raise ValueError()
    except (ValueError, TypeError, RecursionError):
        raise BackupDestinationError(TRUST) from None
    return proof


def _exchange(client, paramiko, command, payload, limit):
    with client.get_transport().open_session(timeout=CONNECTION_TIMEOUT) as channel:
        def expire():
            with suppress(OSError, EOFError, paramiko.SSHException):
                channel.close()

        deadline = Timer(REQUEST_TIMEOUT, expire)
        deadline.daemon = True
        deadline.start()
        try:
            channel.settimeout(REQUEST_TIMEOUT)
            channel.set_combine_stderr(True)
            channel.exec_command(command)
            channel.sendall(payload)
            channel.shutdown_write()
            with channel.makefile('rb') as stdout:
                raw = stdout.read(limit + 1)
            if len(raw) > limit or channel.recv_exit_status() != 0:
                raise BackupDestinationError(TRUST)
            return raw
        finally:
            deadline.cancel()


def _bound_ssh(destination, username, private_key):
    if type(destination) is not dict or destination.get('kind') != 'sftp':
        raise BackupDestinationError(INVALID)
    host, folder = _host(destination.get('host')), _path(destination.get('path'), 'sftp')
    port, fingerprint = destination.get('port'), destination.get('host_fingerprint')
    if (type(port) is not int or not 1 <= port <= 65535 or type(fingerprint) is not str
            or not FINGERPRINT.fullmatch(fingerprint)):
        raise BackupDestinationError(INVALID)
    username = _text(username, 256)
    if type(private_key) is not str or not 1 <= len(private_key) <= 8192:
        raise BackupDestinationError(INVALID)
    try:
        import paramiko
    except ImportError:
        raise BackupDestinationError(UNSUPPORTED) from None
    try:
        key = paramiko.Ed25519Key.from_private_key(StringIO(private_key))
    except (paramiko.SSHException, ValueError, TypeError):
        raise BackupDestinationError(AUTHENTICATION) from None

    class PinnedHost(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, presented):
            digest = base64.b64encode(sha256(presented.asbytes()).digest()).decode('ascii').rstrip('=')
            if not hmac.compare_digest('SHA256:' + digest, fingerprint):
                raise BackupDestinationError(TRUST)

    def request(command, fields, limit):
        sent = {**fields, 'destination_path': folder}
        payload = json.dumps(sent, ensure_ascii=True,
                             separators=(',', ':'), sort_keys=True).encode('ascii') + b'\n'
        try:
            with paramiko.SSHClient() as client:
                logging.getLogger(_LOG_CHANNEL).setLevel(logging.CRITICAL + 1)
                client.set_log_channel(_LOG_CHANNEL)
                client.set_missing_host_key_policy(PinnedHost())
                client.connect(host, port, username=username, pkey=key, look_for_keys=False, allow_agent=False,
                               timeout=CONNECTION_TIMEOUT, banner_timeout=CONNECTION_TIMEOUT,
                               auth_timeout=CONNECTION_TIMEOUT, channel_timeout=CONNECTION_TIMEOUT)
                relay = _exchange(client, paramiko, command, payload, limit)
        except paramiko.BadHostKeyException:
            raise BackupDestinationError(TRUST) from None
        except paramiko.AuthenticationException:
            raise BackupDestinationError(AUTHENTICATION) from None
        except (paramiko.SSHException, OSError, EOFError):
            raise BackupDestinationError(UNAVAILABLE) from None
        return relay, sent

    return request


def create_sftp_registry_reader(destination, *, username, private_key):
    """Usa la huella del destino elegido y una clave local de lectura independiente."""
    exchange = _bound_ssh(destination, username, private_key)

    def attest(challenge):
        request = _request(challenge)
        reply, _ = exchange(COMMAND, request, REGISTRY_PROOF_LIMIT)
        return _proof(reply, request)

    return attest


def _mutation_scope(deployment_id, epoch, expected_generation, operation_id):
    if (not _identifier(DEPLOYMENT_ID, deployment_id) or not _identifier(OPERATION_ID, epoch)
            or not _identifier(OPERATION_ID, operation_id) or type(expected_generation) is not int
            or not 0 <= expected_generation < 2**63 - 1):
        raise BackupDestinationError(INVALID)
    return dict(deployment_id=deployment_id, epoch=epoch, expected_generation=expected_generation,
                operation_id=operation_id)


def _mutation_reply(raw, scope, fields):
    try:
        reply = json.loads(raw.decode('ascii'), object_pairs_hook=_unique_fields)
        if (type(reply) is not dict or reply.keys() != scope.keys() | fields | {'generation'}
                or any(type(reply[name]) is not type(value) or reply[name] != value for name, value in scope.items())
                or not _counter(reply['generation']) or reply['generation'] != scope['expected_generation'] + 1):
            raise ValueError()
    except (ValueError, RecursionError):
        raise BackupDestinationError(TRUST) from None
    return reply


class SftpRegistryWriter:
    def __init__(self, exchange):
        self._exchange = exchange

    def reserve(self, *, deployment_id, epoch, expected_generation, operation_id):
        scope = _mutation_scope(deployment_id, epoch, expected_generation, operation_id)
        reply, sent = self._exchange(RESERVE_COMMAND, scope, _MUTATION_REPLY_LIMIT)
        reservation = _mutation_reply(reply, sent, {'committed'})
        if type(reservation['committed']) is not bool:
            raise BackupDestinationError(TRUST)
        return {'generation': reservation['generation'], 'committed': reservation['committed']}

    def commit(self, checkpoint, *, deployment_id, epoch, expected_generation, operation_id):
        scope = _mutation_scope(deployment_id, epoch, expected_generation, operation_id)
        if type(checkpoint) is not bytes or not 1 <= len(checkpoint) <= _MAX_CHECKPOINT_BYTES:
            raise BackupDestinationError(INVALID)
        encoded = base64.b64encode(checkpoint).decode('ascii')
        reply, sent = self._exchange(COMMIT_COMMAND, {**scope, 'checkpoint': encoded}, _MUTATION_REPLY_LIMIT)
        del sent['checkpoint']
        confirmed = _mutation_reply(reply, sent, {'checkpoint_sha256'})
        if confirmed['checkpoint_sha256'] != sha256(checkpoint).hexdigest():
            raise BackupDestinationError(TRUST)
        return confirmed['generation']


def create_sftp_registry_writer(destination, *, username, private_key):
    """Usa una clave local de escritura asignada al destino protegido."""
    return SftpRegistryWriter(_bound_ssh(destination, username, private_key))
