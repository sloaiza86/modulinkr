# Actualización de firmware por distribuidores y NB-IoT

La ampliación utiliza originales de 160 B y el mismo escritor de partición por LoRa y NB-IoT. El gateway autoriza la imagen, los destinatarios, el distribuidor y la vigencia. Los equipos auxiliares pueden almacenar y distribuir sin permiso para instalar. En modo compartido continúa la adquisición. La reserva exclusiva requiere `pause_sampling`.

## Contrato de transporte

Se asignan `FW_NETWORK_CONTROL = 0x32`, `FW_NETWORK_DATA = 0x33` y `FW_NETWORK_RESULT = 0x34`. Los controles y resultados llevan `version:u8 = 1`, `operation:u8`, `request_id:u32`, `expires_at:u32`, `device_uid:6`, `path_count:u8`, recorrido de hasta 16 direcciones, cuerpo y etiqueta de autenticación de 16 B. Los enteros son little endian. El bit 7 de operación identifica una respuesta.

La etiqueta es HMAC-SHA-256 truncado a 16 B sobre `ModuLinkr firmware network v1`, UID del gateway y todos los bytes anteriores a la etiqueta. Se utiliza la clave de seguridad del despliegue; la ampliación exige seguridad habilitada. La autorización del hash completo acredita al coordinador del despliegue; la firma independiente del fabricante sigue fuera de este contrato. Ninguna clave nueva se guarda en el repositorio.

Los controles caducan como máximo en 600 s. Se conservan el identificador y la etiqueta de las últimas órdenes que modifican autorizaciones o recorridos de respuesta para rechazar reactivaciones anteriores a una cancelación. Un reintento idéntico es idempotente. El destinatario y los saltos se comprueban por identidad física y recorrido. El resultado conserva el UID y la firma de su origen aunque lo retransmita otro equipo.

MQTT utiliza los canales `cmd` y `cmd/response` existentes con `schema_version = 4.0`, `kind = firmware`, `deployment_id`, `origin` y `body` hexadecimal. Cada orden celular entrega como máximo un original. El JSON completo debe caber en la cola existente de 768 B; un límite de software no acredita rendimiento físico del SIM7028. El broker de la VM entrega los mensajes, mientras el gateway conserva la coordinación y el artefacto. Completar una campaña con el gateway apagado requiere un repositorio celular independiente posterior.

| Código | Operación | Cuerpo |
| --- | --- | --- |
| 0 | `probe` | Vacío; responde revisión, capacidades y huecos de outbox, y actualiza el recorrido autenticado para informes. |
| 1 | `authorize` | Transferencia u32, tamaño u32, SHA-256 de 32 B, UID de fuente de 6 B, dirección de fuente u8, flags u8, presupuesto de aire por hora en ms u32 y versión de hasta 32 B. |
| 2 | `original` | Transferencia u32, índice u16 y original. Solo en el adaptador celular directo. |
| 3 | `map` | Transferencia u32 y página u8; devuelve hasta 96 B de mapa persistido. |
| 4 | `install` | Transferencia u32 y SHA-256; exige permiso y margen de 300 s. |
| 5 | `report_ack` | Identificador de informe u32 y transferencia u32. |
| 6 | `serve` | Transferencia u32, primer original u16 y cantidad u16, hasta 16 originales por turno. |
| 7 | `reserve_prepare` | Token de ventana u32, cierre de ventana u32 y política u8 con valor 1 para pausar el muestreo. |
| 8 | `reserve_activate` | Mismo cuerpo de 9 bytes. Requiere la preparación persistida. |
| 9 | `reserve_release` | Token de ventana u32. |
| 10 | `cancel` | Transferencia u32; conserva los originales y retira permisos. |
| 11 | `report` | Los 46 B de `FW_REPORT`, en respuestas espontáneas. |

Los flags de autorización son permiso de instalación (bit 0), reserva de radio obligatoria (bit 1) y excepción explícita de duty cycle (bit 2). Las respuestas comienzan por estado u8: `accepted = 0`, `invalid = 1`, `busy = 2`, `storage_error = 3`, `no_image = 4`, `capacity = 5`, `expired = 6`. La autorización responde además si la imagen está completa y si ya corre confirmada. El mapa incluye transferencia u32, total de originales u16, página u8, páginas u8 y bits con el bit bajo primero.

## Distribución y reserva

El modo rápido requiere una campaña con `radio_mode=firmware_only`, `measurement_policy=pause_sampling` y `allow_duty_override=true`. Solo se habilita en un banco aislado. El administrador del sistema identifica ese entorno durante el arranque en curso mediante el archivo regular `/run/modulinkr-isolated-bench`, propiedad de `root` y sin escritura de grupo ni de otros usuarios. Se rechazan los enlaces simbólicos. La marca acredita la habilitación administrativa. El aislamiento físico se comprueba por separado.

La preparación de la reserva respeta el presupuesto ordinario. Dentro del horario, tras la confirmación de todos los emisores, se permiten los datos y controles de esa campaña por encima del límite. El bit 2 exige el bit 1 y una reserva vigente en el receptor. El Gateway espera el fin de cada transmisión y la guarda de recepción. Se contabiliza el tiempo de aire utilizado. Si se pierde la habilitación local se pausa la campaña. Si falta una confirmación, se detiene el envío de nuevos fragmentos hasta recuperar la reserva.

En el enlace directo, el Gateway comparte hasta 128 originales por tanda en modo rápido y hasta 16 en los demás modos. En modo rápido se consultan las páginas del mapa afectadas por la tanda y se completa el cotejo al final. Al reanudar después de un reinicio se solicita el mapa completo antes de reenviar. Los distribuidores mantienen el máximo de 16 originales por orden `serve`. El modo rápido conserva la espera de radio y elimina la espera fija de un segundo entre originales.

`FW_NETWORK_DATA` contiene transferencia u32, índice u16 y el original exacto. Solo se acepta con autorización vigente, fuente física coincidente y longitud correcta. Los originales persistidos se conservan al cambiar de sesión, fuente o transporte si tamaño y SHA-256 coinciden; las mezclas se cierran antes de cambiar de sesión. Los duplicados contradictorios se rechazan. Los mapas se consultan individualmente y el emisor comparte la unión de los originales pendientes. Los equipos no autorizados descartan los datos compartidos.

Un distribuidor utiliza una imagen completa verificada de la partición de recepción o de la partición activa confirmada. Se leen exclusivamente los bytes incluidos en tamaño y hash. El turno termina después del rango autorizado; no permite emisión indefinida ni borrar la partición que está sirviendo. Cada emisor conserva su presupuesto de radio.

La unión de huecos se utiliza para la difusión LoRa. En NB-IoT directo se elige un original que falte al destinatario concreto; el progreso de otro equipo no provoca reenvíos de bytes ya confirmados a ese destinatario.

Antes de instalar, el coordinador exige los 300 s de autorización del receptor y añade 30 s para la entrega del control. Se renueva el permiso antes de encolar la instalación y se vuelve a comprobar al transmitirla. Una orden que pierde ese margen en la cola se retira y exige autorización nueva. Si el receptor responde invalid después de consumirse el margen durante el trayecto, se conserva la imagen verificada y se renueva el permiso; un rechazo invalid con tiempo suficiente sigue siendo un fallo. Si la ventana no admite el margen completo, la instalación espera otra ventana.

La reserva se prepara y activa en todos los emisores conocidos, incluidos los no seleccionados para actualizar. Solo se distribuye con exclusividad tras recibir todas las confirmaciones. La reserva caduca localmente, por UTC y tiempo monotónico, como máximo a los 600 s y nunca después de la ventana. Pausa, cancelación, vencimiento, pérdida de reloj o riesgo de desbordamiento la liberan. Se mantiene un margen de cuatro entradas en la cola de salida (`outbox`). Su suficiencia se comprueba en los equipos.

Se espera a que termine el ciclo de muestreo en curso. Durante la reserva se suspenden las nuevas lecturas en los nodos participantes. Se conservan las muestras pendientes y se permite la salida celular de las que ya estaban disponibles. Al reanudar la captura queda un intervalo sin lecturas en el histórico. Se aplazan telemetría LoRa, reintentos, custodia, históricos y operaciones ordinarias, incluyendo las muestras ya encoladas en el driver. Se conserva el control de sincronización, registro, rutas, firmware e informes. El drenaje se escalona al liberar la reserva. Se comunica cualquier pérdida de exclusividad y no se convierte una falta de respuesta en aceptación.


## Rutas y persistencia local

El recorrido firmado identifica origen, destino y cada salto. El relay comprueba el vecino anterior, el destino de salto y la autenticación antes de reenviar. Un supernodo puede recibir una orden por MQTT, dirigirla por LoRa y devolver el resultado conservando UID y firma del origen. Un nodo que descubra otro supernodo anuncia el recorrido mediante su informe persistente. Un camino conservado sirve para intentar controles, sin fabricar una observación reciente de conectividad; el envío requiere autorización respondida y vigente.

Se resuelve una sola entrada por distribuidor, tanto si está seleccionado para instalar como si actúa como auxiliar. Su respaldo celular se conserva aunque el descendiente mantenga un recorrido LoRa. Los prefijos del recorrido del hijo sirven como alternativa para los auxiliares; no sobrescriben una elección propia utilizable. La resolución de dependencias descarta recorridos circulares antes de asignar fuentes.

El gateway conserva cinco tablas SQLite junto a las campañas existentes. No se crea una migración PostgreSQL para el estado del coordinador.

| Tabla | Contenido |
| --- | --- |
| firmware_network_jobs | Destinatarios y auxiliares, fuente, vía, recorrido, mapa, verificación, permiso vigente y fecha de último avance por campaña y UID. |
| firmware_network_requests | Identificador monotónico, operación, contenido firmado, vía, vigencia, intentos y respuesta. |
| firmware_network_members | Preparación, activación, token y pérdida de reserva por equipo y ventana. |
| firmware_network_routes | Último recorrido autenticado de respuesta por UID y vía. |
| firmware_network_reports | Informe durable por campaña y UID, con control de duplicados y orden. |

El firmware conserva el último control que modifica permisos, los metadatos de imagen y los recorridos de respuesta en /firmware-network.json mediante reemplazo atómico. Al reiniciar exige autorización nueva para datos. Una reserva activa persistida mantiene una cuarentena acotada mientras recupera UTC; después aplica vigencia UTC y monotónica. Los mapas y el estado de instalación continúan en los módulos fwbcast y fwota. El arranque confirmado puede convertirse en fuente sin volver a escribir la partición activa.

La comprobación manual de recepción termina con no_response tras 90 s sin respuesta, sin borrar originales. Un turno serve aceptado acredita que los originales entraron en la cola del emisor; el mapa persistente del destinatario es la evidencia de recepción. Se conserva un margen de aire para el control y se aplica presupuesto por cada distribuidor. Las [pruebas del coordinador](../../gateway/web/tests/test_firmware_network.py) comprueban el vencimiento de la consulta manual y la reanudación a partir del mapa de recepción. La entrega por radio se verifica en el destinatario.


## Cambio automático de vía

La selección inicial prioriza LoRa cuando existe un recorrido utilizable. Si una orden no obtiene respuesta tras tres intentos separados por 10 s y existe otra vía candidata, se retira la orden pendiente y se prepara otra con identificador y firma nuevos. Se conserva la imagen, el mapa y la selección física. Una ruta nueva observada o la pérdida del transporte local permiten cambiar antes de ese límite. El agotamiento del presupuesto de aire del gateway también permite pasar a NB-IoT, sin transmitir fuera del presupuesto ni registrar intentos de radio que no ocurrieron.

Las órdenes de cierre mantienen prioridad. Dentro de cada prioridad se atiende primero la orden que lleva más tiempo sin envío; una solicitud aún no transmitida no queda detrás de todos los reintentos antiguos. Tras los intentos iniciales, el intervalo aumenta progresivamente hasta 120 s. Los tiempos e intentos persistidos conservan ese reparto tras reiniciar el coordinador, sin declarar fallido un nodo solo porque no responda.

El coordinador recorre las solicitudes mediante un cursor, sin limitar la búsqueda a las primeras dieciséis. Si una orden no puede salir por presupuesto de aire, guarda de recepción, radio ausente o publicación celular no disponible, se examina la siguiente. El turno termina después de un único envío aceptado; los intentos y su fecha solo cambian si se ha enviado. Se conservan el orden de prioridad, los plazos y los controles de radio, sin aumentar las colas del nodo ni descargar una ráfaga al módem.

Si los controles responden pero el mapa no incorpora originales nuevos durante 90 s, se intenta otra vía disponible. progress_at conserva el instante del último avance por campaña y UID; la recepción de mapas idénticos o duplicados no reinicia ese plazo. Una autorización nueva después de pausa o caducidad inicia otro periodo de observación, sin sumar el tiempo fuera de ejecución. La ausencia de una ruta alternativa conserva los originales y los reintentos; no inventa conectividad celular ni declara un fallo terminal por desconexión.

Los estados internos de órdenes unanswered, stalled y blocked distinguen falta de respuesta, ausencia de avance y presupuesto de radio insuficiente. Se conservan en SQLite para que reiniciar el coordinador no reinicie la elección a ciegas. Las observaciones autenticadas siguen separadas de esa clasificación. El cambio puede utilizar NB-IoT directo, un supernodo que entregue por LoRa al descendiente o un recorrido LoRa nuevo. La recuperación inversa, desde NB-IoT a LoRa, utiliza el mismo mapa.

Un destinatario con una consulta pendiente no detiene el turno de los demás receptores preparados del grupo. Un distribuidor con un rango serve ya recibido conserva su vigencia propia; no se interpreta como falta de respuesta el tiempo normal de emisión de ese rango. Los permisos y la reserva siguen caducando al terminar la ventana. Pausar o cancelar admite únicamente controles de cierre, aunque aparezca otra vía disponible.

Durante la prueba de arranque se sondea conectividad sin reenviar una instalación. probe actualiza el recorrido de retorno y permite repetir el informe de arranque por la vía nueva. Una autorización de la misma imagen puede actualizar ese recorrido aunque el nodo siga ocupado en su prueba, sin iniciar otra descarga. La confirmación requiere todavía el acuse autenticado del informe persistido. probe conserva el control de orden y persistencia de los demás cambios de estado; un sondeo anterior no sustituye un recorrido nuevo. Un fallo de persistencia del control libera la reserva activa y comunica storage_error.
