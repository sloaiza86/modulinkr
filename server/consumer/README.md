# Consumidor MQTT

El consumidor Python guarda en PostgreSQL los mensajes de telemetría, catálogo, salud y métricas recibidos por MQTT. Se ejecuta como `modulinkr-consumer.service`.

## Entradas

Se utiliza el sobre JSON 4.0 y el espacio `modulinkr/v2/<deployment_id>/`. El consumidor se suscribe con QoS 1 a telemetría, catálogo, salud y métricas. El certificado fija su despliegue en el modo mTLS. La [organización de MQTT](../../shared/protocol/mqtt-topics.md) contiene la matriz de temas y permisos.

Se comprueba el despliegue del tema frente al sobre, su versión y el rango del publicador. En el catálogo se cotejan el tipo de publicación, la huella y el índice de fragmento con el tema. La telemetría conserva el origen en cada muestra y valida el rango numérico de PostgreSQL. La asignación física del publicador se comprueba en el observador del Gateway. Los límites completos están en [`batch-format.md`](../../shared/protocol/batch-format.md).

El catálogo binario MQTT se reensambla por UID y huella y se comprueba antes de interpretar sus campos. Sus extensiones de escrituras, operaciones, identidad, medidas y Modbus RAW se leen con [`modbus_command.catalog_tail`](../../gateway/pi-service/modbus_command.py), el mismo lector utilizado por el Gateway. La extensión de ubicación se retira y valida por separado. No se calcula la posición de las medidas desde el final del catálogo, porque puede haber extensiones posteriores. Los instaladores del consumidor y los paquetes de identidad incluyen ambos módulos compartidos.

## Procesamiento y confirmación

Las muestras se insertan en el esquema del despliegue. La identidad `(origin, device_uid, boot_id, ts, seq)` evita guardar dos veces una entrega por LoRa y NB-IoT. Un duplicado con contenido diferente registra un conflicto y conserva el original. La vía almacenada es la de la primera inserción.

Sin catálogo, con longitud incompatible o con conflicto de identidad se utiliza cuarentena. Un catálogo válido permite intentar materializar las muestras correspondientes. Los valores no finitos y los campos malformados se rechazan. Se guardan los valores numéricos y, cuando se reciben, los estados de lectura en el orden del catálogo de la muestra. Las [consultas externas](../query-access.md) y la [publicación MQTT](../external-mqtt.md) distinguen una lectura correcta, un error del canal y la ausencia de diagnóstico.

Corregir un lector no retira automáticamente un conflicto ya registrado. Si una incidencia se demuestra falsa, la recuperación administrativa debe comprobar primero el UID y la coincidencia de la definición registrada con el catálogo binario, conservar un respaldo de la incidencia y de las muestras afectadas y aplicar la resolución explícita existente. La reproducción utiliza `store` para mantener la validación y deduplicación ordinarias. Cada fila de cuarentena se retira solo después de comprobar su presencia en `samples`; los conflictos y muestras ajenos permanecen intactos.

Paho utiliza sesión persistente y confirmación manual. El consumidor reutiliza los filtros cuando reconecta dentro del mismo proceso, el broker conserva la sesión y el SUBACK confirmó todos los filtros. Un proceso nuevo o una sesión perdida se vuelve a suscribir para recuperar el catálogo retenido.

El mensaje se confirma tras procesarlo. Los rechazos permanentes detectados se confirman para cerrar la entrega. Ante fallo de almacenamiento se revierte la transacción, se registra el error y se desconecta sin confirmar. La reconexión se intenta a partir de cinco segundos después. La reentrega depende de la sesión, la cola y la persistencia del broker.

Cuando el lote viene por NB-IoT, el consumidor publica el recibo de almacenamiento después del COMMIT. Confirma las posiciones guardadas, incluidas las muestras coincidentes que ya estaban almacenadas. La huella y la máscara del recibo se definen en [el contrato de telemetría](../../shared/protocol/batch-format.md#8-validación-y-confirmación).

## Módulos

| Fuente | Responsabilidad |
| --- | --- |
| [`consumer_service.py`](consumer_service.py) | Conexión, suscripciones, validación del sobre y confirmación |
| [`identity_ingest.py`](identity_ingest.py) | Catálogos, muestras, cuarentena y conflictos |
| [`health.py`](health.py) | Diagnóstico de radio |
| [`gateway_metrics_ingest.py`](gateway_metrics_ingest.py) | Selección e ingesta de métricas del gateway |
| [`resource_observations.py`](resource_observations.py) | Recursos y disponibilidad por intervalo |
| [`operational_events_ingest.py`](operational_events_ingest.py) | Eventos por identidad inmutable y campos admitidos |
| [`db.py`](db.py) | Conexión a PostgreSQL |
| [`consumer_status.py`](consumer_status.py), [`monitor_service.py`](monitor_service.py), [`server_health.py`](server_health.py) | Estado de guardado y supervisión del host |

## Instalación y operación

El componente `consumer` del [instalador del servidor](../README.md) prepara `/opt/modulinkr/consumer`, su entorno Python y `/etc/modulinkr/consumer.env`. Utiliza Paho con confirmación manual y psycopg2. El archivo de entorno protegido contiene los parámetros MQTT y PostgreSQL.

El monitor recoge recursos y estado del consumidor cada 30 s. La supervisión común se conserva en `public.system_health`; los recursos cloud permanecen en `public.cloud_resources`. El estado local del consumidor se guarda por defecto en `/var/lib/modulinkr-consumer/status.json`.

En una terminal del servidor (SSH o Termius):

```bash
sudo systemctl status modulinkr-consumer.service modulinkr-monitor.service --no-pager
sudo journalctl -u modulinkr-consumer.service -n 100 --no-pager
```

Las pruebas de [`tests/`](tests/) permiten comprobar validación, transacciones y reentrega con dependencias controladas. El [contrato de base de datos](../../shared/protocol/db-schema.md) define las entidades, migraciones y permisos. Un resultado local no confirma funcionamiento del broker o de la base operativa.

## Disponibilidad del Servidor

Se registra una observación local cada 30 s. Se considera disponible el conjunto cuando responden la API interna, PostgreSQL, el puerto MQTT del equipo y el consumidor. Se comprueba por separado la conexión privada del consumidor para evitar que oculte una caída del puerto MQTT público. El estado de la identidad, el proxy, la autoridad certificadora, las alarmas, las actualizaciones y los accesos externos se presenta por servicio. La desactivación voluntaria de un acceso externo se distingue de un fallo.

El monitor conserva una ventana de 24 h en SQLite junto al estado local del consumidor. Cada observación cubre hasta la siguiente muestra, con un máximo de 45 s. Se calcula el porcentaje sobre los segundos observados. La cobertura indica qué proporción de las 24 h pudo clasificarse. Una interrupción del enlace con el Gateway no se registra como caída del Servidor. Si deja de ejecutarse el propio monitor, se mantiene como desconocido el intervalo sin observación.

Si PostgreSQL deja de responder, se conserva la observación y se publica para la API una copia local de los estados y del resumen. Se descarta la copia cuando supera los 90 s. Al volver la conexión se conserva en el cálculo el intervalo de indisponibilidad observado.
