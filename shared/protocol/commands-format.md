# ModuLinkr, órdenes remotas

El canal de órdenes ejecuta las escrituras Modbus declaradas en el catálogo del nodo. La petición conserva su identidad al cambiar de transporte y el resultado distingue aceptación, confirmación del bus e incertidumbre. El documento refleja el código local revisado el 2026-10-29.

Se admiten 0x05, 0x0F, 0x06 y 0x10. No existe por este canal un comando general `read`, `reboot`, `reload_config`, `flush_batch`, `test_batch` o `get_status`. El mantenimiento, la configuración y el diagnóstico tienen APIs y mensajes específicos.

La [Consola Modbus](raw-modbus-format.md) añade un canal separado para solicitudes RTU guiadas o manuales. No convierte las acciones del catálogo en escrituras arbitrarias ni altera este formato de orden. La validación de la solicitud y la ejecución física en el dispositivo se comprueban por separado.

## 1. Creación de la operación

El visor consulta `GET /api/comandos/nodos/{origin}` para obtener acciones y estado. La petición `POST /api/comandos/nodos/{origin}` contiene exactamente `device`, `action` y `value`. `device` es el índice del dispositivo, de 0 a 3, y `action` es el ID de la escritura anunciada. Las cabeceras de correlación del catálogo permiten detectar que el equipo o la definición cambiaron entre mostrar el control y enviarlo.

La API valida la acción y el valor, comprueba identidad y disponibilidad y guarda la operación en `modbus_commands`, dentro de SQLite. Cada orden conserva el UID físico de destino desde su creación. Solo se admite una operación activa por nodo. Si cambia el equipo asignado al número de nodo, se conserva el historial y se detienen los envíos de la orden anterior. Una orden histórica sin UID conservado queda sin confirmación si seguía activa. Sus resultados históricos se conservan.

Antes de transmitir, el Gateway espera el catálogo de la sesión vigente del equipo y coteja con él la acción guardada. Si la definición dejó de ser válida, se rechaza una orden todavía sin enviar. Cuando pudo haberse ejecutado, se detienen sus reintentos y se conserva la espera de un resultado final correlacionado. Los nombres de presentación pueden cambiar si se conserva la misma acción física. La unidad forma parte de la firma de la escritura y de las lecturas utilizadas para verificar el resultado.

| Elemento | Significado |
| --- | --- |
| ID de operación | Identificador persistido por el gateway, distinto de la secuencia de la trama LoRa. |
| `expires` | Hora de caducidad: creación más 300 s. |
| Firma de acción | Vincula la orden con dispositivo, dirección, función, cantidad, tipo, conversión y unidad. |
| `fingerprint` | Huella FNV-1a de 32 bits del cuerpo completo; correlaciona la respuesta. No es una firma criptográfica. |
| Cuerpo binario | Conserva ID, vencimiento, acción y valor en todos los reintentos. |

## 2. Selección de transporte y reintentos

El servicio prefiere LoRa si la radio está disponible, existe una ruta reciente y los participantes anuncian capacidad de escritura. Después de tres envíos LoRa sin acuse de aceptación, o si no hay una ruta LoRa compatible, intenta NB-IoT mediante una ruta celular conocida. Una operación que ha pasado a NB-IoT conserva ese transporte; la siguiente operación vuelve a evaluar LoRa.

Se dejan al menos 10 s entre envíos. El plazo de ejecución es de 300 s desde la creación de la orden y se conserva al cambiar de vía. Hasta que se reciba la aceptación se puede reenviar la misma orden con el mismo identificador y contenido. Al recibir la aceptación o al vencer el plazo de una orden enviada, el Gateway solo consulta el resultado. La consulta tiene una vigencia propia de 30 s y carece de valor de escritura.

Si pasan 30 s desde el vencimiento sin resultado, se registra el estado `unconfirmed`. Cuando vuelve a haber una ruta válida, se admite una última consulta de la orden más reciente enviada al mismo equipo. El nodo solo responde si conserva el resultado para ese identificador y esa huella. Sin respuesta se mantiene el estado. Un resultado final correlacionado puede actualizar la operación. Una aceptación tardía no la reabre.

Las rutas LoRa se obtienen del recorrido observado o de la cadena reciente de padres, con vigencia de 135 s. Para una ruta celular observada se utiliza `max(45, 2 × periodo + 15)` segundos sobre captura, observación y recepción. Un supernodo también puede ser alcanzable por su módem propio si existe evidencia reciente de MQTT. El detalle de selección reside en `node_commands.route()`.

Las migraciones de red, transferencias de configuración, difusión de firmware y ventanas de silencio aplazan el envío sin consumir intentos. La vía LoRa respeta también la ventana de clase A cuando corresponde. El transporte queda fijado al pasar a NB-IoT, pero el recorrido celular se vuelve a resolver en cada intento; no se conserva necesariamente el mismo supernodo durante toda la operación.

## 3. Petición por radio y por MQTT

La petición LoRa utiliza `MODBUS_WRITE` y el resultado `MODBUS_WRITE_RESULT`, con un recorrido explícito. El formato binario se define en [`frame-format.md`](frame-format.md#escrituras-modbus).

El mensaje celular se publica con QoS 1, sin retención, en `modulinkr/v2/<deployment_id>/<supernodo>/cmd`. Contiene:

| Campo | Contenido |
| --- | --- |
| `schema_version` | `"4.0"` |
| `deployment_id` | UID del gateway autoritativo en el modelo vigente de un gateway por despliegue |
| `destination_uid` | UID del supernodo que recibe MQTT |
| `target_uid` | UID del equipo que debe ejecutar la escritura |
| `path` | De 1 a 16 IDs, del supernodo al destino, sin repeticiones |
| `body` | Escritura o consulta del resultado, codificada en hexadecimal |

El receptor celular comprueba el despliegue, su UID y el UID conocido del destino. Si el recorrido solo contiene al supernodo, ejecuta localmente. Para los destinos remotos, el supernodo reenvía la orden por LoRa si tiene habilitado `transport.mesh.relay_enabled` y se cumplen las guardas de radio, reloj y caducidad. Los relés comprueban posición, salto anterior y destino. El servicio celular y el bucle principal se comunican mediante colas. Recibir un mensaje MQTT confirma la llegada al receptor celular. La ejecución del bus se confirma por separado.

## 4. Valores admitidos

Los registros reciben un escalar numérico, aunque ocupe dos registros. La conversión inversa aplica `(valor - offset) / scale`; se rechazan valores no finitos, fuera de rango o no representables en un entero dentro de la tolerancia de conversión de `1e-5`. Los controles `ui` pueden restringir además valores fijos, opciones, límites y paso.

Las bobinas reciben un booleano o un array de booleanos que coincida con la cantidad declarada, con máximo de 125. Una operación 0x0F conserva esa función aunque solo escriba una bobina. La función 0x10 representa un valor de 16 o 32 bits, no un array arbitrario de registros.

## 5. Ejecución y duplicados

El nodo anuncia `accepted` cuando admite la petición en su cola. Antes de tocar el bus persiste ID y huella. Después conserva el último resultado. Si vuelve la misma petición, devuelve el resultado conocido sin repetir la escritura. Si coincide el ID pero cambia el cuerpo, la rechaza.

Un reinicio con una operación persistida en curso produce `uncertain`: no se puede saber si el dispositivo actuó antes del corte. Una petición con ID anterior al último guardado tampoco se vuelve a ejecutar y devuelve incertidumbre, porque no existe un historial individual completo en el nodo.

| Código | Estado del gateway | Interpretación |
| --- | --- | --- |
| 0 | `accepted` | Admitida por el nodo; todavía no confirma el bus. |
| 1 | `confirmed` | El dispositivo Modbus respondió correctamente. |
| 2 | `rejected` | Orden vencida o sustituida. |
| 3 | `rejected` | Acción inexistente. |
| 4 | `rejected` | Valor o petición incompatible. |
| 5 | `rejected` | Cambió la definición de configuración. |
| 6 | `rejected` | Nodo ocupado. |
| 7 | `error` | Excepción Modbus válida; el dispositivo rechazó la escritura. |
| 8 | `uncertain` | No se puede asegurar si la escritura se ejecutó. |
| 9 | `rejected` | No se pudo persistir la operación antes de ejecutarla. |

Los errores de comunicación posteriores al envío son inciertos porque pudo perderse la respuesta después de aplicar la escritura. La confirmación Modbus acredita una respuesta del dispositivo, no el movimiento físico de un actuador. El visor puede contrastar una lectura posterior con el valor solicitado y conservar esa verificación por separado.

Tras guardar la confirmación de una escritura con lecturas asociadas en el catálogo, se solicita un ciclo completo de muestreo. Como la hora de captura tiene precisión de segundos, se espera un segundo desde que se pone en cola la respuesta. Se respetan la pausa entre transacciones y la actividad de la radio. El muestreo periódico conserva su horario y una captura periódica que termina una vez transcurrido ese segundo sirve también de comprobación. El Gateway solo verifica el resultado si la hora de captura es posterior a la recepción de la confirmación. Si la respuesta se retrasa, se espera otra lectura válida. Las órdenes duplicadas y los pulsos sin lectura asociada no generan otra captura.

Se envía la muestra por el canal habitual de telemetría con la hora de captura. Los valores válidos se incluyen en los promedios como los de cualquier otra muestra. Si falla una lectura, se transmite su estado de error con el valor `NaN`, sin sustituirlo por la consigna ni por el valor anterior. La orden no se repite.

## 6. Retorno y comprobaciones de identidad

El resultado vuelve por el recorrido inverso. Si termina en el gateway se procesa como trama LoRa; si termina en un supernodo, se publica con QoS 1 y sin retención en `modulinkr/v2/<deployment_id>/<supernodo>/cmd/response`.

El sobre de respuesta contiene `schema_version`, `deployment_id`, `origin`, `id`, `fingerprint`, `status`, `modbus_status`, `exception`, `device_uid`, `publisher_boot` y `target_uid`. El campo `device_uid` identifica al supernodo que publica. El campo `target_uid` identifica al Atom que responde como ejecutor. Si el resultado llega al supernodo por LoRa, se obtiene de la identidad de origen de esa trama. En una ejecución local ambos UID son el mismo.

El Gateway comprueba esquema, despliegue, ID de operación, origen numérico, huella y estado. Para NB-IoT coteja el publicador del tema y su UID con el intento registrado, su sesión de arranque con la identidad vigente y `target_uid` con el destino guardado y su asignación actual. Solo selecciona publicadores cuyo catálogo del arranque vigente anuncie la versión 0.0.113 o posterior. Por LoRa coteja el UID de origen de la trama con el destino guardado y admite una respuesta final tardía aunque se haya intentado la vía celular. Una lectura posterior solo puede verificar la escritura del mismo equipo físico.

## 7. Implementación y validación

La API reside en [`commandapi.py`](../../gateway/pi-web/commandapi.py), la codificación y validación en [`modbus_command.py`](../../gateway/pi-service/modbus_command.py), y el planificador en [`node_commands.py`](../../gateway/pi-service/node_commands.py). El nodo ejecuta [`write_commands.cpp`](../../nodo/src/write_commands.cpp); [`main.cpp`](../../nodo/src/main.cpp) gestiona los recorridos y el módem recibe mediante [`mqtt_receive.h`](../../nodo/src/mqtt_receive.h).

Las pruebas locales cubren conversión, correlación, caducidad, duplicados, persistencia y cambio de transporte. No acreditan la actuación de un dispositivo industrial, entrega por radio ni ejecución en un módem desplegado.
