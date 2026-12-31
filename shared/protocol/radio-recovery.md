# Recuperación de la radio LoRa

El Atom controla el RAK3172-E mediante UART. Reiniciar el ESP32 no corta necesariamente la alimentación del módulo, por lo que la recuperación comprueba la radio de forma independiente.

## Arranque y sincronización

[`LoraP2P::applyRadioConfig`](../../nodo/src/lora.cpp) prepara un buffer UART de 4096 bytes, sincroniza comandos y consulta la versión RAK. Solo habilita una versión aprobada por la [política compartida](../../gateway/pi-service/rak_policy.json). Consulta el modo antes de cambiarlo a P2P, detiene recepción, desactiva LPM, aplica parámetros y vuelve a recibir.

Si falla el sondeo se intenta detener RX y se añade una escritura espaciada. `ATZ` se utiliza como recuperación. La espera de 300000 ms empieza cuando se escribe la orden completa en la UART y se conserva aunque falte una respuesta. Si la UART impide escribir la orden, se conserva la posibilidad de enviarla en el siguiente intento. Si la inicialización falla, `main.cpp` mantiene la radio no disponible y vuelve a intentarlo después de 30000 ms.

## Recuperación de la escucha después de CAD

En el RAK3172-E con RUI3 4.3.0, el modo `AT+PRECV=65533` permite transmitir y recuperar la escucha al terminar la emisión. Si la detección de canal ocupado (CAD) impide transmitir, el controlador deja la radio en espera y devuelve `AT_BUSY_ERROR`. La configuración puede seguir indicando recepción activa aunque ya no se reciban paquetes. [Controlador de radio de RAK](https://github.com/RAKWireless/RAK-STM32-RUI/blob/5e6009a4f24cadef135fe84b9158c51798ad51c7/cores/STM32WLE/external/STM32CubeWL/Middlewares/Third_Party/SubGHz_Phy/stm32_radio_driver/radio.c#L1644-L1659) y [servicio P2P de RUI3](https://github.com/RAKWireless/RAK-STM32-RUI/blob/5e6009a4f24cadef135fe84b9158c51798ad51c7/cores/STM32WLE/component/service/lora/service_lora_p2p.c#L435-L474).

Al recibir `AT_BUSY_ERROR` durante un envío, el Atom envía `AT+PRECV=0`, espera `OK`, envía `AT+PRECV=65533` y espera otro `OK`. Durante esta secuencia sigue atendiendo los eventos de la UART y mantiene en espera los envíos por radio. El rearme se completa incluso si caduca el turno del paquete y se cancela su reintento.

En el monitor serie, `radio.rx_rearm` con `stage=listen result=ok` indica que el RAK aceptó reactivar la recepción. La llegada de una trama posterior, por ejemplo un anuncio del padre, comprueba que se ha recuperado la escucha. Si alguna orden devuelve un error o pasan 1500 ms sin respuesta, se registra la etapa fallida, se suspenden los envíos y se activa la recuperación de la radio.

## Transmisión incierta y detección de fallo

`TXP2P DONE` confirma que el módulo terminó la transmisión local. Si no llega dentro de la guarda calculada, se marca el resultado como incierto y se impiden nuevos envíos hasta recuperar la radio. Se evita atribuir una confirmación tardía al siguiente paquete. Esto es diferente del timeout del ACK remoto.

El driver detecta transmisiones sin confirmación y silencio de recepción según actividad y temporizadores. Los umbrales se encuentran en [`lora.h`](../../nodo/src/lora.h) y el cálculo en [`lora.cpp`](../../nodo/src/lora.cpp). El silencio es un síntoma: también puede corresponder a ausencia de vecinos, parámetros incompatibles o descarte por seguridad. Los contadores de MIC y antigüedad ayudan a distinguirlo.

## Escalada de recuperación

`radioHealthTick` en [`main.cpp`](../../nodo/src/main.cpp) conserva el motivo y los contadores antes de intervenir. Primero reconfigura la radio y después intenta reiniciar el módulo. Tras agotar la escalada, la reconfiguración vuelve a intentarse a los 30000 ms si el controlador ha suspendido los envíos. Si solo hay silencio, el plazo sigue siendo de 300000 ms. Si la radio queda no disponible, interviene el reintento de inicialización de 30000 ms. Se mantiene la guarda de ATZ y se evita el reinicio automático del Atom.

El Atom conserva en LittleFS el último intento de nivel 2. Distingue la orden aplazada por la guarda, la orden que no se pudo escribir, la escritura completada y el arranque observado en la respuesta del módulo. La verificación con tráfico posterior registra su propia hora. El detalle se incluye en las emisiones habituales de `NODE_HEALTH` cuando vuelve el enlace. El Gateway registra `node_health.radio_recovery` con motivo, resultado y horas disponibles. Si la ampliación incluye códigos desconocidos, se conservan los contadores del informe base.

El contador de reinicios observados de la radio se alimenta del mensaje de arranque del RAK. El Atom conserva su propio arranque y su causa, leída del ESP32. El último intento de reiniciar la radio y la última recuperación del enlace se registran por separado. Para acreditar la recuperación del enlace se requiere un intercambio válido posterior al inicio del episodio, como el acuse de una lectura o la confirmación de un nuevo registro. Un informe de salud puede contener un intento aplazado y, más adelante, una recuperación comprobada. [Seguimiento de reinicios en Memfault](https://docs.memfault.com/docs/mcu/reboot-reason-tracking) y [estados de disponibilidad en Kubernetes](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/).

Durante la prueba de una configuración nueva se aplaza esta escalada para permitir que la reversión de configuración resuelva parámetros incorrectos. La declaración de recuperación requiere tráfico nuevo y superar la ventana de verificación; recibir un `OK` AT no acredita por sí solo una radio recuperada. Se conserva hora y outbox durante la recuperación de radio.

## Preparación antes de instalar firmware

[`fwota.cpp`](../../nodo/src/fwota.cpp) comprueba imagen, tamaño y hash antes de pedir la preparación de radio. `prepareForRestart` espera la guarda de la transmisión en vuelo, descarta la cola pendiente, detiene RX y exige respuesta AT.

Si falla, devuelve resultado 6 y causa 18, `RADIO_NOT_READY`, sin seleccionar una partición nueva ni reiniciar el Atom. Se conservan la imagen y su mapa para otro intento. El gateway comunica ese rechazo inmediato; la confirmación de instalación correcta requiere el reporte posterior del firmware arrancado.

## Mantenimiento del RAK

El alta normal utiliza el mantenimiento integrado descrito en [`rak-onboarding.md`](rak-onboarding.md). La actualización del firmware interno del RAK requiere USB; no es una OTA del RAK por LoRa. El entorno `rak-bridge` y [`update_rak.py`](../../nodo/tools/update_rak.py) permanecen como herramientas manuales con verificación de modelo, imagen y versión final.

La versión instalada se comprueba en cada módulo con `AT+VER=?`. La [política de versiones](rak-onboarding.md#política-de-versiones) determina si se admite el mantenimiento por USB.

## Validación

[`test_radio_startup.py`](../../nodo/tests/test_radio_startup.py), [`test_radio_health.py`](../../nodo/tests/test_radio_health.py), [`test_tx_ack_timing.py`](../../nodo/tests/test_tx_ack_timing.py) y [`test_ota_coexistence.py`](../../nodo/tests/test_ota_coexistence.py) comprueban arranque, escalada, temporizadores y preparación con dependencias simuladas. La estabilidad eléctrica, la temporización UART y la recuperación tras cortes físicos requieren comprobación en hardware.
