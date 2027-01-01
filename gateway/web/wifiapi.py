"""Consulta de la conexión Wi-Fi del Gateway y las redes visibles."""

from __future__ import annotations

import os
import logging
from bacnet_network import HostNetworkError, host_network
import subprocess
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

LOG = logging.getLogger("modulinkr.web.wifi")

SET_WIFI_SH = Path("/usr/local/libexec/modulinkr-web/set_wifi.sh")

SCAN_TIMEOUT_S    = 20.0    # el rescan de nmcli tarda unos segundos

router = APIRouter(prefix="/api/wifi")


def _host_managed():
    return JSONResponse(status_code=409, content={"code": "network_host_managed",
                                                  "error": {"code": "network_host_managed"}})


def _parse_terse(line: str) -> list[str]:
    """Parte una línea del formato terse de nmcli: ':' separa campos, '\\'
    escapa el ':' y el '\\' dentro de un valor. Devuelve los campos ya sin
    escapes (el SSID puede llevar ':')."""
    fields: list[str] = []
    cur: list[str] = []
    esc = False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def _wireless_status():
    """Mantiene el SSID y la dirección en la misma interfaz, incluso con Ethernet activa."""
    try:
        output = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SSID,DEVICE", "dev", "wifi", "--rescan", "no"],
                                capture_output=True, check=True, text=True, timeout=4)
        active = {fields[2]: fields[1] for fields in map(_parse_terse, output.stdout.splitlines())
                  if len(fields) == 3 and fields[0] == "yes"}
        for row in host_network():
            if row['kind'] == 'wifi' and row['name'] in active and row['addresses']:
                return {"ssid": active[row['name']], "ip": row['addresses'][0]['address']}
        if len(active) == 1:
            return {"ssid": next(iter(active.values())), "ip": None}
    except (OSError, subprocess.SubprocessError, HostNetworkError):
        pass
    return {"ssid": None, "ip": None}


@router.get("/estado")
def estado():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        return _host_managed()
    return _wireless_status()


@router.get("/escanear")
def escanear():
    if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
        return _host_managed()
    try:
        out = subprocess.run(["sudo", "-n", str(SET_WIFI_SH), "scan"], capture_output=True,
                             text=True, timeout=SCAN_TIMEOUT_S, check=True).stdout
    except (OSError, subprocess.SubprocessError) as error:
        LOG.warning("event=wifi.scan_failed type=%s", type(error).__name__)
        return JSONResponse(status_code=502, content={"error": {"code": "network_operation_failed"}})
    # Una fila por red; se colapsan los SSID repetidos (varios AP) quedándose
    # con la señal más fuerte. Se descartan las redes ocultas (SSID vacío).
    networks: dict[str, dict] = {}
    for line in out.splitlines():
        f = _parse_terse(line)
        if len(f) < 4:
            continue
        in_use, signal_s, security, ssid = f[0], f[1], f[2], f[3]
        if not ssid:
            continue
        try:
            signal = int(signal_s)
        except ValueError:
            signal = 0
        prev = networks.get(ssid)
        if prev is None or signal > prev["signal"]:
            networks[ssid] = {
                "ssid":     ssid,
                "signal":   signal,
                "security": security if security != "--" else "",
                "in_use":   in_use == "*",
            }
    sorted_networks = sorted(networks.values(),
                       key=lambda r: (not r["in_use"], -r["signal"]))
    return {"redes": sorted_networks}
