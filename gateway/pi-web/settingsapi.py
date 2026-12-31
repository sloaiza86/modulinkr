"""ModuLinkr, API de ajustes del visor (preferencias del panel).

Router del visor (web_service.py) para las preferencias que el usuario
ajusta desde la web y que persisten en el Pi, compartidas por todos los
clientes. A diferencia de la config del servicio (variables de entorno de
solo lectura), estos ajustes se escriben en un archivo JSON propio.

Endpoints (auth de sesión aplicada al incluir el router):
  GET  /api/ajustes    devuelve los ajustes actuales
  POST /api/ajustes    valida y guarda los ajustes

La zona horaria (`timezone`) se usa para mostrar fechas y preparar
actualizaciones. El nombre visible no cambia la identidad física del Gateway. Admite una zona IANA ("America/Bogota") o "auto"
para usar la del navegador. La preferencia de idioma (`locale`) pertenece
a la instalación. El servicio del Pi la transmite a la pantalla del
módulo de radio LoRa. La escritura es atómica para no dejar un JSON a medias ante un corte.

El archivo vive junto al buffer.db del gateway (misma home, escribible por
el usuario del servicio); su ruta la fija MODULINKR_WEB_SETTINGS, y sin
ella se deriva del directorio de MODULINKR_DB.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import sys
import tempfile

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
from protocol import OLED_DEFAULT_LOCALE, valid_gateway_name, valid_oled_locale

try:
    from zoneinfo import ZoneInfo, available_timezones
    _HAS_ZONEINFO = True
except ImportError:                                  # pragma: no cover
    _HAS_ZONEINFO = False

LOG = logging.getLogger("modulinkr.web.settings")

DB_PATH = os.environ.get("MODULINKR_DB", "/home/practica/modulinkr_buffer.db")
SETTINGS_PATH = os.environ.get("MODULINKR_WEB_SETTINGS") or os.path.join(
    os.path.dirname(DB_PATH) or ".", "modulinkr_web_settings.json")

# Ajuste "sin zona fija": cada cliente usa la de su navegador.
TZ_AUTO = "auto"

DEFAULTS = {"timezone": TZ_AUTO, "locale": OLED_DEFAULT_LOCALE}

router = APIRouter(prefix="/api/ajustes")


def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": msg})


def load_settings() -> dict:
    """Ajustes actuales, con los defaults por debajo. Un archivo ausente o
    corrupto degrada a los defaults sin romper el visor (las preferencias
    no son datos críticos)."""
    return _public_settings(load_raw())


def gateway_name() -> str | None:
    name = load_raw().get("gateway_name")
    if valid_gateway_name(name):
        return name.strip()
    return os.environ.get("MODULINKR_GATEWAY_NAME", "").strip()[:80] or None


def _public_settings(saved: dict) -> dict:
    settings = {key: saved.get(key, default) for key, default in DEFAULTS.items()}
    if not valid_oled_locale(settings["locale"]):
        settings["locale"] = OLED_DEFAULT_LOCALE
    if valid_gateway_name(saved.get("gateway_name")):
        settings["gateway_name"] = saved["gateway_name"].strip()
    return settings


def load_raw() -> dict:
    """Contenido completo del archivo de ajustes (todas las secciones), o
    un dict vacío si no existe o es ilegible. Uso interno de los módulos
    que guardan secciones propias (p. ej. la sombra no secreta de MQTT);
    /api/ajustes expone los ajustes públicos y el nombre configurado."""
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            saved = json.load(f)
        return saved if isinstance(saved, dict) else {}
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as e:
        LOG.warning("event=settings.read_failed path=%s error=%s fallback=defaults",
                    SETTINGS_PATH, e)
    return {}


def get_section(name: str, default: dict | None = None) -> dict:
    """Sección con nombre del archivo de ajustes (un sub-dict), o el
    default. Para preferencias que no son del panel general sino de un
    módulo concreto (MQTT, base de datos)."""
    sec = load_raw().get(name)
    return dict(sec) if isinstance(sec, dict) else dict(default or {})


def set_section(name: str, values: dict) -> None:
    """Guarda (reemplaza) una sección con nombre, conservando el resto del
    archivo. Escritura atómica igual que el resto de ajustes."""
    data = load_raw()
    data[name] = values
    _save_settings(data)


def save_installation_locale(locale: str) -> None:
    if not valid_oled_locale(locale):
        raise ValueError("locale_invalid")
    _save_settings({**load_raw(), "locale": locale})


def _save_settings(settings: dict) -> None:
    """Escritura atómica: archivo temporal en el mismo directorio y rename
    (atómico en el mismo sistema de archivos)."""
    dirpath = os.path.dirname(SETTINGS_PATH) or "."
    fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".ajustes-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _valid_timezone(tz: str) -> bool:
    """Zona admisible: "auto" o una zona IANA que el sistema conozca. Sin
    zoneinfo (Python anterior a 3.9 o base de zonas ausente) se acepta
    cualquier cadena no vacía y el navegador del cliente la resuelve."""
    if tz == TZ_AUTO:
        return True
    if not tz or not isinstance(tz, str):
        return False
    if not _HAS_ZONEINFO:
        return True
    try:
        ZoneInfo(tz)
        return True
    except Exception:                                # noqa: BLE001
        return False


@router.get("")
def get_ajustes():
    return load_settings()


@router.post("")
async def post_ajustes(request: Request):
    """Valida y guarda los ajustes recibidos. Solo se aceptan las claves
    conocidas; el resto se ignora."""
    try:
        body = json.loads((await request.body()) or b"{}")
    except json.JSONDecodeError:
        return _err(400, "body JSON inválido")
    if not isinstance(body, dict):
        return _err(400, "se esperaba un objeto JSON")

    raw_settings = load_raw()
    settings = _public_settings(raw_settings)

    if "gateway_name" in body:
        if not valid_gateway_name(body["gateway_name"]):
            return _err(400, "gateway_name_invalid")
        settings["gateway_name"] = body["gateway_name"].strip()

    if "timezone" in body:
        tz = body["timezone"]
        if not _valid_timezone(tz):
            return _err(400, f"zona horaria no reconocida: {tz!r}")
        settings["timezone"] = tz

    if "locale" in body:
        locale = body["locale"]
        if not valid_oled_locale(locale):
            return _err(400, "locale_invalid")
        settings["locale"] = locale

    try:
        _save_settings({**raw_settings, **settings})
    except OSError as e:
        LOG.error("event=settings.save_failed path=%s error=%s",
                  SETTINGS_PATH, e)
        return _err(500, f"no se pudieron guardar los ajustes: {e}")
    LOG.info("event=settings.saved fields=%s", sorted(settings.keys() & body.keys()))
    return {"ok": True, **settings}
