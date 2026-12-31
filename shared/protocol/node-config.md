# ModuLinkr, configuración del nodo

El archivo `config.json` define la identidad lógica, los transportes y los dispositivos Modbus de un nodo o supernodo. Se guarda en LittleFS y se aplica al arrancar. La configuración completa, el catálogo anunciado y las muestras son objetos distintos: el catálogo permite interpretar las medidas y construir órdenes, pero no contiene toda la configuración ni sus credenciales.

Esta especificación describe el código local revisado el 2026-10-31. La validación de entrada reside en [`config.cpp`](../../nodo/src/config.cpp), las capacidades en [`config.h`](../../nodo/src/config.h) y el comportamiento operativo en [`main.cpp`](../../nodo/src/main.cpp). Las diferencias entre un campo declarado y su efecto real se indican expresamente.

## 1. Contrato y almacenamiento

El único contrato admitido por `cfg::load()` para una configuración nueva es `"schema_version": "3.8"`. Se anuncia como `schemas` en `CFG.HELLO` y en el catálogo. Es independiente del protocolo de radio 4.0 y de los mensajes MQTT 4.0.

La escritura por USB verifica longitud, SHA-256 y contenido antes de guardar. La transferencia remota verifica además que se conserven el ID y el despliegue. El Atom guarda el archivo mediante escritura temporal y renombrado. Conserva la configuración anterior utilizable para la reversión. La prueba posterior al reinicio parte de 240 s. En radio lenta, el plazo puede ampliarse con el avance del catálogo. El enlace directo y el recorrido por relé disponen de margen para una vuelta de recuperación bajo las condiciones de [registro y catálogo](frame-format.md#registro). Acepta como evidencia el registro LoRa, la publicación de un lote por el supernodo o una custodia confirmada. Aceptar la escritura no confirma todavía ese arranque.

La lectura de archivos internos 3.3, 3.4, 3.5, 3.6 y 3.7 utiliza [`stored_config_upgrade.h`](../../nodo/src/stored_config_upgrade.h): normaliza en memoria TTL, MQTT y dirección Modbus, y las unidades antiguas cuando corresponde. No reescribe el original al leerlo ni modifica su copia de reversión. Las importaciones del formulario también normalizan esos archivos antes de construir 3.8. Se trata de conservación interna de datos, no de varios contratos de entrada al firmware.

## 2. Estructura y límites

La raíz contiene `schema_version`, `node`, `transport` y `modbus`. Todos son necesarios. Dentro de `transport`, un nodo utiliza `lora` y `mesh`; un supernodo añade obligatoriamente `nbiot` y `mqtt`. Se rechazan estos dos últimos bloques en un nodo normal.

| Recurso | Límite actual |
| --- | --- |
| Dispositivos Modbus | Entre 1 y 4 |
| Lecturas | Hasta 8 por dispositivo y 8 en total; se admite no tener lecturas |
| Escrituras | Hasta 4 por dispositivo, 16 en total |
| Catálogo binario | 2048 bytes de capacidad del constructor |
| `writes[].ui` | 320 bytes de JSON compacto por escritura |
| Configuración remota | 4096 bytes UTF-8; hasta 32 fragmentos |
| Recepción USB `CFG.PUT` | 16384 bytes; el formulario V1 limita su JSON compacto a 4096 |

El lector USB del Atom admite hasta 159 bytes por línea de comando. Una línea más larga se descarta hasta el siguiente salto de línea. El límite del cuerpo que sigue a `CFG.PUT` se comprueba por separado.

Estos límites corresponden a capas distintas. El analizador de configuración estima el catálogo, pero el constructor es quien debe conseguir serializarlo en 2048 bytes. El tamaño de un JSON con sangría también cuenta durante la transferencia si se envía sin compactar.

### Comprobante de configuración por USB

`CFG.HELLO` anuncia `usb_config_status: 1` cuando el Atom admite el comprobante. El visor envía `CFG.PUT <longitud> <sha256> <operation_id>`, con SHA-256 de 64 caracteres hexadecimales minúsculos e identificador de 32 caracteres hexadecimales minúsculos. El Atom responde `CFG:READY <operation_id>` antes del cuerpo y `CFG:OK <operation_id> saved` después de guardar. Un rechazo de la operación devuelve `CFG:ERR <operation_id> <reason>`. El comando de dos argumentos conserva el intercambio usado por las herramientas serie existentes.

`CFG.CONFIG.STATUS` responde con `CFG:CONFIG.STATUS ` seguido de un objeto JSON que contiene `device_uid`, `operation_id`, `config_hash`, `origin`, `state` y `reason`. Se consulta el último comprobante USB. `origin` identifica el nodo de la configuración candidata, también si se restaura la anterior. Los estados son `none`, `saved`, `confirmed`, `reverted` y `unconfirmed`. La confirmación exige la evidencia de conexión prevista en el arranque. La reversión exige una restauración comprobada. La consulta no repite la escritura. El comprobante conserva el identificador y la huella del cuerpo, y excluye el contenido de la configuración.

La capacidad `usb_config_backup_ack` de `CFG.HELLO` habilita los campos `backup_pending` y `backup_recovery_required` en el comprobante. `CFG.CONFIG.BACKUP.GET <operation_id> <config_hash>` entrega los bytes exactos de la revisión confirmada. La respuesta lleva el encabezado `CFG:CONFIG.BACKUP.DATA ` seguido de Base64. `CFG.CONFIG.BACKUP.ACK <operation_id> <config_hash>` devuelve `CFG:CONFIG.BACKUP.ACK.OK` después de guardar el acuse. El cliente lo envía una vez guardada la copia en el Gateway. Si se perdió el acuse, se permite repetirlo con la misma operación y huella. El Atom protege los bytes antes de admitir otra edición. En una instalación anterior, un recibo que ya carece de bytes comprobables requiere una escritura válida por USB con un identificador nuevo.

### Copia pendiente y escrituras posteriores

Desde el firmware 1.1.0, antes de admitir un cambio remoto se comprueba que la revisión USB pendiente se pueda recuperar por separado. Se conserva en `/config.usb.json` y se verifica su huella antes de reutilizar los archivos de trabajo. Si no se puede conservar, se devuelve `usb_config_backup_pending`. El acuse se guarda antes de retirar la copia. Una interrupción permite repetir la confirmación sin repetir `CFG.PUT`. Cuando el Gateway recibe por USB una revisión anterior a otra ya confirmada por radio, conserva la primera cifrada como `archived` y evita publicarla como revisión vigente.

Si ya se registró la copia y hay una clave de recuperación activa, se puede confirmar por la ruta de un envío posterior. La acción `4` de la consulta de copia utiliza los 73 bytes del formato existente. Se añade al cálculo del código de autenticación, después del byte de acción, la huella SHA-256 de los bytes originales, sin transmitirla en la consulta. El nodo obtiene esa huella del comprobante confirmado del mismo origen y operación. Se comprueba de nuevo antes de guardar el acuse. La respuesta autenticada contiene el estado de entrega `5`, el arranque y la huella. Se descarta si no corresponde a la solicitud y al equipo vinculados. Se conservan las versiones de las tramas y de la radio del Gateway. En un nodo anterior, la recuperación de una copia pendiente puede requerir la lectura por USB.

### Seguimiento por red

Las solicitudes `POST /api/config/mesh/leer` y `POST /api/config/mesh/enviar` admiten un `request_id` de 32 dígitos hexadecimales en minúsculas. Se registra con el tipo, el destino, la huella de la solicitud y las vinculaciones del nodo y del Gateway. Un reintento idéntico recupera el mismo `id`. Se rechaza la reutilización del identificador con datos o vinculaciones diferentes. El identificador de lectura o envío se interpreta junto con el tipo de operación.

Se consulta `GET /api/config/lora/ultima?origin=7` para recuperar las últimas operaciones del nodo 7. El prefijo de la API se conserva para ambas vías. Los recursos `/api/config/lora/leer/estado?id=7` y `/api/config/lora/estado?id=7` consultan la lectura y el envío con identificador 7. Se informa de la vía en `transport`, del resultado en `outcome` y de la causa traducible en `code`. Se mantienen las marcas de tiempo de creación y actualización. Solo el recurso de lectura terminada devuelve la configuración filtrada, sin las credenciales de transporte.

El estado `done` de la transferencia de escritura acredita la entrega. Para indicar `applied` se exige la confirmación de la revisión efectiva tras el arranque. Un rechazo explícito o una reversión comprobada produce `rejected`. Si falta la respuesta se indica `unconfirmed`. El comprobante posterior puede resolver la incertidumbre de esa misma operación. Se puede cerrar el cuadro y recuperar el avance desde la ficha del nodo. La campana conserva el enlace a la operación original.

## 3. Bloque `node`

| Campo | Contrato y efecto |
| --- | --- |
| `id` | Entero de 1 a 254. Dirección de red del nodo; 0 es broadcast y 255 es el gateway. |
| `deployment_id` | UID del gateway autoritativo en el modelo vigente de un gateway por despliegue, 12 caracteres hexadecimales minúsculos y no todos cero. Puede faltar en un archivo todavía sin asignar; el comisionamiento lo incorpora. No cambia por configuración remota. |
| `type` | `"node"` o `"super_node"`. Selecciona si se inicia el servicio celular. |
| `name` | Nombre anunciado, hasta 32 bytes UTF-8. El formulario lo exige; el analizador usa `"(unnamed)"` si falta y no propaga el error de una copia demasiado larga. |
| `description` | Texto conservado en el JSON y el formulario. No se materializa en `cfg::Config` ni modifica el funcionamiento. |
| `class` | Opcional, `"A"` o `"C"`; también se aceptan minúsculas. Ausente equivale a C. |
| `serial_startup_delay_s` | Entero opcional de 0 a 20. Espera antes de los primeros logs de aplicación en cada arranque. Si falta, se aplican 5 segundos. Con `0` se omite la espera. |

El UID físico se obtiene del equipo, no de `node.id` ni de un campo editable del JSON. La vinculación y los conflictos se describen en [`identity-safety.md`](identity-safety.md).

La ubicación opcional `node.location` declara coordenadas iniciales y una fuente fija o de lecturas Modbus. El contrato, la validación, el catálogo y las API se describen en [geographic-location.md](geographic-location.md). La ubicación ausente no se sustituye por coordenadas inventadas.

### 3.1 Clase de escucha

Ambas clases mantienen el receptor encendido entre transmisiones. C permite al gateway enviar sin esperar actividad previa del nodo. A restringe los planificadores que consultan `_ventana_libre()` a una ventana de 2,5 s que empieza 1,5 s después de oír al nodo. Se aplica a las transferencias de configuración y a las escrituras Modbus por LoRa. No constituye una implementación de LoRaWAN ni un ahorro de batería actual.

La clase se anuncia en el catálogo. Las limitaciones de las demás operaciones se describen en [`frame-format.md`](frame-format.md#clases). Declarar C tampoco elimina las esperas por ocupación del canal, presupuesto de aire o reintentos.

## 4. Bloque `transport`

### 4.1 LoRa

Los campos siguientes pertenecen a `transport.lora`. `security` es el único bloque opcional de esta tabla.

| Campo | Validación y comportamiento actual |
| --- | --- |
| `region` | Cadena no vacía de hasta 7 bytes. El formulario ofrece regiones, pero `cfg::load()` no verifica un catálogo de regiones ni relaciona región, frecuencia y potencia. |
| `frequency_hz` | Entre 150000000 y 960000000 Hz en el analizador. El módulo físico puede admitir un intervalo menor. |
| `sf` | Entre 7 y 12. |
| `bw_khz` | 125, 250 o 500 kHz. |
| `tx_power_dbm` | Entre 2 y 22 dBm en el analizador. |
| `network_id` | Entre 1 y 254. Filtro lógico de red de cada trama; no sustituye al UID del despliegue. |
| `max_ttl` | Entero de 1 a 15. TTL inicial; se rechaza su presencia en `transport.mesh`. |
| `send_interval_ms` | Al menos 100 ms. Intervalo desde el final de una captura hasta el siguiente ciclo; la duración de las transacciones y otras esperas puede ampliar el periodo observado. |
| `ack_enabled` | Campo obligatorio. Con `true`, el Atom escucha el ACK de su propia muestra pendiente tras `TXP2P DONE`. Con `false` sigue procesando ACK y reintentos. El turno de escucha para telemetría ajena que el Atom reenvía al gateway se mantiene en ambos casos. |
| `ack_timeout_ms` | Al menos 100 ms. Base del plazo para recibir el ACK de una muestra propia desde `TXP2P DONE`. La espera efectiva puede aumentar con el perfil de radio y los enlaces. |
| `max_retries` | De 0 a 10 reintentos adicionales; 0 conserva el primer envío y su espera. |
| `security` | Configuración de cifrado descrita en la sección 4.5. Ausente equivale a desactivado. |

El analizador no calcula ni impone el duty cycle de la región. Un JSON aceptado no certifica la adecuación de la frecuencia, potencia o cadencia. Los mecanismos de canal y sus límites se describen en [`mac.md`](mac.md).

Para el gateway se aplica el mayor plazo entre la espera del intento y el mínimo físico de la ruta. En custodia se mantiene un mínimo proporcional al número de enlaces. Los plazos y el crecimiento de los reintentos se detallan en [`mac.md`](mac.md#44-reintentos-de-telemetría).

### 4.2 Mesh

Los seis primeros campos son obligatorios; `gateway_wait_ms` es opcional.

| Campo | Validación y efecto |
| --- | --- |
| `relay_enabled` | Booleano. Habilita el reenvío genérico, la propagación de búsquedas y el anuncio de ruta mediante el eco de beacon. El nodo sigue recibiendo beacons y usando su ruta propia con el reenvío desactivado. Algunos manejadores de rutas explícitas tienen sus propias condiciones de reenvío. |
| `beacon_timeout_ms` | Al menos 10000 ms. Caducidad de un vecino desde su última actividad contabilizada; no cuenta únicamente beacons. |
| `parent_min_rssi` | Entre -120 y 0 dBm. Descarta como padres a vecinos por debajo de ese umbral. |
| `parent_hysteresis_db` | Margen de RSSI para cambiar de padre cuando hay empate de saltos. Se almacena como `uint8_t`; el firmware no comprueba el antiguo límite documental de 30 dB. |
| `parent_missed_frames` | Número de muestras con reintentos agotados que invalida al padre. Se almacena como `uint8_t` y se rechaza cero. Un ACK correcto reinicia la cuenta. |
| `sn_offer_wait_ms` | Al menos 200 ms. Parte configurable de la ventana de búsqueda, no su duración completa. |
| `gateway_wait_ms` | Al menos 1000 ms; ausente equivale a 90000. Espera de arranque sin registro antes de permitir funcionamiento autónomo; el muestreo sigue exigiendo hora válida. |

El padre se elige entre vecinos vigentes, con RSSI suficiente y que no anuncien al propio nodo como padre. Primero se comparan saltos; con empate, señal. La histéresis se aplica al cambio entre candidatos de igual profundidad. Un vecino con menos saltos puede sustituir al padre sin esa mejora de señal.

Un nodo sin módem inicia la búsqueda cuando no tiene padre y necesita entregar muestras o conseguir hora después de `gateway_wait_ms`. Envía una solicitud por ronda y espera:

```text
ventana_ms = sn_offer_wait_ms + 6000 × min(max_ttl + 1, 15)
```

Con `sn_offer_wait_ms=1000` y `max_ttl=4`, la ventana es de 31000 ms. Sin oferta, las esperas entre rondas son 5, 10, 20, 40 y hasta 60 s. La ruta elegida se conserva mientras funcione y el nodo no recupere padre. Estos plazos fijos no tienen campos adicionales en el JSON.

### 4.3 NB-IoT

`transport.nbiot` contiene el perfil celular y campos de custodia. Solo aparece en supernodos.

| Campo | Contrato y efecto actual |
| --- | --- |
| `apn` | Obligatorio, entre 1 y 32 bytes. Perfil suministrado por el operador. |
| `apn_user`, `apn_pass` | Opcionales, hasta 16 bytes cada uno. Ausentes equivalen a vacío. |
| `debug` | Opcional; predeterminado `true`. Añade metadatos de publicación al lote MQTT. |
| `relay_enabled` | Obligatorio y almacenado como `nb_relay_enabled`, pero los manejadores actuales de oferta y custodia no lo consultan. `false` no impide ofrecer ni aceptar custodia. |
| `relay_queue_max` | Obligatorio y almacenado como `uint16_t`, pero no limita la cola operativa. La outbox tiene 32 entradas compartidas entre muestras propias y ajenas. |

La oferta depende de que el equipo sea supernodo, el servicio MQTT esté listo y exista espacio en la outbox. Si no hay espacio se deja de ofrecer y no se acepta una custodia nueva. La inserción de muestras propias puede sobrescribir la entrada más antigua cuando la outbox está llena; la capacidad no es una garantía de retención ilimitada.

Los campos opcionales de credenciales se copian a reservas fijas. El analizador no convierte todos los errores de longitud de esas copias en rechazo del archivo. Se deben respetar los límites indicados; esa diferencia queda pendiente de corregir en código.

### 4.3.1 MQTT

`transport.mqtt` es obligatorio en supernodos y está separado del APN. Sus campos no se admiten dentro de `transport.nbiot`.

| Campo | Contrato y efecto |
| --- | --- |
| `host` | Obligatorio, de 1 a 48 bytes. Dirección del broker. |
| `port` | Obligatorio, de 1 a 65535. |
| `tls` | Obligatorio y siempre `true`. TLS 1.2 con certificado de cliente y confianza del servidor. |
| `authentication` | Obligatorio y siempre `"client_certificate"`. |

Se rechazan `user` y `password`. Los temas y el identificador del cliente se derivan de las identidades del despliegue y del nodo. El driver exige CA, certificado y clave instalados, configura `authmode=2`, SNI y comprobación de vigencia y rechaza una configuración insegura. La aceptación física del SIM7028, incluida la comprobación del nombre de servidor, permanece pendiente.

### 4.3.2 Identidad MQTT fuera del JSON

El [ciclo de vida de certificados](../../server/api/certificate-lifecycle.md) define el alta desde la GUI con el supernodo conectado por USB. El ESP32 genera su clave y CSR; el Gateway vincula la solicitud con la sesión humana y la VM firma automáticamente. Se instalan certificado y confianza mediante `CFG.MQTT.PUT`, independientemente de `CFG.PUT`. La clave privada permanece en NVS y no se devuelve al navegador ni se exporta en el JSON.

Los certificados cliente duran 365 días y se renuevan 90 días antes. El supernodo solicita la firma por MQTT autenticado, mediante el Gateway. Se conserva la credencial anterior hasta comprobar la nueva. Una caducidad sin conectividad se recupera por USB. La GUI distingue emisión, instalación y conexión comprobada y conserva la configuración de Modbus al renovar.

Los nodos normales no incorporan certificados MQTT. Se conserva la seguridad de `transport.lora` y no se modifican claves ni contadores de radio. La clave LoRa y posibles credenciales APN siguen siendo datos sensibles: retirar la contraseña MQTT no convierte todo el JSON en un archivo público.

La lectura remota conserva los ajustes y omite la clave LoRa, las credenciales APN y los campos obsoletos de autenticación MQTT. Al guardar una edición remota, el Atom completa los campos omitidos con los valores locales. Para borrar credenciales APN se utiliza USB. Un valor nuevo requiere LoRa con autenticación y cifrado, NB-IoT directo con MQTT autenticado por TLS o USB. El recorrido celular con un salto de radio intermedio solo transporta la configuración sin credenciales.

### 4.4 Respaldo por muestra

Cada captura con hora válida intenta la ruta LoRa cuando existe padre y registro. Si no hay radio, padre o registro, o si se agotan los reintentos, se conserva en la outbox. El supernodo publica su outbox por NB-IoT; un nodo normal vuelve a intentar LoRa cuando se recupera o entrega en custodia a un supernodo.

La publicación celular espera 2 s desde la muestra más antigua para agrupar y construye un mensaje de hasta 16 muestras, limitado además a 1024 bytes completos. Solo libera las incluidas al recibir la confirmación de publicación del módem. El plazo del lote es de 30 s; si vence se permite reconstruirlo. El detalle de identidad y deduplicación está en [`batch-format.md`](batch-format.md).

La recuperación de LoRa evita que nuevas muestras confirmadas entren en la outbox; el backlog ya retenido por un supernodo sigue saliendo por celular. No se implementan comandos generales `flush_batch` o `test_batch`, ni un envío periódico vacío de prueba. `ack_enabled=false` no desactiva este respaldo en el código actual, por el comportamiento descrito en la sección 4.1.

### 4.5 Seguridad de radio

`transport.lora.security.enabled` activa AES-CCM. Cuando es `true`, `key` debe contener exactamente 32 caracteres hexadecimales, equivalentes a 16 bytes. Cuando falta el bloque o `enabled=false`, no se utiliza esa clave. La configuración debe coincidir entre los participantes; no hay negociación de un modo mixto.

El cifrado se aplica por salto: los relés descifran, actualizan la cabecera y vuelven a cifrar con su propia identidad de transmisor. Se autentican la cabecera completa de 48 bytes y el timestamp de seguridad. El coste adicional es de 8 bytes; el payload útil máximo pasa de 192 a 184 bytes. El módulo de radio LoRa transporta bytes y no necesita la clave. El alcance real de la protección frente a repetición se explica en [`identity-safety.md`](identity-safety.md).

La identidad MQTT de la sección 4.3.2 no sustituye este bloque. Utilizar certificados para autenticar también nodos LoRa y negociar claves individuales es una evaluación pendiente, no una capacidad del contrato actual. Requiere definir intercambio de claves, relés, broadcast, revocación y coste en aire antes de cambiar `transport.lora.security`.

## 5. Bloque `modbus`

El bus utiliza `baudrate`, `parity`, `stopbits` y `devices`, todos obligatorios. Las velocidades admitidas son 2400, 4800, 9600, 19200, 38400, 57600 y 115200 baud. La paridad es `"N"`, `"E"` o `"O"` y se admiten uno o dos bits de parada.

`debug` es opcional y admite `off`, `errors_last`, `errors_each`, `all_last` y `all_each`. Ausente equivale a `off`; se rechazan booleanos. `errors` selecciona transacciones fallidas, `all` también las correctas, `last` conserva la última candidata del ciclo y `each` conserva cada candidata. El diagnóstico añade tráfico de radio y es independiente de `nbiot.debug`.

### 5.1 Dispositivos

| Campo | Contrato |
| --- | --- |
| `name` | Obligatorio, de 1 a 16 bytes. |
| `description` | Opcional; permanece en el JSON, sin efecto en el motor de muestreo. |
| `slave_id` | Obligatorio, entero de 1 a 247 y único en el bus. |
| `read_mode` | Opcional: `grouped`, predeterminado, o `individual`. |
| `inter_read_ms` | Opcional, de 0 a 5000 ms; predeterminado 250. Separación mínima entre transacciones. Durante ese intervalo el nodo puede atender la radio. |
| `reads` | Array obligatorio, que puede estar vacío. |
| `writes` | Array opcional de acciones de escritura. |

En `grouped` se agrupan las entradas consecutivas de `reads` que tienen la misma función y direcciones contiguas. No se reordena el array. En `individual` se hace una transacción por entrada. Todas las lecturas siguen el ciclo común de `send_interval_ms`; `poll_interval_ms` se rechaza.

### 5.2 Dirección Modbus

`slave_id` es la dirección que el nodo utiliza para comunicarse. Cambiarla en el JSON no reprograma la dirección física del dispositivo. Se rechaza el bloque `addressing` en el contrato 3.8. Dos dispositivos que realmente contestan a la misma dirección pueden ser indistinguibles en el bus aunque el JSON no contenga duplicados.

### 5.3 Lecturas

Cada entrada produce un único valor de telemetría. El orden global es el de dispositivos y, dentro de cada uno, el de `reads`.

| Campo | Contrato |
| --- | --- |
| `id` | Identificador estable. Para interoperar con las acciones y el formulario, de 2 a 8 caracteres ASCII minúsculos, dígitos o `_`. El analizador del nodo solo comprueba de 1 a 8 bytes. |
| `name` | Obligatorio, de 1 a 32 bytes. |
| `function` | Una función de lectura de la sección 5.5. |
| `address` | Entero de 0 a 65535, dirección PDU inicial. |
| `count` | Entero. Predeterminado 1. Registros: exactamente 1 o 2 según el tipo. Bits: 1 por entrada. La última posición de la lectura debe quedar dentro de 0 a 65535. |
| `type` | Obligatorio para registros; prohibido para bobinas y entradas discretas. |
| `byte_order` | Obligatorio para tipos de 32 bits y prohibido para los de 16 bits y para bits. |
| `scale`, `offset` | Predeterminados 1 y 0. Conversión `valor = crudo × scale + offset`, también aplicable a bits. |
| `unit` | Opcional, hasta 8 bytes UTF-8 válidos, sin caracteres de control. `°C` ocupa 3 bytes y `% HR`, 4. |

La telemetría transporta valores `float32` ya convertidos. Una lectura fallida se representa como NaN en radio y `null` en MQTT, acompañada de su estado. Se anuncia también la definición Modbus en el catálogo: dispositivo, dirección de esclavo, función, dirección PDU, cantidad, tipo, orden y conversión. Esos datos forman parte de la huella de catálogo y permiten distinguir configuraciones.

Los IDs de lectura deben ser distintos en el catálogo completo del nodo. Si dos dispositivos miden temperatura, cada lectura utiliza un ID propio, como `temp_int` y `temp_ext`.

### 5.4 Escrituras y presentación

Cada entrada de `writes` declara una acción que puede invocarse mediante [`commands-format.md`](commands-format.md). Comparte con las lecturas `id`, `name`, `function`, `address`, `count`, `type`, `byte_order`, `scale`, `offset` y `unit`. Los IDs no pueden repetirse entre lecturas y escrituras del mismo dispositivo.

Las funciones individuales exigen `count=1`. Las bobinas múltiples admiten hasta 125 bits. Las escrituras de registros representan un solo valor escalar: 1 registro para 16 bits o 2 para 32 bits. La conversión inversa es `(valor - offset) / scale`; se exige escala finita y no nula, desplazamiento finito y que la dirección final no exceda 65535. Una escritura de 32 bits utiliza 0x10.

El catálogo anuncia las acciones, su firma y su presentación. La firma evita ejecutar una petición preparada para otra definición. Un objeto opcional `ui`, de hasta 320 bytes compactos, permite declarar:

| Campo | Uso y límites |
| --- | --- |
| `kind` | `number`, `select` o `action` para registros; `switch` para bobinas. Sin personalización se deriva de la función. |
| `description` | Texto opcional de ayuda por escritura. La GUI V2 lo muestra en un Tooltip junto al nombre si contiene texto; ausente, nulo o vacío no añade icono. Cuenta dentro de los 320 bytes compactos de `ui`, incluidas las opciones. No modifica la ejecución Modbus. |
| `min`, `max`, `step` | Límites en unidades de ingeniería; mínimo no superior al máximo y paso positivo. |
| `value` | Valor fijo obligatorio en `action`, representable por el tipo y la conversión. |
| `options` | En `select`, de 1 a 8 objetos con `value` y `label`; valores distintos y etiquetas de 1 a 32 bytes. |
| `labels` | Un nombre de 1 a 32 bytes por bobina. |
| `advanced`, `confirm` | Booleanos opcionales de presentación y confirmación. |
| `read_ids` | Lecturas del mismo dispositivo para observar el resultado: una para un escalar o una por bobina, sin duplicados y con máximo de 8. |

La asociación automática exige compatibilidad de dispositivo, dirección, cantidad, tipo, orden y conversión. Para registros se busca una lectura de holding registers; para bobinas, una lectura individual sin conversión. Las asociaciones ambiguas se omiten. `read_ids` permite declarar la relación explícita; esa declaración debe corresponder al efecto observable de la acción. El ACK Modbus y una lectura posterior coincidente son evidencias diferentes.

### 5.5 Funciones admitidas

| Código | `function` | Lista |
| --- | --- | --- |
| 0x01 | `read_coils` | `reads` |
| 0x02 | `read_discrete_inputs` | `reads` |
| 0x03 | `read_holding_registers` | `reads` |
| 0x04 | `read_input_registers` | `reads` |
| 0x05 | `write_single_coil` | `writes` |
| 0x06 | `write_single_register` | `writes` |
| 0x0F | `write_multiple_coils` | `writes` |
| 0x10 | `write_multiple_registers` | `writes` |

### 5.6 Tipos y orden de bytes

| `type` | Registros | Rango del dato crudo |
| --- | --- | --- |
| `uint16` | 1 | 0 a 65535 |
| `int16` | 1 | -32768 a 32767 |
| `uint32` | 2 | 0 a 4294967295 |
| `int32` | 2 | -2147483648 a 2147483647 |
| `float32` | 2 | IEEE 754 de precisión simple |

Todos los resultados de lectura se convierten a `float32`, por lo que un entero de 32 bits puede perder precisión en telemetría.

#### 5.6.1 `byte_order`

A, B, C y D representan los cuatro bytes del valor, de más a menos significativo. El orden físico de los dos registros se declara como sigue:

| Valor | Primer registro | Segundo registro |
| --- | --- | --- |
| `ABCD` | A, B | C, D |
| `BADC` | B, A | D, C |
| `CDAB` | C, D | A, B |
| `DCBA` | D, C | B, A |

Esta elección afecta al bus Modbus. No cambia la serialización little-endian de la trama LoRa.

## 6. Ejemplos completos

Los ejemplos son configuraciones sintéticas para comprobar el contrato, no capturas ni parámetros verificados de un equipo instalado. Se omiten secretos. La dirección del broker del segundo ejemplo es deliberadamente ficticia.

### 6.1 Nodo con dos lecturas

```json
{
  "schema_version": "3.8",
  "node": {"id": 1, "type": "node", "name": "Sensor ambiente", "class": "C"},
  "transport": {
    "lora": {
      "region": "EU868", "frequency_hz": 869525000,
      "sf": 7, "bw_khz": 125, "tx_power_dbm": 14,
      "network_id": 1, "max_ttl": 4, "send_interval_ms": 5000,
      "ack_enabled": true, "ack_timeout_ms": 3000, "max_retries": 2
    },
    "mesh": {
      "relay_enabled": true, "beacon_timeout_ms": 90000,
      "parent_min_rssi": -100, "parent_hysteresis_db": 6,
      "parent_missed_frames": 3, "sn_offer_wait_ms": 1000,
      "gateway_wait_ms": 90000
    }
  },
  "modbus": {
    "baudrate": 9600, "parity": "N", "stopbits": 1,
    "devices": [{
      "name": "ambiente", "slave_id": 1,
      "reads": [
        {"id": "temp", "name": "Temperatura", "function": "read_input_registers",
         "address": 1, "type": "int16", "scale": 0.1, "unit": "°C"},
        {"id": "hum", "name": "Humedad", "function": "read_input_registers",
         "address": 2, "type": "uint16", "scale": 0.1, "unit": "% HR"}
      ]
    }]
  }
}
```

### 6.2 Supernodo con una lectura y una escritura

```json
{
  "schema_version": "3.8",
  "node": {"id": 2, "type": "super_node", "name": "Control de prueba"},
  "transport": {
    "lora": {
      "region": "EU868", "frequency_hz": 869525000,
      "sf": 7, "bw_khz": 125, "tx_power_dbm": 14,
      "network_id": 1, "max_ttl": 4, "send_interval_ms": 5000,
      "ack_enabled": true, "ack_timeout_ms": 3000, "max_retries": 2
    },
    "mesh": {
      "relay_enabled": true, "beacon_timeout_ms": 90000,
      "parent_min_rssi": -100, "parent_hysteresis_db": 6,
      "parent_missed_frames": 3, "sn_offer_wait_ms": 1000
    },
    "nbiot": {"apn": "iot.example", "relay_enabled": true, "relay_queue_max": 32},
    "mqtt": {"host": "mqtt.example.test", "port": 8883, "tls": true, "authentication": "client_certificate"}
  },
  "modbus": {
    "baudrate": 9600, "parity": "N", "stopbits": 1,
    "devices": [{
      "name": "control", "slave_id": 5,
      "reads": [{"id": "ajuste", "name": "Consigna", "function": "read_holding_registers",
                 "address": 200, "type": "int16", "scale": 0.1, "unit": "°C"}],
      "writes": [{"id": "setpoint", "name": "Cambiar consigna", "function": "write_single_register",
                  "address": 200, "type": "int16", "scale": 0.1, "unit": "°C",
                  "ui": {"kind": "number", "min": 0, "max": 50, "step": 0.1, "read_ids": ["ajuste"]}}]
    }]
  }
}
```

## 7. Alcance de la validación

El nodo valida esquema, bloques, funciones, tipos, direcciones Modbus duplicadas, capacidades y metadatos de escritura. Esa validación no equivale a comprobar todos los efectos declarados por los controles. Permanecen estas diferencias comprobadas en el código:

| Punto | Limitación actual |
| --- | --- |
| `ack_enabled` | No desactiva pendientes, reintentos ni respaldo. |
| `nbiot.relay_enabled`, `relay_queue_max` | Se cargan, pero no gobiernan oferta, custodia ni capacidad. |
| Región y cadencia | No se verifica cumplimiento regulatorio ni duty cycle del nodo. |
| Rangos y cadenas | Algunos valores se convierten a enteros de tamaño fijo antes de validarlos; varias copias opcionales no propagan errores de longitud. No hay rechazo general de todos los campos desconocidos. |
| IDs | El nodo admite identificadores más amplios que la API de órdenes. La unicidad de IDs de lectura se verifica en todo el nodo. |
| Lecturas de bits | `count` no se expande a varias medidas. Debe existir una entrada por bit. |
| Catálogo | `cfg::load()` usa una estimación conservadora para el límite de 2048 B, incluido el bloque de dispositivos Modbus RAW. `buildCatalog()` comprueba el tamaño efectivo. |

Estas limitaciones se documentan como estado actual. Resolverlas requiere una modificación funcional separada.

## 8. Documentos relacionados

[`frame-format.md`](frame-format.md) define las tramas y los intercambios. [`batch-format.md`](batch-format.md) define la publicación MQTT. [`commands-format.md`](commands-format.md) describe las escrituras remotas. [`mesh-configuration.md`](mesh-configuration.md) reúne selección de transporte, transferencia, reversión y presupuesto del gateway.

## 9. Formulario e importación

El formulario expone identidad, radio y encaminamiento de la Red LoRa, perfil celular, MQTT, bus, lecturas, escrituras y `ui`. Cada dispositivo tiene una dirección `slave_id`. `schema_version` se genera automáticamente y `deployment_id` se gestiona al asignar o transferir.

La importación conserva el orden de lecturas y escrituras aunque se agrupen visualmente por función, limpia los opcionales ausentes y compara los parámetros compartidos con la red antes de sustituirlos. Un archivo normalizado se valida y se reconstruye con el formato vigente. El alta utiliza USB y la edición admite «Por USB» y «Por red (LoRa o NB-IoT)». La vía de red utiliza LoRa o NB-IoT según la ruta. El módulo de V2 [`node-configuration.ts`](../../gateway/pi-web/frontend/src/lib/node-configuration.ts) declara 3.8 y normaliza los archivos internos anteriores.

La configuración de Modbus incluye la ubicación y la asociación GPS. La importación conserva las asociaciones y la validación bloquea coordenadas y referencias inválidas antes de guardar.

La presencia de un control no demuestra que su efecto operativo esté implementado: se aplican las limitaciones de la sección 7. Las pruebas del analizador, del constructor de catálogo y de normalización pueden ejecutarse localmente; no acreditan programación ESP32, instalación en el gateway ni aceptación visual de un formulario desplegado.
