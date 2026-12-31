import { workspaceCatalog } from "@/lib/locale.ts";
export default workspaceCatalog('events45', {
    "types": {
        "measurement_high": "Medición por encima del límite",
        "measurement_low": "Medición por debajo del límite",
        "measurement_missing": "Medición sin datos recientes",
        "node_offline": "Nodo sin comunicación",
        "modbus_failure": "Fallo de Modbus",
        "gateway_offline": "Pérdida de comunicación con el Gateway",
        "infrastructure_failure": "Fallo de infraestructura",
        "firmware_failure": "Fallo de actualización de firmware",
        "certificate_expiring": "Certificado próximo a caducar"
    },
    "components": {
        "gateway_radio": "Radio LoRa del Gateway",
        "gateway_mqtt": "MQTT del Gateway",
        "gateway_database": "Base de datos del Gateway",
        "gateway_communications": "Comunicaciones del Gateway",
        "consumer_mqtt": "MQTT del servidor",
        "consumer_storage": "Almacenamiento del servidor"
    },
    "certificates": {
        "api_server": "API del servidor",
        "mqtt_server": "MQTT del servidor",
        "mqtt_local_server": "MQTT local del servidor",
        "consumer_mqtt": "Cliente MQTT del servidor",
        "gateway_api": "Cliente API del Gateway",
        "gateway_mqtt": "Cliente MQTT del Gateway",
        "gateway_probe_mqtt": "Comprobación MQTT del Gateway",
        "viewer_https": "HTTPS del visor",
        "supernode_mqtt": "Cliente MQTT del supernodo"
    },
    "recovered": "Alarma resuelta en ModuLinkr",
    "activated": "Alarma activa en ModuLinkr",
    "resolved": "La alarma «{name}» se resolvió.",
    "opened": "Se activó la alarma «{name}».",
    "time": "a las",
    "node": "nodo",
    "samples": "Muestras",
    "working": "Preparando la eliminación…",
    "removing": "Eliminando muestras…",
    "humidity": "Humedad",
    "permission": "Se necesita permiso de gestión para eliminar muestras.",
    "ruleNames": [
        "Temperatura alta",
        "Sin respuesta del nodo",
        "Renovación del certificado",
        "Enlace con el Servidor",
        "Fallo de lectura Modbus",
        "Humedad baja",
        "Sin datos de temperatura",
        "Actualización de nodos",
        "Gateway sin comunicación"
    ]
});
