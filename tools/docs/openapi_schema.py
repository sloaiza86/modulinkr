"""Extrae el contrato HTTP de una aplicación sin iniciar su ciclo de vida."""

from collections import Counter
import json
import os
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import warnings


ROOT = Path(__file__).resolve().parents[2]


def offline(event, args):
    if event in {'socket.bind', 'socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'}:
        raise RuntimeError(f'Unexpected external operation: {event}')
    if event == 'open' and str(args[0]).startswith(('/etc/modulinkr', '/var/lib/modulinkr')):
        raise RuntimeError('Unexpected access to installed configuration')


def application(surface):
    if surface == 'gateway':
        sys.path.insert(0, str(ROOT / 'gateway/web'))
        from web_service import app
        return app

    sys.path.insert(0, str(ROOT / 'server'))
    from api.app import create_app
    from api.configuration import Settings

    # El registro y los almacenes SQLite se crean en la carpeta temporal.
    # No se usan los servicios de emisión, PostgreSQL ni la gestión de cuentas.
    settings = Settings(str(Path.cwd() / 'registry.sqlite'), 'x' * 32,
                        user_management_config=str(Path.cwd() / 'absent'))
    return create_app(settings, database=object(), issuer=object(), equipment_registry=object(),
                      viewer_step_issuer=object(), viewer_external_issuer=object())


def check_parameters(path, method, operation):
    expected = set(re.findall(r'{([^{}]+)}', path))
    params = [p for p in operation.get('parameters', []) if p['in'] == 'path']
    names = {p['name'] for p in params}
    if (names != expected or len(params) != len(names)
            or any(p.get('required') is not True for p in params)):
        raise ValueError(f'Invalid path parameters: {method} {path}')


def schema_for(surface):
    app = application(surface)
    with warnings.catch_warnings():
        # FastAPI reutiliza el identificador de una ruta con varios métodos.
        warnings.filterwarnings('ignore', message='Duplicate Operation ID ', category=UserWarning)
        schema = app.openapi()

    paths = schema['paths']
    required = '/api/v1/identity/access' if surface == 'server' else '/api/ai/chat'
    if 'get' not in paths.get(required, {}):
        raise ValueError(f'Missing operation: GET {required}')
    ids = Counter(op['operationId'] for path in paths.values() for op in path.values())
    owners = {}
    seen = set()
    for path, methods in paths.items():
        for method, operation in methods.items():
            # El proxy de identidad lee la ruta completa de la solicitud.
            if surface == 'gateway' and path in ('/realms/modulinkr/{tail}', '/resources/{tail}'):
                params = operation.setdefault('parameters', [])
                if not any(p['in'] == 'path' and p['name'] == 'tail' for p in params):
                    params.append({
                        'in': 'path', 'name': 'tail', 'required': True,
                        'schema': {'type': 'string'},
                        'description': 'Resto de la ruta. Puede incluir varios segmentos separados por barras.',
                    })
            check_parameters(path, method, operation)
            name = operation['operationId']
            if ids[name] > 1:
                if owners.setdefault(name, path) != path:
                    raise ValueError(f'Operation ID shared by different paths: {name}')
                operation['x-fastapi-operation-id'] = name
                operation['operationId'] = f'{name}_{method}'
            if operation['operationId'] in seen:
                raise ValueError(f'Duplicate operation: {method} {path}')
            seen.add(operation['operationId'])
    return schema


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in ('server', 'gateway'):
        raise SystemExit('Expected server or gateway')
    with TemporaryDirectory() as work:
        os.chdir(work)
        os.environ.clear()
        os.environ.update(HOME=work, TMPDIR=work, MODULINKR_DB=str(Path(work) / 'buffer.db'),
                          MODULINKR_LOG_LEVEL='ERROR')
        sys.addaudithook(offline)
        print(json.dumps(schema_for(sys.argv[1]), ensure_ascii=False, indent=2, sort_keys=True))
