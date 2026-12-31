"""Perfil LoRa portable y recuperación sin sustituir la identidad de radio."""

from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
import hmac
import logging
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import tempfile
import time


RADIO_PROFILE_MEMBER = 'gateway/radio-profile.json'
RADIO_KEY_MEMBER = 'gateway/radio-key'
GET_NET = '/usr/local/libexec/modulinkr-web/get_net.sh'
SET_NET = '/usr/local/libexec/modulinkr-web/set_net.sh'
RECOVERY_KEY = '/etc/modulinkr/radio-recovery.key'
RANGES = {'network_id': (1, 254), 'frequency_hz': (100_000_000, 1_000_000_000),
          'sf': (7, 12), 'max_ttl': (1, 15)}
# Los límites físicos del perfil se aplican al canal completo, incluidos sus extremos.
REGION_BANDS = {'EU868': ('HF', 863, 870), 'US915': ('HF', 902, 928),
                'CN470': ('LF', 470, 510), 'AS923': ('HF', 920, 925)}
REGIONS = set(REGION_BANDS)
RADIO_HARDWARE = {'band': 'MODULINKR_LORA_BAND', 'tx_power_dbm': 'MODULINKR_TX_POWER_DBM'}
BANDWIDTHS = {125, 250, 500}
ENV_FIELDS = {'region': 'MODULINKR_LORA_REGION', 'frequency_hz': 'MODULINKR_LORA_FREQ_HZ',
              'network_id': 'MODULINKR_NETWORK_ID', 'sf': 'MODULINKR_SF',
              'bw_khz': 'MODULINKR_BW_KHZ', 'max_ttl': 'MODULINKR_MAX_TTL',
              'security_enabled': 'MODULINKR_SEC_ENABLED'}
DEFAULTS = {'region': 'EU868', 'frequency_hz': 869525000, 'network_id': 1, 'sf': 7, 'bw_khz': 125,
            'max_ttl': 4, 'security_enabled': False}
KEY_FIELD = 'MODULINKR_SEC_KEY'
_HEX = re.compile(r'[0-9a-fA-F]{32}\Z')
_GENERATION = re.compile(r'[0-9a-f]{32}\Z')
_UID = re.compile(r'[0-9a-f]{12}\Z')
_PROFILE_INVALID = 'gateway_backup_radio_profile_invalid'


class RadioBackupError(ValueError):
    pass


def radio_band(region, freq_hz, bw_khz):
    if (not isinstance(region, str) or region not in REGION_BANDS or type(freq_hz) is not int
            or type(bw_khz) is not int or bw_khz not in BANDWIDTHS):
        raise RadioBackupError(_PROFILE_INVALID)
    band, low, high = REGION_BANDS[region]
    half_width = bw_khz * 500
    if not low * 1_000_000 + half_width <= freq_hz <= high * 1_000_000 - half_width:
        raise RadioBackupError(_PROFILE_INVALID)
    return band


@dataclass(frozen=True)
class LoRaProfile:
    values: dict
    key: str = field(default='', repr=False)

    def service_profile(self):
        values = dict(self.values)
        values['freq_hz'] = values.pop('frequency_hz')
        values['sec_key'] = self.key
        return values

    def equivalent(self, other):
        return self.values == other.values and hmac.compare_digest(self.key, other.key)


def is_compose():
    return os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container'


def validate_profile(values, key='', *, allow_missing_key=False):
    if (not isinstance(values, dict) or set(values) not in (set(ENV_FIELDS), ENV_FIELDS.keys() | RADIO_HARDWARE.keys())
            or type(values['security_enabled']) is not bool or not isinstance(values['region'], str)
            or values['region'] not in REGIONS or type(values['bw_khz']) is not int
            or values['bw_khz'] not in BANDWIDTHS
            or any(type(values[field]) is not int or not low <= values[field] <= high
                   for field, (low, high) in RANGES.items())):
        raise RadioBackupError(_PROFILE_INVALID)
    band = radio_band(values['region'], values['frequency_hz'], values['bw_khz'])
    if 'band' in values and (values['band'] != band or type(values['tx_power_dbm']) is not int
                             or not 2 <= values['tx_power_dbm'] <= 22):
        raise RadioBackupError(_PROFILE_INVALID)
    if not isinstance(key, str) or key and not _HEX.fullmatch(key) or key and not values['security_enabled']:
        raise RadioBackupError(_PROFILE_INVALID)
    if values['security_enabled'] and not key and not allow_missing_key:
        raise RadioBackupError('gateway_backup_radio_key_required')
    return LoRaProfile(dict(values), key.lower())


def radio_profile_commitment(profile):
    if not isinstance(profile, LoRaProfile):
        raise RadioBackupError(_PROFILE_INVALID)
    normalized = validate_profile(profile.values, profile.key)
    if not normalized.values['security_enabled'] or not any(bytes.fromhex(normalized.key)):
        raise RadioBackupError(_PROFILE_INVALID)
    payload = json.dumps({'profile': normalized.values, 'key': normalized.key}, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode('ascii')
    return sha256(b'ModuLinkr gateway recovery radio profile v1\0' + payload).hexdigest()


def _get_from_env(env):
    values = {}
    for field, variable in ENV_FIELDS.items():
        value = env.get(variable) or str(DEFAULTS[field])
        if field == 'security_enabled':
            value = env.get(variable) or '0'
            if value not in ('0', '1'):
                raise RadioBackupError(_PROFILE_INVALID)
            values[field] = value == '1'
        elif field == 'region':
            values[field] = value
        else:
            if not re.fullmatch(r'[0-9]{1,10}', value):
                raise RadioBackupError(_PROFILE_INVALID)
            values[field] = int(value)
    band = env.get(RADIO_HARDWARE['band'])
    if band and band != 'UNCONFIRMED':
        power = env.get(RADIO_HARDWARE['tx_power_dbm']) or ''
        if not re.fullmatch(r'[0-9]{1,2}', power):
            raise RadioBackupError(_PROFILE_INVALID)
        values.update(band=band, tx_power_dbm=int(power))
    return validate_profile(values, (env.get(KEY_FIELD) or '') if values['security_enabled'] else '')


def _sudo(script, *, data=None, timeout):
    try:
        done = subprocess.run(['/usr/bin/sudo', '-n', script], input=data, capture_output=True,
                              text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RadioBackupError('gateway_backup_radio_configuration_unavailable')
        return done.stdout
    except (OSError, subprocess.SubprocessError):
        raise RadioBackupError('gateway_backup_radio_configuration_unavailable') from None


def _native_profile():
    values = {}
    allowed = {*ENV_FIELDS.values(), *RADIO_HARDWARE.values(), KEY_FIELD}
    for line in _sudo(GET_NET, data='', timeout=15).splitlines():
        name, sep, value = line.partition('=')
        if sep and name in allowed:
            if name in values:
                raise RadioBackupError(_PROFILE_INVALID)
            values[name] = value
    return _get_from_env(values)


def _private_read(path, maximum=4096):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or not 0 < info.st_size <= maximum):
            raise RadioBackupError(_PROFILE_INVALID)
        data = stream.read(maximum + 1)
        if len(data) != info.st_size:
            raise RadioBackupError(_PROFILE_INVALID)
        return data


def _private_write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
        try:
            target.write(content)
            target.flush()
            os.fchmod(target.fileno(), 0o600)
            os.fsync(target.fileno())
            temporary.replace(path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)


def _write_json(path, value):
    _private_write(path, json.dumps(value, separators=(',', ':'), sort_keys=True).encode())


def _read_json(path):
    try:
        return json.loads(_private_read(path))
    except (UnicodeError, ValueError) as error:
        if isinstance(error, RadioBackupError):
            raise
        raise RadioBackupError(_PROFILE_INVALID) from None


def _runtime_path(database, status=False):
    path = Path(database).parent
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise RadioBackupError('gateway_backup_radio_configuration_unavailable')
    return path / ('.modulinkr-radio-active.json' if status else '.modulinkr-radio-recovery.json')


def _runtime_entry(database, status=False):
    value = _read_json(_runtime_path(database, status))
    fields = {'profile', 'key', 'device_uid', 'generation'} | ({'ready'} if status else set())
    if not status and isinstance(value, dict) and 'radio_sessions_reserved' in value:
        fields.add('radio_sessions_reserved')
    if (not isinstance(value, dict) or set(value) != fields
            or not isinstance(value['device_uid'], str) or not _UID.fullmatch(value['device_uid'])
            or value['device_uid'] == '000000000000'
            or not isinstance(value['generation'], str) or not _GENERATION.fullmatch(value['generation'])
            or 'radio_sessions_reserved' in fields and type(value['radio_sessions_reserved']) is not bool
            or status and type(value['ready']) is not bool):
        raise RadioBackupError(_PROFILE_INVALID)
    return value, validate_profile(value['profile'], value['key'])


def requested_profile(database):
    try:
        return _runtime_entry(database)
    except FileNotFoundError:
        return None


def report_profile(database, profile, uid, generation, ready):
    _write_json(_runtime_path(database, True), {'profile': profile.values, 'key': profile.key, 'device_uid': uid,
                                                'generation': generation, 'ready': bool(ready)})


def migration_active(conn):
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='net_migration'").fetchone()
    return bool(exists and conn.execute("SELECT 1 FROM net_migration WHERE state IN ('programada','saltada') LIMIT 1").fetchone())


def _require_idle(database):
    try:
        with closing(sqlite3.connect(Path(database).absolute().as_uri() + '?mode=ro', uri=True, timeout=3)) as source:
            if migration_active(source):
                raise RadioBackupError('gateway_backup_radio_migration_active')
    except sqlite3.Error:
        raise RadioBackupError('gateway_backup_radio_configuration_unavailable') from None


def _current_profile(database, platform, device_uid=None):
    if platform == 'compose':
        try:
            active, profile = _runtime_entry(database, True)
            if device_uid is not None and active['device_uid'] != device_uid:
                raise RadioBackupError('gateway_backup_radio_configuration_unavailable')
            return profile
        except FileNotFoundError:
            raise RadioBackupError('gateway_backup_radio_configuration_unavailable') from None
    return _native_profile()


def read_radio_profile(database):
    _require_idle(database)
    profile = _current_profile(database, 'compose' if is_compose() else 'native')
    _require_idle(database)
    return profile


def capture_radio_profile(stage, database, *, include_key=True, previous=None):
    profile = read_radio_profile(database)
    if previous is not None and not previous.equivalent(profile):
        raise RadioBackupError('gateway_backup_radio_profile_changed')
    path = stage / RADIO_PROFILE_MEMBER
    _write_json(path, profile.values)
    output = {RADIO_PROFILE_MEMBER: path}
    if include_key and profile.key:
        key_path = stage / RADIO_KEY_MEMBER
        _private_write(key_path, profile.key.encode('ascii'))
        output[RADIO_KEY_MEMBER] = key_path
    return output


def _read_key(path):
    try:
        return _private_read(path, 33).decode('ascii').removesuffix('\n')
    except UnicodeError:
        raise RadioBackupError(_PROFILE_INVALID) from None


def check_setup_hardware(stage, directory):
    """Contrasta la radio instalada antes de modificar el destino de una recuperación."""
    marker = Path(directory) / 'radio-hardware.json'
    if not os.path.lexists(marker) and not os.environ.get('MODULINKR_SETUP_DIRECTORY'):
        return
    try:
        actual = _read_json(marker)['band']
        profile = validate_profile(_read_json(stage / RADIO_PROFILE_MEMBER), allow_missing_key=True)
    except (OSError, KeyError, TypeError, ValueError):
        logging.getLogger('modulinkr.setup').warning('event=setup.radio_restore_rejected reason=profile_missing_or_invalid')
        raise RadioBackupError(_PROFILE_INVALID) from None
    values = profile.values
    expected = radio_band(values['region'], values['frequency_hz'], values['bw_khz'])
    if actual != expected:
        logging.getLogger('modulinkr.setup').warning('event=setup.radio_restore_rejected reason=band_mismatch expected=%s', expected)
        raise RadioBackupError('setup_radio_band_mismatch')
    logging.getLogger('modulinkr.setup').info('event=setup.radio_restore_checked band=%s region=%s', expected, values['region'])


def load_radio_profile(stage, *, recovery_key=None):
    wire = stage / RADIO_PROFILE_MEMBER
    key_path = stage / RADIO_KEY_MEMBER
    if not os.path.lexists(wire):
        if os.path.lexists(key_path):
            raise RadioBackupError(_PROFILE_INVALID)
        return None
    values = _read_json(wire)
    profile = validate_profile(values, allow_missing_key=True)
    if os.path.lexists(key_path):
        key = _read_key(key_path)
    elif profile.values['security_enabled']:
        if recovery_key is not None:
            key = recovery_key
        else:
            key_file = Path(os.environ.get('MODULINKR_LORA_RECOVERY_KEY_FILE') or RECOVERY_KEY)
            try:
                key = _read_key(key_file)
            except FileNotFoundError:
                raise RadioBackupError('gateway_backup_radio_key_required') from None
            except OSError:
                raise RadioBackupError(_PROFILE_INVALID) from None
    else:
        key = ''
    return validate_profile(values, key)


def _native_restore(profile, database, *, timeout):
    encoded = dict(profile.values)
    encoded['security_enabled'] = int(encoded['security_enabled'])
    lines = [f'{name}={encoded[field]}' for field, name in ENV_FIELDS.items()]
    lines.extend(f'{name}={encoded[field]}' for field, name in RADIO_HARDWARE.items() if field in encoded)
    lines.append(KEY_FIELD + '=' + profile.key)
    started = time.time()
    _sudo(SET_NET, data='\n'.join(lines) + '\n', timeout=45)
    if not profile.equivalent(_native_profile()):
        raise RadioBackupError('gateway_backup_radio_profile_unconfirmed')
    deadline = time.monotonic() + timeout
    uri = Path(database).absolute().as_uri() + '?mode=ro'
    while time.monotonic() < deadline:
        _require_idle(database)
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=3)) as connection:
                row = connection.execute('SELECT t_updated, lora_link FROM gateway_status WHERE id = 1').fetchone()
            if row and row[0] >= started and row[1] == 1:
                return
        except sqlite3.OperationalError as error:
            if getattr(error, 'sqlite_errorcode', 0) & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise RadioBackupError('gateway_backup_radio_configuration_unavailable') from error
        time.sleep(0.5)
    raise RadioBackupError('gateway_backup_radio_profile_unconfirmed')


def _compose_restore(profile, database, device_uid, *, timeout, radio_sessions_reserved=False):
    current = requested_profile(database)
    if (current and current[0]['device_uid'] == device_uid and current[1].equivalent(profile)
            and current[0].get('radio_sessions_reserved', False) == radio_sessions_reserved):
        generation = current[0]['generation']
    else:
        generation = secrets.token_hex(16)
        request = {'profile': profile.values, 'key': profile.key, 'device_uid': device_uid, 'generation': generation}
        if radio_sessions_reserved:
            request['radio_sessions_reserved'] = True
        _write_json(_runtime_path(database), request)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _require_idle(database)
        try:
            active, effective = _runtime_entry(database, True)
        except FileNotFoundError:
            pass
        else:
            if (active['device_uid'], active['generation'], active['ready']) == (device_uid, generation, True):
                if effective.equivalent(profile):
                    return
                raise RadioBackupError('gateway_backup_radio_profile_unconfirmed')
        time.sleep(0.5)
    raise RadioBackupError('gateway_backup_radio_profile_unconfirmed')


def commission_radio(settings, *, database, device_uid, timeout=30):
    """Conserva el cifrado local y espera la confirmación del receptor antes de continuar."""
    _require_idle(database)
    platform = 'compose' if is_compose() else 'native'
    current = _current_profile(database, platform, device_uid)
    profile = validate_profile({**current.values, **settings}, current.key)
    if platform == 'compose':
        _compose_restore(profile, database, device_uid, timeout=timeout)
    else:
        _native_restore(profile, database, timeout=timeout)
    return profile


def check_radio_restore(profile, *, database, previous_uid, device_uid, radio_sessions_reserved=False):
    if profile is None:
        return None
    if not all(isinstance(uid, str) and _UID.fullmatch(uid) and uid != '000000000000'
               for uid in (previous_uid, device_uid)):
        raise RadioBackupError(_PROFILE_INVALID)
    _require_idle(database)
    platform = 'compose' if is_compose() else 'native'
    current = _current_profile(database, platform, device_uid)
    if 'band' in current.values and current.values['band'] != radio_band(
            profile.values['region'], profile.values['frequency_hz'], profile.values['bw_khz']):
        raise RadioBackupError('gateway_backup_radio_profile_invalid')
    if radio_sessions_reserved:
        from gateway_radio_sessions import RadioSessionLedger
        if previous_uid != device_uid or not profile.key or not RadioSessionLedger(database).has_reservation(device_uid):
            raise RadioBackupError('gateway_backup_radio_nonce_continuity_required')
        return platform
    if current.equivalent(profile) and (platform == 'native' or _runtime_entry(database, True)[0]['ready']):
        return None
    if profile.key and previous_uid == device_uid:
        raise RadioBackupError('gateway_backup_radio_nonce_continuity_required')
    return platform


def restore_radio_profile(profile, *, database, previous_uid, device_uid, timeout=45, radio_sessions_reserved=False):
    directory = os.environ.get('MODULINKR_SETUP_DIRECTORY')
    if profile and directory and not Path(os.environ.get('MODULINKR_IDENTITY_CONFIG') or '/var/lib/modulinkr-web/identity.json').exists():
        try:
            hardware = _read_json(Path(directory) / 'radio-hardware.json')
        except (OSError, ValueError):
            raise RadioBackupError('setup_radio_confirmation_required') from None
        if not isinstance(hardware, dict) or hardware.get('band') != radio_band(
                profile.values['region'], profile.values['frequency_hz'], profile.values['bw_khz']):
            raise RadioBackupError('setup_radio_band_mismatch')
        if 'band' not in profile.values:
            profile = validate_profile({**profile.values, 'band': hardware['band'], 'tx_power_dbm': 10}, profile.key)
    platform = check_radio_restore(profile, database=database, previous_uid=previous_uid, device_uid=device_uid,
                                   radio_sessions_reserved=radio_sessions_reserved)
    if platform is None:
        return
    if platform == 'native':
        _native_restore(profile, database, timeout=timeout)
    else:
        _compose_restore(profile, database, device_uid, timeout=timeout,
                         radio_sessions_reserved=radio_sessions_reserved)
    _require_idle(database)
