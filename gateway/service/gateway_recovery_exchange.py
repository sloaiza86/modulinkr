"""Tramas y mensajes firmados de recuperación de la raíz LoRa."""

from dataclasses import dataclass
from enum import IntEnum
import hashlib
import hmac
import re
import struct

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

import identity
import protocol

VERSION = 1
OPERATION = re.compile(r'[0-9a-f]{32}')
HEADER = struct.Struct('<BB16s')
INVITATION = struct.Struct('<B6s6s6s16sIII')
CHALLENGE = struct.Struct('<6sI16s')
TICKET = struct.Struct('<B6sB6s6s6s16sIII16s32s')
SIGNATURE_BYTES = 64
INVITATION_BYTES = INVITATION.size + SIGNATURE_BYTES
TICKET_BYTES = TICKET.size + SIGNATURE_BYTES
ENVELOPE_BYTES = 109
INVITATION_DOMAIN = b'ModuLinkr gateway recovery invitation v1\0'
TICKET_DOMAIN = b'ModuLinkr gateway recovery ticket v1\0'
P256_ORDER = int('ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551', 16)


class Phase(IntEnum):
    INVITATION = 1
    CHALLENGE = 2
    TICKET = 3
    ENVELOPE = 4


LENGTHS = {Phase.INVITATION: INVITATION_BYTES, Phase.CHALLENGE: CHALLENGE.size,
           Phase.TICKET: TICKET_BYTES, Phase.ENVELOPE: ENVELOPE_BYTES}


@dataclass(frozen=True)
class Invitation:
    deployment: str
    previous_gateway: str
    gateway: str
    operation: str
    generation: int
    issued: int
    expires: int


@dataclass(frozen=True)
class Challenge:
    operation: str
    node_id: int
    device_uid: str
    boot: int
    previous_gateway: str
    previous_generation: int
    nonce: bytes
    hop: int
    hop_uid: str
    hop_boot: int


def valid_operation(value):
    return isinstance(value, str) and OPERATION.fullmatch(value) is not None and value != '0' * 32


def _verify(public, body, signature, domain):
    if type(public) is not bytes or len(public) != 65 or public[0] != 4:
        raise ValueError('gateway_recovery_authority_invalid')
    r, s = int.from_bytes(signature[:32], 'big'), int.from_bytes(signature[32:], 'big')
    if not 1 <= r < P256_ORDER or not 1 <= s <= P256_ORDER // 2:
        raise ValueError('gateway_recovery_signature_invalid')
    try:
        authority = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        authority.verify(utils.encode_dss_signature(r, s), domain + body, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise ValueError('gateway_recovery_signature_invalid') from None


def verify_invitation(blob, public, *, now):
    if type(blob) is not bytes or len(blob) != INVITATION_BYTES:
        raise ValueError('gateway_recovery_invitation_invalid')
    version, deployment, old, new, operation, generation, issued, expiry = INVITATION.unpack_from(blob)
    if (version != VERSION or not all(any(uid) for uid in (deployment, old, new)) or old == new
            or not any(operation) or generation == 0 or issued == 0
            or not issued <= now < expiry or not 0 < expiry - issued <= 600):
        raise ValueError('gateway_recovery_invitation_invalid')
    _verify(public, blob[:INVITATION.size], blob[INVITATION.size:], INVITATION_DOMAIN)
    return Invitation(deployment.hex(), old.hex(), new.hex(), operation.hex(), generation, issued, expiry)


def verify_transition(invitation, public, request, ticket, envelope):
    if (type(ticket) is not bytes or len(ticket) != TICKET_BYTES
            or type(envelope) is not bytes or len(envelope) != ENVELOPE_BYTES or envelope[0] != 4):
        raise ValueError('gateway_recovery_transition_invalid')
    fields = TICKET.unpack_from(ticket)
    expected = (VERSION, bytes.fromhex(invitation.deployment), request.node_id, bytes.fromhex(request.device_uid),
                bytes.fromhex(request.previous_gateway), bytes.fromhex(invitation.gateway),
                bytes.fromhex(invitation.operation), request.previous_generation, invitation.generation,
                request.boot, request.nonce)
    if fields[:-1] != expected or not hmac.compare_digest(fields[-1], hashlib.sha256(envelope).digest()):
        raise ValueError('gateway_recovery_transition_invalid')
    _verify(public, ticket[:TICKET.size], ticket[TICKET.size:], TICKET_DOMAIN)


def payload(phase, operation, body):
    if phase not in LENGTHS or not valid_operation(operation) or type(body) is not bytes or len(body) != LENGTHS[phase]:
        raise ValueError('gateway_recovery_frame_invalid')
    return HEADER.pack(VERSION, phase, bytes.fromhex(operation)) + body


def _valid_radio_key(key):
    return type(key) is bytes and len(key) == protocol.KEY_BYTES and any(key)


def build_downlink(context, network, seq, ttl, phase, operation, body, key, timestamp, *, request=None):
    root = protocol.ADDR_GATEWAY
    if not _valid_radio_key(key) or not 1 <= ttl <= 15:
        raise ValueError('gateway_recovery_frame_invalid')
    if phase == Phase.INVITATION and request is None:
        hop = dest = protocol.ADDR_BROADCAST
        dest_uid = identity.ZERO
    elif phase in (Phase.TICKET, Phase.ENVELOPE) and request is not None and request.operation == operation:
        hop, dest, dest_uid = request.hop, request.node_id, request.device_uid
        if not (1 <= hop < root and 1 <= dest < root and identity.valid_uid(dest_uid)):
            raise ValueError('gateway_recovery_frame_invalid')
    else:
        raise ValueError('gateway_recovery_frame_invalid')
    data = payload(phase, operation, body)
    frame = bytearray(protocol.HEADER_BYTES + len(data))
    frame[:6] = bytes((protocol.SCHEMA_VERSION, network, root, hop, root, dest))
    struct.pack_into('<H', frame, protocol.OFF_SEQ, seq & 0xFFFF)
    frame[protocol.OFF_FRAME_TYPE] = protocol.FRAME_GATEWAY_RECOVERY
    frame[protocol.OFF_TTL] = ttl
    frame[protocol.OFF_PAYLOAD_LEN] = len(data)
    frame[protocol.OFF_PAYLOAD:] = data
    return protocol.identity_frame(protocol._finalize(frame, key, timestamp), context, key,
                                   expected_destination_uid=dest_uid)


def decode_challenge(frame, network, invitation, key):
    if (not _valid_radio_key(key) or len(frame) < protocol.IDENTITY_OVERHEAD
            or frame[protocol.OFF_FRAME_TYPE] != protocol.FRAME_GATEWAY_RECOVERY
            or frame[protocol.OFF_NETWORK_ID] != network):
        raise ValueError('gateway_recovery_frame_invalid')
    parsed = protocol.parse_frame(frame, key)
    root = protocol.ADDR_GATEWAY
    if ('error' in parsed or parsed['dest_uid'] != invitation.gateway or parsed['hop_dst'] != root
            or parsed['dest_id'] != root or not 1 <= parsed['origin_id'] < root
            or not 1 <= parsed['hop_src'] < root or not 1 <= parsed['ttl'] <= 15
            or len(parsed['payload']) != HEADER.size + CHALLENGE.size):
        raise ValueError('gateway_recovery_frame_invalid')
    version, phase, operation = HEADER.unpack_from(parsed['payload'])
    previous, generation, nonce = CHALLENGE.unpack_from(parsed['payload'], HEADER.size)
    if (version != VERSION or phase != Phase.CHALLENGE or operation.hex() != invitation.operation
            or not any(nonce) or not any(previous) or previous.hex() == invitation.gateway
            or generation >= invitation.generation or parsed['device_uid'] in (invitation.gateway, invitation.previous_gateway)
            or parsed['tx_uid'] in (invitation.gateway, invitation.previous_gateway)
            or ((parsed['origin_id'] == parsed['hop_src']) != (parsed['device_uid'] == parsed['tx_uid']))
            or (parsed['origin_id'] == parsed['hop_src'] and parsed['boot_id'] != parsed['tx_boot'])):
        raise ValueError('gateway_recovery_frame_invalid')
    return Challenge(invitation.operation, parsed['origin_id'], parsed['device_uid'], parsed['boot_id'],
                     previous.hex(), generation, nonce, parsed['hop_src'], parsed['tx_uid'], parsed['tx_boot'])
