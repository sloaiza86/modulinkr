"""Consulta las publicaciones públicas de ModuLinkr y verifica el catálogo firmado."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import json
import logging
from pathlib import Path
from threading import Lock
import time
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
import httpx

from update_catalog import (CATALOG_LIMIT, CATALOG_NAME, DIGEST, REPOSITORY, TAG, UpdateError, canonical,
                            download_verified, matched, package_matches, require_newer_catalog,
                            stored_catalog_reference, verify_catalog, write_bytes)
from .update_routes import UPDATE_CACHE

LOG = logging.getLogger('modulinkr.update_distribution')
GITHUB_API = 'https://api.github.com'
REPO_PATH = f'/repos/{REPOSITORY}'
RELEASE_HOSTS = {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
CHECK_INTERVAL = 300
API_HOURLY_LIMIT = 50
RELEASES_LIMIT = 8 * 1024 * 1024


def bounded_bytes(chunks, limit, error):
    raw = bytearray()
    for chunk in chunks:
        if len(raw) + len(chunk) > limit:
            raise UpdateError(error)
        raw.extend(chunk)
    return raw


class GitHubReleases:
    def __init__(self, http=None):
        self.http = http or httpx.Client(trust_env=False, follow_redirects=False,
                                         timeout=httpx.Timeout(30, connect=5))
        self.requests = deque()
        self.retry_at = 0

    def defer(self, response):
        headers = response.headers
        limited = response.status_code in (403, 429) or headers.get('X-RateLimit-Remaining') == '0'
        delay = 60
        retry = headers.get('Retry-After', '')
        reset = headers.get('X-RateLimit-Reset', '')
        if retry.isdecimal() and len(retry) <= 10:
            delay = max(delay, int(retry))
        if limited and reset.isdecimal() and len(reset) <= 10:
            delay = max(delay, int(reset) - time.time())
        self.retry_at = time.monotonic() + min(delay, 3600)

    @contextmanager
    def api(self, path, *, binary=False):
        # El catálogo y las descargas comparten la cuota y el bloqueo de Distribution.
        now = time.monotonic()
        while self.requests and self.requests[0] <= now - 3600:
            self.requests.popleft()
        if now < self.retry_at or len(self.requests) >= API_HOURLY_LIMIT:
            raise UpdateError('update_github_unavailable')
        self.requests.append(now)
        accept = 'application/octet-stream' if binary else 'application/vnd.github+json'
        try:
            with self.http.stream('GET', GITHUB_API + path, headers={'Accept': accept},
                                  follow_redirects=False) as response:
                if response.status_code != 200 and not (binary and response.status_code == 302):
                    self.defer(response)
                    raise UpdateError('update_github_unavailable')
                if response.headers.get('X-RateLimit-Remaining') == '0':
                    self.defer(response)
                yield response
        except httpx.HTTPError:
            self.retry_at = max(self.retry_at, time.monotonic() + 60)
            raise UpdateError('update_github_unavailable') from None

    def json(self, path):
        with self.api(path) as response:
            raw = bounded_bytes(response.iter_bytes(), RELEASES_LIMIT, 'update_github_response_invalid')
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            raise UpdateError('update_github_response_invalid') from None

    @contextmanager
    def asset(self, identifier):
        if type(identifier) is not int or identifier <= 0:
            raise UpdateError('update_github_asset_invalid')
        with self.api(f'{REPO_PATH}/releases/assets/{identifier}', binary=True) as response:
            if response.status_code == 200:
                yield response.iter_bytes()
                return
            url = response.headers.get('Location', '')
            try:
                target = urlsplit(url)
            except ValueError:
                raise UpdateError('update_github_asset_redirect_invalid') from None
            if (target.scheme != 'https' or target.hostname not in RELEASE_HOSTS
                    or target.netloc != target.hostname or target.fragment):
                raise UpdateError('update_github_asset_redirect_invalid')
        with self.http.stream('GET', url, follow_redirects=False) as response:
            if response.status_code != 200:
                raise UpdateError('update_github_asset_unavailable')
            yield response.iter_bytes()


def release_asset(release, name, size=None):
    if (not isinstance(release, dict) or not isinstance(release.get('tag_name'), str)
            or type(release.get('draft')) is not bool or type(release.get('prerelease')) is not bool
            or not isinstance(release.get('assets'), list)
            or any(not isinstance(entry, dict) for entry in release['assets'])):
        raise UpdateError('update_github_response_invalid')
    if release['draft'] or release['prerelease'] or not matched(TAG, release['tag_name']):
        return None
    return next((entry for entry in release['assets'] if entry.get('name') == name
                 and entry.get('state') == 'uploaded' and (size is None or size == entry.get('size'))), None)


class Distribution:
    def __init__(self, github, directory=UPDATE_CACHE):
        self.github = github
        self.directory = directory
        self.catalog_path = directory / CATALOG_NAME
        self.lock = Lock()
        self.checked_at = 0
        self.refresh_at = 0

    def installed_version(self):
        try:
            return (Path('/opt/modulinkr/update-versions/server').read_text().strip() or None)
        except OSError:
            return None

    def catalog(self):
        if not self.catalog_path.exists():
            return None
        with self.catalog_path.open('rb') as stream:
            return verify_catalog(stream.read(CATALOG_LIMIT + 1))

    def check(self):
        with self.lock:
            if time.monotonic() < self.refresh_at:
                return self.catalog(), self.checked_at
            candidate = self.refresh()
            self.checked_at = int(time.time())
            self.refresh_at = time.monotonic() + CHECK_INTERVAL
            return candidate, self.checked_at

    def refresh(self):
        previous = stored_catalog_reference(self.catalog_path)
        for page in (1, 2):
            releases = self.github.json(f'{REPO_PATH}/releases?per_page=50&page={page}')
            if not isinstance(releases, list) or len(releases) > 50:
                raise UpdateError('update_github_response_invalid')
            for release in releases:
                if entry := release_asset(release, CATALOG_NAME):
                    return self.accept(release['tag_name'], entry, previous)
            if len(releases) < 50:
                break
        if previous:
            raise UpdateError('update_catalog_unavailable')
        return None

    def accept(self, tag, asset, previous):
        if 'size' in asset and (type(asset['size']) is not int or not 0 < asset['size'] <= CATALOG_LIMIT):
            raise UpdateError('update_catalog_invalid')
        with self.github.asset(asset.get('id')) as chunks:
            raw = bounded_bytes(chunks, CATALOG_LIMIT, 'update_catalog_invalid')
        candidate = verify_catalog(raw)
        if candidate.data['tag'] != tag:
            raise UpdateError('update_catalog_tag_invalid')
        require_newer_catalog(candidate, previous)
        if previous is None or candidate.digest != previous.digest:
            write_bytes(self.catalog_path, candidate.raw, 0o640)
        return candidate

    def package(self, name, digest):
        with self.lock:
            current = self.catalog()
            package = current.data['packages'].get(name) if current else None
            if not package or package['sha256'] != digest:
                raise UpdateError('update_package_changed')
            path = self.directory / digest
            if not package_matches(path, package):
                release = self.github.json(f"{REPO_PATH}/releases/tags/{package['tag']}")
                asset = release_asset(release, package['asset'], package['size'])
                if not asset or release['tag_name'] != package['tag']:
                    raise UpdateError('update_package_unavailable')
                last_progress = 0.0

                def report_progress(received, size):
                    nonlocal last_progress
                    now = time.monotonic()
                    if received == size or now - last_progress >= 0.25:
                        value = {'sha256': digest, 'received': received, 'size': size, 'updated_at': time.time()}
                        write_bytes(self.directory / 'server-download-progress.json', canonical(value), 0o640)
                        last_progress = now

                with self.github.asset(asset.get('id')) as chunks:
                    download_verified(chunks, package, path, 0o640, progress=report_progress if name == 'server' else None)
            return path


def create_app():
    distribution = Distribution(GitHubReleases())
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get('/catalog')
    def catalog():
        try:
            verified, checked_at = distribution.check()
            return {'checked_at': checked_at, 'catalog': json.loads(verified.raw) if verified else None,
                    'server_version': distribution.installed_version()}
        except (UpdateError, OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as error:
            LOG.warning('event=updates.catalog_unavailable type=%s', type(error).__name__)
            raise HTTPException(503, 'update_catalog_unavailable') from None

    @app.get('/packages/{name}/{digest}')
    def fetch_package(name: str, digest: str):
        if not matched(DIGEST, digest):
            raise HTTPException(404, 'update_package_unavailable')
        try:
            distribution.package(name, digest)
            return {'sha256': digest}
        except (UpdateError, OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as error:
            LOG.warning('event=updates.package_unavailable type=%s', type(error).__name__)
            raise HTTPException(503, 'update_package_unavailable') from None

    return app
