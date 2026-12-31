# Alta USB y firmware del RAK

El firmware común del nodo, la API del gateway y el navegador realizan la preparación del RAK3172-E durante el alta USB. El mantenimiento utiliza el USB del Atom y la UART ya conectada al módulo. No requiere componentes adicionales ni sustituir temporalmente ModuLinkr por un puente.

## Política de versiones

La fuente de verdad es [`../../gateway/pi-service/rak_policy.json`](../../gateway/pi-service/rak_policy.json). El script de precompilación genera las constantes C++ bajo `.pio/generated`. El gateway y el cargador de mantenimiento leen la misma política; el navegador la obtiene de la API autenticada. Una modificación de las versiones aprobadas exige recompilar el firmware y desplegar la política correspondiente.

| Versión identificada | Tratamiento |
| --- | --- |
| Aprobada explícitamente, incluida una posterior al destino | Se conserva y se permite continuar |
| Anterior al destino y dentro del intervalo admitido | Se actualiza a la imagen aprobada antes de guardar la configuración |
| Posterior al destino y ausente de la lista aprobada | Se bloquea el alta sin escritura ni downgrade automático |
| Modelo distinto, versión demasiado antigua o respuesta desconocida | Se bloquea el alta con el motivo correspondiente |
| Cargador pendiente de una actualización identificada previamente en el mismo Atom | Se permite repetir el intento tras confirmar el cargador |

La política del repositorio aprueba RUI 4.3.0 para RAK3172-E y permite actualizar versiones anteriores desde 4.0.6. El mayor número de versión no acredita compatibilidad. Una versión posterior puede cambiar comandos o comportamiento; se incorpora a la lista aprobada después de validarla. El downgrade no forma parte del alta automática ni se garantiza para cualquier combinación de aplicación y cargador.

La aplicación oficial tiene 190784 bytes y SHA256 `a9937177659e26d0f8c6483d9a58f46f3c84ee66be00b53866addc421325df21`. La descarga utiliza la URL oficial fijada en la política. Si el fabricante modifica `latest.bin`, el hash deja de coincidir y se rechaza la imagen. La caché operativa se ubica fuera del repositorio, bajo la cuenta del visor, en `.cache/modulinkr/rak`; `MODULINKR_RAK_CACHE` permite cambiar esa ubicación. No se versiona el binario del fabricante.

## Alta y comprobación

El asistente identifica el nodo y muestra por separado el firmware ModuLinkr y el firmware de la radio RAK. Al guardar por USB, instala primero ModuLinkr si el Atom aún lo necesita, comprueba la radio y actualiza una versión anterior admitida. Solo después envía la configuración. Se conserva NVS y LittleFS durante la instalación del anfitrión. El navegador comprueba el chip ESP32 antes de escribir. El flujo web utiliza el USB del equipo que ejecuta el navegador; los endpoints actuales no programan el Atom conectado al USB del gateway.

El progreso identifica descarga, copia al Atom, escritura del módulo y comprobación de versión. Los porcentajes de copia proceden de bloques confirmados por el Atom; los de instalación proceden de ACK del receptor YMODEM. La última confirmación requiere consultar `AT+VER=?`. Una recepción completa de bytes no se presenta por sí sola como instalación completada.

En Actualizar firmware de nodos, la ficha USB incluye la versión RAK y la acción Comprobar y preparar radio RAK. Una radio aprobada no descarga ni escribe imagen. Una versión posterior desconocida muestra el bloqueo y su causa. La consulta por USB puede interrumpir brevemente la actividad de la radio mientras se detiene RX y se vuelve a configurar.

La API distribuye la política y la imagen verificada; el cliente Web Serial y el firmware aplican las comprobaciones de preparación e identidad. El cliente vincula la operación a la identidad física del Atom. La configuración se rechaza si el firmware no anuncia mantenimiento RAK o si la radio no está aprobada. El arranque normal tampoco habilita una radio cuya versión no figure entre las aprobadas.

La tabla de actualización LoRa conserva la versión anunciada por el catálogo en la columna En ejecución. La operación antigua se identifica como Última instalación por LoRa o Último intento por LoRa e incluye la fecha de su último cambio. Una operación activa se presenta como tal. La actualización USB del anfitrión no reemplaza ese historial ni permite atribuir a su versión antigua el estado actual del nodo.

## Conservación y recuperación

El nodo recibe bloques de hasta 1024 bytes en `/rak-update.part`. Comprueba tamaño, SHA256 y vectores STM32 antes de seleccionar `/rak-update.bin`. La falta de espacio rechaza la operación sin borrar configuración, outbox ni otros datos. Una recepción USB abandonada se cancela después de 30 s sin nuevos bloques, antes de entrar en BOOT.

Antes de entrar en BOOT se guarda `/rak-update.state` con la identidad física del Atom y la versión identificada. Una interrupción posterior conserva imagen y marcador. Al volver a conectar, la preparación comprueba el marcador y la respuesta del cargador antes de permitir otro intento. Un marcador anterior no autoriza escribir sobre una versión posterior desconocida o un modelo distinto. La versión se vuelve a consultar justo antes de iniciar la escritura.

Una vez iniciada la escritura, el Atom ejecuta YMODEM sin depender de que siga abierta la página. Una pérdida de alimentación puede dejar el módulo en su cargador; el siguiente intento requiere acceso USB al mismo Atom. Este mantenimiento no constituye una actualización remota del RAK por LoRa ni permite garantizar la recuperación por software de cualquier fallo físico del módulo.

## Componentes y verificación

La API [`configapi.py`](../../gateway/pi-web/configapi.py) ofrece `/api/config/rak` y `/api/config/rak/image`. La caché y el cliente de mantenimiento se encuentran en [`rak_commission.py`](../../gateway/pi-service/rak_commission.py). La existencia de ese cliente no implica que siga expuesto un flujo de programación USB en el Pi.

El cliente USB del navegador, [`usb-config.ts`](../../gateway/pi-web/frontend/src/lib/usb-config.ts), utiliza [`rak-onboarding.js`](../../gateway/pi-web/static/rak-onboarding.js). El firmware procesa el mantenimiento en [`rak_maintenance.cpp`](../../nodo/src/rak_maintenance.cpp), y [`generate_rak_policy.py`](../../nodo/tools/generate_rak_policy.py) genera las constantes de compilación desde la política JSON.

Las pruebas [`test_rak_maintenance.py`](../../nodo/tests/test_rak_maintenance.py), [`test_rak_policy.py`](../../gateway/pi-service/tests/test_rak_policy.py) y [`test_rak_config_api.py`](../../gateway/pi-web/tests/test_rak_config_api.py) cubren integridad, clasificación y API. Los mecanismos de [recuperación de la radio](radio-recovery.md) se comprueban por separado. No se infiere estabilidad indefinida ni recuperación ante cualquier corte eléctrico a partir de una transferencia completada.
