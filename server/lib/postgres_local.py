"""Restringe el perfil SQL gestionado por el instalador a la VM."""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile


MARKER = '# ModuLinkr: rol del visor del Pi (generado por el instalador)'
LOCAL = "listen_addresses = '127.0.0.1,::1'\n"


def replace_if_changed(path, content):
    if path.is_symlink():
        raise ValueError('postgres_config_symlink')
    original = path.read_bytes() if path.exists() else None
    if original == content:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
        try:
            target.write(content)
            target.flush()
            if original is None:
                os.fchmod(target.fileno(), 0o644)
            else:
                info = path.stat()
                os.fchown(target.fileno(), info.st_uid, info.st_gid)
                os.fchmod(target.fileno(), info.st_mode & 0o777)
                backup = path.with_name(path.name + '.modulinkr.bak')
                if not backup.exists():
                    shutil.copy2(path, backup)
            os.fsync(target.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def configure(dropin, hba, database):
    if dropin.is_symlink() or hba.is_symlink():
        raise ValueError('postgres_config_symlink')
    update_dropin = not dropin.exists()
    if dropin.exists():
        current = dropin.read_text()
        settings = [line.strip() for line in current.splitlines()
                    if line.strip() and not line.lstrip().startswith('#')]
        if len(settings) != 1 or not re.fullmatch(
                r"""listen_addresses\s*=\s*'(?:\*|localhost|127\.0\.0\.1,::1)'""", settings[0]):
            raise ValueError('postgres_custom_listener_requires_review')
        if '*' in settings[0]:
            if '# Acceso remoto del visor del Pi. Generado por el' not in current:
                raise ValueError('postgres_custom_listener_requires_review')
            update_dropin = True
    old_hba = hba.read_bytes()
    lines = old_hba.splitlines(keepends=True)
    result = []
    i = 0
    while i < len(lines):
        before = i
        if lines[i].strip() == MARKER.encode():
            for network in (b'0.0.0.0/0', b'::/0'):
                candidate = i + 1
                while candidate < len(lines) and not lines[candidate].strip():
                    candidate += 1
                if candidate < len(lines) and lines[candidate].split() == [
                        b'hostssl', database.encode(), b'modulinkr_ro', network, b'scram-sha-256']:
                    result.extend(lines[i + 1:candidate])
                    i = candidate
        if i == before:
            result.append(lines[i])
        i += 1
    if update_dropin:
        replace_if_changed(dropin, LOCAL.encode())
    replace_if_changed(hba, b''.join(result))


if __name__ == '__main__':
    configure(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
