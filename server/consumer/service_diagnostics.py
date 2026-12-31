"""Comparte entre servicios solo el vencimiento del diagnóstico temporal."""
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time


SERVICES = ('api', 'consumer', 'monitor', 'alarms')
DURATION = 15 * 60
TRACES = {service: logging.getLogger(f'modulinkr.{service}.diagnostic') for service in SERVICES}
for trace in TRACES.values():
    trace.setLevel(logging.DEBUG)


def now():
    return int(time.time())


def marker(service):
    if service not in SERVICES:
        raise ValueError('diagnostic_service_invalid')
    return Path(os.environ.get('MODULINKR_DIAGNOSTIC_DIRECTORY', '/run/modulinkr-diagnostics')) / service


def expiry(service):
    try:
        deadline = int(marker(service).read_text(encoding='ascii'))
    except (OSError, ValueError):
        return None
    return deadline if 0 < deadline - now() <= DURATION else None


def change(service, enabled):
    path = marker(service)
    if not enabled:
        path.unlink(missing_ok=True)
        return None
    active = expiry(service)
    if active is not None:
        return active
    deadline = now() + DURATION
    # El directorio solo admite escrituras de la API. El consumidor lee el plazo con su propia cuenta.
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(str(deadline).encode('ascii'))
            output.flush()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return deadline
