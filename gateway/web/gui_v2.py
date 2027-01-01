"""Publicación de la interfaz del Gateway y sus archivos compilados."""
from functools import lru_cache
import gzip
from html import escape
import mimetypes
import os
from pathlib import Path
import re
from stat import S_ISREG
import zlib

from starlette.responses import FileResponse, HTMLResponse
from starlette.staticfiles import NotModifiedResponse, StaticFiles

STATIC_FILES = StaticFiles()


def dist():
    return Path(os.environ.get('MODULINKR_GUI_V2_DIST', Path(__file__).parent / 'frontend' / 'dist')).resolve()


def index_path():
    path = dist() / 'index.html'
    return path if path.is_file() else None


def index_response(path, locale, headers=None, *, version=None, invalid_origin=False):
    """Identifica el idioma de la pantalla y la versión local si ya hay una sesión."""
    page = path.read_text(encoding="utf-8")
    page = page.replace('<html lang="es"', f'<html lang="{escape(locale, quote=True)}"', 1)
    if invalid_origin:
        page = page.replace('<html ', '<html data-invalid-origin="true" ', 1)
        return HTMLResponse(page, status_code=421, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})
    if version:
        page = page.replace('<html ', f'<html data-gateway-version="{escape(version, quote=True)}" ', 1)
    return HTMLResponse(page, headers=headers or {"Cache-Control": "no-store"})


def asset_path(asset):
    if index_path() is None or asset.endswith(('.js.gz', '.css.gz')):
        return None
    root = (dist() / 'assets').resolve()
    path = (root / asset).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def accepts_gzip(request):
    qualities = {}
    for header in request.headers.getlist('accept-encoding'):
        for item in header.lower().split(','):
            coding, _, parameter = item.strip().partition(';')
            coding = coding.strip()
            if coding not in ('gzip', 'identity', '*'):
                continue
            quality = 1.0
            if parameter:
                match = re.fullmatch(r'\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)\s*', parameter)
                quality = float(match[1]) if match else 0.0
            qualities[coding] = quality
    quality = qualities.get('gzip', qualities.get('*', 0.0))
    return quality > 0 and quality >= qualities.get('identity', 0.0)


@lru_cache(maxsize=128)
def _matches_original(path, sidecar, original_revision, sidecar_revision):
    # Las revisiones invalidan la comprobación cuando se reemplaza cualquiera de los archivos.
    try:
        with path.open('rb') as original, gzip.open(sidecar, 'rb') as decoded:
            while chunk := original.read(65536):
                if decoded.read(len(chunk)) != chunk:
                    return False
            return not decoded.read(1)
    except (OSError, EOFError, zlib.error):
        return False


def asset_response(path, request):
    headers = {'Cache-Control': 'public, max-age=31536000, immutable'}
    if path.suffix not in ('.js', '.css'):
        return FileResponse(path, headers=headers)
    headers['Vary'] = 'Accept-Encoding'
    selected = path
    metadata = path.stat()
    if 'range' not in request.headers and accepts_gzip(request):
        sidecar = path.with_suffix(path.suffix + '.gz')
        try:
            packed = sidecar.lstat()
        except FileNotFoundError:
            packed = None
        if (packed and S_ISREG(packed.st_mode) and packed.st_size < metadata.st_size
                and _matches_original(path, sidecar, (metadata.st_ino, metadata.st_ctime_ns),
                                      (packed.st_ino, packed.st_ctime_ns))):
            selected, metadata = sidecar, packed
            headers['Content-Encoding'] = 'gzip'
    response = FileResponse(selected, stat_result=metadata, media_type=mimetypes.guess_type(str(path))[0],
                            headers=headers)
    if STATIC_FILES.is_not_modified(response.headers, request.headers):
        return NotModifiedResponse(response.headers)
    return response
