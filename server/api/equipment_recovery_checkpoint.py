"""Verifica la constancia de vigencia del registro sin aplicar su contenido."""

from dataclasses import dataclass, field
from hashlib import sha256
import hmac
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


ATTESTATION_DOMAIN = b'ModuLinkr equipment recovery current checkpoint v1\0'
MAX_ATTESTATION_SECONDS = 300
MAX_ATTESTATION_BYTES = 1024
MAX_CHECKPOINT_BYTES = 512 * 1024
MAX_COUNTER = (1 << 63) - 1
_HEX = re.compile(r'[0-9a-f]+')
_ATTESTATION_FIELDS = frozenset(('version', 'challenge', 'deployment_id', 'operation_id', 'snapshot_id',
                                  'epoch', 'generation', 'checkpoint_sha256', 'issued_at', 'expires_at', 'pending'))
_CHECKPOINT_FIELDS = frozenset(('version', 'deployment_id', 'epoch', 'generation',
                                'authority_public_key', 'predecessor_roots', 'nodes'))
_CHECKPOINT_OPTIONAL_FIELDS = frozenset(('radio_profile_sha256',))
_NODE_FIELDS = frozenset(('node_id', 'device_uid', 'public_key', 'boot_id', 'first_generation'))
_INVALID = 'equipment_recovery_checkpoint_invalid'


class EquipmentRecoveryCheckpointError(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedEquipmentNode:
    node_id: int
    device_uid: str
    public_key: bytes = field(repr=False)
    boot_id: int
    first_generation: int


@dataclass(frozen=True)
class VerifiedEquipmentRecoveryCheckpoint:
    checkpoint: bytes = field(repr=False)
    checkpoint_sha256: str
    deployment_id: str
    operation_id: str
    snapshot_id: str
    epoch: str
    generation: int
    issued_at: int
    expires_at: int
    authority_public_key: bytes = field(repr=False)
    predecessor_roots: tuple[str, ...]
    nodes: tuple[VerifiedEquipmentNode, ...] = field(repr=False)
    radio_profile_sha256: str | None = None


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    return result


def _canonical_object(payload, expected, *, optional=frozenset()):
    try:
        document = json.loads(payload.decode('ascii'), object_pairs_hook=_object)
        if (type(document) is not dict or not expected <= document.keys() <= (expected | optional)
                or type(document['version']) is not int or document['version'] != 1):
            raise EquipmentRecoveryCheckpointError(_INVALID)
        canonical = json.dumps(document, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                               allow_nan=False).encode('ascii')
    except (ValueError, RecursionError):
        raise EquipmentRecoveryCheckpointError(_INVALID) from None
    if payload != canonical:
        raise EquipmentRecoveryCheckpointError(_INVALID)
    return document


def _nonzero_hex(value, size):
    return type(value) is str and len(value) == size and _HEX.fullmatch(value) is not None and value != '0' * size


def _counter(value):
    return type(value) is int and 1 <= value <= MAX_COUNTER


def _p256_point(value):
    if not _nonzero_hex(value, 130) or not value.startswith('04'):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    point = bytes.fromhex(value)
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError:
        raise EquipmentRecoveryCheckpointError(_INVALID) from None
    return point


def _recovery_bindings(data):
    roots, values = data['predecessor_roots'], data['nodes']
    if (type(roots) is not list or not roots or roots[0] != data['deployment_id']
            or not all(_nonzero_hex(uid, 12) for uid in roots)
            or any(previous == current for previous, current in zip(roots, roots[1:]))
            or type(values) is not list or len(values) > 254):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    authority = _p256_point(data['authority_public_key'])
    ids, uids, public_keys = set(), set(roots), {authority}
    nodes = []
    for record in values:
        if type(record) is not dict or record.keys() != _NODE_FIELDS:
            raise EquipmentRecoveryCheckpointError(_INVALID)
        node_id, uid, boot, first_generation = (record[name] for name in ('node_id', 'device_uid', 'boot_id', 'first_generation'))
        if (type(node_id) is not int or not 1 <= node_id <= 254 or not _nonzero_hex(uid, 12)
                or type(boot) is not int or not 1 <= boot <= 0xFFFFFFFF
                or type(first_generation) is not int or not 0 <= first_generation < len(roots)):
            raise EquipmentRecoveryCheckpointError(_INVALID)
        public = _p256_point(record['public_key'])
        if node_id in ids or uid in uids or public in public_keys:
            raise EquipmentRecoveryCheckpointError(_INVALID)
        ids.add(node_id)
        uids.add(uid)
        public_keys.add(public)
        nodes.append(VerifiedEquipmentNode(node_id, uid, public, boot, first_generation))
    return authority, tuple(roots), tuple(nodes)


def _checkpoint_bindings(checkpoint, *, deployment_id, epoch, generation):
    if (type(checkpoint) is not bytes or not 1 <= len(checkpoint) <= MAX_CHECKPOINT_BYTES
            or not _nonzero_hex(deployment_id, 12) or not _nonzero_hex(epoch, 32) or not _counter(generation)):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    data = _canonical_object(checkpoint, _CHECKPOINT_FIELDS, optional=_CHECKPOINT_OPTIONAL_FIELDS)
    if (not _counter(data['generation']) or (data['deployment_id'], data['epoch'], data['generation']) != (
            deployment_id, epoch, generation)):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    radio_profile_sha256 = data.get('radio_profile_sha256')
    if radio_profile_sha256 is not None and (type(radio_profile_sha256) is not str
            or len(radio_profile_sha256) != 64 or not _HEX.fullmatch(radio_profile_sha256)):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    authority, roots, nodes = _recovery_bindings(data)
    return authority, roots, nodes, radio_profile_sha256


def validate_equipment_recovery_checkpoint(checkpoint, *, deployment_id, epoch, generation):
    authority, roots, nodes, _ = _checkpoint_bindings(checkpoint, deployment_id=deployment_id, epoch=epoch,
                                                    generation=generation)
    return authority, roots, nodes


def verify_equipment_recovery_checkpoint(checkpoint: bytes, attestation: bytes, signature: bytes, *,
                                         pinned_public_key: bytes, challenge: bytes, deployment_id: str,
                                         operation_id: str, snapshot_id: str,
                                         now: int) -> VerifiedEquipmentRecoveryCheckpoint:
    """Comprueba el reto que suministra el destino y la clave fijada fuera de la copia."""
    if (type(checkpoint) is not bytes or not 1 <= len(checkpoint) <= MAX_CHECKPOINT_BYTES
            or type(attestation) is not bytes or not 1 <= len(attestation) <= MAX_ATTESTATION_BYTES
            or type(signature) is not bytes or len(signature) != 64
            or type(pinned_public_key) is not bytes or len(pinned_public_key) != 32 or not any(pinned_public_key)
            or type(challenge) is not bytes or len(challenge) != 32 or not any(challenge)
            or not _nonzero_hex(deployment_id, 12) or not _nonzero_hex(operation_id, 32)
            or not _nonzero_hex(snapshot_id, 64) or not _counter(now)):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    try:
        Ed25519PublicKey.from_public_bytes(pinned_public_key).verify(signature, ATTESTATION_DOMAIN + attestation)
    except (InvalidSignature, ValueError):
        raise EquipmentRecoveryCheckpointError(_INVALID) from None

    head = _canonical_object(attestation, _ATTESTATION_FIELDS)
    issued, expires = head['issued_at'], head['expires_at']
    if ((head['deployment_id'], head['operation_id'], head['snapshot_id'], head['challenge']) != (
            deployment_id, operation_id, snapshot_id, challenge.hex())
            or not _nonzero_hex(head['epoch'], 32) or not _counter(head['generation'])
            or not _nonzero_hex(head['checkpoint_sha256'], 64) or type(head['pending']) is not bool
            or not _counter(issued) or not _counter(expires) or not 0 < expires - issued <= MAX_ATTESTATION_SECONDS):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    if not issued <= now < expires:
        raise EquipmentRecoveryCheckpointError('equipment_recovery_checkpoint_expired')
    if head['pending']:
        raise EquipmentRecoveryCheckpointError('equipment_recovery_checkpoint_pending')

    digest = sha256(checkpoint).hexdigest()
    if not hmac.compare_digest(digest, head['checkpoint_sha256']):
        raise EquipmentRecoveryCheckpointError(_INVALID)
    authority, roots, nodes, radio_profile_sha256 = _checkpoint_bindings(
        checkpoint, deployment_id=deployment_id, epoch=head['epoch'], generation=head['generation'])
    return VerifiedEquipmentRecoveryCheckpoint(checkpoint, digest, deployment_id, operation_id, snapshot_id,
                                               head['epoch'], head['generation'], issued, expires, authority, roots, nodes,
                                               radio_profile_sha256)
