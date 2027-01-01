# ModuLinkr, acceso al canal y tráfico LoRa

El acceso al canal depende de las colas de transmisión, la detección CAD del nodo, las guardas de recepción y los reintentos. El formato de los mensajes y el enrutamiento se definen en [`frame-format.md`](frame-format.md).

## 1. Canal compartido

La radio no recibe mientras transmite. Los participantes de una misma red utilizan los parámetros LoRa configurados para comunicarse; dos transmisiones solapadas pueden impedir la recepción. La ausencia de ACK no distingue por sí sola entre colisión, enlace débil, receptor ocupado o fallo en otro salto.

El Atom admite una transmisión en vuelo y cuatro tramas en la cola ordinaria. El relé dispone además de posiciones separadas para el ACK de una muestra, una muestra recibida durante la escucha de catálogo, el eco vigente de la raíz y una parte del catálogo de un hijo que deba reenviar directamente al gateway. El Pi espacia las transmisiones al módulo de radio LoRa y aplica un presupuesto de aire a determinadas transferencias.

## 2. Coste por muestra

Un nodo envía al padre seleccionado, no simultáneamente por todos los vecinos. Los demás pueden oír la señal, pero eso no autoriza a reenviarla o confirmarla. Una entrega correcta a través de `H` enlaces necesita normalmente `H` transmisiones de datos y `H` de ACK. Con dos enlaces son cuatro transmisiones, antes de contar reintentos u otros mensajes.

La cabecera actual ocupa 48 bytes. En el ejemplo de dos lecturas y un salto directo, `TELEMETRY_ROUTE` ocupa 68 bytes sin seguridad o 76 con AES-CCM; el ACK ocupa 61 o 69 bytes respectivamente. Con SF7, BW125, CR 4/5 y preámbulo de 8 símbolos, el cálculo del código para las tramas cifradas es aproximadamente 139 ms de datos y 129 ms de ACK. Son estimaciones de tiempo de aire, no mediciones de RF.

El recorrido observado aumenta el tamaño de la telemetría al pasar por relés. No son aplicables al protocolo actual las estimaciones de 57 ms realizadas con cabeceras de desarrollo anteriores. El tiempo agregado del canal tampoco equivale al duty cycle de un transmisor individual.

## 3. Qué tráfico se evita

El gateway filtra el destinatario del salto antes de aceptar telemetría. Si un nodo envía a su padre, el gateway no confirma esa copia solo por oírla. El destino final y el receptor del salto tienen funciones distintas.

Tras almacenar una muestra aceptada, el gateway puede suprimir un ACK repetido dentro de una ventana corta. Los fallos de entrega del nodo aplican espera creciente y jitter. El eco de beacon y la difusión de búsquedas utilizan también retardos aleatorios, pero no comparten una coordinación global entre solicitudes de varios orígenes.

## 4. Mecanismos implementados

### 4.1 Filtro de salto

`GatewayService.handle_rx_line()` clasifica como `overheard` las tramas que no van dirigidas a su salto. Antes de ese filtro puede aprovechar una trama válida para observar el estado del transmisor. La comprobación de la cabecera, red e identidad precede a la aceptación de datos. Las reglas completas se encuentran en [`frame-format.md`](frame-format.md#validacion).

### 4.2 Supresión de ACK repetido

El Pi agrupa los acuses de una misma muestra por `(origin_id, device_uid, boot_id, ts, seq)`. Si el ACK todavía está en la cola de radio, se conserva una sola copia. Cuando el Pi escribe la orden de transmisión al módulo de radio LoRa, anota la hora en `recent_acks`. Durante `MODULINKR_ACK_WINDOW_S`, 1 s por defecto desde esa escritura, suprime otro ACK de la misma muestra. En ambos casos aumenta `acksup`. La tabla se poda con el reporte periódico de estadísticas.

La ventana de supresión puede coincidir con el reintento de una muestra. El JSON admite una espera base de 100 ms y el mínimo físico de la sección 4.4 puede quedar por debajo de 1 s. El buffer comprueba la identidad de la muestra antes de decidir si el Pi debe confirmarla.

Además, el buffer compara el payload completo. Si cambia únicamente la traza de `TELEMETRY_ROUTE`, puede clasificar una medida idéntica como conflicto y no llegar al camino normal del ACK. Esta limitación está documentada en [`frame-format.md`](frame-format.md#telemetria).

### 4.3 CAD y confirmación local

El driver del nodo solicita `AT+CAD=1` al iniciar el RAK3172. Si el módulo no acepta ese comando, se registra `cad_ok_=false`; el inicio puede continuar. La versión se consulta por AT y se conserva para diagnóstico. La detección efectiva depende del firmware del módulo.

Cuando el RAK responde `AT_BUSY_ERROR` a un envío, el Atom [restablece la escucha](radio-recovery.md#recuperación-de-la-escucha-después-de-cad) antes de escribir otra trama. El Atom conserva la trama rechazada para un máximo de tres reintentos locales. La espera habitual es de 60 a 120 ms por intento. En perfiles donde 242 B ocupan más de 1 s, el registro y el eco de beacon esperan entre una y una vez y media el tiempo de aire de 242 B. Antes de reintentar un fragmento propio se comprueba de nuevo su turno. Una guarda activa o un turno cerrado aplazan la escritura sin consumir otro intento.

Desde cada escritura al RAK se esperan hasta dos veces el tiempo de aire de la trama más 500 ms para obtener un resultado. Si vence ese plazo, se pausa la cola y se inicia la recuperación de radio. La espera previa a un reintento por `BUSY` queda fuera del cómputo.

El módulo de radio LoRa utiliza `radio.transmit()`; su camino de transmisión actual no hace una llamada CAD previa. La disponibilidad de CAD en el chip no demuestra que el gateway la utilice. Activar CAD en el nodo tampoco modifica por sí solo los presupuestos configurados en el gateway ni certifica cumplimiento regulatorio.

### 4.4 Reintentos de telemetría

El plazo del ACK se cuenta desde `TXP2P DONE`. Para una muestra dirigida al gateway se suma el aire de los reenvíos pendientes de la muestra, con un byte adicional de traza por enlace, y el del ACK de vuelta por cada enlace. El ACK mide 61 B en claro o 69 B con AES-CCM. Por cada transmisión pendiente se añaden 250 ms y 32 símbolos de radio, redondeados al milisegundo superior. El mínimo es 500 ms. Se usa la profundidad de la ruta al preparar el envío y, si se desconoce la de un padre indirecto, se presupuestan 15 enlaces.

El ACK de la muestra en curso libera su guarda si coinciden las direcciones y los UID de ambos extremos, la sesión del origen, la secuencia y la hora de captura. El relé reserva escucha después de emitir una muestra ajena al gateway. El ACK válido de esa muestra tiene prioridad sobre la cola ordinaria, aunque llegue tarde, mientras siga siendo la última transmisión del relé.

Durante la escucha de catálogo, una `TELEMETRY_ROUTE` válida del hijo hacia el gateway puede salir por el padre vigente con la cola ordinaria llena. Si hay una transmisión o una guarda de ACK, Modbus RAW o mantenimiento en curso, la muestra espera en su posición reservada. Cuando se libera la radio sale primero el ACK reservado y después la muestra. Las copias de esa muestra mientras espera, se emite o aguarda su ACK no ocupan otra posición. Una segunda muestra distinta usa la cola ordinaria si queda sitio. El relé vuelve a comprobar el padre y el modo de firmware antes del envío. La escucha de catálogo sigue aplazando los envíos ordinarios hasta que vence.

La espera efectiva es el mayor valor entre el mínimo físico y la espera del intento. La espera inicial utiliza `ack_timeout_ms`. Cada reintento duplica la base hasta 12 000 ms y añade entre 0 y 500 ms aleatorios. Con base de 3000 ms, SF7, BW de 125 kHz y CR 4/5, el enlace directo reserva 500 ms y el primer reintento vence a los 3000 ms. En SF12, con el mismo ancho de banda y codificación, una muestra cifrada de 92 B da un mínimo calculado de 4257 ms por enlace directo y de 13 590 ms por dos enlaces. La contención puede alargar la entrega o impedirla.

Para una muestra en custodia se conservan los 500 ms de escucha con `ack_enabled=true` y un plazo mínimo de reintento de `ack_timeout_ms × enlaces`. Un rechazo local por falta de espacio aplaza el envío sin consumir un reintento. Si se agotan los intentos al gateway, la muestra queda en la cola de pendientes y se registra un fallo del padre. Si se agotan en custodia, se conserva la muestra y se reinicia la búsqueda de supernodo.

Con `ack_enabled=false`, el Atom omite la reserva de escucha de sus propias muestras. Sigue procesando los ACK y los reintentos, incluido el mínimo físico para el gateway. El relé sigue reservando el turno para las muestras ajenas que reenvía al gateway.

### 4.5 Selección de padre y difusión

`parent_min_rssi` excluye enlaces débiles antes de comparar saltos. Entre vecinos elegibles gana el de menor profundidad; con empate se compara RSSI y se aplica histéresis al cambio. No se implementa reparto de carga entre padres ni un coste acumulado de calidad de toda la ruta.

La [selección del anuncio para eco](frame-format.md#beacon) precede a su entrada en la cola de radio. En un perfil lento, el Atom comprueba al transmitir o reintentar el eco que coinciden el padre elegido, el UID de raíz, la sesión y la secuencia vigentes. El eco caduca al cumplirse `beacon_timeout_ms` desde la recepción del anuncio seleccionado. Si faltan bytes por leer en la UART o hay un beacon recibido pendiente de procesar, se aplaza el intento. Los ecos caducados o sustituidos liberan su posición en la cola. Un eco vigente conserva sus reintentos por canal ocupado. Si el envío ya se inició, se espera el resultado del RAK.

Durante el alta en un perfil lento, el Atom reparte las oportunidades entre el catálogo propio y el anuncio de la ruta a posibles hijos. Los turnos directo y por relé se describen en [registro y catálogo](frame-format.md#registro).

En un perfil lento, un relé ya registrado con el gateway como padre reserva tiempo para oír el próximo beacon de raíz. Tras recibir uno directamente, aplaza durante 1400 ms sus mediciones, latidos y diagnósticos Modbus dirigidos al gateway. Para los siguientes anuncios estima el periodo, inicialmente de 30 s. Antes de cada anuncio prevé el aire del envío propio, la espera de su ACK si es una medición, el aire del beacon y 800 ms de margen, hasta medio periodo. Después de la hora prevista deja el aire de un ACK más 800 ms, hasta un cuarto del periodo. Si pierde un anuncio, mantiene esa previsión mientras siga siendo relé registrado de la raíz. Entre oportunidades puede emitir sus datos. El control de protocolo puede adelantarse a esos tres tipos de tráfico aunque estén en cola.

Al vencer la espera aleatoria del eco, el relé guarda sólo el eco más reciente en su posición reservada. Calcula su vigencia descontando del periodo el aire de dos beacons, el de una parte de 242 B y 2200 ms de margen, con un mínimo de 1400 ms. Así evita invitar al hijo cuando ya queda poco tiempo para recibirlo. Si el CAD devuelve `BUSY`, se comprueba la vigencia antes de reintentar. El relé descarta el eco pendiente o rechazado por el CAD si caduca o si llega otro más reciente. El eco espera a que terminen las guardas de ACK, Modbus RAW y mantenimiento. Sólo `TXP2P DONE` abre la [escucha del catálogo del hijo](frame-format.md#registro). El modo exclusivo de firmware suspende este arbitraje.

Las búsquedas de supernodo incorporan recorrido, TTL, una caché de 16 solicitudes durante 180 s y jitter de reenvío de 100 a 500 ms. Un supernodo demora su oferta entre 0 y 300 ms. Estos mecanismos limitan repeticiones de una búsqueda; cada nodo sin ruta sigue iniciando la suya. No está implementada la propuesta de anuncios compartidos de disponibilidad de supernodos.

### 4.6 Presupuesto y prioridad del gateway

En un perfil donde 242 B ocupan más de 1 s, si el Pi envía un `WELCOME` a través de un relé con TTL disponible, aplaza el siguiente beacon de raíz para dar tiempo al reenvío inmediato. Se reserva el aire del `WELCOME` con su longitud real en el canal, más 32 símbolos para CAD redondeados al milisegundo superior y 250 ms de giro. Por ejemplo, con SF12, 125 kHz y AES-CCM, los 63 B ocupan 2794 ms y la reserva para el siguiente salto es de 4093 ms.

El plazo parte del fin de la emisión local, tomando el instante más tardío entre la estimación por USB y radio y la confirmación del módulo de radio LoRa. Si falta la confirmación, se cuenta desde el vencimiento de la espera local. Un rechazo explícito del módulo de radio LoRa cancela la reserva de ese envío. El beacon queda pendiente. Un cambio de ID de red, clave, frecuencia, SF o ancho de banda descarta la reserva del perfil anterior. Los ACK y las operaciones de control conservan sus turnos y plazos.

`DutyBudget` mantiene una ventana deslizante de una hora y utiliza `MODULINKR_DUTY_PCT`, 8 % por defecto. Se reconstruye con `gateway_airtime` al reiniciar. Los envíos de fragmentos de configuración consultan este presupuesto. La difusión de firmware reserva además el 33 % del presupuesto para el resto del tráfico.

El permiso `allow_duty_override` solo se aplica a los fragmentos y controles de una [campaña con reserva confirmada](firmware-network.md#distribución-y-reserva) en un banco aislado habilitado para la prueba. Se mantiene la contabilidad del tiempo de aire y el valor de `MODULINKR_DUTY_PCT`. El resto de los emisores conserva sus propias comprobaciones antes de llamar a `_tx()`.

En el nodo se acumula tiempo de aire calculado cuando se recibe `TXP2P DONE`; los intentos resueltos como `BUSY` no suman. El analizador de `config.json` no rechaza una cadencia por su duty cycle. QUIET tampoco proporciona hoy silencio multisalto garantizado, según [`frame-format.md`](frame-format.md#quiet).

## 5. Validación actual y pendiente

Las pruebas locales comprueban los plazos desde `DONE`, la prioridad de las tramas y el orden de la cola. Para verificar la entrega por un relé se comprueban el catálogo de la sesión vigente, la muestra recibida a través del relé y su ACK en el origen. Para medir contención hacen falta transmisiones observadas con el perfil y la topología bajo prueba.

Una comprobación de escalabilidad requiere medir tráfico útil, retransmisiones, latencia y descartes para una topología y cadencia explícitas, incluyendo relés y búsquedas simultáneas. Las configuraciones y el histórico operativo deben conservarse; no hace falta borrar la base de datos para separar corridas, porque la identidad actual incluye sesión y captura.

## 6. Instrumentación

El servicio informa `rx`, `ack`, `acksup`, `dup`, `beacon`, `overheard`, `notconf`, `drop`, `micfail` y tamaño del buffer mediante `event=service.stats`, cada `MODULINKR_STATS_S`, 60 s por defecto. El nodo informa envíos AT, `DONE`, `BUSY`, errores, timeouts, descartes y aire acumulado. `ack/rx` mezcla tipos de mensaje y no es una medida directa de probabilidad de entrega.

## 7. Estado de las capacidades

| Capacidad | Estado comprobable en código |
| --- | --- |
| Filtro de salto y supresión temporal | Implementados; clave de supresión con identidad física. |
| CAD del nodo | El Atom rearma la recepción y admite hasta tres reintentos ante `AT_BUSY_ERROR`, según la sección 4.3. |
| CAD del gateway | Sin detección previa en su camino actual de transmisión. |
| Backoff por falta de ACK | Implementado, ligado a confirmación local de envío. |
| Selección por saltos, umbral e histéresis | Implementada; sin selección por carga total de ruta. |
| Presupuesto horario | Aplicado a transferencias concretas del gateway, no a todo el tráfico de todos los nodos. |
| Prueba física de contención y escalabilidad 4.0 | No realizada en esta revisión. |

## 8. Fuentes relacionadas

La cola, CAD y contabilidad del nodo están en [`lora.cpp`](../../nodo/src/lora.cpp) y [`lora.h`](../../nodo/src/lora.h); los reintentos en [`main.cpp`](../../nodo/src/main.cpp) y la elección de padre en [`mesh.cpp`](../../nodo/src/mesh.cpp). El gateway utiliza [`gateway_service.py`](../../gateway/service/gateway_service.py) y [`main.cpp` del módulo de radio LoRa](../../gateway/lora-radio/src/main.cpp). [`node-config.md`](node-config.md) documenta los campos que gobiernan estos mecanismos.
