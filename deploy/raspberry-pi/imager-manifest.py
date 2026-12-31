"""Genera un catálogo local de Raspberry Pi Imager para una imagen ModuLinkr."""

from argparse import ArgumentParser
from datetime import date
from hashlib import file_digest
import json
from pathlib import Path
from urllib.parse import urlsplit


MODELS = (
    ('Raspberry Pi 5', 'pi5-64bit', 'exclusive'),
    ('Raspberry Pi 4', 'pi4-64bit', 'inclusive'),
    ('Raspberry Pi 3', 'pi3-64bit', 'inclusive'),
    ('Raspberry Pi Zero 2 W', 'pi3-64bit', 'inclusive'),
)


def metadata(path):
    with path.open('rb') as stream:
        return path.stat().st_size, file_digest(stream, 'sha256').hexdigest()


def main():
    parser = ArgumentParser()
    parser.add_argument('image', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--download', type=Path)
    parser.add_argument('--url')
    parser.add_argument('--date', type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    download = args.download or args.image
    if not args.image.is_file() or not download.is_file() or args.image.suffix != '.img':
        parser.error('imager_image_invalid')
    if args.url:
        url = urlsplit(args.url)
        if url.scheme not in ('https', 'file') or url.username is not None or url.password is not None:
            parser.error('imager_image_url_invalid')
    size, checksum = metadata(args.image)
    download_size, download_checksum = ((size, checksum) if download.resolve() == args.image.resolve()
                                        else metadata(download))
    devices = [{'name': name, 'tags': [tag], 'matching_type': matching} for name, tag, matching in MODELS]
    data = {'imager': {'devices': devices}, 'os_list': [{
        'name': 'ModuLinkr Gateway',
        'description': 'Gateway ModuLinkr para Raspberry Pi OS de 64 bits.',
        'url': args.url or download.resolve().as_uri(),
        'init_format': 'cloudinit-rpi',
        'release_date': args.date.isoformat(),
        'extract_size': size,
        'extract_sha256': checksum,
        'image_download_size': download_size,
        'image_download_sha256': download_checksum,
        'devices': sorted({tag for _, tag, _ in MODELS}),
    }]}
    with args.output.open('x', encoding='utf-8') as destination:
        json.dump(data, destination, ensure_ascii=False, indent=2)
        destination.write('\n')


if __name__ == '__main__':
    main()
