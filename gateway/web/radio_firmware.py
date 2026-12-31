"""Programa y comprueba la radio conectada al USB del Gateway."""
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile
import time

import serial
import firmwaremeta

SERVICE_HELPER = '/usr/local/libexec/modulinkr-radio-service'
# La apertura del puerto y la programación pueden reiniciar la radio LoRa.
# Ambos sondeos admiten la pausa configurable de hasta 20 s.
RADIO_BOOT_CONFIRMATION_TIMEOUT_S = 32


class RadioUpdateError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def image_metadata(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return dict(version=None, image_id=None, size=0)
    return dict(version=firmwaremeta.content_version(path, data),
                image_id=hashlib.sha256(data).hexdigest(), size=len(data))


def ready():
    return os.access(SERVICE_HELPER, os.X_OK) and importlib.util.find_spec('esptool') is not None


def validate_port(port):
    resolved = Path(port).resolve() if port else None
    if not resolved or not re.fullmatch(r'/dev/tty(?:USB|ACM)\d+', str(resolved)):
        raise RadioUpdateError('radio_gateway_usb_required')
    try:
        if not stat.S_ISCHR(resolved.stat().st_mode):
            raise RadioUpdateError('radio_gateway_usb_required')
    except OSError as error:
        raise RadioUpdateError('radio_gateway_usb_unavailable') from error
    return port


def image_parts(data):
    if len(data) <= 0x10000 or data[0] != 0xE9 or data[0x10000] != 0xE9:
        raise RadioUpdateError('radio_image_invalid')
    nvs = []
    for offset in range(0x8000, 0x9000, 32):
        if struct.unpack_from('<H', data, offset)[0] != 0x50AA:
            break
        if data[offset + 2:offset + 4] == b'\x01\x02':
            nvs.append(struct.unpack_from('<II', data, offset + 4))
    if nvs != [(0x9000, 0x5000)]:
        raise RadioUpdateError('radio_partition_layout_unsupported')
    return [(0, data[:0x9000]), (0xE000, data[0xE000:])]


def read_version(port, timeout=12, *, on_version=None):
    deadline = time.monotonic() + timeout
    contacted = False
    while time.monotonic() < deadline:
        try:
            with serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1) as connection:
                connection.dtr = connection.rts = False
                connection.port = port
                connection.open()
                connection.reset_input_buffer()
                while time.monotonic() < deadline:
                    connection.write(b'FW?\n')
                    contacted = True
                    line = connection.readline().decode('ascii', errors='replace').strip()
                    if line.startswith('[fw] version='):
                        version = line.removeprefix('[fw] version=')
                        if on_version:
                            try:
                                on_version(connection, version)
                            except OSError as error:
                                raise RadioUpdateError('radio_gateway_usb_unavailable') from error
                        return version
        except (serial.SerialException, OSError):
            time.sleep(0.2)
    if not contacted:
        raise RadioUpdateError('radio_gateway_usb_unavailable')
    raise RadioUpdateError('radio_boot_unconfirmed')


def service_action(action):
    try:
        result = subprocess.run(['sudo', '-n', SERVICE_HELPER, action], capture_output=True, timeout=50)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RadioUpdateError('radio_service_control_failed') from error
    if result.returncode:
        raise RadioUpdateError('radio_service_restore_failed' if action == 'resume' else 'radio_service_pause_failed')


def program(port, parts):
    with tempfile.TemporaryDirectory(prefix='modulinkr-radio-') as directory:
        command = ['/usr/bin/timeout', '--signal=TERM', '--kill-after=5s', '150s', sys.executable, '-m', 'esptool', '--chip', 'esp32s3', '--port', port, '--baud', '460800',
                   '--before', 'default-reset', '--after', 'hard-reset', 'write-flash', '--flash-size', 'keep']
        for index, (address, data) in enumerate(parts):
            image = Path(directory) / f'part-{index}.bin'
            image.write_bytes(data)
            command.extend([hex(address), str(image)])
        try:
            result = subprocess.run(command, capture_output=True, timeout=165)
        except subprocess.TimeoutExpired as error:
            raise RadioUpdateError('radio_write_timeout') from error
        except OSError as error:
            raise RadioUpdateError('radio_programmer_unavailable') from error
        if result.returncode:
            raise RadioUpdateError('radio_write_failed')


def write_verified(port, parts, version, report):
    report('writing')
    program(port, parts)
    report('verifying')
    if read_version(port, RADIO_BOOT_CONFIRMATION_TIMEOUT_S) != version:
        raise RadioUpdateError('radio_boot_unconfirmed')


def setup_device(port):
    """Solo se admite el puerto del servicio. Compose lo monta con un nombre fijo."""
    device = Path(port).resolve()
    if os.environ.get('MODULINKR_SETUP_PLATFORM') == 'container':
        if str(device) != '/dev/modulinkr-radio':
            raise RadioUpdateError('radio_gateway_usb_required')
    else:
        validate_port(port)
        if os.environ.get('MODULINKR_SETUP_AUTO_PORT') == '1':
            ports = [p for pattern in ('ttyUSB*', 'ttyACM*') for p in Path('/dev').glob(pattern)
                     if p.is_char_device()]
            if ports != [device]:
                raise RadioUpdateError('setup_radio_ambiguous')
    info = device.stat()
    # En el contenedor el nombre no identifica la clase de dispositivo.
    if not stat.S_ISCHR(info.st_mode) or os.major(info.st_rdev) not in (166, 188):
        raise RadioUpdateError('radio_gateway_usb_required')
    return [str(device), info.st_rdev, info.st_ino, info.st_ctime_ns]


def prepare_setup(path, port, job, report):
    device = setup_device(port)
    try:
        data = path.read_bytes()
    except OSError as error:
        raise RadioUpdateError('radio_image_invalid') from error
    parts = image_parts(data)
    version = firmwaremeta.content_version(path, data)
    digest = hashlib.sha256(data).hexdigest()
    if not firmwaremeta.release_number(version):
        raise RadioUpdateError('radio_image_invalid')
    try:
        installed = read_version(port, RADIO_BOOT_CONFIRMATION_TIMEOUT_S)
    except RadioUpdateError as error:
        if error.code != 'radio_boot_unconfirmed':
            raise
        # La falta de respuesta nunca identifica una placa. Se exige confirmación física.
        installed = None
    if installed is None:
        phase = 'install'
    else:
        number = firmwaremeta.release_number(installed) if len(installed) <= 40 else None
        if not number:
            raise RadioUpdateError('radio_identity_unconfirmed')
        phase = 'ready' if installed == version or number > firmwaremeta.release_number(version) else 'update'
    if setup_device(port) != device:
        raise RadioUpdateError('setup_radio_retry')
    label = os.environ.get('MODULINKR_SETUP_HOST_PORT', port) if port == '/dev/modulinkr-radio' else port
    target = dict(port=label, device=device, image=digest, installed=installed, available=version)
    if job['action'] == 'check':
        report(phase, **target)
        return
    if phase == 'ready' or job['action'] != phase or any(job.get(k) != v for k, v in target.items()):
        raise RadioUpdateError('setup_radio_retry')
    write_verified(port, parts, version, report)
    report('ready', installed=version)


def update(path, port, expected_version, expected_image_id, recovery, report):
    metadata = image_metadata(path)
    if metadata['version'] != expected_version or metadata['image_id'] != expected_image_id:
        raise RadioUpdateError('radio_image_changed')
    port = validate_port(port)
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_image_id:
        raise RadioUpdateError('radio_image_changed')
    parts = image_parts(data)
    report('preparing')
    try:
        service_action('pause')
        report('checking')
        try:
            installed = read_version(port, RADIO_BOOT_CONFIRMATION_TIMEOUT_S)
        except (RadioUpdateError, serial.SerialException):
            if not recovery:
                raise RadioUpdateError('radio_identity_unconfirmed')
            installed = None
        if installed:
            old, new = firmwaremeta.release_number(installed), firmwaremeta.release_number(expected_version)
            if old is not None and new is not None and old > new:
                raise RadioUpdateError('radio_downgrade_blocked')
            if not recovery and (old is None or new is None):
                raise RadioUpdateError('radio_identity_unconfirmed')
            if not recovery and installed == expected_version:
                raise RadioUpdateError('radio_image_already_installed')
        write_verified(port, parts, expected_version, report)
    finally:
        report('restoring')
        service_action('resume')
    report('completed')
