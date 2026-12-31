# Implementación de la identidad física

La identidad física se aplica en el nodo, el gateway y el consumidor. Este mapa localiza sus responsabilidades; el contrato y sus límites se definen en [`identity-safety.md`](identity-safety.md).

## Nodo

| Fuente | Responsabilidad |
| --- | --- |
| [`device_identity.cpp`](../../nodo/src/device_identity.cpp) | UID del ESP32 y reserva persistente de sesiones |
| [`protocol.h`](../../nodo/src/protocol.h), [`lora.cpp`](../../nodo/src/lora.cpp) | Identidad de origen y transmisor en radio, nonce y validación |
| [`config.cpp`](../../nodo/src/config.cpp) | Catálogo y huella de definición |
| [`pending.cpp`](../../nodo/src/pending.cpp), [`outbox.cpp`](../../nodo/src/outbox.cpp) | Identidad conservada en reintentos y custodia |
| [`main.cpp`](../../nodo/src/main.cpp) | Correlación de ACK, órdenes y transferencias |
| [`nbiot_service.cpp`](../../nodo/src/nbiot_service.cpp) | Identidad en mensajes celulares |
| [`commission.cpp`](../../nodo/src/commission.cpp), [`rak_maintenance.cpp`](../../nodo/src/rak_maintenance.cpp) | Identificación USB y recuperación vinculada al Atom |

## Gateway y visor

[`identity.py`](../../gateway/pi-service/identity.py) mantiene identidad del gateway y sesiones de emisión. [`protocol.py`](../../gateway/pi-service/protocol.py) implementa la radio 4.0. [`buffer.py`](../../gateway/pi-service/buffer.py) conserva muestras, catálogos, asignaciones e incidencias. [`gateway_service.py`](../../gateway/pi-service/gateway_service.py) utiliza esas comprobaciones en recepción y encaminamiento.

Las operaciones se correlacionan en [`node_commands.py`](../../gateway/pi-service/node_commands.py), [`mesh_config.py`](../../gateway/pi-service/mesh_config.py) y [`node_maintenance.py`](../../gateway/pi-service/node_maintenance.py). Cada canal valida campos diferentes; no se infiere una protección uniforme solo porque exista un UID en el mensaje.

El visor aplica comprobaciones en [`identityapi.py`](../../gateway/pi-web/identityapi.py), [`commandapi.py`](../../gateway/pi-web/commandapi.py), [`configapi.py`](../../gateway/pi-web/configapi.py) y [`otaapi.py`](../../gateway/pi-web/otaapi.py). El aprovisionamiento Web Serial se implementa en [`usb-config.ts`](../../gateway/pi-web/frontend/src/lib/usb-config.ts). Los nombres y números de nodo no sustituyen la identificación del equipo conectado.

## Servidor y persistencia

[`identity_ingest.py`](../../server/consumer/identity_ingest.py) separa los despliegues, conserva catálogos y deduplica muestras. [`consumer_service.py`](../../server/consumer/consumer_service.py) valida tema y sobre antes de seleccionar el manejador. [`health.py`](../../server/consumer/health.py), [`resource_observations.py`](../../server/consumer/resource_observations.py) y [`operational_events_ingest.py`](../../server/consumer/operational_events_ingest.py) incorporan los contratos de diagnóstico y observación.

La migración [`006_physical_identity.sql`](../../server/db/migrations/006_physical_identity.sql) introduce el esquema físico. Las migraciones 007, 008 y 009 lo amplían con métricas, recursos y eventos. [`db-schema.md`](db-schema.md) distingue entidades comunes y entidades por despliegue.

## Comprobación y distribución

Las pruebas de identidad están en [`test_device_identity.py`](../../nodo/tests/test_device_identity.py), [`test_physical_identity.py`](../../gateway/pi-service/tests/test_physical_identity.py), [`test_identity_api.py`](../../gateway/pi-web/tests/test_identity_api.py) y [`test_physical_ingest.py`](../../server/consumer/tests/test_physical_ingest.py). Son evidencia local con el alcance de cada entorno; no certifican una instalación.

[`package_identity.py`](package_identity.py) y los instaladores de [`gateway`](../../gateway/pi-service/install_identity.sh) y [`servidor`](../../server/install_identity.sh) preparan actualizaciones de componentes existentes. El inventario de un paquete concreto se obtiene al generarlo; este mapa no declara imágenes compiladas o instaladas.

La decisión de separar la dirección de red de la identidad física para distinguir una colisión de una sustitución autorizada se explica en [`006-equipment-identity.md`](../../docs/adr/006-equipment-identity.md).
