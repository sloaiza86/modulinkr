"""Directorio privado de aplicaciones MCP y cuentas elegibles para el alta."""
import json
import re
import stat

from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .mcp_identity import APPLICATIONS, Endpoint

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


def registered(endpoint):
    # El instalador conserva un índice separado de las credenciales de los agentes.
    try:
        try:
            directory = APPLICATIONS.lstat()
        except FileNotFoundError:
            return {}
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != REGISTRY_OWNER
                or directory.st_mode & 0o027):
            raise ValueError()
        result = {}
        for path in APPLICATIONS.iterdir():
            if path.suffix != '.json':
                continue
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != REGISTRY_OWNER
                    or info.st_mode & 0o027 or info.st_size > 8192):
                raise ValueError()
            app = Application.model_validate(json.loads(path.read_bytes()))
            if path.stem != app.oauth_client_id or not app.name.isprintable():
                raise ValueError()
            if (app.deployment, app.issuer, app.resource) == (endpoint.deployment, endpoint.issuer, endpoint.resource):
                result[app.oauth_client_id] = app
        return result
    except (OSError, ValueError, RecursionError):
        raise ApiError(503, 'external_mcp_directory_unavailable') from None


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
    people = list(accounts(provider, apps)) if any(app.subject is None for app in apps) else []
    return dict(applications=[app.public() for app in apps], accounts=people)


def check_identity(provider, endpoint: Endpoint, grant):
    apps = registered(endpoint)
    app = apps.get(grant.oauth_client_id)
    if (endpoint.issuer != provider.settings.issuer or not app or (grant.write_points and not app.allow_writes)
            or (app.subject is not None and app.subject != grant.subject)):
        raise ApiError(409, 'external_mcp_identity_invalid')
    if app.subject is None:
        if not any(person['subject'] == grant.subject for person in accounts(provider, apps.values())):
            raise ApiError(409, 'external_mcp_identity_invalid')
        return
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
