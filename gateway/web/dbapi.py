"""Configuración del endpoint HTTPS y prueba de la identidad cliente instalada."""
from __future__ import annotations

from dataclasses import replace
import json
import logging
from pathlib import Path
import subprocess
import server_endpoint

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import cloud_runtime
from cloud_client import CloudError
from cloud_identity import private_directory, write_atomic
import dataapi

LOG = logging.getLogger('modulinkr.cloud.configuration')
SET_DB_SH = Path('/usr/local/libexec/modulinkr-web/set_db.sh')
router = APIRouter(prefix='/api/cloud')
_save_lock = server_endpoint.LOCK


def _error(error):
    status = error.status if error.status in (400, 409) else 503
    return JSONResponse(status_code=status, content={'error': {'code': error.code}})


async def _request_url(request):
    try:
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {'url'}:
            raise ValueError()
        url = cloud_runtime.normalize_url(body['url'])
        replace(cloud_runtime.settings(), url=url).require_trusted_origin()
        return url
    except (ValueError, TypeError, KeyError):
        raise CloudError('api_configuration_invalid', 400) from None


def _persist(url):
    try:
        with _save_lock:
            configuration = replace(cloud_runtime.settings(), url=url)
            configuration.require_trusted_origin()
            selection = server_endpoint.read()
            if selection.get('operation'):
                raise CloudError('server_address_pending', 409)
            if configuration.approved_host:
                # La URL normalizada ya identifica la misma API. El origen inicial permanece intacto.
                return {'ok': True}
            if cloud_runtime.container_deployment():
                directory = private_directory(cloud_runtime.IDENTITY_DIRECTORY)
                endpoint = {'url': url, 'trusted_origin': configuration.trusted_origin}
                if configuration.deployment_id:
                    endpoint['deployment_id'] = configuration.deployment_id
                content = json.dumps(endpoint, separators=(',', ':'))
                write_atomic(directory / 'endpoint.json', content.encode(), mode=0o600)
            else:
                result = subprocess.run(['sudo', '-n', str(SET_DB_SH)], input='MODULINKR_API_URL=' + url + '\n',
                                        capture_output=True, text=True, timeout=20, check=False)
                if result.returncode:
                    raise CloudError('api_configuration_save_failed')
                cloud_runtime.set_url(url)
            dataapi.clear_cache()
            import systemapi
            systemapi.supervisor.refresh_cloud()
        LOG.info('event=api.connection_updated')
        return {'ok': True}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise CloudError('api_configuration_save_failed') from None


@router.get('/connection')
def get_connection():
    return cloud_runtime.connection_status()


@router.post('/connection')
async def save_connection(request: Request):
    try:
        url = await _request_url(request)
        return await run_in_threadpool(_persist, url)
    except CloudError as error:
        return _error(error)


def _probe(url):
    configuration = replace(cloud_runtime.settings(), url=url)
    result = cloud_runtime.request('GET', 'system/status', configuration=configuration, timeout=8, isolated=True)
    if not isinstance(result, dict) or result.get('connected') is not True or result.get('current') is not True:
        raise CloudError('api_database_unavailable')
    return {'ok': True, 'code': 'api_connection_verified'}


@router.post('/connection/test')
async def test_connection(request: Request):
    try:
        url = await _request_url(request)
        return await run_in_threadpool(_probe, url)
    except CloudError as error:
        return _error(error)
