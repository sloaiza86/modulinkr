"""Configura HTTPS de identidad en un sitio propio, conservando la API existente."""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import pwd
import re
import socket
import ssl
import stat
import sys
import time

from .activate import request
from .artifacts import REPOSITORY
from .embedded.install import configuration_with_provider
from .installation import CONFIG_DIR, STATE_DIR, Installer, System, hostname, runtime_configuration
from .realm import LocalIdentity, REALM


NGINX_FILE = Path('/etc/nginx/conf.d/modulinkr-keycloak.conf')
HTTPS_STATE = STATE_DIR / 'https.json'
WEBROOT = STATE_DIR / 'acme-webroot'
ACME_DIR = CONFIG_DIR / 'acme'
ACME_CONFIG = ACME_DIR / 'cli.ini'
ACME_WORK = STATE_DIR / 'acme-work'
ACME_LOGS = Path('/var/log/modulinkr-keycloak-acme')
CERTIFICATE = ACME_DIR / 'live/modulinkr-keycloak/fullchain.pem'
PRIVATE_KEY = ACME_DIR / 'live/modulinkr-keycloak/privkey.pem'
RENEW_HOOK = CONFIG_DIR / 'certificate-renewed.sh'
RENEW_RUNNER = CONFIG_DIR / 'renew-certificate.sh'
RENEW_SERVICE = Path('/etc/systemd/system/modulinkr-keycloak-certificate-renew.service')
RENEW_TIMER = Path('/etc/systemd/system/modulinkr-keycloak-certificate-renew.timer')
MARKER = '# modulinkr-keycloak-https\n'


def configuration_path(value):
    path = Path(value)
    if not path.is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(path)) or '..' in path.parts:
        raise ValueError('identity_tls_path_invalid')
    resolved = path.resolve()
    if resolved == REPOSITORY or REPOSITORY in resolved.parents:
        raise ValueError('identity_tls_file_inside_repository')
    return path


def challenge_configuration(host):
    host = hostname(host)
    return MARKER + f'''server {{
    listen 80;
    listen [::]:80;
    server_name {host};
    location ^~ /.well-known/acme-challenge/ {{
        root {WEBROOT};
        default_type text/plain;
        try_files $uri =404;
    }}
    location / {{ return 404; }}
}}
'''


def proxy_configuration(host, port, certificate, key, *, mcp=False):
    host = hostname(host)
    certificate, key = configuration_path(certificate), configuration_path(key)
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('identity_port_invalid')
    from api.mcp_install import identity_site
    return challenge_configuration(host) + identity_site(host, port, certificate, key, REALM, mcp=mcp)


def global_acme_configurations():
    return (Path('/etc/letsencrypt/cli.ini'), Path(pwd.getpwuid(0).pw_dir) / '.config/letsencrypt/cli.ini')


def renewal_files():
    hook = '#!/bin/sh\nset -eu\n/usr/sbin/nginx -t\n/usr/bin/systemctl reload nginx.service\n'
    runner = f'''#!/bin/sh
set -eu
for acme_global_config in /etc/letsencrypt/cli.ini "${{XDG_CONFIG_HOME:-${{HOME:-{pwd.getpwuid(0).pw_dir}}}/.config}}/letsencrypt/cli.ini"; do
    if [ -f "$acme_global_config" ] && ! /usr/bin/awk '/^[[:space:]]*($|#)/ {{next}} /^[[:space:]]*(max-log-backups[[:space:]]*=[[:space:]]*0|preconfigured-renewal[[:space:]]*=[[:space:]]*True)[[:space:]]*$/ {{next}} {{exit 1}}' "$acme_global_config"; then
        printf '%s\\n' 'identity_global_acme_configuration_requires_review' >&2
        exit 1
    fi
done
exec /usr/bin/certbot renew --config {ACME_CONFIG} --non-interactive --cert-name modulinkr-keycloak --config-dir {ACME_DIR} --work-dir {ACME_WORK} --logs-dir {ACME_LOGS} --no-directory-hooks --deploy-hook {RENEW_HOOK}
'''
    service = f'''[Unit]
Description=Renew ModuLinkr Keycloak certificate
After=network-online.target nginx.service
Wants=network-online.target

[Service]
Type=oneshot
UMask=0077
ExecStart={RENEW_RUNNER}
'''
    timer = '''[Unit]
Description=Schedule ModuLinkr Keycloak certificate renewal

[Timer]
OnCalendar=*-*-* 00,12:00:00
RandomizedDelaySec=3600
Persistent=true

[Install]
WantedBy=timers.target
'''
    return {RENEW_HOOK: (hook, 0o700), RENEW_RUNNER: (runner, 0o700),
            RENEW_SERVICE: (service, 0o644), RENEW_TIMER: (timer, 0o644)}


class HTTPSInstaller(Installer):
    def check_global_acme_configuration(self):
        # Certbot combina los archivos predeterminados incluso al indicar --config.
        for path in global_acme_configurations():
            target = self.path(path)
            # Ubuntu aporta estas dos opciones: solo afectan registros y mensajes de renovación.
            allowed = r'(?:max-log-backups\s*=\s*0|preconfigured-renewal\s*=\s*True)'
            if target.is_file() and any(line.strip() and not line.lstrip().startswith('#')
                                        and not re.fullmatch(allowed, line.strip())
                                        for line in target.read_text().splitlines()):
                raise ValueError('identity_global_acme_configuration_requires_review')

    def require_dependencies(self, acme):
        for command, arguments in [('nginx', ['-v']), ('openssl', ['version'])] + ([('certbot', ['--version'])] if acme else []):
            try:
                self.system.run([command, *arguments])
            except (OSError, ValueError):
                raise ValueError('identity_https_dependency_missing:' + command) from None
        if self.system.run(['systemctl', 'is-active', '--quiet', 'nginx.service'], check=False).returncode:
            raise ValueError('identity_https_active_nginx_required')

    def nginx_inventory(self, host):
        output = self.system.run(['nginx', '-T']).stdout
        if not re.search(r'\binclude\s+/etc/nginx/conf\.d/\*\.conf\s*;', output) or not self.path(NGINX_FILE.parent).is_dir():
            raise ValueError('identity_nginx_conf_directory_not_included')
        files = {}
        for block in re.split(r'^# configuration file ', output, flags=re.M)[1:]:
            name, content = block.split(':\n', 1)
            path = Path(name)
            if path == NGINX_FILE:
                continue
            files[path] = hashlib.sha256(self.path(path).read_bytes()).hexdigest()
            for names in re.findall(r'\bserver_name\s+([^;]+);', re.sub(r'#[^\n]*', '', content)):
                for name in names.split():
                    name = name.strip('"\'').lower()
                    matches = name == host or fnmatch.fnmatchcase(host, name)
                    if name.startswith('.'):
                        matches |= host == name[1:] or host.endswith(name)
                    if name.startswith('~'):
                        # Un nombre regular puede contener PCRE que no se puede evaluar aquí.
                        raise ValueError('identity_nginx_regex_hostname_requires_review')
                    if matches:
                        listeners = re.findall(r'(?m)^\s*listen\s+(?:\[::\]:)?(\d+)\s+ssl\s*;', content)
                        if path == Path('/etc/nginx/conf.d/modulinkr-api.conf') and listeners and all(port == '8444' for port in listeners):
                            continue
                        raise ValueError('identity_nginx_hostname_conflict')
        if not files:
            raise ValueError('identity_nginx_configuration_inventory_missing')
        return files

    def unchanged(self, inventory, host):
        if self.nginx_inventory(host) != inventory:
            raise ValueError('identity_existing_nginx_configuration_changed')

    def trusted_file(self, path, private=False):
        boundary = self.system.root.resolve()
        original = boundary / str(configuration_path(path)).lstrip('/')
        actual = original.resolve(strict=True)
        if actual != boundary and boundary not in actual.parents:
            raise ValueError('identity_tls_file_outside_system_root')
        if actual == REPOSITORY or REPOSITORY in actual.parents:
            raise ValueError('identity_tls_file_inside_repository')
        # Se protege también la ruta del enlace, que podría sustituirse aunque su destino sea seguro.
        for candidate in (original, actual):
            for parent in [candidate] + list(candidate.parents):
                info = parent.lstat()
                if info.st_uid != self.system.owner or (not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022):
                    raise ValueError('identity_tls_file_owner_or_permissions_invalid')
                if parent == boundary:
                    break
        info = actual.stat()
        if not stat.S_ISREG(info.st_mode) or (private and info.st_mode & 0o077):
            raise ValueError('identity_tls_file_owner_or_permissions_invalid')
        return actual

    def certificate_identity(self, host, certificate, key, ca=None):
        certificate = self.trusted_file(certificate)
        key = self.trusted_file(key, private=True)
        extension = self.system.run(['openssl', 'x509', '-in', str(certificate), '-noout', '-ext', 'subjectAltName']).stdout
        if not re.search(r'DNS:|IP Address:', extension):
            raise ValueError('identity_certificate_san_required')
        try:
            ipaddress.ip_address(host)
            name_option = '-verify_ip'
        except ValueError:
            name_option = '-verify_hostname'
        trust = ['-CAfile', str(self.trusted_file(ca))] if ca else []
        self.system.run(['openssl', 'verify', '-purpose', 'sslserver', name_option, host, *trust,
                         '-untrusted', str(certificate), str(certificate)])
        public = self.system.run(['openssl', 'x509', '-in', str(certificate), '-pubkey', '-noout']).stdout
        public = self.system.run(['openssl', 'pkey', '-pubin', '-outform', 'PEM'], data=public).stdout
        private_public = self.system.run(['openssl', 'pkey', '-in', str(key), '-passin', 'pass:', '-pubout', '-outform', 'PEM']).stdout
        if public != private_public:
            raise ValueError('identity_certificate_key_mismatch')
        return hashlib.sha256(certificate.read_bytes()).hexdigest()

    def readiness(self, metadata):
        deadline = time.monotonic() + 300
        next_report = 0
        while time.monotonic() < deadline:
            try:
                result = request('http://127.0.0.1:' + str(metadata['management_port']), '/health/ready')
                if result.get('status') == 'UP':
                    return
            except (ValueError, OSError):
                pass
            if time.monotonic() >= next_report:
                print(json.dumps({'action': 'identity_https_waiting_for_keycloak'}), flush=True)
                next_report = time.monotonic() + 15
            time.sleep(1)
        raise ValueError('identity_https_keycloak_readiness_timeout')

    def probe(self, host, ca=None):
        context = ssl.create_default_context(cafile=str(self.trusted_file(ca)) if ca else None)
        results = {}
        paths = [('/realms/' + REALM + '/.well-known/openid-configuration', 200),
                 ('/admin/', 404), ('/realms/master/.well-known/openid-configuration', 404),
                 ('/health/ready', 404), ('/metrics', 404)]
        for path, expected in paths:
            with socket.create_connection(('127.0.0.1', 443), timeout=20) as connection:
                with context.wrap_socket(connection, server_hostname=host) as channel:
                    channel.sendall(('GET ' + path + ' HTTP/1.1\r\nHost: ' + host + '\r\nConnection: close\r\n\r\n').encode('ascii'))
                    response = http.client.HTTPResponse(channel)
                    response.begin()
                    body = response.read(1024 * 1024 + 1)
                    if response.status != expected or len(body) > 1024 * 1024:
                        raise ValueError('identity_https_proxy_probe_failed')
                    if expected == 200 and json.loads(body)['issuer'] != 'https://' + host + '/realms/' + REALM:
                        raise ValueError('identity_https_issuer_mismatch')
                    results[path] = response.status
        return results

    def wait_for_proxy(self, host, ca=None):
        # La recarga acepta la señal antes de que todos los workers sirvan el sitio nuevo.
        deadline = time.monotonic() + 30
        while True:
            try:
                return self.probe(host, ca)
            except (OSError, ValueError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)

    def configure(self, host=None, certificate=None, key=None, ca=None, acme_email=None, accept_acme_terms=False):
        self.system.require_root()
        with self.lock():
            identity = LocalIdentity(self.system)
            if identity.state()['state'] != 'ready':
                raise ValueError('identity_prepared_realm_required')
            metadata_path = STATE_DIR / 'install.json'
            metadata = json.loads(self.read_file(metadata_path, private=True))
            existing = json.loads(self.read_file(HTTPS_STATE, private=True)) if self.path(HTTPS_STATE).exists() else None
            if existing and (existing.get('schema_version') != 1 or existing.get('state') not in ('preparing', 'ready')):
                raise ValueError('identity_https_state_invalid')
            host = hostname(host or (existing or {}).get('host') or input('Identity HTTPS hostname: ').strip())
            if existing and existing['host'] != host:
                raise ValueError('identity_https_hostname_change_requires_review')
            if bool(certificate) != bool(key):
                raise ValueError('identity_certificate_and_key_required_together')
            mode = 'provided' if certificate else (existing or {}).get('certificate_source', 'acme')
            if existing and mode != existing['certificate_source']:
                raise ValueError('identity_certificate_source_change_requires_review')
            certificate = configuration_path(certificate or (existing or {}).get('certificate') or CERTIFICATE)
            key = configuration_path(key or (existing or {}).get('key') or PRIVATE_KEY)
            ca = configuration_path(ca or existing['ca_certificate']) if ca or (existing or {}).get('ca_certificate') else None
            if existing and (str(certificate), str(key), str(ca) if ca else None) != (
                    existing['certificate'], existing['key'], existing.get('ca_certificate')):
                raise ValueError('identity_tls_paths_change_requires_review')
            if mode == 'acme' and (str(certificate), str(key)) != (str(CERTIFICATE), str(PRIVATE_KEY)):
                raise ValueError('identity_acme_paths_invalid')
            self.require_dependencies(mode == 'acme')
            if mode == 'acme':
                self.check_global_acme_configuration()
            inventory = self.nginx_inventory(host)
            mcp = self.path('/etc/modulinkr/external-mcp.env').is_file()
            configuration = proxy_configuration(host, metadata['http_port'], certificate, key, mcp=mcp)
            before_proxy = self.read_file(NGINX_FILE) if self.path(NGINX_FILE).exists() else None
            managed = (configuration, challenge_configuration(host),
                       proxy_configuration(host, metadata['http_port'], certificate, key))
            aliases = Path('/etc/modulinkr-bootstrap/service-aliases.json')
            if self.path(aliases).exists():
                names = [host, *(hostname(name) for name in json.loads(self.read_file(aliases, private=True)))]
                selector = 'server_name ' + ' '.join(names) + ';'
                managed = tuple(text.replace('server_name ' + host + ';', selector) for text in managed)
                configuration = managed[0]
            if before_proxy is not None and (not existing or before_proxy not in managed):
                raise ValueError('identity_unmanaged_nginx_configuration')
            before_runtime = self.read_file(CONFIG_DIR / 'keycloak.conf')
            expected_runtime = runtime_configuration(metadata['hostname'], metadata['http_port'], metadata['management_port'], metadata['postgresql_port'])
            embedded_provider = before_runtime == configuration_with_provider(expected_runtime)
            if before_runtime != expected_runtime and not embedded_provider:
                raise ValueError('identity_runtime_configuration_changed')
            if existing and metadata['hostname'] not in (existing['original_hostname'], host):
                raise ValueError('identity_runtime_hostname_changed')
            renewals = renewal_files() if mode == 'acme' else {}
            saved = {}
            for path in (NGINX_FILE, CONFIG_DIR / 'keycloak.conf', metadata_path, *renewals):
                target = self.path(path)
                if target.exists():
                    info = target.stat()
                    saved[path] = (self.read_file(path, private=path == metadata_path or path == RENEW_HOOK),
                                   stat.S_IMODE(info.st_mode), info.st_gid)
                else:
                    saved[path] = None
            for path, (content, _) in renewals.items():
                if saved[path] and (not existing or saved[path][0] != content):
                    raise ValueError('identity_unmanaged_certificate_renewal')
            needs_certificate = mode == 'acme' and not self.path(certificate).exists() and not self.path(key).exists()
            if existing and existing['state'] == 'ready' and (not self.path(certificate).exists() or not self.path(key).exists()):
                raise ValueError('identity_https_certificate_missing')
            if needs_certificate:
                try:
                    ipaddress.ip_address(host)
                except ValueError:
                    pass
                else:
                    raise ValueError('identity_acme_dns_hostname_required')
                if '.' not in host:
                    raise ValueError('identity_acme_dns_hostname_required')
                if not accept_acme_terms:
                    raise ValueError('identity_acme_terms_acceptance_required')
                acme_email = acme_email or input('ACME contact email: ').strip()
                if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', acme_email):
                    raise ValueError('identity_acme_email_invalid')
            else:
                fingerprint = self.certificate_identity(host, certificate, key, ca)
            if existing and existing['state'] == 'ready' and before_proxy is None:
                raise ValueError('identity_https_configuration_missing')
            renewal_active = not renewals or (
                self.system.run(['systemctl', 'is-enabled', '--quiet', RENEW_TIMER.name], check=False).returncode == 0
                and self.system.run(['systemctl', 'is-active', '--quiet', RENEW_TIMER.name], check=False).returncode == 0)
            if (existing and existing['state'] == 'ready' and not needs_certificate and renewal_active
                    and metadata['hostname'] == host and before_proxy == configuration
                    and existing['certificate_sha256'] == fingerprint
                    and all(saved[path] and saved[path][0] == content for path, (content, _) in renewals.items())):
                self.probe(host, ca)
                self.unchanged(inventory, host)
                return self.report(host, mode)
            state = {'schema_version': 1, 'state': 'preparing', 'host': host, 'certificate_source': mode,
                     'certificate': str(certificate), 'key': str(key), 'ca_certificate': str(ca) if ca else None,
                     'original_hostname': (existing or {}).get('original_hostname', metadata['hostname'])}
            self.write_file(HTTPS_STATE, json.dumps(state, indent=2) + '\n', replace=True)
            restarted = False
            reloaded = False
            timer_enabled = False
            try:
                if needs_certificate:
                    for path in (ACME_DIR, ACME_WORK, ACME_LOGS):
                        self.directory(path, 0o700)
                    self.write_file(ACME_CONFIG, '# modulinkr-keycloak-acme\n')
                    self.directory(WEBROOT)
                    self.write_file(NGINX_FILE, challenge_configuration(host), 0o644, replace=True)
                    self.system.run(['nginx', '-t'])
                    self.unchanged(inventory, host)
                    self.system.run(['systemctl', 'reload', 'nginx.service'])
                    reloaded = True
                    self.system.run(['certbot', 'certonly', '--config', str(ACME_CONFIG), '--webroot', '--webroot-path', str(WEBROOT),
                                     '--config-dir', str(ACME_DIR), '--work-dir', str(ACME_WORK), '--logs-dir', str(ACME_LOGS),
                                     '--cert-name', 'modulinkr-keycloak', '--domain', host, '--email', acme_email,
                                     '--agree-tos', '--non-interactive', '--no-directory-hooks'], visible=True)
                    fingerprint = self.certificate_identity(host, certificate, key, ca)
                if metadata['hostname'] != host:
                    group = self.path(CONFIG_DIR / 'keycloak.conf').stat().st_gid
                    runtime = runtime_configuration(host, metadata['http_port'], metadata['management_port'],
                                                    metadata['postgresql_port'])
                    if embedded_provider:
                        runtime = configuration_with_provider(runtime)
                    self.write_file(CONFIG_DIR / 'keycloak.conf', runtime, 0o640, replace=True, gid=group)
                    metadata = dict(metadata, hostname=host)
                    self.write_file(metadata_path, json.dumps(metadata, indent=2) + '\n', replace=True)
                    restarted = True
                    self.system.run(['systemctl', 'restart', 'modulinkr-keycloak.service'])
                    self.readiness(metadata)
                discovery = request('http://127.0.0.1:' + str(metadata['http_port']), '/realms/' + REALM + '/.well-known/openid-configuration')
                if discovery.get('issuer') != 'https://' + host + '/realms/' + REALM:
                    raise ValueError('identity_https_issuer_mismatch')
                self.write_file(NGINX_FILE, configuration, 0o644, replace=True)
                for path, (content, mode_bits) in renewals.items():
                    self.write_file(path, content, mode_bits, replace=True)
                self.system.run(['nginx', '-t'])
                self.unchanged(inventory, host)
                if before_proxy != configuration or restarted or reloaded or fingerprint != (existing or {}).get('certificate_sha256'):
                    self.system.run(['systemctl', 'reload', 'nginx.service'])
                    reloaded = True
                self.wait_for_proxy(host, ca)
                if renewals:
                    self.system.run(['systemctl', 'daemon-reload'])
                    timer_enabled = True
                    self.system.run(['systemctl', 'enable', '--now', RENEW_TIMER.name])
                self.unchanged(inventory, host)
                state.update(state='ready', certificate_sha256=fingerprint)
                self.write_file(HTTPS_STATE, json.dumps(state, indent=2) + '\n', replace=True)
                return self.report(host, mode)
            except Exception:
                try:
                    if timer_enabled and not (existing and existing['state'] == 'ready'):
                        self.system.run(['systemctl', 'disable', '--now', RENEW_TIMER.name])
                    for path, previous in saved.items():
                        if previous is None:
                            self.path(path).unlink(missing_ok=True)
                        else:
                            content, mode_bits, group = previous
                            self.write_file(path, content, mode_bits, replace=True, gid=group)
                    if renewals:
                        self.system.run(['systemctl', 'daemon-reload'])
                    if restarted:
                        self.system.run(['systemctl', 'restart', 'modulinkr-keycloak.service'])
                        self.readiness(json.loads(self.read_file(metadata_path, private=True)))
                    if reloaded:
                        self.system.run(['nginx', '-t'])
                        self.unchanged(inventory, host)
                        self.system.run(['systemctl', 'reload', 'nginx.service'])
                except Exception:
                    raise ValueError('identity_https_rollback_requires_review') from None
                raise

    @staticmethod
    def report(host, mode):
        return {'action': 'identity_https_ready', 'public_url': 'https://' + host,
                'issuer': 'https://' + host + '/realms/' + REALM, 'certificate_source': mode,
                'administration_exposed': False, 'external_reachability': 'pending',
                'renewal': 'dedicated_timer' if mode == 'acme' else 'external_certificate_manager'}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--host')
    parser.add_argument('--certificate', type=Path)
    parser.add_argument('--key', type=Path)
    parser.add_argument('--ca-certificate', type=Path)
    parser.add_argument('--acme-email')
    parser.add_argument('--accept-acme-terms', action='store_true')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(HTTPSInstaller(System()).configure(args.host, args.certificate, args.key,
                         args.ca_certificate, args.acme_email, args.accept_acme_terms), sort_keys=True), flush=True)
        return 0
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r'identity_[a-z0-9_:]+', str(error)) else 'identity_https_configuration_failed'
        print(json.dumps({'error': {'code': code, 'type': type(error).__name__}}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
