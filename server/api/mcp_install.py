"""Prepara MCP en la base local del Servidor mediante la cuenta de instalación."""
from pathlib import Path
import re
import sys

from .mcp_identity import Endpoint


def identity_site(host, port, certificate, key, realm, *, mcp, discovery=True):
    headers = f'''        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host {host};
        proxy_set_header X-Forwarded-Host {host};
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-Port 443;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Forwarded "";
        proxy_set_header X-Forwarded-Prefix "";
        proxy_cache off;
'''
    locations = ''.join('    location ' + location + ' {\n' + headers + '    }\n'
                        for location in ('= /realms/' + realm, '^~ /realms/' + realm + '/', '^~ /resources/'))
    if mcp:
        paths = ['/mcp', '/.well-known/oauth-protected-resource/mcp']
        if discovery:
            paths.extend(('/.well-known/oauth-authorization-server/realms/' + realm, '/mcp/register', '/mcp/authorize'))
        for path in paths:
            locations += f'''    location = {path} {{
        proxy_pass http://127.0.0.1:8082;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host {host};
        proxy_buffering off;
        proxy_cache off;
        client_max_body_size 32k;
        access_log off;
    }}
'''
    return f'''server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {host};
    ssl_certificate {certificate};
    ssl_certificate_key {key};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_verify_client off;
    ssl_session_tickets off;
    client_max_body_size 1m;
{locations}    location / {{ return 404; }}
}}
'''


def enable_proxy(text, host):
    """Solo se amplía el sitio HTTPS que genera el instalador de identidad."""
    prefix, marker, site = text.partition('server {\n    listen 443 ssl;')
    if not prefix.startswith('# modulinkr-keycloak-https\n') or not marker:
        raise ValueError('mcp_proxy_unmanaged')
    port = re.search(r'proxy_pass http://127\.0\.0\.1:([0-9]+);', site)
    cert = re.search(r'ssl_certificate (/[a-zA-Z0-9_./-]+);', site)
    key = re.search(r'ssl_certificate_key (/[a-zA-Z0-9_./-]+);', site)
    if not port or not cert or not key or not 1024 <= int(port[1]) <= 65535:
        raise ValueError('mcp_proxy_unmanaged')
    args = (host, int(port[1]), cert[1], key[1], 'modulinkr')
    # La transición conserva los nombres anteriores en los dos bloques del mismo sitio.
    selector = 'server_name ' + host + ';'
    names = re.findall(r'(?m)^    (server_name [a-z0-9.-]+(?: [a-z0-9.-]+)+;)$', prefix)
    if names:
        if len(names) != 1 or not names[0].startswith('server_name ' + host + ' '):
            raise ValueError('mcp_proxy_unmanaged')
        if site.count(names[0]) != 1:
            raise ValueError('mcp_proxy_unmanaged')
        site = site.replace(names[0], selector)
    enabled = identity_site(*args, mcp=True)
    if marker + site not in (identity_site(*args, mcp=False), identity_site(*args, mcp=True, discovery=False), enabled):
        raise ValueError('mcp_proxy_unmanaged')
    return prefix + (enabled.replace(selector, names[0]) if names else enabled)


def provision_sql(deployment, host, consumer):
    if consumer not in ('modulinkr', 'modulinkr_consumer') or not re.fullmatch('[a-z0-9][a-z0-9.-]{0,252}', host):
        raise ValueError('mcp_installation_invalid')
    endpoint = Endpoint(deployment, f'https://{host}/realms/modulinkr', f'https://{host}/mcp')
    # La creación del esquema asigna los permisos de ingesta al usuario de sesión.
    # Se vuelve a la cuenta de instalación antes de preparar el rol independiente de MCP.
    return f"""BEGIN;
        SET LOCAL SESSION AUTHORIZATION "{consumer}";
        SELECT public.ensure_modulinkr_assignments('{endpoint.deployment}');
        SET LOCAL SESSION AUTHORIZATION postgres;
        SET LOCAL modulinkr.mcp_deployment='{endpoint.deployment}';
        SET LOCAL modulinkr.mcp_issuer='{endpoint.issuer}';
        SET LOCAL modulinkr.mcp_resource='{endpoint.resource}';
        {Path(__file__).with_name('mcp_access.sql').read_text()}
        COMMIT;"""


if __name__ == '__main__':
    print(provision_sql(*sys.argv[1:]))
