"""Descarga, comprobación y extracción de una distribución fijada de Keycloak."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener


REPOSITORY = Path(__file__).resolve().parents[2]
MAX_EXTRACTED_BYTES = 1024 * 1024 * 1024
MAX_MEMBERS = 20000
CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Release:
    version: str
    archive: str
    url: str
    size: int
    sha256: str
    metadata_url: str

    @property
    def directory(self):
        return 'keycloak-' + self.version


def pinned_release():
    values = json.loads(Path(__file__).with_name('release.json').read_text())
    release = Release(**values)
    if not re.fullmatch(r'\d+\.\d+\.\d+', release.version):
        raise ValueError('keycloak_release_version_invalid')
    expected = 'keycloak-' + release.version + '.tar.gz'
    if release.archive != expected or release.url != (
        'https://github.com/keycloak/keycloak/releases/download/' + release.version + '/' + expected
    ):
        raise ValueError('keycloak_release_url_invalid')
    if not re.fullmatch('[0-9a-f]{64}', release.sha256) or type(release.size) is not int or release.size <= 0:
        raise ValueError('keycloak_release_digest_invalid')
    return release


def external_destination(path):
    destination = Path(path).absolute()
    resolved = destination.resolve()
    if resolved == REPOSITORY or REPOSITORY in resolved.parents:
        raise ValueError('keycloak_artifact_inside_repository')
    if destination.is_symlink():
        raise ValueError('keycloak_destination_symlink_rejected')
    return destination


def verify_archive(path, release):
    archive = Path(path)
    if archive.is_symlink() or not archive.is_file():
        raise ValueError('keycloak_archive_not_regular_file')
    if archive.stat().st_size != release.size:
        raise ValueError('keycloak_archive_size_mismatch')
    digest = hashlib.sha256()
    with archive.open('rb') as source:
        for chunk in iter(lambda: source.read(CHUNK_BYTES), b''):
            digest.update(chunk)
    if digest.hexdigest() != release.sha256:
        raise ValueError('keycloak_archive_digest_mismatch')


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if urlsplit(new_url).scheme != 'https':
            raise ValueError('keycloak_download_insecure_redirect')
        return super().redirect_request(request, response, code, message, headers, new_url)


def download_archive(path, release, progress=None):
    destination = external_destination(path)
    if destination.exists():
        verify_archive(destination, release)
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix='.keycloak-download-', dir=destination.parent)
    temporary = Path(name)
    try:
        opener = build_opener(HTTPSHandler(), SecureRedirect())
        request = Request(release.url, headers={'User-Agent': 'ModuLinkr-Keycloak-Preparation'})
        with os.fdopen(descriptor, 'wb') as output, opener.open(request, timeout=30) as response:
            total = 0
            reported = 0
            for chunk in iter(lambda: response.read(CHUNK_BYTES), b''):
                total += len(chunk)
                if total > release.size:
                    raise ValueError('keycloak_download_size_exceeded')
                output.write(chunk)
                if progress and (total - reported >= 16 * CHUNK_BYTES or total == release.size):
                    progress(total, release.size)
                    reported = total
        verify_archive(temporary, release)
        # El enlace publica el archivo completo sin reemplazar un destino concurrente.
        try:
            os.link(temporary, destination)
        except FileExistsError:
            verify_archive(destination, release)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def archive_members(archive, release):
    members, names, total = [], set(), 0
    for member in archive:
        if len(members) >= MAX_MEMBERS:
            raise ValueError('keycloak_archive_member_limit')
        name = PurePosixPath(member.name)
        if name.is_absolute() or '..' in name.parts or '\\' in member.name:
            raise ValueError('keycloak_archive_path_invalid')
        if not name.parts or name.parts[0] != release.directory or str(name) in names:
            raise ValueError('keycloak_archive_layout_invalid')
        if not (member.isdir() or member.isfile()):
            raise ValueError('keycloak_archive_special_file_rejected')
        total += member.size
        if member.size < 0 or total > MAX_EXTRACTED_BYTES:
            raise ValueError('keycloak_archive_expanded_size_exceeded')
        names.add(str(name))
        members.append(member)
    required = {release.directory + '/bin/kc.sh', release.directory + '/LICENSE.txt'}
    regular = {str(PurePosixPath(member.name)) for member in members if member.isfile()}
    if not required <= regular:
        raise ValueError('keycloak_archive_required_file_missing')
    return members


def prepare_runtime(archive_path, output_path, release):
    destination = external_destination(output_path)
    if destination.exists():
        raise ValueError('keycloak_output_already_exists')
    verify_archive(archive_path, release)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.keycloak-prepare-', dir=destination.parent))
    try:
        # La extracción utiliza una copia privada comprobada, no un archivo que
        # pueda sustituirse después de verificar la descarga original.
        snapshot = staging / '.verified-distribution.tar.gz'
        with Path(archive_path).open('rb') as source, snapshot.open('xb') as output:
            total = 0
            for chunk in iter(lambda: source.read(CHUNK_BYTES), b''):
                total += len(chunk)
                if total > release.size:
                    raise ValueError('keycloak_archive_size_mismatch')
                output.write(chunk)
        verify_archive(snapshot, release)
        with tarfile.open(snapshot, 'r:gz') as archive:
            members = archive_members(archive, release)
            for member in members:
                parts = PurePosixPath(member.name).parts[1:]
                target = staging.joinpath(*parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output, CHUNK_BYTES)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
        snapshot.unlink()
        manifest = {
            'version': release.version, 'archive_sha256': release.sha256,
            'archive_size': release.size, 'state': 'runtime_prepared',
        }
        marker = staging / 'modulinkr-release.json'
        with marker.open('x') as output:
            json.dump(manifest, output, indent=2)
            output.write('\n')
        staging.rename(destination)
        return manifest
    finally:
        if staging.exists():
            shutil.rmtree(staging)
