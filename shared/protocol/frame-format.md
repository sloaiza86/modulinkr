# ModuLinkr, protocolo de tramas LoRa

La ampliación de firmware `0x32`, `0x33` y `0x34` se especifica en [el contrato de distribución y reserva](firmware-network.md). Conserva la cabecera 4.0 y los límites de payload; incorpora controles autenticados, originales comunes y resultados de distribuidores.

Este documento describe la cabecera, los mensajes y los intercambios del protocolo LoRa P2P de ModuLinkr. Participan nodos, supernodos y el gateway. El enlace celular de un supernodo utiliza MQTT; las tramas descritas aquí corresponden al tramo LoRa.

La versión de radio vigente es **4.0**, representada por `0x40`, con cabecera de 48 bytes. El receptor admite ese valor exacto.

La lectura sigue este orden: [estructura común](#estructura), [tipos de mensaje](#tipos), [construcción de la red](#mesh), [registro y catálogo](#registro), [medidas y confirmaciones](#telemetria), [respaldo por supernodo](#supernodos), [diagnóstico](#diagnostico), [operaciones remotas](#operaciones), [firmware](#firmware) y [enlace interno del gateway](#serial). El [ejemplo completo](#ejemplo) permite comprobar los bytes de una medida y su interpretación.

## 1. Convenciones de lectura

Un byte, indicado como B, contiene ocho bits. Un offset es una posición contada desde cero. Los offsets de cabecera se cuentan desde el comienzo de la trama; los de cada mensaje, desde el comienzo de su payload, después de descifrarlo si corresponde.

`uint8`, `uint16`, `uint24` y `uint32` son enteros sin signo de 1, 2, 3 y 4 B. Los enteros multibyte y los valores `float32` y `float64` se transmiten en little-endian: el byte menos significativo va primero. Por ejemplo, la secuencia decimal 42 ocupa `2A 00`. Los UID y las huellas son secuencias de bytes; no se invierten para representarlos como texto hexadecimal.

Los tiempos `epoch`, `ts`, `expires` y `apply_at` se expresan en segundos Unix UTC, salvo indicación contraria. Los tiempos terminados en `_ms` se expresan en milisegundos. Un `string` del catálogo es un byte de longitud seguido por esa cantidad de bytes UTF-8, sin terminador. La longitud cuenta bytes, no caracteres.

El **payload** es el contenido específico del mensaje. La **cabecera** identifica emisor, destinatario, recorrido inmediato e identidad física. Un **relay** es un nodo que recibe y vuelve a transmitir. El **padre** es el vecino inmediato elegido para alcanzar al gateway; no tiene que ser el gateway ni un supernodo.

<a id="estructura"></a>
## 2. Estructura común e identidad

### 2.1 Versión y tamaños

`0x40` significa versión 4.0: el nibble alto contiene 4 y el bajo contiene 0. No identifica una medida ni un tipo de sensor. La versión de radio es independiente de la versión del JSON de configuración y de la versión del firmware. El nodo actual anuncia configuración `3.7` en su catálogo.

La trama de aplicación se entrega como contenido del paquete LoRa. El preámbulo, la cabecera física y el CRC físico de la radio no forman parte de los offsets de este documento.

| Seguridad | Orden de los bloques transmitidos | Tamaño total |
| --- | --- | --- |
| Desactivada | Cabecera, payload en claro, CRC-16 | `48 + N + 2 = 50 + N` B |
| Activada | Cabecera, `sec_ts`, payload cifrado, MIC, CRC-16 | `48 + 4 + N + 4 + 2 = 58 + N` B |

`N` es `payload_length`. El cifrado conserva esa longitud. Los 4 B de `sec_ts` y los 4 B del MIC no se suman a `payload_length`.

El nodo limita el payload a 192 B sin seguridad y 184 B con seguridad. En ambos casos la trama completa cabe en el presupuesto de 242 B utilizado por la implementación. La salida del Pi conserva el límite de 184 B incluso sin cifrado. Estos son límites del software del proyecto; no son una tabla de máximos de LoRaWAN por factor de dispersión.

<a id="cabecera"></a>
### 2.2 Cabecera de 48 bytes

| Bytes | Tamaño | Campo del código | Significado |
| --- | --- | --- | --- |
| 0 | 1 B | `schema_version` | `0x40`, versión de radio 4.0. |
| 1 | 1 B | `network_id` | Red lógica, configurada entre 1 y 254. |
| 2 | 1 B | `hop_src` | Nodo que transmite este salto. |
| 3 | 1 B | `hop_dst` | Vecino que debe recibir este salto; 0 para broadcast. |
| 4 | 1 B | `origin_id` | Dirección del creador del mensaje. |
| 5 | 1 B | `dest_id` | Destinatario final; 0 para broadcast. |
| 6-7 | 2 B | `seq` | Secuencia del origen. |
| 8 | 1 B | `frame_type` | Tipo de mensaje de la tabla de la sección 3. |
| 9 | 1 B | `ttl` | Presupuesto de reenvío. Cada relay lo reduce. |
| 10 | 1 B | `payload_length` | Bytes del payload, antes o después del cifrado. |
| 11-16 | 6 B | `origin_uid` | Identidad física del origen. |
| 17-22 | 6 B | `dest_uid` | Identidad física del destinatario final; seis ceros para broadcast. |
| 23-30 | 8 B | `catalog_tag` | Primeros ocho bytes del SHA-256 del catálogo del origen. El Pi usa cero en sus mensajes de control. |
| 31-34 | 4 B | `origin_boot` | Sesión del origen a la que pertenece el mensaje. |
| 35-40 | 6 B | `tx_uid` | Identidad física del transmisor de este salto. |
| 41-44 | 4 B | `tx_boot` | Sesión persistida del transmisor de este salto. |
| 45-47 | 3 B | `tx_counter` | Contador de construcción de tramas del transmisor. |

Sin seguridad, el payload comienza en el byte 48. Con seguridad, `sec_ts` ocupa 48-51 y el payload cifrado comienza en 52. El MIC ocupa los cuatro bytes siguientes al payload cifrado. Los dos últimos bytes son siempre el CRC-16, en little-endian.

<a id="direcciones"></a>
### 2.3 Direcciones, sesiones y secuencia

| Dirección | Uso |
| --- | --- |
| `0x00`, decimal 0 | Broadcast en los campos de destino. No es un nodo. |
| `0x01` a `0xFE`, decimal 1 a 254 | Nodos y supernodos. |
| `0xFF`, decimal 255 | Dirección lógica reservada del gateway. |

La dirección 255 designa al gateway, pero su UID identifica qué equipo ejerce ese papel. En el modelo vigente de un gateway autoritativo por despliegue, su UID se utiliza también como `deployment_id` en los mensajes MQTT. El `network_id` separa redes lógicas; por sí solo no autentica a un equipo.

`seq` no es un identificador globalmente único. El nodo comparte su contador entre medidas y mensajes de control, por lo que las medidas pueden presentar saltos de numeración. El registro `NODE_REGISTER` utiliza secuencia 0 fija. El contador ordinario comienza con 1 y puede envolver de 65535 a 0. Antes de ese desbordamiento, `nextSeq()` reserva una nueva sesión física. Un reintento de una medida conserva su secuencia, su sesión, su timestamp y su catálogo originales.

`origin_boot` tampoco equivale estrictamente al número de encendidos: la sesión se reserva al arrancar y puede renovarse durante la ejecución. También se renueva al detectar un retroceso de la hora de captura. La identidad almacenada de una muestra combina dirección del origen, UID, sesión, timestamp de captura y secuencia. La huella de catálogo permite interpretarla con la definición que existía al capturarla.

El nodo obtiene su UID del ESP32. La reserva de sesión se persiste antes de emitir; si falla, se impide la transmisión. El gateway conserva su identidad y las asignaciones entre direcciones y UID. Una segunda identidad para una dirección abre un conflicto persistente en el gateway; el silencio de un equipo no libera automáticamente su dirección. El nodo conserva el UID del gateway conocido y rechaza un segundo UID para la dirección 255.

### 2.4 Qué cambia al retransmitir

Un relay conserva origen, destinatario final, secuencia, UID de origen, UID de destino, sesión del origen y huella del catálogo. Reescribe `hop_src`, `hop_dst`, `ttl` y la identidad de transmisión, y recalcula la protección de la trama.

El payload ordinario se conserva. Existen cambios definidos por mensaje: el eco de un beacon actualiza distancia y padre; `TELEMETRY_ROUTE` añade al relay al recorrido observado; `SN_ROUTE_REQUEST` añade al relay al camino de búsqueda. Cuando crece el payload se actualiza su longitud.

El reenvío ordinario conserva `sec_ts`. Para `TELEMETRY_ROUTE`, `SN_ROUTE_REQUEST` y `SN_ROUTE_OFFER`, `buildAndSend()` lo actualiza y fuerza avance respecto al último valor de esos tipos en el transmisor. La unicidad del nonce actual depende de `tx_uid`, `tx_boot` y `tx_counter`, no de ese timestamp.

El reenvío genérico exige `ttl > 0` y transmite con `ttl - 1`. Un destinatario final puede consumir una trama recibida con TTL cero. Por tanto, el TTL inicial no debe interpretarse como la cantidad exacta de enlaces físicos de cualquier intercambio. El eco de beacon aplica una regla más restrictiva, descrita en la sección 4.1.

<a id="seguridad"></a>
### 2.5 CRC, cifrado y frescura

El CRC de aplicación utiliza el algoritmo CRC-16/Modbus: valor inicial `0xFFFF`, polinomio reflejado `0xA001`, procesamiento desde el bit menos significativo y sin XOR final. Se calcula sobre todos los bytes anteriores al CRC, incluidos cabecera, `sec_ts`, ciphertext y MIC cuando existen. El resultado se escribe primero por su byte bajo. El vector ASCII `123456789` produce `0x4B37`.

El CRC detecta errores de transmisión o manipulación accidental. Como cada relay puede cambiar la trama y recalcularlo, no constituye una prueba de integridad del mensaje original frente a un relay.

Con `transport.lora.security.enabled` activo se utiliza AES-128-CCM, con clave de red de 16 B y MIC de 4 B. La clave y la activación deben coincidir en nodos y Pi. No existe un indicador de seguridad dentro de la trama. El módulo de radio LoRa transporta bytes y no conoce la clave.

| Elemento criptográfico | Composición vigente |
| --- | --- |
| Nonce, 13 B | `tx_uid[6]`, `tx_boot[4]`, `tx_counter[3]`, exactamente los bytes 35-47. |
| AAD, 52 B | Cabecera completa de 48 B seguida de `sec_ts[4]`. |
| Texto cifrado | Payload completo de longitud `N`. |
| MIC, 4 B | Autenticación CCM de AAD y payload. |

Cada relay verifica y descifra el salto recibido, modifica lo necesario y vuelve a cifrar con su identidad de transmisión. La cabecera completa, incluidos el siguiente salto y el TTL, queda autenticada en cada emisión. Los relays comparten la clave y pueden leer el contenido; no existe confidencialidad frente a ellos ni una firma independiente del creador de la medida.

El nodo renueva su sesión al agotar el contador de 24 bits. El Pi detiene la construcción si agota el contador de su sesión. La reserva de sesión y el contador evitan depender del reloj para distinguir nonces. El receptor no utiliza `tx_counter` como una ventana general de rechazo de repeticiones.

`sec_ts` expresa normalmente la hora de construcción del sobre. Sin hora válida se utiliza un valor de sesión menor que `0x40000000`. La frescura se comprueba en el nodo consumidor para `ACK`, `WELCOME`, `BEACON`, `SN_OFFER` y `SN_ROUTE_OFFER`: se rechaza una diferencia absoluta mayor de 300 s cuando ambas partes tienen hora comparable. Los relays no aplican esa comprobación como consumidores del mensaje ajeno; cada receptor del beacon sí lo consume.

La comprobación se omite si el receptor carece de hora o `sec_ts` está en el rango inferior indicado. Si se reciben tres beacons autenticados consecutivos fuera de la ventana de frescura, sin otra trama admitida entre medias, el tercero puede llegar al consumidor para recuperar un reloj desfasado. La hora todavía debe cumplir las condiciones de la sección 4.4. El Atom conserva la referencia de orden en RAM hasta el siguiente arranque.

La frescura de 300 s no se aplica universalmente a los comandos. Las órdenes que necesitan caducidad o deduplicación incorporan sus propios identificadores y reglas. La telemetría puede llegar con retraso legítimo y se controla mediante su identidad y la custodia descrita en la sección 6.

<a id="tipos"></a>
## 3. Tipos de mensaje

`frame_type` ocupa un byte. La tabla reúne todos los identificadores declarados en `nodo/src/protocol.h`. La columna de uso distingue los mensajes utilizados por los flujos actuales de los que siguen presentes sin formar parte del descubrimiento habitual.

| Valor | Nombre | Contenido y uso actual |
| --- | --- | --- |
| `0x00` | `TELEMETRY` | Base de una medida sin recorrido. Los receptores la reconocen; el emisor habitual utiliza `0x25`. |
| `0x01` | `ACK` | Confirmación de una medida, incluida su sesión y hora de captura. |
| `0x02` | `HEARTBEAT` | Aire acumulado; el supernodo añade estado celular y MQTT. |
| `0x03` | `ALARM` | Aviso emitido al retroceder la hora de captura. |
| `0x04` | `NODE_REGISTER` | Fragmento del catálogo enviado al gateway. |
| `0x05` | `WELCOME` | Resultado del registro y hora del gateway. |
| `0x06` | `MODBUS_DEBUG` | Petición, respuesta y purga de una transacción Modbus. |
| `0x07` | `NODE_HEALTH` | Salud de la radio y contadores de recuperación. |
| `0x10` | `BEACON` | Distancia y padre del emisor, más hora del gateway. |
| `0x11` | `SN_REQUEST` | Solicitud directa conservada en el código; el cliente actual no la utiliza. |
| `0x12` | `SN_OFFER` | Respuesta directa conservada; el cliente actual la ignora. |
| `0x13` | `CONFIG_PUSH` | Fragmento de configuración enviado al nodo. |
| `0x14` | `CONFIG_ACK` | Mapa de fragmentos de configuración recibidos. |
| `0x15` | `CONFIG_COMMIT` | Comprobación y aplicación de la configuración completa. |
| `0x16` | `CONFIG_RESULT` | Resultado de la operación de configuración. |
| `0x17` | `CONFIG_GET` | Solicitud de lectura de la configuración. |
| `0x18` | `CONFIG_DATA` | Fragmento de configuración devuelto por el nodo. |
| `0x1B` | `FW_STATUS` | Aceptación o rechazo de una oferta dirigida de firmware. |
| `0x1C` | `FW_INSTALL` | Orden de instalar una imagen recibida. |
| `0x1D` | `FW_RESULT` | Rechazo inmediato de una orden de instalación. |
| `0x1E` | `QUIET` | Petición de retener transmisiones durante un intervalo. |
| `0x1F` | `FW_BCAST_OFFER` | Anuncio de imagen y parámetros de fragmentación y reparación. |
| `0x20` | `FW_BCAST_DATA` | Fragmento original o mezcla de reparación de firmware. |
| `0x21` | `FW_BCAST_POLL` | Consulta del mapa de originales recibidos. |
| `0x22` | `FW_BCAST_MAP` | Parte del mapa de recepción de firmware. |
| `0x23` | `NODE_PING` | Consulta de disponibilidad para una operación. |
| `0x24` | `NODE_PONG` | Respuesta de disponibilidad y motivo de ocupación. |
| `0x25` | `TELEMETRY_ROUTE` | Medida con recorrido observado y, en custodia, camino seleccionado. |
| `0x26` | `SN_ROUTE_REQUEST` | Búsqueda actual de supernodo por uno o varios enlaces. |
| `0x27` | `SN_ROUTE_OFFER` | Oferta correlacionada con la búsqueda y su recorrido completo. |
| `0x28` | `NODE_MAINTENANCE` | Reinicio o puesta a cero de contadores de salud. |
| `0x29` | `NODE_MAINTENANCE_RESULT` | Resultado de mantenimiento y contadores. |
| `0x2A` | `FW_REPORT` | Informe persistente de recepción, verificación, instalación o arranque. |
| `0x2B` | `FW_REPORT_ACK` | Acuse del informe de firmware guardado por el gateway. |
| `0x2C` | `MODBUS_WRITE` | Ejecución de una escritura declarada en el catálogo local. |
| `0x2D` | `MODBUS_WRITE_RESULT` | Resultado de esa escritura. |
| `0x2E` | `CONFIG_ROUTE` | Petición de configuración transportada desde un supernodo. |
| `0x2F` | `CONFIG_ROUTE_RESULT` | Respuesta de configuración por el recorrido inverso. |
| `0x30` | `CATALOG_ROUTE` | Fragmento de catálogo entregado mediante supernodo. |
| `0x31` | `CATALOG_ROUTE_ACK` | Confirmación de publicación MQTT de ese fragmento. |
| `0x32` | `FW_NETWORK_CONTROL` | Control autenticado de distribución y reserva de firmware. |
| `0x33` | `FW_NETWORK_DATA` | Fragmento compartido de firmware. |
| `0x34` | `FW_NETWORK_RESULT` | Resultado autenticado de distribución. |
| `0x35` | `MODBUS_RAW` | Solicitud Modbus RTU fragmentada. |
| `0x36` | `MODBUS_RAW_RESULT` | Respuesta Modbus RTU fragmentada. |
| `0x37` | `MODBUS_RAW_QUERY` | Consulta del gateway al Atom sobre la entrega de la solicitud o su resultado en LoRa directo a SF7. |
| `0x38` | `MODBUS_RAW_READY` | El Atom informa los fragmentos de solicitud recibidos y concede un turno para un fragmento pendiente. |
| `0x39` | `NODE_REPLACEMENT` | Prueba de enlace y relevo del titular de una ficha de nodo. |
| `0x3A` | `GATEWAY_RECOVERY` | Revinculación firmada de un Atom al Gateway sustituto. |

No hay tipos en el aire en `0x08` a `0x0F`, `0x19`, `0x1A` ni desde `0x3B`. Los tipos de custodia se intercambian entre nodos.

<a id="mesh"></a>
## 4. Construcción y mantenimiento de la red

La ruta normal al gateway forma un árbol. Cada nodo elige un padre de entre los vecinos que anuncian camino al gateway. Para subir una medida utiliza ese padre; los relays repiten la decisión con su propio padre. El retorno utiliza las rutas inversas aprendidas del tráfico ascendente.

<a id="beacon"></a>
### 4.1 BEACON

El Pi origina `BEACON`, tipo `0x10`, cada `MODULINKR_BEACON_S`, cuyo valor predeterminado es 30 s. La cabecera lleva origen 255, destino 0 y salto de destino 0. En el primer salto, `hop_src` también es 255.

| Offset de payload | Tamaño | Campo | Interpretación |
| --- | --- | --- | --- |
| 0 | 1 B | `hop_count` | Distancia al gateway del transmisor de este salto. El gateway anuncia 0. |
| 1 | 1 B | `parent_id` | Padre del transmisor. El gateway anuncia 0. |
| 2 | 1 B | `flags` | Actualmente 0. No anuncia capacidad NB-IoT. |
| 3-6 | 4 B | `epoch` | Hora del gateway, o 0 si no dispone de hora sincronizada. |

El relé conserva el UID, la sesión, la secuencia y el `epoch` del gateway que originó el anuncio. Declara su propia distancia y su padre, reduce el TTL en uno y, con cifrado activo, utiliza un nonce de su propia sesión de transmisión. Un beacon recibido de un vecino puede anunciar varios saltos hasta la raíz. La trama describe ese salto y omite la cadena completa de nodos y la lista de supernodos.

Los anuncios válidos de los vecinos alimentan la elección de padre. Si `mesh.relay_enabled` está activado, el Atom programa el eco de un anuncio que recibió del padre elegido con TTL de al menos 2. Espera entre 100 y 400 ms. Un anuncio más reciente que cumpla esas condiciones sustituye al pendiente y reinicia esa espera. Al vencerla se comprueba que el padre sigue siendo el mismo. Un nodo con reenvío desactivado sigue usando beacons para elegir padre y obtener hora. Los turnos de registro de los perfiles lentos se describen en la sección 5.1.

La secuencia de la raíz tiene 16 bits. Dentro de una misma sesión se acepta para eco un avance de 1 a 32767 posiciones, incluido el paso de 65535 a 0. Una nueva sesión de la misma raíz inicia otra referencia. Las sesiones anteriores y las copias de la última secuencia se descartan para el reenvío. Tras más de 300 s desde el último anuncio seleccionado, una secuencia cuyo orden resulte ambiguo puede recuperarse con dos anuncios que avancen, recibidos en instantes distintos con hasta 300 s de separación. Si las marcas de hora se pueden comparar, cada una debe ser posterior a la del último anuncio seleccionado. La sincronización del reloj sigue las reglas de la sección 4.4.

El `epoch` no incorpora compensación por la demora de los relays. El retraso de sincronización depende del tiempo en aire, la espera aleatoria y la profundidad del recorrido; no se garantiza que sea inferior a un segundo.

### 4.2 Elección y pérdida del padre

La tabla del nodo admite ocho vecinos. Un candidato debe conservar vigencia, superar `parent_min_rssi` y no anunciar al propio nodo como padre. Entre candidatos se prefiere menor distancia al gateway; si empatan, mayor RSSI. El cambio desde un padre todavía válido requiere menos saltos o, con los mismos saltos, una mejora de al menos `parent_hysteresis_db`.

El nodo pierde un padre por caducidad o por acumular `parent_missed_frames` entregas fallidas después de sus reintentos. También puede sustituirlo cuando su anuncio deja de cumplir los criterios de elección. Tras descartarlo se intenta otro vecino elegible antes de quedar sin ruta.

`beacon_timeout_ms` mide la antigüedad de la evidencia del vecino, no exclusivamente el tiempo desde su último beacon. Una trama aceptada de un vecino ya conocido refresca su vigencia mediante `notePeerAlive()`. Esa recepción no crea un vecino nuevo ni aporta una nueva distancia al gateway.

La exclusión de un vecino que anuncia al propio nodo como padre evita la dependencia mutua inmediata. No demuestra por sí sola que cualquier combinación de anuncios atrasados sea libre de ciclos. La telemetría con recorrido añade comprobaciones explícitas de repetición de nodos.

### 4.3 Rutas inversas y reenvío

Al recibir tráfico ascendente dirigido a él, un relay aprende el par `(origen, vecino anterior)`. La tabla admite ocho entradas, con caducidad de diez minutos. Al llenarse se sustituye una entrada antigua. El gateway aprende su siguiente salto hacia el origen del tráfico que efectivamente le llega como salto y destinatario final.

Un ACK o un comando descendente utiliza esa información. Si el relay carece de ruta inversa, tiene el reenvío desactivado o recibe TTL cero para un mensaje ajeno, lo descarta. El transmisor inicial detecta la ausencia de respuesta por el plazo de la operación.

El reenvío ordinario no confirma cada enlace. Los reintentos de telemetría se pueden retransmitir aunque ya se hayan visto, porque el ACK anterior pudo perderse. Los mensajes con camino explícito comprueban además que el salto anterior y el siguiente coincidan con ese camino.

<a id="hora"></a>
### 4.4 Hora y arranque

El Pi anuncia hora en `BEACON` y `WELCOME` cuando su reloj está sincronizado. El Atom acepta una referencia de hora del gateway por su padre seleccionado. Un `epoch` nulo, una sesión anterior o la copia de una referencia ya aceptada conservan el reloj vigente. La oferta de un supernodo puede dar la primera hora y el propio supernodo dispone también de NTP por módem.

El gateway numera los dos tipos de trama con un único contador de secuencia de 16 bits por sesión. Tras más de 300 s sin una referencia aceptada, la secuencia puede resultar ambigua. El orden se recupera con dos marcas de esa sesión posteriores a la última hora conocida, con secuencia y hora crecientes. Deben recibirse en instantes distintos dentro de 300 s y los intervalos de origen y recepción deben diferir como máximo en 300 s.

Si las marcas de origen avanzan pero una llega por detrás del reloj local, el Atom absorbe un segundo de diferencia por cada cuatro segundos transcurridos. Si retrocede la propia hora de generación entre referencias ordenadas de la misma sesión, aplica la corrección de inmediato. Una captura anterior a la precedente obliga a reservar nueva sesión (sección 8.4).

No se captura telemetría sin reloj sincronizado. Con una ruta normal, el registro mediante `WELCOME` habilita el muestreo. La operación autónoma sin gateway utiliza `gateway_wait_ms`, con valor predeterminado de 90000 ms, y exige igualmente hora válida. Una vez habilitado el muestreo, perder al padre no lo detiene: las muestras se retienen para su entrega posterior.

La búsqueda inicial de supernodo tiene una condición adicional descrita en la sección 7.1: una outbox con muestras pendientes puede provocar una búsqueda antes de agotar la espera utilizada para obtener hora al arrancar.

<a id="registro"></a>
## 5. Registro y catálogo

El catálogo explica qué representa cada posición de una medida y qué operaciones declara el nodo. No sustituye al JSON de configuración completo. El registro normal consta de fragmentos `NODE_REGISTER` y una respuesta `WELCOME` cuando el gateway ha reensamblado y aceptado el catálogo.

### 5.1 NODE_REGISTER y WELCOME

`NODE_REGISTER`, tipo `0x04`, utiliza destino final 255, siguiente salto igual al padre y `seq = 0`. Su payload es:

| Offset | Tamaño | Campo |
| --- | --- | --- |
| 0 | 1 B | `frag_idx`, índice desde cero. |
| 1 | 1 B | `frag_total`, número de fragmentos. |
| 2 | 1-182 B | Bytes del catálogo. |

El catálogo admite 2048 B. El nodo usa fragmentos de hasta 182 B tanto con seguridad activa como desactivada, reservando dos bytes dentro del límite seguro de 184 B. Un catálogo máximo requiere doce fragmentos. El gateway agrupa por origen, UID, sesión y huella. Una ronda incompatible se descarta para que el origen pueda repetirla. Antes de registrar al nodo, el gateway concatena los fragmentos por índice y comprueba el contenido, la huella y la dirección declarada.

El Atom mantiene un fragmento propio pendiente. `TXP2P DONE` confirma su emisión y abre la espera antes de la siguiente parte, de al menos 1 s. Una escritura rechazada conserva el índice. Tras el último fragmento se espera el `WELCOME`. Al repetir la ronda se toma el mayor plazo entre la escucha pendiente y la espera creciente de 5 a 60 s, más un margen aleatorio de hasta 499 ms aplicado a esta última.

Se considera lento el perfil donde una trama de 242 B ocupa más de 1 s. Los turnos dependen del padre seleccionado.

| Padre | Inicio de un fragmento propio en perfil lento |
| --- | --- |
| Gateway | El Atom estima el periodo a partir de beacons recibidos directamente de la raíz. Con una sola referencia permite salir en sus primeros 1400 ms. Con el periodo medido reserva espacio para el fragmento, el siguiente beacon y 800 ms de margen. Si esa suma supera o iguala el periodo, vuelve a intentar al comienzo del ciclo. Tras dos periodos sin referencia, una parte propia todavía puede salir si termina antes del tercer anuncio previsto. El Atom deja libre esa última ventana cuando el periodo está medido y permite una salida útil. Si tampoco recibe ese anuncio, vuelve a admitir el envío ordinario 800 ms después de su final previsto. Las partes reenviadas recuperan el envío ordinario tras dos periodos. |
| Relé | Cada eco nuevo del padre abre una oportunidad de menos de 1 s para iniciar una parte elegible. Se conservan las esperas de ronda y de `WELCOME`. Si el Atom también reenvía, cede una oportunidad a los hijos tras un turno propio cuando conoce un descendiente, o tras dos si todavía no conoce ninguno. Si deja de recibir ecos de ese padre durante más de dos periodos estimados más 1500 ms, recupera el régimen ordinario mientras conserve ruta. |

En SF12 directo, cada Atom sortea una espera antes de enviar cada parte propia del catálogo. La espera inicial va de 0 a 800 ms y se acorta si se acerca el siguiente anuncio. Si el Atom ha oído una parte de otro catálogo directo en los dos últimos periodos, o acaba de completar una ronda propia, el mismo sorteo puede elegir una salida posterior. Para ello se debe conocer el periodo y debe quedar tiempo para una parte completa, la respuesta del Gateway y el margen de la radio. Al vencer la espera se vuelve a comprobar que la parte cabe en el turno y que la radio está disponible. El RAK comprueba la actividad del canal al transmitir.

Un Atom que ofrece reenvío y está recuperando su propio registro puede aprovechar los primeros 75 ms de un anuncio nuevo de la raíz. El sorteo vence antes del eco local, cuyo primer instante posible es a los 100 ms. Si en ese periodo caben la parte propia, el eco, la escucha del hijo y el siguiente anuncio, la recuperación puede aprovechar cada referencia nueva. En periodos más cortos se alterna esa prioridad entre referencias sucesivas. La escucha ya abierta para un hijo y las guardas de ACK, WELCOME y reintento por CAD conservan sus plazos.

Si el Atom pierde la ruta entre dos partes ya puede haber fragmentos guardados en el Gateway. En un enlace lento con seguridad activa, el Atom conserva en RAM el índice siguiente si había recibido un anuncio autenticado de ese padre durante la ronda. Si el padre es un relé, también puede conservar el índice cuando el RAK ha rechazado la parte por canal ocupado y aún espera para reintentarlo. En ese caso cancela ese intento local. Una emisión de resultado incierto obliga a empezar desde la primera parte.

Para retomar el índice debe llegar un anuncio del mismo padre antes de que transcurran 60 s o `beacon_timeout_ms` desde la pérdida, lo que ocurra primero. El Atom debe procesarlo en menos de 1 s desde su recepción. En directo se comprueban el UID y la sesión del Gateway tanto en el origen como en el último salto. En un eco se comprueban la identidad y la sesión del Gateway en el origen y las del relé en el último salto. La secuencia de la raíz debe avanzar respecto de la última aceptada, incluido el paso de 65535 a 0. Una copia repetida o anterior se descarta mientras se espera el anuncio nuevo.

El Atom debe conservar su UID, su sesión y la huella del catálogo. Si solo recupera la ruta a partir de la tabla de vecinos, la ronda empieza por la primera parte. Un cambio de padre, de identidad o de sesión, la reinicialización de la radio o la reconfiguración de su seguridad invalidan el índice guardado. El `WELCOME` propio cierra esa espera. La reanudación conserva los vencimientos de configuración y de firmware y la cuenta de reintentos.

En ambos casos, una transmisión en vuelo o una guarda activa mantiene ocupado el transmisor. Los cálculos de periodo orientan al Atom con los beacons que oye. Otros nodos pueden ocupar el mismo canal.

En un perfil lento, un relé ya registrado con la raíz como padre reserva una posición para una parte del catálogo recibida de un hijo. Al iniciar el reenvío calcula si caben el aire de esa parte con su longitud y cifrado reales, el próximo beacon y 800 ms de margen. Si el anuncio previsto se retrasa, espera a recibirlo. Tras dos periodos desde el último beacon admite de nuevo el envío ordinario. Una segunda parte no desplaza a la retenida. Mientras ésta espera pueden salir los controles de protocolo, incluidos `WELCOME` y Modbus RAW. El relé aplaza los ecos nuevos, descarta los caducados y conserva las guardas de ACK, RAW y mantenimiento. Ante `BUSY` libera el transmisor, conserva el fragmento y revisa otra vez la ventana al reintentar.

El origen deja para el `WELCOME` su tiempo de aire más 500 ms. En primera ronda lo espera tras el último fragmento. En recuperación lo espera tras cada parte porque cualquier índice puede completar el catálogo. Una demora del reenvío hasta otro beacon puede agotar esa espera y dar lugar a otra ronda. En un perfil lento con relé, reserva además el aire del fragmento más 1500 ms por enlace de subida pendiente y calcula el regreso del `WELCOME` por todos los enlaces.

En un perfil lento, el relé reserva la radio para recibir una parte del hijo a partir del `TXP2P DONE` del eco o de la parte anterior que reenvió. Esta guarda dura el aire de 242 B más 1800 ms. La escucha previa de los anuncios de raíz se detalla en [selección de padre y difusión](mac.md#45-selección-de-padre-y-difusión). Si acaba de reenviar la parte directamente al gateway añade 1500 ms más dos veces la suma del aire del `WELCOME` y 500 ms. Para SF12, 125 kHz y AES-CCM se calculan 10,492 s después del eco y 18,580 s tras ese último reenvío. Otra parte admitida para reenvío o la respuesta del gateway al hijo puede ocupar el turno. Las guardas independientes se mantienen. La prioridad de una muestra y su ACK se describe en [reintentos de telemetría](mac.md#44-reintentos-de-telemetría).

La configuración y la imagen de firmware tienen plazos de prueba independientes, inicialmente de 240 s. En un perfil lento, el cálculo por aire suma al plazo inicial el doble del tiempo de aire de 242 B por enlace y por parte emitida hasta el índice actual. Este cálculo tiene un tope de 480 s desde el arranque y es el que se aplica a la imagen de firmware.

En la prueba de configuración, cada índice nuevo cuenta al recibir `TXP2P DONE` antes del vencimiento. Tras emitir el catálogo entero, si la ruta de recuperación pasa por un relé y siguen llegando ecos del padre, puede contar otra vuelta en orden, desde el primer índice hasta el último. Un índice ya acreditado en esa vuelta, una emisión fallida o un cambio de padre no reinician la cuenta. En el recorrido por relé, el plazo por turnos suma a los 240 s iniciales una oportunidad por índice acreditado entre las dos vueltas. Cada oportunidad vale el periodo observado entre ecos, con un mínimo de 60 s. Se toma el mayor entre el plazo por turnos y el calculado por aire, con una ampliación máxima hasta 240 s después del último avance. Con siete partes y oportunidades de 60 s, la primera vuelta puede llevar el vencimiento a 660 s desde el arranque y los dos primeros índices de recuperación, a 720 y 780 s.

En el enlace directo, el Atom puede reservar una vuelta adicional de registro al recibir `TXP2P DONE` de la última parte antes de que venza el plazo de configuración. Debe conservar el UID, la sesión y la huella del catálogo del Atom, así como el UID y la sesión del gateway, desde la primera parte de esa vuelta. El Atom debe haber oído un beacon directo de esa sesión del gateway. Usa el periodo observado entre beacons o la estimación inicial de 30 s si solo dispone de una referencia.

La ampliación directa se concede una sola vez por prueba de configuración. Al plazo por aire del catálogo completo se suma un periodo por parte, hasta 240 s adicionales incluida la espera del último `WELCOME`. Para esa respuesta se reserva el mayor entre 1 s y el aire del `WELCOME` más 500 ms. Con seis partes, SF12, 125 kHz y un periodo de 30 s, el plazo por aire es de 344,304 s desde el arranque y la ampliación lo lleva a 524,304 s. Las repeticiones posteriores conservan ese plazo. Si una parte de recuperación termina de emitirse justo antes del vencimiento, puede completarse la escucha de la respuesta. El límite absoluto se cuenta desde el arranque y equivale al plazo por aire del catálogo completo más 240 s, es decir, 584,304 s para esas seis partes.

Si se confirma localmente la emisión antes de vencer el plazo de configuración y esa parte espera un `WELCOME` por relé, se conserva el tiempo previsto para completar el reenvío y recibir la respuesta de vuelta. Esto se aplica a la última parte de la vuelta inicial y a cada parte de recuperación. Una emisión durante ese margen adicional ya no puede prolongarlo. Al vencer el mayor de los dos plazos, el de configuración y el de retorno, se restaura la configuración anterior si sigue faltando la confirmación de conectividad. La prueba de firmware mantiene su propio plazo por aire.

El Pi reensambla índices fuera de orden y renueva el plazo de inactividad con cada índice nuevo. Para una ronda lenta incluye el tiempo de todos los enlaces, la espera de `WELCOME`, los tres reintentos locales por CAD, una serie local fallida adicional y hasta 60,5 s entre rondas. El límite total se fija con la primera parte en el doble del plazo inicial de inactividad. Las copias repetidas conservan ambos vencimientos. Una sesión anterior del mismo equipo no sustituye un catálogo más reciente. El `WELCOME` confirma el catálogo completo.

Si el último fragmento llegó por un relé en un perfil lento y el catálogo se aceptó, el Pi guarda en RAM una copia de sus fragmentos, hasta 2048 B por origen. Si después recibe otra parte por un relé, puede responder `WELCOME` hacia ese último vecino sin repetir el alta. Para ello deben coincidir el UID, la sesión, la huella, el número de partes y los bytes del índice recibido. El catálogo almacenado debe seguir correspondiendo a esa identidad y no debe haber un reensamblado en curso para el origen. Esta respuesta conserva el catálogo y el contador de registros.

La copia vence al cumplirse el plazo de inactividad contado desde la última parte nueva del registro completo. Una repetición no amplía su vigencia. Reiniciar el servicio o cambiar de red, clave, frecuencia, SF o ancho de banda descarta la copia. Después se aplican las reglas de reensamblado completo. Entre intentos de respuesta se espera el mayor de dos plazos, `MODULINKR_ACK_WINDOW_S` y dos veces la suma del aire de un `WELCOME` y 500 ms. El [turno de reenvío del relé](mac.md#46-presupuesto-y-prioridad-del-gateway) también se aplica al `WELCOME` repetido.

`WELCOME`, tipo `0x05`, lleva `epoch:uint32` en offsets 0-3 y `status:uint8` en 4. El nodo acepta el registro con resultado 0. El resultado 2 indica incompatibilidad y el 4, error de decodificación. La aceptación del registro y la actualización de la hora se evalúan por separado. Un `epoch` nulo o una referencia ya superada no cambia el reloj.

<a id="catalogo"></a>
### 5.2 Contenido del catálogo reensamblado

El serializador `buildCatalog()` escribe los siguientes bloques, en este orden. Los índices de dispositivo y de lectura comienzan en cero. Las lecturas y escrituras se aplanan recorriendo los dispositivos y, dentro de cada uno, sus entradas configuradas.

| Orden | Contenido |
| --- | --- |
| 1 | `fw_version:string`, `node_name:string`. |
| 2 | `n_reads:uint8`; por cada lectura: `id:string`, `name:string`, `unit:string`. |
| 3 | `n_writes:uint8`; por cada escritura: `id:string`, `name:string`, `unit:string`. |
| 4 | `schemas:string`, actualmente `3.7`; clase como byte ASCII `A` o `C`. |
| 5 | Marcador `0x57`, versión 1, cantidad de escrituras; descriptores de capacidad de escritura. |
| 6 | Marcador `0x55`, versión 1, cantidad de escrituras; descriptores de operaciones y presentación. |
| 7 | Marcador `0x49`, seguido por el ID lógico del nodo, un byte. |
| 8 | Marcador `0x52`, versión 1, cantidad de lecturas; descriptores semánticos de medida. |
| 9 | JSON compacto de ubicación, longitud `uint16` little-endian y pie `0x4C 0x01`; `null` cuando no está configurada. |

La ubicación ocupa hasta 512 B de JSON y forma parte de la huella y del límite de 2048 B. El pie permite separar el bloque sin buscar marcadores dentro de cadenas. La semántica se describe en [geographic-location.md](geographic-location.md).

Los marcadores pertenecen al catálogo, no son tipos de trama. El constructor actual emite todos estos bloques, también los contadores cero si no hay escrituras. El parser exige el contrato e identidad vigentes, valida las extensiones presentes y rechaza descriptores truncados o bytes sobrantes. No se deben fabricar catálogos incompletos a partir de una tabla de nombres.

Cada descriptor de `0x57` contiene `device:uint8`, `function:uint8`, `type:uint8`, `count:uint8`, `signature:uint32`, `scale:float32`, `offset:float32` y `device_name:string`. La firma permite comprobar que la escritura recibida corresponde a la acción configurada.

Cada descriptor de `0x55` contiene `address:uint16`, `byte_order:uint8`, `read_count:uint8`, los índices globales de las lecturas asociadas, `read_signature:uint32`, `ui_length:uint16` y los bytes UTF-8 del JSON de presentación. El JSON ocupa hasta 320 B; longitud cero representa un objeto vacío. Los índices asociados son únicos y deben existir entre las lecturas del catálogo.

La firma de lecturas utiliza FNV-1a de 32 bits con semilla 2166136261. Por cada lectura asociada, en orden, incorpora su ID UTF-8 sin terminador, función, dirección, cantidad, tipo, orden, escala y desplazamiento, serializados como en el nodo. Sin lecturas vale cero; un resultado calculado igual a cero se sustituye por uno.

Cada descriptor de `0x52` ocupa 16 B: `device:uint8`, `slave_id:uint8`, `function:uint8`, `address:uint16`, `count:uint8`, `type:uint8`, `byte_order:uint8`, `scale:float32` y `offset:float32`. Por tanto, el catálogo actual sí comunica estos datos Modbus de las lecturas.

Los tipos numéricos son 0 `uint16`, 1 `int16`, 2 `uint32`, 3 `int32` y 4 `float32`. Los órdenes de bytes son 0 ninguno, 1 ABCD, 2 BADC, 3 CDAB y 4 DCBA. Estos descriptores se refieren a los registros Modbus; la telemetría LoRa sigue transmitiendo los valores resultantes como `float32` little-endian.

La huella es el comienzo del SHA-256 del blob completo, incluida la versión de firmware y la presentación. Cambiar esos bytes puede cambiar la huella aunque las magnitudes físicas sigan siendo las mismas. Los catálogos por huella permiten conservar la interpretación de muestras pendientes.

<a id="telemetria"></a>
## 6. Envío de medidas y confirmación

### 6.1 Datos de una medida

La base de telemetría contiene la hora de captura, todos los valores y después todos los estados. No alterna valor y estado de cada lectura.

| Offset dentro de la base | Tamaño | Campo |
| --- | --- | --- |
| 0-3 | 4 B | `ts`, instante de captura UTC. |
| 4 | `4 × R` B | Valores de las `R` lecturas, `float32`, en orden de catálogo. |
| `4 + 4 × R` | `R` B | Estados de esas mismas lecturas. |

La base mide `4 + 5 × R` B. El firmware admite de una a ocho lecturas por medida; la base ocupa entre 9 y 44 B. Un timestamp cero no es una captura válida. Los reintentos y los cambios de transporte conservan la hora y los valores capturados.

El nibble bajo de cada estado indica el resultado de Modbus. Si existe una excepción, su código ocupa el nibble alto. Por ejemplo, `0x23` representa estado excepción, 3, con código Modbus 2.

| Nibble bajo | Estado | Valor de la lectura |
| --- | --- | --- |
| `0x0` | `ok` | Valor leído. |
| `0x1` | `timeout` | Sin respuesta. |
| `0x2` | `crc_error` | Respuesta con CRC incorrecto. |
| `0x3` | `exception` | Excepción del dispositivo; código en nibble alto. |
| `0x4` | `invalid_response` | Respuesta que no corresponde a lo esperado. |
| `0x5` | `short_response` | Estado declarado; no emitido por el recorrido actual del driver. |
| `0x6` | `not_initialized` | Driver sin inicializar. |
| `0x7` | `invalid_value` | El valor convertido o escalado no es finito. |

El Atom representa una lectura fallida con NaN y su estado, y conserva las demás lecturas de la captura. Una medida puede contener todas sus lecturas fallidas. El Gateway transforma los NaN en valores nulos al construir JSON y el Atom usa la misma representación para NB-IoT.

<a id="telemetria-ruta"></a>
### 6.2 TELEMETRY_ROUTE

El envío habitual usa `TELEMETRY_ROUTE`, tipo `0x25`, tanto hacia el gateway como hacia un supernodo. El tipo `TELEMETRY`, `0x00`, contiene solo la base anterior y sigue siendo reconocido por los receptores, pero `sendTelemetry()` y `sendTelemetryCustody()` construyen `0x25`.

| Offset de payload | Tamaño | Campo |
| --- | --- | --- |
| 0 | 1 B | `base_len`, longitud de la base de la medida. |
| 1 | 1 B | `trace_len`, cantidad de transmisores ya recorridos. |
| 2 | 1 B | `plan_len`, cantidad de direcciones del camino de custodia; 0 hacia el gateway. |
| 3 | `base_len` B | Base de telemetría de la sección 6.1. |
| `3 + base_len` | `trace_len` B | Recorrido observado. |
| `3 + base_len + trace_len` | `plan_len` B | Camino seleccionado, si existe. |

El tamaño es `3 + base_len + trace_len + plan_len`. Las listas admiten hasta 16 direcciones únicas no nulas. En estos recorridos el gateway solo puede aparecer al final. La traza empieza en `origin_id` y termina en `hop_src`; todavía no contiene al receptor final. Cada relay valida la traza y añade su dirección antes de emitir. El receptor final añade la suya al registrar el recorrido.

Hacia el gateway se transmite sin plan y cada relay usa su padre actual. En custodia se transmite el camino seleccionado desde el origen hasta el supernodo. La traza debe ser un prefijo de ese plan y cada receptor debe ocupar la posición siguiente. Se rechaza volver a un nodo ya incluido.

Por ejemplo, una medida del nodo 1 enviada al gateway mediante el nodo 5 sale con traza `[1]`. El nodo 5 la reenvía con traza `[1, 5]`. El gateway registra `[1, 5, 255]`. La medida conserva origen, secuencia, captura, sesión y catálogo; cambia el salto y crece la traza.

<a id="ack"></a>
### 6.3 ACK y alcance de la confirmación

`ACK`, tipo `0x01`, confirma una medida en el receptor final. Los relays transportan la respuesta por la ruta inversa, sin generar confirmaciones de recepción intermedias.

| Offset de payload | Tamaño | Campo |
| --- | --- | --- |
| 0-1 | 2 B | `ack_seq`, secuencia de la medida confirmada. |
| 2 | 1 B | `status`, resultado. |
| 3-6 | 4 B | `ack_boot`, sesión original de esa medida. |
| 7-10 | 4 B | `ack_ts`, hora de captura de esa medida. |

El payload mide 11 B. La secuencia de la cabecera pertenece al emisor del ACK y es distinta de `ack_seq`. El UID de destino de la cabecera identifica al propietario de la medida.

| Resultado | Nombre | Interpretación |
| --- | --- | --- |
| `0x00` | `OK` | El Pi ha aceptado la medida en su buffer local. |
| `0x01` | `CRC_ERROR` | Código declarado. Una trama con CRC inválido se descarta sin ACK en el flujo actual. |
| `0x02` | `SCHEMA_MISMATCH` | Código de incompatibilidad, utilizado también por WELCOME. Una versión de radio distinta se descarta. |
| `0x03` | `UNKNOWN_NODE` | Código declarado; no implica una confirmación de almacenamiento. |
| `0x04` | `DECODE_ERROR` | Rechazo de datos, por ejemplo captura con timestamp cero. |
| `0x05` | `OK_VIA_NBIOT` | El supernodo ha aceptado la medida en su outbox para entrega celular. |

El nodo confirma la entrega con `OK` del gateway o `OK_VIA_NBIOT` del supernodo esperado, y con secuencia, sesión y captura coincidentes. Una confirmación exige sesión y captura distintas de cero.

Cuando el gateway rechaza una medida con hora de captura cero, `DECODE_ERROR` conserva el UID de destino, la sesión y la secuencia de esa medida y lleva `ack_ts = 0`. El Atom solo aplica ese rechazo si coincide con una medida de hora cero ya emitida hacia ese gateway. Comprueba los UID de ambos extremos, la sesión y la secuencia. Si existe una copia de esa misma medida en la outbox, se retira únicamente cuando su hora cero ya estaba fijada. Se conserva la entrada si falla el guardado. El rechazo se registra por separado de las entregas confirmadas.

`OK` confirma custodia en el Pi. `OK_VIA_NBIOT` confirma custodia en el supernodo. Ninguno acredita por sí solo publicación MQTT, procesamiento por el consumidor o escritura en la base de datos del servidor. Esas etapas ocurren después.

<a id="reintentos"></a>
### 6.4 Espera, reintentos y colas

Al aceptar el driver un envío propio, se registra la medida en `PendingQueue`. El plazo efectivo para recibir el ACK empieza con la confirmación local `TXP2P DONE`. La espera en cola y los intentos previos de acceso al canal quedan fuera de ese plazo. El ACK acredita la recepción en el destino.

La cola de pendientes tiene 32 entradas. El reintento conserva la identidad y los datos de la muestra, pero construye una nueva trama de transmisión. Si el driver no puede encolarlo, se aplaza sin consumir un reintento. Un fallo local permite actuar sin esperar un ACK que no puede llegar.

Con `ack_enabled=true`, el Atom reserva la radio tras emitir una muestra propia pendiente. Para el gateway calcula la escucha y el mínimo de reintento a partir del perfil, del tamaño real de la muestra y del número de enlaces. La guarda mínima es de 500 ms. En custodia se conservan los 500 ms de escucha. La reserva puede terminar antes con `OK` del gateway u `OK_VIA_NBIOT` del supernodo esperado para la misma secuencia, sesión y captura. Las direcciones y los UID deben coincidir con los extremos de la muestra en sentido inverso. El relé protege y prioriza el ACK de telemetría ajena hacia el gateway. La fórmula, el orden de cola y el tratamiento de los reintentos se describen en [`mac.md`](mac.md#44-reintentos-de-telemetría).

Al agotar los reintentos hacia el gateway se informa del fallo de entrega a la selección de padre y se intenta guardar la muestra en la outbox. Si el guardado falla o no queda espacio, se mantiene la entrada en la cola de pendientes y se aplaza el siguiente intento. El nodo sin módem drena la outbox por el gateway cuando recupera ruta o mediante custodia mientras permanece huérfano. El supernodo utiliza su transporte celular. Cada cola tiene 32 posiciones. Si no se puede guardar una captura nueva que necesita la outbox, se registra el rechazo y se preservan las entradas anteriores.

En custodia, la espera inicial del ACK multiplica `ack_timeout_ms` por la cantidad de enlaces del camino seleccionado. Los reintentos conservan al menos ese margen. Se mantiene una muestra de outbox en vuelo por vez. La aceptación del ACK retira la entrada correspondiente; un fallo de custodia permite buscar otra salida.

### 6.5 Duplicados y límite observado

El buffer del gateway identifica cada muestra por `(origin_id, device_uid, boot_id, ts, seq)`. Una repetición aceptada puede recibir otro ACK si el anterior se perdió. `MODULINKR_ACK_WINDOW_S`, por defecto 1 s, suprime confirmaciones demasiado próximas de la misma identidad.

El gateway exige un catálogo conocido para el UID y la huella anunciados. Si la misma clave de captura vuelve con otra huella, valores o estados de lectura distintos, registra `sample_conflict` y pone la recepción en cuarentena. Se conserva el contenido aceptado.

Una copia de la misma captura se reconoce por su contenido aunque llegue por otro recorrido LoRa. El gateway conserva una sola muestra y puede registrar la nueva ruta observada.

<a id="ejemplo"></a>
### 6.6 Ejemplo completo con dos lecturas

El ejemplo ilustra una lectura de temperatura y humedad. Las identidades, la huella, la sesión, el contador y la medida son ilustrativos. La huella se muestra como campo de cabecera. Para aceptar el dato en producción debe corresponder a un catálogo real registrado.

Se elige red 1, nodo 1 vecino directo del gateway, secuencia 42, TTL 4, captura `2026-10-29T12:00:00Z`, temperatura de 24,5 °C y humedad de 60 %. Ambas lecturas tienen estado correcto. El timestamp es 1793275200 y ocupa `40 35 E3 6A`.

| Campo de cabecera | Valor del ejemplo |
| --- | --- |
| Versión | `40`, radio 4.0. |
| Red | `01`, red 1. |
| Emisor y receptor del salto | `01 FF`, del nodo 1 al gateway. |
| Origen y destino final | `01 FF`, medida del nodo 1 para el gateway. |
| Secuencia | `2A 00`, decimal 42. |
| Tipo | `25`, `TELEMETRY_ROUTE`. |
| TTL | `04`. |
| Longitud del payload | `12`, hexadecimal de 18 B. |
| UID origen | `02 00 00 00 00 01`. |
| UID destino | `02 00 00 00 00 FF`. |
| Huella de catálogo | `11 22 33 44 55 66 77 88`. |
| Sesión del origen | `07 00 00 00`, sesión 7. |
| UID transmisor | `02 00 00 00 00 01`, coincide con el origen en este primer salto. |
| Sesión del transmisor | `07 00 00 00`. |
| Contador del transmisor | `64 00 00`, decimal 100. |

El payload descifrado se lee así:

| Bytes del payload | Hexadecimal | Significado |
| --- | --- | --- |
| 0 | `0E` | Base de medida de 14 B. |
| 1 | `01` | Un transmisor en la traza. |
| 2 | `00` | Sin plan de custodia. |
| 3-6 | `40 35 E3 6A` | Hora de captura. |
| 7-10 | `00 00 C4 41` | `float32` 24,5. |
| 11-14 | `00 00 70 42` | `float32` 60. |
| 15 | `00` | Primera lectura correcta. |
| 16 | `00` | Segunda lectura correcta. |
| 17 | `01` | Traza inicial `[1]`. |

Con seguridad activa son 76 B: 48 de cabecera, 4 de `sec_ts`, 18 de contenido cifrado, 4 de MIC y 2 de CRC. Los valores anteriores se obtienen después de descifrar; no aparecen en claro en una captura protegida. El CRC y el MIC dependen de esa transmisión concreta.

Para comprobar todos los bytes sin introducir una clave, el siguiente vector utiliza seguridad desactivada. Cada línea continúa la anterior: cabecera en las tres primeras, payload en la cuarta y CRC en la quinta.

```text
40 01 01 FF 01 FF 2A 00 25 04 12 02 00 00 00 00
01 02 00 00 00 00 FF 11 22 33 44 55 66 77 88 07
00 00 00 02 00 00 00 00 01 07 00 00 00 64 00 00
0E 01 00 40 35 E3 6A 00 00 C4 41 00 00 70 42 00 00 01
5C 42
```

Son 68 B. El CRC calculado sobre los primeros 66 B es `0x425C`, transmitido como `5C 42`. El parser devuelve versión 4.0, valores `[24.5, 60.0]`, estados `[0, 0]`, sesión 7 y recorrido final `[1, 255]`.

El ACK positivo de esa medida contiene `2A 00 00 07 00 00 00 40 35 E3 6A`: secuencia 42, resultado 0, sesión 7 y la misma captura. Su cabecera tendrá origen 255, destino 1 y la secuencia propia del gateway.

<a id="supernodos"></a>
## 7. Respaldo mediante supernodo

Un supernodo dispone de LoRa y módem NB-IoT. La búsqueda de respaldo ocurre todavía por LoRa; NB-IoT se utiliza después, entre el supernodo y el broker. El mecanismo actual es una solicitud individual seguida por ofertas y entrega en custodia. No existe un Super Beacon compartido ni una selección automática de respaldo a partir de heartbeats.

### 7.1 Inicio, espera y selección

Un nodo normal busca si carece de padre, no tiene una muestra de outbox en vuelo y tiene muestras pendientes o necesita obtener hora. La búsqueda por falta de hora exige haber alcanzado `gateway_wait_ms` desde el arranque. La búsqueda por muestras ya pendientes no utiliza esa misma espera inicial. El cliente no inicia búsquedas mientras considera activa una recepción de firmware. Un supernodo utiliza su propio módem y no ejecuta este cliente de búsqueda.

Al admitir una `SN_ROUTE_REQUEST` en la cola local de radio, se abre la ventana de ofertas. Si la radio rechaza la solicitud antes de encolarla, se vuelve a intentar después de 5 s y se conserva el intervalo de reintento de las rondas ya emitidas.

```text
espera_ms = sn_offer_wait_ms + 6000 × min(max_ttl + 1, 15)
```

Con `sn_offer_wait_ms = 1000` y `max_ttl = 4`, la espera es `1000 + 6000 × 5 = 31000 ms`, es decir 31 s. Los 6000 ms son una constante del programa por enlace posible, no una duración medida de transmisión de un beacon. Ese margen requiere validación con radio y carga reales.

El cliente espera hasta cerrar la ventana. Entre las ofertas válidas recibidas elige primero el camino con menos direcciones, equivalente a menos enlaces; después mayor calidad celular; finalmente mayor RSSI de recepción de la oferta. Ese RSSI corresponde al último enlace LoRa hacia el solicitante, no a la calidad de todo el camino. Calidad desconocida, `0xFF`, se compara como cero. La oferta debe anunciar espacio mayor que cero.

Sin ofertas se espera 5, 10, 20, 40 y después hasta 60 s entre nuevos intentos. Esas esperas se suman a las ventanas de ofertas. Si existe oferta pero todavía falta hora, se vuelve a intentar tras 5 s. Una oferta correlacionada con hora puede sincronizar al nodo durante la ventana, aunque la selección para entregar datos siga esperando su cierre.

### 7.2 SN_ROUTE_REQUEST

La solicitud, tipo `0x26`, usa origen del solicitante, destinos broadcast y una secuencia propia del intento. El TTL inicial es `min(max_ttl, 15)`.

| Offset de payload | Tamaño | Campo |
| --- | --- | --- |
| 0 | 1 B | `queued`, muestras pendientes, saturado a 255. |
| 1 | 1 B | `path_len`, direcciones del camino acumulado. |
| 2 | `path_len` B | Camino desde el solicitante hasta el transmisor de este salto. |

El origen comienza con su propia dirección. Cada relay comprueba origen, último emisor y ausencia de repeticiones antes de añadir su dirección. Se guardan hasta 16 parejas recientes `(origen, secuencia)` durante 180 s. El reenvío utiliza una cola de cuatro solicitudes y una espera aleatoria de 100 a 500 ms. No necesita padre al gateway, pero sí reenvío habilitado y TTL disponible.

La primera copia admitida puede suprimir otra copia de la misma búsqueda que llegue por un camino diferente. Por ello se escoge la mejor oferta entre las que llegan; no se garantiza explorar todos los caminos ni descubrir el óptimo global. Las cachés y colas son finitas y no eliminan la competencia de muchas búsquedas simultáneas.

### 7.3 SN_ROUTE_OFFER

Un supernodo con `nbsvc.ready()`, espacio en la outbox y sin otra oferta pendiente añade su dirección al camino y programa una respuesta tras 0 a 300 ms. El tipo `0x27` vuelve por ese camino en sentido inverso; el payload conserva la lista en sentido solicitante a supernodo.

| Offset de payload | Tamaño | Campo |
| --- | --- | --- |
| 0 | 1 B | `quality`, CSQ celular de 0 a 31; `0xFF` desconocido. |
| 1 | 1 B | `space`, posiciones disponibles, saturado a 255. |
| 2-5 | 4 B | `epoch`, hora del supernodo o cero. |
| 6-7 | 2 B | Secuencia de la solicitud contestada. |
| 8 | 1 B | `path_len`. |
| 9 | `path_len` B | Camino completo, entre 2 y 16 direcciones. |

El origen de la cabecera es el supernodo y el destino es el solicitante. Cada relay comprueba su posición y el vecino del que procede. El solicitante acepta únicamente ofertas de la solicitud vigente mientras está en `WAIT_OFFERS`.

### 7.4 Entrega y reutilización de la ruta

Después de elegir, el cliente entra en `DELIVER`. Envía las medidas con `TELEMETRY_ROUTE`, incluyendo el camino completo, y espera un ACK `OK_VIA_NBIOT` del supernodo. El supernodo verifica el guardado en LittleFS antes de confirmar una custodia nueva. Un reintento recibe el mismo ACK si ya existe una copia durable con la misma identidad, catálogo, valores y estados. Una variación del recorrido no cambia la muestra. El supernodo publica las medidas aceptadas posteriormente por MQTT.

Una ruta seleccionada se reutiliza para las muestras siguientes. No se repite la búsqueda por cada medición ni se cambia de supernodo al escuchar una oferta fuera de la ventana. Recuperar padre devuelve la operación a la ruta normal; agotar reintentos de custodia rompe la asociación e inicia de nuevo el procedimiento con espera.

El espacio anunciado no reserva posiciones para el solicitante. Puede reducirse entre la oferta y la entrega. Una outbox llena o un error de guardado impiden confirmar una custodia nueva. La confirmación de custodia transfiere la responsabilidad al supernodo hasta que reciba el recibo de almacenamiento del servidor.

Si falla el montaje de LittleFS, el Atom solo formatea una partición completamente borrada. Los fallos en una partición usada conservan la configuración y las capturas para su recuperación.

<a id="catalogo-custodia"></a>
### 7.5 Catálogo mediante la ruta de custodia

El nodo también entrega su catálogo por `CATALOG_ROUTE`, tipo `0x30`, aunque no tenga padre al gateway. La transmisión del catálogo tiene sus propios acuses y temporizadores; no debe confundirse con el registro normal `NODE_REGISTER` y `WELCOME`.

| Offset de payload | Tamaño | Campo de `CATALOG_ROUTE` |
| --- | --- | --- |
| 0 | 1 B | Cantidad `P` de direcciones. |
| 1 | `P` B | Camino completo del propietario al supernodo. |
| `1 + P` | 1 B | Índice del fragmento. |
| `2 + P` | 1 B | Total de fragmentos. |
| `3 + P` | 1-160 B | Fragmento de catálogo. |

Se admiten entre 2 y 16 direcciones, sin gateway en los extremos, hasta trece fragmentos y 2048 B de catálogo. Todos los fragmentos salvo el último contienen 160 B. La identidad de origen pertenece al propietario del catálogo.

El supernodo publica cada fragmento en `modulinkr/v2/<deployment_id>/<origin>/register/<catalog_tag>/<indice>`. Solo después de confirmar su publicación emite `CATALOG_ROUTE_ACK`, tipo `0x31`:

| Offset de payload | Tamaño | Campo de `CATALOG_ROUTE_ACK` |
| --- | --- | --- |
| 0 | 1 B | Cantidad `P` de direcciones. |
| 1 | `P` B | Camino inverso, del supernodo al propietario. |
| `1 + P` | 8 B | Huella del catálogo confirmado. |
| `9 + P` | 4 B | Sesión original del propietario. |
| `13 + P` | 1 B | Índice de fragmento. |
| `14 + P` | 1 B | Total de fragmentos. |

Ese acuse acredita publicación del fragmento en el broker; no demuestra que el gateway haya aceptado el catálogo. No es un `WELCOME`. El origen reintenta el fragmento cada 20 s hasta confirmación y, completado el catálogo, programa otra ronda a los diez minutos. Cambiar de supernodo reinicia la ronda. El gateway y el consumidor reensamblan por UID y huella y comprueban el hash y la dirección declarada.

### 7.6 Tipos directos conservados en el código

`SN_REQUEST`, `0x11`, tiene `queued:uint8` y un byte reservado cero. `SN_OFFER`, `0x12`, tiene `quality:uint8`, `space:uint8` y `epoch:uint32`. Sus constructores utilizan TTL 1 y vecino directo.

El supernodo todavía puede contestar una petición `0x11`. Sin embargo, el cliente actual emite `0x26` y `handleSnOffer()` ignora `0x12`. Estas funciones no constituyen una alternativa seleccionable ni una política de compatibilidad con una versión pública anterior.

<a id="diagnostico"></a>
## 8. Diagnóstico

<a id="heartbeat"></a>
### 8.1 HEARTBEAT

`HEARTBEAT`, tipo `0x02`, lleva `tx_ms:uint32`, aire de transmisión acumulado desde el arranque. El supernodo añade `nb_flags:uint8` y `csq:uint8`. La longitud es exactamente 4 B para el informe básico o 6 B con estado celular.

| Bit de `nb_flags` | Significado |
| --- | --- |
| 0, `0x01` | Registro celular confirmado. |
| 1, `0x02` | Sesión MQTT operativa. |
| 2, `0x04` | Estado MQTT desconocido. |
| 3, `0x08` | Estado de registro celular desconocido. |

Registro confirmado y registro desconocido son excluyentes, igual que MQTT operativo y desconocido. `csq` utiliza 0 a 31 o `0xFF` si se desconoce. El estado refleja las comprobaciones del servicio del módem, no una garantía de entrega de la próxima medida.

Se envía hacia el gateway por el padre, sin ACK de telemetría ni reintentos propios, cada 60 s con radio disponible, registro completado y padre. El primer informe y un cambio de estado celular pueden adelantarlo, con un mínimo de 5 s entre intentos. Sigue disponible durante la recepción de firmware.

`tx_ms` es una instantánea tomada antes de construir el heartbeat. El tiempo en aire de ese propio envío se incorpora al contador cuando termina la transmisión y aparecerá en informes posteriores. El gateway utiliza diferencias entre reportes; no debe interpretar el acumulado como duración del heartbeat.

Los relays transportan el mensaje y pueden aprender su ruta inversa, pero actualmente no convierten sus bits celulares en una ruta de respaldo para otros nodos.

<a id="modbus-debug"></a>
### 8.2 MODBUS_DEBUG

`MODBUS_DEBUG`, tipo `0x06`, lleva la evidencia de una transacción según `modbus.debug`: `off`, `errors_last`, `errors_each`, `all_last` o `all_each`. La selección distingue transacciones fallidas o todas, y la última del ciclo o cada una.

| Orden en el payload | Tamaño |
| --- | --- |
| `dev_index`, `status`, `req_len`, `resp_len`, `purge_len` | Cinco campos de 1 B. |
| Petición Modbus, incluido su CRC | `req_len` B. |
| Respuesta recibida | `resp_len` B. |
| Bytes purgados | `purge_len` B. |
| `purged_total`, `resync_total` | Dos contadores `uint32`. |

La longitud es `13 + req_len + resp_len + purge_len`. El `status` utiliza la misma codificación de nibble que la telemetría. El volcado actual limita la respuesta a 32 B y la purga a 4 B. Los contadores acumulados permiten distinguir la evidencia puntual del estado del bus desde el arranque.

Viaja al Pi por LoRa, sin ACK de datos ni custodia celular. La pérdida de una copia no se interpreta como ausencia de fallos. El Pi registra la evidencia de diagnóstico; no la introduce como medida en el buffer de telemetría.

<a id="node-health"></a>
### 8.3 NODE_HEALTH

`NODE_HEALTH`, tipo `0x07`, conserva los 29 B del informe base. La variante de 39 B incluye el último intento de reiniciar el módulo. La variante de 51 B informa además de los arranques observados de la radio y de la última recuperación comprobada del enlace. Los enteros de varios bytes van en orden little endian.

| Offset | Tamaño | Campo |
| --- | --- | --- |
| 0 | 1 B | Último fallo: 0 ninguno, 1 transmisión muda, 2 recepción silenciosa. |
| 1 | 1 B | Motivo de arranque, valor de `esp_reset_reason()`. |
| 2-3 | 2 B | Arranques acumulados. |
| 4-5 | 2 B | Sondeos de radio sin respuesta. |
| 6-7 | 2 B | Reconfiguraciones de radio. |
| 8-9 | 2 B | Intentos de reiniciar la radio, incluidos los aplazados. |
| 10-11 | 2 B | Reinicios automáticos del nodo. |
| 12-15 | 4 B | Escrituras `AT+PSEND`. |
| 16-19 | 4 B | Confirmaciones `TXP2P DONE`. |
| 20-23 | 4 B | Recepciones válidas. |
| 24 | 1 B | Modo de depuración Modbus, de 0 a 4 en el orden de la sección 8.2. |
| 25-28 | 4 B | `counters_since`, fecha de puesta a cero; 0 si no consta. |
| 29-32 | 4 B | Hora UTC del intento de reiniciar el módulo, 0 si se desconoce. |
| 33-36 | 4 B | Hora UTC de verificación local de la recuperación, 0 si se desconoce o está pendiente. |
| 37 | 1 B | Motivo del intento. 0 sin intento, 1 fin de TX sin confirmar, 2 rearme de RX fallido, 3 escrituras acumuladas, 4 escritura pendiente por tiempo, 5 silencio en RX, 6 sin detalle. |
| 38 | 1 B | Resultado de `ATZ`. 0 sin intento, 1 aplazado, 2 no escrito, 3 escrito sin confirmar el arranque, 4 arranque del módulo observado. |
| 39-42 | 4 B | `radio_boots_observed`, arranques de radio observados desde el inicio de su registro. Cero indica que se dispone de un contador sin arranques observados. |
| 43-46 | 4 B | `radio_boots_since`, hora UTC de inicio del contador. Cero indica que la hora se desconoce. |
| 47-50 | 4 B | `radio_link_recovered_at`, hora UTC de última recuperación acreditada con intercambio válido de la red. Cero indica que se desconoce la hora o que falta evidencia. |

Se emite después del registro y tras cambios relevantes en la recuperación, con tres copias espaciadas un minuto. Los contadores de salud persistidos y los contadores de tráfico del controlador tienen procedencias distintas. El contador de arranques observados empieza al instalar el firmware que los registra, o tras poner a cero los contadores. Los informes de 29 y 39 B carecen de ese contador. La trama se envía sin ACK y puede llegar después de la restauración del enlace.

### 8.4 ALARM por retroceso del reloj

El uso implementado de `ALARM`, tipo `0x03`, contiene 9 B: código 1 en offset 0, timestamp anterior `uint32` en 1-4 y timestamp actual `uint32` en 5-8. Se genera cuando una nueva captura queda fechada antes que la anterior, después de reservar una sesión nueva.

Se envía si existe radio y padre. El gateway registra una incidencia `clock_rollback`. No hay ACK ni una cola específica para este aviso; no es un canal general de alarmas de sensores.

<a id="operaciones"></a>
## 9. Operaciones remotas

Las operaciones reutilizan la cabecera común, pero tienen confirmaciones propias. Recibir un `CONFIG_ACK`, un `NODE_PONG` o un mapa de firmware no confirma una medida. Tampoco garantiza por sí mismo la ejecución completa de la operación que lo originó.

<a id="sondeo"></a>
### 9.1 Consulta de disponibilidad

`NODE_PING`, tipo `0x23`, contiene `req_id:uint16` y `purpose:uint8`. El Atom exige 3 B y uno de los propósitos definidos, 1 para escribir configuración, 2 para leer configuración y 3 para firmware. Un sondeo inválido se descarta.

`NODE_PONG`, tipo `0x24`, contiene `req_id:uint16`, `verdict:uint8` y `reason:uint8`. El gateway exige 4 B. El veredicto 0 disponible lleva motivo 0. El veredicto 1 ocupado exige un motivo definido, 1 para recepción de firmware, 2 para configuración a medias, 3 para falta de hora y 4 para configuración o firmware a prueba. Un resultado inválido se descarta y la solicitud queda pendiente.

La respuesta informa de la disponibilidad en ese instante. El identificador correlaciona la pregunta y la respuesta; no reserva el nodo para una operación futura ni convierte la falta de respuesta en prueba de apagado.

El registro del gateway vincula la entrega al puerto serie, la emisión confirmada por la radio LoRa y el resultado con `probe_id`, `origin` y `request_id`. Si el sondeo vence, `node.poll_timeout` distingue la espera de un turno (`queued`), la emisión sin confirmación local (`tx_unconfirmed`) y la espera de respuesta después de una emisión confirmada (`awaiting_response`).

<a id="configuracion"></a>
### 9.2 Lectura y escritura de configuración por el gateway

Los mensajes se dirigen al nodo mediante la ruta inversa; las respuestas vuelven por el padre. La escritura transporta el JSON completo y solo lo aplica después de reensamblar, verificar el SHA-256 y validar la configuración.

| Tipo | Payload, en orden | Longitud |
| --- | --- | --- |
| `CONFIG_PUSH` | `xfer_id:uint32`, `frag_idx:uint8`, `frag_total:uint8`, `offset:uint16`, fragmento. | `8 + fragmento` B. |
| `CONFIG_ACK` | `xfer_id:uint32`, `frag_total:uint8`, `mask:uint32`. | 9 B. |
| `CONFIG_COMMIT` | `xfer_id:uint32`, `total_len:uint16`, `sha256[32]`, `apply_at:uint32`. | 42 B. |
| `CONFIG_RESULT` | `xfer_id:uint32`, `status:uint8`, detalle UTF-8 sin terminador, hasta 64 B. | 5-69 B. |
| `CONFIG_GET` | `req_id:uint32`, `mask:uint32`. | 8 B. |
| `CONFIG_DATA` | `req_id:uint32`, `frag_idx:uint8`, `frag_total:uint8`, `offset:uint16`, fragmento. | `8 + fragmento` B. |

El identificador de transferencia utiliza los primeros cuatro bytes del SHA-256. El offset indica dónde colocar el fragmento y no se deduce del índice. Los índices empiezan en cero. En `CONFIG_ACK`, el bit `i` indica que se recibió el fragmento `i`. En `CONFIG_GET`, la máscara indica qué fragmentos ya tiene el solicitante para pedir solo los restantes.

El gateway coteja el origen y el identificador con la operación en curso. En un recorrido por relé se coteja el Atom de origen. El acuse actualiza el mapa durante el envío o la espera de fragmentos, si el total coincide con el anunciado y todos los bits corresponden a fragmentos de la transferencia. Los datos de lectura y los rechazos de lectura requieren que se haya enviado `CONFIG_GET`. El resultado de escritura requiere el envío de `CONFIG_COMMIT`, y los códigos de resultado desconocidos se descartan.

El camino LoRa del gateway utiliza fragmentos de hasta 176 B para lectura y escritura. Se admiten hasta 32 fragmentos. El reensamblado de una configuración para aplicar está limitado a 4096 B y caduca tras 120 s sin actividad. La lectura impone su propio límite de 32 fragmentos, no el límite de aplicación: con 176 B permite hasta 5632 B. Una lectura completada no demuestra que todo ese tamaño pueda aplicarse después.

`apply_at` está siempre presente. Cero significa aplicación inmediata; otro valor solicita una hora UTC. El aplazamiento requiere reloj válido, se persiste y conserva las comprobaciones y la prueba de registro posterior. Un cambio remoto no puede alterar el ID del nodo ni su asociación física al despliegue: esa modificación requiere comisionamiento por USB.

| `CONFIG_RESULT.status` | Resultado |
| --- | --- |
| 0 | Configuración aceptada para aplicar o programada; el detalle distingue el caso. |
| 1 | SHA-256 distinto. |
| 2 | Faltan fragmentos. |
| 3 | Configuración inválida. |
| 4 | No existe la transferencia indicada. |
| 5 | Fallo de escritura. |
| 6 | Tamaño o número de fragmentos excesivo. |

La aceptación se comunica antes del reinicio. La prueba de la nueva configuración parte de 240 s y puede ampliarse durante el registro en un perfil lento, con margen de recuperación directo o por relé según la sección 5. Se confirma con registro LoRa, con un lote publicado por el supernodo o con una custodia confirmada. Si falta esa evidencia al vencer el plazo, se utiliza la recuperación implementada en `configstore`. Esa comprobación posterior es distinta de recibir todos los fragmentos. La selección de transporte y la edición remota se describen en [`mesh-configuration.md`](mesh-configuration.md).

#### Comprobante de copia de la configuración

La operación de edición que se respalda amplía `CONFIG_COMMIT` con 16 bytes de identificador. El cuerpo mide 58 B cuando el comprobante se recoge por USB. Con la clave individual activa se añaden 32 bytes de HMAC y el cuerpo mide 90 B. El HMAC utiliza `modulinkr-config-backup-commit-v1`, los UID del despliegue y del nodo, su número lógico y los 58 B, en ese orden. El resultado inmediato de `CONFIG_RESULT` conserva su significado.

El `CONFIG_GET` privado conserva `req_id` y `mask` y añade el identificador de operación de 16 bytes, un reto de 16 bytes, una acción de 1 byte y HMAC-SHA-256 de 32 bytes. La acción 1 solicita el resultado o una copia. La acción 2 confirma que el Gateway ya la guardó. El alcance incluye los UID del despliegue y del nodo, el número lógico, la operación, el reto y `req_id`, en ese orden. Los UID ocupan 6 B y los enteros multibyte se codifican en little endian. El HMAC utiliza el prefijo ASCII `modulinkr-config-backup-query-v1`, el alcance, `mask` y la acción. La subclave de autenticación se deriva de la clave individual mediante HMAC-SHA-256 con `modulinkr-config-backup-auth-v1`.

La respuesta utiliza `CONFIG_DATA`. Su carga ensamblada contiene 12 B de nonce, el contenido cifrado mediante AES-256-GCM y 16 B de etiqueta. Los datos autenticados son `modulinkr-config-backup-response-v1`, el alcance y la acción. La subclave de cifrado se deriva con HMAC-SHA-256 y `modulinkr-config-backup-seal-v1`. El contenido abierto consta de estado de 1 byte, contador de arranque de 4 bytes, SHA-256 de 32 bytes y el JSON efectivo cuando el estado es 2. Los estados son 0 desconocida, 1 pendiente, 2 confirmada, 3 revertida, 4 fallida y 5 entregada. Los prefijos de dominio no llevan terminador. La lectura ordinaria sigue devolviendo la proyección sin credenciales.

El nodo conserva los bytes confirmados hasta recibir el acuse autenticado o su equivalente por USB. El Gateway verifica la etiqueta, el alcance, la huella y la identidad vigente antes de guardar. La incorporación a la cola cifrada local y la preparación del acuse se confirman juntas. Una respuesta repetida conserva una sola revisión. La misma carga protegida se transporta por LoRa directo, relés y el canal de configuración a través de un supernodo.

<a id="configuracion-celular"></a>
### 9.3 Configuración mediante supernodo

`CONFIG_ROUTE`, tipo `0x2E`, y `CONFIG_ROUTE_RESULT`, tipo `0x2F`, transportan los mensajes de configuración dentro de un recorrido explícito. El payload exterior contiene `path_count:uint8`, `path[path_count]`, `inner_type:uint8` y el payload interior de la sección 9.2.

Las peticiones interiores permitidas son `CONFIG_PUSH`, `CONFIG_COMMIT` y `CONFIG_GET`; las respuestas son `CONFIG_ACK`, `CONFIG_RESULT` y `CONFIG_DATA`. El origen y destino exteriores corresponden a los extremos del camino, no necesariamente al gateway. Cada relay comprueba posición, salto anterior y TTL. La respuesta utiliza el camino inverso.

La entrada celular llega al supernodo por MQTT con `kind=config`, identidad del despliegue, identidad de destino, vencimiento, camino y cuerpo binario hexadecimal. Si el supernodo es el destinatario, puede resolver la operación sin otro salto LoRa. En el tramo LoRa entre equipos hay de 2 a 16 direcciones.

Los fragmentos celulares de configuración contienen hasta 144 B de JSON, para dejar espacio a la envoltura del recorrido. El límite es 32 fragmentos: hasta 4608 B en lectura, manteniendo 4096 B como máximo para aplicación. El supernodo publica la respuesta y el gateway comprueba su correspondencia con el equipo y el publicador previstos. El contrato operativo completo está en [`mesh-configuration.md`](mesh-configuration.md).

<a id="escrituras-modbus"></a>
### 9.4 Escrituras Modbus

`MODBUS_WRITE`, tipo `0x2C`, ejecuta una acción declarada en `writes[]`. El dispositivo obtiene la función, la dirección y la conversión desde su configuración local. La petición no es una orden arbitraria para escribir cualquier registro recibido por radio.

La petición y `MODBUS_WRITE_RESULT`, tipo `0x2D`, comienzan con `path_count:uint8` y las direcciones del camino. Se admiten hasta 16 direcciones únicas; el gateway solo puede estar en un extremo. El resultado invierte el recorrido. Los offsets siguientes se cuentan después de esa envoltura:

| Offset del cuerpo de petición | Tamaño | Campo |
| --- | --- | --- |
| 0-3 | 4 B | Identificador de operación. |
| 4-7 | 4 B | Vencimiento UTC. |
| 8-11 | 4 B | Firma de la acción configurada. |
| 12 | 1 B | Índice del dispositivo. |
| 13-20 | 8 B | ID de acción, rellenado con ceros. |
| 21 | 1 B | Clase: 0 numérica, 1 bits. |
| 22 | 1 B | Cantidad. |
| 23 | Variable | Valor o bits. |

La clase numérica exige cantidad 1 y un `float64` de 8 B, por lo que el cuerpo mide 31 B. Esta representación puede conservar enteros de 32 bits que la telemetría `float32` no representa exactamente. La clase de bits admite de 1 a 125 booleanos empaquetados desde el bit menos significativo, con cuerpo de `23 + ceil(cantidad / 8)` B, hasta 39 B.

Para consultar el último resultado, el Gateway usa el mismo recorrido y un cuerpo de 16 bytes. Los cuatro primeros bytes son los caracteres ASCII «MLQ1». Siguen el identificador original, el vencimiento UTC de la consulta y la huella de la escritura original, cada uno de 32 bits sin signo en orden de menor a mayor peso. El nodo comprueba el plazo, el identificador y la huella antes de devolver el resultado guardado. La consulta nunca se incorpora a la cola de escrituras ni accede al bus.

El cuerpo de resultado mide 11 B: identificador `uint32`, huella de la petición `uint32`, estado de operación `uint8`, estado Modbus `uint8` y excepción `uint8`.

| Estado | Significado |
| --- | --- |
| 0 | Aceptada. |
| 1 | Confirmada por el dispositivo Modbus. |
| 2 | Caducada. |
| 3 | Acción inexistente. |
| 4 | Valor inválido. |
| 5 | Configuración distinta de la anunciada. |
| 6 | Nodo ocupado. |
| 7 | Error Modbus con resultado conocido. |
| 8 | Resultado incierto. |
| 9 | Error de persistencia. |

El nodo persiste identificador y huella antes de tocar el bus. Un duplicado recupera el resultado conservado y no repite la escritura. Una operación pendiente tras reinicio o una respuesta ausente o dañada después de emitir la escritura puede quedar incierta: no demuestra que el dispositivo no haya aplicado el cambio. El contrato MQTT y la correlación de resultados se describen en [`commands-format.md`](commands-format.md).

<a id="mantenimiento"></a>
### 9.5 Mantenimiento del nodo

`NODE_MAINTENANCE`, tipo `0x28`, contiene `id:uint32`, `action:uint8` y `expires:uint32`, en total 9 B. Acción 1 reinicia el nodo y acción 2 pone a cero los cinco contadores de salud. Solo se consume con origen gateway y destino propio. Esta operación utiliza LoRa, sin salida celular equivalente.

El nodo rechaza operaciones nuevas caducadas o incompatibles con transferencias, configuración pendiente o pruebas de arranque. Reiniciar exige además no tener medidas pendientes de ACK. Se persiste la operación antes de responder y se programan 3 s antes del reinicio. Durante ese intervalo se suspende el nuevo muestreo; se conserva la outbox.

`NODE_MAINTENANCE_RESULT`, tipo `0x29`, tiene 32 B:

| Offset | Tamaño | Campo |
| --- | --- | --- |
| 0-3 | 4 B | ID de operación. |
| 4 | 1 B | Acción. |
| 5 | 1 B | Resultado. |
| 6-9 | 4 B | Fecha de puesta a cero, o cero. |
| 10 | 1 B | Último fallo. |
| 11 | 1 B | Motivo del arranque. |
| 12-31 | 20 B | Cinco `uint32`: arranques, sondeos fallidos, reconfiguraciones de radio, reinicios de radio y reinicios automáticos del nodo. |

Los resultados son 0 aceptación, 1 confirmación, 2 ocupado, 3 fallo de persistencia, 4 caducada o sustituida y 5 muestras pendientes de ACK. A diferencia de `NODE_HEALTH`, aquí los cinco contadores ocupan 32 bits cada uno.

Un duplicado de la última operación consulta su resultado sin ejecutarla otra vez. Un reinicio aceptado no equivale a un arranque confirmado. El gateway exige coincidencia de origen, identificador y acción, y conserva la incertidumbre si no obtiene confirmación.

El gateway descarta los códigos de resultado desconocidos, registra el código recibido y conserva el estado y el plazo de la orden. Un código de rechazo definido sí cierra la orden.

<a id="clases"></a>
### 9.6 Clase declarada y ventanas de escucha

`node.class` admite A y C; C es el valor predeterminado. Estas letras describen políticas del proyecto, no convierten ModuLinkr en LoRaWAN.

El firmware actual mantiene la recepción de radio activa entre transmisiones tanto con A como con C. Declarar A no implementa sueño ni acredita ahorro energético. El gateway consulta la clase al transferir configuración y al enviar escrituras Modbus por LoRa: C puede avanzar sin una recepción previa; A requiere haber oído al nodo, espera una guarda de 1,5 s y utiliza una ventana de 2,5 s. La recepción siguiente renueva esa referencia.

No se generaliza esa regla a todas las órdenes. El transporte de firmware tiene su propia planificación y no sincroniza sus envíos con un futuro receptor A que se durmiera. No existe clase B implementada ni una transición automática temporal de A a C para actualizar.

### 9.7 Consola Modbus RAW

`MODBUS_RAW` (`0x35`) y `MODBUS_RAW_RESULT` (`0x36`) transportan fragmentos de hasta 128 B del cuerpo de solicitud o resultado. Cada fragmento lleva el identificador de operación, la huella del cuerpo, su longitud y el offset. El payload incluye el recorrido para que los relés puedan entregarlo.

En LoRa directo a SF7, el gateway puede consultar al Atom mediante `MODBUS_RAW_QUERY` (`0x37`, 21 B de payload). El Atom devuelve `MODBUS_RAW_READY` (`0x38`, 12 B) con el mismo ticket y el mapa de fragmentos de solicitud recibidos. Ambos controles se envían con TTL 1 y sin lista de saltos. Después de transmitir READY, el Atom reserva 2 s de escucha. El gateway puede enviar un fragmento pendiente en ese turno y mantiene al menos 5 s entre envíos de datos de la solicitud.

### 9.8 Revinculación del Gateway

`GATEWAY_RECOVERY` usa la cabecera de identidad y AES-CCM. Los primeros 18 B del payload contienen la versión `1`, la fase y los 16 B de la operación. Los enteros de varias posiciones se codifican en orden de menor a mayor peso. La primera invitación, los retos, las autorizaciones y las cápsulas usan el contexto de radio anterior.

| Fase | Cuerpo | Payload con cabecera | Dirección |
| --- | --- | --- | --- |
| 1. Invitación | 111 B | 129 B | El Gateway nuevo difunde su UID físico, el anterior, el despliegue, la operación, la generación y la vigencia, con firma P-256 de la autoridad. |
| 2. Reto | 26 B | 44 B | El Atom envía la raíz anterior, la generación que conserva y 16 B aleatorios. La cabecera aporta su dirección, UID y arranque. |
| 3. Autorización | 166 B | 184 B | El Gateway envía el ticket firmado al Atom que emitió el reto, por el recorrido inverso. |
| 4. Cápsula | 109 B | 127 B | El Gateway envía la clave nueva cifrada para ese Atom. El ticket incluye el SHA-256 de la cápsula. |

El ticket ocupa 242 B con la cabecera, el tag y el CRC. La invitación dura como máximo 600 s. La cola y la ruta de recuperación permanecen separadas de las operativas. En una renovación, el Gateway alterna las invitaciones con las claves actual y anterior. Después de registrar la emisión espera al menos 28 s para volver a anunciar. Si se interrumpe antes de guardarla, puede repetir el turno con un nonce distinto. La invitación difundida con la clave actual permite que los repetidores ya migrados reabran el contexto anterior hasta el vencimiento acreditado. Cada repetidor comprueba la firma, la hora y la coincidencia con la operación, la raíz y la generación aplicadas antes de reabrir el contexto y reenviar el anuncio con la clave actual. El contexto anterior solo transporta tramas de recuperación.

Cuando la operación ya está aceptada o tiene un resultado disponible, el Atom responde a la consulta con `MODBUS_RAW_RESULT`. El gateway puede indicar los fragmentos de resultado ya recibidos para recuperar los restantes. Los campos, los plazos y las reglas de recuperación tras un reinicio se detallan en [`raw-modbus-format.md`](raw-modbus-format.md#turnos-en-lora-directo-a-sf7).

<a id="firmware"></a>
## 10. Transferencia e instalación de firmware

La transferencia utiliza `FW_BCAST` tanto para un destinatario individual como para broadcast. El módulo `fwbcast` recibe originales y mezclas, conserva el mapa y entrega la imagen a `fwota` para verificarla. La instalación requiere una orden separada. Recibir todos los fragmentos, verificar el hash e iniciar correctamente la imagen son resultados distintos.

<a id="firmware-transporte"></a>
### 10.1 Mensajes de transferencia

| Tipo | Payload, en orden | Longitud |
| --- | --- | --- |
| `FW_BCAST_OFFER` | `xfer_id:uint32`, `total_len:uint32`, `sha256[32]`, `block_k:uint16`, `block_r:uint8`, versión UTF-8 sin terminador, hasta 32 B. | 43-75 B. |
| `FW_STATUS` | `xfer_id:uint32`, `written:uint32`, `state:uint8`. | 9 B. |
| `FW_BCAST_DATA` | `xfer_id:uint32`, `index:uint16`, fragmento. | 7-166 B. |
| `FW_BCAST_POLL` | `xfer_id:uint32`. | 4 B. |
| `FW_BCAST_MAP` | `xfer_id:uint32`, `part:uint8`, `parts:uint8`, bytes del mapa. | 7-166 B. |

Los originales y las partes del mapa tienen hasta 160 B. El original de índice `i` se coloca en el desplazamiento `160 × i` de la imagen. Los fragmentos pueden llegar fuera de orden. El último original puede ser más corto. Los bits del mapa representan originales recibidos, desde el índice cero y con el bit menos significativo primero.

`FW_STATUS` responde a una oferta dirigida al nodo, no a cada fragmento ni a una oferta broadcast. `written` vale cero en la respuesta actual. Los estados son 0 aceptada, 4 rechazada y 5 error de preparación. Solo el estado 0 permite avanzar la oferta. Los estados desconocidos se descartan y la oferta continúa su espera con los plazos y reintentos vigentes. La recepción se comprueba mediante mapas, no mediante ese contador.

El presupuesto máximo de imagen declarado por `fwota` es 1280 × 1024 B, condicionado por la partición disponible. El anuncio aporta longitud y SHA-256; reanudar exige correspondencia con la transferencia conservada. Los identificadores `0x19` y `0x1A` no forman un segundo transporte de firmware.

### 10.2 Mezclas y reparación

El gateway utiliza por defecto bloques de `K = 128` originales y `R = 10` mezclas. El nodo admite hasta `K = 256` y `R = 16`. El esquema es sistemático: primero originales y después mezclas XOR de subconjuntos de esos originales. Las mezclas no sustituyen la comprobación final del mapa ni del hash.

Con `n_orig` originales, los índices inferiores a `n_orig` identifican originales. Una mezcla `p` del bloque `b` utiliza el índice `n_orig + b × R + p`. El subconjunto se deriva de `(xfer_id, b, p)` mediante aritmética sin signo de 32 bits:

```text
seed = (xfer_id XOR (b × 0x9E3779B1) XOR ((p + 1) × 0x85EBCA6B)) mod 2^32
si seed == 0, seed = 0xA5A5A5A5

next(x):
    x = x XOR ((x << 13) mod 2^32)
    x = x XOR (x >> 17)
    x = x XOR ((x << 5) mod 2^32)
```

La máscara aplica primero `next(seed)` y toma 32 bits del estado resultante, del bit bajo al alto. Se vuelve a aplicar `next()` antes del siguiente grupo. Si no incluye ningún original, se fuerza el bit cero. Para `K = 128` se conservan estos vectores comprobables:

| Transferencia | Bloque | Mezcla | Máscara de 16 B |
| --- | --- | --- | --- |
| `0x00000000` | 0 | 0 | `38537C6895647FA103AE51F0AB35A477` |
| `0x12345678` | 0 | 0 | `9D09E4EF364024B4C75A71B8339917F6` |
| `0x12345678` | 0 | 1 | `D57C7057A0E4B445308E31FD2BE10A52` |
| `0x12345678` | 3 | 7 | `96978D3309F29DAE8796470BCC4376CB` |
| `0xFFFFFFFF` | 19 | 9 | `874F6EDC480C4AA6898AAC1F17534051` |

Los originales recibidos se escriben en flash. Las mezclas y máscaras permiten despejar algunos huecos; no hay garantía de reconstrucción con cualquier pérdida. La consulta de mapas permite reenviar los originales que siguen faltando. La reparación necesita comunicación efectiva con los destinatarios y tampoco garantiza terminar si el enlace permanece caído.

### 10.3 Alcance y uso del canal

Una oferta o fragmento broadcast se consume en los nodos que lo reciben directamente y no se difunde automáticamente por los relays. Los manejadores del nodo pueden reenviar la modalidad dirigida por la ruta descendente. Las respuestas de mapa vuelven al gateway por el padre. La API actual del visor restringe la actualización remota a nodos con enlace LoRa directo al gateway; disponer de reenvío en el protocolo no habilita esa operación desde la interfaz para nodos a varios saltos.

El servicio espacia las emisiones considerando tiempo en aire y oportunidades de recepción, conserva prioridad para ACK y beacons y contabiliza su presupuesto de transmisión. Esos controles no eliminan colisiones ni prueban que una transferencia vaya a completarse con cualquier carga. La normativa de uso de banda no se deduce únicamente del tamaño de trama.

<a id="firmware-instalacion"></a>
### 10.4 Instalación y resultado persistente

`FW_INSTALL`, tipo `0x1C`, tiene 36 B: `xfer_id:uint32` y `sha256[32]`. Antes de seleccionar la partición de arranque se vuelve a comprobar la imagen y se exige preparar correctamente la radio para reiniciar. Un fallo conserva la imagen recibida cuando corresponde y no se interpreta como instalación correcta.

`FW_RESULT`, tipo `0x1D`, contiene `xfer_id:uint32`, `status:uint8` y hasta 64 B de detalle. El manejador actual lo emite para rechazos inmediatos de instalación. El código 1 indica que falta la imagen, el 2 que el hash difiere, el 3 que falló la selección de partición, el 6 que la radio no estaba preparada y el 7 que la firma no fue válida. El arranque se confirma mediante `FW_REPORT`.

`FW_REPORT`, tipo `0x2A`, contiene 46 B:

| Offset | Tamaño | Campo |
| --- | --- | --- |
| 0-3 | 4 B | Identificador de informe, distinto de cero. |
| 4-7 | 4 B | Identificador de transferencia. |
| 8 | 1 B | Fase: 1 recepción, 2 verificación, 3 instalación, 4 arranque. |
| 9 | 1 B | Causa o resultado. |
| 10-11 | 2 B | Originales pendientes al observar el resultado. |
| 12-13 | 2 B | Originales totales; cero cuando no se incluyen esos contadores. |
| 14-45 | 32 B | SHA-256 de la imagen. |

| Causa | Resultado observado |
| --- | --- |
| 0 | Imagen de arranque confirmada. |
| 1 | No existe imagen instalable. |
| 2 | SHA-256 distinto. |
| 3 | Fallo al seleccionar partición. |
| 4 | Reversión, código declarado. |
| 5 | Instalación preparada, arranque pendiente. |
| 6 | Recepción incompleta sin actividad durante 600 s. |
| 7 | Fallo de escritura en flash. |
| 8 | Fallo de borrado de flash. |
| 9 | Falta de memoria. |
| 10 | Fallo de persistencia. |
| 11 | Oferta inválida o partición no disponible. |
| 12 | Fallo al confirmar la imagen de arranque. |
| 13 | Fallo de lectura durante verificación. |
| 14 | Fallo al calcular el hash. |
| 15 | Imagen recibida y verificada. |
| 16 | Arranque con la partición anterior tras preparar instalación. |
| 17 | Imagen nueva sin registro dentro de su ventana de prueba. |
| 18 | Radio no preparada para reiniciar; instalación cancelada. |
| 19 | Firma de publicación ausente, inválida o sin una clave de confianza configurada. |

La imagen distribuida por LoRa directo, difusión, relé o NB-IoT se compone de la aplicación ESP32 y el bloque de firma ECDSA P-256 de espsecure versión 1. El SHA-256 anunciado abarca ambos elementos. En el nodo, la firma se verifica contra la clave pública de publicación compilada, independiente de las claves de transporte. La comprobación se repite desde la partición antes de seleccionar el arranque o usar la imagen como origen de distribución.

El nodo conserva el último informe en `/fwreport.json`; otro resultado lo sustituye. Con radio, registro y padre disponibles se repite cada 60 s hasta `FW_REPORT_ACK`, tipo `0x2B`. Este acuse contiene identificador de informe y de transferencia, dos `uint32`, en total 8 B. El gateway guarda el informe antes de confirmar, y el nodo exige ambos identificadores coincidentes.

Para confirmar la nueva imagen se requiere registro LoRa o contacto celular de la red de firmware, además de que el gestor de arranque acepte la confirmación. La ventana parte de 240 s y puede alcanzar 480 s al avanzar el registro en un perfil lento, según la sección 5. Un informe de imagen verificada no acredita arranque. El código 16 describe la partición observada, sin atribuir por sí solo una causa física. Si falla la persistencia del informe, conservarlo en RAM no garantiza recuperarlo después de un corte.

<a id="quiet"></a>
### 10.5 QUIET

`QUIET`, tipo `0x1E`, contiene `start_epoch:uint32` y `duration_s:uint16`, en total 6 B. Solicita retener la cola de transmisión durante un intervalo absoluto. Se requiere hora sincronizada y una duración entre 1 y 900 s.

El nodo renueva la retención en tramos de 1500 ms mientras la ventana sigue activa. El muestreo continúa. Cuando quedan cuatro posiciones o menos en la outbox, cancela el silencio para permitir drenaje. El gateway recorta la duración solicitada según el intervalo de medidas observado; sin historia suficiente utiliza 5 s como referencia.

La propagación actual tiene un límite: `handleQuiet()` llama al reenvío descendente que busca una ruta para `dest_id`. El constructor del gateway emite broadcast con `dest_id = 0`, y no existe una ruta inversa hacia esa dirección ni un mecanismo de eco de QUIET equivalente al beacon. Por tanto, no está implementada la propagación de esta petición a toda la malla. No se presupone silencio coordinado en nodos que no reciben directamente el anuncio.

<a id="serial"></a>
## 11. Enlace interno entre Pi y la radio

El módulo de radio LoRa recibe y transmite radio; el Pi valida el protocolo, cifra y descifra, construye ACK y beacons y guarda las medidas. El enlace entre ambos es texto por USB CDC, con una línea terminada en salto de línea por mensaje. No viaja por el aire LoRa.

### 11.1 Recepción y transmisión de tramas

El módulo de radio LoRa entrega cada recepción como:

```text
[rx] #<numero> len=<bytes> rssi=<valor> snr=<valor> hex=<trama_hexadecimal>
```

El hexadecimal contiene la trama completa, incluido el sobre de seguridad si está activo y el CRC de aplicación. RSSI y SNR son metadatos del receptor, no campos de la cabecera LoRa de ModuLinkr. El filtro de red del módulo de radio LoRa utiliza el byte 1; la validación de versión, identidad, payload y seguridad corresponde al Pi.

La radio LoRa captura RSSI y SNR del paquete y rearma la recepción antes de escribir la línea al Pi. Una interrupción del SX1262 durante esa escritura queda pendiente para la vuelta siguiente.

El Pi ordena transmitir y recibe el resultado local con estas líneas:

```text
TX <id> <trama_hexadecimal>
[tx] id=<id> len=<bytes> tx=<codigo> rx=<codigo> total=<acumulado>
[radio-rx] status=<codigo>
```

El identificador de 16 dígitos hexadecimales en minúscula distingue cada orden serie. El Pi coteja el identificador y la longitud antes de contabilizar el resultado. `tx=0` indica que la radio emitió la trama. `rx=0` indica que volvió a recepción. El acumulado de la radio LoRa aumenta al emitir, aunque falle el regreso a recepción. Los cambios posteriores del estado de recepción se informan mediante `[radio-rx]`. El ACK del destinatario final confirma la entrega por radio.

El Pi sigue leyendo el USB y descarta por completo las líneas que superan 1024 bytes antes del salto de línea. Solo interpreta una recepción si la longitud declarada coincide con los bytes hexadecimales y está entre 13 y 242 bytes. Da prioridad a los ACK de telemetría sobre las otras respuestas pendientes. Los plazos y los contadores de intento de configuración, órdenes y firmware avanzan al escribir al USB. La separación cubre el tiempo de escritura, el tiempo de aire y una guarda de recepción de 60 ms. La confirmación local puede prolongar esa guarda. Si falta, se conserva un margen adicional de 250 ms desde la estimación. El vencimiento no repite la orden serie.

<a id="serial-oled"></a>
### 11.2 Pantalla y recuperación Wi-Fi

El Gateway envía la dirección HTTPS del asistente mientras se configura y la dirección de la identidad web una vez activado. En contenedor, se utiliza la dirección del anfitrión publicada para el visor, con su puerto. La pantalla muestra el host del origen HTTPS alineado a la derecha. La IPv4 se presenta en una línea con la fuente grande. El refresco utiliza `MODULINKR_OLED_S`, 5 s por defecto.

```text
OLED_ACCESS <https_origin> <online_nodes> <total_nodes>
OLED_ACCESS <https_origin> -
OLED_ACCESS -
OLED_INSTALLING <direccion_https>
OLED_SETUP <direccion_https> <codigo> <segundos>
```

En operación se muestra la IPv4 de administración con enlace. Se da prioridad a Ethernet y se utiliza Wi-Fi si se pierde el enlace por cable. La orden `OLED_ACCESS -` indica que no se dispone de una dirección de acceso.

El Pi comunica el número de nodos en línea y el total de identificadores distintos que figuran en el estado de red, los catálogos y las vinculaciones de identidad del visor. Se utiliza el estado de entrega de cada nodo. Si falta una clasificación o la observación tiene más de 35 s, se envía `-` después de la dirección y se muestra «Sin datos». Si se confirma que ningún nodo está en línea, se muestra el cero junto al total.

La orden `OLED_INSTALLING` muestra «Continúa en el navegador» mientras la sesión del asistente está activa tras usar el código. La orden `OLED_SETUP` incluye el código de ocho dígitos ASCII y su vigencia restante, entre 1 y 900 segundos. La vista muestra la IP y el código en letra grande junto al símbolo compacto. El código se borra al cambiar de vista, al vencer o al perder el enlace serie.

Durante el hotspot se utiliza `WIFI_AP` con SSID, dirección HTTPS y contraseña temporal, separados por tabuladores. Se muestran el SSID, la contraseña completa, la IP y la indicación de PRG. La contraseña no se retransmite por LoRa ni se devuelve en el log serie. El botón PRG, mientras se muestra el hotspot, produce `[wifi] retry`. El procedimiento y la gestión de credenciales se describen en [`wifi-recovery.md`](../../gateway/pi-service/wifi-recovery.md).

Cuando el recuperador confirma la fase `reconnecting`, el Pi envía `OLED_WIFI_CONNECTING`. En español, la radio LoRa muestra «Conectando a la red Wi-Fi» y limpia la contraseña del hotspot anterior. El estado de IP, hotspot o reinicio posterior sustituye este aviso. El límite sin actualización es de 20 s.

```text
OLED_LOCALE <locale>
```

El Pi envía el idioma de instalación guardado en `locale` de `/api/ajustes` antes de cada refresco ordinario o de hotspot. Los valores admitidos son `es`, `en`, `ca`, `ca-valencia`, `eu`, `gl` y `oc-aranes`. El valor inicial es `es`. La radio LoRa conserva el último idioma en NVS para mostrarlo desde el arranque. Una orden válida con un idioma distinto actualiza el dibujo. Se descartan los valores desconocidos y la orden no modifica el plazo de estado.

En español, la pantalla indica «Iniciando la radio LoRa» con el logo horizontal monocromo antes de la pausa serie. Un estado ordinario o de hotspot vence a los 20 segundos sin actualización. Al vencer, aparecen «Gateway» y «Sin respuesta». Si se conoce una dirección del Gateway, en español se indica abrir el visor web. La contraseña temporal se elimina de la memoria de pantalla al salir del hotspot. Las órdenes de radio y las consultas de versión no renuevan el estado de pantalla.

```text
OLED_RESTART <id>
[oled] id=<id> state=restarting
```

La orden de mantenimiento programada para reiniciar el Gateway permite mostrar «Reiniciando el Gateway» en español. El comprobante se emite tras actualizar la pantalla. Un nuevo estado válido termina esa indicación y, tras 90 segundos sin noticias, se informa de pérdida de comunicación. Un reinicio de los servicios web o de comunicaciones utiliza sus controles previos.

La radio LoRa presenta «Radio LoRa» y «No disponible» al fallar la inicialización, quedar sin perfil válido o agotar los reintentos de recepción. El aviso sustituye la vista de arranque o IP y se retira al volver a recepción correctamente. Los estados de recuperación Wi-Fi, inicio del Gateway y pérdida del enlace serie conservan sus indicaciones.

Se centra el logotipo completo de ModuLinkr de 118 × 19 píxeles al iniciar la radio, reiniciar el Gateway y restablecer la conexión Wi-Fi. Se utiliza la versión de 94 × 15 píxeles en operación, durante la sesión del asistente en el navegador y en los avisos de falta de respuesta del Gateway o de radio no disponible. Se reserva el símbolo de 19 × 19 píxeles para las vistas con el código de acceso, sin conexión de red y con el punto de acceso de recuperación activo.

<a id="serial-radio"></a>
### 11.3 Parámetros de radio

```text
RADIO <id> <network_id> <frequency_hz> <sf> <bw_khz> <tx_dbm> <band>
[radio] id=<id> net_id=<network_id> freq_hz=<frequency_hz> sf=<sf> bw_khz=<bw_khz> status=<codigo> rx=<codigo> valid=<0|1> tx_dbm=<tx_dbm> band=<LF|HF|NONE>
```

Se indica el identificador de red de 1 a 254, la frecuencia central en hercios, el factor de dispersión de 7 a 12, el ancho de banda de 125, 250 o 500 kHz, la potencia de 2 a 22 dBm y la banda declarada. La radio LoRa comprueba que el canal completo quede entre 470 y 510 MHz para `LF` o entre 863 y 928 MHz para `HF`. El Gateway aplica además los límites de la región seleccionada. La palabra de sincronización y la tasa de codificación quedan fuera de la orden.

Al arrancar se mantiene el transceptor en reinicio hasta recibir un perfil válido. Si falla el cambio, se intenta restablecer el último perfil comprobado. Con `valid=0` se devuelven ceros y `band=NONE`. El Gateway exige el identificador de la solicitud vigente, los seis parámetros solicitados y `status=0 valid=1`. Solo se permite transmitir tras confirmar la recepción con `rx=0` o con una recuperación posterior mediante `[radio-rx] status=0`. Si falta el acuse, se solicita de nuevo el perfil.

El acuse acredita la configuración aplicada por el firmware. Para identificar la variante física se comprueba la referencia impresa en la placa de radio LoRa y en la base de cada nodo. También se comprueba la banda de cada antena. El acuse no identifica la antena ni mide la potencia radiada.

`FW?` conserva la respuesta `[fw] version=<version>`. La fecha de observación se actualiza al recibir una respuesta válida o el banner de arranque. El arranque de la radio LoRa requiere confirmar el perfil de nuevo. El actualizador admite hasta 32 segundos para comprobar la versión por USB, antes y después de escribir el firmware. El sondeo termina al recibir una respuesta y cubre la pausa configurable de hasta 20 segundos si la apertura del puerto reinicia la radio LoRa.

El código local `-30001` indica argumentos inválidos y `-30002` indica radio no disponible para la orden. Si la radio LoRa rechaza un TX con `-30002` aunque esté en recepción, el Pi vuelve a solicitar el perfil. Así se recupera el enlace aunque se haya perdido el banner de arranque.

La instalación del enlace requiere actualizar el servicio del Pi y el firmware de la radio LoRa como una sola intervención. El Pi espera la confirmación del perfil antes de habilitar LoRa.

### 11.4 Pausa de arranque serie

```text
STARTUP <id> <seconds>
[startup] id=<id> status=<codigo> delay_s=<seconds>
```

Tras confirmar el perfil de radio, el Pi solicita la pausa que la radio LoRa aplicará en su siguiente arranque. El ajuste admite enteros de 0 a 20 segundos y utiliza 5 segundos por defecto. Se lee de `/etc/modulinkr/serial_startup.json` en la clave `serial_startup_delay_s`. Con valor cero se omite la pausa configurable. La radio LoRa conserva el valor en NVS y lo puede leer aunque el Pi esté apagado. La respuesta devuelve el valor almacenado y el resultado. `0` indica aceptación, `-30001` indica argumento inválido y `-30003` indica que no se pudo guardar el ajuste.

La espera se ejecuta antes de los primeros registros de aplicación, después de la apertura y espera normal de USB CDC. Se añade margen a la primera confirmación de perfil de la conexión para cubrir el tiempo de arranque de la placa. Los demás intentos conservan su plazo habitual. El arranque del Atom controla la misma pausa en `node.serial_startup_delay_s` de su `config.json` local.

La respuesta de `STARTUP` se espera hasta 12 segundos. Si llega después, se puede confirmar al coincidir el identificador de la única orden emitida en esa apertura. La reapertura del puerto descarta las respuestas anteriores.

<a id="validacion"></a>
## 12. Validación y referencia de tamaños

### 12.1 Recepción

El nodo y el Pi comprueban longitud coherente con el modo de seguridad, CRC, versión exacta y, cuando procede, MIC. Se comprueban red, identidades y destinatarios antes de ejecutar la función del mensaje. Cada manejador valida después su payload, recorrido, identificador de operación y condiciones específicas.

El Pi descarta sin ACK los errores de decodificación y registra la causa en `frame.dropped`. Distingue longitud, CRC, versión, identidad física incompleta y payload inválido. Solo un rechazo de la comprobación de autenticidad de AES-CCM incrementa `micfail`.

El Pi solo confirma datos que le llegan con `hop_dst = 255` y destino final gateway. Oír físicamente una trama de un nodo hacia otro vecino no autoriza a confirmarla. Puede utilizar ese tráfico para observación de estado después de validar su identidad. El nodo también puede observar identidades de una recepción autenticada antes de descartarla como tráfico dirigido a otro salto.

Las longitudes indicadas en las tablas describen el formato emitido. El manejo habitual de una trama inválida es descartarla sin emitir un ACK de error.

En el Pi, `protocol.py` conserva constructores intermedios con cabecera de 11 B y una constante interna `0x3B`. `identity_frame()` transforma esa representación a cabecera de 48 B, identidad y cifrado 4.0 antes de transmitir. `parse_frame()` admite solo `0x40`. Esas constantes internas no describen un segundo formato admitido en el aire. La copia de constantes del módulo de radio LoRa también contiene valores anteriores; su función operativa es transportar bytes y filtrar red, no decidir el formato del payload.

### 12.2 Tamaños y tiempo de transmisión calculado

La tabla utiliza SF7, BW125, CR 4/5, preámbulo de ocho símbolos, cabecera física explícita y CRC físico activo. Los tiempos proceden de `protocol.toa_ms()` y están redondeados hacia arriba. Son cálculos por emisión, no mediciones de banco ni latencias de entrega. No incluyen esperas, colisiones, reintentos, recepción del ACK ni publicación celular.

| Mensaje | Payload | Trama sin seguridad | Trama con seguridad | Tiempo calculado con seguridad |
| --- | --- | --- | --- | --- |
| HEARTBEAT básico | 4 B | 54 B | 62 B | 119 ms |
| HEARTBEAT de supernodo | 6 B | 56 B | 64 B | 119 ms |
| BEACON | 7 B | 57 B | 65 B | 124 ms |
| WELCOME | 5 B | 55 B | 63 B | 119 ms |
| ACK | 11 B | 61 B | 69 B | 129 ms |
| TELEMETRY_ROUTE, dos lecturas, traza inicial, sin plan | 18 B | 68 B | 76 B | 139 ms |
| FW_BCAST_DATA con 160 B de imagen | 166 B | 216 B | 224 B | 354 ms |

Cada relay consume su propio tiempo de transmisión y, si añade su dirección, modifica el tamaño. Por ejemplo, la medida de dos lecturas pasa de payload de 18 a 19 B tras un relay. Para estimar carga se debe incluir tanto tráfico propio como reenviado y respuestas.

<a id="fuentes"></a>
### 12.3 Implementación y documentos relacionados

Las funciones de construcción, recepción y aplicación son la referencia para comprobar cambios. Los comentarios que aún mencionan números de versión, tamaños o apartados antiguos no sustituyen su implementación.

| Materia | Fuente principal |
| --- | --- |
| Tipos, offsets y límites | [`protocol.h`](../../nodo/src/protocol.h). |
| Construcción, cifrado y recepción en el nodo | [`lora.cpp`](../../nodo/src/lora.cpp), `buildAndSend()`, `buildNonce()`, `buildAad()` y `handleRawFrame()`. |
| Sesiones, UID y conflictos en el nodo | [`device_identity.cpp`](../../nodo/src/device_identity.cpp). |
| Padre, vecinos y rutas inversas | [`mesh.cpp`](../../nodo/src/mesh.cpp) y [`mesh.h`](../../nodo/src/mesh.h). |
| Registro, búsquedas, ACK y despacho de mensajes | [`main.cpp`](../../nodo/src/main.cpp). |
| Recorridos de telemetría | [`route_trace.h`](../../nodo/src/route_trace.h). |
| Pendientes y conservación de medidas | [`pending.cpp`](../../nodo/src/pending.cpp) y [`outbox.cpp`](../../nodo/src/outbox.cpp). |
| Catálogo mediante supernodo | [`catalog_relay.h`](../../nodo/src/catalog_relay.h) y [`catalog_transport.h`](../../nodo/src/catalog_transport.h). |
| Órdenes Modbus | [`command_wire.h`](../../nodo/src/command_wire.h) y [`write_commands.cpp`](../../nodo/src/write_commands.cpp). |
| Configuración y actualización | [`cfgota.h`](../../nodo/src/cfgota.h), [`fwbcast.cpp`](../../nodo/src/fwbcast.cpp) y [`fwota.cpp`](../../nodo/src/fwota.cpp). |
| Parser y serialización del Pi | [`protocol.py`](../../gateway/pi-service/protocol.py), `parse_frame()`, `identity_frame()` y `parse_catalog()`. |
| Procesamiento y confirmaciones del Pi | [`gateway_service.py`](../../gateway/pi-service/gateway_service.py), [`buffer.py`](../../gateway/pi-service/buffer.py) y [`identity.py`](../../gateway/pi-service/identity.py). |
| Extensiones de catálogo en Python | [`modbus_command.py`](../../gateway/pi-service/modbus_command.py), `catalog_tail()`. |
| Transporte local y radio del gateway | [`main.cpp` del módulo de radio LoRa](../../gateway/lora-radio/src/main.cpp). |
| Restricciones de la actualización desde el visor | [`otaapi.py`](../../gateway/pi-web/otaapi.py). |

[`node-config.md`](node-config.md) define el JSON de configuración; [`batch-format.md`](batch-format.md) describe el transporte MQTT de medidas y catálogos; [`commands-format.md`](commands-format.md) y [`mesh-configuration.md`](mesh-configuration.md) desarrollan las operaciones remotas. [`identity-safety.md`](identity-safety.md) y [`identity-files.md`](identity-files.md) recogen las condiciones de identidad y conservación de datos. [`mac.md`](mac.md) y [`radio-recovery.md`](radio-recovery.md) describen acceso al canal y recuperación de radio.
