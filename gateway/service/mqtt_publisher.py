#!/usr/bin/env python3
"""Publica catálogos, muestras y salud con identidad física del despliegue.

Los topics utilizan modulinkr/v2/<deployment_id>/<publicador>. Se confirma
el buffer solo después del PUBACK y se observa la entrega celular sin
republicar las muestras recibidas del broker.
"""

from __future__ import annotations

from sqlite_contention import transaction
import hashlib
import identity
import json
import logging
import os
import re
import ssl
import sqlite3
import time
from enum import Enum
from pathlib import Path

import paho.mqtt.client as mqtt
import node_replacement_mqtt
import protocol
from setup_state import runtime_write_access

LOG = logging.getLogger("modulinkr.mqtt")

SCHEMA_VERSION   = "4.0"
SERVICE_VERSION  = "0.1.0"     # versión del servicio del Pi (debug.fw_version)
GATEWAY_ID       = 255         # publisher del gateway (0xFF, frame-format §1.5)
# El gateway se suscribe a la telemetría de TODOS los publishers para ver el
# camino NB-IoT (failover): un publisher distinto de 255 es un supernodo
# publicando por celular (db-schema §2, source por el publisher del topic).


class PublicationOutcome(Enum):
    QUEUED = 'queued'
    NOT_SENT = 'not_sent'
    UNKNOWN = 'unknown'


class MqttPublisher:
    def __init__(self, buf):
        self._assignment_attempts = {}
        self._replacement_catalog_attempts = {}
        self._catalog_expiry_check = 0.0
        self.buf = buf
        row=buf.conn.execute('SELECT uid FROM identity_bindings WHERE origin=255').fetchone()
        self.gateway_uid = row[0] if row else identity.host_uid(buf.conn)
        self.deployment = self.gateway_uid
        self.topic_prefix=f'modulinkr/v2/{self.deployment}'
        self.client_id=f'ml-gateway-{self.deployment}' 
        self.authentication = os.environ.get('MODULINKR_MQTT_AUTHENTICATION', 'client_certificate')
        self._identity_service = None
        self._credential_signature = None
        self._credential_checked = 0
        self._loaded_trust_fingerprint = None
        self._catalog_recovery_tls = None
        self._has_started = False

        self.host       = os.environ.get("MODULINKR_MQTT_HOST", "")
        self.port       = int(os.environ.get("MODULINKR_MQTT_PORT", "8883"))
        self.user       = os.environ.get("MODULINKR_MQTT_USER", "")
        self.password   = os.environ.get("MODULINKR_MQTT_PASS", "")
        self.tls        = os.environ.get("MODULINKR_MQTT_TLS", "1") == "1"
        self.cafile     = os.environ.get("MODULINKR_MQTT_CAFILE", "")
        self.certfile   = os.environ.get("MODULINKR_MQTT_CERTFILE", "/etc/modulinkr/mqtt-client/gateway/client.pem")
        self.keyfile    = os.environ.get("MODULINKR_MQTT_KEYFILE", "/etc/modulinkr/mqtt-client/gateway/client.key")
        self.tls_insec  = os.environ.get("MODULINKR_MQTT_TLS_INSECURE", "0") == "1"
        self.drain_max  = int(os.environ.get("MODULINKR_MQTT_DRAIN_MAX", "50"))
        self.pub_timeout = float(os.environ.get("MODULINKR_MQTT_PUB_TIMEOUT", "5.0"))
        self.debug_env  = os.environ.get("MODULINKR_MQTT_DEBUG", "1") == "1"

        # Sin host no hay cloud: el servicio sigue operando (recibe LoRa,
        # ACK, beacon) y las muestras se acumulan en el buffer local.
        self.enabled   = bool(self.host)
        self.client: mqtt.Client | None = None
        self.connected = False

        # Contadores de diagnóstico (se vuelcan en el STATS del servicio).
        self.n_pub_tel = 0   # muestras de telemetría publicadas (con PUBACK)
        self.n_pub_cat = 0   # catálogos republicados (con PUBACK)
        self.n_pub_hlt = 0   # tramas de salud publicadas (con PUBACK)
        self.batch_id  = 0   # mensajes de telemetría enviados en esta sesión
        self._publishing = {}

        self._open_queues()

    def _open_queues(self):
        # El hilo de Paho guarda antes del acuse. El bucle principal confirma cada
        # entrega después de aplicar el cambio a la base del Gateway.
        def queue(name, limit):
            return self.buf.inbox.queue(f'{name}:{self.deployment}', limit, logger=LOG)

        self._catalog_q = queue('catalog', 2000)
        self._assignment_receipts = queue('assignment_receipts', 128)
        self._replacement_catalog_receipts = queue('replacement_receipts', 128)
        self._replacement_fragments = queue('replacement_fragments', 128)
        self._nbiot_q = queue('nbiot', 2000)
        self._command_q = queue('command', 128)

    # ----- Conexión -----

    def start(self) -> None:
        """Abre la conexión al broker en segundo plano. No bloquea: paho
        gestiona la conexión y las reconexiones en su hilo de red."""
        self._has_started = True
        self._credential_signature = None
        self._loaded_trust_fingerprint = None
        self._catalog_recovery_tls = None
        # Los informes se asocian al despliegue incluso sin enlace MQTT.
        try:
            from mqtt_identity_service import MqttIdentityService, api_configuration
            from cloud_client import CloudError
        except ImportError:
            LOG.error('event=mqtt.dependencies_unavailable fallback=local_buffer')
            return
        try:
            deployment = api_configuration().deployment_id or self.gateway_uid
        except CloudError:
            deployment = self.gateway_uid
        if deployment != self.deployment:
            if self._identity_service is not None:
                self._identity_service.close()
                self._identity_service = None
            self.deployment = deployment
            self._open_queues()
            self.topic_prefix = f'modulinkr/v2/{deployment}'
            self.client_id = f'ml-gateway-{deployment}'
        try:
            signature = self._credentials()
        except (OSError, ValueError) as error:
            LOG.error('event=mqtt.identity_unavailable type=%s', type(error).__name__)
            return
        mtls_enabled, connection = signature[:2]
        if connection is not None:
            self.host, self.port = connection
            self.enabled = True
        if not self.enabled:
            LOG.warning("event=mqtt.disabled reason=missing_host fallback=local_buffer")
            return
        if self._identity_service is None:
            database = self.buf.conn.execute('PRAGMA database_list').fetchone()[2]
            if database and Path(database).is_file():
                self._identity_service = MqttIdentityService(
                    database, self.deployment, self._identity_reply,
                    authenticated=lambda: self.connected and self.authentication == 'client_certificate',
                    gateway_uid=self.gateway_uid)
                self._identity_service.start()
        mqtt_fingerprint = None
        try:
            if mtls_enabled:
                self.authentication = 'client_certificate'
            if not self.tls or self.tls_insec or self.authentication not in ('password', 'client_certificate'):
                raise ValueError('mqtt_secure_configuration_required')
            if self.authentication == 'client_certificate':
                from cloud_client import CloudSettings, certificate_identity
                public = certificate_identity(CloudSettings('https://identity.example.test', self.certfile, self.keyfile), purpose='gateway_mqtt')
                if public['device_uid'] != self.gateway_uid: raise ValueError('mqtt_gateway_identity_mismatch')
                mqtt_fingerprint = public['fingerprint']
                if not self.cafile: self.cafile = str(Path(self.certfile).parent / 'broker-ca.pem')
            trust = Path(self.cafile) if self.cafile else None
            managed = Path('/etc/modulinkr/mqtt-client/gateway/broker-ca.pem')
            if self.authentication == 'client_certificate' and trust == managed:
                with trust.open('rb') as stream:
                    bundle = stream.read(10241)
                if len(bundle) > 10240:
                    raise ValueError('mqtt_server_trust_invalid')
                context = ssl.create_default_context(cadata=bundle.decode('ascii'))
                self._loaded_trust_fingerprint = hashlib.sha256(bundle).hexdigest()
            else:
                context = ssl.create_default_context(cafile=self.cafile or None)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            if self.authentication == 'client_certificate': context.load_cert_chain(self.certfile, self.keyfile)
        except (OSError, ValueError, CloudError) as error:
            LOG.error('event=mqtt.identity_unavailable type=%s', type(error).__name__)
            return

        # El instalador del Gateway permite conservar Paho 1.6 en el entorno existente.
        versions = getattr(mqtt, 'CallbackAPIVersion', None)
        options = dict(callback_api_version=versions.VERSION2, manual_ack=True) if versions else {}
        client = mqtt.Client(client_id=self.client_id, protocol=mqtt.MQTTv311, **options)

        client.on_connect    = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message    = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=60)

        try:
            if self.authentication == 'password' and self.user:
                client.username_pw_set(self.user, self.password)
            client.tls_set_context(context)
            client.connect_async(self.host, self.port, keepalive=60)
            # La promoción sustituye varios archivos. Solo se usa la generación leída antes de cargar TLS.
            if signature != self._credentials():
                return
            self.client = client
            if mqtt_fingerprint:
                self._catalog_recovery_tls = (client, mqtt_fingerprint, self.host, self.port)
            status = client.loop_start()
            if isinstance(status, int) and status != mqtt.MQTT_ERR_SUCCESS:
                raise OSError('mqtt_network_loop_failed')
        except (OSError, ValueError, RuntimeError) as error:
            self.client = None
            self.connected = False
            self._catalog_recovery_tls = None
            LOG.error('event=mqtt.connection_start_failed host=%s port=%d type=%s',
                      self.host, self.port, type(error).__name__)
            return
        self._credential_signature = signature
        LOG.info("event=mqtt.connecting host=%s port=%d transport=%s", self.host, self.port,
                 "tcp" if not self.tls else
                 ("tls-insecure" if self.tls_insec else "tls"))

    def stop(self, close_identity=True, *, disconnect_first=False) -> None:
        if self.client is not None:
            if not disconnect_first:
                self.client.loop_stop()
            try:
                self.client.disconnect()
            except Exception:                        # noqa: BLE001
                pass
            if disconnect_first:
                self.client.loop_stop()
        self.client = None
        self.connected = False
        self._catalog_recovery_tls = None
        if close_identity and self._identity_service is not None:
            self._identity_service.close()
            self._identity_service = None

    def _mtls_enabled(self):
        from pathlib import Path
        try:
            value = json.loads((Path(self.certfile).parent / 'metadata.json').read_text())
            return value.get('broker', {}).get('mtls_enabled') is True
        except (OSError, ValueError, AttributeError):
            return False

    def _credentials(self):
        mtls_enabled = self._mtls_enabled()
        values = [mtls_enabled, self._connection()]
        cafile = self.cafile
        if not cafile and (mtls_enabled or self.authentication == 'client_certificate'):
            cafile = str(Path(self.certfile).parent / 'broker-ca.pem')
        for name in (self.certfile, self.keyfile, cafile):
            if not name: values.append(None); continue
            try:
                value = Path(name).stat()
                values.append((value.st_ino, value.st_size, value.st_mtime_ns, value.st_mode, Path(name).is_symlink()))
            except OSError:
                values.append(None)
        return tuple(values)

    def _connection(self):
        from pathlib import Path
        from mqtt_identity_service import selected_broker
        active = selected_broker()
        if active:
            return active
        path = Path(os.environ.get('MODULINKR_MQTT_CONNECTION_FILE', '/etc/modulinkr/mqtt-client/connection.json'))
        if not path.exists(): return None
        if path.is_symlink() or path.stat().st_size > 1024: raise ValueError('mqtt_configuration_invalid')
        value = json.loads(path.read_text())
        if (not isinstance(value, dict) or set(value) != {'host', 'port'} or
                not isinstance(value['host'], str) or type(value['port']) is not int or not 1 <= value['port'] <= 65535 or
                not re.fullmatch('[A-Za-z0-9.:-]{1,253}', value['host'])):
            raise ValueError('mqtt_configuration_invalid')
        return value['host'], value['port']

    def _reload_credentials(self, *, restoring=False):
        if not self._has_started: return
        if time.monotonic() - self._credential_checked < 5: return
        self._credential_checked = time.monotonic()
        try:
            if not self.enabled:
                if self._connection() is not None:
                    self.start()
                return
            signature = self._credentials()
        except (OSError, ValueError):
            return
        if signature != self._credential_signature and (restoring or not self._publishing):
            # Paho puede esperar un PUBACK pendiente al detener su hilo antes de desconectar.
            self.stop(close_identity=False, disconnect_first=restoring)
            self.start()

    def _identity_reply(self, topic, payload):
        if self.client is None or not self.connected:
            from cloud_client import CloudError
            raise CloudError('mqtt_not_connected')
        result = self.client.publish(topic, payload, qos=1, retain=False)
        result.wait_for_publish(timeout=5)
        if not result.is_published():
            from cloud_client import CloudError
            raise CloudError('mqtt_publish_unconfirmed')

    def _record_trust_observation(self, client):
        if not self._loaded_trust_fingerprint:
            return
        from cloud_client import IDENTITY_DIRECTORY
        from cloud_renewal import read_state, save_state
        from mqtt_identity import PUBLIC_TRUST_OBSERVATION, PUBLIC_TRUST_STATE
        try:
            planned = read_state(IDENTITY_DIRECTORY / PUBLIC_TRUST_STATE)
            if (planned.get('bundle_fingerprint') != self._loaded_trust_fingerprint
                    or (planned.get('host'), planned.get('port')) != (self.host, self.port)):
                return
            peer = client.socket().getpeercert(binary_form=True)
            if peer:
                save_state(Path(self.cafile).parent / PUBLIC_TRUST_OBSERVATION,
                           dict(request_id=planned.get('request_id'), host=self.host, port=self.port,
                                bundle_fingerprint=self._loaded_trust_fingerprint, peer_fingerprint=hashlib.sha256(peer).hexdigest(), observed_at=time.time()))
        except (OSError, ValueError, AttributeError):
            LOG.warning('event=mqtt.trust_observation_failed')

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if reason_code == 0:
            self.connected = True
            self._record_trust_observation(client)
            LOG.info("event=mqtt.connected")
            # Suscripción a la telemetría de todos los publishers (camino
            # NB-IoT/failover). Se resuscribe en cada reconexión.
            try:
                client.subscribe(f"{self.topic_prefix}/+/telemetry", qos=1)
                client.subscribe(f"{self.topic_prefix}/+/cmd/response", qos=1)
                client.subscribe(f"{self.topic_prefix}/+/register/#",qos=1)
                client.subscribe(f"{self.topic_prefix}/+/identity/request", qos=1)
                client.subscribe(f"{self.topic_prefix}/+/custody/request", qos=1)
                if self.authentication == 'client_certificate':
                    client.subscribe(f'{self.topic_prefix}/255/assignment-receipt/+', qos=1)
                    client.subscribe(f'{self.topic_prefix}/255/replacement-catalog-receipt/+', qos=1)
                    client.subscribe(f'{self.topic_prefix}/replacement-probe/+', qos=1)
            except Exception as e:                    # noqa: BLE001
                LOG.warning("event=mqtt.subscribe_failed type=%s retry=next_connection", type(e).__name__)
        else:
            self.connected = False
            LOG.error("event=mqtt.connection_rejected rc=%s", getattr(reason_code, 'value', reason_code))

    def _on_disconnect(self, client, userdata, flags, reason_code=None, properties=None) -> None:
        self.connected = False
        # En Paho 1.6 el tercer argumento contiene directamente el resultado.
        rc = flags if reason_code is None else reason_code.value
        if rc != 0:
            LOG.warning("event=mqtt.disconnected rc=%s retry=true", rc)

    def _on_message(self, client, userdata, msg) -> None:
        try:
            stored = self._receive(msg)
        except sqlite3.Error as error:
            LOG.error('event=mqtt.storage_failed code=%s', getattr(error, 'sqlite_errorname', 'unknown'))
            stored = False
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            LOG.warning('event=mqtt.message_rejected type=%s', type(error).__name__)
            stored = None
        if client is not None and getattr(msg, 'qos', 0) == 1:
            if stored is False:
                LOG.warning('event=mqtt.receipt_withheld reason=storage_unavailable')
                if not hasattr(client, 'ack'):
                    # Paho 1.6 envía el acuse al volver del callback. Se cierra la
                    # conexión y el bucle principal crea otra en el siguiente sondeo.
                    self._credential_signature = None
                    client.disconnect()
            elif hasattr(client, 'ack'):
                client.ack(msg.mid, 1)

    def _receive(self, msg):
        if self._identity_service is not None and self._identity_service.submit(msg.topic, msg.payload, bool(msg.retain)):
            return
        parts=msg.topic.split('/')
        if len(parts)<5 or '/'.join(parts[:3])!=self.topic_prefix: return
        if parts[3] == 'replacement-probe':
            if self.authentication == 'client_certificate':
                fragment = node_replacement_mqtt.parse_message(msg.topic, msg.payload, msg.qos, msg.retain,
                                                               self.deployment)
                if fragment is not None:
                    return self._replacement_fragments.append((*fragment[:-1], fragment[-1].hex()))
            return
        publisher = int(parts[3])
        if publisher == GATEWAY_ID and len(parts) == 6 and parts[4] == 'replacement-catalog-receipt':
            if self.authentication == 'client_certificate' and msg.qos == 1 and not msg.retain and len(msg.payload) <= 256:
                payload = json.loads(msg.payload)
                if (isinstance(payload, dict) and set(payload) == {
                        'schema_version', 'deployment_id', 'operation_id', 'digest'}
                        and payload['schema_version'] == SCHEMA_VERSION
                        and payload['deployment_id'] == self.deployment
                        and payload['operation_id'] == parts[5] and identity.OPERATION_ID.fullmatch(parts[5])
                        and isinstance(payload['digest'], str) and identity.CONFIG_HASH.fullmatch(payload['digest'])):
                    return self._replacement_catalog_receipts.append((self.deployment, parts[5], payload['digest']))
            return
        if publisher == GATEWAY_ID and len(parts) == 6 and parts[4] == 'assignment-receipt':
            if self.authentication == 'client_certificate' and msg.qos == 1 and not msg.retain and len(msg.payload) <= 256:
                payload = json.loads(msg.payload)
                uid, operation = payload.get('device_uid'), payload.get('operation_id')
                boot, tag = payload.get('boot_id'), payload.get('catalog_tag')
                if (payload.get('schema_version') == '4.0' and identity.valid_uid(uid) and uid == parts[5] and
                        isinstance(operation, str) and identity.OPERATION_ID.fullmatch(operation) and
                        type(boot) is int and 0 < boot <= 0xFFFFFFFF and isinstance(tag, str) and identity.TAG.fullmatch(tag)):
                    return self._assignment_receipts.append((operation, uid, boot, tag))
            return
        if not 1 <= publisher <= 254 or msg.retain:
            return  # Una publicación retenida no confirma actividad actual.
        errors = 'strict' if parts[4] == 'register' else 'ignore'
        payload = json.loads(msg.payload.decode('utf-8', errors=errors))
        if payload.get("deployment_id")!=self.deployment or payload.get("schema_version")!="4.0": return
        if msg.topic == f"{self.topic_prefix}/{publisher}/cmd/response":
            if type(payload.get('origin')) is int:
                return self._command_q.append((publisher, payload))
            return
        if parts[4]=='register':
            node_id = payload.get('node_id')
            index = payload.get('frag_idx')
            if (len(parts) == 7 and parts[3] == str(publisher) and
                    type(node_id) is int and node_id == publisher and
                    identity.TAG.fullmatch(parts[5]) and parts[5] == payload.get('catalog_tag') and
                    type(index) is int and parts[6] == str(index)):
                return self._catalog_q.append(payload)
            return
        if msg.topic != f"{self.topic_prefix}/{publisher}/telemetry":
            return
        samples = []
        for s in payload.get("samples") or []:
            origin, ts, v = s.get("origin"), s.get("ts"), s.get("v")
            seq = s.get("seq")
            if (type(origin) is not int or not 1 <= origin <= 254 or type(ts) is not int
                    or not 0 < ts <= 0xFFFFFFFF or type(seq) is not int or not 0 <= seq <= 65535 or v is None):
                continue
            st = s.get("st")
            samples.append(
                (origin, ts, json.dumps(dict(v=v,st=st,seq=seq,device_uid=s.get("device_uid"),boot_id=s.get("boot_id"),catalog_tag=s.get("catalog_tag"))), seq, s.get("path"), s.get("path_at"),s,payload.get("publisher_uid"),payload.get("publisher_boot")))
        if samples:
            return self._nbiot_q.append((publisher, samples, time.time()))

    def _drain_received_catalogs(self) -> None:
        monotonic_now = time.monotonic()
        if not self._catalog_q and monotonic_now < self._catalog_expiry_check:
            return
        conn = self.buf.conn
        received = time.time()
        with transaction(conn):
            identity.expire_catalog_fragments(conn, received)
        self._catalog_expiry_check = monotonic_now + 60
        for payload in self._catalog_q.drain():
            scope = identity.catalog_scope(payload)
            with transaction(conn):
                try:
                    if scope is None:
                        raise ValueError('invalid_catalog_identity')
                    origin, uid, boot, tag = scope
                    if identity.inactive_device(conn, uid):
                        continue
                    blob = identity.assemble_catalog(conn, scope, payload, received)
                    if blob is None:
                        continue
                    catalog = protocol.parse_catalog(blob)
                    if 'error' in catalog:
                        raise ValueError(catalog['error'])
                    if catalog.get('catalog_node') != origin:
                        raise ValueError('catalog_origin_mismatch')
                    if self.buf.catalog_registration_state(*scope) == 'conflicting':
                        raise ValueError('catalog_session_conflict')
                except ValueError as exc:
                    identity.reject_catalog(conn, payload, scope, str(exc))
                    continue
                catalog.update(device_uid=uid, boot_id=boot, catalog_tag=tag)
                if identity.pending_address_change(conn, origin) is not None:
                    if identity.record_candidate_catalog(conn, origin, uid, boot, tag, catalog, confirm_usb=True):
                        identity.clear_catalog_fragments(conn, scope)
                    else:
                        identity.reject_catalog(conn, payload, scope, 'unexpected_address_catalog')
                    continue
                if not identity.observe(conn, origin, uid, boot) or identity.blocked(conn, origin):
                    identity.reject_catalog(conn, payload, scope, 'catalog_identity_conflict')
                    continue
                identity.clear_catalog_fragments(conn, scope)
                self.buf.catalog_upsert(origin, catalog)

    def drain_nbiot(self) -> None:
        """Vuelca la cola del camino NB-IoT al buffer (hilo principal). Marca
        la actividad del supernodo (mqtt_seen) y el último dato de cada origin
        (nbiot_last). Barato: se llama cada vuelta del bucle del servicio."""
        with runtime_write_access() as allowed:
            if not allowed:
                return
            if self._catalog_recovery_ready():
                self.poll_publications()
            for fragment in self._replacement_fragments.drain():
                with transaction(self.buf.conn):
                    node_replacement_mqtt.save_fragment(self.buf.conn, (*fragment[:-1], bytes.fromhex(fragment[-1])), int(time.time()))
            for operation, uid, boot, tag in self._assignment_receipts.drain():
                with transaction(self.buf.conn):
                    self.buf.conn.execute('''UPDATE identity_address_assignments SET published=1
                        WHERE operation_id=? AND uid=? AND candidate_boot=? AND candidate_tag=?
                          AND state='confirmed' AND mqtt_pending=0''', (operation, uid, boot, tag))
                self._assignment_attempts.pop(operation, None)
            for deployment, operation, digest in self._replacement_catalog_receipts.drain():
                if deployment == self.deployment:
                    with transaction(self.buf.conn):
                        if identity.confirm_replacement_catalog(self.buf.conn, deployment, operation, digest):
                            self._replacement_catalog_attempts.pop(operation, None)
            self._drain_received_catalogs()
            for publisher, samples, received_at in self._nbiot_q.drain():
                if samples and len(samples[0]) > 6 and identity.inactive_device(self.buf.conn, samples[0][7]):
                    continue
                for values in samples:
                    origin,ts,reads_json,seq,path,path_at=values[:6]
                    if len(values)>6:
                        sample,publisher_uid,publisher_boot=values[6:]
                        if (identity.inactive_device(self.buf.conn, sample.get('device_uid')) or
                                identity.retired_capture(self.buf.conn, origin, sample.get('device_uid'), sample.get('boot_id')) or
                                identity.retired_capture(self.buf.conn, publisher, publisher_uid, publisher_boot)):
                            continue
                        with transaction(self.buf.conn):
                            self.buf.conn.execute('BEGIN IMMEDIATE')
                            sender_ok=identity.observe(self.buf.conn,publisher,publisher_uid,publisher_boot)
                            origin_ok=identity.observe(self.buf.conn,origin,sample.get('device_uid'),sample.get('boot_id'))
                        if not sender_ok or not origin_ok or identity.blocked(self.buf.conn,origin):
                            identity.quarantine(self.buf.conn,sample,'identity_conflict'); continue
                    if self.buf.nbiot_last_update(origin, ts, reads_json, publisher, received_at):
                        self.buf.observe_route(origin,ts,seq,"nbiot",publisher,path,path_at,received_at)
                self.buf.mqtt_seen(publisher, received_at)

    # ----- Drenado -----

    def _catalog_recovery_ready(self):
        pending = self.buf.pending_catalog_recovery(self.deployment)
        if pending is None:
            return True
        operation, fingerprint, host, port = pending
        target = fingerprint, host, port
        loaded = self._catalog_recovery_tls
        if not self.connected or loaded is None or loaded[0] is not self.client or loaded[1:] != target:
            return False
        # Los acuses del cliente anterior no confirman entregas al broker recuperado.
        for topic, flight in list(self._publishing.items()):
            if flight['client'] is not self.client:
                del self._publishing[topic]
        return self.buf.consume_catalog_recovery(operation, self.deployment, *target)

    def drain(self) -> int:
        """Encola catálogos y telemetría. La confirmación se recoge sin bloquear."""
        with runtime_write_access() as allowed:
            if not allowed:
                # La restauración necesita conectar con las nuevas credenciales antes de liberar el bloqueo.
                self._reload_credentials(restoring=True)
                return 0
            if not self._catalog_recovery_ready():
                self._reload_credentials(restoring=True)
                return 0
            self.poll_publications()
            self._reload_credentials()
            if not self.enabled or not self.connected:
                return 0

            self._drain_catalogs()
            self.drain_health()
            import gateway_metrics
            gateway_metrics.publish(self)
            return self._drain_telemetry()

    def _drain_catalogs(self) -> int:
        for uid,tag,origin,raw,generation in self.buf.conn.execute('''SELECT uid,tag,origin,catalog_json,
                COALESCE((SELECT MAX(rowid) FROM mqtt_inplace_catalog_recoveries AS recovery
                    WHERE recovery.origin=identity_catalogs.origin AND recovery.uid=identity_catalogs.uid
                    AND recovery.tag=identity_catalogs.tag),0) FROM identity_catalogs
                WHERE NOT EXISTS (SELECT 1 FROM mqtt_inplace_catalog_recoveries AS recovery
                    WHERE recovery.origin=identity_catalogs.origin AND recovery.uid=identity_catalogs.uid
                    AND recovery.tag=identity_catalogs.tag AND recovery.state='pending')
                AND published=0 AND NOT EXISTS (SELECT 1 FROM identity_address_assignments a
                    WHERE a.uid=identity_catalogs.uid AND a.origin=identity_catalogs.origin
                      AND a.candidate_tag=identity_catalogs.tag AND a.state IN ('prepared','confirmed') AND a.published=0)''').fetchall():
            if identity.blocked(self.buf.conn, origin) and not identity.inactive_device(self.buf.conn, uid) and not self.buf.conn.execute('''SELECT 1
                FROM identity_address_assignments WHERE uid=? AND previous_origin=? AND state='confirmed' LIMIT 1''',
                (uid, origin)).fetchone():
                continue
            payload=self._register_payload(origin,json.loads(raw))
            topic=f'{self.topic_prefix}/{origin}/register/{tag}'
            def saved(origin=origin, uid=uid, tag=tag, generation=generation):
                self.buf.mark_historical_catalog_published(origin, uid, tag, generation)
            self._publish(topic,payload,qos=1,retain=True,confirmed=saved)
        self._drain_replacement_catalogs()
        self._drain_address_assignments()
        for c in self.buf.fetch_pending_catalogs():
            origin = c["origin_id"]
            if identity.blocked(self.buf.conn,origin): continue
            if identity.replacement_catalog_pending(self.buf.conn, origin, deployment_id=self.deployment): continue
            if self.buf.conn.execute('''SELECT 1 FROM identity_address_assignments
                    WHERE origin=? AND state='confirmed' AND published=0 LIMIT 1''', (origin,)).fetchone(): continue
            payload = self._register_payload(origin, c["catalog"])
            topic = f"{self.topic_prefix}/{origin}/register"
            def confirmed(origin=origin, payload=payload):
                # Un registro nuevo durante el envío necesita su propio PUBACK.
                current = next((c for c in self.buf.fetch_pending_catalogs()
                                if c["origin_id"] == origin), None)
                if current and self._register_payload(origin, current["catalog"]) == payload:
                    self.buf.mark_catalog_published(origin)
                self.n_pub_cat += 1
                LOG.info("event=mqtt.register_published origin=%d", origin)
            self._publish(topic, payload, qos=1, retain=True, confirmed=confirmed)
        return 0

    def _drain_replacement_catalogs(self):
        if self.authentication != 'client_certificate':
            return
        now = time.monotonic()
        for replacement in identity.pending_replacement_catalogs(self.buf.conn, self.deployment):
            operation = replacement.operation_id
            if now < self._replacement_catalog_attempts.get(operation, 0):
                continue
            payload = identity.replacement_catalog_payload(replacement)
            if payload is None:
                LOG.error('event=mqtt.replacement_catalog_invalid operation_id=%s', operation)
            else:
                topic = f'{self.topic_prefix}/255/replacement-catalog/{operation}'
                self._publish(topic, payload, qos=1, retain=False)
            self._replacement_catalog_attempts[operation] = now + 10

    def _drain_address_assignments(self):
        if self.authentication != 'client_certificate':
            return
        now = time.monotonic()
        for operation, uid, previous, origin, raw, previous_catalog in self.buf.conn.execute('''
                SELECT operation_id,uid,previous_origin,origin,catalog_json,previous_catalog_pending
                FROM identity_address_assignments a WHERE state='confirmed' AND published=0 AND mqtt_pending=0
                AND NOT EXISTS (SELECT 1 FROM identity_catalogs c WHERE c.uid=a.uid AND c.origin=a.previous_origin
                                AND c.published=0) ORDER BY rowid LIMIT 8''').fetchall():
            if (now < self._assignment_attempts.get(operation, 0)
                    or identity.replacement_catalog_pending(self.buf.conn, origin, previous, uid)):
                continue
            if previous_catalog:
                def prior_sent(operation=operation):
                    with transaction(self.buf.conn):
                        self.buf.conn.execute('''UPDATE identity_address_assignments SET previous_catalog_pending=NULL
                            WHERE operation_id=?''', (operation,))
                self._publish(f'{self.topic_prefix}/{previous}/register',
                              self._register_payload(previous, json.loads(previous_catalog)), qos=1, retain=True,
                              confirmed=prior_sent)
                continue
            payload = json.loads(self._register_payload(origin, json.loads(raw)))
            payload.pop('identity_resolution', None)
            payload.pop('replaces_uid', None)
            payload.update(operation_id=operation, previous_origin=previous)
            topic = f'{self.topic_prefix}/255/assignment/{uid}'
            if self._publish(topic, json.dumps(payload, separators=(',', ':')), qos=1, retain=True):
                self._assignment_attempts[operation] = now + 10

    def _drain_telemetry(self) -> int:
        """Publica las muestras pendientes de la vuelta como UN mensaje
        unificado (batch-format.md §3): un solo publish y un solo PUBACK
        para hasta drain_max muestras. Solo tras el PUBACK se marcan
        published; sin PUBACK, el mismo lote permanece en vuelo y las
        muestras nuevas esperan al siguiente lote."""
        if f"{self.topic_prefix}/255/telemetry" in self._publishing:
            return 0
        rows = self.buf.fetch_pending(self.drain_max, verified_only=True, ready_for_mqtt=True)
        if not rows:
            return 0

        verified=[r for r in rows if identity.valid_uid(r.get('device_uid')) and r.get('boot_id') and r.get('catalog_tag')]
        for row in rows:
            if row not in verified:
                identity.quarantine(self.buf.conn,row,'invalid_sample_identity')
        rows=verified
        if not rows: return 0
        # Orden de batch-format.md §4.1: por origin y seq ascendente
        # (fetch_pending viene por t_recv; con un solo origen coincide).
        rows.sort(key=lambda r: (r["origin_id"], r["seq"]))

        # v puede llevar null (lectura fallida) y st acompaña cuando
        # hay estados distintos de ok (batch-format.md §4).
        samples = []
        for r in rows:
            s = {"origin": r["origin_id"], "seq": r["seq"],
                 "ts": r["ts"], "v": r["v"]}
            if r.get("st"):
                s["st"] = r["st"]
            if r.get("path"):
                s["path"] = r["path"]
                s["path_at"] = r["path_at"]
            s.update(device_uid=r.get("device_uid"),boot_id=r.get("boot_id"),catalog_tag=r.get("catalog_tag"))
            samples.append(s)
        msg = {
            "schema_version": "4.0",
            "deployment_id":self.deployment,"publisher_uid":self.gateway_uid,
            "samples":        samples,
        }
        if self.debug_env:
            msg["debug"] = {
                "publisher":  GATEWAY_ID,
                "batch_id":   self.batch_id + 1,
                "trigger":    "gateway",
                "fw_version": SERVICE_VERSION,
            }

        payload = json.dumps(msg, separators=(",", ":"))
        keys = [(r['origin_id'], r['ts'], r['seq'], r['device_uid'], r['boot_id'], r['mqtt_recovery_generation'])
                for r in rows]
        batch_id = self.batch_id + 1
        def confirmed():
            published = self.buf.mark_published(keys)
            self.n_pub_tel += published
            LOG.info("event=mqtt.telemetry_published samples=%d messages=1 batch_id=%d",
                     published, batch_id)
        if self._publish(f"{self.topic_prefix}/255/telemetry", payload, qos=1, retain=False, confirmed=confirmed):
            self.batch_id = batch_id
        return 0

    def _publish(self, topic: str, payload: str, qos: int,
                 retain: bool, confirmed=None) -> bool:
        return self._queue_publication(topic, payload, qos, retain, confirmed) is PublicationOutcome.QUEUED

    def _queue_publication(self, topic: str, payload: str, qos: int,
                           retain: bool, confirmed=None) -> PublicationOutcome:
        """Encola sin esperar al broker. SQLite se confirma desde poll_publications."""
        if not self.enabled or not self.connected or topic in self._publishing:
            return PublicationOutcome.NOT_SENT
        try:
            info = self.client.publish(topic, payload, qos=qos, retain=retain)
        except Exception as e:
            LOG.warning("event=mqtt.publish_failed type=%s topic=%s", type(e).__name__, topic)
            return PublicationOutcome.UNKNOWN
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            LOG.warning("event=mqtt.publish_rejected rc=%s topic=%s", info.rc, topic)
            if info.rc == mqtt.MQTT_ERR_QUEUE_SIZE:
                return PublicationOutcome.NOT_SENT
            # Con QoS 1, Paho puede conservar un mensaje aunque devuelva NO_CONN.
            return PublicationOutcome.UNKNOWN
        self._publishing[topic] = {"info": info, "client": self.client, "confirmed": confirmed,
                                   "started": time.monotonic(), "warned": False}
        return PublicationOutcome.QUEUED

    def poll_publications(self) -> None:
        # Paho recibe los PUBACK en su hilo; este hilo conserva todas las
        # escrituras SQLite. El lote en vuelo no incorpora medidas posteriores.
        for topic, flight in list(self._publishing.items()):
            try:
                done = flight["info"].is_published()
            except (ValueError, RuntimeError):
                del self._publishing[topic]
                continue
            if done:
                if flight["confirmed"]:
                    flight["confirmed"]()
                del self._publishing[topic]
            elif flight["client"] is not self.client:
                # Una conexión reemplazada ya no puede confirmar. Las muestras siguen en SQLite.
                del self._publishing[topic]
            elif not flight["warned"] and time.monotonic() - flight["started"] >= self.pub_timeout:
                flight["warned"] = True
                # Se conserva la custodia y el mensaje QoS 1 de Paho, que se
                # reenvía al reconectar. No se acumulan copias por cada vuelta.
                LOG.warning("event=mqtt.puback_timeout topic=%s pending=true", topic)

    def drain_health(self) -> None:
        """Envía los informes pendientes del despliegue y el Gateway activos."""
        if not self.enabled or not self.connected or self.client is None:
            return
        deployment, gateway, client = self.deployment, self.gateway_uid, self.client
        if self.buf.pending_catalog_recovery(deployment) is not None:
            return
        for entry_id, origin, payload in self.buf.health_outbox.pending(deployment, gateway):
            def confirmed(entry_id=entry_id, payload=payload):
                # Si se ha sustituido el cliente, el nuevo enlace debe confirmar
                # su propia entrega aunque el envío anterior termine más tarde.
                if self.client is not client or self.deployment != deployment or self.gateway_uid != gateway:
                    return
                if self.buf.health_outbox.confirm(deployment, gateway, entry_id, payload):
                    self.n_pub_hlt += 1

            self._publish(f"modulinkr/v2/{deployment}/{origin}/health", payload, qos=1,
                          retain=False, confirmed=confirmed)

    def _register_payload(self, origin: int, catalog: dict) -> str:
        """Mensaje register retenido de batch-format.md §10.2 a partir del
        catálogo decodificado guardado en node_catalog."""
        payload = identity.register_catalog_fields(self.deployment, origin, catalog)
        # El catálogo binario ya identifica el dispositivo, incluso si solo admite lecturas.
        raw = catalog.get('raw_modbus')
        if isinstance(raw, dict) and isinstance(raw.get('devices'), list):
            payload['raw_modbus'] = dict(signature=raw.get('signature'), devices=[
                dict(slave_id=device.get('slave_id'), name=device.get('name')) for device in raw['devices']
            ])
        replacement=self.buf.conn.execute('SELECT uid,reason,replaced_uid FROM identity_resolutions WHERE origin=? ORDER BY id DESC LIMIT 1',(origin,)).fetchone()
        if replacement and replacement[0] == catalog.get('device_uid') and replacement[2] is None:
            payload['identity_resolution'] = replacement[1]
        return json.dumps(payload,separators=(',',':'))

    def _command_topic(self, publisher):
        return f"{self.topic_prefix}/{publisher}/cmd"

    def command_in_flight(self, publisher):
        return self._command_topic(publisher) in self._publishing

    def publish_command(self, publisher, payload) -> bool | None:
        # Solo False permite deshacer la reserva del intento.
        outcome = self.publish_command_outcome(publisher, payload)
        if outcome is PublicationOutcome.UNKNOWN:
            return None
        return outcome is PublicationOutcome.QUEUED

    def publish_command_outcome(self, publisher, payload) -> PublicationOutcome:
        if identity.blocked(self.buf.conn, publisher):
            return PublicationOutcome.NOT_SENT
        return self._queue_publication(self._command_topic(publisher), payload, qos=1, retain=False)

    def drain_commands(self, service):
        import node_commands
        for publisher, result in self._command_q.drain():
            if result.get('kind') == 'firmware':
                import firmware_network
                try:
                    body=result.get('body')
                    if not isinstance(body,str) or len(body)>448:
                        continue
                    firmware_network.receive(service,bytes.fromhex(body),'nbiot',publisher=publisher,origin=result.get('origin'))
                except (ValueError,TypeError):
                    LOG.warning('event=firmware_network.result_rejected publisher=%s',publisher)
            elif result.get('kind') == 'config':
                import mesh_config
                mesh_config.receive(service, publisher, result)
            elif result.get('kind') == 'modbus_raw':
                import raw_commands
                try:
                    fragment = bytes.fromhex(result.get('fragment', ''))
                except (ValueError, TypeError):
                    continue
                raw_commands.receive(service, result['origin'], fragment, 'nbiot', publisher, result)
            else:
                node_commands.receive(service,result['origin'],result,'nbiot',publisher)
