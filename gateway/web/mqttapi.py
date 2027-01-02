"""Conexión MQTT con identidad aprovisionada fuera del navegador."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import ssl
import subprocess
import threading
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from cloud_client import CloudError, CloudSettings, certificate_identity
from cloud_identity import private_directory
from cloud_renewal import read_state, save_state
from mqtt_identity import MQTT_DIRECTORY, public_identity, tls_probe
import netstatus
import settingsapi
import server_endpoint
import cloud_runtime

LOG = logging.getLogger('modulinkr.web.mqtt')
SET_MQTT_SH = Path('/usr/local/libexec/modulinkr-web/set_mqtt.sh')
SHADOW = 'mqtt'
PROBE_TIMEOUT_S = 8.0
router = APIRouter(prefix='/api/mqtt')
_probe_lock = threading.Lock()
_verified = {}


def _err(status, code):
    return JSONResponse(status_code=status, content={'error': {'code': code}})


def _metadata():
    try:
        value = json.loads((MQTT_DIRECTORY / 'gateway/metadata.json').read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _shadow_config():
    active = server_endpoint.read().get('active')
    if active:
        return {'host': active['host'], 'port': active['port'], 'authentication': 'client_certificate', 'tls': True}
    saved = None
    try:
        if os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
            saved = _parse_body(read_state(MQTT_DIRECTORY / 'connection.json'))
        else:
            # El servicio nativo lee este archivo aunque la copia del visor sea anterior.
            from service_tls_trust import _read_public
            saved = _parse_body(json.loads(_read_public(MQTT_DIRECTORY / 'connection.json')))
    except (OSError, ValueError):
        pass
    if saved is None:
        saved = settingsapi.get_section(SHADOW, {})
    endpoint = _metadata().get('broker', {})
    return {'host': saved.get('host', endpoint.get('host', '')),
            'port': saved.get('port', endpoint.get('port', 8883)), 'authentication': 'client_certificate', 'tls': True}


def _parse_body(body):
    if not isinstance(body, dict) or set(body) != {'host', 'port'}:
        raise ValueError('mqtt_configuration_invalid')
    host, port = body['host'], body['port']
    if (not isinstance(host, str) or not re.fullmatch('[A-Za-z0-9.:-]{1,253}', host) or
            type(port) is not int or not 1 <= port <= 65535):
        raise ValueError('mqtt_configuration_invalid')
    return {'host': host, 'port': port}


async def _request_body(request):
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 1024:
            raise ValueError('mqtt_configuration_invalid')
    return _parse_body(json.loads(content))


@router.get('/estado')
def estado():
    configuration = _shadow_config()
    identity = public_identity()
    link = netstatus.gateway_link_state()
    verified = _verified.get((configuration['host'], configuration['port'], identity.get('fingerprint')), 0)
    if (identity.get('state') == 'installed' and verified and time.monotonic() - verified <= 90
            and link.get('mqtt_connected') is True):
        identity['state'] = 'connected'
    return {'config': configuration, 'identity': identity, 'enabled': link.get('mqtt_enabled'),
            'connected': link.get('mqtt_connected'), 'service_online': link.get('service_online')}


def _probe(configuration):
    state = server_endpoint.read()
    active = state.get('active')
    if state.get('operation'):
        return _err(409, 'server_address_pending')
    if active and active['host'] != configuration['host'].lower():
        return _err(409, 'server_address_mismatch')
    import paho.mqtt.client as mqtt
    if not _probe_lock.acquire(blocking=False):
        return _err(409, 'mqtt_probe_in_progress')
    client = None
    try:
        if _metadata().get('broker', {}).get('mtls_enabled') is not True:
            return _err(409, 'mqtt_security_pending')
        directory = MQTT_DIRECTORY / 'gateway'
        settings = CloudSettings('https://identity.example.test', str(directory / 'client.pem'),
            str(directory / 'client.key'), str(directory / 'broker-ca.pem'))
        identity = certificate_identity(settings, purpose='gateway_mqtt')
        if identity['device_uid'] != cloud_runtime.gateway_uid():
            raise CloudError('api_gateway_identity_mismatch')
        tls_probe(configuration['host'], configuration['port'], settings)
        probe = MQTT_DIRECTORY / 'probe'
        probe_settings = CloudSettings(settings.url, str(probe / 'client.pem'), str(probe / 'client.key'), str(probe / 'broker-ca.pem'))
        if certificate_identity(probe_settings, purpose='gateway_probe_mqtt')['device_uid'] != identity['device_uid']:
            raise CloudError('api_gateway_identity_mismatch')
        context = ssl.create_default_context(cafile=probe_settings.ca_file)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(probe_settings.certificate, probe_settings.key)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ml-probe-' + identity['device_uid'], protocol=mqtt.MQTTv311)
        client.tls_set_context(context)
        done = threading.Event()
        result = {'rc': None}
        def connected(_client, _userdata, _flags, reason_code, _properties):
            result['rc'] = reason_code.value
            done.set()
        client.on_connect = connected
        client.connect_async(configuration['host'], configuration['port'], keepalive=15)
        client.loop_start()
        if not done.wait(PROBE_TIMEOUT_S) or result['rc'] != 0:
            return _err(502, 'mqtt_connection_failed')
        if len(_verified) >= 32: _verified.clear()
        _verified[(configuration['host'], configuration['port'], identity['fingerprint'])] = time.monotonic()
        return {'ok': True, 'state': 'verified', 'fingerprint': identity['fingerprint']}
    except CloudError as error:
        return _err(503, error.code)
    except (OSError, ValueError, ssl.SSLError):
        return _err(502, 'mqtt_connection_failed')
    finally:
        if client:
            client.disconnect()
            client.loop_stop()
        _probe_lock.release()


@router.post('/probar')
async def probar(request: Request):
    try:
        configuration = await _request_body(request)
    except (ValueError, UnicodeError):
        return _err(400, 'mqtt_configuration_invalid')
    return await run_in_threadpool(_probe, configuration)


def _save_container_connection(configuration):
    directory = private_directory(MQTT_DIRECTORY)
    save_state(directory / 'connection.json', configuration)


@router.post('/guardar')
async def guardar(request: Request):
    try:
        configuration = await _request_body(request)
    except (ValueError, UnicodeError):
        return _err(400, 'mqtt_configuration_invalid')
    return await run_in_threadpool(_save, configuration)


def _save(configuration):
    with server_endpoint.LOCK:
        try:
            state = server_endpoint.read()
            if state.get('operation'):
                return _err(409, 'server_address_pending')
            if _metadata().get('broker', {}).get('mtls_enabled') is not True:
                return _err(409, 'mqtt_security_pending')
            if state.get('active'):
                if state['active']['host'] != configuration['host'].lower():
                    return _err(409, 'server_address_mismatch')
                state['active']['port'] = configuration['port']
                server_endpoint.save(state)
            elif os.environ.get('MODULINKR_INSTALLATION_PLATFORM') == 'container':
                _save_container_connection(configuration)
            else:
                result = subprocess.run(['sudo', '-n', str(SET_MQTT_SH)],
                input=json.dumps(configuration) + '\n', capture_output=True, text=True, timeout=15, check=False)
                if result.returncode:
                    return _err(502, 'mqtt_configuration_save_failed')
                settingsapi.set_section(SHADOW, configuration)
        except (OSError, ValueError, subprocess.SubprocessError):
            return _err(502, 'mqtt_configuration_save_failed')
    _verified.clear()
    return {'ok': True}
