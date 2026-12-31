"""Administración por sesión humana y entrega de órdenes al Gateway vigente."""
import logging
from pathlib import Path
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .context import principal, registry_context
from .errors import ApiError
from .external_mqtt import PORT, PUBLIC, catalog
from .external_mqtt_store import ExternalStore
from .identities import authoritative_gateway
from .mqtt_routes import broker_endpoint
from .smtp_settings import authorized
from .user_policy import integration_status

LOG = logging.getLogger('modulinkr.api')
router = APIRouter(prefix='/external-mqtt')
Point = Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')]


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool


class ClientInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    name: str = Field(min_length=1, max_length=64)
    read_points: list[Point] = Field(max_length=256)
    write_points: list[Point] = Field(max_length=256)


class ResultInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    state: Literal['queued', 'confirmed', 'verified', 'uncertain', 'error', 'expired', 'rejected']
    verification_conflict: bool = False


def gateway():
    identity = principal()
    identity.require('mqtt.manage')
    with registry_context.get().connection() as conn:
        if not authoritative_gateway(conn, identity):
            raise ApiError(403, 'permission_denied')
    return identity.deployment_id


def authorize(request, *actions):
    principal().require('mqtt.manage')
    return authorized(request, *(f'integrations.mqtt.{action}' for action in ('view', *actions)))


def store_path(settings):
    return Path(settings.registry_path).with_name('external-mqtt.sqlite')


def service_installed(protocol):
    return Path(f'/etc/systemd/system/modulinkr-external-{protocol}.service').is_file()


def snapshot(request, deployment, points=None):
    state = request.app.state
    endpoint = broker_endpoint(request)
    if points is None:
        points = catalog(state.database, deployment)
    status = state.external_mqtt.status(deployment)
    return integration_status(request, 'mqtt', dict(status, installed=status['available'] or service_installed('mqtt'), host=endpoint['host'], port=PORT,
                server_ca=endpoint['server_ca'], points=[{name: p[name] for name in PUBLIC} for p in points.values()]))


@router.get('/status')
def external_mqtt_status(request: Request):
    deployment, _ = authorize(request)
    return snapshot(request, deployment)


@router.put('/settings')
def configure_external_mqtt(request: Request, body: SettingsInput):
    deployment, actor = authorize(request, 'toggle')
    if body.enabled:
        broker_endpoint(request)
        if not request.app.state.external_mqtt.status(deployment)['available']:
            raise ApiError(503, 'external_mqtt_unavailable')
    request.app.state.external_mqtt.configure(deployment, body.enabled, allow_writes=request.state.integration_admin)
    LOG.info('event=external_mqtt.configured deployment=%s actor=%s enabled=%s', deployment, actor, body.enabled)
    return snapshot(request, deployment)


@router.post('/clients')
def create_external_mqtt_client(request: Request, response: Response, body: ClientInput):
    deployment, actor = authorize(request, 'credentials', 'configure', *(['writes'] if body.write_points else []))
    state = request.app.state
    broker_endpoint(request)
    points = catalog(state.database, deployment)
    client, password = state.external_mqtt.add(deployment, body.name, body.read_points, body.write_points, points)
    LOG.info('event=external_mqtt.created deployment=%s actor=%s client=%s reads=%d writes=%d',
             deployment, actor, client, len(body.read_points), len(body.write_points))
    response.headers['Cache-Control'] = 'no-store'
    return dict(client_id=client, password=password, status=snapshot(request, deployment, points))


@router.delete('/clients/{client_id}')
def revoke_external_mqtt_client(request: Request, client_id: str):
    deployment, actor = authorize(request, 'credentials')
    request.app.state.external_mqtt.revoke(deployment, client_id)
    LOG.info('event=external_mqtt.revoked deployment=%s actor=%s client=%s', deployment, actor, client_id)
    return snapshot(request, deployment)


@router.post('/commands/claim')
def claim_external_mqtt_command(request: Request):
    deployment = gateway()
    state = request.app.state
    enabled = state.external_mqtt.writes_enabled(deployment)
    if not enabled or not state.external_mqtt.pending(deployment):
        return {'enabled': enabled, 'command': None}
    points = catalog(state.database, deployment)
    return {'enabled': True, 'command': state.external_mqtt.claim(deployment, points, int(time.time()))}


@router.post('/commands/{command_id}/result')
def record_external_mqtt_result(request: Request, command_id: Point, body: ResultInput):
    return {'state': request.app.state.external_mqtt.result(gateway(), command_id, body.state, int(time.time()),
                                                           verification_conflict=body.verification_conflict)}
