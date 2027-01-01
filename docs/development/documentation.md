# Guía editorial de ModuLinkr

Esta guía se aplica a la Wiki de GitHub, la ayuda sin conexión del visor y del asistente, los manuales en PDF, las consultas de Lirki sobre el producto y las instrucciones de instalación enlazadas desde la web. También se aplica cuando cambia un control, un permiso, un procedimiento, una descarga o el resultado que puede observarse. La [sincronización de manuales](../../tools/wiki/README.md) describe cómo incorporar los cambios.

Una persona debe poder abrir el artículo desde un buscador, reconocer si se aplica a su equipo, completar la tarea y comprobar el resultado sin recorrer el manual desde el principio. Antes de redactar se sigue el recorrido en la versión documentada. Si la interfaz, el instalador y el manual se contradicen, se comprueba la causa antes de dar instrucciones.

## Organizar la ayuda por tareas

La portada de la Wiki identifica la edición y enlaza el índice de cada idioma. En español se titula «Índice». En los demás idiomas se usa el rótulo breve equivalente. Las guías y los artículos indican la versión cuando hace falta para elegir un paquete o seguir un procedimiento. En el visor, **Ayuda** abre el índice con el buscador. El asistente de puesta en marcha puede enlazar a un paso concreto. Desde el índice se elige qué hacer según el punto de partida. La barra lateral facilita volver al índice, abrir las tareas frecuentes y cambiar de área. Se evita repetir en cada página el inventario completo de enlaces.

| Área | Qué debe poder resolver el lector |
| --- | --- |
| Primeros pasos | Reconocer el Gateway, el Servidor, los nodos y la radio. Entender qué hace cada equipo y qué hace falta para empezar. |
| Instalación | Elegir un método. Instalar el Gateway en Raspberry Pi, en Linux nativo o con Docker Compose. Preparar el equipo del Servidor. |
| Puesta en marcha | Abrir el asistente, comprobar la conexión y la identidad, obtener el código, preparar la radio, configurar LoRa, instalar o vincular el Servidor, verificar certificados, crear la cuenta, configurar la verificación en dos pasos y comprobar la primera lectura. |
| Dispositivos y comunicaciones | Incorporar nodos, configurar LoRa y NB-IoT, conectar dispositivos Modbus y distinguir las lecturas de las escrituras. |
| Operación y supervisión | Interpretar el resumen de red, la topología y el mapa. Consultar y exportar históricos, gestionar alarmas y notificaciones y usar Lirki. |
| Integraciones | Configurar y comprobar BACnet/IP, MQTT, PostgreSQL y MCP, incluidos los permisos y límites de cada servicio. |
| Administración y seguridad | Gestionar usuarios, permisos, certificados, preferencias y configuración del Gateway y del Servidor. |
| Mantenimiento y recuperación | Actualizar, crear copias, restaurar, consultar el diagnóstico y comprobar el resultado de una operación. |
| Solución de problemas | Partir del síntoma, localizar el equipo afectado, comprobar la causa y recuperar el servicio sin agravar el incidente. |
| Referencia técnica | Consultar términos, requisitos, límites y especificaciones. Enlazar la referencia vigente de cada protocolo. |

Una tarea con un resultado propio merece una entrada directa. Una acción que solo tiene sentido dentro de un procedimiento se conserva junto a sus pasos. El número de páginas se decide por la facilidad de uso. La agrupación en libros para la impresión puede ser distinta. Al reorganizar se comprueba dónde queda cada tarea anterior, incluidos los fallos, las variantes de instalación y la recuperación.

Los títulos, el índice, el menú lateral y las referencias cruzadas se leen sin números de capítulo. Se enlaza «Comprobar el certificado del Gateway» en el punto en que se necesita. Los identificadores internos de los temas permanecen estables, independientes del orden y del idioma. Un cambio de título exige comprobar las direcciones entrantes y conservar los destinos anteriores siempre que sea posible.

## Redactar un procedimiento

Se empieza por el resultado y el equipo al que se aplica. El título de una tarea usa un verbo y un objeto concretos. Los artículos de diagnóstico se titulan con el síntoma que se reconoce en pantalla. El vocabulario y la profundidad se ajustan a quien realiza la tarea.

- **Antes de comenzar.** Indicar el modelo, la versión, el acceso, los permisos, los materiales y los datos que hace falta conocer. Explicar cómo decidir entre alternativas y qué cambia si ya hay una instalación.
- **Procedimiento.** Situar cada acción en su pantalla o terminal. Usar los nombres exactos de los controles en ese idioma y explicar el efecto de las decisiones. Numerar solo acciones que deban seguir un orden, desde uno, sin saltos dentro del procedimiento. Las alternativas se separan por nombre. Se evita obligar a avanzar y retroceder entre capítulos.
- **Precauciones.** Antes de borrar, sustituir datos, detener lecturas, enviar información fuera de la instalación o realizar una operación con coste, explicar el efecto, qué conservar y cuándo detenerse. La advertencia debe leerse sin desplegar nada.
- **Resultado.** Indicar qué valor, mensaje o estado debe aparecer y dónde comprobarlo. Se distingue entre guardar, enviar, recibir, aplicar y confirmar. La falta de confirmación por sí sola no acredita un fallo.
- **Si algo falla.** Nombrar el síntoma, la comprobación más sencilla, la acción segura y cómo reconocer la recuperación. Indicar cuándo no repetir una orden y dónde consultar el diagnóstico.
- **Continuación.** Enlazar la siguiente tarea que corresponda a ese recorrido. Separar la restauración de la instalación nueva y ofrecer acceso a las tareas relacionadas según su utilidad.

Se toman como referencia la [elección de plataforma de ThingsBoard](https://thingsboard.io/docs/pe/installation/), sus guías para [Raspberry Pi](https://thingsboard.io/docs/pe/installation/rpi/), [Ubuntu](https://thingsboard.io/docs/pe/installation/ubuntu/) y [Docker](https://thingsboard.io/docs/pe/installation/docker/), y la [guía de dispositivos USB de Microsoft Learn](https://learn.microsoft.com/es-es/azure/iot-edge/how-to-connect-usb-devices). Se adopta su forma de guiar decisiones y comprobar resultados. Los pasos, los límites y los ejemplos proceden de ModuLinkr.

## Dar formato en GitHub Wiki

En la Wiki se identifica la versión en la portada. Las páginas interiores solo incluyen el número cuando hace falta para elegir una descarga, comprobar compatibilidad o ejecutar un procedimiento. Se conserva la identificación de la edición en los manuales empaquetados.

Se usa Markdown con los elementos HTML que admite GitHub. El título aparece una sola vez. Si GitHub lo presenta a partir del nombre de la página, el contenido comienza con el selector de idioma. Se mantiene una jerarquía continua de títulos. Los índices extensos y las explicaciones complementarias pueden usar [secciones desplegables](https://docs.github.com/es/get-started/writing-on-github/working-with-advanced-formatting/organizing-information-with-collapsed-sections). Los requisitos, riesgos y resultados se mantienen visibles.

Debajo del título, el resumen del selector identifica el idioma actual. Al abrirlo aparecen Español, English, Català, Valencià, Euskara, Galego y Aranés. Se distingue el actual con texto y se enlazan los otros seis con el mismo tema y versión. No se pierde el método de instalación en el cambio de idioma. La portada ofrece el acceso directo a cada idioma sin necesidad de desplegar un menú. Se comprueba la navegación por teclado y en pantallas estrechas.

Se usan tablas sencillas para comparar, citas con un rótulo explícito para avisos, bloques de código con el lenguaje indicado y enlaces con nombres que describan el destino. Cada bloque de comandos indica antes en qué equipo y directorio se ejecuta. Los comandos se pueden copiar sin el indicador del terminal, sin resultados intercalados y sin sustituir valores desconocidos. La salida esperada se presenta aparte.

Se puede usar una figura, una captura, una animación breve o un diagrama Mermaid cuando aclara una acción o una relación. Se conserva una explicación equivalente accesible en la ayuda local y en el PDF. La [barra lateral y el pie de la Wiki](https://docs.github.com/es/communities/documenting-your-project-with-wikis/creating-a-footer-or-sidebar-for-your-wiki) ofrecen orientación general. Los enlaces anterior y siguiente dependen de la tarea y se colocan al final del artículo. La presentación debe funcionar con el aspecto nativo de GitHub, sin scripts, hojas de estilo propias ni controles simulados.

### Muestra de formato para Raspberry Pi

Este ejemplo conserva los enlaces de una misma publicación para que la imagen coincida con su firma y su huella. En la Wiki, el título es el de la página y el selector enlaza las traducciones del tema. El ejemplo de redacción no sustituye al procedimiento de instalación.

---

#### Instalar ModuLinkr en Raspberry Pi

<details>
<summary>Idioma · Español</summary>

Español (actual) · English · Català · Valencià · Euskara · Galego · Aranés

</details>

Esta guía explica cómo preparar una Raspberry Pi para utilizarla como Gateway de ModuLinkr. La imagen incluye el sistema operativo y los servicios necesarios para abrir el asistente de puesta en marcha.

##### Antes de comenzar

Comprueba qué necesitas para conectar la radio y acceder al Gateway. Para una Raspberry Pi Zero 2 W, prepara los siguientes elementos.

| Componente | Requisito |
| --- | --- |
| Almacenamiento | Una tarjeta microSD y un lector para el ordenador donde se grabará la imagen. |
| Alimentación | Una fuente adecuada para la Raspberry Pi. |
| Conectividad | Una red Wi-Fi de 2,4 GHz o una conexión Ethernet con un adaptador compatible. |
| Radio LoRa | Una radio Heltec WiFi LoRa 32 V3, su antena, un cable USB de datos y un adaptador USB OTG. Si hay que conectar también un adaptador Ethernet, utiliza un concentrador OTG. |
| Acceso a la consola | Un monitor y un cable o adaptador de mini HDMI a HDMI si necesitas leer el código en la consola o comprobar allí la huella del certificado. |

##### Descargar la imagen

[Descargar ModuLinkr 1.0.0 para Raspberry Pi](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/modulinkr-gateway.img.xz)

Antes de grabar la imagen, verifica la firma de la lista de archivos y comprueba la huella de la imagen. Si alguna comprobación falla, detén la instalación.

> **Importante**
>
> Al grabar la imagen se borra todo el contenido de la tarjeta microSD seleccionada. Guarda los archivos que quieras conservar y comprueba el nombre y la capacidad de la tarjeta antes de confirmar.

<details>
<summary>Cómo comprobar la integridad de la imagen</summary>

Obtén la [lista de huellas](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) y [su firma](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig) de la misma versión. Comprueba la firma con la clave pública de catálogo que hayas verificado por un medio independiente. Después compara la huella SHA-256 de la imagen con la entrada de `modulinkr-gateway.img.xz`. Si utilizas el catálogo de Raspberry Pi Imager, comprueba también la entrada de `imager.json`.

</details>

##### Preparar la tarjeta microSD

Abre Raspberry Pi Imager en el ordenador que tiene el lector de tarjetas. Selecciona el modelo de Raspberry Pi que vas a utilizar y la imagen local que acabas de verificar.

---

En el artículo completo se coloca la captura de Imager junto a la selección correspondiente. Se continúa con la tarjeta de destino, la preparación de la red, la grabación, la verificación, el montaje y el arranque. El pie incluye «Anterior · Elegir el método de instalación» y «Siguiente · Iniciar la puesta en marcha» como enlaces. El selector, los comandos y la navegación se comprueban en la edición generada.

### Muestra de redacción para obtener el código

Se utiliza «radio LoRa» para nombrar el equipo. Se reserva la marca para identificar el modelo al elegir la placa o confirmar la instalación del firmware. Se distingue qué dato muestra cada pantalla y para qué se necesita.

> Durante el primer arranque, el Gateway genera un código de configuración de ocho dígitos. Tienes 15 minutos para utilizarlo. El código deja de ser válido al usarlo o tras seis intentos fallidos.
>
> Antes de preparar la radio o introducir el código, comprueba la huella del certificado del Gateway. Puedes consultarla en un monitor conectado a la Raspberry Pi por HDMI o utilizar una referencia independiente y fiable de ese equipo. La pantalla de la radio no muestra la huella. Si no puedes comprobar la identidad del Gateway, detén la configuración.
>
> Busca el código en la pantalla de la radio LoRa o en la consola de la Raspberry Pi. Si no aparece en la radio, pulsa **Preparar la radio LoRa** y sigue las instrucciones del asistente. Si ya puedes leer el código, introdúcelo en **Código de configuración** y pulsa **Desbloquear Gateway**.

## Conectar la web con la instalación

La web ofrece una sola acción por método. «Instalar en Raspberry Pi», «Instalar en Linux» e «Instalar con Docker Compose» abren la tarea correspondiente en el idioma del visitante. Cada guía contiene las descargas necesarias y la forma de comprobarlas. Se evita obligar a buscar un archivo en la lista general de una versión.

| Método | Recorrido que se debe documentar y comprobar |
| --- | --- |
| Raspberry Pi | Imagen y catálogo de Imager, verificación, preparación de la microSD, conexión de la antena y la radio, arranque y acceso a la consola. |
| Linux nativo | Requisitos del anfitrión, selección de arquitectura, verificación de la firma del índice y de la huella del paquete `.deb`, instalación con APT y consulta de la dirección, la huella y el código. |
| Docker Compose | Arquitectura, descarga y verificación del paquete, carga de imágenes, permisos y puerto USB, configuración, arranque, servicio de actualizaciones y consulta de la dirección, la huella y el código. |

Los comandos de Linux y Compose se agrupan en operaciones breves y comprobables. Se aprovecha la detección disponible y se explica cómo decidir si aparecen varios dispositivos. No se ejecutan como administrador descargas sin verificar. Una simplificación del instalador solo aparece en las instrucciones de las versiones que la incluyen.

Los tres métodos llevan al mismo asistente. Se comprueba el Gateway, se prepara la radio LoRa antes de configurar la red LoRa y se explica cuándo instalar o vincular el Servidor. El firmware de la radio está incluido en el Gateway. Se distinguen el código de configuración, la verificación en dos pasos y las credenciales de acceso. El recorrido termina con una lectura comprobada en el sistema.

La fuente de las descargas es la publicación firmada de GitHub Releases. Se vinculan imagen, catálogo, paquetes, lista de huellas y firma de una misma versión. Al publicar una versión se actualizan los destinos que correspondan a la edición vigente. Una edición anterior conserva sus instrucciones y archivos. Se comprueban las tres rutas en los siete idiomas, incluida la disponibilidad real. No se anuncian paquetes inexistentes ni se mantienen avisos de indisponibilidad cuando ya se han publicado.

## Escribir en cada idioma

Se redacta cada texto desde la operación y el contexto, también el original en español. Se comprueba el nombre exacto de los controles en el producto de ese idioma. Se adaptan vocabulario profesional, registro, sintaxis, puntuación, unidades y convenciones locales. Los comandos, las claves de configuración y los diagnósticos literales se conservan. Se distingue el significado de una sigla de la pieza o el control que designa.

| Idioma | Referencias para resolver dudas terminológicas |
| --- | --- |
| Español | Microsoft Learn y documentación industrial de los fabricantes. |
| Inglés | ThingsBoard, Docker, Microsoft Learn y documentación del proveedor. |
| Catalán | TERMCAT y Softcatalà. |
| Valenciano | Acadèmia Valenciana de la Llengua y documentación técnica en valenciano. |
| Euskera | Euskalterm y Elhuyar. |
| Gallego | TERMIGAL y Proxecto Trasno. |
| Aranés | Institut d’Estudis Aranesi y documentación técnica en aranés. |

Se lee cada versión por separado y después se comparan las condiciones, los pasos, los permisos, las advertencias y el resultado. Una coincidencia de claves no acredita la calidad de una traducción. Se documentan las dudas terminológicas y las revisiones por hablantes que falten.

## Revisar las imágenes

Se usa la aplicación real en un entorno local aislado y un único ejemplo industrial ficticio coherente, Vega Clara. Se comprueba que las cuentas, los nombres, los identificadores, las lecturas y los avisos pertenecen a ese ejemplo. Quedan excluidos los datos y las capturas del banco, incluso retocados. Se revisan también los metadatos.

Se conserva cada imagen que siga correspondiendo a la interfaz, al idioma y al paso. Para las vistas adaptables se comprueban escritorio y móvil. La captura de una herramienta de escritorio se obtiene en su entorno real. Se incluye un pie breve y un texto alternativo que explique el dato o la acción relevante. El paso se entiende aunque la imagen no se cargue. Solo se incorporan a la distribución los recursos utilizados.

## Aceptar una edición

Se mantiene una sola vía de incorporación. La Wiki publica al guardar. El flujo de sincronización prepara una propuesta para los cambios de texto admisibles. Se revisan las traducciones, las figuras y los temas vinculados antes de integrar la [edición de distribución](../help/README.md). Si cambian la estructura o los recursos, se sigue la [revisión de la Wiki](../../tools/wiki/README.md) y se comprueba que se conservan las ediciones pendientes.

La comprobación automática cubre lo que puede medirse. Se cotejan temas e idiomas, enlaces, recursos, destinos de instalación, versión y reconstrucción del contenido. Una pérdida de texto, una dirección incorrecta o una base divergente impiden aceptar el cambio. La revisión editorial exige seguir la tarea completa, leer los avisos en su contexto y comprobar la respuesta cuando algo falla.

Antes de integrar se deja constancia de la versión, las tareas y los idiomas revisados, el resultado y los límites de la comprobación. Se distinguen la inspección de la interfaz, la prueba en un entorno aislado y el ensayo en un equipo físico. Se verifican el acceso contextual, la búsqueda y el regreso, la consulta del manual por Lirki y los PDF afectados, incluidos los enlaces y los comandos impresos. La ayuda permanece disponible sin conexión. Tras la integración se generan los PDF y la edición que incorporará la siguiente distribución. Los equipos en uso conservan la ayuda de su versión hasta que se actualicen.
