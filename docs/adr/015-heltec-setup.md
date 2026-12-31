# ADR-015. Alta de la Heltec desde el Gateway

Decisión del 31 de diciembre de 2026.

## Problema

Una Heltec nueva puede carecer del firmware de ModuLinkr. Exigir su programación previa en un PC obliga a disponer de otra herramienta. Programarla al arrancar impide confirmar con el usuario en qué placa se va a escribir. En Docker Compose solo el servicio de comunicaciones tiene acceso al dispositivo USB.

## Decisión

Se prepara la radio desde el asistente común de Raspberry Pi, Linux nativo y Docker Compose. El código local permite iniciar la comprobación incluso si la pantalla de la placa está en blanco. La sesión de puesta en marcha mantiene una única petición. El servicio de comunicaciones conserva el control del puerto y utiliza la imagen incluida en el Gateway. El navegador no puede elegir otro puerto ni aportar un archivo.

Antes de escribir se exige la confirmación del modelo y del puerto. Se vuelve a comprobar que el dispositivo, la imagen y la versión observada coinciden con la propuesta. Una radio sin respuesta requiere identificación física. La consulta por USB no acredita la banda ni la antena.

## Consecuencias

Se conserva una versión idéntica o posterior. Si se escribe, se verifica la versión tras el reinicio antes de permitir la configuración de red o la restauración. Si se interrumpe el proceso, se vuelve a comprobar la placa. Se evita repetir la escritura automáticamente. Las actualizaciones de mantenimiento mantienen su procedimiento independiente.

[Diseño funcional](../functional-design/README.md#df-01-activar-el-sistema) · [Puesta en marcha](../../gateway/pi-web/README.md#alta-de-la-heltec) · [Índice de decisiones](README.md)
