"""Comprueba la configuración privada antes de sustituir el acceso del visor."""
from pathlib import Path
import shlex
import sys

from identity_session import IdentitySettings


def verify_environment(content):
    filename = None
    for line in content.splitlines():
        if line.startswith('MODULINKR_IDENTITY_CONFIG='):
            if filename is not None:
                raise ValueError('identity_configuration_ambiguous')
            values = shlex.split(line.partition('=')[2])
            if len(values) != 1 or not Path(values[0]).is_absolute():
                raise ValueError('identity_configuration_required')
            filename = values[0]
    if filename is None:
        raise ValueError('identity_configuration_required')
    return IdentitySettings.load(filename)


if __name__ == '__main__':
    try:
        verify_environment(sys.stdin.read())
        print('identity_configuration_verified')
    except (OSError, ValueError, TypeError):
        raise SystemExit('identity_configuration_preflight_failed') from None
