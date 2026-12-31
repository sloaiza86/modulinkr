"""Estado, conexión y programación de la radio por el USB del Gateway."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Request, Body
from fastapi.responses import JSONResponse

import configapi
import netstatus
import firmwaremeta
import sqlite3
import radio_firmware

LOG = logging.getLogger("modulinkr.web.radio")

# El árbol pi-service viaja junto a pi-web (mismo scp a la home del Pi).
SERVICE_DIR = Path(__file__).resolve().parent.parent / "pi-service"
SET_PORT_SH = Path("/usr/local/libexec/modulinkr-web/set_lora_port.sh")
RADIO_BIN   = SERVICE_DIR / "lora-radio.bin"


router = APIRouter(prefix="/api/radio")
_update_lock = threading.Lock()
_update_jobs = {}


def firmware_update_active():
    with _update_lock:
        return any(job['state'] == 'running' for job in _update_jobs.values())


def _update_worker(job_id, port, version, image_id, recovery, image_path):
    def report(phase):
        with _update_lock:
            _update_jobs[job_id]['phase'] = phase
    code = None
    try:
        radio_firmware.update(image_path, port, version, image_id, recovery, report)
    except radio_firmware.RadioUpdateError as error:
        code = error.code
    except Exception:
        LOG.exception('event=radio.firmware_update_failed')
        code = 'radio_update_failed'
    finally:
        with _update_lock:
            _update_jobs[job_id].update(state='failed' if code else 'done', code=code, finished_at=time.time())
        configapi._serial_lock.release()
        LOG.info('event=radio.firmware_update_finished operation_id=%s code=%s', job_id, code or 'confirmed')


@router.post('/firmware/update', operation_id='update_gateway_radio_firmware')
def update_firmware(body: dict = Body(...)):
    if set(body) != {'expected_version', 'expected_image_id', 'recovery'} or type(body['recovery']) is not bool:
        return JSONResponse(status_code=400, content={'error': 'radio_update_request_invalid'})
    image_path = available_image()
    metadata = radio_firmware.image_metadata(image_path)
    if not metadata['version'] or metadata['version'] != body['expected_version'] or metadata['image_id'] != body['expected_image_id']:
        return JSONResponse(status_code=409, content={'error': 'radio_image_changed'})
    if not radio_firmware.ready():
        return JSONResponse(status_code=503, content={'error': 'radio_update_unavailable'})
    import maintenanceapi
    maintenanceapi.check_operations()
    if not configapi._serial_lock.acquire(blocking=False):
        return JSONResponse(status_code=409, content={'error': 'radio_update_busy'})
    job_id = None
    try:
        radio_firmware.validate_port(configapi.GATEWAY_PORT)
        job_id = uuid.uuid4().hex
        with _update_lock:
            completed = [key for key, value in _update_jobs.items() if value['state'] != 'running']
            for key in completed[:-7]:
                del _update_jobs[key]
            job = dict(id=job_id, state='running', phase='preparing', version=metadata['version'], started_at=time.time(), code=None)
            _update_jobs[job_id] = job
        worker = threading.Thread(target=_update_worker, args=(job_id, configapi.GATEWAY_PORT, metadata['version'], metadata['image_id'], body['recovery'], image_path), daemon=True)
        worker.start()
    except radio_firmware.RadioUpdateError as error:
        configapi._serial_lock.release()
        return JSONResponse(status_code=409, content={'error': error.code})
    except Exception:
        if job_id:
            with _update_lock:
                _update_jobs[job_id].update(state='failed', code='radio_update_failed')
        configapi._serial_lock.release()
        raise
    LOG.info('event=radio.firmware_update_started operation_id=%s version=%s', job_id, metadata['version'])
    return JSONResponse(status_code=202, content=dict(job))


@router.get('/firmware/status', operation_id='gateway_radio_firmware_status')
def firmware_status(id: str | None = None, recent: bool = False):
    with _update_lock:
        if id is None:
            if recent:
                return {'jobs': [dict(job) for job in reversed(_update_jobs.values())]}
            return JSONResponse(status_code=422, content={'error': 'radio_update_request_invalid'})
        job = _update_jobs.get(id)
        return dict(job) if job else JSONResponse(status_code=404, content={'error': 'radio_update_not_found'})


def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": msg})


def _service_active(name: str) -> bool:
    r = subprocess.run(["systemctl", "is-active", name],
                       capture_output=True, text=True)
    return r.stdout.strip() == "active"


def _sudo(script: Path, stdin: str, timeout_s: float) -> tuple[bool, str]:
    """Ejecuta la acción privilegiada con sudo no interactivo. Devuelve
    (ok, salida). Sin la regla sudoers, sudo -n falla al instante."""
    try:
        r = subprocess.run(["sudo", "-n", str(script)], input=stdin, capture_output=True,
                           text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "la operación excedió el tiempo máximo"
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0 and "password is required" in out:
        return False, ("sudo sin regla para el visor: reejecutar el "
                       "instalador (sudoers de modulinkr-web)")
    return r.returncode == 0, out


def available_image():
    from update_gateway import selected_firmware
    return selected_firmware('radio', RADIO_BIN)


def installed_version(link=None):
    if link is None:
        link = netstatus.gateway_link_state()
    try:
        with netstatus._conn() as c:
            row = c.execute("SELECT version, port, ts FROM radio_identity WHERE id=1").fetchone()
        if (row and row[1] == configapi.GATEWAY_PORT and 0 <= time.time() - row[2] <= 60
                and link.get('lora_link') is True):
            return row[0]
    except (OSError, sqlite3.Error):
        pass
    return None


def _firmware_status():
    link = netstatus.gateway_link_state()
    installed = installed_version(link)
    image = radio_firmware.image_metadata(available_image())
    available = image['version']
    return {'installed_version': installed, 'available_version': available,
            'available_image_id': image['image_id'], 'update_available': bool(available) and radio_firmware.ready(),
            'updating': firmware_update_active(),
            'comparison': firmwaremeta.comparison(installed, available),
            'connected': link.get('lora_link') is True,
            'release_notes': firmwaremeta.release_notes('radio', available)}


@router.get("/estado")
def estado():
    port = configapi.GATEWAY_PORT
    bin_info = None
    image_path = available_image()
    if image_path.is_file():
        st = image_path.stat()
        bin_info = {"size": st.st_size,
                    "mtime": time.strftime("%Y-%m-%d %H:%M",
                                           time.localtime(st.st_mtime))}
    return {
        "port": port or None,
        "port_present": bool(port) and os.path.exists(port),
        "service_active": _service_active("modulinkr-gateway"),
        "ports": configapi._candidate_ports(),
        "bin": bin_info,
        **_firmware_status(),
    }


@router.post("/puerto")
async def puerto(request: Request):
    """Fija el puerto del módulo de radio LoRa (gateway.env y web.env) y reinicia el
    servicio del gateway."""
    try:
        body = json.loads((await request.body()) or b"{}")
    except json.JSONDecodeError:
        return _err(400, "body JSON inválido")
    port = body.get("port", "")
    candidatos = [p["port"] for p in configapi._candidate_ports()]
    if not port or port not in candidatos:
        return _err(400, "puerto no admitido (no es un candidato detectado)")
    if not SET_PORT_SH.is_file():
        return _err(501, "set_lora_port.sh no está instalado")

    if not configapi._serial_lock.acquire(blocking=False):
        return _err(409, "otra operación serie está en curso; reintentar")
    try:
        ok, out = _sudo(SET_PORT_SH, port + "\n", timeout_s=30)
        if not ok:
            if out == "ERROR: gateway_restart_failed_after_port_save":
                configapi.GATEWAY_PORT = port
                LOG.warning("event=radio.port_saved_restart_failed port=%s", port)
                return _err(502, "gateway_request_failed")
            LOG.warning("event=radio.port_change_failed detail=%s", out)
            return _err(502, out)
        # La exclusión del comisionamiento sigue al puerto nuevo sin
        # reiniciar el visor.
        configapi.GATEWAY_PORT = port
        LOG.info("event=radio.port_configured port=%s", port)
        return {"ok": True, "port": port, "output": out}
    finally:
        configapi._serial_lock.release()



@router.get('/firmware-bin')
def firmware_bin():
    return JSONResponse(status_code=410, content={'error': 'radio_browser_usb_disabled'})
