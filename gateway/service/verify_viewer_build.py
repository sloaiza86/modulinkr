"""Comprueba la compilación que entrega el visor por HTTP local."""

import argparse
import gzip
import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
import re
import ssl
import subprocess
import time
import zlib


ASSET_URL = re.compile(rb'\b(?:src|href)=["\'](/assets/[A-Za-z0-9_.-]+\.(?:js|css))["\']')
WEB_UNIT = 'modulinkr-web.service'


class ViewerBuildError(RuntimeError):
    pass


# El visor instala esta selección de idioma también antes de iniciar sesión.
LOCALES = ('es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes')
# Vite escribe rutas absolutas en el HTML y relativas en los módulos y el CSS.
REFERENCE = re.compile(rb"""["'\x60(](?:/?assets/|\./)([A-Za-z0-9_.-]+\.(?:js|css|woff2|svg|md|png|jpg|mp4|mp3|wav|webp|json|txt|ogg))(?=[\x60"')])""")
ENTRY = re.compile(rb"""\bimport\(\s*["'\x60]\./(portal-entry|runtime)-[\w-]+\.js["'\x60]\s*\)""")


def active_assets(directory):
    index = directory / 'index.html'
    assets = directory / 'assets'
    if directory.is_symlink() or assets.is_symlink() or index.is_symlink() or not index.is_file():
        raise ViewerBuildError('viewer_build_incomplete')
    html = index.read_bytes()
    entries = {directory / url.decode()[1:] for url in ASSET_URL.findall(html)}
    scripts = [path for path in entries if path.suffix == '.js']
    if (len(scripts) != 1 or not any(path.suffix == '.css' for path in entries)
            or html.count(b'<html lang="es"') != 1):
        raise ViewerBuildError('viewer_build_incomplete')
    pending = {assets / name.decode() for name in REFERENCE.findall(html)}
    current = set()
    while pending:
        path = pending.pop()
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ViewerBuildError(f'viewer_build_incomplete {path.name}')
        current.add(path)
        if path.suffix in ('.js', '.css'):
            data = path.read_bytes()
            if path == scripts[0] and set(ENTRY.findall(data)) != {b'portal-entry', b'runtime'}:
                raise ViewerBuildError('viewer_build_entry_invalid')
            pending.update({assets / name.decode() for name in REFERENCE.findall(data)} - current)
    # El índice que consume Lirki se genera fuera de las importaciones de Vite.
    manifest = assets / 'help-manuals.json'
    if manifest.is_symlink() or not manifest.is_file():
        raise ViewerBuildError('viewer_build_incomplete help-manuals.json')
    try:
        manuals = json.loads(manifest.read_bytes())
    except ValueError as error:
        raise ViewerBuildError('viewer_build_invalid help-manuals.json') from error
    if (not isinstance(manuals, dict) or set(manuals) != set(LOCALES)
            or not all(isinstance(name, str) and name.endswith('.md') and assets / name in current
                       for name in manuals.values())):
        raise ViewerBuildError('viewer_build_invalid help-manuals.json')
    current.add(manifest)
    if not entries <= current:
        raise ViewerBuildError('viewer_build_incomplete')
    return current


def validate_viewer_dist(directory):
    """Comprueba el árbol nuevo antes de mezclarlo con la caché de una instalación."""
    active = active_assets(directory)
    for path in directory.rglob('*'):
        if path == directory / 'assets':
            continue
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9._-]*', path.name):
            raise ViewerBuildError(f'viewer_build_invalid {path.name}')
        if path in active or path == directory / 'index.html':
            continue
        if path.parent == directory and path.name in ('easyui-LICENSE.txt', 'mapcn-LICENSE.txt'):
            continue
        if path.parent == directory / 'assets':
            if path.suffix == '.txt' and path.name.endswith(('-OFL.txt', '-LICENSE.txt', '-NOTICE.txt', '-notices.txt')):
                continue
            if path.suffix == '.gz' and path.with_suffix('') in active and path.name.endswith(('.js.gz', '.css.gz')):
                original = path.with_suffix('').read_bytes()
                try:
                    with gzip.open(path) as stream:
                        if stream.read(len(original) + 1) == original:
                            continue
                except (OSError, EOFError, zlib.error):
                    pass
        raise ViewerBuildError(f'viewer_build_unexpected {path.name}')


def viewer_connection():
    process = subprocess.check_output(
        ['/usr/bin/systemctl', 'show', WEB_UNIT, '--property=MainPID', '--value'], timeout=3,
    ).strip()
    if not process.isdigit() or int(process) <= 1:
        raise OSError('viewer_process_unavailable')
    entries = Path(f'/proc/{int(process)}/environ').read_bytes().split(b'\0')
    environment = dict(entry.split(b'=', 1) for entry in entries
                       if entry.startswith((b'MODULINKR_WEB_PORT=', b'MODULINKR_WEB_CERT=')))
    port = int(environment[b'MODULINKR_WEB_PORT'])
    if not 1 <= port <= 65535:
        raise ValueError('viewer_port_invalid')
    if environment.get(b'MODULINKR_WEB_CERT'):
        # La prueba en bucle local compara archivos, sin usar credenciales ni validar la confianza del navegador.
        return HTTPSConnection('127.0.0.1', port, timeout=2, context=ssl._create_unverified_context())
    return HTTPConnection('127.0.0.1', port, timeout=2)


def check_response(connection, url, source):
    connection.request('GET', url, headers={'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache'})
    with connection.getresponse() as response, source.open('rb') as expected:
        if response.status != 200:
            raise ViewerBuildError('viewer_build_response_invalid')
        if url == '/logout':
            # Solo cambia el atributo lang. Se sigue comparando cada byte restante.
            html = expected.read()
            actual = response.read(len(html) + max(map(len, LOCALES)) + 1)
            if not any(actual == html.replace(b'<html lang="es"', f'<html lang="{locale}"'.encode(), 1)
                       for locale in LOCALES):
                raise ViewerBuildError('viewer_build_mismatch')
            return
        for chunk in iter(lambda: expected.read(64 * 1024), b''):
            if response.read(len(chunk)) != chunk:
                raise ViewerBuildError('viewer_build_mismatch')
        if response.read(1):
            raise ViewerBuildError('viewer_build_mismatch')


def verify_viewer_build(expected_dist, *, connection_factory=None):
    try:
        assets = active_assets(expected_dist)
    except OSError as error:
        raise ViewerBuildError('viewer_build_incomplete') from error
    files = [('/logout', expected_dist / 'index.html')]
    files.extend(('/assets/' + path.name, path) for path in sorted(assets))

    connect = connection_factory or viewer_connection
    deadline = time.monotonic() + 15
    while True:
        try:
            with closing(connect()) as connection:
                for url, source in files:
                    check_response(connection, url, source)
            return
        except (OSError, HTTPException, subprocess.SubprocessError, KeyError, ValueError) as error:
            if time.monotonic() >= deadline:
                raise ViewerBuildError('viewer_build_unavailable') from error
            time.sleep(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('expected_dist', type=Path)
    parser.add_argument('--check-dist', action='store_true')
    args = parser.parse_args()
    try:
        if args.check_dist:
            validate_viewer_dist(args.expected_dist)
        else:
            verify_viewer_build(args.expected_dist)
    except ViewerBuildError as error:
        raise SystemExit(str(error)) from None
