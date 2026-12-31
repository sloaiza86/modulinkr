"""ACL de Mosquitto y sincronización local de revocaciones firmadas por step-ca."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization

from .configuration import Settings
from .consumer_authority import authority as consumer_authority, crl as sign_consumer_crl, issuer_directory
from .equipment_authority import managed_issuers, policy_lock, private_key
from .issuer import StepIssuer
from .identities import valid_uid
from .node_mqtt_probe import probe_topic


def policy_snapshot(registry_path, now=None, *, include_probes=False):
    now = time.time() if now is None else now
    with closing(sqlite3.connect(Path(registry_path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        bindings = conn.execute('''SELECT DISTINCT b.*,a.node_id AS prepared_publisher_id
            FROM mqtt_bindings b JOIN certificates c ON c.device_uid=b.device_uid
                AND c.purpose=b.purpose AND c.deployment_id=b.deployment_id
            LEFT JOIN mqtt_address_assignments a ON b.purpose='supernode_mqtt'
                AND a.deployment_id=b.deployment_id AND a.device_uid=b.device_uid
                AND a.previous_origin=b.publisher_id AND a.state='prepared' AND a.expires_at>?
            WHERE c.revoked_at IS NULL AND c.expires_at>? ORDER BY b.deployment_id,b.purpose,b.device_uid''',
            (now, now)).fetchall()
        delegations = conn.execute('SELECT * FROM mqtt_delegations ORDER BY deployment_id,supernode_uid,owner_id').fetchall()
        revoked = conn.execute('SELECT serial,fingerprint,device_uid,purpose FROM certificates '
            'WHERE revoked_at IS NOT NULL AND expires_at>? ORDER BY fingerprint', (now,)).fetchall()
        probe_tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND "
                                    "name IN ('node_mqtt_probes','node_replacement_tickets')").fetchone()[0] == 2
        expiry_filter = ('''AND NOT EXISTS(SELECT 1 FROM node_mqtt_probes p
            WHERE p.fingerprint=certificates.fingerprint AND p.activated_at IS NULL)''' if probe_tables else '')
        expired = conn.execute("SELECT fingerprint FROM certificates WHERE purpose LIKE '%_mqtt' AND expires_at<=? "
                               + expiry_filter + " ORDER BY fingerprint", (now,)).fetchall()
        probes = []
        if include_probes and probe_tables:
            probes = conn.execute('''SELECT p.request_id,p.deployment_id,p.device_uid,t.gateway_uid
                FROM node_mqtt_probes p JOIN node_replacement_tickets t USING(deployment_id,operation_id)
                JOIN certificates c ON c.fingerprint=p.fingerprint
                JOIN mqtt_bindings b ON b.device_uid=t.previous_uid AND b.deployment_id=p.deployment_id
                    AND b.publisher_id=t.node_id AND b.purpose='supernode_mqtt'
                WHERE p.activated_at IS NULL AND t.state='prepared' AND t.issued_at=p.permit_issued_at
                    AND p.expires_at>? AND t.expires_at>? AND c.revoked_at IS NULL AND c.expires_at>?
                    AND c.device_uid=p.device_uid AND c.deployment_id=p.deployment_id AND c.purpose='supernode_mqtt'
                    AND NOT EXISTS(SELECT 1 FROM mqtt_bindings active
                        WHERE active.device_uid=p.device_uid AND active.purpose='supernode_mqtt')
                    AND t.gateway_uid=COALESCE((SELECT device_uid FROM gateway_replacements
                        WHERE deployment_id=p.deployment_id AND state='activated' ORDER BY rowid DESC LIMIT 1),p.deployment_id)
                ORDER BY p.deployment_id,p.request_id''', (now, now, now)).fetchall()
    rules = [dict(row) for row in bindings], [dict(row) for row in delegations], [dict(row) for row in revoked], [row['fingerprint'] for row in expired]
    return (*rules, [dict(row) for row in probes]) if include_probes else rules


def retained_sources(registry_path):
    with closing(sqlite3.connect(Path(registry_path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn, conn:
        return [{'username': row[0], 'deployment_id': row[1]} for row in
            conn.execute('SELECT username,deployment_id FROM mqtt_retained_sources ORDER BY username')]


def render_acl(bindings, delegations, blocked=(), retained=(), *, probes=()):
    output = ['# Permisos derivados del registro de identidades de la VM.']
    blocked = set(blocked)
    validated_probes = []
    for probe in probes:
        deployment, candidate, gateway, request_id = (probe[k] for k in ('deployment_id','device_uid','gateway_uid','request_id'))
        if (not all(valid_uid(value) for value in (deployment, candidate, gateway)) or
                not isinstance(request_id, str) or re.fullmatch('[0-9a-f]{32}', request_id) is None):
            raise ValueError('mqtt_policy_probe_invalid')
        validated_probes.append((deployment, candidate, gateway, probe_topic(deployment, request_id)))
    for binding in bindings:
        uid, purpose, deployment, publisher = (binding[key] for key in ('device_uid', 'purpose', 'deployment_id', 'publisher_id'))
        if (not valid_uid(uid) or not valid_uid(deployment) or
                purpose not in ('gateway_mqtt', 'gateway_probe_mqtt', 'consumer_mqtt', 'supernode_mqtt') or
                type(publisher) is not int or not 0 <= publisher <= 255):
            raise ValueError('mqtt_policy_identity_invalid')
        output.extend(['', 'user ' + purpose.replace('_', '-') + '-' + uid])
        if (uid, purpose) in blocked:
            continue
        base = f'modulinkr/v2/{deployment}'
        if purpose == 'gateway_mqtt':
            for probe_deployment, _, probe_gateway, topic in validated_probes:
                if probe_deployment == deployment and probe_gateway == uid:
                    output.append(f'topic read {topic}')
            for suffix in ('+/telemetry', '+/cmd/response', '+/register/#', '+/identity/request', '+/custody/request',
                           '255/assignment-receipt/+', '255/replacement-catalog-receipt/+'):
                output.append(f'topic read {base}/{suffix}')
            for suffix in ('255/telemetry', '255/metrics', '255/assignment/+', '255/replacement-catalog/+',
                           '+/register/#', '+/health', '+/cmd', '+/identity/response/#', '+/custody/response'):
                output.append(f'topic write {base}/{suffix}')
        elif purpose == 'consumer_mqtt':
            for suffix in ('+/telemetry', '+/register/#', '+/health', '255/metrics', '255/assignment/+',
                           '255/replacement-catalog/+'):
                output.append(f'topic read {base}/{suffix}')
            for suffix in ('+/telemetry/receipt', '255/assignment-receipt/+', '255/replacement-catalog-receipt/+'):
                output.append(f'topic write {base}/{suffix}')
        elif purpose == 'supernode_mqtt':
            for suffix in ('telemetry', 'health', 'register/+/+', 'cmd/response', 'identity/request', 'custody/request'):
                output.append(f'topic write {base}/{publisher}/{suffix}')
            for suffix in ('cmd', 'identity/response/#', 'custody/response', 'telemetry/receipt'):
                output.append(f'topic read {base}/{publisher}/{suffix}')
            candidate = binding.get('prepared_publisher_id')
            if candidate is not None:
                if type(candidate) is not int or not 1 <= candidate <= 254 or candidate == publisher:
                    raise ValueError('mqtt_policy_assignment_invalid')
                for suffix in ('telemetry', 'register/+/+'):
                    output.append(f'topic write {base}/{candidate}/{suffix}')
                output.append(f'topic read {base}/{candidate}/telemetry/receipt')
            for owner in delegations:
                if owner['deployment_id'] == deployment and owner['supernode_uid'] == uid:
                    if not valid_uid(owner['owner_uid']) or type(owner['owner_id']) is not int or not 1 <= owner['owner_id'] <= 254:
                        raise ValueError('mqtt_policy_delegation_invalid')
                    output.append(f'topic write {base}/{owner["owner_id"]}/register/+/+')
    for _, candidate, _, topic in validated_probes:
        if (candidate, 'supernode_mqtt') not in blocked:
            output.extend(['', 'user supernode-mqtt-' + candidate, f'topic write {topic}'])
    for source in retained:
        username, deployment = source['username'], source['deployment_id']
        if (not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', username) or
                not valid_uid(deployment) or any(username.startswith(role + '-') for role in
                    ('gateway-api','gateway-mqtt','gateway-probe-mqtt','consumer-mqtt','supernode-mqtt'))):
            raise ValueError('mqtt_retained_source_invalid')
        # El servidor no emite certificados con estos nombres. Solo se conserva la entrega retenida.
        output.extend(['', 'user ' + username, f'topic write modulinkr/v2/{deployment}/+/register/#'])
    return '\n'.join(output) + '\n'


def revocation_digest(revoked):
    return hashlib.sha256('\n'.join(sorted(revoked)).encode('ascii')).hexdigest()


def policy_applied(settings, *, confirmed_revocations=False, since=None):
    try:
        path = Path(settings.mqtt_policy_status_file)
        if path.is_symlink() or path.stat().st_size > 4096:
            return False
        status = json.loads(path.read_text())
        if not isinstance(status, dict) or status.get('applied') is not True:
            return False
        if confirmed_revocations and status.get('pending_revocations') != 0:
            return False
        if since is not None and (type(status.get('observed_at')) not in (float, int)
                                  or status['observed_at'] < since):
            return False
        bindings, delegations, revoked, _, probes = policy_snapshot(settings.registry_path, include_probes=True)
        if confirmed_revocations and status.get('revocation_digest') != revocation_digest(
                entry['fingerprint'] for entry in revoked):
            return False
        expected = hashlib.sha256(render_acl(bindings, delegations,
            retained=retained_sources(settings.registry_path), probes=probes).encode()).hexdigest()
        return status.get('digest') == expected
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return False


def atomic_public(path, content, mode=0o640, group=None):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('mqtt_policy_symlink_rejected')
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            os.fchmod(output.fileno(), mode)
            if group is not None:
                os.fchown(output.fileno(), -1, group)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


@contextmanager
def consumer_issuer_lock(settings):
    directory = issuer_directory(settings).parent
    descriptor = os.open(directory / 'consumer-issuer.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def consumer_rotation_pending(settings):
    return issuer_directory(settings).parent / 'consumer-issuer-rotation.json'


def verify_crl(content, intermediate, now=None):
    now = time.time() if now is None else now
    try:
        crl = x509.load_pem_x509_crl(content) if content.startswith(b'-----BEGIN') else x509.load_der_x509_crl(content)
        issuer = x509.load_pem_x509_certificate(Path(intermediate).read_bytes())
        if (crl.issuer != issuer.subject or not crl.is_signature_valid(issuer.public_key()) or
                crl.next_update_utc is None or not crl.last_update_utc.timestamp() <= now + 60 < crl.next_update_utc.timestamp()):
            raise ValueError()
        return crl
    except (ValueError, TypeError):
        raise ValueError('mqtt_crl_invalid') from None


def consumer_revocations(settings):
    with closing(sqlite3.connect(Path(settings.registry_path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn, conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT serial,fingerprint,certificate,revoked_at FROM certificates "
            "WHERE purpose='consumer_mqtt' AND revoked_at IS NOT NULL AND expires_at>?", (time.time(),)).fetchall()


def issued_by(pem, issuer):
    try:
        x509.load_pem_x509_certificate(pem.encode()).verify_directly_issued_by(issuer)
    except (ValueError, InvalidSignature):
        return False
    return True


def renew_consumer_crl(settings, path, group, device_issuer):
    with consumer_issuer_lock(settings):
        revoked = consumer_revocations(settings)
        local = [entry for entry in revoked if not issued_by(entry['certificate'], device_issuer)]
        fingerprints = {entry['fingerprint'] for entry in local}
        # La recuperación de la rotación conserva las dos listas hasta completar la transacción.
        if consumer_rotation_pending(settings).exists():
            return fingerprints, False
        issuer, key = consumer_authority(settings, private=True)
        if issuer is None:
            return fingerprints, False
        accepted = [entry for entry in local if issued_by(entry['certificate'], issuer)]
        changed = publish_consumer_crl(path, group, issuer, key, accepted)
        return fingerprints, changed


def publish_consumer_crl(path, group, issuer, key, accepted):
    if path.is_file():
        existing = x509.load_pem_x509_crl(path.read_bytes())
        if (existing.issuer == issuer.subject and existing.is_signature_valid(issuer.public_key())
                and existing.next_update_utc > datetime.now(UTC) + timedelta(hours=12)
                and {record.serial_number for record in existing} == {int(entry['serial']) for entry in accepted}):
            return False
    atomic_public(path, sign_consumer_crl(issuer, key, accepted), group=group)
    return True


def synchronize(settings, acl_path, crl_path, intermediate, state_path, *, apply=None, group=None,
                status_path=None, consumer_crl_path=None):
    lock = policy_lock(settings) if Path(settings.ca_root).parent.is_dir() else nullcontext()
    with lock:
        return synchronize_locked(settings, acl_path, crl_path, intermediate, state_path,
            apply=apply, group=group, status_path=status_path, consumer_crl_path=consumer_crl_path)


def equipment_revocations(settings):
    issuers = managed_issuers(settings)
    if not issuers:
        return set(), b''
    with closing(sqlite3.connect(Path(settings.registry_path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as conn, conn:
        conn.row_factory = sqlite3.Row
        revoked = conn.execute("SELECT serial,fingerprint,certificate,revoked_at FROM certificates "
            "WHERE purpose!='consumer_mqtt' AND revoked_at IS NOT NULL AND expires_at>?", (time.time(),)).fetchall()
    fingerprints, lists = set(), []
    for issuer, directory in issuers.values():
        entries = [entry for entry in revoked if issued_by(entry['certificate'], issuer)]
        fingerprints.update(entry['fingerprint'] for entry in entries)
        path = directory / 'clients.crl.pem'
        publish_consumer_crl(path, None, issuer, private_key(directory, issuer), entries)
        lists.append(path.read_bytes())
    return fingerprints, b''.join(lists)


def synchronize_locked(settings, acl_path, crl_path, intermediate, state_path, *, apply, group,
                       status_path, consumer_crl_path):
    bindings, delegations, revoked, expired, probes = policy_snapshot(settings.registry_path, include_probes=True)
    consumer_revoked, consumer_crl_changed = (
        renew_consumer_crl(settings, Path(consumer_crl_path), group,
                           x509.load_pem_x509_certificate(Path(intermediate).read_bytes()))
        if consumer_crl_path else (set(), False))
    handled, additional_crls = equipment_revocations(settings)
    device_revoked = [entry for entry in revoked if entry['fingerprint'] not in consumer_revoked | handled]
    previous = json.loads(Path(state_path).read_text()) if Path(state_path).exists() else {}
    pending, crl = set(), None
    issuer = StepIssuer(settings)
    try:
        with httpx.Client(trust_env=False, timeout=10) as client:
            response = client.get('http://127.0.0.1:9001/1.0/crl')
            response.raise_for_status()
            crl = verify_crl(response.content, intermediate)
            serials = {str(item.serial_number) for item in crl}
            for entry in device_revoked:
                if entry['serial'] not in serials:
                    try:
                        issuer.revoke(entry['serial'])
                    except Exception:
                        pending.add((entry['device_uid'], entry['purpose']))
            response = client.get('http://127.0.0.1:9001/1.0/crl')
            response.raise_for_status()
            crl = verify_crl(response.content, intermediate)
            serials = {str(item.serial_number) for item in crl}
            pending = {(entry['device_uid'], entry['purpose']) for entry in device_revoked if entry['serial'] not in serials}
    except (OSError, ValueError, httpx.HTTPError):
        pending = {(entry['device_uid'], entry['purpose']) for entry in device_revoked}
    finally:
        issuer.close()
    acl = render_acl(bindings, delegations, blocked=pending,
                     retained=retained_sources(settings.registry_path), probes=probes).encode()
    revoked_fingerprints = sorted(entry['fingerprint'] for entry in revoked)
    digest = hashlib.sha256(acl).hexdigest()
    changed = not Path(acl_path).is_file() or Path(acl_path).read_bytes() != acl
    if changed:
        atomic_public(acl_path, acl, group=group)
    if crl is None:
        if not Path(crl_path).is_file():
            raise ValueError('mqtt_initial_crl_unavailable')
        crl = x509.load_pem_x509_crl(Path(crl_path).read_bytes())
    content = crl.public_bytes(serialization.Encoding.PEM) + additional_crls
    crl_changed = not Path(crl_path).is_file() or Path(crl_path).read_bytes() != content
    if crl_changed:
        atomic_public(crl_path, content, group=group)
    crl_digest = hashlib.sha256(Path(crl_path).read_bytes()).hexdigest()
    restart = not previous.get('applied') or bool(set(revoked_fingerprints) - set(previous.get('revoked', []))) or bool(set(expired) - set(previous.get('expired', [])))
    if apply and (changed or restart or consumer_crl_changed or previous.get('digest') != digest
                  or previous.get('crl_digest') != crl_digest):
        # El reinicio de revocación elimina conexiones y cachés de sesiones TLS anteriores.
        apply('restart' if restart or crl_changed or consumer_crl_changed else 'reload')
    state = {'digest': digest, 'crl_digest': crl_digest, 'revoked': revoked_fingerprints,
             'expired': expired, 'pending_revocations': len(pending), 'applied': apply is not None}
    atomic_public(state_path, (json.dumps(state) + '\n').encode(), mode=0o600)
    if status_path:
        public_status = {key: state[key] for key in ('digest', 'applied', 'pending_revocations')}
        public_status['observed_at'] = time.time()
        public_status['revocation_digest'] = revocation_digest(revoked_fingerprints)
        atomic_public(status_path, (json.dumps(public_status) + '\n').encode(), mode=0o644)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--acl', default='/etc/mosquitto/modulinkr.acl')
    parser.add_argument('--crl', default='/etc/mosquitto/certs/clients.crl.pem')
    parser.add_argument('--intermediate', default='/var/lib/modulinkr-pki/certs/intermediate_ca.crt')
    parser.add_argument('--state', default='/var/lib/modulinkr-mqtt-policy/state.json')
    arguments = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error('root_required')
    import grp
    group = grp.getgrnam('mosquitto').gr_gid
    Path(arguments.state).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    def apply(action):
        subprocess.run(['systemctl', action, 'mosquitto.service'], check=True, timeout=30, capture_output=True)
    try:
        settings = Settings.from_environment()
        consumer_crl = Path(arguments.crl).parent / 'consumer.crl.pem'
        print(json.dumps(synchronize(settings, arguments.acl, arguments.crl,
            arguments.intermediate, arguments.state,
            apply=apply if Path('/etc/modulinkr/mqtt-mtls.enabled').is_file() else None,
            group=group, status_path=settings.mqtt_policy_status_file,
            consumer_crl_path=consumer_crl if consumer_crl.is_file() else None)))
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error):
        parser.exit(1, 'ERROR: mqtt_policy_apply_failed\n')


if __name__ == '__main__': main()
