"""Firma el relevo de Gateway para un reto de un nodo concreto."""

from dataclasses import dataclass
from hashlib import sha256
from secrets import token_bytes
import struct

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .node_replacement_ticket import SIGNATURE_LENGTH, sign_body


VERSION = 1
DOMAIN = b'ModuLinkr gateway recovery ticket v1\0'
ENVELOPE_DOMAIN = b'ModuLinkr gateway recovery envelope v1\0'
INVITATION_DOMAIN = b'ModuLinkr gateway recovery invitation v1\0'
INVITATION_TTL = 600
INVITATION_SCOPE = struct.Struct('<B6s6s6s16sIII')
INVITATION_LENGTH = INVITATION_SCOPE.size + SIGNATURE_LENGTH
SCOPE = struct.Struct('<B6sB6s6s6s16sIII16s')
TICKET_LENGTH = SCOPE.size + 32 + SIGNATURE_LENGTH
ENVELOPE_LENGTH = 65 + 12 + 16 + 16


@dataclass(frozen=True)
class RecoveryChallenge:
    deployment_uid: bytes
    node_id: int
    node_uid: bytes
    previous_uid: bytes
    replacement_uid: bytes
    operation_id: bytes
    previous_generation: int
    boot: int
    nonce: bytes


def _identifier(value, length):
    return type(value) is bytes and len(value) == length and any(value)


def _scope(challenge, generation):
    if (not _identifier(challenge.deployment_uid, 6)
            or not all(_identifier(uid, 6) for uid in (challenge.node_uid, challenge.previous_uid,
                                                       challenge.replacement_uid))
            or len({challenge.node_uid, challenge.previous_uid, challenge.replacement_uid}) != 3
            or type(challenge.node_id) is not int or not 1 <= challenge.node_id <= 254
            or not _identifier(challenge.operation_id, 16) or not _identifier(challenge.nonce, 16)
            or type(challenge.previous_generation) is not int or type(generation) is not int
            or not 0 <= challenge.previous_generation < generation <= 0xFFFFFFFF
            or type(challenge.boot) is not int or not 0 < challenge.boot <= 0xFFFFFFFF):
        raise ValueError('gateway_recovery_ticket_invalid')
    return SCOPE.pack(VERSION, challenge.deployment_uid, challenge.node_id, challenge.node_uid,
                      challenge.previous_uid, challenge.replacement_uid, challenge.operation_id,
                      challenge.previous_generation, generation, challenge.boot, challenge.nonce)


def _authority(private_key):
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
        raise ValueError('gateway_recovery_authority_invalid')


def sign_invitation(private_key, *, deployment_uid, previous_uid, replacement_uid, operation_id, generation,
                    issued_at, expires_at):
    _authority(private_key)
    if (not all(_identifier(uid, 6) for uid in (deployment_uid, previous_uid, replacement_uid))
            or previous_uid == replacement_uid or not _identifier(operation_id, 16)
            or type(generation) is not int or not 1 <= generation <= 0xFFFFFFFF
            or type(issued_at) is not int or type(expires_at) is not int
            or not 0 < issued_at < expires_at <= 0xFFFFFFFF or expires_at - issued_at > INVITATION_TTL):
        raise ValueError('gateway_recovery_invitation_invalid')
    invitation = INVITATION_SCOPE.pack(VERSION, deployment_uid, previous_uid, replacement_uid, operation_id, generation,
                                       issued_at, expires_at)
    return sign_body(private_key, INVITATION_DOMAIN, invitation)


def sign(private_key, challenge: RecoveryChallenge, generation: int, envelope_hash: bytes) -> bytes:
    _authority(private_key)
    scope = _scope(challenge, generation)
    if not _identifier(envelope_hash, 32):
        raise ValueError('gateway_recovery_ticket_invalid')
    return sign_body(private_key, DOMAIN, scope + envelope_hash)


def seal(private_key, recipient, challenge: RecoveryChallenge, generation: int, radio_key: bytes):
    _authority(private_key)
    scope = _scope(challenge, generation)
    if not _identifier(radio_key, 16):
        raise ValueError('gateway_recovery_radio_key_invalid')
    if type(recipient) is not bytes or len(recipient) != 65 or recipient[0] != 4:
        raise ValueError('gateway_recovery_recipient_invalid')
    try:
        recipient_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), recipient)
    except ValueError:
        raise ValueError('gateway_recovery_recipient_invalid') from None
    ephemeral = ec.generate_private_key(ec.SECP256R1())
    public = ephemeral.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)
    shared = ephemeral.exchange(ec.ECDH(), recipient_key)
    context = ENVELOPE_DOMAIN + scope
    key = HKDF(algorithm=hashes.SHA256(), length=16, salt=challenge.nonce, info=context).derive(shared)
    nonce = token_bytes(12)
    envelope = public + nonce + AESGCM(key).encrypt(nonce, radio_key, context + public)
    return sign_body(private_key, DOMAIN, scope + sha256(envelope).digest()), envelope
