"""Espacio adicional que necesita una actualización del Gateway en cada volumen."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

from update_catalog import UpdateError


class SpaceRequired(UpdateError):
    def __init__(self, volume, missing_bytes):
        super().__init__('update_space_insufficient')
        self.space = {'volume': volume, 'missing_bytes': missing_bytes}


def volume_at(path):
    path = Path(path)
    while not path.exists():
        if path.parent == path:
            raise UpdateError('update_space_unavailable')
        path = path.parent
    device = path.stat().st_dev
    while path != path.parent and path.parent.stat().st_dev == device:
        path = path.parent
    usage = os.statvfs(path)
    return device, str(path), usage.f_bavail * usage.f_frsize, usage.f_frsize


def require_space(*allocations):
    """Una reserva se descuenta una sola vez cuando varias rutas comparten disco."""
    volumes = {}
    names = {}
    for path, size, *counts in allocations:
        if not size:
            continue
        device, volume, free, block = volume_at(path)
        # Cada archivo se redondea por separado al bloque del volumen de destino.
        files = counts[0] if counts else 1
        size = (size + files * (block - 1)) // block * block
        previous, allocated = volumes.get(device, (free, 0))
        volumes[device] = (min(previous, free), allocated + size)
        names[device] = volume
    for device, (free, total) in volumes.items():
        if total > free:
            raise SpaceRequired(names[device], total - free)


def reading_reserve(database):
    """La capacidad ya refleja la frecuencia observada por nodo y las horas de retención."""
    database = Path(database)
    if not database.exists():
        return 0
    try:
        with closing(sqlite3.connect(database.absolute().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            db.execute('BEGIN')
            capacity, total = db.execute(
                'SELECT capacity, total FROM buffer_runtime JOIN buffer_counts USING(id) WHERE id = 1'
            ).fetchone()
            page = db.execute('PRAGMA page_size').fetchone()[0]
            pages = db.execute('PRAGMA page_count').fetchone()[0]
            reusable = db.execute('PRAGMA freelist_count').fetchone()[0]
        journal = Path(str(database) + '-wal')
        wal = journal.stat().st_size if journal.exists() else 0
    except (OSError, sqlite3.Error, TypeError) as error:
        raise UpdateError('update_space_unavailable') from error
    # Ya se han descontado del espacio libre las muestras existentes y su diario.
    # Se presupuesta solo el crecimiento y se aprovechan las páginas libres de SQLite.
    used = (pages - reusable) * page
    per_reading = (used + total - 1) // total if total else page
    growth = max(0, capacity - total) * per_reading
    return max(0, growth - reusable * page) + max(0, growth - wal)


def previous_bytes(root):
    """Solo se copian los archivos reemplazables, nunca entornos ni bases de datos."""
    from update_install import permitted_file

    total = 0
    for name in ('service', 'web'):
        source = root / name
        if not source.exists():
            source = root / ('pi-' + name)
        for folder, dirs, names in os.walk(source):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('__pycache__', 'node_modules')]
            for filename in names:
                path = Path(folder) / filename
                if permitted_file('gateway', (Path(name) / path.relative_to(source)).as_posix()) and not path.is_symlink():
                    total += path.stat().st_size
    return total


def check_native(package, root, state, database, *, download=None):
    if 'unpacked_size' not in package:
        return
    size, count = package['unpacked_size'], package['file_count']
    # El diario contiene la ruta (hasta 240 caracteres) y el estado de cada archivo.
    journal = count * (240 + len('"":false,'))
    require_space((download, package['size'] if download else 0),
                  (state, package['size'] + size + previous_bytes(root) + journal, 2 * count + 2),
                  (root, size, count), (database, reading_reserve(database)))


def check_activation(root, staging, targets, database):
    # La copia y la extracción ya están en disco. En el reemplazo atómico
    # coexisten el archivo nuevo y el anterior hasta completar cada cambio.
    growth = largest_old = 0
    for name in targets:
        old = root / name
        before = old.stat().st_size if old.is_file() else 0
        after = (staging / name).stat().st_size
        # Se conserva margen para restaurar el archivo anterior incluso si el fallo
        # se produce tras copiar los archivos que más han crecido.
        growth += max(0, after - before)
        largest_old = max(largest_old, before)
    require_space((root, growth + largest_old, len(targets) + 1), (database, reading_reserve(database)))
