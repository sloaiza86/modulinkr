"""Estado compartido de la renovación manual entre el visor y el Gateway."""
from contextlib import closing
import re
from sqlite_contention import gateway_connect
import time


PREFIX = 'supernode_mqtt:'
WAITING = 'supernode_renewal_waiting_for_device'
CONNECTING = 'supernode_renewal_waiting_for_connection'
FINGERPRINT = re.compile('[0-9a-f]{64}')


def pending(connection, deployment, after):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='certificate_operations'").fetchone():
        return []
    return connection.execute('''SELECT o.request_id,b.origin,b.uid,o.expected_fingerprint
        FROM certificate_operations o
        JOIN identity_bindings b ON o.certificate_id=? || b.uid AND NOT b.conflict
        WHERE o.action='renew' AND ((o.state='waiting' AND o.reason=?) OR
            (o.state='installing' AND o.reason=?)) AND b.origin BETWEEN 1 AND 254
            AND EXISTS (SELECT 1 FROM identity_bindings WHERE origin=255 AND uid=? AND NOT conflict)
        ORDER BY o.request_id <= ?, o.request_id LIMIT 8''', (PREFIX, WAITING, CONNECTING, deployment, after)).fetchall()


def operation(connection, identifier, uid):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='certificate_operations'").fetchone():
        return None
    row = connection.execute('''SELECT certificate_id,action,state,expected_fingerprint,candidate_fingerprint,reason
        FROM certificate_operations WHERE request_id=?''', (identifier,)).fetchone()
    if row is None:
        return None
    certificate, action, state, expected, candidate, reason = row
    if certificate != PREFIX + uid or action != 'renew':
        raise ValueError('supernode_renewal_binding_invalid')
    if (state, reason) not in (('waiting', WAITING), ('installing', CONNECTING)) or not FINGERPRINT.fullmatch(expected or ''):
        raise ValueError('supernode_renewal_not_pending')
    return expected, candidate


def issued(database, identifier, uid, expected, candidate, issuer, expiry):
    with closing(gateway_connect(database, timeout=2)) as connection, connection:
        count = connection.execute('''UPDATE certificate_operations SET state='installing',reason=?,updated_at=?,
            candidate_fingerprint=?,candidate_issuer=?,candidate_not_after=? WHERE request_id=? AND certificate_id=? AND action='renew'
            AND expected_fingerprint=? AND ((state='waiting' AND reason=?) OR
                (state='installing' AND reason=? AND candidate_fingerprint=?))''',
            (CONNECTING, time.time(), candidate, issuer, expiry, identifier, PREFIX + uid, expected,
             WAITING, CONNECTING, candidate)).rowcount
    if count != 1:
        raise ValueError('supernode_renewal_candidate_changed')


def confirm(database, identifier, uid, expected, candidate, installed):
    if installed == expected:
        return
    state, reason = ('completed', None) if installed == candidate else ('failed', 'certificate_fingerprint_changed')
    with closing(gateway_connect(database, timeout=2)) as connection, connection:
        connection.execute('''UPDATE certificate_operations SET state=?,reason=?,updated_at=?
            WHERE request_id=? AND certificate_id=? AND action='renew' AND expected_fingerprint=?
            AND candidate_fingerprint IS ? AND ((state='waiting' AND reason=?) OR
                (state='installing' AND reason=?))''',
            (state, reason, time.time(), identifier, PREFIX + uid, expected, candidate, WAITING, CONNECTING))
