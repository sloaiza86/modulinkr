"""Aprovisionamiento de las dos identidades MQTT propias del Gateway."""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import time
from uuid import uuid4

from cryptography import x509

from cloud_client import CloudClient, CloudError, CloudSettings, certificate_identity
from cloud_identity import create_request, local_uid, private_directory, validate_client_certificate, write_atomic
from cloud_renewal import (ANY_CERTIFICATE, read_state, remember_issuer_root, renewal_lock, root_for_active_certificate,
                           root_for_renewal, save_state)

MQTT_DIRECTORY = Path('/etc/modulinkr/mqtt-client')
PUBLIC_TRUST_STATE = 'public-trust-transition.json'
PUBLIC_TRUST_OBSERVATION = 'public-trust-observation.json'


def tls_probe(host, port, settings):
    context = ssl.create_default_context(cafile=settings.ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(settings.certificate, settings.key)
    with socket.create_connection((host, port), timeout=8) as connection:
        with context.wrap_socket(connection, server_hostname=host) as channel:
            peer = channel.getpeercert(True)
            return hashlib.sha256(peer).hexdigest() if peer else None


def _prepared_broker_trust(api_settings, endpoint, advertised):
    directory = Path(api_settings.certificate).parent
    state = read_state(directory / PUBLIC_TRUST_STATE)
    if not state or (state.get('host'), state.get('port')) != (endpoint.get('host'), endpoint.get('port')):
        return advertised
    if Path(api_settings.ca_file) != directory / 'server-ca.pem':
        return advertised
    bundle = (directory / 'server-ca.pem').read_bytes()
    if hashlib.sha256(bundle).hexdigest() != state.get('bundle_fingerprint'):
        return advertised
    existing = x509.load_pem_x509_certificates(bundle)
    proposed = x509.load_pem_x509_certificates(advertised)
    if any(certificate not in existing for certificate in proposed):
        raise ValueError('mqtt_server_trust_invalid')
    return bundle


def ensure_identity(api_settings, uid, directory, purpose, *, now=None, client_factory=CloudClient, probe=tls_probe,
                    expected_fingerprint=ANY_CERTIFICATE, force=False):
    if purpose not in ('gateway_mqtt', 'gateway_probe_mqtt'):
        raise ValueError('mqtt_purpose_invalid')
    now = time.time() if now is None else now
    directory = private_directory(directory)
    with renewal_lock(directory) as acquired:
        if not acquired:
            return {'state': 'busy'}
        current = None
        configuration = CloudSettings(api_settings.url, str(directory / 'client.pem'), str(directory / 'client.key'))
        if Path(configuration.certificate).exists():
            current = certificate_identity(configuration, require_current=False, purpose=purpose)
            if current['device_uid'] != uid:
                raise CloudError('api_gateway_identity_mismatch')
        if expected_fingerprint is not ANY_CERTIFICATE and (current or {}).get('fingerprint') != expected_fingerprint:
            raise CloudError('certificate_fingerprint_changed', 409)
        request = create_request(directory, uid, purpose)
        client = client_factory(api_settings)
        candidate = directory / 'candidate.pem'
        candidate_root = directory / 'issuer-root-candidate.pem'
        initial_root = Path(api_settings.certificate).parent / 'issuer-root.pem'
        try:
            endpoint = client.request('GET', 'mqtt/endpoint')
            if endpoint.get('deployment_id') != (api_settings.deployment_id or uid):
                raise CloudError('api_deployment_mismatch')
            if current and not force and now < current['not_after'] - 90 * 86400:
                metadata = {**current, 'state': 'installed', 'purpose': purpose,
                            'broker': endpoint}
                save_state(directory / 'metadata.json', metadata)
                return metadata
            state_file = directory / 'issuance.json'
            state = read_state(state_file)
            fingerprint = current['fingerprint'] if current else None
            if state.get('fingerprint') != fingerprint or not state.get('request_id'):
                state = {'fingerprint': fingerprint, 'request_id': uuid4().hex}
            save_state(state_file, state)
            try:
                body = {'request_id': state['request_id'], 'csr': Path(request['csr_file']).read_text(), 'purpose': purpose}
                if current:
                    body['expected_fingerprint'] = current['fingerprint']
                result = client.request('POST', 'mqtt/enrollments', body=body, timeout=45)
            except CloudError as error:
                if error.code == 'enrollment_expired':
                    save_state(state_file, {'fingerprint': fingerprint, 'request_id': uuid4().hex})
                raise
            if result.get('device_uid') != uid or result.get('purpose') != purpose or result.get('request_id') != state['request_id']:
                raise CloudError('mqtt_issuance_response_invalid')
            if current:
                active_root = root_for_active_certificate(directory, current['fingerprint'], initial_root)
                chain = Path(configuration.certificate).read_bytes()
            else:
                api_identity = certificate_identity(api_settings)
                active_root = root_for_active_certificate(initial_root.parent, api_identity['fingerprint'], initial_root)
                chain = Path(api_settings.certificate).read_bytes()
            trusted_root = root_for_renewal(result, uid, chain, active_root, candidate_root)
            write_atomic(candidate, result['certificate'].encode())
            public = validate_client_certificate(candidate, configuration.key, trusted_root, uid, purpose)
            if current and (public['fingerprint'] == current['fingerprint'] or public['not_after'] < current['not_after']
                            or not force and public['not_after'] == current['not_after']):
                raise CloudError('api_renewal_validity_not_extended')
            broker = result['broker']
            ca = broker['server_ca'].encode()
            if not ca or len(ca) > 10240 or not x509.load_pem_x509_certificates(ca):
                raise CloudError('mqtt_server_trust_invalid')
            ca = _prepared_broker_trust(api_settings, broker, ca)
            ca_candidate = directory / 'broker-ca-candidate.pem'
            write_atomic(ca_candidate, ca)
            if broker.get('mtls_enabled'):
                probe(broker['host'], broker['port'], replace(configuration, certificate=str(candidate), ca_file=str(ca_candidate)))
            elif trusted_root == candidate_root:
                raise CloudError('mqtt_broker_identity_unverified')
            remember_issuer_root(directory, public['fingerprint'], trusted_root, initial_root)
            write_atomic(directory / 'broker-ca.pem', ca)
            write_atomic(directory / 'client.pem', candidate.read_bytes())
            metadata = {**public, 'state': 'installed', 'purpose': purpose, 'broker': broker}
            save_state(directory / 'metadata.json', metadata)
            save_state(state_file, {'fingerprint': public['fingerprint'], 'state': 'installed'})
            return metadata
        finally:
            client.close()
            candidate.unlink(missing_ok=True)
            candidate_root.unlink(missing_ok=True)
            (directory / 'broker-ca-candidate.pem').unlink(missing_ok=True)


def public_identity(directory=MQTT_DIRECTORY / 'gateway'):
    directory = Path(directory)
    try:
        metadata = read_state(directory / 'metadata.json')
        configuration = CloudSettings('https://identity.example.test', str(directory / 'client.pem'), str(directory / 'client.key'))
        public = certificate_identity(configuration, require_current=False, purpose='gateway_mqtt')
        return {**{key: public[key] for key in ('device_uid', 'fingerprint', 'expires_at')}, 'purpose': 'gateway_mqtt',
                'state': 'expired' if public['not_after'] <= time.time() else metadata.get('state', 'installed')}
    except (OSError, ValueError, CloudError):
        return {'state': 'missing'}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--database', default=os.environ.get('MODULINKR_DB'))
    parser.add_argument('--directory', default=str(MQTT_DIRECTORY))
    args = parser.parse_args(argv)
    if not args.database:
        parser.error('gateway_database_required')
    failed = False
    try:
        configuration = CloudSettings.from_environment()
        if not configuration.ca_file and (Path(configuration.certificate).parent / 'server-ca.pem').is_file():
            configuration = replace(configuration, ca_file=str(Path(configuration.certificate).parent / 'server-ca.pem'))
        uid = local_uid(args.database)
        for purpose, suffix in (('gateway_mqtt', 'gateway'), ('gateway_probe_mqtt', 'probe')):
            try:
                value = ensure_identity(configuration, uid, Path(args.directory) / suffix, purpose)
                print(json.dumps({key: value.get(key) for key in ('state', 'purpose', 'fingerprint', 'expires_at')}))
            except Exception:
                failed = True
    except Exception:
        failed = True
    if failed:
        print('ERROR: mqtt_identity_provisioning_failed', file=sys.stderr)
    return int(failed)


if __name__ == '__main__': raise SystemExit(main())
