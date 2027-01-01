"""Sobres autenticados compartidos por LoRa, distribuidores y MQTT."""
from dataclasses import dataclass
import hashlib
import hmac
import struct

CONTROL, DATA, RESULT = 0x32, 0x33, 0x34
PROBE, AUTHORIZE, ORIGINAL, MAP, INSTALL, REPORT_ACK, SERVE, PREPARE, ACTIVATE, RELEASE, CANCEL, REPORT = range(12)
ACCEPTED, INVALID, BUSY, STORAGE_ERROR, NO_IMAGE, CAPACITY, EXPIRED = range(7)
DOMAIN = b'ModuLinkr firmware network v1'
PREFIX = struct.Struct('<BBII6sB')
MAX_WIRE, MAP_PAGE, MAX_LEASE = 224, 96, 600


def valid_path(path):
    return (isinstance(path, (list, tuple)) and 0 < len(path) <= 16
            and all(type(n) is int and 1 <= n <= 255 for n in path)
            and len(set(path)) == len(path) and 255 not in path[1:-1])


def tag(key, deployment, data):
    if not isinstance(key, bytes) or len(key) != 16 or len(bytes.fromhex(deployment)) != 6:
        raise ValueError('firmware_network_key_invalid')
    return hmac.new(key, DOMAIN + bytes.fromhex(deployment) + data, hashlib.sha256).digest()[:16]


@dataclass(frozen=True)
class Message:
    op: int
    request_id: int
    expires: int
    uid: str
    path: list
    body: bytes


def encode(key, deployment, op, request_id, expires, uid, path, body=b''):
    if (type(op) is not int or not 0 <= op <= 255 or op & 127 > REPORT
            or type(request_id) is not int or not 0 < request_id <= 0xffffffff
            or type(expires) is not int or not 0 < expires <= 0xffffffff
            or not valid_path(path) or len(bytes.fromhex(uid)) != 6 or not isinstance(body, bytes)):
        raise ValueError('firmware_network_message_invalid')
    raw = PREFIX.pack(1, op, request_id, expires, bytes.fromhex(uid), len(path)) + bytes(path) + body
    if len(raw) + 16 > MAX_WIRE:
        raise ValueError('firmware_network_message_too_large')
    return raw + tag(key, deployment, raw)


def decode(key, deployment, raw):
    if not isinstance(raw, bytes) or not PREFIX.size + 17 <= len(raw) <= MAX_WIRE:
        raise ValueError('firmware_network_length_invalid')
    version, op, request_id, expires, uid, count = PREFIX.unpack_from(raw)
    if version != 1 or op & 127 > REPORT or not request_id or not expires or not any(uid) or not 1 <= count <= 16 or PREFIX.size + count + 16 > len(raw):
        raise ValueError('firmware_network_header_invalid')
    path = list(raw[PREFIX.size:PREFIX.size+count])
    if not valid_path(path) or not hmac.compare_digest(tag(key, deployment, raw[:-16]), raw[-16:]):
        raise ValueError('firmware_network_authentication_failed')
    return Message(op, request_id, expires, uid.hex(), path, raw[PREFIX.size+count:-16])
