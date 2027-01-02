"""Genera una referencia local sin instalar dependencias en el producto."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / 'docs/api'
WEB = ROOT / 'gateway/web'


def http_reference(work, output, env):
    destination = output / 'openapi'
    destination.mkdir()
    version_file = ROOT / 'VERSION'
    edition = version_file.read_text(encoding='utf-8').strip() if version_file.is_file() else ''
    versions = {'edition': edition or 'sin especificar'}
    for surface, label in [('gateway', 'Gateway'), ('server', 'Servidor')]:
        script = Path(__file__).with_name('openapi_schema.py').resolve()
        result = subprocess.run([sys.executable, '-sPB', script, surface], check=True,
                                cwd=work, env=env, stdout=subprocess.PIPE)
        schema = json.loads(result.stdout)
        versions[f'{surface}-api'] = schema['info']['version']
        versions[f'{surface}-openapi'] = schema['openapi']
        (destination / f'{surface}.json').write_bytes(result.stdout)
        lines = [label, '=' * len(label), '', f'`Descargar OpenAPI <openapi/{surface}.json>`__', '',
                 '.. contents:: Grupos de rutas', '   :local:', '   :depth: 1', '']
        paths = schema['paths']
        groups = {}
        for path, methods in paths.items():
            prefix = path.removeprefix('/api/v1/').removeprefix('/api/').strip('/').split('/')[0]
            groups.setdefault(prefix or 'Inicio', []).append((path, methods))
        for group, items in sorted(groups.items()):
            lines.extend([group, '-' * len(group), '', '.. list-table::', '   :header-rows: 1', '',
                          '   * - Método y ruta', '     - Identificador'])
            for path, methods in items:
                for method, op in methods.items():
                    lines.extend([f'   * - ``{method.upper()} {path}``',
                                  f"     - ``{op['operationId']}``"])
            lines.append('')
        (work / f'{surface}.rst').write_text('\n'.join(lines), encoding='utf-8')
        print(f'{surface}: {len(paths)} paths, {sum(map(len, paths.values()))} operations')
    with (work / 'versions.inc').open('w', encoding='utf-8') as substitutions:
        for name, value in versions.items():
            if len(value.splitlines()) != 1:
                raise ValueError(f'Invalid version: {name}')
            substitutions.write(f'.. |{name}| replace:: {value}\n')


def typescript(work, output, modules, env, portal):
    # Se resuelven los tipos en el entorno de documentación, aunque el visor
    # también tenga dependencias instaladas en la carpeta de desarrollo.
    frontend = work / 'frontend'
    frontend.mkdir()
    (frontend / 'src').symlink_to(WEB / 'frontend/src', target_is_directory=True)
    (frontend / 'node_modules').symlink_to(modules, target_is_directory=True)
    for name in ['static', 'firmware-attempts.es.json']:
        (work / name).symlink_to(WEB / name)
    sources = frontend / 'src/lib'
    entries = sorted(sources.glob('*-api.ts'))
    entries += [sources / f'{name}.ts' for name in (
        'api-session', 'node-configuration', 'node-activation', 'node-location', 'node-backup',
        'modbus-raw', 'write-history', 'history-period', 'history-selection', 'history-transport',
        'firmware-campaign', 'firmware-attempts', 'update-schedule', 'network-status',
        'server-status', 'system-status',
    )]
    files = [str(file.relative_to(frontend)) for file in entries]
    config = {'extends': str(WEB / 'frontend/tsconfig.app.json'),
              'compilerOptions': {'types': [], 'paths': {'@/*': ['./src/*']}},
              'include': files}
    (frontend / 'tsconfig.json').write_text(json.dumps(config), encoding='utf-8')
    subprocess.run([shutil.which('node'), modules / 'typedoc/bin/typedoc',
                    '--name', 'ModuLinkr', '--treatWarningsAsErrors', '--disableSources',
                    *(['--options', DOCS / 'typedoc.es.json'] if portal else []),
                    '--readme', 'none', '--out', output / 'typescript', *files],
                   cwd=frontend, env={**env, 'PATH': ''}, check=True)


def build(output, modules, portal=False):
    if not shutil.which('node') or not shutil.which('doxygen'):
        raise RuntimeError('Expected node and doxygen on PATH')
    if not (modules / 'typedoc/bin/typedoc').is_file():
        raise ValueError('TypeDoc not found in --node-modules')
    if output.is_relative_to(ROOT) or modules.is_relative_to(ROOT):
        raise ValueError('Use paths outside the source tree')
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Output directory must be empty')
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = {'HOME': tmp, 'TMPDIR': tmp, 'PATH': os.environ['PATH'],
               'PYTHONHASHSEED': '0', 'PYTHONUTF8': '1', 'TZ': 'UTC'}
        pages = work / 'pages'
        pages.mkdir()
        for page in DOCS.glob('*.rst'):
            shutil.copyfile(page, pages / page.name)
        http_reference(pages, output, env)
        settings = (DOCS / 'Doxyfile').read_text(encoding='utf-8')
        subprocess.run(['doxygen', '-'], cwd=ROOT, env=env, check=True, text=True,
                       input=settings + f'\nOUTPUT_DIRECTORY = "{output}"\n')
        typescript(work, output, modules, env, portal)
        subprocess.run([sys.executable, '-sPB', '-m', 'sphinx', '-W', '-q', '-b', 'html',
                        '-c', DOCS, '-d', work / 'cache', pages, output],
                       cwd=work, env=env, check=True)
    for name in ('index', 'python', 'gateway', 'server', 'firmware', 'typescript', 'http',
                 'cpp/index', 'cpp/files', 'cpp/structwritecmd_1_1_request',
                 'typescript/index', 'typescript/types/control-api.CatalogAction'):
        if not (output / f'{name}.html').is_file():
            raise ValueError(f'Missing output: {name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--node-modules', type=Path, required=True)
    parser.add_argument('--portal', action='store_true',
                        help='Prepara la carpeta reference para el portal de documentación.')
    args = parser.parse_args()
    build(args.output.resolve(), args.node_modules.resolve(), args.portal)
    if args.portal:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from portal import assemble, verify
        assemble(args.output.resolve())
        verify(args.output.resolve())
