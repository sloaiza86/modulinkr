# ModuLinkr, configuración remota y métricas del gateway

La configuración de un nodo se transfiere por USB, por LoRa o por MQTT mediante un supernodo y, cuando hace falta, relés LoRa. Este documento describe la selección de transporte, la confirmación de la operación y la contabilidad del gateway según el código local revisado el 2026-10-29. El contenido del archivo se define en [`node-config.md`](node-config.md).

## 1. Acceso y selección de transporte

El alta del nodo se realiza por USB desde el navegador. Al editar su configuración se elige **Por USB** o **Por red (LoRa o NB-IoT)**. El Gateway selecciona automáticamente la vía de red. La radio LoRa se conecta al Gateway por USB. Para dar de alta el nodo se conecta su cable USB al equipo que ejecuta el navegador.

Las peticiones remotas utilizan `POST /api/config/mesh/enviar` y `POST /api/config/mesh/leer`. La API comprueba identidad y consulta las rutas vigentes. Prefiere LoRa cuando la radio del gateway y una ruta están disponibles. Si el sondeo LoRa no obtiene respuesta, o la radio no está disponible o tiene estado desconocido, intenta una ruta celular antes de encolar. Un rechazo explícito del nodo por otro motivo no se convierte automáticamente en un intento por NB-IoT.

Una vez encolada, la operación conserva su transporte. La operación celular guarda además publicador y recorrido explícito en `config_push` o `config_read`; si esa ruta deja de funcionar, agota su plazo sin cambiar automáticamente a otra. La operación LoRa conserva la vía, pero `_config_hop()` resuelve el siguiente salto durante la transferencia. Una petición nueva vuelve a elegir entre las vías disponibles.

La evidencia de ruta es la misma que utiliza `node_commands.route()`: LoRa reciente, un recorrido celular observado o disponibilidad reciente del módem propio del destino. Tener un supernodo en el inventario no demuestra que exista una ruta actual hasta otro nodo.

## 2. Fragmentos, integridad e identidad

| Parámetro | LoRa | Vía celular |
| --- | --- | --- |
| Escritura de configuración | `CONFIG_PUSH`, `CONFIG_ACK`, `CONFIG_COMMIT`, `CONFIG_RESULT` | Los mismos cuerpos dentro del sobre MQTT y, si hay relés, `CONFIG_ROUTE` y `CONFIG_ROUTE_RESULT` |
| Lectura | `CONFIG_GET`, `CONFIG_READ` | Los mismos cuerpos por el recorrido celular |
| Datos por fragmento | 176 bytes | 144 bytes |
| Máximo de fragmentos | 32 | 32 |
| Máximo para aplicar configuración | 4096 bytes | 4096 bytes |

La cabecera de cada fragmento de configuración ocupa 8 bytes. La fragmentación celular deja además espacio para el recorrido dentro del payload cifrado máximo de 184 bytes. Una lectura que no cabe en 32 fragmentos de su ruta devuelve un resultado de tamaño excedido, en lugar de truncarse.

Cada respuesta de fragmento anuncia el mapa recibido; solo se reenvía lo que falta. `CONFIG_COMMIT` incluye longitud total, SHA-256 y momento de aplicación. El nodo valida contenido, identidad numérica y despliegue antes de guardar. El detalle de bytes está en [`frame-format.md`](frame-format.md#configuracion) y [`frame-format.md`](frame-format.md#configuracion-celular).

El sobre MQTT utiliza JSON 4.0 con despliegue, UID del receptor celular, UID del destino, recorrido, tipo de trama y cuerpo hexadecimal. Se publica con QoS 1 sin retención. La respuesta de configuración comprueba token, origen, publicador y ambos UID en el gateway. PUBACK confirma recepción en el broker; la escritura solo concluye con `CONFIG_RESULT` del destino.

## 3. Plazos y reparación

Los plazos de ambas vías son diferentes. El temporizador celular de 20 s no debe atribuirse a toda transferencia remota.

| Mecanismo | Valor actual |
| --- | --- |
| Reintento celular sin respuesta | 20 s |
| Caducidad celular | 600 s desde la creación de la operación |
| Avance celular tras confirmar un fragmento | Se habilita el siguiente envío sin esperar esos 20 s |
| Espera de ACK de una ronda de escritura LoRa | 4 s |
| Rondas de reparación de escritura LoRa | Limitadas por `CFG_MAX_ROUNDS=3` |
| Peticiones de lectura LoRa | Hasta 5, separadas por 20 s |
| Ventana de clase A | Empieza 1,5 s después de oír al nodo y dura 2,5 s |
| Prueba del nuevo archivo tras reiniciar | 240 s iniciales. En radio lenta cuentan la emisión del catálogo y el margen de recuperación del enlace directo o por relé. Véase [registro y catálogo](frame-format.md#registro). |

La caducidad LoRa se calcula con `_plazo_de()`: se duplica el tiempo de trabajo estimado, con mínimo de 60 s. Para clase A se añade dos veces el intervalo de telemetría observado, o dos veces 600 s si se desconoce. El margen no es una garantía de entrega: también intervienen el tiempo de aire, el presupuesto, las guardas y la ruta.

En clase C no se espera una ventana abierta por una transmisión del nodo. En clase A se limita también la ráfaga de configuración. El receptor permanece activo en ambas clases; A no implementa todavía sueño de radio.

## 4. Aplicación y reversión

El resultado de escritura confirma que se aceptó el archivo, no que el equipo haya arrancado con él y siga accesible. El nodo conserva respaldo cuando existe una configuración previa utilizable. Si se programa `apply_at`, mantiene el cambio pendiente hasta esa hora.

Después de arrancar con una configuración en prueba, basta cualquiera de estas evidencias para confirmarla: registro LoRa, un lote publicado por el supernodo o una custodia confirmada. Si vence el plazo de prueba sin obtener evidencia, se restaura el archivo anterior y se reinicia. La prueba de configuración tiene prioridad sobre la recuperación de radio para evitar que ambas intenten corregir el mismo síntoma por caminos distintos.

En el extremo celular se espera la publicación MQTT del resultado antes del reinicio, con máximo de 30 s. La transferencia remota conserva la asignación: cambiar el ID del equipo requiere USB. La falta de respuesta nunca se presenta como aplicación correcta.

## 5. Firmware y presupuesto de aire

La configuración remota y la actualización de firmware no tienen el mismo alcance. La API de actualización remota limita los destinos a enlace LoRa directo con el gateway. La existencia de manejadores de reenvío en el nodo no habilita por sí sola una actualización multisalto en el visor. La versión en ejecución, la imagen disponible, la transferencia, la instalación y la confirmación del arranque son estados separados.

El gateway mantiene una ventana deslizante de una hora con `MODULINKR_DUTY_PCT`, 8 % por defecto. Los fragmentos de configuración consultan ese presupuesto. La difusión de firmware reserva además el 33 % del presupuesto para otras emisiones. Son valores de implementación, no una declaración de que todo el tráfico esté limitado universalmente a un porcentaje legal.

`allow_duty_override` se guarda en cada operación `fw_bcast`, inicialmente desactivado. Al activarlo, la difusión omite la comprobación de presupuesto y reserva. No cambia de forma permanente el límite del gateway ni afecta a otras operaciones. El texto de un control que mencione el 10 % no sustituye el cálculo real: el valor predeterminado del servicio es 8 % y el freno efectivo de firmware incluye la reserva.

La programación USB del nodo conserva NVS y configuración conforme a la geometría comprobada. La radio USB verifica el tipo de chip y consulta `FW?` después de escribir. Copiar una imagen al gateway no equivale a instalarla en los dispositivos.

## 6. Métricas y disponibilidad

`gateway_airtime` conserva los tiempos de aire calculados para las transmisiones ordenadas. El servicio reconstruye el presupuesto con la última hora al reiniciar. Este registro expresa lo ordenado al módulo de radio LoRa con los parámetros configurados; no sustituye la confirmación física de emisión ni una medición RF.

`gateway_metrics` guarda instante, duty cycle, recuentos LoRa y NB-IoT, total y pertenencia de los nodos a cada conjunto. Se registra la primera observación y los cambios; la comprobación periódica detecta la caducidad de rutas y de aire acumulado. Un cambio de miembros se conserva aunque los recuentos sean iguales.

Un nodo con ambas vías disponibles pertenece a ambos recuentos, pero solo una vez al total. La intersección es `online_lora + online_nbiot - online_total`. Los recuentos describen rutas con evidencia vigente, no cuántos módems existen físicamente. El diagnóstico celular distingue registro, MQTT, señal y antigüedad de la observación.

Los eventos se publican con QoS 1 en `modulinkr/v2/<deployment_id>/255/metrics` y se conservan en SQLite hasta PUBACK. El consumidor guarda por despliegue y confirma después. El histórico representa valores mantenidos hasta el cambio siguiente; los extremos añadidos para dibujar un intervalo no son nuevas observaciones de base de datos ni filas de exportación.

## 7. Fuentes y comprobación

La selección y los límites de la API residen en [`otaapi.py`](../../gateway/pi-web/otaapi.py). El transporte celular está en [`mesh_config.py`](../../gateway/pi-service/mesh_config.py); el planificador LoRa y el presupuesto, en [`gateway_service.py`](../../gateway/pi-service/gateway_service.py). En el nodo intervienen [`cfgota.cpp`](../../nodo/src/cfgota.cpp), [`configstore.cpp`](../../nodo/src/configstore.cpp) y [`main.cpp`](../../nodo/src/main.cpp).

Las pruebas locales comprueban selección de ruta, fragmentación, mapas, correlación de identidad, caducidad y métricas con almacenamiento temporal y transportes simulados. No acreditan compilación ESP32, despliegue, lectura o escritura celular real, cortes de una ruta física ni actualización por radio. No se atribuye una versión instalada a los dispositivos a partir de la versión declarada en los fuentes.
