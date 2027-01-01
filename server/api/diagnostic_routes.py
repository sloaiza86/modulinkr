"""Exige el permiso de diagnóstico avanzado para gestionar el seguimiento por servicio."""
import logging
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from consumer import service_diagnostics as detail
from .errors import ApiError
from .smtp_settings import authorized


router = APIRouter(prefix='/diagnostics')
LOG = logging.getLogger('modulinkr.api')


class ServiceDetail(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    service: Literal['api', 'consumer', 'monitor', 'alarms']
    enabled: bool


def status(response):
    response.headers['Cache-Control'] = 'no-store'
    rows = []
    for service in detail.SERVICES:
        expires_at = detail.expiry(service)
        rows.append(dict(service=service, enabled=expires_at is not None, expires_at=expires_at))
    return dict(services=rows)


@router.get('/services')
def get_services(request: Request, response: Response):
    authorized(request, 'diagnostics.run')
    return status(response)


@router.post('/services')
def change_service(request: Request, response: Response, body: ServiceDetail):
    deployment, actor = authorized(request, 'diagnostics.run')
    try:
        deadline = detail.change(body.service, body.enabled)
    except OSError:
        LOG.warning('event=diagnostic.change_failed deployment=%s actor=%s service=%s enabled=%s',
                    deployment, actor, body.service, body.enabled)
        raise ApiError(503, 'diagnostic_services_unavailable') from None
    LOG.info('event=diagnostic.changed deployment=%s actor=%s service=%s enabled=%s expires_at=%s',
             deployment, actor, body.service, body.enabled, deadline)
    return status(response)
