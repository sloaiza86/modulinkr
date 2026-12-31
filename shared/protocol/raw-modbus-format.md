# Intercambio RAW Modbus

La Consola Modbus utiliza solicitudes RTU independientes del catálogo de escrituras. Cada operación conserva nodo, UID físico, firma de configuración, solicitud y resultado. La entrega admite LoRa directo, LoRa con relés y NB-IoT mediante supernodo.

## API y registro

La API expone GET /api/modbus/raw/nodes, POST /api/modbus/raw/nodes/{origin}/requests y GET /api/modbus/raw/requests/{identifier}. Los operationId son listRawModbusNodes, sendRawModbusRequest y getRawModbusRequest. Las rutas utilizan la autenticación vigente del visor. El POST exige la cabecera X-Modulinkr-Command con valor 1, además de las protecciones comunes de sesión y origen.

La respuesta de nodos agrupa las medidas y operaciones admitidas en `devices[].reads` y `devices[].writes`. Se cruza el índice del dispositivo con la dirección declarada de cada lectura. No se ofrece el catálogo de un equipo si no se puede acreditar su identidad. El asistente puede calcular una trama a partir de esos datos o de una dirección manual. La preparación es local, no crea una operación y conserva el editor RAW. Para escribir desde el catálogo se valida el valor físico con las restricciones de la operación. Se aplica la conversión inversa de escala y desplazamiento, el formato numérico y el orden de bytes. El modo Guiado recibe los registros sin signo en el orden de transmisión.

La consola envía en `X-Modulinkr-Catalog-Revision` la revisión `catalog_revision` del destino. Se calcula un SHA256 de su UID, arranque, número de nodo, versión del catálogo, configuración RAW y definiciones de lectura y escritura. Se comprueba de nuevo en la transacción de registro y antes de iniciar o continuar una transferencia. Un cambio de escala, dirección o tipo puede invalidar la preparación aunque se mantenga la firma de bus. Una solicitud que siga en cola se rechaza y una transferencia parcial se marca como incierta. La cabecera complementa el control de identidad y la firma de bus. El formato radio no cambia. Una solicitud que haya llegado al nodo puede haberse ejecutado antes de que el Gateway reciba un nuevo catálogo.

El cuerpo del POST contiene exactamente device_uid, signature, slave_id, request_hex y confirm. La dirección admite 1 a 247. La ADU contiene de 4 a 256 bytes, con CRC incluido y byte bajo del CRC primero. Se comprueban formato, función, dirección y CRC. Las funciones conocidas comprueban también cantidades, longitud, valores y el final del rango de direcciones. Las funciones 0x01 a 0x04 se consideran lecturas; las restantes necesitan confirm true. El modo RAW no evita la validación del servidor ni la identidad física.

SQLite conserva las operaciones en modbus_raw_requests, sin alterar mediciones o escrituras existentes. Solo se admite una operación activa por nodo, contando también modbus_commands. La configuración y el mantenimiento conservan sus exclusiones. Los estados queued, sending, sent y accepted son activos; completed, modbus_error, rejected y uncertain son terminales para la entrega. Una respuesta final válida puede resolver un resultado uncertain posteriormente.

Un cambio o conflicto de identidad física marca inmediatamente como inciertas todas las operaciones activas del destino, incluidas las ya aceptadas por el nodo. Se conserva su UID original y no se presenta la espera como si correspondiera al equipo actualmente asignado al mismo ID.

## Capacidad y firma

El catálogo añade la extensión 0x58, versión 1, después de los descriptores de medidas y antes de la extensión de ubicación. Contiene signature:uint32, device_count:uint8 y, por dispositivo, slave_id:uint8 y nombre con longitud de un byte. Se permiten hasta cuatro dispositivos. La firma FNV-1a cubre baudrate:uint32, parity:uint8, stopbits:uint8, device_count:uint8 y las direcciones de los dispositivos en orden. Un cambio de esos parámetros invalida la solicitud preparada.

La capacidad se comprueba tanto en el destino como en los relés del recorrido. Un catálogo sin esa declaración no habilita envío RAW. Esto expresa disponibilidad de la nueva función y no introduce formatos de compatibilidad para versiones públicas anteriores.

## Cuerpos binarios

Los enteros del sobre interno utilizan little-endian. Los bytes de la ADU Modbus conservan exactamente el orden introducido y validado por el usuario.

| Solicitud | Tamaño |
| --- | --- |
| id | uint32 |
| expires | uint32, segundos Unix |
| signature | uint32 |
| request_length | uint16 |
| request | request_length bytes, máximo 256 |

| Resultado | Tamaño |
| --- | --- |
| id | uint32 |
| fingerprint | uint32, FNV-1a del cuerpo completo de solicitud |
| status | uint8 |
| modbus_status | uint8 |
| duration_ms | uint32, duración del intercambio en el bus |
| response_length | uint16 |
| response | response_length bytes, máximo 256 |

Los códigos status conservan la distinción usada por las órdenes: 0 acepta la solicitud; 1 confirma una respuesta válida; 2 rechaza por caducidad; 4 rechaza la petición; 5 indica configuración cambiada; 6 indica ocupación; 7 conserva una excepción Modbus; 8 expresa incertidumbre; 9 indica fallo de persistencia. El código 3 queda reservado al rechazo de una petición no reconocida. modbus_status conserva los valores del driver: 0 correcto, 1 timeout, 2 CRC incorrecto, 3 excepción, 4 respuesta inválida, 5 respuesta corta y 6 driver no inicializado.

## Fragmentación y transporte

MODBUS_RAW utiliza 0x35 y MODBUS_RAW_RESULT utiliza 0x36. Los valores 0x32 a 0x34 se reservan para firmware por red. La envoltura de recorrido conserva path_count y hasta 16 IDs, con validación de origen, destino y salto anterior. El cuerpo se divide en fragmentos de hasta 128 bytes. Cada fragmento comienza con id:uint32, checksum:uint32, total_length:uint16 y offset:uint16. checksum es FNV-1a del cuerpo que se reconstruye, distinto del CRC de la ADU. El máximo reconstruido es 272 bytes, suficiente para 256 bytes de respuesta y su cabecera.

Los fragmentos se aceptan fuera de orden y los duplicados deben coincidir. No se accede al bus con una solicitud parcial o con huella incorrecta. La radio conserva la envoltura vigente de identidad y cifrado; la fragmentación no la sustituye. Los relés conservan el recorrido y su siguiente salto.

El gateway elige LoRa cuando dispone de recorrido y radio. En su defecto utiliza una ruta celular disponible. La operación conserva el transporte y el recorrido seleccionados. En el enlace LoRa directo a SF7 puede solicitar un turno por fragmento. En los demás casos persiste el índice antes de enviar cada fragmento una sola vez. La solicitud caduca a los 300 s. Se admiten otros 30 s para recuperar el resultado.

MQTT conserva los temas de órdenes y respuestas del despliegue, QoS 1 y ausencia de retención. El sobre añade kind con valor modbus_raw y fragment en hexadecimal. La petición conserva schema_version 4.0, deployment_id, destination_uid, target_uid y path. El resultado contiene origin, device_uid del publicador, publisher_boot y target_uid del ejecutor. El gateway contrasta el publicador y el UID del destino con la operación y las asignaciones físicas vigentes. El supernodo puede reenviar los fragmentos de resultado al broker sin reconstruir el conjunto.

El Gateway mantiene pendiente el siguiente fragmento mientras el tema de órdenes de ese supernodo espera un PUBACK. La espera ocurre antes de reservar el fragmento y respeta el plazo de la operación. Si el Gateway confirma que el primer fragmento se rechazó antes de salir o quedar en cola en MQTT, libera su reserva y registra `rejected` con `delivery_unavailable` y cero fragmentos. Un rechazo comprobado de un fragmento posterior libera solo la reserva de ese fragmento y deja la operación `uncertain`. Si el resultado de la publicación es indeterminado, se conserva la reserva. Una pérdida de conexión durante una publicación QoS 1 puede dejar el mensaje en la cola del cliente para el siguiente enlace. El Gateway evita repetir automáticamente un fragmento que pudo salir y una respuesta final válida puede aclarar el resultado.

## Turnos en LoRa directo a SF7

El gateway envía `MODBUS_RAW_QUERY` (`0x37`) y el Atom puede responder con `MODBUS_RAW_READY` (`0x38`) o con el resultado de la operación. Se habilita este intercambio cuando el recorrido es directo, el enlace utiliza SF7 y el catálogo del Atom anuncia capacidad RAW y firmware desde `0.0.98`. Ambos mensajes de control llevan la cabecera física del protocolo 4.0, TTL 1 y el cifrado configurado. Su payload comienza en el offset 0 sin lista de saltos. La solicitud `0x35` y el resultado `0x36` conservan su envoltura de recorrido.

| Campo | Tipo | Offset en QUERY (21 B) | Offset en READY (12 B) | Significado |
| --- | --- | --- | --- | --- |
| `id` | `uint32` | 0 | 0 | Identificador de la operación. |
| `fingerprint` | `uint32` | 4 | 4 | FNV-1a del cuerpo completo de la solicitud. |
| `expires` | `uint32` | 8 | | Caducidad original en segundos Unix. |
| `total` | `uint16` | 12 | 8 | Longitud del cuerpo de solicitud, de 18 a 270 B. |
| `ticket` | `uint8` | 14 | 10 | Identificador de esta consulta, distinto de cero. El Atom lo copia en READY. |
| `status_only` | `uint8` | 15 | | 0 permite conceder un turno. 1 solicita el estado o el resultado. |
| `result_hash` | `uint32` | 16 | | FNV-1a del cuerpo de resultado en reconstrucción. Cero si todavía no se recibió ningún fragmento. |
| `result_mask` | `uint8` | 20 | | Fragmentos del resultado que ya recibió el gateway. |
| `received` | `uint8` | | 11 | Fragmentos de la solicitud que ya recibió el Atom. |

En ambas máscaras, los bits 0, 1 y 2 representan los offsets 0, 128 y 256 del cuerpo correspondiente. Por ejemplo, si se esperan dos fragmentos y READY devuelve `0x01`, el gateway puede enviar el segundo.

El Atom concede el turno con el reloj sincronizado, la radio en condiciones de transmitir y la cola libre. Las operaciones de configuración, actualización y mantenimiento pueden aplazar la respuesta. Cuando el módulo RAK confirma que terminó de transmitir READY (`TXP2P DONE`), el Atom retiene su cola de transmisión durante 2 s para escuchar. El gateway solo utiliza un READY del nodo previsto que coincida en ID, huella, longitud y ticket. Cada turno admite un único fragmento pendiente.

El gateway cuenta esos 2 s desde el envío de QUERY, que ocurre antes de que el Atom termine de responder. Descuenta el tiempo de aire del fragmento, el tiempo de escritura por serie y un margen de 200 ms. Antes de escribir comprueba que aún queda tiempo. La entrega respeta la identidad física, la disponibilidad de radio, el presupuesto de aire, la ventana de los nodos de clase A y las exclusiones por operaciones activas. Un turno perdido o vencido necesita una nueva consulta.

Entre dos envíos de datos de la operación coordinada transcurren al menos 5 s, también cuando se recupera un fragmento perdido. El gateway espera a que se cumpla ese intervalo antes de solicitar otro turno de datos. La entrega LoRa sin turnos conserva un intervalo de 10 s. El modo coordinado admite hasta tres intentos por índice y hasta 64 consultas por operación. El intervalo mínimo entre consultas comienza en 3 s y aumenta 1 s cada dos consultas hasta 12 s. La caducidad y la disponibilidad de radio pueden reducir el número efectivo de intentos.

El gateway guarda en SQLite el ticket, la próxima consulta y las reservas por índice en `modbus_raw_delivery`. Antes de escribir el fragmento por serie persiste la reserva y la hora en la operación. Si la salida confirma que lo rechazó antes de escribir, libera esa reserva. Si se interrumpe el proceso, conserva la reserva. Tras arrancar, descarta los turnos anteriores y respeta los 5 s incluso si el reloj civil avanzó. La recuperación utiliza el mismo ID y la misma huella. Si vence la solicitud sin ninguna reserva de datos, se registra `rejected` con `request_expired`. Si ya pudo salir un fragmento y termina también el plazo de recuperación sin resultado, se registra `uncertain` con `result_unconfirmed`.

Al recibir la aceptación, el gateway pasa a consultar únicamente el resultado. Una respuesta final parcial también activa esa consulta. El Atom devuelve los fragmentos que faltan si coincide `result_hash`, o el resultado completo si la huella difiere. Una aceptación tardía conserva la reconstrucción parcial. Si el gateway se reinicia con la aceptación registrada, pide el resultado completo porque los fragmentos parciales estaban en memoria. Una consulta de estado nunca ejecuta Modbus. Si el Atom desconoce el resultado devuelve el estado 8.

## Ejecución y recuperación

El bucle principal ejecuta RAW fuera del muestreo y de las ventanas ocupadas por radio, configuración o firmware. La UART mantiene baudrate, parity y stopbits de la configuración del nodo. La solicitud no reconfigura el bus ni el dispositivo. Se conserva el intervalo entre transacciones del dispositivo conocido, o 250 ms para una dirección manual.

Antes de escribir en la UART se persisten ID, huella y estado aceptado. El último resultado completo se guarda en LittleFS. La misma solicitud devuelve el resultado almacenado sin acceder de nuevo al bus. El mismo ID con otro cuerpo se rechaza. Un ID anterior no se ejecuta. Si el Atom arranca con una aceptación persistida y sin resultado final, devuelve estado 8. El gateway registra `uncertain` y deja `modbus_status`, `duration_ms` y `response_hex` en nulo cuando el Atom carece de evidencia del intercambio. Un timeout que el driver sí midió conserva su código y duración. Ante un corte de alimentación durante la transacción, el registro impide repetir automáticamente la orden sobre RS-485.

El plazo para recibir el primer byte empieza al terminar de transmitir la petición. Una vez iniciada la respuesta, el silencio RTU delimita la trama y el driver rechaza más de 256 bytes. Se comprueban CRC, dirección, función y estructura de las respuestas conocidas. Las respuestas cortas o corruptas se conservan como evidencia de error. La duración incluye la transmisión y la espera en el bus. La ausencia de respuesta no confirma que una escritura no se haya ejecutado. completed confirma la respuesta Modbus y no la actuación física de un equipo.
