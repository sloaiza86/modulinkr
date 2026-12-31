# Firmware de nodo y supernodo

El firmware realiza adquisición Modbus RTU, comunicación LoRa y, en el rol de supernodo, comunicación NB-IoT. El rol y los periféricos se definen mediante `/config.json` en LittleFS.

## Plataforma y organización

La aplicación principal utiliza M5Stack Atom Lite y un RAK3172-E por UART para LoRa P2P. Modbus utiliza SoftwareSerial; el supernodo añade el módem SIM7028 en la otra UART hardware. Los entornos y pines se definen en [`platformio.ini`](platformio.ini) y [`src/main.cpp`](src/main.cpp).

| Fuente | Responsabilidad |
| --- | --- |
| [`src/config.cpp`](src/config.cpp) | Validación de configuración y construcción de catálogo |
| [`src/mesh.cpp`](src/mesh.cpp), [`src/lora.cpp`](src/lora.cpp) | Vecinos, selección de padre y control de radio |
| [`src/main.cpp`](src/main.cpp) | Muestreo, confirmaciones, búsqueda, custodia y coordinación |
| [`src/outbox.cpp`](src/outbox.cpp), [`src/pending.cpp`](src/pending.cpp) | Muestras retenidas y transmisiones pendientes |
| [`src/nbiot_service.cpp`](src/nbiot_service.cpp) | Módem, MQTT, catálogo y operaciones celulares |
| [`src/rak_maintenance.cpp`](src/rak_maintenance.cpp) | Preparación y actualización USB del RAK |

## Recorrido de una lectura

Se obtiene hora antes de muestrear. Cada captura conserva valores, estados Modbus, secuencia, identidad física, sesión y huella de catálogo. El intervalo siguiente comienza después de terminar la captura anterior; una demora no provoca una ráfaga de capturas atrasadas.

Con padre LoRa se utiliza la ruta al gateway. Aceptar una trama en el driver puede significar que sigue en cola: el plazo de ACK comienza al recibir `TXP2P DONE`. Ese evento confirma transmisión local, no recepción remota. Sin confirmación se aplican reintentos y retención; la outbox tiene capacidad finita, compartida entre muestras propias y custodia.

Sin ruta al gateway se puede buscar un supernodo, recibir ofertas y guardar un recorrido de custodia. El ACK de custodia confirma aceptación por el supernodo. El supernodo conserva la muestra celular hasta que la VM confirma su almacenamiento en PostgreSQL. El [contrato MQTT](../shared/protocol/mqtt-topics.md) describe las confirmaciones y la recuperación. Los límites y parámetros efectivos se detallan en [`mac.md`](../shared/protocol/mac.md), [`node-config.md`](../shared/protocol/node-config.md) y [`batch-format.md`](../shared/protocol/batch-format.md).

## Configuración y operaciones

El [contrato de configuración](../shared/protocol/node-config.md) utiliza JSON 3.8. Incluye la dirección, el rol, el transporte, los dispositivos Modbus, las lecturas y las escrituras. Los [ejemplos de las pruebas](tests/fixtures/) contienen datos ficticios. Para preparar un equipo se utiliza el [procedimiento de alta](../docs/help/manual/es.md#6-añadir-y-configurar-nodos) de su despliegue.

La configuración se recibe por USB o por red, con validación y respaldo. La vía de red utiliza LoRa o NB-IoT mediante un supernodo. Una configuración en prueba dispone inicialmente de 240 s para confirmar conectividad mediante registro LoRa, publicación celular del supernodo o custodia confirmada. En radio lenta, la emisión del catálogo puede ampliar ese plazo. Con el gateway como padre se puede reservar una vuelta adicional tras emitir el catálogo completo. Por relé, los ecos del padre permiten ampliar el plazo a medida que se emiten partes de la vuelta de recuperación. La prueba de firmware y sus condiciones de arranque son un mecanismo distinto.

Las acciones `writes[]` admiten 0x05, 0x0F, 0x06 y 0x10. Se persiste la operación antes de ejecutarla y se conserva su resultado para contestar duplicados. La confirmación del bus no sustituye una lectura posterior del registro. El contrato completo está en [`commands-format.md`](../shared/protocol/commands-format.md).

El mantenimiento LoRa admite reinicio y puesta a cero de contadores con las condiciones de ocupación y persistencia definidas en [`frame-format.md`](../shared/protocol/frame-format.md). La recepción de firmware, el guardado de configuración y la ejecución Modbus se coordinan para evitar operaciones incompatibles.

## Compilación y carga

Se requiere VS Code con PlatformIO y el soporte de la plataforma definido en `platformio.ini`. Se abre `nodo/` como proyecto y se selecciona `atom-lite` para la aplicación normal. Para la carga se conecta el Atom por USB y se comprueba el puerto seleccionado.

En las tareas de PlatformIO se ejecuta **Build** para compilar, **Upload** para cargar y **Monitor** para consultar la salida serie. La paleta de comandos de VS Code ofrece las mismas acciones como `PlatformIO: Build`, `PlatformIO: Upload` y `PlatformIO: Monitor`. No se necesita un atajo de teclado específico del sistema operativo.

Después de una compilación correcta, el empaquetado se ejecuta desde `nodo/` en una terminal Bash del equipo de desarrollo (Mac o un entorno POSIX con Python y las herramientas de PlatformIO disponibles):

```bash
./make_dist.sh
```

El empaquetado no compila ni carga dispositivos. El entorno `rak-bridge` es una herramienta manual de mantenimiento; el alta normal prepara la radio desde el firmware común.

La compilación toma la clave pública de publicación de `~/.config/modulinkr/firmware-release.pem` o de la ruta indicada por `MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY`. El Gateway verifica con la misma clave pública instalada en `/etc/modulinkr-firmware-release.pem`, con escritura reservada a root y lectura para sus servicios. Antes de admitir actualizaciones remotas se instala por USB una compilación del Atom con esa raíz de confianza. Una compilación sin clave conserva la operación y la recuperación por USB.

El empaquetado completo firma la aplicación OTA mediante espsecure con la clave privada P-256 indicada en `MODULINKR_FIRMWARE_RELEASE_SIGNING_KEY`. La clave debe estar fuera del árbol del proyecto y carecer de permisos de grupo u otros usuarios. El empaquetado comprueba que la clave corresponda a la compilación y calcula el SHA-256 sobre la aplicación firmada. La opción `--usb-only` genera el binario de recuperación por USB sin publicar una nueva aplicación OTA.

## Radio y diagnóstico

El arranque exige una versión del RAK aprobada en la política compartida. La recuperación comprueba UART y radio, pausa una transmisión de resultado incierto y no reinicia automáticamente el Atom por escalada de salud LoRa. La instalación OTA exige preparar la radio antes de seleccionar la partición nueva. Los procedimientos se desarrollan en [`radio-recovery.md`](../shared/protocol/radio-recovery.md) y [`rak-onboarding.md`](../shared/protocol/rak-onboarding.md).

El LED indica la vía y el nivel de confirmación: verde para ACK del gateway, amarillo para custodia y cian para publicación MQTT. El parpadeo distingue espera de confirmación; los estados de error y firmware tienen prioridad. La selección y caducidad se comprueban en [`test_status_led.py`](tests/test_status_led.py).

El supernodo comprueba el modo de radio del SIM7028 antes de leer la SIM. Si la radio está desactivada, la activa y verifica el resultado. Conserva el contexto de datos cuando coincide con el APN configurado. Cuando el broker confirma por MQTT con TLS una publicación de la aplicación, el Atom puede guardar el operador utilizado por esa SIM en ese despliegue.

Si la búsqueda automática continúa durante 30 minutos y existe un operador guardado para la misma SIM y el mismo despliegue, el Atom intenta registrarse una vez con ese operador. A continuación comprueba que el módem vuelva a automático. Un reinicio durante el intento conserva la obligación de volver a automático. Hace falta otra publicación confirmada antes de permitir otro intento manual. Sin historial, la búsqueda continúa en automático. Durante la recuperación, el Atom sigue tomando medidas y utiliza LoRa cuando está disponible. Las muestras pendientes se guardan en LittleFS y se envían al recuperar MQTT.

Los errores NB-IoT se registran por USB incluso con el volcado AT desactivado. Se omiten ecos de comandos que pueden contener credenciales. El monitor permite observar los eventos mientras está conectado; no constituye un archivo persistente de todos los errores.

## Validación y referencias

[`tests/`](tests/) contiene comprobaciones nativas de C++ y pruebas de protocolo con dependencias simuladas. Estas pruebas no acreditan temporización, alcance de radio, aceptación de un sensor ni recuperación física de un módem.

La [trama](../shared/protocol/frame-format.md), la [identidad](../shared/protocol/identity-safety.md) y la [configuración remota](../shared/protocol/mesh-configuration.md) describen los contratos comunes con el gateway y el servidor.
