"""Entrega el ensayo de confianza pública por el canal MQTT autenticado."""
from contextlib import closing
import json
import re
from sqlite_contention import gateway_connect
import time

from update_catalog import canonical


PATH = 'certificates/public-trust-transition'
FINGERPRINT = re.compile('[0-9a-f]{64}')
OPERATION = re.compile('[0-9a-f]{32}')
UID = re.compile('[0-9a-f]{12}')
COMMAND_FIELDS = ('request_id', 'deployment_id', 'candidate_fingerprint', 'next_root_fingerprint',
                  'probe_port', 'expires_at')
PUBLIC_FIELDS = (*COMMAND_FIELDS, 'old_ca', 'next_ca')


class PublicTrustDelivery:
    def __init__(self, database, deployment, request, publish):
        self.database, self.deployment, self.request, self.publish = database, deployment, request, publish
        self.plan = None
        self.acknowledged = set()
        self.cursor = 0

    def refresh(self):
        plan = self.request('GET', PATH, timeout=4)
        if not isinstance(plan, dict):
            raise ValueError('public_trust_plan_invalid')
        if plan.get('state') not in ('staging', 'verified'):
            self.plan = None
            return
        if (plan.get('deployment_id') != self.deployment
                or not isinstance(plan.get('request_id'), str) or not OPERATION.fullmatch(plan['request_id'])
                or not all(isinstance(plan.get(key), str) and FINGERPRINT.fullmatch(plan[key])
                           for key in ('candidate_fingerprint', 'next_root_fingerprint'))
                or type(plan.get('probe_port')) is not int or not 1 <= plan['probe_port'] <= 65535
                or type(plan.get('expires_at')) is not int or not time.time() < plan['expires_at'] <= 0xFFFFFFFF
                or not all(isinstance(plan.get(key), str) and 0 < len(plan[key].encode()) <= 10240
                           for key in ('old_ca', 'next_ca'))
                or not isinstance(plan.get('targets'), list) or len(plan['targets']) > 254):
            raise ValueError('public_trust_plan_invalid')
        targets = {}
        for target in plan['targets']:
            if (not isinstance(target, dict) or not isinstance(target.get('device_uid'), str)
                    or not UID.fullmatch(target['device_uid']) or type(target.get('publisher_id')) is not int
                    or not 1 <= target['publisher_id'] <= 254 or target['publisher_id'] in targets):
                raise ValueError('public_trust_plan_invalid')
            targets[target['publisher_id']] = target['device_uid']
        public = {key: plan[key] for key in PUBLIC_FIELDS}
        if len(canonical({**public, 'device_uid': '0'*12, 'kind': 'public_tls_trust'})) > 24576:
            raise ValueError('public_trust_plan_invalid')
        if self.plan is None or self.plan[0] != public or self.plan[1] != targets:
            self.acknowledged.clear()
            self.cursor = 0
        self.plan = public, targets

    def bindings(self):
        with closing(gateway_connect(self.database, timeout=2)) as connection, connection:
            gateway = connection.execute('SELECT uid,conflict FROM identity_bindings WHERE origin=255').fetchone()
            if gateway != (self.deployment, 0):
                return {}
            return dict(connection.execute('SELECT origin,uid FROM identity_bindings WHERE origin BETWEEN 1 AND 254 AND NOT conflict'))

    def deliver(self):
        if self.plan is None or self.plan[0]['expires_at'] <= time.time():
            return
        plan, targets = self.plan
        bindings = self.bindings()
        available = sorted(publisher for publisher, uid in targets.items()
                           if uid == bindings.get(publisher) and publisher not in self.acknowledged)
        for publisher in (available[self.cursor:] + available[:self.cursor])[:8]:
            command = {'kind': 'public_tls_trust', 'device_uid': targets[publisher],
                       **{field: plan[field] for field in COMMAND_FIELDS}}
            self.publish(f'modulinkr/v2/{self.deployment}/{publisher}/cmd', json.dumps(command, separators=(',', ':')))
        self.cursor = (self.cursor + 8) % len(available) if available else 0

    def handle(self, publisher, payload, *, authenticated):
        if not authenticated or self.plan is None:
            raise ValueError('public_trust_plan_unavailable')
        plan, targets = self.plan
        uid = targets.get(publisher)
        if (not uid or self.bindings().get(publisher) != uid or plan['request_id'] != payload['request_id']
                or plan['expires_at'] <= time.time()):
            raise ValueError('public_trust_binding_invalid')
        if payload['trust_state'] == 'requested' and set(payload) == {'request_id', 'trust_state'}:
            return {'kind': 'public_tls_trust', 'device_uid': uid, **plan}
        if (payload['trust_state'] != 'prepared' or set(payload) != {'request_id', 'trust_state', 'client_fingerprint',
                                                                      'candidate_fingerprint', 'next_root_fingerprint'}
                or payload['candidate_fingerprint'] != plan['candidate_fingerprint']
                or payload['next_root_fingerprint'] != plan['next_root_fingerprint']
                or not isinstance(payload['client_fingerprint'], str)
                or not FINGERPRINT.fullmatch(payload['client_fingerprint'])):
            raise ValueError('public_trust_receipt_invalid')
        body = {'request_id': plan['request_id'], 'candidate_fingerprint': plan['candidate_fingerprint'],
                'next_root_fingerprint': plan['next_root_fingerprint'], 'device_uid': uid, 'publisher_id': publisher,
                'purpose': 'supernode_mqtt', 'client_fingerprint': payload['client_fingerprint']}
        self.request('POST', PATH + '/ack', body=body, timeout=5)
        self.acknowledged.add(publisher)
        return None
