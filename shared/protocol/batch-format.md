# ModuLinkr, mensajes MQTT de telemetría y catálogo

El gateway y los supernodos publican telemetría y catálogos mediante mensajes JSON 4.0 en temas `modulinkr/v2`. El recibo celular de almacenamiento se incorporó el 2026-11-25. El [contrato de temas MQTT](mqtt-topics.md) reúne emisores, permisos, sesiones y límites de operación.

## 1. Emisores y disparadores

El gateway publica muestras recibidas por LoRa. El supernodo publica sus muestras pendientes sin confirmación LoRa y las aceptadas en custodia. El origen de la muestra permanece independiente del publicador. Los comandos generales `flush_batch` y `test_batch` no están implementados.

## 2. Transporte

El tema de telemetría es `modulinkr/v2/<deployment_id>/<publicador>/telemetry`. En el modelo vigente de un gateway autoritativo por despliegue, `deployment_id` es el UID físico de ese gateway, doce caracteres hexadecimales minúsculos y distinto de cero. El publicador es un ID decimal de 1 a 255; 255 corresponde al gateway. Los temas se calculan automáticamente.

La publicación utiliza QoS 1 y se envía sin retención. El gateway marca sus filas publicadas al recibir el PUBACK. El supernodo conserva las entradas del lote en su bandeja hasta que recibe la confirmación de almacenamiento de la VM. El consumidor confirma al broker el procesamiento del mensaje. Ante un fallo de almacenamiento, revierte la transacción y desconecta para permitir la reentrega.

La retención local está limitada por la capacidad de cada cola. La outbox del nodo tiene 128 entradas compartidas entre muestras propias y ajenas. Si se llena, se rechazan las nuevas inserciones y se conservan las muestras anteriores. No existe garantía de conservación ilimitada durante una caída prolongada.

## 3. Estructura raíz

```json
{
  "schema_version": "4.0",
  "deployment_id": "ffffffffffff",
  "publisher_uid": "ffffffffffff",
  "samples": [
    {"origin": 1, "device_uid": "010203040501", "boot_id": 2,
     "catalog_tag": "1020304050607080", "ts": 1791972000, "seq": 7,
     "v": [24.5, null], "st": [0, 1], "path": [1, 255], "path_at": 1791972001}
  ]
}
```

`schema_version` debe ser exactamente `4.0`. `deployment_id` debe coincidir con el tema y `samples` es un array. Los emisores añaden `publisher_uid`; el supernodo añade también `publisher_boot`, su sesión persistida. El gateway publica con su UID como despliegue y publicador, sin `publisher_boot` en este sobre.

El consumidor PostgreSQL valida la identidad de cada muestra y obtiene la vía del número del tema; no comprueba allí la asignación de `publisher_uid` y `publisher_boot`. El servicio del gateway sí observa ambas identidades al recibir telemetría celular para proyectar rutas. Son comprobaciones diferentes. El ejemplo utiliza identidades y medidas sintéticas y no corresponde a una captura de una instalación.

## 4. Muestra

| Campo | Contrato |
| --- | --- |
| `origin` | ID del equipo que capturó, entero entre 1 y 254 |
| `device_uid` | UID físico, doce caracteres hexadecimales minúsculos y distinto de cero |
| `boot_id` | Sesión persistida, entero entre 1 y 4294967295 |
| `catalog_tag` | Primeros ocho bytes de SHA-256 del catálogo, dieciséis caracteres hexadecimales minúsculos |
| `ts` | Epoch UTC de captura, entero positivo uint32 |
| `seq` | Secuencia uint16 de la muestra original |
| `v` | Entre una y ocho lecturas, en el orden del catálogo de esa huella; número finito o `null` |
| `st` | Diagnóstico Modbus opcional, mismo orden que `v`; los emisores lo omiten cuando todos los estados son cero |
| `path`, `path_at` | Recorrido observado y fecha de observación, utilizados por el gateway |

Una lectura fallida se representa con `null` y conserva su estado en `st`. El Atom asigna el estado 7 a un valor no finito antes de preparar la captura para LoRa o NB-IoT y conserva los demás canales. No se muestrea sin hora sincronizada. Un relay conserva equipo, sesión, catálogo y captura durante todos los reintentos. La VM conserva los estados tanto en cuarentena como al guardar la muestra. La consulta histórica recupera los valores numéricos disponibles.

### 4.1 Orden y lotes

El gateway selecciona hasta `drain_max` muestras pendientes y las ordena por origen y secuencia dentro del mensaje. No es una ordenación cronológica global entre sesiones. El supernodo recorre las ranuras ocupadas de la outbox, espera 2 s desde la muestra más antigua y prepara hasta 16 muestras sin superar 1024 bytes de JSON completo. Las restantes esperan otro lote; el límite de bytes suele alcanzarse antes que el de 16 muestras.

Solo hay un lote celular en vuelo. Tras terminar la publicación en el módem se esperan hasta 30 s por el recibo. Si el recibo llega durante la orden AT también se acepta. Al vencer la espera se reenvían las muestras pendientes con su identidad original. La espera se ejecuta en el bucle de muestreo sin bloquear la radio.

## 5. Diagnóstico

El objeto opcional `debug` contiene `publisher`, `batch_id`, `trigger` y `fw_version`. No cambia la identidad ni las reglas de guardado. El debug Modbus crudo permanece en el diagnóstico local del gateway.

## 6. Hora

El timestamp describe la captura, no la llegada al broker. La renovación de sesión física evita confundir muestras cuando se reinicia, vuelve la secuencia o retrocede el reloj. La sincronización y la sesión son mecanismos independientes.

## 7. Rutas de entrega

LoRa directo y por relays terminan en el publicador 255 y se almacenan con vía `lora`. La entrega celular propia o en custodia termina en un supernodo y se almacena con vía `nbiot`. La primera recepción guardada determina esa vía; la deduplicación no crea un historial de recepciones alternativas.

## 8. Validación y confirmación

Se rechazan temas fuera del contrato, despliegues nulos, publicadores fuera de rango y sobres que no coincidan con tema y versión. Los rechazos permanentes detectados al validar el mensaje se confirman a MQTT para evitar reentrega indefinida. Un fallo de almacenamiento revierte la transacción y desconecta sin confirmar.

La muestra sin catálogo, con conflicto de identidad o con longitud incompatible se guarda en cuarentena dentro de su despliegue. Un reintento por la misma vía con la misma identidad, catálogo, valores, motivo y estados conserva una sola entrada de cuarentena. La llegada de un catálogo todavía desconocido permite materializarla. En el siguiente reenvío, la muestra ya guardada puede recibir su confirmación. Los valores malformados se rechazan de forma individual.

El consumidor publica el recibo en `modulinkr/v2/<deployment_id>/<publicador>/telemetry/receipt`, con QoS 1 y sin retención. Se emite después del COMMIT cuando se ha guardado al menos una muestra del lote, incluida una copia coincidente ya almacenada. El supernodo se suscribe a su propio tema al conectar. El campo `schema_version` contiene `4.0` y `digest` contiene el SHA-256 de los bytes MQTT originales en 64 dígitos hexadecimales minúsculos. En `stored_mask` el bit de menor peso corresponde a la primera muestra del lote y el bit 15 a la decimosexta. Se libera cada posición confirmada del lote identificado por la huella. Tras un reinicio se reconstruye el lote con las entradas pendientes de la bandeja persistente.

### 8.1 Identidad y deduplicación

La clave dentro del despliegue es `(origin, device_uid, boot_id, ts, seq)`. La misma muestra por distintas rutas conserva esa clave. El Gateway y la VM comparan el catálogo, los canales nulos, los estados conocidos y los valores a la precisión de 32 bits de PostgreSQL `real`, con independencia de la vía. El Atom emite nueve cifras significativas para conservar esa precisión en JSON. La comparación excluye `path` y los metadatos de publicación. Si el contenido difiere, se conserva la primera muestra válida y se registra `sample_conflict`. La variante queda fuera del histórico y de la verificación de escrituras. Los estados de muestras anteriores a su almacenamiento se consideran desconocidos. El catálogo se resuelve por equipo y huella, comprobando también el origen. Una configuración posterior no reinterpreta el backlog.

El buffer LoRa local compara la huella del catálogo, los valores y los estados de lectura. El recorrido de `TELEMETRY_ROUTE` se registra por separado y no modifica la identidad ni el contenido de la captura. El tratamiento local de duplicados se detalla en [`frame-format.md`](frame-format.md#telemetria).

## 9. Tamaños

El límite celular se comprueba sobre el mensaje completo, incluidas identidades, recorrido y diagnóstico. Las estimaciones de formatos anteriores no sirven para calcular la capacidad actual. El tamaño real se verifica mediante las pruebas del constructor MQTT.

## 10. Registro retenido

### 10.1 Temas

El gateway publica el catálogo completo en `modulinkr/v2/<deployment_id>/<origen>/register/<catalog_tag>`, QoS 1 y retenido. Conserva las versiones por huella y publica también el catálogo vigente en `register`. En estos temas el ID corresponde al propietario del catálogo, aunque el emisor MQTT sea el gateway.

### 10.2 Contenido

El JSON contiene `schema_version`, `deployment_id`, `node_id`, `device_uid`, `catalog_tag`, sesión `boot_id`, nombre, firmware, lecturas y escrituras. Las lecturas incluyen su definición semántica Modbus. El consumidor conserva el catálogo y los canales asociados por equipo y huella.

### 10.3 Consumo

Un ID ocupado por otro UID genera conflicto al anunciar un catálogo vigente. Si el UID consta como retirado en esa ficha, el consumidor trata el anuncio como histórico. El tema `register/<catalog_tag>` conserva la definición para interpretar las capturas de esa versión. El tema `register` propone el catálogo vigente. Un registro fragmentado también puede activarlo si corresponde a una sesión posterior del mismo equipo. Un anuncio atrasado permite interpretar su histórico. Una sesión posterior puede volver a activar una huella ya conocida. La VM compara escala y desplazamiento por su valor numérico, incluida la notación entera que PostgreSQL puede devolver para un valor exponencial. Un catálogo verificado tras resolver una discrepancia de catálogo permite materializar las muestras pendientes de ese mismo UID y huella. La sustitución física se confirma por el tema de la sección 10.5.

Al cambiar de versión, se conserva el canal de cada lectura cuya definición permanezca idéntica, incluso si cambia su posición en el catálogo. Las lecturas nuevas o con otra definición reciben canales propios. Cada muestra se interpreta con el orden, la unidad y la definición de su huella de captura. Las referencias de una alarma o un punto BACnet deben comprobar tanto la identidad del equipo como la definición de la operación que se configuró.

El consumidor exige entre una y ocho lecturas con IDs distintos en todo el catálogo. El firmware permite un equipo sin lecturas y solo exige unicidad dentro de cada dispositivo. Un catálogo que cumpla esas reglas menos restrictivas del nodo puede ser rechazado por el consumidor; esta diferencia permanece pendiente de resolver.

### 10.4 Catálogo celular fragmentado

El nodo publica fragmentos de hasta 160 bytes en `register/<catalog_tag>/<índice>`. El sobre incluye `frag_idx`, `frag_total` y `catalog_fragment` hexadecimal, junto con despliegue, ID, UID, sesión `boot_id` y huella. El Gateway y el consumidor agrupan por número de nodo, UID, sesión y huella. Admiten hasta 13 fragmentos y 2048 bytes por ronda, verifican SHA-256 y comprueban la identidad y los descriptores antes de activar el catálogo. Las rondas incompletas caducan a los 1800 s. Una ronda incompatible o con huella errónea conserva evidencia y permite una ronda nueva del mismo equipo sin bloquear el catálogo vigente.

### 10.4 Cambio de número de un Atom

El Gateway conserva la asignación anterior mientras prueba el nuevo número. Se exige un catálogo del mismo UID, una sesión posterior y actividad LoRa posterior al registro o un recibo USB que confirme la configuración ensayada. El supernodo mantiene su certificado. La VM prepara permisos MQTT limitados para probar el nuevo número y confirma el cambio de permisos después de que el Gateway lo comprueba.

El Gateway publica la asignación confirmada con QoS 1 y retención en `modulinkr/v2/<deployment_id>/255/assignment/<device_uid>`. El mensaje incluye los campos del catálogo completo, `previous_origin` y `operation_id`, con 32 dígitos hexadecimales minúsculos. Solo el Gateway del despliegue puede publicarlo. La VM aplica la operación por ID, verifica el UID y la asignación anterior, y conserva el número original y el catálogo de cada captura histórica.

Después de guardar la asignación, el consumidor publica `schema_version`, `operation_id`, `device_uid`, `boot_id` y `catalog_tag` en `modulinkr/v2/<deployment_id>/255/assignment-receipt/<device_uid>` con QoS 1 y sin retención. Un reenvío idéntico obtiene el mismo recibo. El Gateway mantiene el cambio pendiente de sincronización hasta recibirlo. Durante ese intervalo se conserva el vínculo operativo nuevo y se reserva el número anterior para evitar que otra operación adelante el cambio pendiente.

Los fragmentos utilizan QoS 1 sin retención. Para su catálogo propio, el supernodo programa otra ronda diez minutos después de encolar la anterior. El catálogo completo republicado por el gateway se retiene según la sección 10.1. La VM vuelve a comprobar las capturas pendientes del equipo y el catálogo confirmados. Una copia durable y equivalente puede recibir el mismo recibo durante una disputa de identidad si sus estados de lectura también constan en la base de datos.

Un nodo sin módem puede enviar esos fragmentos al supernodo por el recorrido de custodia de [`frame-format.md`](frame-format.md), sección 7.5. El tema de registro conserva el ID del propietario del catálogo; no se sustituye por el del portador celular. El sobre añade la identidad del portador y el recorrido. El acuse por LoRa confirma publicación en el broker, mientras que la disponibilidad de la ruta del nodo exige que el gateway haya aceptado su catálogo y recibido una muestra reciente.

### 10.5 Sustitución física en la misma ficha

El Gateway publica el catálogo confirmado en `modulinkr/v2/<deployment_id>/255/replacement-catalog/<operation_id>` con QoS 1 y sin retención. El JSON incluye el catálogo completo, `replaces_uid`, `identity_resolution` con valor `usb_configuration_replacement` y el mismo `operation_id` de 32 dígitos hexadecimales minúsculos. El Gateway autenticado puede publicar en este tema y el consumidor del despliegue puede leerlo.

El consumidor comprueba el titular anterior y guarda el cambio de identidad, el momento de aceptación, el identificador de operación y la huella SHA-256 de los bytes exactos del mensaje en PostgreSQL. Tras confirmar la transacción, publica `schema_version`, `deployment_id`, `operation_id` y `digest` en `modulinkr/v2/<deployment_id>/255/replacement-catalog-receipt/<operation_id>`, con QoS 1 y sin retención. Un reenvío idéntico recupera el recibo y conserva el momento original. Un aviso cuya identidad anterior aún no consta como titular queda pendiente.

El Gateway conserva cada aviso aplicado hasta recibir un comprobante cuya huella coincida. Entrega los avisos de cada ficha por el orden local de confirmación y mantiene pendiente el anuncio de catálogo vigente hasta completar la secuencia. Los catálogos históricos pueden publicarse durante la espera. La renumeración de una ficha con un relevo pendiente se aplaza hasta recibir su comprobante.

## 11. Documentos relacionados

El contrato de radio se describe en [`frame-format.md`](frame-format.md), la configuración en [`node-config.md`](node-config.md), el almacenamiento en [`db-schema.md`](db-schema.md) y las órdenes en [`commands-format.md`](commands-format.md).

## 12. Recorrido observado

`path` empieza en el origen, termina en el publicador y contiene entre uno y dieciséis IDs sin repetir. 255 solo aparece como extremo del gateway. El consumidor no almacena el recorrido en PostgreSQL; el gateway conserva la evidencia para proyectar la topología. Una ruta inválida no acredita conectividad.

Los recorridos guardados conservan su `path_at`. Existe una excepción en el constructor celular: una muestra propia sin traza guardada recibe `path: [publicador]` y la hora actual al reconstruir el lote. Su `ts` de captura permanece intacto. La disponibilidad celular se calcula utilizando captura, observación y recepción, de modo que actualizar ese `path_at` no basta para convertir una muestra antigua en evidencia reciente.

## 13. Identidad física desde la primera publicación

No existe un selector de histórico sin identidad ni una vía de ingesta MQTT anterior. Se mantiene el histórico normal de mediciones y versiones de catálogo del despliegue actual.

## 14. Fuentes de implementación

Los constructores residen en [`main.cpp`](../../nodo/src/main.cpp), función `batchTick()`, y [`mqtt_publisher.py`](../../gateway/pi-service/mqtt_publisher.py). El almacenamiento y la confirmación del consumidor se implementan en [`identity_ingest.py`](../../server/consumer/identity_ingest.py) y [`consumer_service.py`](../../server/consumer/consumer_service.py). Las pruebas locales comprueban serialización, capacidad, PUBACK y deduplicación; no acreditan entrega por un módem o broker desplegado.
