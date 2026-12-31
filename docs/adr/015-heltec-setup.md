# ADR-015. Alta de la radio LoRa desde el Gateway

31 de diciembre de 2026 · Aceptada

## Contexto

Una radio LoRa nueva puede carecer del firmware de ModuLinkr. En Docker Compose solo el servicio de comunicaciones tiene acceso al dispositivo USB.

## Alternativas y criterio

Programar la placa previamente desde un PC exige otra herramienta. La programación automática al arrancar impide confirmar en qué placa se va a escribir. El asistente permite comprobarla y pedir confirmación.

## Decisión

Se prepara la radio LoRa desde el asistente común de Raspberry Pi, Linux nativo y Docker Compose. El código local permite iniciar la comprobación incluso si la pantalla de la placa está en blanco. La sesión de puesta en marcha mantiene una única petición. El servicio de comunicaciones conserva el control del puerto y utiliza la imagen incluida en el Gateway. El navegador no puede elegir otro puerto ni aportar un archivo.

Antes de escribir se exige la confirmación del modelo y del puerto. Se vuelve a comprobar que el dispositivo, la imagen y la versión observada coinciden con la propuesta. Una radio LoRa sin respuesta requiere identificación física. La consulta por USB no acredita la banda ni la antena.

## Consecuencias

Si la versión instalada coincide con la incluida en el Gateway o es posterior, se conserva. Si se programa la placa, se comprueba la versión tras el reinicio antes de configurar la red o restaurar una copia. Tras una interrupción se vuelve a comprobar la placa sin repetir la escritura automáticamente. Las actualizaciones de mantenimiento siguen un procedimiento independiente.

[Diseño funcional](../functional-design/README.md#df-01-activar-el-sistema) · [Puesta en marcha](../../gateway/pi-web/README.md#alta-de-la-heltec) · [Índice de decisiones](README.md)
