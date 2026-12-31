# ModuLinkr, identidad física y aislamiento

La identidad combina dirección numérica, UID de equipo, sesión de captura, catálogo y despliegue. Sirve para distinguir dispositivos, conservar el significado de las muestras y bloquear asignaciones incompatibles.

## 1. Identificadores

| Identificador | Función |
| --- | --- |
| ID de nodo | Dirección de 1 a 254. Puede repetirse en despliegues distintos, pero no entre equipos activos del mismo despliegue. |
| 255 | Dirección del gateway; 0 es broadcast. |
| UID | Identidad de 6 bytes, representada con 12 caracteres hexadecimales minúsculos y distinta de cero. |
| `deployment_id` | UID del gateway autoritativo utilizado como ámbito de red y datos en el modelo vigente de un gateway por despliegue. |
| `boot_id` | Sesión persistida del origen. Cambia al arrancar y cuando el código necesita evitar reutilizar identidad de captura. |
| `catalog_tag` | Primeros 8 bytes de SHA-256 del catálogo binario. Identifica la definición de las medidas y acciones. |
| Identidad de muestra | `(origin, device_uid, boot_id, ts, seq)` dentro de un despliegue. |

El nodo obtiene su UID de la identidad del ESP32. El gateway deriva el suyo, por orden, del número de serie de la máquina, UUID de plataforma o `machine-id`; si ninguno está disponible, conserva un UID generado en SQLite. Por ello, clonar también la identidad del sistema operativo puede impedir distinguir dos gateways en esa última vía. El UID es un identificador, no una credencial individual.

El despliegue identifica el ámbito de los datos y de los permisos de una instalación. Cada despliegue tiene [un único Gateway](../../docs/adr/014-single-gateway.md) y un Servidor dedicado. El UID de ese Gateway determina el valor de `deployment_id`, los temas MQTT y el esquema de PostgreSQL.

La radio utiliza exclusivamente el formato 4.0, con cabecera de 48 bytes. Las configuraciones nuevas utilizan el [esquema 3.8](node-config.md). Los mensajes MQTT utilizan JSON 4.0 en `modulinkr/v2`. Son versiones de contratos diferentes. El formato de radio se describe en [`frame-format.md`](frame-format.md#cabecera).

## 2. Asignación y conflicto

El comisionamiento por USB obtiene un HELLO reciente, lee el UID y reserva el ID en una transacción del gateway. La reserva permanece aunque el equipo esté apagado. Un archivo de otro despliegue se rechaza en ese flujo. La transferencia remota conserva el ID y el despliegue del destino.

Si aparece otro UID con una dirección ya vinculada, el gateway registra una incidencia persistente y bloquea esa asignación. Las tramas conflictivas se apartan en cuarentena; el contenido binario se representa por hash para no copiar configuraciones con secretos. Reiniciar el servicio o leer la notificación no resuelve el conflicto.

La resolución identifica el equipo que se conserva y registra el motivo. Se retira su estado operativo anterior y se exige nueva evidencia, incluido el catálogo. Si el duplicado vuelve a emitir, reaparece el bloqueo. El nodo también conserva en memoria los conflictos observados durante su ejecución; después de retirar la causa puede requerir reinicio para limpiar esa detección local.

Un conflicto de autoridad en 255 bloquea las operaciones de la red. El nodo conserva en NVS el UID de gateway aprendido o configurado, y rechaza una autoridad diferente. No se descubre un equipo apagado que nunca se haya observado, ni se distingue a dos emisores que declaren exactamente el mismo UID.

## 3. Sesiones y confirmaciones

El nodo reserva la sesión en NVS antes de transmitir. La renueva al reiniciar, al volver la secuencia de 16 bits y ante retroceso del reloj de captura. El contador de cifrado tiene 24 bits; al agotarlo se reserva otra sesión. Si no se puede persistir, no se considera preparada la identidad para emitir.

El gateway conserva sus sesiones de radio en `.modulinkr-radio-sessions.sqlite`, junto al buffer, pero separado de sus restauraciones. Cada inicio del servicio reserva una sesión. El contador de transmisión no puede superar `0xFFFFFF`; el gateway rechaza nuevas reservas de nonce cuando se agota esa sesión.

El ACK de telemetría incorpora secuencia, sesión y timestamp de captura, y su cabecera identifica el destino físico. El nodo contrasta esos datos con la muestra pendiente. Un ACK atrasado de otra sesión no libera una muestra nueva que reutilice la secuencia.

La programación USB del nodo conserva la partición NVS según la geometría comprobada de la imagen. Mantener NVS es necesario para conservar sesiones y autoridad de red. Un borrado o una restauración que haga retroceder estos contadores permite reutilizar nonces; antes de volver a operar con contadores reiniciados se requiere renovar la clave compartida de la red.

## 4. Protección criptográfica y límites

Con seguridad activada, AES-CCM utiliza como nonce el UID del transmisor del salto, su sesión y su contador. Se autentican los 48 bytes de cabecera y el timestamp de seguridad. El payload se cifra con la clave compartida de la red. Cada relé descifra y vuelve a cifrar al modificar el salto; no es un túnel opaco extremo a extremo entre origen y gateway.

Un UID conflictivo se puede detectar, pero no se demuestra autenticidad individual frente a alguien que conoce la clave compartida y declara otro UID. Con seguridad desactivada, la identidad anunciada tampoco tiene protección criptográfica.

No existe una ventana general del receptor que rechace todo contador ya visto. Se comprueba frescura temporal de determinados controles al consumirlos, como ACK, WELCOME, BEACON y ofertas de supernodo, con tolerancia de 300 s cuando procede. La recuperación del reloj puede admitir el tercer beacon obsoleto consecutivo. Estas comprobaciones y la deduplicación de muestras no equivalen a protección universal frente a repetición; una trama capturada puede retransmitirse sin conocer la clave. El detalle está en [`frame-format.md`](frame-format.md#seguridad).

## 5. Catálogo e histórico

Cada muestra conserva el UID, la sesión y la huella del catálogo con el que se capturó. El gateway almacena versiones por equipo y huella, y el consumidor asocia cada versión con sus canales. Un cambio de configuración no debe reinterpretar el backlog como si se hubiera capturado con la definición nueva.

El catálogo incluye las definiciones semánticas Modbus, además de nombres, unidades y acciones. Los fragmentos celulares se reensamblan y se comprueba su huella. El catálogo completo recibido por MQTT se valida semánticamente; ese JSON no contiene necesariamente el binario original con el que repetir el hash. La misma huella con lecturas diferentes genera conflicto.

En PostgreSQL se conserva la primera muestra de una identidad. Otra recepción con valores o catálogo incompatibles registra `sample_conflict`; valores numéricos próximos se comparan con tolerancia. La vía de la primera muestra guardada permanece como `lora` o `nbiot`, sin generar un historial de cada recepción.

El buffer LoRa compara la huella del catálogo, los valores y los estados de lectura de cada captura. Una copia recibida por otro recorrido se reconoce como duplicado y puede aportar una nueva observación de ruta. Un cambio de contenido se conserva en cuarentena. Existe una diferencia de catálogo: el nodo permite cero lecturas y repeticiones de ID entre dispositivos distintos, mientras el consumidor exige de una a ocho lecturas con IDs únicos en todo el catálogo.

## 6. MQTT y operaciones remotas

Los temas incluyen `deployment_id` y los datos PostgreSQL se separan en esquemas `ml_<UID>` en el modelo vigente. Los clientes MQTT del gateway se identifican por UID; las sondas utilizan identificadores independientes. El consumidor mantiene una sesión persistente y confirma después de procesar y guardar.

La petición celular de una escritura exige `destination_uid` del supernodo y `target_uid` del ejecutor, además del despliegue. El receptor comprueba ambas identidades antes de ejecutar o reenviar. El servicio bloquea operaciones para asignaciones en conflicto.

Las comprobaciones de recepción no son idénticas en todos los mensajes:

| Camino | Comprobación actual |
| --- | --- |
| Telemetría celular recibida por el gateway | Observa UID y sesión del publicador y del origen. |
| Telemetría recibida por el consumidor PostgreSQL | Valida despliegue, identidad de muestra y catálogo; obtiene la vía del ID del tema, sin contrastar el UID del publicador. |
| Respuesta celular de configuración | Comprueba UID del destino, UID del publicador, token y operación. |
| Respuesta celular de escritura | Correlaciona ID, origen, huella y publicador numérico; no contrasta el UID y la sesión incluidos en ese sobre. |

Estas diferencias delimitan la protección implementada. La autenticación y los permisos del broker deben impedir que otros clientes publiquen mensajes ajenos. El [controlador del SIM7028](../../nodo/src/nbiot.cpp) exige la CA del servidor, el certificado cliente y su clave para configurar TLS mutuo. Si falla la configuración, se interrumpe el inicio de MQTT. El cifrado del enlace por sí solo no acredita la identidad del broker. La comprobación del nombre del servidor por el módem requiere verificación en el equipo.

El Gateway consulta la [API del Servidor](../../server/api/README.md) por HTTPS con TLS mutuo en el puerto 443, sin acceso SQL remoto ni VPN obligatoria. Cada Gateway genera su clave localmente y utiliza un certificado cliente independiente. El Servidor vincula la huella con el UID, la finalidad y el despliegue. La autorización se comprueba en cada petición. La revocación del certificado impide seguir utilizándolo para acceder a la API.

La autoridad intermedia del Servidor firma las solicitudes de su despliegue. La clave raíz se custodia fuera de línea. Durante el alta USB de un supernodo, el ESP32 genera o recupera su clave y entrega únicamente la CSR pública al Gateway. El Gateway vincula la solicitud a la identidad física y a la sesión humana. Un UID anunciado o un `client_id` distinto no autorizan la emisión. Cada supernodo conserva su identidad MQTT fuera del JSON de configuración. El [ciclo de vida de los certificados](../../server/api/certificate-lifecycle.md) distingue la emisión, la instalación en el SIM7028 y la conexión comprobada, y detalla la renovación, la revocación y la recuperación.

El certificado MQTT autentica al publicador. La identificación del origen de una muestra LoRa en custodia conserva los límites de la clave compartida descritos en la sección 4.

## 7. Conservación de datos y verificación

La ingesta operativa requiere identidad. Se conservan el historial de mediciones, las versiones de catálogo, las copias de recuperación y las migraciones de almacenamiento aplicadas.

Las [pruebas de identidad del Gateway](../../gateway/pi-service/tests/test_physical_identity.py) y de [ingesta del Servidor](../../server/consumer/tests/test_physical_ingest.py) permiten comprobar conflictos, sesiones y cuarentena. La verificación en los equipos debe distinguir la duplicación de un número de nodo, el conflicto de identidad del Gateway, el reinicio con un conflicto abierto, su resolución, la recepción de muestras pendientes con un catálogo anterior y las operaciones por ambas vías. Los permisos efectivos del broker y la entrega física se comprueban en cada instalación.

La versión instalada se consulta en el dispositivo. Declarar una versión en el código o copiar una imagen al Gateway no demuestra que se haya instalado en los nodos.

## 8. Fuentes de implementación

La identidad del nodo reside en [`device_identity.cpp`](../../nodo/src/device_identity.cpp); la del gateway, en [`identity.py`](../../gateway/pi-service/identity.py). La reserva y resolución web utilizan [`identityapi.py`](../../gateway/pi-web/identityapi.py). La ingesta del consumidor está en [`identity_ingest.py`](../../server/consumer/identity_ingest.py). Los contratos asociados se describen en [`batch-format.md`](batch-format.md), [`commands-format.md`](commands-format.md) y [`node-config.md`](node-config.md).
