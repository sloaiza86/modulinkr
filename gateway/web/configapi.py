"""Imágenes de firmware y parámetros de red para el comisionamiento USB."""

from __future__ import annotations

import glob
import json
import logging
import firmwaremeta
import os
import re
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

SERVICE_DIR = Path(__file__).resolve().parent.parent / "service"
sys.path.insert(0, str(SERVICE_DIR))
import rak_commission
import backup_radio_profile
from firmware_images import verify_node_pair
from rak_firmware import load_policy

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
import httpx
import proxy_settings

LOG = logging.getLogger("modulinkr.web.config")

GATEWAY_PORT = os.environ.get("MODULINKR_GATEWAY_PORT", "")

GET_NET_SH = Path("/usr/local/libexec/modulinkr-web/get_net.sh")
NODE_FIRMWARE_IMAGE = SERVICE_DIR / "nodo.bin"

# Firmware que el nodo anuncia en CFG.HELLO (main.cpp kFirmwareName): sirve
# para distinguir un Atom con firmware ModuLinkr de uno virgen o ajeno.
NODE_FW_NAME = "ModuLinkr/nodo"

# La reserva se identifica como tal y no acredita que el Gateway haya confirmado el perfil.
LORA_REGION = os.environ.get("MODULINKR_LORA_REGION", "EU868")
LORA_FREQ_HZ = int(os.environ.get("MODULINKR_LORA_FREQ_HZ", "869525000"))

_serial_lock = threading.Lock()

router = APIRouter(prefix="/api/config")


# Detección de la conexión operativa de la radio del gateway.

def _gateway_port_real() -> str:
    return os.path.realpath(GATEWAY_PORT) if GATEWAY_PORT else ""


def _candidate_ports() -> list[dict]:
    """Puertos serie USB, con los by-id estables si existen. El del
    módulo de radio LoRa se marca excluido (no se sondea jamás)."""
    by_id = sorted(glob.glob("/dev/serial/by-id/*"))
    devs = by_id if by_id else sorted(
        glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
    gw = _gateway_port_real()
    ports = []
    for d in devs:
        ports.append({
            "port": d,
            "gateway": bool(gw) and os.path.realpath(d) == gw,
        })
    return ports


def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": msg})


# ----- Endpoints -----


# Imágenes para programación desde el navegador.

@router.get("/rak")
def rak_policy():
    return load_policy()


@router.get("/rak/image")
def rak_image():
    try:
        path = rak_commission.cached_image(_fetch_rak_image)
        return FileResponse(str(path), media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store"})
    except (OSError, ValueError) as error:
        return _err(502, str(error))


def _fetch_rak_image(url, size):
    try:
        configuration = proxy_settings.load()
        for _ in range(6):
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or parsed.username or parsed.password or not parsed.hostname:
                break
            # Cada redirección usa la ruta que corresponde a su nuevo destino.
            with httpx.Client(proxy=configuration.httpx_proxy(url), trust_env=False, timeout=30) as client:
                with client.stream('GET', url) as response:
                    if response.next_request is not None:
                        url = str(response.next_request.url)
                        continue
                    response.raise_for_status()
                    result = bytearray()
                    for chunk in response.iter_bytes(chunk_size=16384):
                        result.extend(chunk)
                        if len(result) > size:
                            break
                    return bytes(result)
    except (OSError, ValueError, httpx.HTTPError):
        pass
    raise OSError('rak_download_unavailable')


def _sudo(cmd: list[str], timeout_s: float) -> tuple[bool, str]:
    """Acción privilegiada con sudo no interactivo (regla acotada del
    instalador). Devuelve (ok, salida)."""
    try:
        r = subprocess.run(["sudo", "-n"] + cmd, capture_output=True,
                           text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "la operación excedió el tiempo máximo"
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0 and "password is required" in out:
        return False, ("sudo sin regla para el visor: reejecutar el "
                       "instalador (sudoers de modulinkr-web)")
    return r.returncode == 0, out


def _verified_usb_image():
    from update_gateway import selected_firmware

    path = selected_firmware('nodes', NODE_FIRMWARE_IMAGE)
    try:
        # La descarga del catálogo conserva la huella de la aplicación sin los
        # archivos de versión que acompañan a la distribución inicial.
        original = path == NODE_FIRMWARE_IMAGE
        version, digest = verify_node_pair(path.parent, sidecars=original)
        if not original and (path.parent / 'nodo-app.bin.sha256').read_text().strip() != digest:
            return None
        return path, version, path.stat()
    except (OSError, ValueError):
        return None


@router.get("/firmware")
def firmware_info():
    """Presencia, versión y metadatos de la imagen USB verificada."""
    image = _verified_usb_image()
    info = version = None
    if image:
        _, version, st = image
        info = {"size": st.st_size,
                "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))}
    return {"bin": info, "version": version,
            "release_notes": firmwaremeta.release_notes("node", version),
            "fw_name": NODE_FW_NAME,
            "flash_ready": bool(version and firmwaremeta.release_number(version) >= (0, 0, 82))}


def _node_mqtt(env):
    """Se usa el destino persistido del publicador aunque el entorno siga sin actualizar."""
    path = os.environ.get('MODULINKR_MQTT_CONNECTION_FILE', '/etc/modulinkr/mqtt-client/connection.json')
    try:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            host = env.get('MODULINKR_MQTT_HOST', '')
            port = int(env.get('MODULINKR_MQTT_PORT') or 8883)
        else:
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
                    raise ValueError()
                saved = json.loads(stream.read(1025))
            if not isinstance(saved, dict) or set(saved) != {'host', 'port'}:
                raise ValueError()
            host, port = saved['host'], saved['port']
        if (not isinstance(host, str) or not re.fullmatch(r'[A-Za-z0-9.:-]{1,253}', host)
                or type(port) is not int or not 1 <= port <= 65535):
            raise ValueError()
    except (OSError, ValueError, RecursionError):
        # Un archivo ilegible no permite volver a una dirección anterior.
        host, port = '', None
    return dict(host=host, port=port, authentication='client_certificate', tls=True)


@router.get("/red")
def red_params():
    """Se utiliza el perfil del Gateway para los parámetros compartidos del nodo."""
    out = {"region": LORA_REGION, "frequency_hz": LORA_FREQ_HZ,
           "network_id": None, "max_ttl": None, "sf": None, "bw_khz": None,
           "security": {"enabled": False, "key": ""},
           "mqtt": {"host": "", "port": None, "authentication": "client_certificate", "tls": True},
           "source": "defaults"}
    if backup_radio_profile.is_compose():
        try:
            profile = backup_radio_profile.read_radio_profile(os.environ['MODULINKR_DB'])
        except (ValueError, KeyError, OSError):
            LOG.warning('event=gateway_config.read_failed reason=radio_profile_unavailable')
            return out
        out.update(profile.values)
        out['security'] = {'enabled': out.pop('security_enabled'), 'key': profile.key}
        out['mqtt'] = _node_mqtt(os.environ)
        out['source'] = 'gateway'
        return out
    if not GET_NET_SH.is_file():
        return out
    ok, txt = _sudo([str(GET_NET_SH)], timeout_s=15)
    if not ok:
        LOG.warning("event=gateway_config.read_failed detail=%s", txt)
        return out
    env = {}
    for line in txt.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v
    def _int(key):
        try:
            return int(env.get(key, "") or 0) or None
        except ValueError:
            return None
    # Se utiliza el perfil persistido al confirmar el alta o al cambiar la red.
    if env.get('MODULINKR_LORA_BAND') == 'UNCONFIRMED':
        return out
    if env.get("MODULINKR_LORA_REGION"):
        out["region"] = env["MODULINKR_LORA_REGION"]
    _freq = _int("MODULINKR_LORA_FREQ_HZ")
    if _freq:
        out["frequency_hz"] = _freq
    out["network_id"] = _int("MODULINKR_NETWORK_ID")
    out["max_ttl"] = _int("MODULINKR_MAX_TTL")
    out["sf"] = _int("MODULINKR_SF")
    out["bw_khz"] = _int("MODULINKR_BW_KHZ")
    out["security"] = {
        "enabled": env.get("MODULINKR_SEC_ENABLED", "0") == "1",
        "key": env.get("MODULINKR_SEC_KEY", ""),
    }
    out["mqtt"] = _node_mqtt(env)
    if env.get("MODULINKR_LORA_BAND") in ('LF', 'HF'):
        out['band'] = env['MODULINKR_LORA_BAND']
        out['tx_power_dbm'] = _int('MODULINKR_TX_POWER_DBM')
    out["source"] = "gateway"
    return out


@router.get("/nodo-bin")
def nodo_bin():
    """Binario nodo.bin para el flasheo por navegador (Web Serial, esptool-js,
    camino A). El navegador lo descarga y lo escribe en 0x0 con eraseAll:false,
    conservando el config.json del nodo."""
    image = _verified_usb_image()
    if not image:
        return _err(404, "no hay nodo.bin en el gateway")
    path, version, _ = image
    release=firmwaremeta.release_number(version)
    if release is None or release<(0,0,82):
        return _err(409,'La imagen no admite la identidad física. Compila y empaqueta 0.0.82 o posterior.')
    return FileResponse(str(path), media_type="application/octet-stream",
                        filename="nodo.bin", headers={
                            "X-Modulinkr-Firmware-Version": version,
                            "Cache-Control": "no-store"})


