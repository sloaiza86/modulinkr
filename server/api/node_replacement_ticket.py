"""Codifica y verifica permisos de reemplazo sin acceder a claves en disco."""

from dataclasses import dataclass
from enum import IntEnum
import struct

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils


ONBOARDING_ORIGIN = 0
ROOT_ADDRESS = 255
VERSION = 1
MAX_TTL = 600
MAX_PAYLOAD = 184
SIGNATURE_LENGTH = 64
DOMAIN = b'ModuLinkr node replacement ticket v1\0'
P256_ORDER = int('ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551', 16)
COMMON = struct.Struct('<BB6s6sB6s6s16sIII32s')
COMMIT_FIELDS = struct.Struct('<I8s16s')
PERMIT_LENGTH = COMMON.size + SIGNATURE_LENGTH
COMMIT_LENGTH = COMMON.size + COMMIT_FIELDS.size + SIGNATURE_LENGTH


class TicketError(ValueError):
    pass


class Phase(IntEnum):
    PERMIT = 1
    COMMIT = 2
    WELCOME = 3
    RELAY_ADMISSION = 5
    MQTT_PREPARE = 7


@dataclass(frozen=True)
class BootChallenge:
    boot_id: int
    catalog_tag: bytes
    nonce: bytes


@dataclass(frozen=True)
class Claims:
    phase: Phase
    deployment_uid: bytes
    gateway_uid: bytes
    origin: int
    previous_uid: bytes
    candidate_uid: bytes
    operation_id: bytes
    generation: int
    issued_at: int
    expires_at: int
    config_hash: bytes
    evidence: BootChallenge | None = None


def _uint32(value):
    return type(value) is int and 0 < value <= 0xFFFFFFFF


def _bytes(value, length, *, nonzero=True):
    return type(value) is bytes and len(value) == length and (not nonzero or any(value))


def _validate(claims):
    if (not isinstance(claims.phase, Phase)
            or not all(_bytes(uid, 6) for uid in (claims.deployment_uid, claims.gateway_uid,
                                                claims.previous_uid, claims.candidate_uid))
            or len({claims.gateway_uid, claims.previous_uid, claims.candidate_uid}) != 3
            or type(claims.origin) is not int or not 1 <= claims.origin <= 254
            or not _bytes(claims.operation_id, 16)
            or not all(_uint32(value) for value in (claims.generation, claims.issued_at, claims.expires_at))
            or not 0 < claims.expires_at - claims.issued_at <= MAX_TTL
            or not _bytes(claims.config_hash, 32, nonzero=False)):
        raise TicketError('node_replacement_ticket_invalid')
    evidence = claims.evidence
    if claims.phase == Phase.PERMIT:
        if evidence is not None:
            raise TicketError('node_replacement_ticket_invalid')
    elif (not isinstance(evidence, BootChallenge)
          or not _uint32(evidence.boot_id)
          or not _bytes(evidence.catalog_tag, 8, nonzero=False)
          or not _bytes(evidence.nonce, 16)):
        raise TicketError('node_replacement_ticket_invalid')


def sign(private_key, claims):
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
        raise TicketError('node_replacement_authority_invalid')
    _validate(claims)
    encoded = COMMON.pack(VERSION, claims.phase, claims.deployment_uid, claims.gateway_uid,
                          claims.origin, claims.previous_uid, claims.candidate_uid, claims.operation_id,
                          claims.generation, claims.issued_at, claims.expires_at, claims.config_hash)
    if claims.evidence is not None:
        evidence = claims.evidence
        encoded += COMMIT_FIELDS.pack(evidence.boot_id, evidence.catalog_tag, evidence.nonce)
    return sign_body(private_key, DOMAIN, encoded)


def sign_body(private_key, domain, body):
    der = private_key.sign(domain + body, ec.ECDSA(hashes.SHA256()))
    first, second = utils.decode_dss_signature(der)
    second = min(second, P256_ORDER - second)
    return body + first.to_bytes(32, 'big') + second.to_bytes(32, 'big')


def verify(public_key, packet, *, deployment_uid, gateway_uid, now):
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.SECP256R1):
        raise TicketError('node_replacement_authority_invalid')
    if type(packet) is not bytes or len(packet) not in (PERMIT_LENGTH, COMMIT_LENGTH) or packet[0] != VERSION:
        raise TicketError('node_replacement_ticket_invalid')
    lengths = {Phase.PERMIT: PERMIT_LENGTH, Phase.COMMIT: COMMIT_LENGTH,
               Phase.WELCOME: COMMIT_LENGTH, Phase.RELAY_ADMISSION: COMMIT_LENGTH,
               Phase.MQTT_PREPARE: COMMIT_LENGTH}
    if lengths.get(packet[1]) != len(packet):
        raise TicketError('node_replacement_ticket_invalid')

    body, signature = packet[:-SIGNATURE_LENGTH], packet[-SIGNATURE_LENGTH:]
    first, second = int.from_bytes(signature[:32], 'big'), int.from_bytes(signature[32:], 'big')
    if not 1 <= first < P256_ORDER or not 1 <= second <= P256_ORDER // 2:
        raise TicketError('node_replacement_signature_invalid')
    try:
        public_key.verify(utils.encode_dss_signature(first, second), DOMAIN + body, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise TicketError('node_replacement_signature_invalid') from None

    _, phase, *fields = COMMON.unpack_from(body)
    evidence = BootChallenge(*COMMIT_FIELDS.unpack_from(body, COMMON.size)) if phase != Phase.PERMIT else None
    claims = Claims(Phase(phase), *fields, evidence)
    _validate(claims)
    if (claims.deployment_uid, claims.gateway_uid) != (deployment_uid, gateway_uid):
        raise TicketError('node_replacement_scope_mismatch')
    if not _uint32(now) or not claims.issued_at <= now < claims.expires_at:
        raise TicketError('node_replacement_ticket_expired')
    return claims
