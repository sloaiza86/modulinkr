"""Monta la cabecera de la web sobre las páginas generadas y comprueba la copia pública."""

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
import shutil
import sys
from urllib.parse import unquote, urlsplit

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from openapi_schema import check_parameters

DOCS = Path(__file__).resolve().parents[2] / 'docs/api'
LANGUAGES = {lang: f'/docs/{lang}/' for lang in ('es', 'en', 'ca', 'val', 'eu', 'gl', 'oc')}
MOUNT = f"""<div id="modulinkr-site-header" data-lang="es" data-languages='{json.dumps(LANGUAGES)}'></div>"""
STYLE = '/docs-shell/header.css'
SCRIPT = '/docs-shell/header.js'
HEAD = f'''<link rel="stylesheet" href="/docs/reference/reference.css">
<link rel="stylesheet" href="{STYLE}">
<script type="module" src="{SCRIPT}"></script>
'''
ENTRIES = ('http', 'firmware', 'python', 'typescript')


def assemble(root):
    # Se mantienen los nombres de Sphinx para el índice de búsqueda y los enlaces publicados.
    for section in ('http', 'firmware', 'python'):
        source = (root / f'{section}.html').read_text(encoding='utf-8')
        directory = root / section
        directory.mkdir()
        nested = re.sub(r'(\b(?:src|href|action|data-content_root)=")(?![a-z]+:|[/#"])',
                        r'\1../', source)
        (directory / 'index.html').write_text(nested, encoding='utf-8')

    shutil.copyfile(DOCS / 'reference.css', root / 'reference.css')
    # Doxygen genera sus dos paletas según el sistema. Se utiliza el tema de la web.
    css = root / 'cpp/doxygen.css'
    text = css.read_text(encoding='utf-8')
    dark = '@media (prefers-color-scheme: dark) {\n  html:not(.dark-mode)'
    if text.count(dark) != 1:
        raise ValueError('Unexpected Doxygen theme')
    css.write_text(text.replace(dark, '@media all {\n  html[data-theme="dark"]'), encoding='utf-8')

    for page in root.rglob('*.html'):
        text = page.read_text(encoding='utf-8')
        if page.is_relative_to(root / 'typescript'):
            # Se conserva la búsqueda de TypeDoc y se evita otra preferencia de tema.
            text = re.sub(r'<div class="tsd-theme-toggle">.*?</div>', '', text, flags=re.S)
            text = text.replace('document.documentElement.dataset.theme = localStorage.getItem("tsd-theme") || "os";', '')
            text = text.replace('content="Documentation for ModuLinkr"', 'content="Referencia de ModuLinkr"')
        elif page.is_relative_to(root / 'cpp'):
            text = text.replace('Toggle main menu visibility', 'Mostrar u ocultar el menú de Doxygen')
        else:
            text = (text.replace('title="Link to this heading"', 'title="Enlace a este apartado"')
                    .replace('title="Link to this definition"', 'title="Enlace a esta definición"')
                    .replace('title="Keyword-only parameters separator (PEP 3102)"',
                             'title="Separador de parámetros que se pasan por nombre (PEP 3102)"')
                    .replace('aria-label="Main"', 'aria-label="Principal"')
                    .replace('>Related Topics<', '>Temas relacionados<')
                    .replace('placeholder="Search"', 'placeholder="Buscar"')
                    .replace('>Documentation overview</a>', '>Índice de la referencia</a>')
                    .replace('>Previous: ', '>Anterior · ').replace('>Next: ', '>Siguiente · ')
                    .replace('Powered by <a ', 'Generado con <a '))
        text = text.replace('</head>', HEAD + '</head>', 1).replace('<body>', '<body>' + MOUNT, 1)
        page.write_text(text, encoding='utf-8')


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids = set()
        self.links = []
        self.mounts = 0
        self.shell = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.add(attrs['id'])
        if tag == 'a' and attrs.get('name'):
            self.ids.add(attrs['name'])
        if attrs.get('id') == 'modulinkr-site-header':
            if (tag != 'div' or attrs.get('data-lang') != 'es'
                    or json.loads(attrs.get('data-languages', '{}')) != LANGUAGES):
                raise ValueError('Invalid header languages')
            self.mounts += 1
        if tag == 'link' and attrs.get('href') == STYLE:
            if attrs.get('rel') != 'stylesheet':
                raise ValueError('Invalid header stylesheet')
            self.shell.append(STYLE)
        if tag == 'script' and attrs.get('src') == SCRIPT:
            if attrs.get('type') != 'module':
                raise ValueError('Invalid header script')
            self.shell.append(SCRIPT)
        for key in ('href', 'src', 'action'):
            if attrs.get(key):
                self.links.append((tag, attrs[key]))


def check_link(path, tag, link, files, anchors):
    url = urlsplit(link)
    if url.scheme or url.netloc:
        if tag == 'a' and (url.scheme == 'https' or link == 'javascript:searchBox.CloseResultsWindow()'):
            return
        if link.startswith('data:image/'):
            return
        raise ValueError(f'External resource in {path}')
    target = unquote(url.path)
    if target in (STYLE, SCRIPT):
        return
    if target.startswith('/docs/reference/'):
        target = target.removeprefix('/docs/reference/')
    elif target:
        target = posixpath.join(path.parent.as_posix(), target)
    else:
        target = str(path)
    if target.endswith('/') or not target:
        target += 'index.html'
    target = Path(posixpath.normpath(target))
    if target not in files:
        raise ValueError(f'Broken link in {path}: {link}')
    if url.fragment and target in anchors and unquote(url.fragment) not in anchors[target]:
        raise ValueError(f'Unknown anchor in {path}: {link}')


def verify(root):
    files = set()
    anchors = {}
    links = []
    for file in root.rglob('*'):
        path = file.relative_to(root)
        if file.is_symlink():
            raise ValueError(f'Unexpected symlink: {path}')
        if not file.is_file():
            continue
        if (path.suffix not in {'.html', '.js', '.css', '.png', '.svg', '.inv'}
                and path.as_posix() not in {'.buildinfo', 'typescript/.nojekyll',
                                            'openapi/gateway.json', 'openapi/server.json'}):
            raise ValueError(f'Unexpected file: {path}')
        files.add(path)
        data = file.read_bytes()
        if re.search(rb'/Users/|/home/|/private/var/|/tmp/|[A-Za-z]:\\Users\\|-----BEGIN [\w ]*PRIVATE KEY-----', data):
            raise ValueError(f'Private material in {path}')
        if file.suffix == '.css':
            for src in re.findall(r'url\(\s*["\']?([^"\')\s]+)', data.decode()):
                links.append((path, 'css', src))
        if file.suffix != '.html':
            continue
        text = data.decode()
        page = Page(text)
        if page.mounts != 1 or page.shell != [STYLE, SCRIPT] or 'tsd-theme' in text:
            raise ValueError(f'Invalid shared header: {path}')
        anchors[path] = page.ids
        links.extend((path, tag, url) for tag, url in page.links)

    for section in ENTRIES:
        if Path(section, 'index.html') not in anchors:
            raise ValueError(f'Missing reference: {section}')
    for link in links:
        check_link(*link, files, anchors)

    for surface in ('gateway', 'server'):
        schema = json.loads((root / 'openapi' / f'{surface}.json').read_bytes())
        ids = set()
        for path, methods in schema['paths'].items():
            for method, operation in methods.items():
                check_parameters(path, method, operation)
                name = operation['operationId']
                if not name or name in ids:
                    raise ValueError(f'Invalid operation ID: {method} {path}')
                ids.add(name)
        if not ids:
            raise ValueError(f'Empty schema: {surface}')
        print(f'{surface}: {len(ids)} verified operations')
    print(f'{len(anchors)} pages, {len(links)} links and resources')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    verify(parser.parse_args().reference.resolve())
