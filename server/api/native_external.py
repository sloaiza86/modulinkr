"""Comprueba los requisitos de los servicios externos del Servidor nativo."""
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import time


def plan(protocol, deployment, host):
    if protocol == 'mqtt':
        # Se comprueban los módulos que necesita el trabajador antes de detener la API.
        from api.external_mqtt_worker import Bridge
        from paho.mqtt.client import CallbackAPIVersion
        from api.external_mqtt_service import prepare_native_policy

        policies = {}
        prepare_native_policy(policies)
        return {'policies': policies}
    from api import mcp_service
    from api.mcp_install import enable_proxy, provision_sql

    if version('mcp') != '2.3.0':
        raise ValueError('mcp_runtime_invalid')
    sql = provision_sql(deployment, host, 'modulinkr')
    proxy = Path('/etc/nginx/conf.d/modulinkr-keycloak.conf').read_text()
    return {'proxy': enable_proxy(proxy, host), 'sql': sql}


def ready(protocol, deployment, host):
    if protocol == 'mqtt':
        from api.external_mqtt_service import HEALTH, health_ok
        return health_ok(HEALTH, time.time(), require_disabled=True)
    from api.external_mcp import process_health
    from api.mcp_identity import Endpoint
    endpoint = Endpoint(deployment, f'https://{host}/realms/modulinkr', f'https://{host}/mcp')
    os.environ['MODULINKR_MCP_PORT'] = '8082'
    return process_health(endpoint) == 'up'


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    action, protocol, deployment, host = sys.argv[1:]
    if action == 'plan':
        print(json.dumps(plan(protocol, deployment, host)))
    elif action == 'check':
        for _ in range(75):
            if ready(protocol, deployment, host):
                break
            time.sleep(0.2)
        else:
            raise SystemExit('external_service_not_ready')
    else:
        raise SystemExit('external_operation_invalid')
