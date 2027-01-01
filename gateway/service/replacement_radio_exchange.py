"""Separa los mensajes de incorporación de las tramas del nodo operativo."""

from __future__ import annotations

from dataclasses import dataclass
import struct
import sys
from pathlib import Path

import protocol
from identity import valid_uid
try:
    from node_replacement_ticket import COMMIT_LENGTH, ONBOARDING_ORIGIN, PERMIT_LENGTH, ROOT_ADDRESS, VERSION, Phase
except ModuleNotFoundError as error:
    if error.name != 'node_replacement_ticket':
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from server.api.node_replacement_ticket import COMMIT_LENGTH, ONBOARDING_ORIGIN, PERMIT_LENGTH, ROOT_ADDRESS, VERSION, Phase

FRAME_NODE_REPLACEMENT = 0x39
CATALOG_PHASE = 4
RELAY_CHALLENGE_PHASE = 6
NONCE_LENGTH = 16
CATALOG_HEADER = struct.Struct('<BB16sBB')
RELAY_CHALLENGE = struct.Struct('<BB16s16s')
CATALOG_CHUNK = 160
MAX_CATALOG_PARTS = 13


@dataclass(frozen=True)
class CandidateFrame:
    device_uid: str
    boot_id: int
    catalog_tag: bytes
    relay: int | None
    message: bytes
    nonce: bytes | None = None
    operation_id: str | None = None
    index: int | None = None
    total: int | None = None


@dataclass(frozen=True)
class RelayChallenge:
    relay: int
    relay_uid: str
    boot_id: int
    catalog_tag: bytes
    operation_id: str
    nonce: bytes


def decode_relay_challenge(frame, network_id, gateway_uid, security_key, active_sender):
    if (len(frame) < protocol.IDENTITY_HEADER_BYTES + protocol.CRC_BYTES
            or frame[protocol.OFF_FRAME_TYPE] != FRAME_NODE_REPLACEMENT
            or frame[protocol.OFF_NETWORK_ID] != network_id):
        raise ValueError('node_replacement_frame_invalid')
    parsed = protocol.parse_frame(frame, security_key)
    if ('error' in parsed or parsed['dest_uid'] != gateway_uid or parsed['hop_dst'] != ROOT_ADDRESS
            or parsed['dest_id'] != ROOT_ADDRESS or not 1 <= parsed['origin_id'] < ROOT_ADDRESS
            or not 1 <= parsed['hop_src'] < ROOT_ADDRESS or not 1 <= parsed['ttl'] <= 254):
        raise ValueError('node_replacement_relay_frame_invalid')
    payload = parsed['payload']
    if len(payload) != RELAY_CHALLENGE.size:
        raise ValueError('node_replacement_relay_frame_invalid')
    version, phase, operation, nonce = RELAY_CHALLENGE.unpack(payload)
    if version != VERSION or phase != RELAY_CHALLENGE_PHASE or not any(operation) or not any(nonce):
        raise ValueError('node_replacement_relay_frame_invalid')
    origin = (parsed['origin_id'], parsed['device_uid'], parsed['boot_id'])
    transmitter = (parsed['hop_src'], parsed['tx_uid'], parsed['tx_boot'])
    if not active_sender(*origin) or not active_sender(*transmitter):
        raise ValueError('node_replacement_transmitter_invalid')
    return RelayChallenge(*origin, bytes.fromhex(parsed['catalog_tag']), operation.hex(), nonce)


def decode_candidate(frame, network_id, gateway_uid, security_key):
    if (len(frame) < protocol.IDENTITY_HEADER_BYTES + protocol.CRC_BYTES
            or frame[protocol.OFF_FRAME_TYPE] != FRAME_NODE_REPLACEMENT
            or frame[protocol.OFF_NETWORK_ID] != network_id):
        raise ValueError('node_replacement_frame_invalid')
    parsed = protocol.parse_frame(frame, security_key)
    if ('error' in parsed or parsed['origin_id'] != ONBOARDING_ORIGIN
            or parsed['dest_id'] != ROOT_ADDRESS or parsed['dest_uid'] != gateway_uid
            or parsed['hop_dst'] != ROOT_ADDRESS or not 1 <= parsed['ttl'] <= 254):
        raise ValueError('node_replacement_frame_invalid')
    relay = parsed['hop_src'] or None
    uid = parsed['device_uid']
    if (not valid_uid(gateway_uid) or uid == gateway_uid or relay == ROOT_ADDRESS
            or (relay is None and (parsed['tx_uid'], parsed['tx_boot']) != (uid, parsed['boot_id']))
            or (relay is not None and parsed['tx_uid'] in (uid, gateway_uid))):
        raise ValueError('node_replacement_transmitter_invalid')
    payload = parsed['payload']
    if len(payload) < 2 or payload[0] != VERSION:
        raise ValueError('node_replacement_frame_invalid')
    catalog = bytes.fromhex(parsed['catalog_tag'])
    if payload[1] == Phase.PERMIT and len(payload) == PERMIT_LENGTH + NONCE_LENGTH:
        nonce = payload[PERMIT_LENGTH:]
        if not any(nonce):
            raise ValueError('node_replacement_nonce_invalid')
        return CandidateFrame(uid, parsed['boot_id'], catalog, relay, payload[:PERMIT_LENGTH], nonce)
    if (payload[1] == CATALOG_PHASE and CATALOG_HEADER.size < len(payload) <= CATALOG_HEADER.size + CATALOG_CHUNK):
        _, _, operation, index, total = CATALOG_HEADER.unpack_from(payload)
        content = payload[CATALOG_HEADER.size:]
        if (not any(operation) or not 0 <= index < total <= MAX_CATALOG_PARTS
                or (index < total - 1 and len(content) != CATALOG_CHUNK)):
            raise ValueError('node_replacement_fragment_invalid')
        return CandidateFrame(uid, parsed['boot_id'], catalog, relay, content,
                              operation_id=operation.hex(), index=index, total=total)
    raise ValueError('node_replacement_frame_invalid')


def build_reply(context, network_id, hop_destination, seq, ttl, payload, security_key, security_timestamp,
                *, relay_target=None):
    if (type(payload) is not bytes or len(payload) != COMMIT_LENGTH or payload[0] != VERSION
            or payload[1] not in (Phase.WELCOME, Phase.COMMIT, Phase.RELAY_ADMISSION)
            or type(hop_destination) is not int or not 0 <= hop_destination < ROOT_ADDRESS
            or type(ttl) is not int or not 1 <= ttl <= 254):
        raise ValueError('node_replacement_reply_invalid')
    if payload[1] == Phase.RELAY_ADMISSION:
        if (relay_target is None or not 1 <= relay_target[0] < ROOT_ADDRESS
                or not valid_uid(relay_target[1]) or hop_destination == ONBOARDING_ORIGIN):
            raise ValueError('node_replacement_relay_invalid')
        destination, expected_uid = relay_target
    else:
        if relay_target is not None:
            raise ValueError('node_replacement_reply_invalid')
        destination, expected_uid = ONBOARDING_ORIGIN, None
    frame = bytearray(protocol.HEADER_BYTES + len(payload))
    frame[:6] = bytes((protocol.SCHEMA_VERSION, network_id, ROOT_ADDRESS, hop_destination, ROOT_ADDRESS, destination))
    struct.pack_into('<H', frame, protocol.OFF_SEQ, seq & 0xFFFF)
    frame[protocol.OFF_FRAME_TYPE] = FRAME_NODE_REPLACEMENT
    frame[protocol.OFF_TTL] = ttl
    frame[protocol.OFF_PAYLOAD_LEN] = len(payload)
    frame[protocol.OFF_PAYLOAD:] = payload
    return protocol.identity_frame(protocol._finalize(frame, security_key, security_timestamp), context, security_key,
                                   expected_destination_uid=expected_uid)
