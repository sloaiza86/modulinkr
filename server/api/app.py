"""Servicio local de datos y altas autenticadas del despliegue."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from functools import partial
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .alarm_routes import AlarmRecipients, router as alarm_router
from .alarm_sources import AlarmSources
from .alarm_store import AlarmStore
from .authentication import ClientIdentityMiddleware
from .configuration import Settings
from .database import Database
from .diagnostic_routes import router as diagnostic_router
from .equipment_registry_runtime import EquipmentRegistryRuntime
from .identities import IdentityRegistry
from .identity_mail import IdentityMail, MAIL_PATH, router as identity_mail_router
from .issuer import StepIssuer
from . import external_database, external_mcp, external_mqtt_routes, node_config_routes
from .node_config_store import NodeConfigStore
from .node_replacement_authority import ReplacementAuthority
from . import node_mqtt_probe_routes, node_replacement_routes
from . import certificate_inventory, certificate_operation_routes, certificate_revocations, data_routes, operation_routes, enrollment_routes, identity_routes, mqtt_routes, smtp_settings, user_routes, viewer_certificates
from . import public_trust_transition_routes
from .user_provider import ManagementSettings, KeycloakManagement
from .user_store import UserStore
from .user_management import UserManagement
from .viewer_external import ExternalViewerIssuer
from .viewer_issuer import ViewerStepIssuer
from .update_routes import router as update_router

LOG = logging.getLogger('modulinkr.api')


def create_app(settings=None, database=None, registry=None, issuer=None, mqtt_endpoint=None, user_management=None, *,
               viewer_policy_loader=None, viewer_step_issuer=None, viewer_external_issuer=None, equipment_registry=None):
    # Uvicorn configura sus propios registros y deja los de la aplicación sin destino.
    if not LOG.hasHandlers():
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(levelname)s %(name)s %(message)s'))
        LOG.addHandler(handler)
    if LOG.level == logging.NOTSET:
        LOG.setLevel(logging.INFO)
    settings = settings or Settings.from_environment()
    registry = registry or IdentityRegistry(settings.registry_path)
    database = database or Database(settings)
    replacement_authority = ReplacementAuthority(registry, Path(settings.registry_path).with_name('node-replacement.key'))
    equipment_registry = equipment_registry or EquipmentRegistryRuntime.installed(
        settings, registry, database, replacement_authority)
    issuer = issuer or StepIssuer(settings)
    smtp_store = smtp_settings.SmtpStore(Path(settings.registry_path).with_name('smtp.sqlite'))
    identity_mail = None

    if user_management is None and Path(settings.user_management_config).is_file():
        configuration = ManagementSettings.load(settings.user_management_config)
        from .mcp_connect import update_viewer
        update_viewer(database, configuration)
        identity_mail = IdentityMail(smtp_store)
        user_management = UserManagement(KeycloakManagement(configuration, identity_mail=identity_mail),
                                         UserStore(configuration.store_path),
                                         revoke_access=partial(external_mcp.revoke_account_access, database))

    @asynccontextmanager
    async def lifespan(app):
        async def resume_equipment_registry():
            while True:
                try:
                    await asyncio.to_thread(equipment_registry.resume_pending)
                except Exception as error:
                    LOG.warning('event=equipment_registry_retry_failed type=%s', type(error).__name__)
                await asyncio.sleep(15)

        async with asyncio.TaskGroup() as tasks:
            worker = tasks.create_task(resume_equipment_registry())
            try:
                yield
            finally:
                worker.cancel()
        database.close()
        if user_management is not None:
            user_management.provider.close()
        if issuer is not None:
            issuer.close()

    app = FastAPI(title='ModuLinkr Deployment API', version='1.0.0', lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url='/api/v1/openapi.json')

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return JSONResponse(status_code=error.status_code, content={'error': {'code': error.detail}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return JSONResponse(status_code=422, content={'error': {'code': 'request_invalid'}})

    @app.exception_handler(Exception)
    async def internal_error(request, error):
        LOG.error('event=api.request_failed type=%s', type(error).__name__)
        return JSONResponse(status_code=503, content={'error': {'code': 'service_unavailable'}})

    app.state.user_management = user_management
    app.state.update_schedules = Path(settings.registry_path).with_name('update-schedules.sqlite')
    app.state.smtp_store = smtp_store
    app.state.node_config_store = NodeConfigStore(Path(settings.registry_path).with_name('node-config.key'))
    app.state.node_replacement_authority = replacement_authority
    app.state.equipment_registry = equipment_registry
    app.state.alarm_store = AlarmStore(Path(settings.registry_path).with_name('alarms.sqlite'))
    app.state.alarm_sources = AlarmSources(database, registry, settings)
    app.state.alarm_recipients = AlarmRecipients(user_management)
    app.state.identity_mail = identity_mail
    app.state.certificate_revocation_available = True
    app.state.viewer_policy_loader = viewer_policy_loader or viewer_certificates.load_viewer_policy
    app.state.viewer_step_issuer = viewer_step_issuer or ViewerStepIssuer(settings)
    app.state.viewer_external_issuer = viewer_external_issuer or ExternalViewerIssuer(settings)
    app.include_router(user_routes.router, prefix='/api/v1')
    app.include_router(data_routes.router, prefix='/api/v1')
    app.include_router(operation_routes.router, prefix='/api/v1')
    app.include_router(enrollment_routes.router, prefix='/api/v1')
    app.include_router(identity_routes.router, prefix='/api/v1')
    app.include_router(mqtt_routes.router, prefix='/api/v1')
    app.state.external_mqtt = external_mqtt_routes.ExternalStore(external_mqtt_routes.store_path(settings))
    app.include_router(external_mqtt_routes.router, prefix='/api/v1')
    app.include_router(external_database.router, prefix='/api/v1')
    app.include_router(external_mcp.router, prefix='/api/v1')
    app.include_router(certificate_inventory.router, prefix='/api/v1')
    from . import server_address
    app.include_router(certificate_operation_routes.router, prefix='/api/v1')
    app.include_router(server_address.router, prefix='/api/v1')
    app.include_router(public_trust_transition_routes.router, prefix='/api/v1')
    app.include_router(certificate_revocations.router, prefix='/api/v1')
    app.include_router(viewer_certificates.router, prefix='/api/v1')
    app.include_router(smtp_settings.router, prefix='/api/v1')
    app.include_router(node_config_routes.router, prefix='/api/v1')
    app.include_router(node_replacement_routes.router, prefix='/api/v1')
    app.include_router(node_mqtt_probe_routes.router, prefix='/api/v1')
    app.include_router(alarm_router, prefix='/api/v1')
    app.include_router(diagnostic_router, prefix='/api/v1')
    app.include_router(update_router, prefix='/api/v1')
    if identity_mail is not None:
        app.include_router(identity_mail_router)
    for route in app.routes:
        if hasattr(route, 'operation_id'):
            route.operation_id = route.name
    app.add_middleware(ClientIdentityMiddleware, settings=settings, registry=registry, database=database,
                       identity_mail_path=MAIL_PATH if identity_mail is not None else None)
    app.state.registry, app.state.database, app.state.issuer = registry, database, issuer
    app.state.settings, app.state.mqtt_endpoint = settings, mqtt_endpoint
    return app
