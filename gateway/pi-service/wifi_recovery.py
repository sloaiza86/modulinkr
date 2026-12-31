#!/usr/bin/env python3
"""Recuperación Wi-Fi del gateway mediante NetworkManager y hotspot local."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import configparser
import grp
import hashlib
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from network_config import ChangeController, NetworkManager as NetworkProfileManager, STATE as NETWORK_STATE
from network_config import network_operation_lock
from network_profile import NetworkInputError, connected_addresses, validate_profile

LOG = logging.getLogger('modulinkr.wifi')
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
SOCKET = '/run/modulinkr-wifi/control.sock'
TIMEOUT = 300.0
RETRY_INTERVAL = 300.0
PROVISION_TIMEOUT = 45
PROVISION_RESPONSE_DELAY = 2
PROVISION_COMMAND_LIMIT = 4096
SIGNAL_INTERVAL_S = 10
SIGNAL_MAX_AGE_S = 3 * SIGNAL_INTERVAL_S
STATION_HISTORY_S = 60
STATION_HISTORY_INTERVALS = STATION_HISTORY_S // SIGNAL_INTERVAL_S
_last_errors = {}


def log_failure(event, error):
    known = {'networkmanager_unavailable', 'networkmanager_operation_failed', 'hotspot_key_unavailable',
             'wifi_clients_unavailable', 'wifi_clients_response_invalid', 'network_change_state_invalid'}
    reason = str(error) if isinstance(error, NetworkFailure) and str(error) in known else type(error).__name__
    now = time.monotonic()
    if now - _last_errors.get((event, reason), -math.inf) >= 60:
        _last_errors[event, reason] = now
        LOG.warning('event=%s reason=%s', event, reason)


def network_change_pending(interface=None, path=None):
    try:
        value = json.loads(Path(path or NETWORK_STATE).read_text())
        if not isinstance(value, dict) or not isinstance(value.get('interface'), str):
            raise ValueError('network_change_state_invalid')
        if interface is not None and value['interface'] != interface:
            return False
        if value.get('state') in ('confirmed', 'rolled_back'):
            return False
        if value.get('state') == 'unconfirmed':
            return True
        if value.get('state') not in ('prepared', 'applying'):
            raise ValueError('network_change_state_invalid')
        deadline = value.get('deadline')
        if type(deadline) not in (int, float) or not math.isfinite(deadline):
            raise ValueError('network_change_state_invalid')
        now = time.clock_gettime(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))
        return deadline > now
    except FileNotFoundError:
        return False
    except (OSError, ValueError, TypeError) as error:
        # Un estado ilegible no acredita que sea seguro interrumpir la configuración.
        log_failure('wifi.recovery.configuration_unknown', error)
        return True


def generate_password():
    letters = ''.join(secrets.choice(ALPHABET) for _ in range(13))
    return letters[:4] + '-' + letters[4:8] + '-' + letters[8:]


def fields(line):
    result, current, escaped = [], [], False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == '\\':
            escaped = True
        elif char == ':':
            result.append(''.join(current))
            current = []
        else:
            current.append(char)
    result.append(''.join(current))
    return result


def station_radio_metrics(interface, path='/proc/net/wireless'):
    try:
        with open(path, encoding='ascii') as stream:
            text = stream.read(8193)
    except (OSError, UnicodeError):
        return None, None
    if len(text) > 8192:
        return None, None
    for line in text.splitlines():
        name, separator, values = line.partition(':')
        if not separator or name.strip() != interface:
            continue
        columns = values.split()
        if len(columns) != 10 or not re.fullmatch(r'[0-9a-fA-F]{4}', columns[0]):
            return None, None
        # El punto identifica un nivel actualizado. Una calidad relativa no se puede expresar en dBm.
        level = int(columns[2][:-1]) if re.fullmatch(r'-[1-9][0-9]{0,2}\.', columns[2]) else None
        retries = int(columns[7]) if re.fullmatch(r'[0-9]{1,10}', columns[7]) else None
        return (level if level is not None and -127 <= level < 0 else None,
                retries if retries is not None and retries <= 0xFFFFFFFF else None)
    return None, None


@dataclass(frozen=True)
class StationSample:
    peer: str
    connected_s: int | None
    retries: int | None
    failed: int | None
    tx_bitrate: str | None
    rx_bitrate: str | None


def read_station_sample(interface):
    try:
        result = subprocess.run(['iw', 'dev', interface, 'station', 'dump'], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding='ascii', errors='replace',
                                timeout=2, env={**os.environ, 'LC_ALL': 'C'})
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode or len(result.stdout) > 16384:
        return None
    lines = result.stdout.splitlines()
    stations = [line for line in lines if line.startswith('Station ')]
    if len(stations) != 1:
        return None
    header = re.fullmatch(r'Station ((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}) \(on ' +
                          re.escape(interface) + r'\)\s*', stations[0])
    if not header:
        return None
    values = {}
    for line in lines:
        key, separator, value = line.strip().partition(':')
        if separator and key in ('connected time', 'tx retries', 'tx failed', 'tx bitrate', 'rx bitrate'):
            if key in values:
                return None
            values[key] = value.strip()

    def counter(name, suffix=''):
        value = re.fullmatch(r'([0-9]{1,10})' + suffix, values.get(name, ''))
        if value and int(value[1]) <= 0xffffffff:
            return int(value[1])
        return None

    def bitrate(name):
        value = re.fullmatch(r'([0-9]{1,6}(?:\.[0-9]{1,3})?) MBit/s(?:\s+.*)?', values.get(name, ''))
        return value[1] if value else None

    return StationSample(header[1].lower(), counter('connected time', r' seconds'),
                         counter('tx retries'), counter('tx failed'), bitrate('tx bitrate'), bitrate('rx bitrate'))


class StationMetrics:
    def __init__(self):
        self.window = None
        self.level = None
        self.retries = None
        self.history = (None, ())
        self.continuous = False

    def sample(self, interface):
        window = self.window
        if window is not None:
            level, retries = station_radio_metrics(interface)
            if window is self.window:
                now = time.monotonic()
                if level is not None:
                    self.level = (window, now, level)
                if retries is not None:
                    self.retries = (window, now, retries)

                station = read_station_sample(interface)
                if window is self.window:
                    self.record_station(window, time.monotonic(), station)

    def record_station(self, window, now, station):
        if station is None:
            self.continuous = False
            return
        history_window, history = self.history
        if not self.continuous or history_window is not window:
            history = ()
        history = tuple((at, item) for at, item in history if 0 <= now - at <= STATION_HISTORY_S)
        if history:
            at, last = history[-1]
            changed = station.peer != last.peer
            if station.connected_s is not None and last.connected_s is not None:
                changed |= abs((station.connected_s - last.connected_s) - (now - at)) > 3
            for field in ('retries', 'failed'):
                current = getattr(station, field)
                if current is not None and any(getattr(item, field) is not None and current < getattr(item, field)
                                               for _, item in history):
                    changed = True
            if changed:
                history = ()
        self.history = window, (*history[-STATION_HISTORY_INTERVALS:], (now, station))
        self.continuous = True

    def station_summary(self, now):
        history_window, history = self.history
        if history_window is not self.window:
            history = ()
        recent = [(at, item) for at, item in history if 0 <= now - at <= STATION_HISTORY_S]
        last = recent[-1][1] if recent else None

        def total_and_delta(field):
            counts = [getattr(item, field) for _, item in recent]
            if not counts or counts[-1] is None:
                return 'unknown', 'unknown'
            delta = counts[-1] - counts[0] if len(counts) >= 2 and None not in counts else 'unknown'
            return counts[-1], delta

        retries, retries_delta = total_and_delta('retries')
        failed, failed_delta = total_and_delta('failed')
        return (len(recent), int(1000 * (recent[-1][0] - recent[0][0])) if recent else 0,
                int(1000 * (now - recent[-1][0])) if recent else 'unknown',
                retries, retries_delta, failed, failed_delta,
                last.tx_bitrate if last and last.tx_bitrate is not None else 'unknown',
                last.rx_bitrate if last and last.rx_bitrate is not None else 'unknown')

    def value_and_age(self, reading, now):
        if reading is None or reading[0] is not self.window or reading[1] > now:
            return 'unknown', None
        return reading[2], now - reading[1]

    def run(self, interface):
        while True:
            self.sample(interface)
            time.sleep(SIGNAL_INTERVAL_S)


def atomic_write(path, content, mode=0o600):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'w') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def wired_management():
    approved = os.environ.get('MODULINKR_MANAGEMENT_IPV4', '')
    return bool(approved and set(approved.split(',')).intersection(connected_addresses(ethernet_only=True)))


class NetworkFailure(RuntimeError):
    pass


class NetworkManager:
    def __init__(self, interface, runner=subprocess.run):
        self.interface, self.runner = interface, runner

    def command(self, arguments, wait=5, optional=False):
        try:
            result = self.runner(['nmcli', '--wait', str(wait), *arguments],
                                 capture_output=True, text=True, timeout=wait + 5,
                                 env={**os.environ, 'LC_ALL': 'C', 'LANG': 'C'})
        except (OSError, subprocess.SubprocessError):
            raise NetworkFailure('networkmanager_unavailable') from None
        if result.returncode and not optional:
            # La salida de NetworkManager no se propaga: puede contener secretos.
            raise NetworkFailure('networkmanager_operation_failed')
        return result.stdout.strip() if result.returncode == 0 else ''

    @classmethod
    def discover(cls, runner=subprocess.run):
        manager = cls('', runner)
        rows = [fields(line) for line in manager.command(['-t', '-f', 'DEVICE,TYPE,STATE', 'device', 'status']).splitlines()]
        wifi = [row for row in rows if len(row) >= 3 and row[1] == 'wifi']
        connected = [row for row in wifi if row[2] == 'connected']
        candidates = connected if len(connected) == 1 else wifi
        if len(candidates) != 1:
            raise NetworkFailure('wifi_interface_ambiguous_or_missing')
        manager.interface = candidates[0][0]
        if manager.command(['-g', 'WIFI-PROPERTIES.AP', 'device', 'show', manager.interface]) != 'yes':
            raise NetworkFailure('wifi_ap_not_supported')
        return manager

    def observe(self):
        # GENERAL evita que nmcli rechace toda la consulta si su versión no expone el motivo.
        output = self.command(['-t', '-f', 'GENERAL,IP4.ADDRESS', 'device', 'show', self.interface])
        data = [fields(line) for line in output.splitlines()]
        values = {row[0]: ':'.join(row[1:]) for row in data if len(row) >= 2 and
                  (row[0] in ('GENERAL.STATE', 'GENERAL.REASON', 'GENERAL.CON-UUID') or row[0].startswith('IP4.ADDRESS'))}
        active = values.get('GENERAL.CON-UUID', '').strip('-')
        state = values.get('GENERAL.STATE', '').split(' ', 1)[0]
        reason = values.get('GENERAL.REASON', '').split(' ', 1)[0]
        ipv4_present = False
        address = ''
        for key, value in values.items():
            if key.startswith('IP4.ADDRESS'):
                try:
                    candidate = ipaddress.ip_interface(value).ip
                except ValueError:
                    continue
                if candidate.version == 4 and not candidate.is_unspecified:
                    ipv4_present = True
                    if not candidate.is_link_local:
                        address = str(candidate)
                        break
        mode = self.command(['-g', '802-11-wireless.mode', 'connection', 'show', 'uuid', active]) if active else ''
        return dict(uuid=active, ip=address, mode=mode, connected=state == '100' and bool(address),
                    nm_state=int(state) if re.fullmatch(r'[0-9]{1,3}', state) else 'unknown',
                    nm_reason=int(reason) if re.fullmatch(r'[0-9]{1,3}', reason) else 'unknown', ipv4_present=ipv4_present)

    def previous_profile(self, ap_uuid):
        profiles = []
        for line in self.command(['-t', '-f', 'UUID,TYPE,TIMESTAMP', 'connection', 'show']).splitlines():
            row = fields(line)
            if len(row) != 3 or row[1] not in ('wifi', '802-11-wireless') or row[0] == ap_uuid:
                continue
            if not re.fullmatch(r'[0-9a-fA-F-]{36}', row[0]):
                continue
            if self.command(['-g', '802-11-wireless.mode', 'connection', 'show', 'uuid', row[0]]) == 'ap':
                continue
            profiles.append((int(row[2]) if row[2].isdigit() else 0, row[0]))
        return max(profiles)[1] if profiles else ''

    def activate(self, keyfile, ap_uuid):
        self.command(['connection', 'load', str(keyfile)])
        self.command(['connection', 'up', 'uuid', ap_uuid, 'ifname', self.interface], wait=40)

    def deactivate(self, ap_uuid, preserve_profile=False):
        self.command(['connection', 'down', 'uuid', ap_uuid], wait=15)
        if not preserve_profile:
            self.command(['connection', 'delete', 'uuid', ap_uuid], optional=True)

    def retry(self, previous):
        self.command(['device', 'set', self.interface, 'autoconnect', 'yes'])
        if previous:
            self.command(['connection', 'up', 'uuid', previous, 'ifname', self.interface], wait=40)
        else:
            self.command(['device', 'wifi', 'rescan', 'ifname', self.interface], wait=15)

    def associated_stations(self):
        try:
            result = self.runner(['iw', 'dev', self.interface, 'station', 'dump'], capture_output=True,
                                 text=True, timeout=5, env={**os.environ, 'LC_ALL': 'C', 'LANG': 'C'})
        except (OSError, subprocess.SubprocessError):
            raise NetworkFailure('wifi_clients_unavailable') from None
        if result.returncode:
            raise NetworkFailure('wifi_clients_unavailable')
        if len(result.stdout) > 16384:
            raise NetworkFailure('wifi_clients_response_invalid')
        stations = re.findall(r'^Station ([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+\(on [^\n]+\)\s*$', result.stdout, re.M)
        if result.stdout.strip() and not stations:
            raise NetworkFailure('wifi_clients_response_invalid')
        return {station.lower() for station in stations}

    def client_count(self):
        return len(self.associated_stations())

    def associated_client(self, address):
        kwargs = dict(capture_output=True, text=True, timeout=2, env={**os.environ, 'LC_ALL': 'C', 'LANG': 'C'})
        try:
            result = self.runner(['ip', '-4', '-j', 'neigh', 'show', 'to', address, 'dev', self.interface], **kwargs)
            if result.returncode or len(result.stdout) > 4096:
                return False
            entries = json.loads(result.stdout)
            if not isinstance(entries, list) or len(entries) != 1:
                return False
            entry = entries[0]
            if not isinstance(entry, dict) or entry.get('dst') != address:
                return False
            state = entry.get('state')
            if not isinstance(state, list) or not any(flag in ('REACHABLE', 'STALE', 'DELAY', 'PROBE') for flag in state):
                return False
            mac = entry.get('lladdr', '')
            if not isinstance(mac, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', mac):
                return False
            return mac.lower() in self.associated_stations()
        except (ValueError, OSError, subprocess.SubprocessError, NetworkFailure):
            return False


class Recovery:
    def __init__(self, manager, state_dir, keyfile, machine_id, clock=time.monotonic, *,
                 network_path=NETWORK_STATE, profile_manager=NetworkProfileManager):
        self.manager, self.clock = manager, clock
        self.state_path = Path(state_dir) / 'state.json'
        self.keyfile = Path(keyfile)
        self.ssid = 'ML-' + hashlib.sha256(machine_id.encode()).hexdigest()[:6].upper()
        stored = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.ap_uuid = str(uuid.UUID(stored['ap_uuid'])) if stored.get('ap_uuid') else str(uuid.uuid4())
        self.previous = str(uuid.UUID(stored['previous'])) if stored.get('previous') else ''
        self.phase, self.ip = 'waiting', ''
        self.password = ''
        self.offline_since = None
        self.observed_loss = None
        self.station_metrics = StationMetrics()
        self.next_attempt = 0.0
        self.next_auto_retry = None
        self.auto_deferred = None
        self.restore_pending = self.keyfile.is_file()
        self.requested = threading.Event()
        self.lock = threading.RLock()
        self.network_path = network_path
        self.profile_manager = profile_manager
        self.provision_request = None
        self.provision_state = 'idle'
        self.persist()

    def persist(self):
        atomic_write(self.state_path, json.dumps(dict(ap_uuid=self.ap_uuid, previous=self.previous)))

    def status(self):
        with self.lock:
            return dict(phase=self.phase, ssid=self.ssid if self.phase == 'hotspot' else '',
                        ip=self.ip, password=self.password if self.phase == 'hotspot' else '')

    def update(self, phase, ip='', password=''):
        with self.lock:
            previous = self.phase
            self.phase, self.ip, self.password = phase, ip, password
        if previous != phase:
            LOG.info('event=wifi.recovery.phase_changed previous=%s current=%s', previous, phase)
        if phase == 'hotspot' and (previous != phase or self.next_auto_retry is None):
            self.next_auto_retry = self.clock() + RETRY_INTERVAL
        elif phase != 'hotspot':
            self.next_auto_retry = None
            self.auto_deferred = None

    def request_retry(self):
        with self.lock:
            allowed = (self.phase == 'hotspot' and self.provision_state != 'connecting'
                       and not network_change_pending(path=self.network_path))
            if allowed:
                self.requested.set()
        return allowed

    def is_hotspot(self, observation):
        return (observation['uuid'] == self.ap_uuid and observation['mode'] == 'ap'
                and observation['connected'])

    def provision(self, data, submit=False):
        if not isinstance(data, dict):
            return dict(allowed=False)
        client, local = data.get('peer'), data.get('local')
        if not isinstance(client, str) or not isinstance(local, str):
            return dict(allowed=False)
        try:
            client, local = str(ipaddress.IPv4Address(client)), str(ipaddress.IPv4Address(local))
        except ValueError:
            return dict(allowed=False)
        with self.lock:
            if self.phase != 'hotspot' or local != self.ip or client == local:
                return dict(allowed=False)
        try:
            observation = self.manager.observe()
            if not self.is_hotspot(observation) or local != observation['ip'] or not self.manager.associated_client(client):
                return dict(allowed=False)
        except NetworkFailure:
            return dict(allowed=False)
        with self.lock:
            if self.phase != 'hotspot' or local != self.ip:
                return dict(allowed=False)
            if not submit:
                return dict(allowed=True, state=self.provision_state)
            if self.provision_state == 'connecting' or self.requested.is_set() or network_change_pending(path=self.network_path):
                return dict(allowed=True, error='busy')
            try:
                profile = validate_profile(dict(interface=self.manager.interface, kind='wifi', method='auto', dns_auto=True,
                                                ssid=data.get('ssid'), password=data.get('password', '')))
            except NetworkInputError as error:
                return dict(allowed=True, error='invalid', field=error.field)
            self.provision_request = (profile, self.clock() + PROVISION_RESPONSE_DELAY)
            self.provision_state = 'connecting'
        LOG.info('event=wifi.recovery.provision_requested')
        return dict(allowed=True, state='connecting')

    def provision_operation(self):
        try:
            operation = json.loads(self.network_path.read_text())
        except (OSError, ValueError):
            return None
        if (isinstance(operation, dict) and operation.get('source') == 'hotspot'
                and operation.get('state') in ('prepared', 'applying', 'unconfirmed')):
            return operation
        return None

    def provision_failed(self, observation, controller=None, identifier=None):
        if controller is not None and identifier is not None:
            try:
                controller.rollback(identifier)
            except Exception as error:
                log_failure('wifi.recovery.provision_rollback_failed', error)
                return
        with self.lock:
            self.provision_state = 'failed'
        LOG.warning('event=wifi.recovery.provision_failed')
        observation = self.observe() if identifier is not None else observation
        if self.is_hotspot(observation):
            self.update('hotspot', observation['ip'], self.load_password())
            return
        foreign_ap = observation['mode'] == 'ap' and observation['uuid'] != self.ap_uuid
        if not foreign_ap and self.keyfile.is_file():
            self.restore_pending = True
            self.next_attempt = self.clock() + 30
            if observation['mode'] != 'ap':
                self.activate_hotspot(reuse_key=True)

    def provision_tick(self, observation):
        with self.lock:
            request = self.provision_request
            if request and self.clock() < request[1]:
                return True
            self.provision_request = None
            connecting = self.provision_state == 'connecting'
        operation = self.provision_operation()
        if not request and not operation:
            if connecting:
                self.provision_failed(observation)
                return True
            return False
        controller = None
        try:
            if request and (not self.is_hotspot(observation) or network_change_pending(path=self.network_path)):
                with self.lock:
                    self.provision_state = 'failed'
                LOG.warning('event=wifi.recovery.provision_canceled')
                return True
            with self.lock:
                self.provision_state = 'connecting'
                self.update('reconnecting')
            controller = ChangeController(self.profile_manager(), self.network_path, source='hotspot')
            if request:
                operation = controller.prepare(request[0], timeout=PROVISION_TIMEOUT)
            if operation['state'] == 'unconfirmed' or controller.now() >= operation['deadline']:
                self.provision_failed(observation, controller, operation['id'])
            elif operation['state'] == 'prepared':
                controller.activate(operation['id'])
            elif (observation['uuid'] == operation['uuid'] and observation['mode'] == 'infrastructure'
                  and observation['connected']):
                controller.confirm(operation['id'])
                with self.lock:
                    self.provision_state = 'idle'
                LOG.info('event=wifi.recovery.provision_confirmed')
                return False
            elif observation.get('nm_state') == 120:
                self.provision_failed(observation, controller, operation['id'])
        except Exception as error:
            log_failure('wifi.recovery.provision_error', error)
            self.provision_failed(observation, controller, operation and operation.get('id'))
        return True

    def load_password(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read(self.keyfile)
        value = config.get('wifi-security', 'psk', fallback='')
        if not re.fullmatch(r'[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{5}', value):
            raise NetworkFailure('hotspot_key_unavailable')
        return value

    def prepare(self):
        password = generate_password()
        content = (
            f'[connection]\nid=ModuLinkr recovery\nuuid={self.ap_uuid}\ntype=wifi\n'
            f'interface-name={self.manager.interface}\nautoconnect=false\n\n'
            f'[wifi]\nmode=ap\nssid={self.ssid}\n\n'
            f'[wifi-security]\nkey-mgmt=wpa-psk\nproto=rsn;\npairwise=ccmp;\ngroup=ccmp;\npsk={password}\n\n'
            '[ipv4]\nmethod=shared\n\n[ipv6]\nmethod=disabled\n')
        atomic_write(self.keyfile, content)
        with self.lock:
            self.provision_state = 'idle'
        return password

    def use_connection(self, observation, changing):
        if not changing and self.previous != observation['uuid']:
            self.previous = observation['uuid']
            self.persist()
        if self.phase != 'connected':
            LOG.info('event=wifi.recovery.connected')
        self.update('connected', observation['ip'])
        self.offline_since = None
        self.restore_pending = False
        if not changing and self.keyfile.exists():
            self.manager.command(['connection', 'delete', 'uuid', self.ap_uuid], optional=True)
            self.keyfile.unlink(missing_ok=True)

    def observe(self):
        observation = self.manager.observe()
        connected = observation['connected'] and observation['mode'] != 'ap'
        nm_state = observation.get('nm_state', 'unknown')
        ipv4_present = int(observation.get('ipv4_present', bool(observation['ip'])))
        if connected and self.station_metrics.window is None:
            self.station_metrics.window = object()
            if self.observed_loss is not None:
                LOG.info('event=wifi.uplink.restored nm_state=%s ipv4_present=%d outage_ms=%d',
                         nm_state, ipv4_present, int(1000 * (self.clock() - self.observed_loss)))
                self.observed_loss = None
        elif not connected and self.station_metrics.window is not None:
            now = self.clock()
            level, signal_age = self.station_metrics.value_and_age(self.station_metrics.level, now)
            retries, retry_age = self.station_metrics.value_and_age(self.station_metrics.retries, now)
            signal_status = 'unavailable'
            if signal_age is not None:
                signal_status = 'fresh' if signal_age < SIGNAL_MAX_AGE_S else 'stale'
            station = self.station_metrics.station_summary(now)
            self.station_metrics.window = None
            self.observed_loss = now
            LOG.warning('event=wifi.uplink.lost nm_state=%s nm_reason=%s ipv4_present=%d signal_status=%s '
                        'last_signal_dbm=%s last_signal_age_ms=%s discard_retries_total=%s discard_retries_age_ms=%s '
                        'station_samples=%d station_span_ms=%d station_last_age_ms=%s '
                        'tx_retries_total=%s tx_retries_delta=%s tx_failed_total=%s tx_failed_delta=%s '
                        'tx_bitrate_mbps=%s rx_bitrate_mbps=%s',
                        nm_state, observation.get('nm_reason', 'unknown'), ipv4_present, signal_status,
                        level if signal_status == 'fresh' else 'unknown',
                        int(1000 * signal_age) if signal_age is not None else 'unknown', retries,
                        int(1000 * retry_age) if retry_age is not None else 'unknown', *station)
        return observation

    def activate_hotspot(self, reuse_key=False):
        self.update('activating')
        if reuse_key:
            self.load_password()
        else:
            self.prepare()
        try:
            self.manager.activate(self.keyfile, self.ap_uuid)
        except NetworkFailure as error:
            self.update('waiting')
            log_failure('wifi.recovery.activation_failed', error)
            return
        LOG.info('event=wifi.recovery.hotspot_activated')
        confirmed = self.observe()
        # Solo se publica la clave después de confirmar asociación AP e IP.
        if confirmed['uuid'] == self.ap_uuid and confirmed['mode'] == 'ap' and confirmed['connected']:
            self.restore_pending = False
            self.update('hotspot', confirmed['ip'], self.load_password())

    def defer_retry(self, reason, clients=None):
        signature = (reason, clients)
        if self.auto_deferred != signature:
            LOG.info('event=wifi.recovery.retry_deferred source=timer reason=%s clients=%s',
                     reason, clients if clients is not None else 'unknown')
            self.auto_deferred = signature

    def automatic_retry(self, changing):
        wired = wired_management()
        if not wired and (self.next_auto_retry is None or self.clock() < self.next_auto_retry):
            return
        if changing or network_change_pending():
            self.defer_retry('network_change_pending')
            return
        if not wired and not self.previous:
            self.defer_retry('saved_profile_unavailable')
            return
        try:
            clients = self.manager.client_count()
        except NetworkFailure as error:
            log_failure('wifi.recovery.clients_failed', error)
            self.defer_retry('client_state_unknown')
            return
        if type(clients) is not int or clients < 0:
            self.defer_retry('client_state_unknown')
            return
        if clients:
            self.defer_retry('clients_connected', clients)
            return
        # Se vuelve a comprobar el cambio pendiente justo antes de cerrar el AP.
        if network_change_pending():
            self.defer_retry('network_change_pending')
            return
        with self.lock:
            if self.provision_state == 'connecting':
                self.defer_retry('network_change_pending')
                return
            if wired:
                # Se libera el AP solo cuando no queda ninguna estación ni cambio de red en curso.
                self.manager.deactivate(self.ap_uuid)
                self.keyfile.unlink(missing_ok=True)
                self.offline_since = None
                self.restore_pending = False
                self.update('waiting')
                LOG.info('event=wifi.recovery.hotspot_closed reason=wired_management')
                return
            self.restore_pending = True
            self.offline_since = self.clock()
            self.update('reconnecting')
        LOG.info('event=wifi.recovery.retry_requested source=timer')
        self.manager.deactivate(self.ap_uuid, preserve_profile=True)
        try:
            self.manager.retry(self.previous)
        except NetworkFailure as error:
            log_failure('wifi.recovery.retry_failed', error)
        observation = self.observe()
        changing = network_change_pending()
        if observation['connected'] and observation['mode'] != 'ap':
            self.use_connection(observation, changing)
            LOG.info('event=wifi.recovery.retry_result source=timer result=connected')
        elif observation['mode'] == 'ap' and observation['uuid'] != self.ap_uuid:
            self.restore_pending = False
            self.update('unmanaged')
        elif not changing:
            self.next_attempt = self.clock() + 30
            self.activate_hotspot(reuse_key=True)
            LOG.info('event=wifi.recovery.retry_result source=timer result=hotspot_restored' if
                     self.phase == 'hotspot' else 'event=wifi.recovery.retry_result source=timer result=restore_pending')

    def tick(self):
        now = self.clock()
        changing = network_change_pending(self.manager.interface)
        observation = self.observe()
        with self.lock:
            provisioning = self.provision_state == 'connecting'
        if provisioning or self.provision_operation():
            try:
                with network_operation_lock(self.network_path, blocking=False):
                    if self.provision_tick(observation):
                        return
            except BlockingIOError:
                return
        own_ap = observation['uuid'] == self.ap_uuid and observation['mode'] == 'ap'
        if own_ap and not observation['connected']:
            if self.restore_pending and not changing and now >= self.next_attempt:
                self.next_attempt = now + 30
                self.activate_hotspot(reuse_key=True)
                return
            self.update('activating')
            return
        if own_ap and observation['connected']:
            self.restore_pending = False
            password = self.load_password()
            self.update('hotspot', observation['ip'], password)
            if not self.requested.is_set():
                self.automatic_retry(changing)
                return
            if changing or network_change_pending(path=self.network_path):
                self.requested.clear()
                return
            with self.lock:
                self.update('reconnecting')
                self.requested.clear()
            self.manager.deactivate(self.ap_uuid)
            self.keyfile.unlink(missing_ok=True)
            self.offline_since = self.clock()
            LOG.info('event=wifi.recovery.retry_requested source=prg')
            try:
                self.manager.retry(self.previous)
            except NetworkFailure as error:
                log_failure('wifi.recovery.retry_failed', error)
            return
        self.requested.clear()
        if observation['mode'] == 'ap':
            # No se sustituye un punto de acceso ajeno a esta recuperación.
            self.update('unmanaged')
            self.offline_since = None
            self.restore_pending = False
            return
        if observation['connected']:
            self.use_connection(observation, changing)
            return
        if not self.restore_pending and wired_management():
            # Se mantiene una sesión de recuperación que ya tenga clientes.
            self.offline_since = None
            self.update('waiting')
            return
        if self.restore_pending:
            if not network_change_pending() and now >= self.next_attempt:
                self.next_attempt = now + 30
                self.activate_hotspot(reuse_key=True)
            return
        self.update('waiting')
        if self.offline_since is None:
            self.offline_since = now
            if not self.previous:
                self.previous = self.manager.previous_profile(self.ap_uuid)
                self.persist()
        if changing or now - self.offline_since < TIMEOUT or now < self.next_attempt:
            return
        self.next_attempt = now + 30
        self.activate_hotspot()


class ControlServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


class ControlHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        _, uid, _ = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
        provision_uid = getattr(self.server, 'provision_uid', self.server.allowed_uid)
        if uid not in (0, self.server.allowed_uid, provision_uid):
            return
        command = self.rfile.readline(PROVISION_COMMAND_LIMIT + 1)
        verb, separator, arguments = command.partition(b' ')
        if uid in (0, provision_uid) and verb in (b'provision_status', b'provision_wifi'):
            if separator and len(command) <= PROVISION_COMMAND_LIMIT and arguments.endswith(b'\n'):
                try:
                    payload = json.loads(arguments)
                except (UnicodeError, ValueError):
                    payload = None
                reply = self.server.recovery.provision(payload, submit=verb == b'provision_wifi')
            else:
                reply = dict(allowed=False)
        elif uid in (0, self.server.allowed_uid) and command == b'status\n':
            reply = self.server.recovery.status()
        elif uid in (0, self.server.allowed_uid) and command == b'retry\n':
            reply = dict(accepted=self.server.recovery.request_retry())
        else:
            reply = dict(error='invalid_command')
        self.wfile.write(json.dumps(reply).encode() + b'\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='/etc/modulinkr/wifi-recovery.json')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        try:
            manager = NetworkManager.discover()
        except NetworkFailure as error:
            if str(error) in ('wifi_interface_ambiguous_or_missing', 'wifi_ap_not_supported') and wired_management():
                return
            raise
        print(json.dumps(dict(interface=manager.interface, ap_supported=True)))
        return
    if os.geteuid() != 0:
        raise SystemExit('La recuperación Wi-Fi requiere root.')
    logging.getLogger('dbus.connection').disabled = True
    config = json.loads(Path(args.config).read_text())
    manager = NetworkManager(config['interface'])
    recovery = Recovery(manager, '/var/lib/modulinkr-wifi',
                        '/run/NetworkManager/system-connections/modulinkr-recovery.nmconnection',
                        Path('/etc/machine-id').read_text().strip())
    path = Path(SOCKET)
    path.unlink(missing_ok=True)
    with ControlServer(str(path), ControlHandler) as server:
        server.allowed_uid = config['uid']
        server.provision_uid = config.get('provision_uid', config['uid'])
        server.recovery = recovery
        os.chown(path, 0, grp.getgrnam(config['group']).gr_gid)
        os.chmod(path, 0o660)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # La lectura opcional del controlador queda fuera del bucle que gobierna el hotspot.
        try:
            threading.Thread(target=recovery.station_metrics.run, args=(manager.interface,), daemon=True).start()
        except RuntimeError as error:
            log_failure('wifi.signal.unavailable', error)
        while True:
            try:
                recovery.tick()
            except (NetworkFailure, OSError, ValueError) as error:
                log_failure('wifi.recovery.observation_failed', error)
            time.sleep(2)


if __name__ == '__main__':
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(level=logging.INFO, format='%(asctime)sZ %(levelname)-8s %(name)-24s %(message)s',
                        datefmt='%Y-%m-%dT%H:%M:%S')
    main()
