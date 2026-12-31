"""Referencia de las interfaces de ModuLinkr."""

from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / name) for name in (
    'gateway/pi-service', 'gateway/pi-web', 'server', 'server/consumer',
)]

project = 'ModuLinkr'
language = 'es'
extensions = ['sphinx.ext.autodoc']
autodoc_member_order = 'bysource'
autodoc_typehints = 'signature'
html_title = 'ModuLinkr | Referencia técnica'
html_theme = 'alabaster'
html_theme_options = {'page_width': '72rem', 'sidebar_width': '16rem'}
html_show_sourcelink = False
html_copy_source = False
exclude_patterns = ['node_modules']


def format_parameters(app, what, name, obj, options, lines):
    # La ficha del ACK alinea los parámetros con espacios en el original.
    if name == 'protocol.build_ack' and len(lines) > 2:
        lines[2:] = ['::', '', *('   ' + line if line else '' for line in lines[2:])]


def prevent_service_access(event, args):
    if event in {'socket.connect', 'socket.bind', 'socket.getaddrinfo', 'sqlite3.connect'}:
        raise RuntimeError(f'Unexpected service access during autodoc: {event}')


def setup(app):
    sys.addaudithook(prevent_service_access)
    app.connect('autodoc-process-docstring', format_parameters)
