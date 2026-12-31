"""Cliente local de recuperación Wi-Fi para el enlace serie de la radio LoRa."""
from __future__ import annotations

import ipaddress
import json
import errno
import logging
import re
import socket
import threading
import time

SOCKET = '/run/modulinkr-wifi/control.sock'
PHASES = frozenset(('waiting', 'activating', 'hotspot', 'reconnecting', 'connected', 'unmanaged'))
LOG = logging.getLogger('modulinkr.wifi.client')
_lock = threading.Lock()
_failures = {}


def report_failure(operation, reason=None, error_number=None):
    now = time.monotonic()
    with _lock:
        previous = _failures.get(operation)
        if reason is None:
            if previous is None:
                return
            del _failures[operation]
        else:
            if previous and now - previous[2] < 60:
                return
            _failures[operation] = (reason, error_number, now)
    if reason is None:
        LOG.info('event=wifi.recovery.control_recovered operation=%s', operation)
    else:
        LOG.warning('event=wifi.recovery.control_failed operation=%s reason=%s errno=%s',
                    operation, reason, error_number if error_number is not None else 'none')


def request(command, path=SOCKET):
    if command not in ('status', 'retry'):
        raise ValueError('Orden de recuperación no permitida')
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(0.15)
            connection.connect(path)
            connection.sendall(command.encode() + b'\n')
            result = b''
            while b'\n' not in result and len(result) < 1024:
                part = connection.recv(1024 - len(result))
                if not part:
                    break
                result += part
        value = json.loads(result)
        if (not isinstance(value, dict) or
                command == 'status' and value.get('phase') not in PHASES or
                command == 'retry' and type(value.get('accepted')) is not bool):
            raise ValueError('wifi_control_response_invalid')
        report_failure(command)
        return value
    except OSError as error:
        reason = ('permission_denied' if error.errno in (errno.EACCES, errno.EPERM) else
                  'timeout' if isinstance(error, TimeoutError) else
                  'socket_unavailable' if error.errno == errno.ENOENT else 'connection_failed')
        report_failure(command, reason, error.errno)
        return None
    except (ValueError, TypeError):
        report_failure(command, 'invalid_response')
        return None


def hotspot_line(status, web_port='443'):
    if not isinstance(status, dict) or status.get('phase') != 'hotspot':
        return None
    ssid, password = status.get('ssid'), status.get('password')
    if not isinstance(ssid, str) or not re.fullmatch(r'ML-[0-9A-F]{6}', ssid):
        report_failure('display', 'invalid_ssid')
        return None
    if not isinstance(password, str) or not re.fullmatch(r'[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{5}', password):
        report_failure('display', 'invalid_key_format')
        return None
    try:
        ip = str(ipaddress.IPv4Address(status.get('ip', '')))
    except (ValueError, TypeError):
        report_failure('display', 'invalid_ip')
        return None
    if ip == '0.0.0.0':
        report_failure('display', 'invalid_ip')
        return None
    if not re.fullmatch(r'[0-9]{1,5}', web_port) or not 1 <= int(web_port) <= 65535:
        report_failure('display', 'invalid_port')
        return None
    suffix = f':{int(web_port)}' if int(web_port) != 443 else ''
    report_failure('display')
    return f'WIFI_AP {ssid}\thttps://{ip}{suffix}\t{password}\n'.encode('ascii')
