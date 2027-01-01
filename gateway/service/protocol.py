#!/usr/bin/env python3
"""Protocolo LoRa 4.0 del gateway, con identidad física por salto.

parse_frame acepta únicamente el contrato de radio vigente. Los builders
utilizan una representación intermedia de payload de once bytes de cabecera;
identity_frame incorpora la identidad y el cifrado final antes de transmitir.
_decode_payload_frame es un decodificador interno de esa representación.
También se definen los identificadores del idioma del enlace serie con la radio.
"""

from __future__ import annotations

import re
import struct
import unicodedata
import modbus_command
from typing import Optional


OLED_DEFAULT_LOCALE = "es"
OLED_LOCALES = frozenset(("es", "en", "ca", "ca-valencia", "eu", "gl", "oc-aranes"))


def valid_gateway_name(value: object) -> bool:
    return (isinstance(value, str) and 0 < len(value.strip()) <= 80
            and all(unicodedata.category(char) not in ('Cc', 'Cs', 'Zp', 'Zl')
                    and unicodedata.bidirectional(char) not in ('LRO', 'RLO', 'LRE', 'RLE', 'PDF', 'LRI', 'RLI', 'FSI', 'PDI')
                    for char in value))


def valid_oled_locale(value: object) -> bool:
    return isinstance(value, str) and value in OLED_LOCALES


def toa_ms(length: int, sf: int = 7, bw_khz: int = 125,
           cr_index: int = 0, preamble: int = 8) -> int:
    """Time-on-Air en ms (techo) de una trama LoRa de `length` bytes.
    Fórmula de Semtech: cabecera explícita, CRC PHY, LDRO con SF>=11 a
    125 kHz. Es la misma cuenta que hace el nodo en lora.cpp."""
    de = 1 if (sf >= 11 and bw_khz == 125) else 0
    cr = cr_index + 1
    num = 8 * length - 4 * sf + 28 + 16
    den = 4 * (sf - 2 * de)
    nsym = 8 + (((num + den - 1) // den) * (cr + 4) if num > 0 else 0)
    tsym_ms = float(1 << sf) / bw_khz
    return int((preamble + 4.25 + nsym) * tsym_ms) + 1


# ----- CRC16 Modbus RTU (polinomio 0xA001, init 0xFFFF, sin reflexión) -----

def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


# ----- Constantes del protocolo (frame-format.md) -----

SCHEMA_VERSION = 0x3B          # representación interna, nunca emitida directamente
SCHEMA_MAJOR_MASK = 0xF0

HEADER_BYTES = 11
CRC_BYTES = 2
OVERHEAD = HEADER_BYTES + CRC_BYTES  # 13

# Seguridad de la interfaz aire (v2.2, spec §14). Trama con security ON:
# cabecera (claro) + sec_ts (4 B LE, claro) + ciphertext + MIC (4 B) + CRC.
SEC_TS_BYTES = 4
MIC_BYTES = 4
SEC_ENVELOPE = SEC_TS_BYTES + MIC_BYTES        # +8 B por trama
SEC_OVERHEAD = OVERHEAD + SEC_ENVELOPE         # 21 B fijos
OFF_SEC_TS = 11        # sec_ts, solo con security ON
OFF_SEC_PAYLOAD = 15   # ciphertext, solo con security ON
KEY_BYTES = 16         # AES-128
NONCE_BYTES = 13       # CCM con L = 2 (spec §14.3)
SEC_SALT_MAX = 0x40000000    # sec_ts < esto = salt de emisor sin hora (§14.4)
SEC_FRESHNESS_WINDOW_S = 300  # frescura de tramas de control (§14.5)

# Offsets de la cabecera fija (frame-format.md §1.4).
OFF_SCHEMA      = 0
OFF_NETWORK_ID  = 1
OFF_HOP_SRC     = 2
OFF_HOP_DST     = 3
OFF_ORIGIN_ID   = 4
OFF_DEST_ID     = 5
OFF_SEQ         = 6   # uint16 LE en 6..7
OFF_FRAME_TYPE  = 8
OFF_TTL         = 9
OFF_PAYLOAD_LEN = 10
OFF_PAYLOAD     = 11

# Direcciones especiales (§1.5).
ADDR_BROADCAST = 0x00
ADDR_GATEWAY   = 0xFF

# Tipos de trama (§1.6).
FRAME_TELEMETRY_ROUTE = 0x25
FRAME_SN_ROUTE_REQUEST = 0x26
FRAME_SN_ROUTE_OFFER = 0x27
FRAME_TELEMETRY     = 0x00
FRAME_ACK           = 0x01
FRAME_HEARTBEAT     = 0x02
FRAME_ALARM         = 0x03
FRAME_NODE_REGISTER = 0x04
FRAME_WELCOME       = 0x05
FRAME_MODBUS_DEBUG  = 0x06
FRAME_NODE_HEALTH   = 0x07
FRAME_CONFIG_PUSH   = 0x13
FRAME_CONFIG_ACK    = 0x14
FRAME_CONFIG_COMMIT = 0x15
FRAME_CONFIG_RESULT = 0x16
FRAME_CONFIG_GET    = 0x17
FRAME_CONFIG_DATA   = 0x18
FRAME_FW_STATUS     = 0x1B
FRAME_FW_INSTALL    = 0x1C
FRAME_FW_REPORT = 0x2A
FRAME_FW_REPORT_ACK = 0x2B
FRAME_FW_RESULT     = 0x1D
FRAME_FW_NETWORK_CONTROL = 0x32
FRAME_FW_NETWORK_DATA = 0x33
FRAME_GATEWAY_RECOVERY = 0x3A
FRAME_FW_NETWORK_RESULT = 0x34
FRAME_QUIET         = 0x1E
FRAME_FW_BCAST_OFFER = 0x1F
FRAME_FW_BCAST_DATA  = 0x20
FRAME_FW_BCAST_POLL  = 0x21
FRAME_FW_BCAST_MAP   = 0x22
# Sondeo de disponibilidad (v4.1, §22).
FRAME_NODE_PING      = 0x23
FRAME_NODE_PONG      = 0x24
FRAME_MODBUS_WRITE = 0x2C
FRAME_MODBUS_WRITE_RESULT = 0x2D
FRAME_MODBUS_RAW = 0x35
FRAME_MODBUS_RAW_RESULT = 0x36
FRAME_MODBUS_RAW_QUERY = 0x37
FRAME_MODBUS_RAW_READY = 0x38
FRAME_NODE_MAINTENANCE = 0x28
FRAME_NODE_MAINTENANCE_RESULT = 0x29

# Para qué se pregunta, y qué contesta el nodo.
PROBE_CONFIG_WRITE = 0x01
PROBE_CONFIG_READ  = 0x02
PROBE_FIRMWARE     = 0x03

PROBE_READY = 0x00
PROBE_BUSY  = 0x01
PROBE_BUSY_REASON_LABELS = {
    0x00: 'ninguno',
    0x01: 'esta bajando una imagen',
    0x02: 'tiene una configuracion a medias',
    0x03: 'no tiene la hora sincronizada',
    0x04: 'tiene una imagen o configuracion a prueba',
}
FRAME_BEACON        = 0x10
FRAME_SN_REQUEST    = 0x11
FRAME_SN_OFFER      = 0x12

FRAME_TYPE_NAMES = {
    FRAME_FW_NETWORK_CONTROL: 'FW_NETWORK_CONTROL',
    FRAME_FW_NETWORK_DATA: 'FW_NETWORK_DATA',
    FRAME_GATEWAY_RECOVERY: 'GATEWAY_RECOVERY',
    FRAME_FW_NETWORK_RESULT: 'FW_NETWORK_RESULT',
    FRAME_MODBUS_WRITE: "MODBUS_WRITE",
    FRAME_MODBUS_WRITE_RESULT: "MODBUS_WRITE_RESULT",
    FRAME_MODBUS_RAW: "MODBUS_RAW",
    FRAME_MODBUS_RAW_RESULT: "MODBUS_RAW_RESULT",
    FRAME_MODBUS_RAW_QUERY: "MODBUS_RAW_QUERY",
    FRAME_MODBUS_RAW_READY: "MODBUS_RAW_READY",
    FRAME_NODE_MAINTENANCE: 'NODE_MAINTENANCE',
    FRAME_NODE_MAINTENANCE_RESULT: 'NODE_MAINTENANCE_RESULT',
    FRAME_TELEMETRY_ROUTE: 'TELEMETRY_ROUTE',
    FRAME_SN_ROUTE_REQUEST: 'SN_ROUTE_REQUEST',
    FRAME_SN_ROUTE_OFFER: 'SN_ROUTE_OFFER',
    FRAME_TELEMETRY:     'TELEMETRY',
    FRAME_ACK:           'ACK',
    FRAME_HEARTBEAT:     'HEARTBEAT',
    FRAME_ALARM:         'ALARM',
    FRAME_NODE_REGISTER: 'NODE_REGISTER',
    FRAME_WELCOME:       'WELCOME',
    FRAME_MODBUS_DEBUG:  'MODBUS_DEBUG',
    FRAME_NODE_HEALTH:   'NODE_HEALTH',
    FRAME_CONFIG_PUSH:   'CONFIG_PUSH',
    FRAME_CONFIG_ACK:    'CONFIG_ACK',
    FRAME_CONFIG_COMMIT: 'CONFIG_COMMIT',
    FRAME_CONFIG_RESULT: 'CONFIG_RESULT',
    FRAME_CONFIG_GET:    'CONFIG_GET',
    FRAME_CONFIG_DATA:   'CONFIG_DATA',
    FRAME_FW_STATUS:     'FW_STATUS',
    FRAME_FW_INSTALL:    'FW_INSTALL',
    FRAME_FW_REPORT: 'FW_REPORT',
    FRAME_FW_REPORT_ACK: 'FW_REPORT_ACK',
    FRAME_FW_RESULT:     'FW_RESULT',
    FRAME_QUIET:         'QUIET',
    FRAME_NODE_PING:     'NODE_PING',
    FRAME_NODE_PONG:     'NODE_PONG',
    FRAME_FW_BCAST_OFFER: 'FW_BCAST_OFFER',
    FRAME_FW_BCAST_DATA:  'FW_BCAST_DATA',
    FRAME_FW_BCAST_POLL:  'FW_BCAST_POLL',
    FRAME_FW_BCAST_MAP:   'FW_BCAST_MAP',
    FRAME_BEACON:        'BEACON',
    FRAME_SN_REQUEST:    'SN_REQUEST',
    FRAME_SN_OFFER:      'SN_OFFER',
}

# Estados Modbus del byte st[] (spec §3.1, nibble bajo).
MODBUS_STATUS_NAMES = {
    0x0: 'ok',
    0x1: 'timeout',
    0x2: 'crc_error',
    0x3: 'exception',
    0x4: 'invalid_response',
    0x5: 'short_response',
    0x6: 'not_initialized',
    0x7: 'invalid_value',
}

# Status de ACK (§4.2).
ACK_OK              = 0x00
ACK_CRC_ERROR       = 0x01
# Motivo del fallo de radio reportado en NODE_HEALTH (spec §16.1).
HEALTH_FAULT_NONE      = 0x00
HEALTH_FAULT_TX_MUTE   = 0x01
HEALTH_FAULT_RX_SILENT = 0x02

HEALTH_FAULT_NAMES = {
    HEALTH_FAULT_NONE:      'ninguno',
    HEALTH_FAULT_TX_MUTE:   'transmisor mudo',
    HEALTH_FAULT_RX_SILENT: 'receptor mudo',
}

HEALTH_RECOVERY_CAUSES = {
    1: 'tx_completion_timeout', 2: 'rx_rearm_failed', 3: 'tx_pending_count',
    4: 'tx_pending_timeout', 5: 'rx_silent', 6: 'unspecified',
}
HEALTH_RESET_OUTCOMES = {1: 'deferred', 2: 'not_sent', 3: 'sent', 4: 'boot_observed'}

# Modo de depuración Modbus vigente en el nodo (node-config.md §5). Viaja en
# NODE_HEALTH desde v3.4 para que el visor pueda decir cuál está activo, y en
# particular distinguir un bus limpio de una traza apagada.
MB_DEBUG_NAMES = {
    0: 'off',
    1: 'errors_last',
    2: 'errors_each',
    3: 'all_last',
    4: 'all_each',
}

# Veredictos de CONFIG_RESULT (spec §17.4).
CFG_RESULT_NAMES = {
    0: 'aplicado',
    1: 'sha no coincide',
    2: 'faltan fragmentos',
    3: 'config invalido',
    4: 'sin transferencia',
    5: 'fallo de escritura',
    6: 'demasiado grande',
}

# Estados del FW_STATUS (spec §18.3).
FW_ACCEPTED  = 0
FW_REJECTED  = 4
FW_ERROR     = 5
FW_STATE_NAMES = {
    FW_ACCEPTED:  'aceptada',
    FW_REJECTED:  'rechazada',
    FW_ERROR:     'error',
}

# Veredictos del FW_RESULT (spec §18.5). El 5 (instalando) es de paso: el nodo
# lo emite justo antes de reiniciar, y el veredicto de verdad llega después.
FW_CONFIRMED = 0
FW_INSTALLING = 5

FW_RESULT_NAMES = {
    0: 'confirmada',
    1: 'sin imagen',
    2: 'sha no coincide',
    3: 'fallo marcando el arranque',
    4: 'revertida',
    5: 'instalando',
    6: 'radio no preparada; imagen conservada',
    7: 'firma de publicación no válida',
}

ACK_SCHEMA_MISMATCH = 0x02
ACK_UNKNOWN_NODE    = 0x03
ACK_DECODE_ERROR    = 0x04
ACK_OK_VIA_NBIOT    = 0x05

ACK_STATUS_NAMES = {
    ACK_OK:              'OK',
    ACK_CRC_ERROR:       'CRC_ERROR',
    ACK_SCHEMA_MISMATCH: 'SCHEMA_MISMATCH',
    ACK_UNKNOWN_NODE:    'UNKNOWN_NODE',
    ACK_DECODE_ERROR:    'DECODE_ERROR',
    ACK_OK_VIA_NBIOT:    'OK_VIA_NBIOT',
}


def addr_name(addr: int) -> str:
    if addr == ADDR_GATEWAY:
        return 'GW'
    if addr == ADDR_BROADCAST:
        return '*'
    return str(addr)


# ----- Seguridad de la interfaz aire (v2.2, spec §14) -----

def _aesccm(key: bytes):
    """Instancia AESCCM con MIC de 4 B. Import perezoso: el paquete
    `cryptography` solo es necesario con seguridad activa."""
    from cryptography.hazmat.primitives.ciphers.aead import AESCCM
    return AESCCM(key, tag_length=MIC_BYTES)


def build_nonce(header: bytes, sec_ts: int) -> bytes:
    """Nonce CCM de 13 B (spec §14.3): network | origin | dest | type |
    seq (2 LE) | sec_ts (4 LE) | hop_src | pad (2). El hop_src distingue a
    los transmisores de una misma trama: cada salto re-cifra con su nonce."""
    return bytes([
        header[OFF_NETWORK_ID],
        header[OFF_ORIGIN_ID],
        header[OFF_DEST_ID],
        header[OFF_FRAME_TYPE],
        header[OFF_SEQ], header[OFF_SEQ + 1],
    ]) + struct.pack('<I', sec_ts & 0xFFFFFFFF) + bytes([
        header[OFF_HOP_SRC], 0x00, 0x00,
    ])


def build_aad(header: bytes, sec_ts: int) -> bytes:
    """AAD de 15 B (spec §14.3): cabecera con los campos mutables por salto
    a cero (hop_src, hop_dst, ttl) + sec_ts. Autentica los campos
    inmutables extremo a extremo a través de cualquier número de saltos."""
    aad = bytearray(header[:HEADER_BYTES])
    aad[OFF_HOP_SRC] = 0x00
    aad[OFF_HOP_DST] = 0x00
    aad[OFF_TTL] = 0x00
    return bytes(aad) + struct.pack('<I', sec_ts & 0xFFFFFFFF)


def _finalize_secure(frame: bytearray, key: bytes, sec_ts: int) -> bytes:
    """Cifra y firma una trama en claro ya serializada (cabecera + payload,
    sin CRC) y devuelve la trama v2.2 completa: cabecera + sec_ts +
    ciphertext + MIC + CRC (spec §14.2). payload_length sigue siendo la
    longitud del payload en claro (CCM no añade padding)."""
    header = bytes(frame[:HEADER_BYTES])
    plain = bytes(frame[HEADER_BYTES:])
    nonce = build_nonce(header, sec_ts)
    aad = build_aad(header, sec_ts)
    # AESCCM.encrypt devuelve ciphertext || MIC, exactamente el orden del
    # sobre en el aire.
    ct_mic = _aesccm(key).encrypt(nonce, plain, aad)
    out = bytearray(header)
    out += struct.pack('<I', sec_ts & 0xFFFFFFFF)
    out += ct_mic
    out += struct.pack('<H', crc16_modbus(out))
    return bytes(out)


# ----- Parseo de trama entrante -----

def _decode_payload_frame(frame: bytes, key: Optional[bytes] = None) -> dict:
    """Valida la representación interna antes de interpretar el tipo de mensaje.

    Con una longitud coherente se informa de crc_ok. Los rechazos incluyen
    error y, si falla la autenticación, mic_fail. La identidad de la trama
    de radio se comprueba por separado en parse_frame.
    """

    min_len = SEC_OVERHEAD if key else OVERHEAD
    if len(frame) < min_len:
        return {'error': f'trama corta ({len(frame)} bytes, min {min_len})'}

    schema_version = frame[OFF_SCHEMA]
    network_id     = frame[OFF_NETWORK_ID]
    hop_src        = frame[OFF_HOP_SRC]
    hop_dst        = frame[OFF_HOP_DST]
    origin_id      = frame[OFF_ORIGIN_ID]
    dest_id        = frame[OFF_DEST_ID]
    seq            = struct.unpack_from('<H', frame, OFF_SEQ)[0]
    frame_type     = frame[OFF_FRAME_TYPE]
    ttl            = frame[OFF_TTL]
    payload_length = frame[OFF_PAYLOAD_LEN]

    envelope = SEC_ENVELOPE if key else 0
    expected_total = HEADER_BYTES + envelope + payload_length + CRC_BYTES
    if len(frame) != expected_total:
        return {'error': f'payload_length={payload_length} no cuadra '
                         f'(total={len(frame)} esperado={expected_total}'
                         f'{", security ON" if key else ""})'}

    crc_off = expected_total - CRC_BYTES
    crc_received = struct.unpack_from('<H', frame, crc_off)[0]
    crc_computed = crc16_modbus(frame[:crc_off])
    crc_ok = crc_received == crc_computed

    out = {
        'schema_version':  schema_version,
        'schema_str':      f'{(schema_version >> 4) & 0xF}.{schema_version & 0xF}',
        'network_id':      network_id,
        'hop_src':         hop_src,
        'hop_dst':         hop_dst,
        'origin_id':       origin_id,
        'dest_id':         dest_id,
        'seq':             seq,
        'frame_type':      frame_type,
        'frame_type_name': FRAME_TYPE_NAMES.get(frame_type, f'UNKNOWN(0x{frame_type:02X})'),
        'ttl':             ttl,
        'payload_length':  payload_length,
        'crc_received':    crc_received,
        'crc_computed':    crc_computed,
        'crc_ok':          crc_ok,
    }

    if not crc_ok:
        out['error'] = 'CRC invalido'
        return out

    if (schema_version & SCHEMA_MAJOR_MASK) != (SCHEMA_VERSION & SCHEMA_MAJOR_MASK):
        out['error'] = (f'schema {out["schema_str"]} incompatible '
                        f'(major esperado {(SCHEMA_VERSION >> 4) & 0xF})')
        return out

    if key:
        # La representación interna puede conservar el contenido cifrado.
        sec_ts = struct.unpack_from('<I', frame, OFF_SEC_TS)[0]
        out['sec_ts'] = sec_ts
        nonce = build_nonce(frame, sec_ts)
        aad = build_aad(frame, sec_ts)
        ct_mic = frame[OFF_SEC_PAYLOAD:OFF_SEC_PAYLOAD + payload_length + MIC_BYTES]
        try:
            payload = _aesccm(key).decrypt(nonce, bytes(ct_mic), aad)
        except Exception:
            out['error'] = 'MIC invalido'
            out['mic_fail'] = True
            return out
    else:
        payload = frame[OFF_PAYLOAD:OFF_PAYLOAD + payload_length]
    out['payload'] = payload

    return _decode_message(out)


def _decode_message(out: dict) -> dict:
    frame_type = out['frame_type']
    payload = out['payload']
    payload_length = out['payload_length']
    if frame_type in (FRAME_TELEMETRY_ROUTE, FRAME_TELEMETRY):
        return _decode_telemetry(out)

    elif frame_type == FRAME_ACK:
        if payload_length != 3:
            out['error'] = f'ACK payload_length={payload_length}, esperado 3'
            return out
        out['ack_seq'] = struct.unpack_from('<H', payload, 0)[0]
        out['ack_status'] = payload[2]

    elif frame_type == FRAME_HEARTBEAT:
        # Solo el supernodo añade el estado de NB-IoT y MQTT al tiempo de aire.
        if payload_length not in (4, 6):
            out['error'] = f'HEARTBEAT payload_length={payload_length}, esperado 4 o 6'
            return out
        if payload_length >= 4:
            out['tx_ms'] = struct.unpack_from('<I', payload, 0)[0]
        if payload_length == 6:
            out['nb_flags'] = payload[4]
            out['nb_csq'] = payload[5]

    elif frame_type == FRAME_BEACON:
        if payload_length != 7:
            out['error'] = f'BEACON payload_length={payload_length}, esperado 7'
            return out
        out['hop_count'] = payload[0]
        out['parent'] = payload[1]
        out['flags'] = payload[2]
        out['epoch'] = struct.unpack_from('<I', payload, 3)[0]

    elif frame_type == FRAME_NODE_REGISTER:
        if payload_length < 3:
            out['error'] = (f'NODE_REGISTER payload_length={payload_length}, '
                            f'esperado >= 3')
            return out
        out['frag_idx'] = payload[0]
        out['frag_total'] = payload[1]
        out['catalog_frag'] = payload[2:]
        if out['frag_total'] == 0 or out['frag_idx'] >= out['frag_total']:
            out['error'] = (f'NODE_REGISTER frag {out["frag_idx"]}/'
                            f'{out["frag_total"]} incoherente')
            return out

    elif frame_type == FRAME_WELCOME:
        if payload_length != 5:
            out['error'] = f'WELCOME payload_length={payload_length}, esperado 5'
            return out
        out['epoch'] = struct.unpack_from('<I', payload, 0)[0]
        out['welcome_status'] = payload[4]

    elif frame_type == FRAME_MODBUS_DEBUG:
        return _decode_modbus_debug(out)

    elif frame_type in (FRAME_CONFIG_ACK, FRAME_CONFIG_RESULT, FRAME_CONFIG_DATA):
        return _decode_config_response(out)

    elif frame_type in (FRAME_FW_STATUS, FRAME_FW_REPORT, FRAME_FW_RESULT):
        return _decode_firmware_response(out)

    elif frame_type == FRAME_NODE_HEALTH:
        return _decode_node_health(out)

    elif frame_type == FRAME_MODBUS_WRITE_RESULT:
        try:
            n = payload[0] if payload else 0
            path = list(payload[1:1+n])
            if (n > 16 or len(path) != n
                    or not modbus_command.valid_path(path, out['origin_id'], out['dest_id'])
                    or len(path) < 2 or path[-2] != out['hop_src']):
                raise ValueError('Recorrido del resultado inválido.')
            out['write_result'] = modbus_command.decode_result(payload[1+n:])
            out['write_path'] = path
        except ValueError as exc:
            out['error'] = str(exc)
            return out

    elif frame_type == FRAME_MODBUS_RAW_READY:
        origin_id = out['origin_id']
        if (len(payload) != 12 or not 1 <= origin_id <= 254 or out['hop_src'] != origin_id
                or out['hop_dst'] != ADDR_GATEWAY or out['dest_id'] != ADDR_GATEWAY):
            out['error'] = 'raw_ready_invalid'
            return out
    elif frame_type == FRAME_MODBUS_RAW_RESULT:
        if not payload:
            out['error'] = 'raw_path_invalid'
            return out
        count = payload[0]
        path = list(payload[1:1 + count])
        if (not 2 <= count <= 16 or not modbus_command.valid_path(path, out['origin_id'], out['dest_id'])
                or path[-2] != out['hop_src'] or not 13 <= len(payload) - 1 - count <= 140):
            out['error'] = 'raw_path_invalid'
            return out
        out['raw_path'] = path
        out['raw_fragment'] = payload[1 + count:]

    elif frame_type == FRAME_NODE_MAINTENANCE_RESULT:
        if payload_length != 32:
            out['error'] = 'NODE_MAINTENANCE_RESULT: longitud incorrecta'
            return out
        values = struct.unpack('<IBBIBBIIIII', payload)
        out['maintenance'] = dict(zip(('id', 'action', 'status', 'counters_since',
            'fault', 'reset_reason', 'boots', 'probes', 'reinits', 'resets', 'reboots'), values))

    elif frame_type == FRAME_NODE_PONG:
        if payload_length != 4:
            out['error'] = f'NODE_PONG payload_length={payload_length}, expected=4'
            return out
        request_id, verdict, reason = struct.unpack('<HBB', payload)
        if (verdict not in (PROBE_READY, PROBE_BUSY) or reason not in PROBE_BUSY_REASON_LABELS
                or (verdict == PROBE_READY) != (reason == 0)):
            out['error'] = f'NODE_PONG invalid verdict={verdict} reason={reason}'
            return out
        out['probe_req'] = request_id
        out['probe_ready'] = verdict == PROBE_READY
        out['probe_motivo'] = reason
        out['probe_motivo_name'] = PROBE_BUSY_REASON_LABELS[reason]

    return out


def _decode_telemetry(out: dict) -> dict:
    payload = out['payload']
    payload_length = out['payload_length']
    if out['frame_type'] == FRAME_TELEMETRY_ROUTE:
        origin_id, hop_src = out['origin_id'], out['hop_src']
        dest_id, hop_dst = out['dest_id'], out['hop_dst']
        if len(payload) < 3:
            out['error'] = 'ruta incompleta'
            return out
        base_len, count, planned = payload[:3]
        trace = list(payload[3+base_len:3+base_len+count])
        plan = list(payload[3+base_len+count:])

        def valid(path):
            return (1 <= len(path) <= 16 and 0 not in path
                    and len(path) == len(set(path)) and 255 not in path[:-1])

        if (len(payload) != 3+base_len+count+planned or not valid(trace)
                or not 9 <= base_len <= 44 or (base_len-4) % 5
                or trace[0] != origin_id or trace[-1] != hop_src or dest_id in trace
                or (not planned and dest_id != 255)
                or (planned and (not valid(plan) or plan[0] != origin_id
                    or plan[-1] != dest_id or count >= planned or plan[:count] != trace))):
            out['error'] = 'recorrido invalido'
            return out
        if hop_dst == dest_id:
            if planned and plan[count] != dest_id:
                out['error'] = 'destino fuera del recorrido'
                return out
            if count >= 16:
                out['error'] = 'recorrido demasiado largo'
                return out
            out['path'] = trace + [dest_id]
        payload = payload[3:3+base_len]
        payload_length = base_len
        out['frame_type'] = FRAME_TELEMETRY
        out['frame_type_name'] = 'TELEMETRY'

    # La longitud original incluye el recorrido. Para contar lecturas
    # solo se considera la parte de datos.
    if payload_length < 9 or (payload_length - 4) % 5 != 0:
        out['error'] = (f'TELEMETRY payload_length={payload_length} '
                        f'invalido (esperado 4 + 5*N, N >= 1)')
        return out
    out['ts'] = struct.unpack_from('<I', payload, 0)[0]
    if out['ts'] == 0:
        out['ts_zero'] = True
    n = (payload_length - 4) // 5
    out['reads'] = [struct.unpack_from('<f', payload, 4 + i * 4)[0]
                    for i in range(n)]
    out['st'] = list(payload[4 + 4 * n:4 + 5 * n])
    return out


def _decode_modbus_debug(out: dict) -> dict:
    payload = out['payload']
    payload_length = out['payload_length']
    # El diagnóstico conserva los bytes purgados y los contadores del bus
    # para distinguir los fallos de lectura de la resincronización.
    if payload_length < 13:
        out['error'] = (f'MODBUS_DEBUG payload_length={payload_length}, '
                        f'esperado >= 13')
        return out
    dev_index = payload[0]
    status_b  = payload[1]
    req_len   = payload[2]
    resp_len  = payload[3]
    purge_len = payload[4]
    if payload_length != 5 + req_len + resp_len + purge_len + 8:
        out['error'] = (f'MODBUS_DEBUG tamaños incoherentes '
                        f'(payload={payload_length}, req={req_len}, '
                        f'resp={resp_len}, purge={purge_len})')
        return out
    out['mb_dev']         = dev_index
    out['mb_status']      = status_b & 0x0F
    out['mb_status_name'] = MODBUS_STATUS_NAMES.get(
        status_b & 0x0F, f'unknown(0x{status_b & 0x0F:X})')
    out['mb_exception']   = (status_b >> 4) & 0x0F
    off = 5
    out['mb_req']  = payload[off:off + req_len]
    off += req_len
    out['mb_resp'] = payload[off:off + resp_len]
    off += resp_len
    out['mb_purged'] = payload[off:off + purge_len]
    off += purge_len
    out['mb_purged_total'] = struct.unpack_from('<I', payload, off)[0]
    out['mb_resync_total'] = struct.unpack_from('<I', payload, off + 4)[0]
    return out


def _decode_config_response(out: dict) -> dict:
    frame_type = out['frame_type']
    payload = out['payload']
    payload_length = out['payload_length']
    if frame_type == FRAME_CONFIG_ACK:
        if payload_length != 9:
            out['error'] = f'CONFIG_ACK payload_length={payload_length}, esperado 9'
            return out
        out['cfg_xfer']  = struct.unpack_from('<I', payload, 0)[0]
        out['cfg_total'] = payload[4]
        out['cfg_mask']  = struct.unpack_from('<I', payload, 5)[0]

    elif frame_type == FRAME_CONFIG_RESULT:
        if payload_length < 5:
            out['error'] = (f'CONFIG_RESULT payload_length={payload_length}, '
                            f'esperado >= 5')
            return out
        out['cfg_xfer']        = struct.unpack_from('<I', payload, 0)[0]
        out['cfg_status']      = payload[4]
        out['cfg_status_name'] = CFG_RESULT_NAMES.get(
            payload[4], f'unknown(0x{payload[4]:02X})')
        out['cfg_detail']      = bytes(payload[5:]).decode('utf-8', errors='replace')

    elif frame_type == FRAME_CONFIG_DATA:
        # CONFIG_DATA y CONFIG_PUSH usan el mismo formato de fragmento.
        if payload_length < 9:
            out['error'] = (f'CONFIG_DATA payload_length={payload_length}, '
                            f'esperado >= 9')
            return out
        out['cfg_req']    = struct.unpack_from('<I', payload, 0)[0]
        out['cfg_idx']    = payload[4]
        out['cfg_total']  = payload[5]
        out['cfg_offset'] = struct.unpack_from('<H', payload, 6)[0]
        out['cfg_chunk']  = payload[8:]
    return out


def _decode_firmware_response(out: dict) -> dict:
    frame_type = out['frame_type']
    payload = out['payload']
    payload_length = out['payload_length']
    if frame_type == FRAME_FW_STATUS:
        # Respuesta a una oferta dirigida. El campo written conserva su tamaño.
        if payload_length != 9:
            out['error'] = f'FW_STATUS payload_length={payload_length}, esperado 9'
            return out
        out['fw_xfer']       = struct.unpack_from('<I', payload, 0)[0]
        out['fw_written']    = struct.unpack_from('<I', payload, 4)[0]
        out['fw_state']      = payload[8]
        out['fw_state_name'] = FW_STATE_NAMES.get(
            payload[8], f'unknown(0x{payload[8]:02X})')

    elif frame_type == FRAME_FW_REPORT:
        if payload_length != 46:
            out['error'] = 'FW_REPORT requiere 46 bytes'
            return out
        report_id, xfer, phase, cause, missing, total = struct.unpack_from('<IIBBHH', payload)
        if not report_id or phase not in (1, 2, 3, 4) or cause > 19 or missing > total:
            out['error'] = 'FW_REPORT contiene valores inválidos'
            return out
        out.update(fw_report_id=report_id, fw_xfer=xfer, fw_phase=phase,
                   fw_cause=cause, fw_missing=missing, fw_total=total,
                   fw_sha256=bytes(payload[14:46]).hex())

    elif frame_type == FRAME_FW_RESULT:
        # El formato coincide con CONFIG_RESULT, pero los estados son propios.
        if payload_length < 5:
            out['error'] = (f'FW_RESULT payload_length={payload_length}, '
                            f'esperado >= 5')
            return out
        out['fw_xfer']        = struct.unpack_from('<I', payload, 0)[0]
        out['fw_status']      = payload[4]
        out['fw_status_name'] = FW_RESULT_NAMES.get(
            payload[4], f'unknown(0x{payload[4]:02X})')
        out['fw_detail']      = bytes(payload[5:]).decode('utf-8', errors='replace')
    return out


def _decode_node_health(out: dict) -> dict:
    payload = out['payload']
    payload_length = out['payload_length']
    if payload_length not in (29, 39, 51):
        out['error'] = f'NODE_HEALTH payload_length={payload_length}, expected 29, 39 or 51'
        return out
    out['hl_counters_since'] = struct.unpack_from('<I', payload, 25)[0]
    out['hl_fault']        = payload[0]
    out['hl_fault_name']   = HEALTH_FAULT_NAMES.get(
        payload[0], f'unknown(0x{payload[0]:02X})')
    out['hl_reset_reason'] = payload[1]
    out['hl_boots']        = struct.unpack_from('<H', payload, 2)[0]
    out['hl_probes']       = struct.unpack_from('<H', payload, 4)[0]
    out['hl_reinits']      = struct.unpack_from('<H', payload, 6)[0]
    out['hl_resets']       = struct.unpack_from('<H', payload, 8)[0]
    out['hl_reboots']      = struct.unpack_from('<H', payload, 10)[0]
    out['hl_tx_psend']     = struct.unpack_from('<I', payload, 12)[0]
    out['hl_tx_done']      = struct.unpack_from('<I', payload, 16)[0]
    out['hl_rx_valid']     = struct.unpack_from('<I', payload, 20)[0]
    out['hl_mb_debug']      = payload[24]
    out['hl_mb_debug_name'] = MB_DEBUG_NAMES.get(
        payload[24], f'unknown(0x{payload[24]:02X})')
    if payload_length >= 39:
        attempted_at, verified_at, cause, reset = struct.unpack_from('<IIBB', payload, 29)
        if cause in HEALTH_RECOVERY_CAUSES and reset in HEALTH_RESET_OUTCOMES:
            out['hl_radio_recovery'] = dict(attempted_at=attempted_at, verified_at=verified_at,
                                            cause=HEALTH_RECOVERY_CAUSES[cause],
                                            reset=HEALTH_RESET_OUTCOMES[reset])
    if payload_length == 51:
        observed, since, link_recovered_at = struct.unpack_from('<III', payload, 39)
        out.update(hl_radio_boots_observed=observed, hl_radio_boots_since=since,
                   hl_radio_link_recovered_at=link_recovered_at)
    return out


# ----- Catálogo del registro de nodos (frame-format.md §13.2) -----

def _read_lstr(data: bytes, off: int) -> tuple[str, int]:
    """Lee un string con prefijo de longitud (1 B). Devuelve (str, off_nuevo).
    Lanza ValueError si el buffer no alcanza."""
    if off >= len(data):
        raise ValueError('catalogo truncado (falta longitud de string)')
    n = data[off]
    off += 1
    if off + n > len(data):
        raise ValueError('catalogo truncado (string incompleto)')
    return data[off:off + n].decode('utf-8', errors='replace'), off + n


def parse_catalog(data: bytes) -> dict:
    """Decodifica el catálogo binario del NODE_REGISTER (ya reensamblado).

    Formato (§13.2, strings con prefijo de longitud de 1 B):
      fw_version, node_name, n_reads, [id, name, unit]*, n_writes,
      [id, name, unit]*, schemas, class, escrituras, operaciones, ID y medidas.

    El contrato actual exige la declaración de formatos de configuración, la clase de
    escucha, el ID del nodo y los descriptores de medidas. Un descriptor
    incompleto no permite comprobar la huella ni configurar el equipo.

    Devuelve dict con 'fw_version', 'node_name', 'reads', 'writes', 'schemas'
    y 'class'; o dict con 'error' si el descriptor está malformado."""
    try:
        import node_locations
        has_location_extension = data[-2:] == b'L\x01'
        data, location = node_locations.split_catalog_location(data)
        off = 0
        fw, off = _read_lstr(data, off)
        name, off = _read_lstr(data, off)

        def read_entries(off: int) -> tuple[list, int]:
            if off >= len(data):
                raise ValueError('catalogo truncado (falta contador)')
            n = data[off]
            off += 1
            entries = []
            for _ in range(n):
                eid, off = _read_lstr(data, off)
                ename, off = _read_lstr(data, off)
                eunit, off = _read_lstr(data, off)
                entries.append({'id': eid, 'name': ename, 'unit': eunit})
            return entries, off

        reads, off = read_entries(off)
        writes, off = read_entries(off)
        if len(reads) > 8:
            raise ValueError('catalog_read_limit_exceeded')
        if len({reading['id'] for reading in reads}) != len(reads):
            raise ValueError('duplicate_catalog_read_id')

        tail = modbus_command.catalog_tail(data, off, writes, reads)
        if tail['schemas'] in ('3.7', '3.8') and not has_location_extension:
            raise ValueError('location_catalog_missing')
        if (not tail['schemas'] or any(not part or len(part.split('.')) != 2 or
                not all(number.isdigit() for number in part.split('.')) for part in tail['schemas'].split(',')) or
                tail['catalog_node'] is None or any('slave_id' not in reading for reading in reads) or
                any('device' not in writing for writing in writes)):
            raise ValueError('El catálogo no declara el contrato y la identidad vigentes.')
        read_keys = {(reading['device'], reading['id']) for reading in reads}
        write_keys = {(writing['device'], writing['id']) for writing in writes}
        if len(write_keys) != len(writes) or read_keys.intersection(write_keys):
            raise ValueError('duplicate_catalog_device_entry_id')
        node_locations.validate_location(location, reads)
        return dict(fw_version=fw,node_name=name,reads=reads,writes=writes,location=location,**tail)
    except ValueError as e:
        return {'error': str(e)}


# ----- Construcción de tramas descendentes (las genera el Pi, §12) -----

def _finalize(frame: bytearray, key: Optional[bytes] = None,
              sec_ts: int = 0) -> bytes:
    """Cierra una trama serializada en claro (cabecera + payload). Sin
    clave: añade el CRC16. Con clave: cifra la representación interna.
    El servicio convierte esta representación al contrato de radio 4.0
    antes de transmitir; no constituye otro formato admitido en el aire."""
    if key:
        return _finalize_secure(frame, key, sec_ts)
    crc = crc16_modbus(frame)
    frame += struct.pack('<H', crc)
    return bytes(frame)


def build_ack(origin_id: int, hop_dst: int, ack_seq: int, status: int,
              gw_seq: int, network_id: int, ttl: int,
              key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Construye una trama ACK (frame-format.md §4.3).

    origin_id : nodo cuya trama se confirma (va en dest_id del ACK).
    hop_dst   : vecino por el que llegó el uplink (hop_src del uplink), por
                donde vuelve el ACK en la ruta inversa.
    ack_seq   : el seq de la trama confirmada (en el payload).
    status    : uno de ACK_* (OK, etc.).
    gw_seq    : contador propio downlink del gateway (bytes 6-7).
    key/sec_ts: seguridad v2.2 (spec §14); sec_ts es la hora del gateway
                (o su salt de sesión si no tiene hora, §14.4).
    """
    frame = bytearray(HEADER_BYTES + 3)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = origin_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_ACK
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 3
    struct.pack_into('<H', frame, OFF_PAYLOAD, ack_seq & 0xFFFF)
    frame[OFF_PAYLOAD + 2] = status & 0xFF
    return _finalize(frame, key, sec_ts)


def build_config_push(dest_id: int, hop_dst: int, xfer_id: int,
                      frag_idx: int, frag_total: int, offset: int,
                      chunk: bytes, gw_seq: int, network_id: int, ttl: int,
                      key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Construye un fragmento del config (frame-format.md §17.1).

    El desplazamiento viaja explícito en vez de deducirse del índice: así el
    receptor coloca cada trozo sin suponer que todos midan lo mismo ni tener
    que conocer ese tamaño antes de recibir el primero, que puede ser el
    último y por tanto más corto.
    """
    frame = bytearray(HEADER_BYTES + 8 + len(chunk))
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_CONFIG_PUSH
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 8 + len(chunk)
    struct.pack_into('<I', frame, OFF_PAYLOAD, xfer_id & 0xFFFFFFFF)
    frame[OFF_PAYLOAD + 4] = frag_idx & 0xFF
    frame[OFF_PAYLOAD + 5] = frag_total & 0xFF
    struct.pack_into('<H', frame, OFF_PAYLOAD + 6, offset & 0xFFFF)
    frame[OFF_PAYLOAD + 8:OFF_PAYLOAD + 8 + len(chunk)] = chunk
    return _finalize(frame, key, sec_ts)


def build_config_get(dest_id: int, hop_dst: int, req_id: int, mask: int,
                     gw_seq: int, network_id: int, ttl: int,
                     key: Optional[bytes] = None, sec_ts: int = 0,
                     backup_query: bytes | None = None) -> bytes:
    """Pide a un nodo su config.json (frame-format.md §17.6).

    `mask` son los fragmentos que el gateway YA tiene: el nodo sube solo los
    que faltan. En la primera petición va a cero, o sea "mándalos todos", y
    en los reintentos evita reenviar lo que ya llegó, igual que hace el mapa
    del CONFIG_ACK en el sentido de escritura.
    """
    payload = struct.pack('<II', req_id & 0xFFFFFFFF, mask & 0xFFFFFFFF)
    if backup_query is not None:
        if (len(backup_query) not in (73, 138) or backup_query[:8] != payload
                or (len(backup_query) == 138 and backup_query[40] != 3)):
            raise ValueError('config_backup_query_invalid')
        payload = backup_query
    frame = bytearray(HEADER_BYTES + len(payload))
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_CONFIG_GET
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = len(payload)
    frame[OFF_PAYLOAD:] = payload
    return _finalize(frame, key, sec_ts)


def build_quiet(start_epoch: int, duration_s: int, gw_seq: int,
                network_id: int, ttl: int, key: Optional[bytes] = None,
                sec_ts: int = 0) -> bytes:
    """Anuncia una ventana de silencio a toda la red (frame-format.md §19).

    La ventana es una operación independiente del anuncio periódico de red.
    Un tipo propio permite comprobar y repetir su duración sin cambiar la
    información de sincronización del beacon.

    La ventana se da como instante absoluto y no como "dentro de N segundos"
    porque los nodos comparten reloj (el beacon lleva la hora y desde v3.0 un
    nodo sin hora ni siquiera muestrea). Así el anuncio se puede repetir sin
    recalcular nada, y dos nodos que lo reciban con segundos de diferencia
    callan igualmente a la vez.
    """
    frame = bytearray(HEADER_BYTES + 6)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = ADDR_BROADCAST
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = ADDR_BROADCAST
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_QUIET
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 6
    struct.pack_into('<I', frame, OFF_PAYLOAD, start_epoch & 0xFFFFFFFF)
    struct.pack_into('<H', frame, OFF_PAYLOAD + 4, duration_s & 0xFFFF)
    return _finalize(frame, key, sec_ts)


# ----- Actualización de firmware por LoRa (frame-format.md §18) -----

# ----- Difusión de firmware (frame-format.md §20) -----

# Tamaño del fragmento de difusión. 160 bytes, múltiplo
# de cuatro: así el fragmento i cae en el desplazamiento 160·i, que está
# alineado, y el nodo puede escribirlo directamente aunque lleguen desordenados
# (§20.1). El byte que se pierde es un 0,5 % del aire, y a cambio desaparece el
# búfer de 4 kB que hoy hace falta para alinear.
BCAST_FRAG_BYTES = 160

# Bloque de la corrección sistemática (§20.2): K originales y R mezclas.
BCAST_K = 128
BCAST_R = 10

_M32 = 0xFFFFFFFF


def bcast_seed(xfer_id: int, block: int, parity: int) -> int:
    """Semilla de una mezcla (§20.3). Aritmética de 32 bits explícita, para que
    el nodo la reproduzca en C++ sin depender del tamaño de int del lenguaje."""
    x = (xfer_id ^ ((block * 0x9E3779B1) & _M32)
                 ^ (((parity + 1) * 0x85EBCA6B) & _M32)) & _M32
    return x if x else 0xA5A5A5A5      # el cero es punto fijo del xorshift


def bcast_next(x: int) -> int:
    x = (x ^ (x << 13)) & _M32
    x = (x ^ (x >> 17)) & _M32
    x = (x ^ (x << 5)) & _M32
    return x


def bcast_mask(xfer_id: int, block: int, parity: int, k: int) -> bytes:
    """Qué originales del bloque entran en esta mezcla (§20.3).

    No viaja por el aire: los dos extremos la calculan. Densidad 1/2, tomando
    32 bits del estado por iteración del bit 0 al 31. Los vectores de prueba de
    §20.3 son la comprobación de que las dos implementaciones coinciden, y son
    la defensa contra el único fallo que aquí sería silencioso.
    """
    st = bcast_seed(xfer_id, block, parity)
    bits = bytearray((k + 7) // 8)
    i = 0
    while i < k:
        st = bcast_next(st)
        for b in range(32):
            if i >= k:
                break
            if (st >> b) & 1:
                bits[i >> 3] |= 1 << (i & 7)
            i += 1
    if not any(bits):
        bits[0] |= 1                   # una mezcla vacía no aporta nada
    return bytes(bits)


def bcast_parity(data: bytes, block: int, xfer_id: int,
                 k: int = BCAST_K, r: int = BCAST_R) -> list:
    """Las R mezclas de un bloque, rellenando con ceros el último fragmento.

    El relleno importa: el nodo suma (XOR) los originales que recibe, y si aquí
    se tomara el último fragmento corto y allí completo, las cuentas no
    cuadrarían justo en el bloque final y en ningún otro, que es la clase de
    fallo que solo aparece con imágenes de cierto tamaño.
    """
    F = BCAST_FRAG_BYTES
    base = block * k * F
    orig = []
    for j in range(k):
        trozo = data[base + j * F: base + (j + 1) * F]
        if not trozo:
            break
        orig.append(trozo.ljust(F, b'\x00'))
    out = []
    for p in range(r):
        mask = bcast_mask(xfer_id, block, p, k)
        acc = bytearray(F)
        for j, frag in enumerate(orig):
            if (mask[j >> 3] >> (j & 7)) & 1:
                for n in range(F):
                    acc[n] ^= frag[n]
        out.append(bytes(acc))
    return out


def build_fw_bcast_offer(xfer_id: int, total_len: int, sha256: bytes,
                         version: str, gw_seq: int, network_id: int, ttl: int,
                         key: Optional[bytes] = None, sec_ts: int = 0,
                         block_k: int = BCAST_K, block_r: int = BCAST_R,
                         dest_id: int = ADDR_BROADCAST,
                         hop_dst: int = ADDR_BROADCAST) -> bytes:
    """Anuncia la imagen (§20.6).

    Con `dest_id` de difusión va a toda la red; con el de un nodo concreto, a
    ese y solo a ese. El transporte es el mismo en los dos casos y esa es toda
    la diferencia: escribir en cualquier orden, mapa de bits y reparación al
    final valen igual para uno que para veinte (§20.12).
    """
    if len(sha256) != 32:
        raise ValueError('sha256 debe medir 32 bytes')
    ver = version.encode('utf-8')[:32]
    frame = bytearray(HEADER_BYTES + 43 + len(ver))
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_FW_BCAST_OFFER
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 43 + len(ver)
    struct.pack_into('<I', frame, OFF_PAYLOAD, xfer_id & 0xFFFFFFFF)
    struct.pack_into('<I', frame, OFF_PAYLOAD + 4, total_len & 0xFFFFFFFF)
    frame[OFF_PAYLOAD + 8:OFF_PAYLOAD + 40] = sha256
    struct.pack_into('<H', frame, OFF_PAYLOAD + 40, block_k)
    frame[OFF_PAYLOAD + 42] = block_r
    frame[OFF_PAYLOAD + 43:OFF_PAYLOAD + 43 + len(ver)] = ver
    return _finalize(frame, key, sec_ts)


def build_fw_bcast_data(xfer_id: int, index: int, chunk: bytes, gw_seq: int,
                        network_id: int, ttl: int, key: Optional[bytes] = None,
                        sec_ts: int = 0, dest_id: int = ADDR_BROADCAST,
                        hop_dst: int = ADDR_BROADCAST) -> bytes:
    """Un fragmento de la difusión, original o mezcla (§20.7).

    Se utiliza un índice porque hay que numerar
    también las mezclas, que no ocupan sitio en la imagen. Dos bytes en vez de
    cuatro ahorran 5,4 kB de aire en una pasada completa.
    """
    frame = bytearray(HEADER_BYTES + 6 + len(chunk))
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_FW_BCAST_DATA
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 6 + len(chunk)
    struct.pack_into('<I', frame, OFF_PAYLOAD, xfer_id & 0xFFFFFFFF)
    struct.pack_into('<H', frame, OFF_PAYLOAD + 4, index & 0xFFFF)
    frame[OFF_PAYLOAD + 6:OFF_PAYLOAD + 6 + len(chunk)] = chunk
    return _finalize(frame, key, sec_ts)


def build_fw_bcast_poll(dest_id: int, hop_dst: int, xfer_id: int, gw_seq: int,
                        network_id: int, ttl: int, key: Optional[bytes] = None,
                        sec_ts: int = 0) -> bytes:
    """Pregunta a UN nodo qué le falta (§20.8). De uno en uno a propósito:
    veinte nodos contestando a la vez se pisan, y el mapa es justo la trama que
    no conviene perder."""
    frame = bytearray(HEADER_BYTES + 4)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_FW_BCAST_POLL
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 4
    struct.pack_into('<I', frame, OFF_PAYLOAD, xfer_id & 0xFFFFFFFF)
    return _finalize(frame, key, sec_ts)


def build_node_maintenance(dest_id, hop_dst, request_id, action, expires,
                           gw_seq, network_id, ttl, key=None, sec_ts=0):
    frame = bytearray(HEADER_BYTES + 9)
    frame[OFF_SCHEMA] = SCHEMA_VERSION
    frame[OFF_NETWORK_ID] = network_id
    frame[OFF_HOP_SRC] = ADDR_GATEWAY
    frame[OFF_HOP_DST] = hop_dst
    frame[OFF_ORIGIN_ID] = ADDR_GATEWAY
    frame[OFF_DEST_ID] = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE] = FRAME_NODE_MAINTENANCE
    frame[OFF_TTL] = ttl
    frame[OFF_PAYLOAD_LEN] = 9
    struct.pack_into('<IBI', frame, OFF_PAYLOAD, request_id, action, expires)
    return _finalize(frame, key, sec_ts)


def build_node_ping(dest_id: int, hop_dst: int, req_id: int, purpose: int,
                    gw_seq: int, network_id: int, ttl: int,
                    key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Pregunta a un nodo si puede con lo que se le va a pedir (§22.1).

    Se manda ANTES de comprometer una operación. El que sabe si puede es el
    nodo: deducirlo de cuándo se le oyó por última vez es adivinar con datos
    viejos, y además no distingue "vivo" de "disponible".
    """
    frame = bytearray(HEADER_BYTES + 3)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_NODE_PING
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 3
    struct.pack_into('<H', frame, OFF_PAYLOAD, req_id & 0xFFFF)
    frame[OFF_PAYLOAD + 2] = purpose & 0xFF
    return _finalize(frame, key, sec_ts)


def build_fw_install(dest_id: int, hop_dst: int, xfer_id: int, sha256: bytes,
                     gw_seq: int, network_id: int, ttl: int,
                     key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Orden de instalar la imagen ya subida (frame-format.md §18.4).

    Va separada del transporte a propósito: subir es inocuo y puede correr de
    noche sin vigilancia, mientras que instalar reinicia el nodo y se decide
    cuando alguien mira. El sha viaja de nuevo para que el nodo lo compruebe
    contra lo que tiene escrito antes de tocar la partición de arranque.
    """
    if len(sha256) != 32:
        raise ValueError('sha256 debe medir 32 bytes')
    frame = bytearray(HEADER_BYTES + 36)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_FW_INSTALL
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 36
    struct.pack_into('<I', frame, OFF_PAYLOAD, xfer_id & 0xFFFFFFFF)
    frame[OFF_PAYLOAD + 4:OFF_PAYLOAD + 36] = sha256
    return _finalize(frame, key, sec_ts)


def config_commit_payload(xfer_id: int, total_len: int, sha256: bytes, apply_at: int = 0,
                          backup_suffix: bytes = b'') -> bytes:
    if len(sha256) != 32 or len(backup_suffix) not in (0, 16, 48):
        raise ValueError('config_commit_payload_invalid')
    return struct.pack('<IH32sI', xfer_id & 0xFFFFFFFF, total_len & 0xFFFF, sha256,
                       apply_at & 0xFFFFFFFF) + backup_suffix


def build_config_commit(dest_id: int, hop_dst: int, xfer_id: int,
                        total_len: int, sha256: bytes, gw_seq: int,
                        network_id: int, ttl: int,
                        key: Optional[bytes] = None, sec_ts: int = 0,
                        apply_at: int = 0, backup_suffix: bytes = b'') -> bytes:
    """Orden de aplicar lo reensamblado (frame-format.md §17.3).

    El sha256 completo viaja aquí y solo aquí: repetirlo en cada fragmento
    costaba el 14 % del payload útil, y para detectar trozos de dos envíos
    distintos basta con los 4 bytes del identificador de transferencia.
    """
    # La hora forma parte del contrato; cero significa aplicación inmediata.
    payload = config_commit_payload(xfer_id, total_len, sha256, apply_at, backup_suffix)
    frame = bytearray(HEADER_BYTES + len(payload))
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_CONFIG_COMMIT
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = len(payload)
    frame[OFF_PAYLOAD:] = payload
    return _finalize(frame, key, sec_ts)


def build_beacon(gw_seq: int, network_id: int, ttl: int, epoch: int = 0,
                 key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Construye el BEACON raíz del gateway (frame-format.md §7.2, v2.1).

    hop_count = 0 (el gateway es la raíz), parent_id = 0 (sin padre),
    flags = 0, epoch = hora del gateway (0 = sin hora sincronizada; los
    nodos ignoran un epoch a 0). Broadcast, sin ACK.
    key/sec_ts: seguridad v2.2 (spec §14).
    """
    frame = bytearray(HEADER_BYTES + 7)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = ADDR_BROADCAST
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = ADDR_BROADCAST
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_BEACON
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 7
    frame[OFF_PAYLOAD]     = 0x00  # hop_count = 0, raíz
    frame[OFF_PAYLOAD + 1] = 0x00  # parent_id = 0, sin padre
    frame[OFF_PAYLOAD + 2] = 0x00  # flags reservado
    struct.pack_into('<I', frame, OFF_PAYLOAD + 3, epoch & 0xFFFFFFFF)
    return _finalize(frame, key, sec_ts)


def build_welcome(dest_id: int, hop_dst: int, epoch: int, status: int,
                  gw_seq: int, network_id: int, ttl: int,
                  key: Optional[bytes] = None, sec_ts: int = 0) -> bytes:
    """Construye una trama WELCOME (frame-format.md §13.3), respuesta al
    NODE_REGISTER. Vuelve por la ruta inversa igual que un ACK.

    dest_id : nodo que se registró.
    hop_dst : vecino por el que llegó el NODE_REGISTER (hop_src del uplink).
    epoch   : hora del gateway (0 = sin hora; el registro vale igual).
    status  : ACK_OK, ACK_SCHEMA_MISMATCH o ACK_DECODE_ERROR (§13.3).
    key/sec_ts: seguridad v2.2 (spec §14).
    """
    frame = bytearray(HEADER_BYTES + 5)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_WELCOME
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 5
    struct.pack_into('<I', frame, OFF_PAYLOAD, epoch & 0xFFFFFFFF)
    frame[OFF_PAYLOAD + 4] = status & 0xFF
    return _finalize(frame, key, sec_ts)


def build_fw_report_ack(dest_id: int, hop_dst: int, report_id: int, xfer_id: int, gw_seq: int,
                        network_id: int, ttl: int, key: Optional[bytes] = None,
                        sec_ts: int = 0) -> bytes:
    frame = bytearray(HEADER_BYTES + 8)
    frame[OFF_SCHEMA]      = SCHEMA_VERSION
    frame[OFF_NETWORK_ID]  = network_id
    frame[OFF_HOP_SRC]     = ADDR_GATEWAY
    frame[OFF_HOP_DST]     = hop_dst
    frame[OFF_ORIGIN_ID]   = ADDR_GATEWAY
    frame[OFF_DEST_ID]     = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xFFFF)
    frame[OFF_FRAME_TYPE]  = FRAME_FW_REPORT_ACK
    frame[OFF_TTL]         = ttl
    frame[OFF_PAYLOAD_LEN] = 8
    struct.pack_into('<II', frame, OFF_PAYLOAD, report_id, xfer_id)
    return _finalize(frame, key, sec_ts)



def _node_firmware_at_least(catalog, minimum):
    version = (catalog or {}).get('fw_version')
    if not isinstance(version, str) or len(version) > 32:
        return False
    match = re.fullmatch(r'([0-9]+)\.([0-9]+)\.([0-9]+)(?:\+[0-9a-f]{12})?', version)
    return bool(match and tuple(map(int, match.groups())) >= minimum)


def supports_raw_turns(catalog):
    return bool(catalog and catalog.get('raw_modbus') and _node_firmware_at_least(catalog, (0, 0, 98)))


def supports_cellular_write_identity(catalog):
    return _node_firmware_at_least(catalog, (0, 0, 113))


def build_modbus_raw_query(dest_id, payload, gw_seq, network_id, ttl, key=None, sec_ts=0):
    if not 1 <= dest_id <= 254 or len(payload) != 21 or ttl != 1:
        raise ValueError('raw_query_invalid')
    frame = bytearray(HEADER_BYTES)
    frame[:6] = bytes((SCHEMA_VERSION, network_id, ADDR_GATEWAY, dest_id, ADDR_GATEWAY, dest_id))
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xffff)
    frame[OFF_FRAME_TYPE] = FRAME_MODBUS_RAW_QUERY
    frame[OFF_TTL] = ttl
    frame[OFF_PAYLOAD_LEN] = len(payload)
    frame += payload
    return _finalize(frame, key, sec_ts)


def build_modbus_raw(dest_id, path, fragment, gw_seq, network_id, ttl, key=None, sec_ts=0):
    if not modbus_command.valid_path(path, ADDR_GATEWAY, dest_id) or len(path) < 2 or not 13 <= len(fragment) <= 140:
        raise ValueError('raw_path_invalid')
    payload = bytes([len(path), *path]) + fragment
    frame = bytearray(HEADER_BYTES)
    frame[OFF_SCHEMA] = SCHEMA_VERSION
    frame[OFF_NETWORK_ID] = network_id
    frame[OFF_HOP_SRC] = ADDR_GATEWAY
    frame[OFF_HOP_DST] = path[1]
    frame[OFF_ORIGIN_ID] = ADDR_GATEWAY
    frame[OFF_DEST_ID] = dest_id
    struct.pack_into('<H', frame, OFF_SEQ, gw_seq & 0xffff)
    frame[OFF_FRAME_TYPE] = FRAME_MODBUS_RAW
    frame[OFF_TTL] = ttl
    frame[OFF_PAYLOAD_LEN] = len(payload)
    frame += payload
    return _finalize(frame, key, sec_ts)


def build_modbus_write(dest_id, path, body, gw_seq, network_id, ttl, key=None, sec_ts=0):
    if (not modbus_command.valid_path(path, ADDR_GATEWAY, dest_id) or len(path) < 2
            or not (24 <= len(body) <= 39 or modbus_command.is_status_query(body))):
        raise ValueError('Orden o recorrido de escritura inválido.')
    payload=bytes((len(path),))+bytes(path)+body
    frame=bytearray(HEADER_BYTES+len(payload))
    frame[OFF_SCHEMA]=SCHEMA_VERSION; frame[OFF_NETWORK_ID]=network_id
    frame[OFF_HOP_SRC]=ADDR_GATEWAY; frame[OFF_HOP_DST]=path[1]
    frame[OFF_ORIGIN_ID]=ADDR_GATEWAY; frame[OFF_DEST_ID]=dest_id
    struct.pack_into('<H',frame,OFF_SEQ,gw_seq & 0xffff)
    frame[OFF_FRAME_TYPE]=FRAME_MODBUS_WRITE; frame[OFF_TTL]=ttl
    frame[OFF_PAYLOAD_LEN]=len(payload); frame[OFF_PAYLOAD:]=payload
    return _finalize(frame,key,sec_ts)


IDENTITY_SCHEMA_VERSION = 0x40
IDENTITY_HEADER_BYTES = 48
IDENTITY_MAX_PAYLOAD = 184
IDENTITY_OVERHEAD = 58


class FrameValidationError(ValueError):
    """Rechazo de trama con un código de diagnóstico."""


def build_firmware_network(dest_id, hop_dst, frame_type, body, seq, network_id, ttl,
                           key=None, sec_ts=0):
    if frame_type not in (FRAME_FW_NETWORK_CONTROL, FRAME_FW_NETWORK_DATA) or not isinstance(body, bytes) or not 0 < len(body) <= IDENTITY_MAX_PAYLOAD:
        raise ValueError('firmware_network_frame_invalid')
    frame = bytearray(HEADER_BYTES+len(body))
    frame[:6] = bytes((SCHEMA_VERSION, network_id, 255, hop_dst, 255, dest_id))
    struct.pack_into('<H', frame, OFF_SEQ, seq & 0xffff)
    frame[OFF_FRAME_TYPE] = frame_type
    frame[OFF_TTL] = ttl
    frame[OFF_PAYLOAD_LEN] = len(body)
    frame[OFF_PAYLOAD:] = body
    return _finalize(frame, key, sec_ts)


def identity_plain(frame, key=None):
    header_size = IDENTITY_HEADER_BYTES if frame[0] == IDENTITY_SCHEMA_VERSION else HEADER_BYTES
    overhead = header_size + CRC_BYTES + (SEC_ENVELOPE if key else 0)
    if len(frame) < overhead or len(frame) != overhead + frame[OFF_PAYLOAD_LEN]:
        raise FrameValidationError('invalid_length')
    if crc16_modbus(frame[:-CRC_BYTES]) != struct.unpack_from('<H', frame, len(frame) - CRC_BYTES)[0]:
        raise FrameValidationError('invalid_crc')
    if not key:
        return bytes(frame[header_size:-2]),0
    from cryptography.exceptions import InvalidTag

    sec_ts = struct.unpack_from('<I',frame,header_size)[0]
    if header_size==IDENTITY_HEADER_BYTES:
        nonce = bytes(frame[35:48])
        aad = bytes(frame[:48])+frame[48:52]
    else:
        nonce=build_nonce(frame,sec_ts); aad=build_aad(frame,sec_ts)
    cipher = _aesccm(key)
    try:
        return cipher.decrypt(nonce, bytes(frame[header_size + SEC_TS_BYTES:-CRC_BYTES]), aad), sec_ts
    except InvalidTag as exc:
        raise FrameValidationError('invalid_mic') from exc


def identity_frame_destination(frame, context):
    origin, kind = frame[OFF_DEST_ID], frame[OFF_FRAME_TYPE]
    return context.frame_destination(origin, kind)


def identity_frame(frame, context, key=None, confirmed=None, *, expected_destination_uid=None):
    plain,sec_ts=identity_plain(frame,key)
    if blocked_reason := __import__('identity').blocked(context.conn,255):
        raise ValueError(blocked_reason)
    dest=frame[OFF_DEST_ID]
    if dest not in (0,255) and frame[OFF_FRAME_TYPE] in (0x13,0x15,0x17,0x1C,0x1F,0x20,0x21,0x23,0x28,0x2C,0x32,0x33,FRAME_MODBUS_RAW,FRAME_MODBUS_RAW_RESULT,FRAME_MODBUS_RAW_QUERY):
        if reason := __import__('identity').operations_blocked(context.conn,dest):
            raise ValueError(reason)
    destination=identity_frame_destination(frame, context)
    if expected_destination_uid is not None and destination != expected_destination_uid:
        raise ValueError('command_destination_uid_mismatch')
    if frame[OFF_FRAME_TYPE]==FRAME_ACK and confirmed:
        plain=plain[:3]+struct.pack('<II',confirmed['boot_id'],confirmed.get('ts',0))
    if len(plain)>IDENTITY_MAX_PAYLOAD:
        raise ValueError('Payload demasiado grande para identidad física')
    out=bytearray(frame[:11]); out[0]=IDENTITY_SCHEMA_VERSION; out[10]=len(plain)
    boot,counter=context.nonce()
    out+=bytes.fromhex(context.uid)+bytes.fromhex(destination)+bytes(8)+struct.pack('<I',context.boot)
    out+=bytes.fromhex(context.uid)+struct.pack('<I',boot)+counter.to_bytes(3,'little')
    if key:
        sec=struct.pack('<I',sec_ts)
        out+=sec+_aesccm(key).encrypt(bytes(out[35:48]),plain,bytes(out)+sec)
    else:
        out+=plain
    out+=struct.pack('<H',crc16_modbus(out))
    return bytes(out)


def parse_frame(frame: bytes, key: Optional[bytes] = None) -> dict:
    if not frame or frame[0]!=IDENTITY_SCHEMA_VERSION:
        return dict(error='La trama no corresponde al protocolo de radio 4.0.', error_code='invalid_schema')
    try:
        plain,sec_ts=identity_plain(frame,key)
        if len(plain)>(IDENTITY_MAX_PAYLOAD if key else 192):
            raise FrameValidationError('invalid_length')
        metadata=dict(identity_verified=True,device_uid=frame[11:17].hex(),dest_uid=frame[17:23].hex(),
                      catalog_tag=frame[23:31].hex(),boot_id=struct.unpack_from('<I',frame,31)[0],
                      tx_uid=frame[35:41].hex(),tx_boot=struct.unpack_from('<I',frame,41)[0],
                      tx_counter=int.from_bytes(frame[45:48],'little'))
        from identity import valid_uid
        if (not valid_uid(metadata['device_uid']) or not valid_uid(metadata['tx_uid']) or
            not metadata['boot_id'] or not metadata['tx_boot'] or not metadata['tx_counter'] or
            (frame[5] and not valid_uid(metadata['dest_uid'])) or
            (not frame[5] and metadata['dest_uid']!='000000000000')):
            raise FrameValidationError('invalid_identity')
        body=plain
        if frame[8]==FRAME_ACK:
            if len(plain) != 11:
                raise FrameValidationError('invalid_payload')
            metadata.update(ack_boot=struct.unpack_from('<I',plain,3)[0],ack_ts=struct.unpack_from('<I',plain,7)[0])
            body=plain[:3]
        normalized=bytearray(frame[:11]); normalized[0]=SCHEMA_VERSION; normalized[10]=len(body)
        normalized+=body; normalized+=struct.pack('<H',crc16_modbus(normalized))
        parsed=_decode_payload_frame(bytes(normalized))
        parsed.update(metadata,schema_version=IDENTITY_SCHEMA_VERSION,schema_str='4.0',sec_ts=sec_ts)
        if 'error' in parsed:
            parsed['error_code'] = 'invalid_payload'
        return parsed
    except FrameValidationError as exc:
        reason = str(exc)
        return dict(error=reason, error_code=reason, identity_verified=False, mic_fail=reason == 'invalid_mic')
    except Exception as exc:
        return dict(error=str(exc), error_code='frame_decode_error', identity_verified=False, mic_fail=False)
