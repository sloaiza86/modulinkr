# Registros de diagnóstico

El gateway, el visor, la radio LoRa y el firmware común de nodos y supernodos generan registros técnicos en inglés. La presentación sigue los criterios de claridad y consistencia de [Command Line Interface Guidelines](https://clig.dev/) y toma del [modelo de registros de OpenTelemetry](https://opentelemetry.io/docs/specs/otel/logs/data-model/) la separación entre tiempo, severidad, origen, evento y atributos. Se adopta su modelo conceptual; no se incorpora un SDK, un colector ni un protocolo de exportación OpenTelemetry.

## Formato y tiempo

Cada registro de aplicación ocupa una línea de texto. Las primeras columnas reservan 20 caracteres para el tiempo, ocho para el nivel y 24 para el componente. El evento usa un nombre estable; los valores variables quedan después, como campos `clave=valor`. Los textos de detalle pueden contener espacios, por lo que no se declara compatibilidad completa con un analizador logfmt.

```text
2026-09-08T09:30:00Z INFO     modulinkr.gateway        event=radio.opened port=/dev/ttyUSB0 baud=115200
up=0000000123.456s   INFO     node.mesh                event=mesh.parent_changed from=2 to=255 own_hop=1
up=0000000125.100s   ERROR    node.nbiot               event=nbiot.mqtt_connection_failed response=timeout
```

Los servicios usan UTC en ISO 8601. El nodo usa el reloj de red existente cuando está sincronizado, con resolución de segundos. Antes de sincronizarse, y en la radio sin reloj UTC, `up=` indica segundos y milisegundos desde el arranque obtenidos del contador monotónico de 64 bits del ESP32. Ese valor no es una fecha y no permite comparar directamente el instante de dos equipos distintos. El monitor PlatformIO no añade otra hora a la izquierda.

## Niveles y transporte

`DEBUG` identifica tramas, muestras y contadores de diagnóstico; `INFO`, actividad y cambios de estado; `WARNING`, anomalías o recuperación; `ERROR`, operaciones fallidas; `CRITICAL`, fallos que impiden continuar el arranque de la radio. El nivel se define en cada emisor, no se deduce de palabras que aparezcan en los datos. Los controles existentes de diagnóstico Modbus y del módem se conservan. El filtro web solo oculta registros recibidos; no activa trazas en el dispositivo ni reduce el tráfico serie.

El emisor C++ construye cada registro en un búfer acotado y lo entrega con una llamada a `Serial.write`, para evitar que los mensajes de las tareas de LoRa y NB-IoT se mezclen entre llamadas parciales. Los caracteres de control presentes en los valores se sustituyen por espacios. Si un registro excede su capacidad, termina con `truncated=true`. Las tramas Modbus de diagnóstico incluyen longitud y hexadecimal en un solo registro. Se mantiene la ocultación de las credenciales del comando de conexión MQTT.

El servicio del gateway conserva el nivel y el evento del diagnóstico estructurado del módulo de radio LoRa. El tiempo y el componente originales se añaden como `source_time` y `source_component`, separados de la fecha UTC del registro del servicio. Por SSH, el texto de `MESSAGE` puede consultarse con `journalctl -u modulinkr-gateway.service -o cat`; la anchura de la terminal determina si las líneas se ajustan visualmente. En una consulta paginada, `less -S` permite desplazarse horizontalmente.

## Contratos y límites

Las respuestas `CFG:*`, las líneas `[rx]` y `[tx]`, la respuesta `[fw] version=...` y la identidad de arranque de la radio conservan su formato porque otras herramientas las interpretan. El marcador `modbus-debug origin=... mode=...` también permanece en el journal, acompañado del evento `modbus.frame`. Los mensajes de ROM, bibliotecas y herramientas externas quedan fuera del emisor de aplicación. No se les asigna una severidad inventada en el visor.

El formato de registros no modifica tramas LoRa ni configuración persistida. La instrumentación añade trabajo de formato y bytes al puerto de diagnóstico; su impacto en el dispositivo requiere comprobación con el firmware compilado. Los cambios del procedimiento de arranque y sus plazos desde 0.0.75 se describen a continuación.

## Recuperación Wi-Fi y persistencia local

El recuperador Wi-Fi utiliza el mismo formato UTC del gateway, con componente `modulinkr.wifi`. Los eventos `wifi.recovery.phase_changed`, `retry_requested`, `retry_deferred`, `retry_result` y los fallos de observación o activación separan el estado de red, el origen `timer` o `prg` y el resultado. El motivo de aplazamiento distingue clientes asociados, recuento desconocido, perfil guardado ausente y configuración pendiente. El reintento automático no interpreta una caída de API o MQTT como pérdida de Wi-Fi.

Los eventos `wifi.uplink.lost` y `wifi.uplink.restored` delimitan una interrupción de la conexión cliente que el recuperador observa de principio a fin. La pérdida incluye `nm_state`, `nm_reason`, `ipv4_present`, `signal_status`, `last_signal_dbm`, `last_signal_age_ms`, `discard_retries_total` y `discard_retries_age_ms`. La recuperación incluye `nm_state`, `ipv4_present` y `outage_ms`. Este último campo se calcula con el reloj monotónico. Las muestras de radio se conservan en memoria y solo se escriben al detectar la pérdida.

El cliente del socket usa `modulinkr.wifi.client` y registra `wifi.recovery.control_failed` con operación, motivo y número de error cuando existe. Distingue `permission_denied`, `socket_unavailable`, `timeout`, `connection_failed` e `invalid_response`; `control_recovered` identifica el restablecimiento. El gateway registra `wifi.recovery.display_state` con fase y resultado de escritura serie, y `wifi.recovery.prg` cuando recibe la solicitud del botón. La escritura serie no constituye confirmación de pantalla física. No se incluyen claves, respuestas completas del control ni mensajes arbitrarios de excepciones. El cliente limita las advertencias a una por minuto y operación; el recuperador limita los fallos por evento y motivo. Los estados de envío y aplazamiento se emiten al cambiar.

El recolector [`gateway_diagnostics.py`](../gateway/pi-service/gateway_diagnostics.py) conserva el journal seleccionado en SQLite, con el límite existente de siete días y 50 MiB. Recoge gateway, visor, recuperador Wi-Fi, NetworkManager, wpa_supplicant y kernel. Se mantienen el arranque, tiempo y prioridad originales. Si una línea de NetworkManager o wpa_supplicant contiene términos sensibles, se omite el contenido completo y solo se permite añadir `network_reason` con uno de estos códigos públicos: `no-secrets`, `ssid-not-found`, `supplicant-timeout`, `supplicant-disconnect`, `supplicant-failed`, `WRONG_KEY` o `AUTH_FAILED`. Los motivos desconocidos no se recuperan del mensaje oculto. No se habilita un journal persistente adicional ni se incorpora otro sistema de registro.

Las [pruebas del recolector](../gateway/pi-service/tests/test_gateway_diagnostics.py) comprueban el filtrado, la retención, la eliminación de duplicados y la exclusión de datos sensibles. Un registro de pérdida de asociación Wi-Fi por sí solo no identifica la causa inicial.

## Arranque y recuperación LoRa del nodo

Desde 0.0.75, el nodo y el supernodo emiten el diagnóstico del arranque de radio de forma permanente por el puerto serie, sin activar una compilación de depuración. Se conserva el emisor común, con tiempo, nivel, componente `node.radio`, evento y atributos. No se registran claves de seguridad.

`radio.init_command` identifica la etapa, el comando AT y el plazo máximo. `radio.init_response` registra las respuestas con longitud limitada y marca su truncamiento. `radio.init_failed` distingue un rechazo explícito (`reason=rejected`) de la ausencia de una respuesta completa dentro del plazo (`reason=timeout`). Las etapas cubren el sondeo, reinicio, modo P2P, parámetros de radio, versión, CAD y escucha. Un fallo de CAD se registra como advertencia y conserva la posibilidad de operar sin CAD; un fallo obligatorio detiene ese intento. Los eventos de recepción espontáneos no se aceptan como confirmación de comandos.

Si el arranque falla, `init.lora_failed` anuncia `retry_ms=30000`. El siguiente intento se registra con `radio.startup_retry`; al recuperar la radio aparece `radio.startup_recovered` y se reaplican la seguridad y los plazos de supervisión. La separación de 30 s se mide desde el final de cada intento. No se reinicia el ESP32 para resolver un fallo inicial. Los comandos tienen plazos acotados y se respetan 2 s de estabilización tras el reinicio y la selección de modo; esos intentos pueden ocupar varios segundos del bucle principal. La tarea del módem mantiene su ejecución independiente.

La solicitud de hora y la gestión de publicaciones NB-IoT se ejecutan aunque LoRa no haya arrancado. Con hora válida y después de `gateway_wait_ms`, el supernodo puede muestrear en modo autónomo. En esta situación se registra `outbox.retained reason=radio_unavailable`. El evento `nbiot.batch_published` corresponde a la publicación confirmada por el módem. El evento `batch.confirmed` registra la máscara de posiciones guardadas que confirma la VM y el número de muestras liberadas. Si la UART no responde, se requiere una comprobación física para determinar la causa.

## Diagnóstico en el Gateway

El [monitor en directo](../gateway/pi-web/frontend/src/interface/diagnostic-streams.ts) conserva hasta 2000 líneas por consola. Recibe los mensajes del nodo por Web Serial, los del Gateway por `/api/debug/gateway` y los de Modbus por `/api/debug/modbus`, con filtro opcional de origen. Se puede filtrar por nivel, componente y texto. Al detener el seguimiento se cierra el flujo correspondiente. El filtro del navegador no reduce el tráfico recibido ni activa el diagnóstico en el dispositivo.

En [Registros](../gateway/pi-web/frontend/src/interface/settings/trace45Archive.jsx), Eventos de la red consulta el histórico central. Diagnóstico del Gateway consulta `/api/logs/diagnostico` cada 5 s mientras la vista está visible. Permite buscar mensajes y consultar fecha, servicio, arranque y prioridad. Los registros proceden del diario local del Gateway y se mantienen separados del monitor USB. La [actividad del nodo](../gateway/pi-web/frontend/src/interface/view/activity.jsx) utiliza los eventos operativos.

## Fuentes y comprobación

El formato embebido se implementa en [`diagnostic_log.h`](diagnostic_log.h), con un búfer de 1152 caracteres y reserva para indicar truncamiento. La recepción del gateway se comprueba en [`test_diagnostic_forwarding.py`](../gateway/pi-service/tests/test_diagnostic_forwarding.py). La recuperación de radio se describe en [radio-recovery.md](protocol/radio-recovery.md).

Las [pruebas de la API de diagnóstico](../gateway/pi-web/tests/test_diagnostics_api.py) cubren la consulta de registros. El [manual de diagnóstico y operaciones](../docs/help/manual/es.md#18-consultar-el-diagnóstico-y-las-operaciones) describe la búsqueda de eventos y el seguimiento por USB. La recepción física se comprueba con la versión instalada en cada dispositivo.
