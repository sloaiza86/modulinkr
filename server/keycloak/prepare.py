"""Prepara la distribución de Keycloak sin instalar ni activar servicios."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tarfile
from urllib.error import URLError

from .artifacts import download_archive, pinned_release, prepare_runtime, verify_archive


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('release', 'download', 'verify', 'prepare'))
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    release = pinned_release()
    if args.action != 'release' and args.archive is None:
        parser.error('archive_required')
    if args.action == 'prepare' and args.output is None:
        parser.error('output_required')
    try:
        result = {'version': release.version, 'sha256': release.sha256, 'size': release.size}
        if args.action == 'release':
            result.update(url=release.url, metadata_url=release.metadata_url)
        elif args.action == 'download':
            result['archive'] = str(download_archive(args.archive, release))
        elif args.action == 'verify':
            verify_archive(args.archive, release)
            result['verified'] = True
        else:
            result.update(prepare_runtime(args.archive, args.output, release))
            result['directory'] = str(args.output.absolute())
        print(json.dumps(result, sort_keys=True))
        return 0
    except (ValueError, OSError, URLError, tarfile.TarError) as error:
        # Los errores de red pueden contener direcciones de descarga firmadas.
        code = str(error) if isinstance(error, ValueError) else 'keycloak_preparation_failed'
        print(json.dumps({'error': {'code': code, 'type': type(error).__name__}}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
