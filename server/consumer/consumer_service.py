#!/usr/bin/env python3
"""El consumidor MQTT del Servidor guarda los datos de ModuLinkr en PostgreSQL.

Bajo modulinkr/v2/<deployment_id>/ se reciben con QoS 1 la telemetría
(+/telemetry), los catálogos completos o fragmentados (+/register/#),
los informes de salud de los nodos (+/health) y las métricas del Gateway
(255/metrics).

Con certificado de cliente se limita la suscripción al despliegue acreditado
y se añaden los cambios de número (255/assignment/+) y los catálogos de
sustitución (255/replacement-catalog/+).

Diseño:
  - Sesión MQTT persistente (clean_session=False, client_id fijo): si el
    consumidor se reinicia, el broker retiene lo publicado con QoS 1
    entre tanto y lo entrega al volver. Los registers, además, son
    retained: llegan al suscribirse aunque sean anteriores al arranque.
  - Transacción por mensaje; deduplicación por el índice único
    (origin, device_uid, boot_id, ts, seq) de la base (ON CONFLICT DO NOTHING).
  - Los datos rechazados se contabilizan y confirman. Un fallo de
    infraestructura revierte la transacción y conserva el mensaje sin
    confirmar. La reconexión solicita su reentrega en la sesión persistente.

Config por variables de entorno (/etc/modulinkr/consumer.env):
  MODULINKR_MQTT_HOST         host del broker (obligatorio)
  MODULINKR_MQTT_PORT         (default 8883)
  MODULINKR_MQTT_AUTHENTICATION client_certificate; password solo en la preparación del banco
  MODULINKR_MQTT_CERTFILE     certificado cliente del consumidor
  MODULINKR_MQTT_KEYFILE      clave privada local del consumidor
  MODULINKR_MQTT_TLS          (default 1)
  MODULINKR_MQTT_CAFILE       CA del broker; vacío = CAs del sistema
  MODULINKR_MQTT_CLIENT_ID    conserva la sesión persistente durante la activación
  MODULINKR_DB_*              ver db.py
  MODULINKR_STATS_S           (default 60) periodo del STATS en el log
"""

from __future__ import annotations

import json
import hashlib
import socket
from pathlib import Path
import logging
import os
import re
import signal
import ssl
import time

import paho.mqtt.client as mqtt

from db import Db
from health import process_health
import identity_ingest
import service_diagnostics
from consumer_status import ConsumerStatus
from mqtt_security import client_context

LOG = logging.getLogger("modulinkr.consumer")
TRACE = service_diagnostics.TRACES['consumer']

TOPIC_RE = re.compile(
    r"modulinkr/v2/([0-9a-f]{12})/([0-9]{1,3})/(telemetry|register|health|metrics)"
    r"(?:/([0-9a-f]{16})(?:/([0-9]{1,2}))?)?"
)
ASSIGNMENT_TOPIC_RE = re.compile(r"modulinkr/v2/([0-9a-f]{12})/255/assignment/([0-9a-f]{12})")
REPLACEMENT_TOPIC_RE = re.compile(r"modulinkr/v2/([0-9a-f]{12})/255/replacement-catalog/([0-9a-f]{32})")

# Contador de descarte por tipo de topic, para que un payload ilegible no se
# contabilice siempre como register.
_BAD_KEY = {"telemetry": "msg_bad", "register": "reg_bad", "health": "hlt_bad",
            "metrics": "msg_bad", "assignment": "reg_bad", "replacement_catalog": "reg_bad"}

STATS_KEYS = ("msg_tel", "msg_bad", "inserted", "dup",
              "quarantined", "reg_ok", "reg_synced",
              "reg_bad", "materialized", "hlt_ok", "hlt_dup", "hlt_bad",
              "infra_err")


class Consumer:
    def __init__(self):
        self.host      = os.environ.get("MODULINKR_MQTT_HOST", "")
        self.port      = int(os.environ.get("MODULINKR_MQTT_PORT", "8883"))
        self.user      = os.environ.get("MODULINKR_MQTT_USER", "")
        self.password  = os.environ.get("MODULINKR_MQTT_PASS", "")
        self.tls       = os.environ.get("MODULINKR_MQTT_TLS", "1") == "1"
        self.cafile    = os.environ.get("MODULINKR_MQTT_CAFILE", "")
        self.tls_insec = os.environ.get("MODULINKR_MQTT_TLS_INSECURE", "0") == "1"
        self.authentication = os.environ.get('MODULINKR_MQTT_AUTHENTICATION', 'client_certificate')
        self.deployment = None
        if self.authentication not in ('client_certificate', 'password') or not self.tls or self.tls_insec:
            raise ValueError('mqtt_security_configuration_invalid')
        self.stats_s   = float(os.environ.get("MODULINKR_STATS_S", "60"))

        self.db      = Db()
        self.stats   = {k: 0 for k in STATS_KEYS}
        self.running = True
        self.status = ConsumerStatus()
        self._retry_at = 0
        self._confirmed_subscriptions = None
        self._pending_subscription = None

        try:
            machine=Path('/etc/machine-id').read_text().strip()
        except OSError:
            machine=socket.gethostname()
        client_id=os.environ.get('MODULINKR_MQTT_CLIENT_ID') or 'ml-cons-'+hashlib.sha256((machine+self.host+self.db.name).encode()).hexdigest()[:12]
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', client_id):
            raise ValueError('mqtt_consumer_client_id_invalid')
        # clean_session=False + client_id fijo: el broker guarda la
        # suscripción y los QoS 1 pendientes entre reinicios del servicio.
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                                  clean_session=False, protocol=mqtt.MQTTv311)

        if self.authentication == 'client_certificate':
            context, self.deployment = client_context(
                os.environ.get('MODULINKR_MQTT_CERTFILE', '/etc/modulinkr/mqtt-consumer/client.pem'),
                os.environ.get('MODULINKR_MQTT_KEYFILE', '/etc/modulinkr/mqtt-consumer/client.key'),
                self.cafile or '/etc/modulinkr/mqtt-consumer/broker-ca.pem')
            self.client.tls_set_context(context)
        elif self.user:
            self.client.username_pw_set(self.user, self.password)
        if self.authentication == 'password':
            self.client.tls_set(
                ca_certs=self.cafile or None,
                tls_version=ssl.PROTOCOL_TLS_CLIENT)

        self.client.on_connect    = self._on_connect
        self.client.manual_ack_set(True)
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message    = self._on_message
        self.client.on_subscribe  = self._on_subscribe
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)

    # ----- Callbacks MQTT -----

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        self._pending_subscription = None
        if reason_code != 0:
            self.status.update(mqtt_connected=False)
            LOG.error("event=mqtt.connection_rejected rc=%s", reason_code.value)
            return
        session_present = flags.session_present
        LOG.info('event=mqtt.connected host=%s port=%d session_present=%s',
                 self.host, self.port, session_present)
        base = 'modulinkr/v2/' + (self.deployment or '+')
        filters = ('/+/telemetry', '/+/register/#', '/+/health', '/255/metrics')
        if self.authentication == 'client_certificate':
            filters += ('/255/assignment/+', '/255/replacement-catalog/+')
        subscriptions = tuple((base + suffix, 1) for suffix in filters)
        # Una nueva suscripción al catálogo reproduce los mensajes retenidos.
        if session_present and self._confirmed_subscriptions == subscriptions:
            self.status.update(mqtt_connected=True)
            LOG.info('event=mqtt.subscriptions_resumed')
            return
        self.status.update(mqtt_connected=False)
        self._confirmed_subscriptions = None
        rc, mid = client.subscribe(list(subscriptions))
        if rc == mqtt.MQTT_ERR_SUCCESS:
            self._pending_subscription = (mid, subscriptions, time.monotonic() + 30)
        else:
            LOG.warning('event=mqtt.subscribe_failed rc=%s retry=true', rc)
            self._retry_subscription(client)

    def _retry_subscription(self, client):
        self._pending_subscription = None
        self._confirmed_subscriptions = None
        self.status.update(mqtt_connected=False)
        self._retry_at = time.monotonic() + 5
        client.disconnect()

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties) -> None:
        pending = self._pending_subscription
        if pending is None or pending[0] != mid:
            return
        self._pending_subscription = None
        subscriptions = pending[1]
        granted_qos = tuple(reason.value for reason in reason_codes)
        if granted_qos == tuple(qos for _, qos in subscriptions):
            self._confirmed_subscriptions = subscriptions
            self.status.update(mqtt_connected=True)
            LOG.info('event=mqtt.subscriptions_confirmed filters=%d', len(subscriptions))
        else:
            LOG.warning('event=mqtt.subscribe_rejected grants=%s retry=true', granted_qos)
            self._retry_subscription(client)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        self._pending_subscription = None
        self.status.update(mqtt_connected=False)
        if reason_code != 0:
            LOG.warning("event=mqtt.disconnected rc=%s retry=true", reason_code.value)

    def _on_message(self, client, userdata, msg) -> None:
        started = time.monotonic()
        assignment = ASSIGNMENT_TOPIC_RE.fullmatch(msg.topic)
        replacement = REPLACEMENT_TOPIC_RE.fullmatch(msg.topic)
        m = TOPIC_RE.fullmatch(msg.topic) if assignment is None and replacement is None else None
        if assignment is None and replacement is None and (
                m is None or (m.group(4) is not None and m.group(3) != 'register')):
            LOG.warning('event=mqtt.topic_rejected')
            client.ack(msg.mid, msg.qos)
            return
        if replacement:
            deployment, operation_id = replacement.groups()
            publisher, kind = 255, 'replacement_catalog'
        elif assignment:
            deployment, uid = assignment.groups()
            publisher, kind = 255, 'assignment'
        else:
            deployment = m.group(1)
            publisher, kind = int(m.group(2)), m.group(3)
        if self.deployment and self.deployment != deployment:
            LOG.warning('event=mqtt.deployment_rejected')
            client.ack(msg.mid,msg.qos)
            return
        if (not identity_ingest.valid_uid(deployment) or not 1 <= publisher <= 255 or
                (kind not in ('telemetry', 'metrics', 'assignment', 'replacement_catalog') and publisher == 255) or
                (kind == 'metrics' and publisher != 255) or
                ((assignment or replacement) and (msg.qos != 1 or self.authentication != 'client_certificate')) or
                (replacement and msg.retain)):
            self.stats[_BAD_KEY[kind]]+=1
            LOG.warning('event=mqtt.topic_identity_rejected topic=%s',msg.topic)
            client.ack(msg.mid,msg.qos)
            return

        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("payload is not a JSON object")
        except (ValueError, RecursionError) as error:
            self.stats[_BAD_KEY[kind]] += 1
            LOG.warning('event=payload.parse_failed kind=%s type=%s', kind, type(error).__name__)
            client.ack(msg.mid, msg.qos)
            return

        if (payload.get('deployment_id') != deployment or payload.get('schema_version') != '4.0'):
            self.stats[_BAD_KEY[kind]] += 1
            LOG.warning('event=payload.identity_rejected topic=%s', msg.topic)
            client.ack(msg.mid, msg.qos)
            return

        before = {key: self.stats[key] for key in ('inserted', 'quarantined', 'dup',
                                                  'reg_ok', 'reg_synced', 'materialized', 'hlt_ok', 'hlt_dup')}
        try:
            if kind=='metrics':
                import gateway_metrics_ingest
                try:
                    gateway_metrics_ingest.process(self.db,payload)
                except ValueError as error:
                    self.stats['msg_bad']+=1
                    self.db.rollback()
                    LOG.warning('event=gateway_metrics.rejected type=%s', type(error).__name__)
                    client.ack(msg.mid,msg.qos)
                    return
                self.status.update(write_error=False,last_saved=time.time())
            elif kind == 'assignment':
                if identity_ingest.apply_assignment(self.db, uid, payload, self.stats):
                    topic = f'modulinkr/v2/{deployment}/255/assignment-receipt/{uid}'
                    receipt = {key: payload[key] for key in
                               ('schema_version', 'operation_id', 'device_uid', 'boot_id', 'catalog_tag')}
                    self._send_receipt(client, topic, receipt, 'assignment')
            elif kind == 'replacement_catalog':
                digest = hashlib.sha256(msg.payload).hexdigest()
                if identity_ingest.apply_replacement_catalog(self.db, operation_id, payload, digest, self.stats):
                    topic = f'modulinkr/v2/{deployment}/255/replacement-catalog-receipt/{operation_id}'
                    receipt = {'schema_version': '4.0', 'deployment_id': deployment,
                               'operation_id': operation_id, 'digest': digest}
                    self._send_receipt(client, topic, receipt, 'replacement_catalog')
            elif kind=='register':
                catalog_tag, fragment = m.group(4, 5)
                fragment_index = payload.get('frag_idx')
                if ((catalog_tag is not None and catalog_tag != payload.get('catalog_tag')) or
                        (fragment is not None) != ('catalog_fragment' in payload) or
                        (fragment is not None and
                         (type(fragment_index) is not int or fragment != str(fragment_index)))):
                    self.stats['reg_bad']+=1
                    LOG.warning('event=register.rejected reason=topic_catalog_mismatch topic=%s', msg.topic)
                    client.ack(msg.mid,msg.qos)
                    return
                identity_ingest.register(self.db, publisher, payload, self.stats,
                                         historical=catalog_tag is not None and fragment is None)
            elif kind=='telemetry':
                self.stats['msg_tel']+=1
                stored_mask = identity_ingest.telemetry(self.db, publisher, payload, self.stats)
                if stored_mask:
                    receipt_topic = f'modulinkr/v2/{deployment}/{publisher}/telemetry/receipt'
                    self._publish_receipt(client, receipt_topic, msg.payload, stored_mask)
            else:
                process_health(self.db,publisher,payload,self.stats)
            if any(self.stats[key] != value for key, value in before.items()):
                self.status.update(write_error=False, last_saved=time.time())
            client.ack(msg.mid, msg.qos)
        except Exception as error:
            self.stats["infra_err"] += 1
            for key, value in before.items():
                self.stats[key] = value
            self.db.rollback()
            self.status.failed()
            LOG.error('event=message.processing_failed kind=%s type=%s retry=true', kind, type(error).__name__)
            # Sin confirmación, la sesión persistente reentrega al reconectar.
            self._retry_at = time.monotonic() + 5
            client.disconnect()
        else:
            if service_diagnostics.expiry('consumer'):
                TRACE.debug('event=diagnostic.message kind=%s duration_ms=%d redelivered=%s',
                            kind, (time.monotonic() - started) * 1000, bool(getattr(msg, 'dup', False)))

    def _publish_receipt(self, client, topic, payload, stored_mask):
        receipt = {'schema_version': '4.0', 'digest': hashlib.sha256(payload).hexdigest(),
                   'stored_mask': stored_mask}
        self._send_receipt(client, topic, receipt, 'telemetry')

    @staticmethod
    def _send_receipt(client, topic, receipt, kind):
        # El mensaje original puede reenviarse para recuperar un recibo perdido.
        try:
            result = client.publish(topic, json.dumps(receipt, separators=(',', ':')),
                                    qos=1, retain=False)
        except Exception as error:
            LOG.error('event=%s.receipt_publish_failed type=%s', kind, type(error).__name__)
            return
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOG.warning('event=%s.receipt_publish_failed topic=%s rc=%s', kind, topic, result.rc)

    # ----- Ciclo de vida -----

    def run(self) -> int:
        if not self.host:
            LOG.error("event=config.missing key=MODULINKR_MQTT_HOST")
            return 2

        signal.signal(signal.SIGTERM, self._on_sigterm)
        signal.signal(signal.SIGINT, self._on_sigterm)

        LOG.info("event=mqtt.connecting host=%s port=%d transport=%s",
                 self.host, self.port,
                 "tcp" if not self.tls else
                 ("tls-insecure" if self.tls_insec else "tls"))
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

        last_stats = time.monotonic()
        while self.running:
            time.sleep(0.5)
            now = time.monotonic()
            pending = self._pending_subscription
            if pending and now >= pending[2]:
                LOG.warning('event=mqtt.subscribe_timeout retry=true')
                self._retry_subscription(self.client)
            if self._retry_at and now >= self._retry_at:
                self.client.loop_stop()
                try:
                    self.client.reconnect()
                    self._retry_at = 0
                    self.client.loop_start()
                except Exception:
                    self._retry_at = now + 5
                    LOG.warning('event=mqtt.redelivery_reconnect_failed')
            if now - last_stats >= self.stats_s:
                last_stats = now
                self.report_stats()

        LOG.info("event=service.stopping reason=signal")
        self.client.loop_stop()
        try:
            self.client.disconnect()
        except Exception:                            # noqa: BLE001
            pass
        self.report_stats()
        return 0

    def _on_sigterm(self, signum, frame) -> None:
        self.running = False

    def report_stats(self) -> None:
        self.status.update()
        s = self.stats
        LOG.info("STATS msgs=%d bad=%d | ins=%d dup=%d quar=%d | "
                 "reg ok=%d sync=%d bad=%d mat=%d | "
                 "health ok=%d dup=%d bad=%d | infra=%d",
                 s["msg_tel"], s["msg_bad"], s["inserted"],
                 s["dup"], s["quarantined"], s["reg_ok"],
                 s["reg_synced"], s["reg_bad"], s["materialized"],
                 s["hlt_ok"], s["hlt_dup"], s["hlt_bad"],
                 s["infra_err"])


def main() -> int:
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(
        level=os.environ.get("MODULINKR_LOG_LEVEL", "INFO"),
        format="%(asctime)sZ %(levelname)-8s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S")
    return Consumer().run()


if __name__ == "__main__":
    raise SystemExit(main())
