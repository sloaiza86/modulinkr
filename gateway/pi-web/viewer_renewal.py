"""Renueva la hoja pública gestionada del visor y restaura la anterior si falla la comprobación HTTPS."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import time
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from cloud_client import CloudClient, CloudError
from cloud_identity import private_directory, write_atomic
from cloud_renewal import read_state, renewal_lock, save_state
import cloud_runtime
import viewer_identity as viewer


DAY = 86400
PUBLIC_MODE = 'public_acme'
VERIFY_SECONDS = 30
FINGERPRINT = re.compile('[0-9a-f]{64}')
ERROR_CODE = re.compile('[a-z][a-z0-9_]{0,95}')
RESTART = ('/usr/bin/sudo', '-n', '/usr/bin/systemctl', 'restart', 'modulinkr-web.service')
TIMER_LINK = Path('/etc/systemd/system/timers.target.wants/modulinkr-viewer-renewal.timer')
_reload_port: int | None = None


@dataclass(frozen=True)
class ManagedViewer:
    directory: Path
    certificate: Path
    key: Path
    origin: str
    port: int


def enable_live_reload(port):
    global _reload_port
    _reload_port = port


def activation_site(origin=None, directory=None):
    if _reload_port is None:
        return None
    directory = viewer.DIRECTORY if directory is None else Path(directory)
    live = directory / 'live'
    certificate, key = live / viewer.CERTIFICATE, live / viewer.PRIVATE_KEY
    trust_path = os.environ.get('MODULINKR_VIEWER_TRUST_CERT')
    if (os.environ.get('MODULINKR_WEB_CERT') != str(certificate)
            or os.environ.get('MODULINKR_WEB_KEY') != str(key)
            or trust_path and trust_path != str(live / viewer.ISSUER_ROOT)
            or directory.is_symlink() or live.is_symlink() or certificate.is_symlink() or key.is_symlink()
            or not certificate.is_file() or not key.is_file()):
        return None
    if origin is None:
        identity = os.environ.get('MODULINKR_IDENTITY_CONFIG')
        if not identity:
            return None
        with Path(identity).open('r') as source:
            origin = json.load(source)['public_origin']
    viewer._origin_host(origin)
    return ManagedViewer(directory, certificate, key, origin, _reload_port)


def renewal_at(not_before, not_after):
    return not_after - min(30 * DAY, (not_after - not_before) / 3)


def automatic_renewal_available(directory=viewer.DIRECTORY):
    if os.environ.get('MODULINKR_SETUP_PLATFORM') == 'container':
        try:
            return _reload_port is not None and configuration(directory) is not None
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return TIMER_LINK.is_symlink() and TIMER_LINK.is_file() and managed_pair(directory) is not None


def managed_pair(directory=viewer.DIRECTORY, environ=None):
    environ = os.environ if environ is None else environ
    live = Path(directory) / 'live'
    certificate, key = live / viewer.CERTIFICATE, live / viewer.PRIVATE_KEY
    if (environ.get('MODULINKR_WEB_CERT') != str(certificate) or environ.get('MODULINKR_WEB_KEY') != str(key)
            or environ.get('MODULINKR_VIEWER_TRUST_CERT') or live.is_symlink()
            or live.parent.is_symlink() or (live / viewer.ISSUER_ROOT).exists()
            or certificate.is_symlink() or key.is_symlink()):
        return None
    try:
        if viewer._read(live / 'mode').decode() == PUBLIC_MODE and certificate.is_file() and key.is_file():
            return certificate, key
    except (OSError, ValueError):
        pass
    return None


def configuration(directory=viewer.DIRECTORY, environ=None):
    environ = os.environ if environ is None else environ
    pair = managed_pair(directory, environ)
    if pair is None:
        return None
    identity = environ.get('MODULINKR_IDENTITY_CONFIG')
    if not identity:
        raise ValueError('viewer_renewal_origin_unavailable')
    with Path(identity).open('r') as source:
        origin = json.load(source)['public_origin']
    viewer._origin_host(origin)
    port = 8443 if environ.get('MODULINKR_SETUP_PLATFORM') == 'container' else int(environ.get('MODULINKR_WEB_PORT', '443'))
    if not 1 <= port <= 65535:
        raise ValueError('viewer_renewal_port_invalid')
    return ManagedViewer(Path(directory), *pair, origin, port)


def _fingerprint(pem):
    return viewer._public_chain(pem)[0].fingerprint(hashes.SHA256()).hex()


def restart_web():
    if subprocess.run(RESTART, capture_output=True, timeout=20).returncode:
        raise ValueError('viewer_renewal_restart_failed')


def _probe(site, fingerprint, trust=None):
    host = viewer._origin_host(site.origin)
    netloc = urlsplit(site.origin).netloc
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if trust is not None:
        context.load_verify_locations(cadata=trust.decode('ascii'))
    with socket.create_connection(('127.0.0.1', site.port), timeout=3) as connection:
        with context.wrap_socket(connection, server_hostname=host) as tls:
            if hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest() != fingerprint:
                return False
            tls.sendall(f'GET /login HTTP/1.1\r\nHost: {netloc}\r\nConnection: close\r\n\r\n'.encode('ascii'))
            with http.client.HTTPResponse(tls) as response:
                response.begin()
                return response.status == 200 and response.headers.get_content_type() == 'text/html'


def verify_https(site, fingerprint, seconds=VERIFY_SECONDS, *, trust=None):
    deadline = time.monotonic() + seconds
    while True:
        try:
            verified = _probe(site, fingerprint) if trust is None else _probe(site, fingerprint, trust)
            if verified:
                return True
        except (OSError, http.client.HTTPException):
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(1, remaining))


def _clear_journal(journal):
    complete = journal.with_name('.finished-' + uuid4().hex)
    journal.rename(complete)
    viewer._sync_directory(journal.parent)
    shutil.rmtree(complete, ignore_errors=True)


def _recover_locked(site, journal, restart, verify):
    if not journal.exists():
        return None
    if journal.is_symlink():
        raise ValueError('viewer_renewal_rollback_invalid')
    previous = viewer._read(journal / 'previous.pem')
    state = read_state(journal / 'trial.json')
    before, candidate = state.get('previous'), state.get('candidate')
    if (not isinstance(before, str) or not isinstance(candidate, str) or not FINGERPRINT.fullmatch(before)
            or not FINGERPRINT.fullmatch(candidate) or before == candidate or _fingerprint(previous) != before):
        raise ValueError('viewer_renewal_rollback_invalid')
    current = _fingerprint(viewer._read(site.certificate))
    if current not in (before, candidate):
        raise ValueError('viewer_renewal_rollback_conflict')
    if current == candidate:
        write_atomic(site.certificate, previous)
        viewer._sync_directory(site.certificate.parent)
        restart()
    elif not verify(site, before, 1):
        restart()
    verified = verify(site, before, VERIFY_SECONDS)
    if verified:
        _clear_journal(journal)
    return dict(state='rolled_back', fingerprint=before, https_verified=verified)


def recover(site, *, restart=restart_web, verify=verify_https):
    journal = site.directory / 'renewal' / 'trial'
    if not journal.exists():
        return {'state': 'current'}
    with renewal_lock(site.directory) as acquired:
        if not acquired:
            return {'state': 'busy'}
        return _recover_locked(site, journal, restart, verify) or {'state': 'current'}


def _candidate(directory, origin, request_id):
    if re.fullmatch('[0-9a-f]{32}', request_id) is None:
        raise ValueError('viewer_request_id_invalid')
    path = directory / 'staged' / request_id
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('viewer_staging_result_invalid')
    mode = viewer._read(path / 'mode').decode('ascii')
    if mode not in viewer.ISSUER_MODES:
        raise ValueError('viewer_issuer_mode_invalid')
    certificate = viewer._read(path / viewer.CERTIFICATE)
    key = viewer._read(path / viewer.PRIVATE_KEY, private=True)
    trust_path = path / viewer.ISSUER_ROOT
    trust = viewer._read(trust_path) if trust_path.exists() or trust_path.is_symlink() else None
    candidate = viewer.validate_material(viewer._origin_host(origin), mode, certificate, key, trust)
    return mode, candidate, key, trust


def _check_candidate_fingerprints(certificate, trust, fingerprint, trust_fingerprint):
    if _fingerprint(certificate) != fingerprint:
        raise ValueError('viewer_candidate_fingerprint_changed')
    if _fingerprint(trust or certificate) != trust_fingerprint:
        raise ValueError('viewer_issuer_root_mismatch')


def validate_candidate(directory, origin, request_id, fingerprint, trust_fingerprint):
    mode, certificate, _, trust = _candidate(directory, origin, request_id)
    _check_candidate_fingerprints(certificate, trust, fingerprint, trust_fingerprint)
    return mode, certificate, trust


def _replace_live_metadata(site, mode, trust):
    path = site.certificate.parent / viewer.ISSUER_ROOT
    if trust is None:
        path.unlink(missing_ok=True)
    else:
        write_atomic(path, trust, 0o644)
    write_atomic(site.certificate.parent / 'mode', mode, 0o600)
    viewer._sync_directory(site.certificate.parent)


def _live_trust(site):
    path = site.certificate.parent / viewer.ISSUER_ROOT
    return viewer._read(path) if path.exists() or path.is_symlink() else None


def setup_certificate_active():
    """Comprueba la conexión nueva sin interrumpir la descarga del vídeo de bienvenida."""
    try:
        site = activation_site()
        if site is None:
            return False
        expected = _fingerprint(viewer._read(site.certificate))
        return verify_https(site, expected, seconds=5, trust=_live_trust(site))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _restore_manual_locked(site, journal, verify):
    if journal.is_symlink():
        raise ValueError('viewer_renewal_rollback_invalid')
    state = read_state(journal / 'trial.json')
    previous, candidate = state.get('previous'), state.get('candidate')
    certificate = viewer._read(journal / 'previous.pem')
    if (not isinstance(previous, str) or not FINGERPRINT.fullmatch(previous)
            or not isinstance(candidate, str) or not FINGERPRINT.fullmatch(candidate)
            or _fingerprint(certificate) != previous or _fingerprint(viewer._read(site.certificate)) not in (previous, candidate)):
        raise ValueError('viewer_renewal_rollback_conflict')
    mode = viewer._read(journal / 'mode')
    root_path = journal / viewer.ISSUER_ROOT
    root = viewer._read(root_path) if root_path.exists() else None
    _replace_live_metadata(site, mode, root)
    write_atomic(site.certificate, certificate, 0o644)
    viewer._sync_directory(site.certificate.parent)
    trust = certificate if mode == b'local' else root
    verified = verify(site, previous, VERIFY_SECONDS, trust=trust)
    if verified:
        _clear_journal(journal)
    return verified


def recover_manual_activation(site, *, verify=verify_https):
    journal = site.directory / 'renewal' / 'manual-trial'
    with renewal_lock(site.directory) as acquired:
        if acquired and journal.exists():
            return _restore_manual_locked(site, journal, verify)
    return None


def activate_candidate(site, request_id, expected, fingerprint, trust_fingerprint, *, verify=verify_https):
    with renewal_lock(site.directory) as acquired:
        if not acquired:
            raise ValueError('viewer_identity_busy')
        workspace = private_directory(site.directory / 'renewal')
        journal = workspace / 'manual-trial'
        if journal.exists() or (workspace / 'trial').exists():
            raise ValueError('viewer_renewal_recovery_pending')
        previous = viewer._read(site.certificate)
        if _fingerprint(previous) != expected:
            raise ValueError('certificate_fingerprint_changed')
        mode, candidate, key, trust = _candidate(site.directory, site.origin, request_id)
        _check_candidate_fingerprints(candidate, trust, fingerprint, trust_fingerprint)
        if fingerprint == expected:
            raise ValueError('viewer_candidate_fingerprint_changed')
        if viewer._read(site.key, private=True) != key:
            raise ValueError('viewer_renewal_identity_changed')
        root = _live_trust(site)
        previous_mode = viewer._read(site.certificate.parent / 'mode')
        trial = json.dumps(dict(previous=expected, candidate=fingerprint)).encode()
        files = {'previous.pem': (previous, 0o600), 'mode': (previous_mode, 0o600),
                 'trial.json': (trial, 0o600)}
        if root is not None:
            files[viewer.ISSUER_ROOT] = (root, 0o600)
        viewer._publish(journal, files)
        try:
            write_atomic(site.certificate, candidate, 0o644)
            viewer._sync_directory(site.certificate.parent)
            if not verify(site, fingerprint, VERIFY_SECONDS, trust=trust):
                raise ValueError('viewer_renewal_https_unverified')
            _replace_live_metadata(site, mode.encode('ascii'), trust)
            _clear_journal(journal)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if not _restore_manual_locked(site, journal, verify):
                raise ValueError('viewer_renewal_recovery_pending') from error
            return False
        return True


def _issue(site, workspace, request_id, configuration, uid, client_factory):
    client = client_factory(configuration)
    try:
        if client.identity['device_uid'] != uid:
            raise CloudError('api_gateway_identity_mismatch')
        inventory = client.request('GET', 'certificates', timeout=8)
        policy = inventory.get('viewer_policy') if isinstance(inventory, dict) else None
        if (not isinstance(policy, dict) or policy.get('state') != 'available' or policy.get('mode') != PUBLIC_MODE
                or inventory.get('deployment_id') != uid):
            raise ValueError('viewer_renewal_policy_unavailable')
        _, chain, _, _ = viewer._from_vm(client, workspace, request_id, viewer._origin_host(site.origin),
                                        site.key, None, False, expected_mode=PUBLIC_MODE)
        return chain
    finally:
        client.close()


def renew(site, cloud_settings, uid, *, now=None, client_factory=CloudClient, restart=restart_web, verify=verify_https):
    with renewal_lock(site.directory) as acquired:
        if not acquired:
            return {'state': 'busy'}
        workspace = private_directory(site.directory / 'renewal')
        if (workspace / 'manual-trial').exists():
            return {'state': 'busy'}
        journal = workspace / 'trial'
        previous_trial = _recover_locked(site, journal, restart, verify)
        if previous_trial:
            return previous_trial
        old = viewer._read(site.certificate)
        old_leaf = viewer._public_chain(old)[0]
        now = datetime.now(timezone.utc) if now is None else now
        if now.timestamp() < renewal_at(old_leaf.not_valid_before_utc.timestamp(), old_leaf.not_valid_after_utc.timestamp()):
            return {'state': 'current'}
        host = viewer._origin_host(site.origin)
        original_key = viewer._read(site.key, private=True)
        old_validation_time = min(now, old_leaf.not_valid_after_utc - timedelta(seconds=1))
        viewer.validate_material(host, PUBLIC_MODE, old, original_key, now=old_validation_time)
        old_fingerprint = _fingerprint(old)
        request_file = workspace / 'request.json'
        state = read_state(request_file)
        if state.get('fingerprint') != old_fingerprint or state.get('origin') != site.origin:
            state = {'fingerprint': old_fingerprint, 'origin': site.origin, 'request_id': uuid4().hex}
            save_state(request_file, state)
        request_id = state['request_id']
        candidate = _issue(site, workspace, request_id, cloud_settings, uid, client_factory)
        candidate = viewer.validate_material(host, PUBLIC_MODE, candidate, original_key, now=now)
        leaf = viewer._public_chain(candidate)[0]
        if leaf.not_valid_after_utc <= old_leaf.not_valid_after_utc:
            raise ValueError('viewer_renewal_validity_not_extended')
        if viewer._read(site.certificate) != old or viewer._read(site.key, private=True) != original_key:
            raise ValueError('viewer_renewal_identity_changed')
        candidate_fingerprint = _fingerprint(candidate)
        trial = json.dumps(dict(previous=old_fingerprint, candidate=candidate_fingerprint)).encode()
        viewer._publish(journal, {'previous.pem': (old, 0o600), 'trial.json': (trial, 0o600)})
        try:
            write_atomic(site.certificate, candidate)
            viewer._sync_directory(site.certificate.parent)
            restart()
            if not verify(site, candidate_fingerprint, VERIFY_SECONDS):
                raise ValueError('viewer_renewal_https_unverified')
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            result = _recover_locked(site, journal, restart, verify)
            code = str(error)
            result['reason'] = code if ERROR_CODE.fullmatch(code) else 'viewer_renewal_installation_failed'
            return result
        _clear_journal(journal)
        shutil.rmtree(workspace / 'requests' / request_id, ignore_errors=True)
        return dict(state='renewed', fingerprint=candidate_fingerprint, not_after=leaf.not_valid_after_utc.timestamp())


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--recover', action='store_true')
    args = parser.parse_args(argv)
    try:
        site = configuration()
        if site is None:
            result = {'state': 'unmanaged'}
        elif args.recover:
            result = recover(site)
        elif (site.directory / 'renewal' / 'trial').exists():
            result = recover(site)
        else:
            result = renew(site, cloud_runtime.settings(), cloud_runtime.gateway_uid())
    except (ValueError, OSError, CloudError, subprocess.SubprocessError, TypeError, KeyError, x509.ExtensionNotFound) as error:
        message = error.code if isinstance(error, CloudError) else str(error)
        result = {'state': 'failed', 'reason': message if ERROR_CODE.fullmatch(message) else 'viewer_renewal_failed'}
    print(json.dumps(result))
    return int(result['state'] == 'failed' or (result['state'] == 'rolled_back'
               and (not args.recover or not result['https_verified'])))


if __name__ == '__main__':
    raise SystemExit(main())
