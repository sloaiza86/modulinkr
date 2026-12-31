# ModuLinkr, almacenamiento PostgreSQL

El Servidor utiliza una base PostgreSQL. El consumidor guarda la telemetría de cada despliegue en el esquema `ml_<UID del gateway>`. El UID identifica al Gateway responsable del despliegue y se comprueba antes de acceder al esquema.

## 1. Modelo de entidades

| Tabla | Contenido |
| --- | --- |
| `nodes` | ID numérico, UID del equipo y nombre |
| `channels` | Definición de cada lectura, posición y periodo de servicio |
| `samples` | Captura, secuencia, equipo, sesión, huella del catálogo y vía |
| `sample_values` | Valores numéricos vinculados a muestra y canal |
| `quarantine` | Muestras que esperan catálogo, tienen longitud incompatible o conflicto de identidad |
| `node_location_configs` | Ubicación configurada y catálogo vigente por UID físico |
| `node_locations` | Última posición GPS válida y fecha de captura por UID físico |
| `identity_catalogs` | Catálogo inmutable y canales por UID y huella |
| `identity_incidents` | Conflictos de equipo, catálogo o contenido de muestra |
| `identity_catalog_fragments` | Fragmentos celulares pendientes de reensamblar |
| `node_health` | Eventos de diagnóstico de radio |
| `gateway_metrics` | Duty cycle y recuentos de conectividad por fecha e ID de evento |
| `gateway_resources` | CPU, memoria y almacenamiento del gateway por UUID |
| `node_availability_observations` | Población y disponibilidad conocida durante un intervalo |
| `operational_events` | Eventos operativos inmutables por ID, equipo y acción |

Estas tablas pertenecen al esquema del despliegue. `public.system_health` y `public.cloud_resources` corresponden a supervisión común y recursos del servidor; no se duplican como recursos de cada nodo.

### 1.1 Canales e histórico normal

Cambiar la definición del catálogo cierra los canales vigentes y crea los de la nueva versión. Cada catálogo conserva sus identificadores de canal, por lo que una muestra pendiente se interpreta con la definición que tuvo al capturarse. No se reemplaza el catálogo de un backlog por el último recibido.

El visor reúne versiones compatibles de una medida cuando coinciden nodo, identificador de lectura, nombre y unidad, conservando los registros originales. «Mostrar dispositivos y medidas anteriores» incorpora medidas que ya no tienen canal vigente. Esa función sigue siendo necesaria para cambios reales de configuración; no permite consultar un espacio de datos sin identidad.

La deduplicación se realiza en `samples` con `(origin, device_uid, boot_id, ts, seq)`. La comparación incluye catálogo, valores a precisión `real`, canales nulos y estados Modbus conocidos, con independencia de la vía. Una variante incompatible registra una incidencia y se conserva la primera muestra válida. El recorrido y los metadatos de transporte se excluyen de la comparación.

## 2. Creación de esquemas

Las [migraciones de PostgreSQL](../../server/db/migrations/) definen las tablas, las funciones y los permisos. Los archivos ya aplicados se conservan sin cambios. Las instalaciones nuevas siguen la misma secuencia para reproducir el esquema.

La función `public.ensure_modulinkr_deployment(text)` comprueba el UID y serializa la creación mediante bloqueo transaccional. Crea el esquema, copia las estructuras base, incorpora las columnas físicas y sustituye el índice de identidad de muestras. Añade catálogos, incidencias, fragmentos y claves foráneas. El consumidor fija `search_path` exclusivamente a ese esquema. La definición ampliada de 008 crea también métricas y recursos. `public.ensure_modulinkr_events(text)`, incorporada en 009, crea o comprueba la tabla de eventos; no se confunde con la función base.

`public` conserva las estructuras que sirven de plantilla, la supervisión común y los datos internos existentes. No se ofrece como alternativa cuando falta identidad o falla la consulta del despliegue. En la implementación vigente, el visor obtiene el UID actual del gateway y consulta directamente `ml_<UID>`.

Los permisos se conceden al usuario operativo y a los lectores de `public.deployment_readers`. El rol del visor tiene lectura de las tablas y borrado únicamente de cuarentena. Cambiar los permisos del broker o de la base operativa requiere comprobar el despliegue real.

## 3. Registro y catálogo

El registro JSON completo o celular fragmentado declara despliegue, ID, UID y huella. Un ID ocupado por otro equipo queda en conflicto salvo resolución explícita. El consumidor conserva el catálogo por `(device_uid, tag)` y sus `channel_ids`; repetir una huella con otras lecturas genera conflicto. Se exige de una a ocho lecturas y un ID distinto para cada una en todo el catálogo. El consumidor no aplica exactamente la misma validación que el analizador del nodo; los límites se precisan en [`batch-format.md`](batch-format.md).

La llegada de un catálogo permite materializar las muestras de cuarentena con ese UID y huella. El orden entre publicaciones de registro y telemetría no se utiliza como garantía de disponibilidad del catálogo.

## 4. Ingesta

Una muestra válida se inserta con su clave física y vía, y cada valor finito se guarda en el canal correspondiente. `null` representa lectura fallida y no produce una fila numérica. La fuente es `lora` para el publicador 255 y `nbiot` para los demás; queda la vía de la primera inserción. Los estados `st`, `path` y `path_at` no se almacenan en estas tablas. La identidad de cada muestra sí se verifica; el UID y la sesión del publicador de telemetría no se contrastan con una asignación física en este consumidor.

### 4.1 Cuarentena

Se mantienen `no_channels`, `length_mismatch` e `identity_conflict`. La cuarentena conserva equipo, sesión y huella. Un conflicto no se resuelve por leer una notificación ni por el silencio del otro equipo.

### 4.2 Borrado confirmado

El visor prepara una revisión con alcance, recuento e identificadores exactos. La confirmación elimina únicamente los registros incluidos, con protección frente a llegadas posteriores. La cancelación conserva todas las muestras. Ese flujo no elimina muestras materializadas ni las tablas internas de recuperación.

## 5. Consultas

El [Gateway](../../gateway/pi-web/dataapi.py) consulta la [API HTTPS del Servidor](../../server/api/data_routes.py) con autenticación mutua. El Servidor autoriza la operación y consulta PostgreSQL localmente. El Gateway solicita los canales y el intervalo de tiempo. El Servidor calcula los agregados para las series y entrega el CSV de forma progresiva.

En el Gateway, `unificar=true` reúne canales compatibles y `via` admite `all`, `lora` y `nbiot`. El Gateway transmite estos parámetros como `unify` y `source` en las solicitudes de series y de exportación. Si se omite la unificación, se consulta cada canal por separado.

## 6. Salud de radio

Los mensajes JSON 4.0 llegan en `modulinkr/v2/<deployment_id>/<node_id>/health`. Se exige coincidencia entre ID del tema y payload. El índice de eventos deduplica por nodo, arranques y contadores de recuperación. Un evento anterior al registro crea un nombre provisional; el catálogo posterior lo completa.

`public.system_health` conserva la supervisión común de almacenamiento y consumidor. La fila caduca si deja de actualizarse; no se interpreta como una medición actual.

## 7. Métricas, recursos y eventos

El tema `modulinkr/v2/<deployment_id>/255/metrics` utiliza el sobre 4.0. [`gateway_metrics_ingest.py`](../../server/consumer/gateway_metrics_ingest.py) selecciona uno de tres contenidos: `gateway_metrics`, `gateway_observations` u `operational_events`. Cada publicación representa un tipo de lote; no se presupone que mezclar las tres claves procese las tres.

Las métricas se deduplican por `(ts, event_id)`. Los recursos y observaciones utilizan UUID. La observación de disponibilidad incluye población esperada, conocida y disponible, con vigencia máxima de 35 s. El cálculo en [`availability_history.py`](../../server/api/availability_history.py) divide el tiempo de nodo confirmado disponible entre el tiempo esperado de la población. Un nodo desconocido o un hueco cuenta como ausencia de disponibilidad, no se excluye del denominador. La población se prolonga entre observaciones y, si falta una anterior al inicio consultado, se toma la primera posterior como referencia. Solo una población esperada nula deja el porcentaje sin valor. `coveredSeconds` informa por separado del tiempo con todos los estados conocidos. El porcentaje no demuestra una caída física durante cada hueco.

Los eventos se deduplican por `event_id`, 32 caracteres hexadecimales. Conservan fecha del hecho, observación y recepción, origen, UID opcional, código, nivel, fuente y detalles de una lista admitida. Un duplicado no actualiza el evento original. La estructura no equivale a almacenar sin filtro todo el log serie.

El consumidor confirma MQTT después de la transacción. Ante fallo de base revierte y desconecta sin confirmar para permitir reentrega. Los mensajes de formato inválido se confirman como rechazados. El PUBACK del publicador es anterior e independiente de este guardado.

## 8. Evolución futura

La evolución del esquema después de publicar podrá requerir migraciones nuevas. Esa capacidad permanece. No implica aceptar ahora los protocolos anteriores de desarrollo ni exponer una migración de identidad al usuario.

El catálogo, el histórico y la detección de duplicados se limitan al [despliegue de un solo Gateway](../../docs/adr/014-single-gateway.md).

## 9. Documentos relacionados

La telemetría se define en [`batch-format.md`](batch-format.md), la radio en [`frame-format.md`](frame-format.md) y la configuración en [`node-config.md`](node-config.md). La identidad, la conservación del histórico y los límites de validación se describen en [`identity-safety.md`](identity-safety.md).

## Ubicación geográfica

La migración 010 añade la configuración geográfica y la última posición GPS por UID al esquema del despliegue mediante `public.ensure_modulinkr_locations(text)`. El consumidor actualiza la posición con el catálogo de la propia muestra y conserva `read_statuses` en cuarentena para su materialización posterior. Una muestra retrasada no hace retroceder la posición actual. Durante una disputa se conserva la posición verificada del UID registrado y se bloquea su actualización desde el equipo en disputa. El contrato y las consultas local y remota se describen en [geographic-location.md](geographic-location.md).

La migración 011 añade `read_statuses` a `samples` en los despliegues existentes y en el esquema base. La columna admite `NULL` para conservar las muestras anteriores cuyos estados se desconocen. Las nuevas muestras guardan el vector de estados para comparar entregas por LoRa y NB-IoT con la misma regla.
