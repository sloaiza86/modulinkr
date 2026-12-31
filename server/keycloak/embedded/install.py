"""Instala la representación de formularios con respaldo de configuración y proveedor."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import tempfile
import time
from ..activate import request

from .build import build
from ..installation import CONFIG_DIR, RUNTIME_DIR, SERVICE_USER
from ..realm import LocalIdentity


SETTING = 'spi-login--provider'


def configuration_with_provider(text):
    lines = text.splitlines()
    matches = [line for line in lines if line.strip().startswith(SETTING + '=')]
    if matches and matches != [SETTING + '=modulinkr-embedded']:
        raise ValueError('identity_other_login_provider_configured')
    if not matches:
        lines.append(SETTING + '=modulinkr-embedded')
    email_setting = 'spi-email-template--provider=modulinkr-embedded'
    other = [line for line in lines if line.strip().startswith('spi-email-template--provider=')]
    if other and other != [email_setting]:
        raise ValueError('identity_other_email_provider_configured')
    if not other:
        lines.append(email_setting)
    return '\n'.join(lines) + '\n'


def install():
    identity = LocalIdentity()
    system, installer = identity.system, identity.installer
    system.run(['apt-get', 'install', '-y', 'openjdk-21-jdk-headless'], visible=True)
    executable = system.run(['readlink', '-f', '/usr/bin/javac']).stdout.strip()
    java_home = Path(executable).parent.parent
    runtime = system.path(RUNTIME_DIR / 'current').resolve(strict=True)
    release = 'keycloak-' + installer.release.version
    with tempfile.TemporaryDirectory(prefix='modulinkr-embedded-build-') as temporary:
        stage = Path(temporary) / release
        stage.mkdir()
        (stage / 'lib').symlink_to(runtime / 'lib', target_is_directory=True)
        jar = build(java_home, stage, Path(temporary) / 'output')
        digest = hashlib.sha256(jar.read_bytes()).hexdigest()
        config = installer.read_file(CONFIG_DIR / 'keycloak.conf')
        updated = configuration_with_provider(config)
        target = runtime / 'providers/modulinkr-embedded.jar'
        if target.is_symlink():
            raise ValueError('identity_provider_symlink_rejected')
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest and config == updated:
            return {'provider': 'modulinkr-embedded', 'state': 'unchanged', 'sha256': digest}
        backup = Path('/var/backups/modulinkr-keycloak') / ('embedded-' + digest[:16])
        installer.directory(backup, 0o700)
        installer.write_file(backup / 'keycloak.conf', config)
        if target.exists():
            installer.write_file(backup / 'previous-provider.sha256', hashlib.sha256(target.read_bytes()).hexdigest() + '\n')
            shutil.copyfile(target, backup / 'modulinkr-embedded.jar')
            (backup / 'modulinkr-embedded.jar').chmod(0o600)
        else:
            installer.write_file(backup / 'previous-provider.absent', 'true\n')
        was_active = system.run(['systemctl', 'is-active', '--quiet', 'modulinkr-keycloak.service'], check=False).returncode == 0
        system.run(['systemctl', 'stop', 'modulinkr-keycloak.service'])
        try:
            shutil.copyfile(jar, target)
            os.chmod(target, 0o644)
            gid = pwd.getpwnam(SERVICE_USER).pw_gid
            installer.write_file(CONFIG_DIR / 'keycloak.conf', updated, 0o640, replace=True, gid=gid)
            system.run([str(runtime / 'bin/kc.sh'), '--config-file=' + str(CONFIG_DIR / 'keycloak.conf'),
                        'build', '--db=postgres', '--health-enabled=true'],
                       environment={'JAVA_HOME': str(java_home), 'JAVA_OPTS_KC_HEAP': '-Xms64m -Xmx256m'}, visible=True)
            if was_active:
                system.run(['systemctl', 'start', 'modulinkr-keycloak.service'])
                deadline = time.monotonic() + 180
                ready = False
                while time.monotonic() < deadline:
                    try:
                        ready = request('http://127.0.0.1:' + str(identity.metadata['management_port']), '/health/ready').get('status') == 'UP'
                    except (OSError, ValueError):
                        pass
                    if ready:
                        break
                    time.sleep(1)
                if not ready:
                    raise ValueError('identity_provider_readiness_failed')
            return {'provider': 'modulinkr-embedded', 'state': 'installed', 'sha256': digest, 'backup': str(backup)}
        except Exception:
            installer.write_file(CONFIG_DIR / 'keycloak.conf', config, 0o640, replace=True, gid=pwd.getpwnam(SERVICE_USER).pw_gid)
            if (backup / 'modulinkr-embedded.jar').exists():
                shutil.copyfile(backup / 'modulinkr-embedded.jar', target)
                target.chmod(0o644)
            else:
                target.unlink(missing_ok=True)
            system.run([str(runtime / 'bin/kc.sh'), '--config-file=' + str(CONFIG_DIR / 'keycloak.conf'),
                        'build', '--db=postgres', '--health-enabled=true'],
                       environment={'JAVA_HOME': str(java_home), 'JAVA_OPTS_KC_HEAP': '-Xms64m -Xmx256m'}, visible=True, check=False)
            if was_active:
                system.run(['systemctl', 'start', 'modulinkr-keycloak.service'], check=False)
            raise


if __name__ == '__main__':
    argparse.ArgumentParser().parse_args()
    try:
        print(json.dumps(install(), sort_keys=True))
    except (OSError, ValueError):
        raise SystemExit('identity_embedded_installation_failed') from None
