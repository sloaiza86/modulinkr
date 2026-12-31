"""Genera el contenido de los avisos de alarma y de su vista previa."""
from datetime import datetime, timezone
from decimal import Decimal


ALARM_TYPES = {
    'measurement_high': 'Medición por encima del límite',
    'measurement_low': 'Medición por debajo del límite',
    'measurement_missing': 'Medición sin datos recientes',
    'node_offline': 'Nodo sin comunicación',
    'modbus_failure': 'Fallo de Modbus',
    'gateway_offline': 'Pérdida de comunicación con el Gateway',
    'infrastructure_failure': 'Fallo de infraestructura',
    'resource_high': 'Uso por encima del umbral',
    'firmware_failure': 'Fallo de actualización de firmware',
    'certificate_expiring': 'Certificado próximo a caducar',
}
INFRASTRUCTURE_LABELS = {
    'gateway_radio': 'Radio LoRa del Gateway', 'gateway_mqtt': 'MQTT del Gateway',
    'gateway_database': 'Base de datos del Gateway', 'gateway_communications': 'Comunicaciones del Gateway',
    'consumer_mqtt': 'MQTT del servidor', 'consumer_storage': 'Almacenamiento del servidor',
    'gateway_cpu': 'CPU del Gateway', 'server_cpu': 'CPU del Servidor',
    'gateway_memory': 'Memoria del Gateway', 'server_memory': 'Memoria del Servidor',
    'gateway_storage': 'Almacenamiento del Gateway', 'server_storage': 'Almacenamiento del Servidor',
}
CERTIFICATE_LABELS = {
    'api_server': 'API del servidor', 'mqtt_server': 'MQTT del servidor',
    'mqtt_local_server': 'MQTT local del servidor', 'consumer_mqtt': 'Cliente MQTT del servidor',
    'gateway_api': 'Cliente API del Gateway', 'gateway_mqtt': 'Cliente MQTT del Gateway',
    'gateway_probe_mqtt': 'Comprobación MQTT del Gateway', 'viewer_https': 'HTTPS del visor',
    'supernode_mqtt': 'Cliente MQTT del supernodo',
}


def render_alarm_message(delivery, target):
    name = ' '.join(delivery['name'].split())
    if delivery['transition'] == 'recovered':
        subject = 'Alarma resuelta en ModuLinkr'
        opening = f'La alarma «{name}» se resolvió.'
    else:
        subject = 'Alarma activa en ModuLinkr'
        opening = f'Se activó la alarma «{name}».'
    occurred = datetime.fromtimestamp(delivery['occurred_at'], timezone.utc).strftime('%d/%m/%Y a las %H:%M UTC')
    kind = ALARM_TYPES[delivery['kind']]
    condition = delivery.get('condition', {})
    context = []
    uid = condition.get('device_uid')
    certificate_kind, _, certificate_uid = condition.get('certificate_id', '').partition(':')
    if uid or certificate_uid:
        name = ' '.join((target.get('node') or '').split())
        origin = target.get('origin')
        label = f'{name} (nodo {origin})' if name and origin is not None else name
        context.append(f'Nodo: {label or uid or certificate_uid}')
    if channel_id := condition.get('channel_id'):
        reading = ' '.join((target.get('reading') or '').split())
        context.append(f'Lectura: {reading}' if reading else f'Lectura: canal {channel_id}')
    if (threshold := condition.get('threshold')) is not None:
        unit = '%' if delivery['kind'] == 'resource_high' else ' '.join((target.get('unit') or '').split())
        number = format(Decimal(str(threshold)), 'f')
        whole, _, fraction = number.partition('.')
        fraction = fraction.rstrip('0')
        localized = f'{whole},{fraction}' if fraction else whole
        context.append(f'Umbral: {localized} {unit}'.rstrip())
    if component := INFRASTRUCTURE_LABELS.get(condition.get('component')):
        context.append(f'Componente: {component}')
    if certificate := CERTIFICATE_LABELS.get(certificate_kind):
        context.append(f'Certificado: {certificate}')
    details = '\n'.join([kind, *context, occurred])
    return subject, f'{opening}\n\n{details}\nReferencia {delivery["episode_id"]}\n'


def preview_alarm_message(name, condition, notify_recovery, target, now):
    example = dict(name=name, kind=condition['kind'], condition=condition, occurred_at=now, episode_id='DEMO-001')

    def preview(transition):
        subject, body = render_alarm_message(dict(example, transition=transition), target)
        return dict(subject=subject, body=body)

    return dict(opened=preview('opened'), recovered=preview('recovered') if notify_recovery else None)
