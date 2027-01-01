"""Directorio privado de aplicaciones MCP y cuentas elegibles para el alta."""
import json
import re
import stat

from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .mcp_identity import APPLICATIONS, Endpoint
from .mcp_registration import REGISTRATIONS, check_callback

REGISTRY_OWNER = 0


class Application(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    oauth_client_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
    name: str = Field(min_length=1, max_length=128)
    subject: str | None = Field(pattern=r'^[A-Za-z0-9_-]{1,128}$')
    allow_writes: bool
    issuer: str
    resource: str
    deployment: str

    def public(self):
        return self.model_dump(include={'name', 'oauth_client_id', 'subject', 'allow_writes'})


class Registration(Application):
    redirect_uri: str | None


def registered(endpoint):
    # Los dos índices se leen por separado. Una aplicación nueva nunca oculta una anterior.
    result = {}
    try:
        for folder, model in ((APPLICATIONS, Application), (REGISTRATIONS, Registration)):
            _read_index(folder, model, endpoint, result)
        return result
    except (OSError, ValueError, RecursionError):
        raise ApiError(503, 'external_mcp_directory_unavailable') from None


def _read_index(folder, model, endpoint, result):
    try:
        directory = folder.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != REGISTRY_OWNER
            or directory.st_mode & 0o027):
        raise ValueError()
    for path in folder.iterdir():
        if path.suffix != '.json':
            continue
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != REGISTRY_OWNER
                or info.st_mode & 0o027 or info.st_size > 8192):
            raise ValueError()
        app = model.model_validate(json.loads(path.read_bytes()))
        if path.stem != app.oauth_client_id or not app.name.isprintable():
            raise ValueError()
        if isinstance(app, Registration):
            if app.subject is None:
                check_callback(app.redirect_uri)
            elif app.redirect_uri is not None:
                raise ValueError()
        if (app.deployment, app.issuer, app.resource) == (endpoint.deployment, endpoint.issuer, endpoint.resource):
            if app.oauth_client_id in result:
                raise ValueError()
            result[app.oauth_client_id] = app


def accounts(provider, apps):
    agents = {app.subject for app in apps if app.subject is not None}
    for user in provider.users():
        if user.get('enabled') is True and not user.get('serviceAccountClientId') and user['id'] not in agents:
            name = ' '.join(v for v in (user.get('firstName'), user.get('lastName')) if v)
            yield dict(subject=user['id'], username=user['username'], name=name)


def directory(provider, endpoint: Endpoint):
    if endpoint.issuer != provider.settings.issuer:
        raise ApiError(503, 'external_mcp_directory_unavailable')
    apps = sorted(registered(endpoint).values(), key=lambda app: (app.name.casefold(), app.oauth_client_id))
    people = list(accounts(provider, apps))
    return dict(applications=[app.public() for app in apps], accounts=people)


def check_person(provider, endpoint, subject, apps):
    if (provider.settings.issuer != endpoint.issuer
            or not any(person['subject'] == subject for person in accounts(provider, apps))):
        raise ApiError(409, 'external_mcp_identity_invalid')


def check_identity(provider, endpoint: Endpoint, grant):
    apps = registered(endpoint)
    app = apps.get(grant.oauth_client_id)
    if (endpoint.issuer != provider.settings.issuer or not app or (grant.write_points and not app.allow_writes)
            or (app.subject is not None and app.subject != grant.subject)):
        raise ApiError(409, 'external_mcp_identity_invalid')
    if app.subject is None:
        return check_person(provider, endpoint, grant.subject, apps.values())
    check_agent(provider, app)


def check_agent(provider, app):
    # El vínculo se obtuvo de service-account-user durante el registro. La consulta
    # individual de Keycloak puede omitir serviceAccountClientId.
    try:
        user = provider.call(provider.user_path(app.subject))
    except ApiError as error:
        if error.status_code == 404:
            raise ApiError(409, 'external_mcp_identity_invalid') from None
        raise
    if (user.get('id') != app.subject or user.get('enabled') is not True
            or user.get('serviceAccountClientId', app.oauth_client_id) != app.oauth_client_id):
        raise ApiError(409, 'external_mcp_identity_invalid')
