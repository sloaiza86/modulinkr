"""Publicación de datos confirmados y recepción de órdenes por el socket privado."""
from __future__ import annotations

from contextlib import ExitStack
import logging
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time

import paho.mqtt.client as mqtt

from consumer.durable_queue import Inbox
from .configuration import Settings
from .database import Database
from .external_mqtt import PREFIX, catalog, compact, decode_command, measurement, mqtt_topic, samples
from .external_mqtt_service import BRIDGE, POLICY, SOCKET, policy_files
from .external_mqtt_store import ExternalStore

LOG = logging.getLogger('modulinkr.external_mqtt')


def _busy(error):
    return getattr(error, 'sqlite_errorcode', 0) & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _commands(database):
    inbox = Inbox(database)
    try:
        return inbox.queue('external_commands', 64, logger=LOG)
    except Exception:
        inbox.close()
        raise


class Bridge:
    def __init__(self, path, password, database, *, pending=None):
        self.ready = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=BRIDGE, protocol=mqtt.MQTTv5,
                                  transport='unix', reconnect_on_failure=False, manual_ack=True)
        self.client.username_pw_set(BRIDGE, password)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = lambda *_: self.ready.clear()
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message
        if pending is None:
            self._open_inbox(database)
        else:
            self.session = secrets.token_hex(16)
            self.inbox = None
            self.pending = pending
        try:
            self.client.connect(str(path), keepalive=30)
            self.client.loop_start()
            if not self.ready.wait(2):
                raise ConnectionError('external_mqtt_unavailable')
        except Exception:
            self.close()
            raise

    def _open_inbox(self, database):
        self.session = secrets.token_hex(16)
        self.pending = _commands(database)
        self.inbox = self.pending.inbox

    def on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe([(f'{PREFIX}/+/commands/+', 1), ('+/set/+/+', 1)])

    def on_subscribe(self, client, userdata, mid, reasons, properties):
        if reasons and not any(reason.is_failure for reason in reasons):
            self.ready.set()

    def on_message(self, client, userdata, message):
        if message.retain or message.qos != 1:
            if message.qos:
                client.ack(message.mid, message.qos)
            return
        try:
            payload = decode_command(message.payload)
        except ValueError:
            LOG.warning('event=external_mqtt_request_invalid')
            client.ack(message.mid, message.qos)
            return
        try:
            if self.pending.append((self.session, message.mid, time.time(), message.topic, payload)):
                return
        except sqlite3.Error as error:
            LOG.error('event=external_mqtt_storage_failed code=%s', getattr(error, 'sqlite_errorname', 'unknown'))
        client.disconnect()

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()
        if self.inbox is not None:
            self.inbox.close()

    def publish(self, client, stream, key, payload, ttl, *, paths=None):
        if ttl <= 0:
            return
        properties = mqtt.Properties(mqtt.PacketTypes.PUBLISH)
        properties.MessageExpiryInterval = int(ttl)
        properties.ContentType = 'application/json'
        info = self.client.publish(mqtt_topic(client, stream, key, paths), compact(payload), qos=1,
                                   retain=False, properties=properties)
        info.wait_for_publish(timeout=2)
        if not info.is_published():
            raise ConnectionError('external_mqtt_publish_timeout')

    def requests(self, store, clients, points):
        allowed = {}
        for session, mid, received, address, payload in self.pending.drain(16):
            client_id = address.split('/', 1)[0]
            if address.startswith(PREFIX + '/'):
                client_id = address.split('/')[2]
            client = clients.get(client_id)
            if client and client_id not in allowed:
                allowed[client_id] = {mqtt_topic(client_id, 'commands', k, client.get('paths')): k
                                      for k in client['write_points']}
            key = allowed.get(client_id, {}).get(address)
            if key:
                now = int(time.time())
                point = points[client['deployment']].get(key)
                state = store.accept(client_id, key, payload, point, now, received=received)
                if state in ('busy', 'conflict'):
                    self.publish(client_id, 'results', key, dict(request_id=payload['request_id'],
                                 point_key=key, state='rejected', reason=state, updated_at=now), 300,
                                 paths=client.get('paths'))
            # El intermediario puede reutilizar el número de mensaje tras la reconexión.
            if session == self.session:
                self.client.ack(mid, 1)

    def results(self, store, clients):
        for row in store.results():
            client = clients.get(row['client_id'])
            if not client or row['point_key'] not in client['write_points']:
                continue
            body = {name: row[name] for name in ('request_id', 'command_id', 'point_key', 'state')}
            body['updated_at'] = row['created_at']
            self.publish(row['client_id'], 'results', row['point_key'], body,
                         row['created_at'] + 300 - int(time.time()), paths=client.get('paths'))
            store.sent(row)

    def measurements(self, store, database, revision, enabled, clients, points):
        for deployment, settings in enabled.items():
            targets = {}
            for client_id, client in clients.items():
                if client['deployment'] == deployment:
                    for key in client['read_points']:
                        if key in points[deployment]:
                            targets.setdefault(key, []).append((client_id, client['start']))
            if not targets:
                continue
            for sample in samples(database, deployment, settings['last_sample']):
                now = int(time.time())
                records = [item for key in targets
                           if (item := measurement(points[deployment][key], sample, now)) is not None]
                for item in store.reserve(revision, deployment, sample[0], records):
                    for client_id, start in targets[item['point_key']]:
                        if sample[7] >= start:
                            self.publish(client_id, 'measurements', item['point_key'], item,
                                         item['expires_at'] - int(time.time()), paths=clients[client_id].get('paths'))


def run(settings, health):
    with ExitStack() as stack:
        _run(settings, health, stack)


def _run(settings, health, stack):
    store = pending = None
    waiting_since = None
    database = Database(settings)
    generation = POLICY / 'generation'
    applied = bridge = password = None
    while True:
        try:
            if store is None:
                store = ExternalStore(Path(settings.registry_path).with_name('external-mqtt.sqlite'))
            revision, enabled, clients = store.policy()
            if applied != revision:
                if bridge:
                    bridge.close()
                    bridge = None
                if enabled:
                    password = policy_files(clients)
                else:
                    generation.unlink(missing_ok=True)
                    for name in ('passwd', 'acl'):
                        (POLICY / name).unlink(missing_ok=True)
                applied = revision
            if enabled:
                generation.touch(exist_ok=True)
                try:
                    if bridge and not bridge.ready.is_set():
                        bridge.close()
                        bridge = None
                    if not bridge and SOCKET.is_socket():
                        # El acuse local pendiente sobrevive a los cambios de sesión MQTT.
                        if pending is None:
                            pending = _commands(store.path)
                            stack.callback(pending.inbox.close)
                        bridge = Bridge(SOCKET, password, store.path, pending=pending)
                    if bridge:
                        points = {deployment: catalog(database, deployment) for deployment in enabled
                                  if any(c['deployment'] == deployment for c in clients.values())}
                        bridge.requests(store, clients, points)
                        bridge.results(store, clients)
                        bridge.measurements(store, database, revision, enabled, clients, points)
                except Exception as error:
                    if _busy(error):
                        raise
                    if bridge:
                        bridge.close()
                        bridge = None
                    LOG.warning('event=external_mqtt_cycle_failed type=%s', type(error).__name__)
            connected = bool(bridge and bridge.ready.is_set())
            store.heartbeat(applied, connected)
        except sqlite3.Error as error:
            if not _busy(error):
                raise
            if waiting_since is None:
                waiting_since = time.monotonic()
                LOG.warning('event=sqlite.busy phase=external_mqtt sqlite_errorcode=%d retry=true',
                            error.sqlite_errorcode)
            time.sleep(0.5)
            continue
        if waiting_since is not None:
            LOG.info('event=sqlite.resumed phase=external_mqtt duration_ms=%d',
                     (time.monotonic() - waiting_since) * 1000)
            waiting_since = None
        health.write_text(compact(dict(enabled=bool(enabled), connected=connected, checked_at=int(time.time()))))
        time.sleep(0.5 if enabled else 1)


if __name__ == '__main__':
    run(Settings.from_environment(), Path(sys.argv[1]))
