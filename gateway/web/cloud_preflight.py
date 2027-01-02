"""Verificación de la API antes de sustituir el acceso SQL del visor instalado."""
import argparse
from pathlib import Path
import shlex
import server_endpoint
import sys

from cloud_client import CloudClient, CloudSettings
from cloud_identity import local_uid


def read_environment(filename):
    values = {}
    content = sys.stdin.read() if str(filename) == '-' else Path(filename).read_text()
    for line in content.splitlines():
        if not line or line.startswith('#') or '=' not in line: continue
        key, value = line.split('=', 1)
        # No se ejecuta el archivo que contiene los secretos operativos del visor.
        if key.startswith('MODULINKR_API_') or key == 'MODULINKR_DB':
            parts = shlex.split(value)
            if len(parts) > 1: raise ValueError('environment_value_invalid')
            values[key] = parts[0] if parts else ''
    return values


def verify(environment, url=None):
    directory = Path('/etc/modulinkr/api-client')
    ca = environment.get('MODULINKR_API_CA_FILE', '')
    if not ca and (directory / 'server-ca.pem').is_file(): ca = str(directory / 'server-ca.pem')
    configuration = CloudSettings(url or environment.get('MODULINKR_API_URL', ''),
        environment.get('MODULINKR_API_CERT_FILE', str(directory / 'client.pem')),
        environment.get('MODULINKR_API_KEY_FILE', str(directory / 'client.key')), ca,
        url or environment.get('MODULINKR_API_TRUSTED_ORIGIN', ''))
    if not url:
        configuration = server_endpoint.selected(configuration)
    configuration.require_trusted_origin()
    uid = local_uid(environment['MODULINKR_DB'])
    client = CloudClient(configuration)
    try:
        if client.identity['device_uid'] != uid: raise ValueError('api_gateway_identity_mismatch')
        status = client.request('GET', 'system/status', timeout=8)
        if not isinstance(status, dict) or status.get('connected') is not True or status.get('current') is not True:
            raise ValueError('api_status_unavailable')
        return configuration.base_url().rstrip('/')
    finally: client.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--environment', default='/etc/modulinkr/web.env')
    parser.add_argument('--url')
    arguments = parser.parse_args()
    try: print(verify(read_environment(arguments.environment), arguments.url))
    except Exception as error: raise SystemExit(str(error)) from None
