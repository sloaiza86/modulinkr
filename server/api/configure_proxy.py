"""Generación de la frontera HTTPS con identidad comprobada por Nginx."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import os
from pathlib import Path
import re

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from .configuration import protected_value


def server_identity(host, certificate, key):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}', host):
        raise ValueError('api_hostname_invalid')
    cert = x509.load_pem_x509_certificate(Path(certificate).read_bytes())
    if not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc:
        raise ValueError('server_certificate_expired_or_not_yet_valid')
    private_key = serialization.load_pem_private_key(Path(key).read_bytes(), password=None)
    encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    if cert.public_key().public_bytes(encoding, form) != private_key.public_key().public_bytes(encoding, form):
        raise ValueError('server_certificate_key_mismatch')
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        raise ValueError('api_hostname_not_in_server_certificate') from None
    try: address = ipaddress.ip_address(host)
    except ValueError: address = None
    if address is not None:
        valid = address in names.get_values_for_type(x509.IPAddress)
    else:
        dns_names = names.get_values_for_type(x509.DNSName)
        if not dns_names or any('*' in name and (not name.startswith('*.') or name.count('*') != 1) for name in dns_names):
            raise ValueError('api_hostname_not_in_server_certificate')
        hostname = host.lower().removesuffix('.')
        first_label, separator, suffix = hostname.partition('.')
        patterns = [name.lower().removesuffix('.') for name in dns_names]
        valid = hostname in patterns or bool(first_label and separator and '*.' + suffix in patterns)
    if not valid:
        raise ValueError('api_hostname_not_in_server_certificate')


# Se comparten los bloques exactos entre la instalación y la actualización de la API privada.
MANAGEMENT_LOCATIONS = tuple(
    f'    location {selector} {{\n'
    f'        limit_except {methods} {{ deny all; }}\n'
    '        proxy_pass http://modulinkr_api_backend;\n'
    '    }\n'
    for selector, methods in (
        ('= /api/v1/updates/schedules', 'GET POST'),
        ('~ ^/api/v1/node-configurations/[0-9]+/activation$', 'GET PUT'),
        ('= /api/v1/external-mcp/settings', 'PUT'),
        ('~ ^/api/v1/external-mcp/clients/mcp_[0-9a-f]+$', 'DELETE'),
        ('= /api/v1/external-mqtt/settings', 'PUT'),
        ('~ ^/api/v1/external-(mqtt|database)/clients/[A-Za-z0-9_-]+$', 'DELETE'),
    )
)


def proxy_configuration(host, certificate, key, secret, port=443):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('api_https_port_invalid')
    if not re.fullmatch('[0-9a-f]{64}', secret):
        raise ValueError('proxy_secret_format_invalid')
    # Las rutas forman parte de la configuración de Nginx, no de una orden de shell.
    for path in (certificate, key):
        if not Path(path).is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+', path):
            raise ValueError('tls_file_path_invalid')
    return f'''upstream modulinkr_api_backend {{
    server 127.0.0.1:8081;
    keepalive 8;
}}
limit_req_zone $ssl_client_fingerprint zone=modulinkr_api_rate:10m rate=20r/s;
limit_conn_zone $ssl_client_fingerprint zone=modulinkr_api_connections:10m;
server {{
    listen {port} ssl;
    listen [::]:{port} ssl;
    server_name {host};
    ssl_certificate {certificate};
    ssl_certificate_key {key};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_client_certificate /etc/modulinkr/pki/client_ca.pem;
    ssl_verify_client on;
    ssl_verify_depth 2;
    ssl_session_tickets off;
    ssl_session_cache shared:modulinkr_api_tls:2m;
    client_max_body_size 64k;
    client_body_timeout 15s;
    client_header_timeout 15s;
    keepalive_timeout 60s;
    limit_req zone=modulinkr_api_rate burst=40 nodelay;
    limit_req_status 429;
    limit_conn modulinkr_api_connections 16;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Modulinkr-Proxy-Key "{secret}";
    proxy_set_header X-Modulinkr-Client-Verify $ssl_client_verify;
    proxy_set_header X-Modulinkr-Client-Cert $ssl_client_escaped_cert;
    proxy_read_timeout 30s;
    proxy_send_timeout 30s;
    proxy_buffering off;
    location = /api/v1/measurements/series {{
        limit_except GET POST {{ deny all; }}
        proxy_pass http://modulinkr_api_backend;
        gzip on;
        gzip_min_length 2048;
        gzip_types application/json;
        gzip_vary on;
        gzip_comp_level 1;
    }}
{MANAGEMENT_LOCATIONS[0].rstrip()}
    location = /api/v1/updates/server-management {{
        limit_except GET POST {{ deny all; }}
        proxy_pass http://modulinkr_api_backend;
    }}
    location /api/v1/updates/ {{
        limit_except GET {{ deny all; }}
        proxy_read_timeout 125s;
        proxy_pass http://modulinkr_api_backend;
    }}
{''.join(MANAGEMENT_LOCATIONS[1:]).rstrip()}
    location /api/v1/ {{
        limit_except GET POST {{ deny all; }}
        proxy_pass http://modulinkr_api_backend;
    }}
    location / {{ return 404; }}
}}
'''


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', type=int, default=443)
    parser.add_argument('--certificate', required=True)
    parser.add_argument('--key', required=True)
    parser.add_argument('--secret-file', default='/etc/modulinkr/api-proxy-secret')
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    server_identity(args.host, args.certificate, args.key)
    configuration = proxy_configuration(args.host, args.certificate, args.key, protected_value(args.secret_file), args.port)
    destination = Path(args.output)
    if destination.is_symlink(): parser.error('proxy_configuration_symlink_rejected')
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(configuration)


if __name__ == '__main__': main()
