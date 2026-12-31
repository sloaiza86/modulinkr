"""Verificación de tokens de acceso de Keycloak para el recurso MCP."""
import asyncio
from dataclasses import dataclass
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

APPLICATIONS = Path('/etc/modulinkr/mcp-applications')
SCOPE = 'modulinkr.mcp.read'
WRITE_SCOPE = 'modulinkr.mcp.write'


@dataclass(frozen=True)
class Endpoint:
    deployment: str
    issuer: str
    resource: str

    def __post_init__(self):
        if (not isinstance(self.deployment, str) or not re.fullmatch(r'[0-9a-f]{12}', self.deployment)
                or self.deployment == '000000000000'):
            raise ValueError('mcp_deployment_invalid')
        for url, path in ((self.issuer, r'/realms/[a-zA-Z0-9._-]+'), (self.resource, '/mcp')):
            parsed = urlsplit(url)
            if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
                    or parsed.password is not None or not re.fullmatch(path, parsed.path)
                    or parsed.query or parsed.fragment or parsed.port == 0
                    or not re.fullmatch(r'[a-z0-9.-]+(:[0-9]+)?', parsed.netloc)
                    or url != parsed.geturl() or parsed.path.endswith(('/.', '/..'))):
                raise ValueError('mcp_endpoint_invalid')

    def provision(self, cursor):
        """Prepara el rol y sus permisos dentro de la transacción local de instalación."""
        if cursor.connection.autocommit:
            raise ValueError('mcp_transaction_required')
        for key, value in (('deployment', self.deployment), ('issuer', self.issuer), ('resource', self.resource)):
            cursor.execute('SELECT set_config(%s,%s,true)', ('modulinkr.mcp_' + key, value))
        cursor.execute(Path(__file__).with_name('mcp_access.sql').read_text())


class KeycloakVerifier:
    def __init__(self, endpoint, lookup, transport=None, *, verify=True):
        self.endpoint = endpoint
        self.lookup = lookup
        self.transport = transport
        self.verify = verify
        self.lock = asyncio.Lock()
        self.keys = {}
        self.refresh_after = self.expires = 0

    async def key(self, kid):
        import httpx
        import jwt

        # Un identificador desconocido no debe provocar una descarga por petición.
        async with self.lock:
            now = time.monotonic()
            if now >= self.expires or kid not in self.keys:
                if now < self.refresh_after:
                    return None
                self.refresh_after = now + 5
                async with httpx.AsyncClient(transport=self.transport, verify=self.verify, timeout=4, trust_env=False,
                                             follow_redirects=False) as http:
                    url = self.endpoint.issuer + '/protocol/openid-connect/certs'
                    async with http.stream('GET', url) as response:
                        response.raise_for_status()
                        raw = bytearray()
                        async for part in response.aiter_bytes():
                            raw.extend(part)
                            if len(raw) > 131072:
                                raise ValueError('mcp_jwks_size')
                keys = jwt.PyJWKSet.from_json(raw.decode('utf-8')).keys
                signing = [k for k in keys if k.key_type == 'RSA' and k.public_key_use in (None, 'sig')
                           and k.algorithm_name == 'RS256' and k.key_id and k.key.key_size >= 2048]
                self.keys = {k.key_id: k.key for k in signing}
                if len(self.keys) != len(signing):
                    self.keys = {}
                    raise ValueError('mcp_jwks_duplicate')
                self.expires = now + 60
            return self.keys.get(kid)

    async def verify_token(self, token):
        # El registro de clientes en Keycloak solo requiere la biblioteca estándar.
        import httpx
        import jwt
        from mcp.server.auth.provider import AccessToken

        if not 1 <= len(token) <= 16384:
            return None
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get('kid')
            if header.get('alg') != 'RS256' or not isinstance(kid, str) or not 1 <= len(kid) <= 256:
                return None
            key = await self.key(kid)
            if key is None:
                return None
            endpoint = self.endpoint
            claims = jwt.decode(token, key, algorithms=['RS256'], issuer=endpoint.issuer, audience=endpoint.resource,
                                options={'require': ['iss', 'aud', 'sub', 'azp', 'typ', 'exp', 'iat', 'scope',
                                                     'modulinkr_deployment_id']})
            if (claims['typ'] != 'Bearer' or claims['modulinkr_deployment_id'] != endpoint.deployment
                    or not isinstance(claims['scope'], str) or type(claims['exp']) is not int
                    or not isinstance(claims['azp'], str) or not isinstance(claims['sub'], str)):
                return None
            client, subject = claims['azp'], claims['sub']
            grant = await asyncio.to_thread(self.lookup, client, subject)
            if grant is None:
                return None
            return AccessToken(token=token, client_id=client, subject=subject, resource=endpoint.resource,
                               expires_at=claims['exp'], scopes=claims['scope'].split(),
                               claims={'iss': endpoint.issuer, 'grant_id': grant.client_id,
                                       'history': grant.history, 'reads': bool(grant.read_points),
                                       'writes': bool(grant.write_points)})
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, httpx.HTTPError):
            return None
