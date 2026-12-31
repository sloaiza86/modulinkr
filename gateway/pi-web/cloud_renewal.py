"""Renovación periódica de mTLS, separada de las consultas del visor."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from cloud_client import CloudClient, CloudError, CloudSettings, IDENTITY_DIRECTORY, certificate_identity
from cloud_identity import create_request, local_uid, private_directory, validate_client_certificate, write_atomic

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pi-service'))
from certificate_root_transition import fingerprint as issuer_fingerprint, verify as verify_issuer_root_transition


@contextmanager
def renewal_lock(directory):
    descriptor = os.open(directory / 'renewal.lock', os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            try:
                yield True
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def read_state(path):
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size > 8192 or path.stat().st_mode & 0o077:
        raise ValueError('api_renewal_state_invalid')
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError('api_renewal_state_invalid')
    return value


def save_state(path, value):
    write_atomic(path, (json.dumps(value, sort_keys=True) + '\n').encode(), mode=0o600)


ANY_CERTIFICATE = object()
MAX_CERTIFICATE_BYTES = 32768


def root_for_active_certificate(directory, fingerprint, initial):
    path = directory / 'equipment-issuer-roots' / (fingerprint + '.pem')
    if path.exists() or path.is_symlink():
        private_directory(path.parent)
        if path.is_symlink() or path.stat().st_mode & 0o077:
            raise ValueError('issuer_root_transition_invalid')
        return path
    return initial


def root_for_renewal(reply, deployment, chain, active_root, candidate_root):
    value = reply.get('issuer_root')
    proof = reply.get('issuer_root_transition')
    if value is None:
        if proof is not None:
            raise ValueError('issuer_root_transition_invalid')
        return active_root
    if not isinstance(value, str) or not 0 < len(value) <= MAX_CERTIFICATE_BYTES or not value.isascii():
        raise ValueError('issuer_root_transition_invalid')
    advertised = value.encode()
    existing = active_root.read_bytes()
    if not 0 < len(existing) <= MAX_CERTIFICATE_BYTES:
        raise ValueError('issuer_root_transition_invalid')
    pinned = x509.load_pem_x509_certificates(existing)
    upcoming = x509.load_pem_x509_certificates(advertised)
    if len(upcoming) != 1 or advertised.count(b'-----BEGIN ') != 1 or advertised.count(b'-----END ') != 1:
        raise ValueError('issuer_root_transition_invalid')
    new = upcoming[0]
    if any(issuer_fingerprint(root) == issuer_fingerprint(new) for root in pinned):
        return active_root
    if not isinstance(proof, dict) or chain is None:
        raise ValueError('issuer_root_transition_invalid')
    previous = next((root for root in pinned if issuer_fingerprint(root) == proof.get('previous_root')), None)
    if previous is None:
        raise ValueError('issuer_root_transition_invalid')
    old_root = previous.public_bytes(serialization.Encoding.PEM)
    new_root = new.public_bytes(serialization.Encoding.PEM)
    verify_issuer_root_transition(proof, deployment, old_root, new_root, chain)
    write_atomic(candidate_root, new_root, mode=0o600)
    return candidate_root


def remember_issuer_root(directory, fingerprint, root, initial):
    if root == initial:
        return
    # La decisión de confianza queda ligada a la huella de la hoja que se activará.
    roots = private_directory(directory / 'equipment-issuer-roots')
    write_atomic(roots / (fingerprint + '.pem'), root.read_bytes(), mode=0o600)


def renew_identity(settings, uid, directory=IDENTITY_DIRECTORY, *, now=None, client_factory=CloudClient,
                   expected_fingerprint=ANY_CERTIFICATE, force=False):
    directory = private_directory(directory)
    if (Path(settings.key).resolve() != directory.resolve() / 'client.key' or
            Path(settings.certificate).resolve() != directory.resolve() / 'client.pem'):
        raise ValueError('api_renewal_directory_mismatch')
    with renewal_lock(directory) as acquired:
        if not acquired:
            return {'state': 'busy'}
        return _renew_locked(settings, uid, directory, time.time() if now is None else now, client_factory, expected_fingerprint, force)


def _renew_locked(settings, uid, directory, now, client_factory, expected_fingerprint, force):
    current = certificate_identity(settings)
    if current['device_uid'] != uid:
        raise CloudError('api_gateway_identity_mismatch')
    if expected_fingerprint is not ANY_CERTIFICATE and current['fingerprint'] != expected_fingerprint:
        raise CloudError('certificate_fingerprint_changed', 409)
    renewal_at = max(current['not_before'], current['not_after'] - 90 * 86400)
    if not force and now < renewal_at:
        return {'state': 'current', 'renewal_at': renewal_at, 'expires_at': current['expires_at']}
    state_path = directory / 'renewal.json'
    state = read_state(state_path)
    if state.get('fingerprint') != current['fingerprint']:
        state = {'fingerprint': current['fingerprint'], 'request_id': uuid4().hex, 'attempts': 0}
    if state.get('retry_at', 0) > now:
        return {'state': 'waiting', 'retry_at': state['retry_at']}
    candidate = directory / 'renewal-candidate.pem'
    candidate_root = directory / 'renewal-issuer-root.pem'
    initial_root = directory / 'issuer-root.pem'
    try:
        active_root = root_for_active_certificate(directory, current['fingerprint'], initial_root)
        request = create_request(directory, uid)
        # La operación se conserva antes del envío para recuperar una respuesta perdida.
        save_state(state_path, state)
        client = client_factory(settings)
        try:
            response = client.request('POST', 'identity/renewals', body={
                'request_id': state['request_id'], 'csr': Path(request['csr_file']).read_text()}, timeout=45)
        finally:
            client.close()
        if (not isinstance(response, dict) or response.get('request_id') != state['request_id'] or
                response.get('device_uid') != uid or response.get('state') != 'issued' or
                not isinstance(response.get('certificate'), str) or len(response['certificate']) > 32768):
            raise CloudError('api_renewal_response_invalid')
        write_atomic(candidate, response['certificate'].encode())
        root = root_for_renewal(response, uid, Path(settings.certificate).read_bytes(), active_root, candidate_root)
        public = validate_client_certificate(candidate, settings.key, root, uid)
        if (public['fingerprint'] == current['fingerprint'] or public['not_after'] < current['not_after']
                or not force and public['not_after'] == current['not_after']):
            raise CloudError('api_renewal_validity_not_extended')
        probe = client_factory(replace(settings, certificate=str(candidate)))
        try:
            identity = probe.request('GET', 'identity')
        finally:
            probe.close()
        if (not isinstance(identity, dict) or identity.get('fingerprint') != public['fingerprint'] or
                identity.get('device_uid') != uid or identity.get('deployment_id') != uid or
                identity.get('purpose') != 'gateway_api'):
            raise CloudError('api_renewal_activation_rejected')
        # Una sola sustitución conserva las consultas que aún usan la conexión anterior.
        remember_issuer_root(directory, public['fingerprint'], root, initial_root)
        write_atomic(Path(settings.certificate), candidate.read_bytes())
        save_state(state_path, {'fingerprint': public['fingerprint'], 'state': 'renewed', 'renewed_at': now})
        return {'state': 'renewed', 'fingerprint': public['fingerprint'], 'expires_at': public['expires_at']}
    except (CloudError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        code = error.code if isinstance(error, CloudError) else str(error)
        if not re.fullmatch('[a-z][a-z0-9_]{0,95}', code):
            code = 'api_renewal_failed'
        attempts = min(int(state.get('attempts', 0)) + 1, 16)
        state.update(attempts=attempts, retry_at=now + min(21600, 60 * 2 ** (attempts - 1)), error=code)
        if code == 'enrollment_expired':
            state['request_id'] = uuid4().hex
        save_state(state_path, state)
        return {'state': 'retry', 'code': code, 'retry_at': state['retry_at']}
    finally:
        candidate.unlink(missing_ok=True)
        candidate_root.unlink(missing_ok=True)


def _run_api_renewal(database, directory):
    try:
        settings = CloudSettings.from_environment()
        directory = Path(directory)
        settings = replace(settings,
            certificate=os.environ.get('MODULINKR_API_CERT_FILE', str(directory / 'client.pem')),
            key=os.environ.get('MODULINKR_API_KEY_FILE', str(directory / 'client.key')),
            ca_file=settings.ca_file or (str(directory / 'server-ca.pem') if (directory / 'server-ca.pem').is_file() else ''))
        result = renew_identity(settings, local_uid(database), directory)
    except (CloudError, ValueError, OSError, sqlite3.Error) as error:
        code = error.code if isinstance(error, CloudError) else str(error)
        if not re.fullmatch('[a-z][a-z0-9_]{0,95}', code):
            code = 'api_renewal_failed'
        result = {'state': 'blocked', 'code': code}
    print(json.dumps(result))
    return 1 if result['state'] in ('blocked', 'retry') else 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', default=os.environ.get('MODULINKR_DB'))
    parser.add_argument('--directory', default=str(IDENTITY_DIRECTORY))
    parser.add_argument('--with-mqtt', action='store_true')
    args = parser.parse_args(argv)
    if not args.database:
        parser.error('gateway_database_required')
    if not args.with_mqtt:
        return _run_api_renewal(args.database, args.directory)
    try:
        api_status = _run_api_renewal(args.database, args.directory)
    finally:
        from mqtt_identity import main as mqtt_renewal
        mqtt_status = mqtt_renewal(['--database', args.database])
    return int(bool(api_status or mqtt_status))


if __name__ == '__main__':
    raise SystemExit(main())
