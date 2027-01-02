# Guía editorial de ModuLinkr

Quien abre la ayuda desde el buscador debe reconocer su caso, saber por dónde empezar y poder comprobar el resultado.

Para escribir un artículo se parte de [la pregunta del lector](#elegir-el-tipo-de-guía). La guía explica cómo [redactar los pasos](#redactar-un-procedimiento) y [comprobar si se entienden](#comprobar-si-se-entiende). Los [ejemplos de ModuLinkr](#modelos-de-redacción) muestran cómo aplicar las técnicas de la [documentación de ThingsBoard](https://thingsboard.io/docs/pe/).

Para preparar la edición se puede consultar el [formato de la Wiki](#dar-formato-en-github-wiki), la [instalación](#conectar-la-web-con-la-instalación), los [idiomas](#escribir-en-cada-idioma), las [imágenes](#revisar-las-imágenes) y los [criterios de aceptación](#aceptar-una-edición).

Estas pautas se aplican a la Wiki, la ayuda sin conexión del visor y del asistente, los PDF, las consultas de Lirki y las instrucciones enlazadas desde la web. Se consultan también al cambiar un control, un permiso, un procedimiento, una descarga o su resultado.

## Elegir el tipo de guía

«¿Cómo hago para que me avisen cuando sople mucho viento?» Quien gestiona el riego necesita elegir una lectura, un límite y los destinatarios del aviso. La configuración del correo corresponde al administrador. Se le dedica una guía propia y se indica cuándo pedirle ayuda.

Se formula la pregunta con las palabras que usaría el lector. Cada pregunta de la tabla enlaza con una muestra.

| Pregunta del lector | Forma de escribir la respuesta |
| --- | --- |
| [¿Qué significa?](#explicar-un-concepto) | Definir el término por su efecto y mostrar un caso reconocible. |
| [¿Cuál elijo?](#elegir-cómo-instalar) | Empezar por las situaciones que el lector puede identificar. Enlazar cada opción con su propio recorrido. |
| [¿Cómo empiezo?](#enseñar-a-configurar-una-regla) | Usar un caso completo. Presentar cada concepto cuando se necesite y terminar con el primer resultado útil. |
| [¿Cómo conecto dos aplicaciones?](#conectar-dos-aplicaciones) | Identificar el origen y el destino de cada dato. Comprobar el intercambio con un ejemplo de lectura. |
| [¿Cómo hago esto?](#resolver-una-tarea-frecuente) | Empezar en el lugar donde se hace la tarea. Explicar solo las decisiones que afectan a ese resultado. |
| [¿Por qué ocurre?](#diagnosticar-por-el-síntoma) | Usar el síntoma como título. Indicar qué mirar, cómo interpretar lo que aparece y qué hacer en cada caso. |
| [¿Qué valores admite?](#documentar-estados-y-límites) | Organizar la consulta por campo, unidad o estado. Dar el valor inicial, sus límites y su efecto cuando correspondan. |

Un mismo tema puede necesitar varias entradas. «Qué es una alarma», «Crear una alarma de viento» y «La alarma aparece, pero el correo no llega» se buscan en momentos distintos. Se enlazan donde el lector necesita pasar de una a otra.

## Redactar un procedimiento

Se realiza la tarea con la versión y los permisos del lector. Se toman de ModuLinkr los rótulos, valores iniciales, límites y resultados. Si la interfaz, el instalador y el manual se contradicen, se aclara la causa antes de dar instrucciones.

### Construir el ejemplo

Se elige un caso que permita reconocer el resultado. Para enseñar a crear una alarma de viento, se parte de una estación con lecturas en m/s. Se decide qué lectura activará la alarma y con cuál volverá a la normalidad. Así se sabe qué tendrá que comprobar el lector al final.

Se escriben los subtítulos siguiendo el recorrido. «Definir cuándo se activa», «Elegir a quién avisar» y «Comprobar el resultado» permiten localizar cada decisión. La estación, la unidad y la regla se mantienen durante todo el ejemplo.

### Escribir el título y la primera frase

El título de una tarea empieza con un verbo y nombra el resultado. «Guardar una consulta de datos históricos» sirve tanto en el índice como en un resultado de búsqueda. Un título de diagnóstico reproduce el mensaje o el problema que se reconoce en pantalla.

La primera frase aporta algo que el título aún no dice. Puede decir qué se conservará, cuándo conviene usar una opción o qué condición cambia el procedimiento. Si la primera instrucción basta, se empieza por ella.

> **Guardar una consulta de datos históricos**
>
> La vista guarda en este navegador las variables y el periodo que has seleccionado.

### Situar al lector

Se parte de lo que el lector puede reconocer en su equipo. En la [elección de la conexión de ThingsBoard](https://thingsboard.io/docs/cli/guides/connect-devices/) importa dónde envía los datos el dispositivo. Para instalar ModuLinkr en una Raspberry Pi importa si habrá un monitor disponible. De esa respuesta dependen la forma de crear la cuenta del sistema y el lugar donde leer el código del Gateway.

Antes del primer paso se indica qué equipo, versión, permiso, material o dato se necesita y dónde obtenerlo. Si hace falta un administrador, se precisa qué pedirle y en qué punto retomar la tarea.

Se elige la plataforma, el modelo o la aplicación antes del primer paso distinto. Cuando solo varía una acción, basta una frase como «En el móvil, abre **Datos** para elegir las medidas». Si cambian varias acciones, se da un subtítulo o una página a cada opción. Se vuelve al recorrido común en cuanto coinciden los pasos.

### Escribir las acciones

Se habla directamente al lector. En español se usan verbos como «abre», «elige», «escribe» y «comprueba». Para contar lo que ocurre después, se nombra el componente que actúa. «El instalador detecta la arquitectura del equipo» deja claro quién la determina.

Cada párrafo responde a una pregunta. Se empieza por la información que permite actuar y se explica el motivo justo cuando puede cambiar una decisión. En la guía de la Raspberry Pi Zero 2 W, una sola frase aclara quién necesita el accesorio y por qué.

> Si vas a conectar la radio y un teclado a la vez, utiliza un concentrador USB OTG.

Se usa un subtítulo por resultado intermedio. Al cambiar de pantalla, equipo o aplicación se nombra el nuevo lugar de trabajo. Cada paso contiene una acción y, si ayuda a continuar, su efecto inmediato. Los campos que se completan juntos se pueden agrupar bajo ese paso. Solo se numeran las acciones que requieren un orden. Cada secuencia empieza en uno y avanza sin saltos.

| Acción del lector | Información necesaria |
| --- | --- |
| Elegir un control | Su nombre exacto en **negrita**. Si solo tiene un icono, la acción y su nombre accesible. |
| Escribir un valor propio | Qué debe identificar. «En **Nombre de la regla**, escribe un nombre que puedas reconocer en el historial, como “Viento fuerte”». |
| Copiar un dato | Quién lo proporciona, dónde se encuentra y en qué campo se pega. Se distinguen los datos que tienen nombres parecidos. |
| Elegir entre opciones | Primero la condición, después la acción y su consecuencia. |
| Conservar un valor | Qué campo dejar como está y por qué ese valor sirve en este caso. |
| Esperar | Qué está haciendo el equipo, qué señal permite continuar y cuánto puede tardar si se conoce el plazo. |

### Decidir qué explicar en el paso

Si un término puede frenar al lector, se explica su función al usarlo por primera vez. Se mantiene el mismo nombre durante el recorrido. Los datos que se deben copiar y los mensajes que se deben reconocer se reproducen literalmente.

En la conexión de un asistente, quien va a consultar una temperatura necesita saber qué dirección copiar y dónde pegarla. Quien administra el Servidor necesita comprobar si el servicio está accesible. Quien programa el cliente necesita el nombre de la función. Cada dato va en la guía de la persona que lo va a utilizar.

### Explicar el resultado y los fallos

Antes de borrar, sustituir datos, cambiar permisos, detener lecturas, enviar información fuera de la instalación o incurrir en un coste, se explica a quién afecta, qué se debe conservar y cuándo detenerse. La advertencia queda visible junto a la acción.

Al final de cada etapa se indica dónde comprobar el cambio. Si intervienen dos equipos, se comprueba lo que recibe el segundo, como en la [actualización de firmware de Edge](https://thingsboard.io/docs/edge/pe/recipes/ota-firmware-update/). Al actualizar ModuLinkr, por ejemplo, se comprueba que el Servidor vuelve a recibir lecturas antes de actualizar el Gateway.

Se distingue entre guardar, enviar, recibir, aplicar y confirmar. Una orden sin confirmar puede haberse aplicado.

Cuando hay un obstáculo frecuente, se resuelve junto al paso. Si hay varias causas, se enlaza un diagnóstico por síntoma. Se empieza por la comprobación más sencilla y segura. Se indica cuándo evitar un reintento, cómo reconocer la recuperación y dónde consultar el diagnóstico si el problema persiste.

La explicación termina al resolver la pregunta. La continuación se elige según el resultado. Si ya hay lecturas, se puede enlazar «Consultar datos históricos». Si faltan, se enlaza el diagnóstico correspondiente.

## Modelos de redacción

Las muestras usan Vega Clara, la instalación ficticia de los manuales de ModuLinkr. Como en la [serie de primeros pasos de ThingsBoard](https://thingsboard.io/docs/pe/getting-started/2/), se conserva el equipo del ejemplo al pasar de configurarlo a consultar sus datos.

### Explicar un concepto

En [Alarmas y notificaciones](https://thingsboard.io/docs/pe/concepts/alarms-and-notifications/) se distingue la condición del aviso que recibe una persona. Conviene explicar la diferencia con un caso en el que importe.

> **¿Qué diferencia hay entre una alarma y un aviso?**
>
> La alarma indica que se cumple una condición. En Vega Clara, por ejemplo, se activa cuando el viento supera los 6 m/s. El aviso es el mensaje que informa de lo ocurrido. Si el envío de correo está desactivado, el Servidor sigue registrando la alarma.
>
> Si tienes permiso para gestionar reglas, abre la alarma en **Gestión de alarmas** y consulta **Envíos por destinatario**. Si solo puedes consultar las alarmas, pide a quien gestiona las reglas que compruebe el envío.

### Elegir cómo instalar

En las [opciones de instalación](https://thingsboard.io/docs/pe/installation/) se elige el entorno antes de leer comandos. Las guías de [Raspberry Pi](https://thingsboard.io/docs/pe/installation/rpi/), [Ubuntu](https://thingsboard.io/docs/pe/installation/ubuntu/) y [Docker](https://thingsboard.io/docs/pe/installation/docker/) concretan los requisitos del método elegido. El recorrido de una instalación nueva se separa de la actualización y de la restauración.

> **Elegir dónde instalar el Gateway**
>
> El Gateway se instala en el equipo al que vas a conectar la radio LoRa. Puedes abrir el visor desde otro ordenador de la misma red.
>
> - **Raspberry Pi.** Usa la imagen si vas a dedicar la placa al Gateway y puedes borrar la microSD.
> - **Linux.** Elige el paquete para una instalación nueva en un PC con Debian o Ubuntu que gestione los servicios con systemd.
> - **Docker Compose.** Elige esta opción si usas contenedores en Linux y puedes darles acceso al puerto USB de la radio.

En la guía publicada, cada opción enlaza con las instrucciones de su método. Para una decisión sobre el equipo se muestra el modelo concreto al que se aplica, como en la [guía de dispositivos USB de Microsoft Learn](https://learn.microsoft.com/es-es/azure/iot-edge/how-to-connect-usb-devices).

### Enseñar a configurar una regla

La [primera conexión de un dispositivo](https://thingsboard.io/docs/pe/getting-started/1/) indica qué ajuste conservar. El [tutorial de alarmas](https://thingsboard.io/docs/pe/getting-started/3/) usa un valor de prueba que supera el umbral. El [caso de refrigeración](https://thingsboard.io/docs/pe/recipes/create-clear-alarms/) comprueba también la recuperación. El ejemplo conserva esa secuencia.

> **Crear una alarma de viento**
>
> En este ejemplo, la alarma se activa cuando el viento supera los 6 m/s en la estación meteorológica de Vega Clara. Usa el umbral adecuado para tu instalación.
>
> Necesitas permiso para consultar las alarmas y gestionar sus reglas. Para guardar la regla necesitas al menos un destinatario con correo verificado.
>
> **Definir cuándo se activa**
>
> 1. En **Gestión de alarmas**, abre **Reglas**.
> 2. Pulsa **Crear regla**. Deja marcada la casilla **Activar regla** para que se aplique al guardarla.
> 3. En **Cuándo se activa**, elige **Lectura por encima del umbral**.
> 4. En **Nodo**, elige **Estación meteorológica**. Aparecerán las lecturas de ese nodo.
> 5. En **Lectura**, selecciona la velocidad del viento.
> 6. Comprueba que la unidad sea m/s y escribe `6` en **Umbral**.
>
> Deja vacío **Margen de recuperación** para que se use el mismo límite al volver a la normalidad. Conserva el valor `0` en **Duración mínima (s)** para que la regla se active con la primera lectura que supere el umbral.
>
> **Elegir a quién avisar**
>
> 1. En **Nombre de la regla**, escribe «Viento fuerte».
> 2. Elige a los destinatarios de los avisos.
> 3. Si quieres avisarles también cuando el viento vuelva a la normalidad, marca **Enviar correo al recuperarse**.
> 4. Pulsa **Guardar regla**.
>
> **Comprobar el resultado**
>
> Busca «Viento fuerte» en **Reglas**. Una lectura de 6 m/s exactos no activa la alarma. Con la siguiente lectura de 6,4 m/s, la verás en **Activas**. Cuando el viento baje a 6 m/s o menos, podrás consultar la recuperación en **Historial**.
>
> Si configuraste avisos por correo, pídele al destinatario que confirme la recepción. El servidor de correo puede aceptar un mensaje que aún no ha llegado al buzón.

### Conectar dos aplicaciones

La [guía de MCP de ThingsBoard](https://thingsboard.io/docs/pe/user-guide/mcp-server/) permite elegir el asistente y propone preguntas para probarlo. Su [guía de MQTT](https://thingsboard.io/docs/pe/user-guide/integrations/mqtt/) identifica quién envía el mensaje y quién lo recibe. Para describir una integración se sigue un dato de principio a fin. Si hay varias formas de conectarse, se empieza por la más directa.

> **Consultar la temperatura desde un asistente**
>
> Puedes pedir la última temperatura del Sector A sin dar al asistente permiso para modificar el dispositivo. Necesitas un asistente que admita servidores MCP remotos e inicio de sesión con tu cuenta de ModuLinkr. Si no puedes autorizar la conexión, pide al administrador que habilite la consulta de temperatura para tu cuenta.
>
> **Conectar el asistente**
>
> 1. En ModuLinkr, abre **Configuración**. En **Integraciones**, selecciona **MCP**.
> 2. Si ves **Activar MCP**, pulsa ese botón. Cuando aparezca **Activado**, copia la **URL del servidor MCP**. Es la dirección a la que se conectará el asistente.
> 3. En el asistente, añade un servidor MCP. Si ves **Comando para iniciar**, elige **HTTP con transmisión en tiempo real** en **Tipo**. Pega la dirección en el campo de la URL del servidor.
> 4. Inicia la conexión desde el asistente. Si se abre ModuLinkr, inicia sesión para autorizar la lectura.
>
> **Solo si el asistente pide un ID de cliente**
>
> El asistente debe proporcionarte una URL de retorno. Es la dirección a la que volverá el navegador al terminar la autorización. Si no la encuentras, consulta las instrucciones de registro del asistente antes de continuar.
>
> En ModuLinkr, abre **MCP** y pulsa **Añadir aplicación**. Escribe el nombre del asistente. En **URL de retorno**, pega la dirección que te ha dado, sin modificarla. Comprueba qué cuenta figura en **Cuenta de usuario**.
>
> **Autorizar la lectura**
>
> Comprueba la aplicación, la cuenta y la dirección de retorno. Si no reconoces el destino, cancela la solicitud.
>
> En **Lecturas**, busca el nodo **Sector A** y marca solo **Temperatura**. Deja sin marcar el histórico y las escrituras. Pulsa **Autorizar**.
>
> Si has añadido la aplicación a mano, copia el ID de cliente y los datos de conexión que pida el asistente. Vuelve al asistente e inicia la conexión con la misma cuenta.
>
> **Comprobar el acceso**
>
> Pregunta al asistente «¿Qué temperatura se registró por última vez en el Sector A y a qué hora?». Compara el valor, la unidad y la hora con la última lectura del nodo 3 en ModuLinkr.
>
> Si no obtienes la temperatura, abre **Accesos autorizados** en ModuLinkr y revisa la cuenta y la lectura. Comprueba también que el nodo tenga una medida reciente.

En una guía para un cliente concreto se nombra la aplicación y se comprueba dónde ofrece cada campo. Se documentan solo las opciones disponibles en ella. Los nombres de las funciones que ejecuta el asistente se reservan para la [referencia técnica de MCP](../../server/external-mcp.md).

### Resolver una tarea frecuente

La [exportación de datos](https://thingsboard.io/docs/pe/user-guide/csv-xls-data-export/) empieza por el archivo que recibe el lector. La [selección del periodo](https://thingsboard.io/docs/pe/user-guide/time-window/) explica qué cambia en los datos. En una consulta habitual se entra directamente en la operación.

> **Descargar las medidas de un periodo**
>
> Necesitas permiso para consultar y exportar las lecturas.
>
> 1. En **Datos históricos**, selecciona las medidas. En el móvil, abre **Datos** para elegirlas y pulsa **Listo**.
> 2. En **Elegir fechas y horas**, indica el principio y el fin del periodo.
> 3. Pulsa **Mostrar periodo**. Comprueba en el gráfico que aparecen las fechas que necesitas.
> 4. Pulsa **Descargar CSV**. Si también has seleccionado escrituras, el botón de las lecturas se llama **CSV de medidas**.
>
> Abre el archivo y comprueba que las fechas de las muestras corresponden al periodo elegido.

### Diagnosticar por el síntoma

El [diagnóstico de los paneles](https://thingsboard.io/docs/pe/user-guide/dashboards/#troubleshooting) distingue un gráfico vacío de uno que solo aparece vacío en ciertas fechas. Se cambia una condición cada vez para saber qué comprobación ha dado resultado.

> **El gráfico indica «No hay muestras en este periodo»**
>
> Mantén seleccionada la misma lectura. En **Elegir fechas y horas**, incluye la fecha de una muestra conocida y pulsa **Mostrar periodo**.
>
> Si aparece la muestra, revisa las fechas de la consulta original. Un intervalo sin muestras no equivale a una lectura de cero.
>
> Si el gráfico sigue vacío, abre el detalle del nodo y comprueba la fecha de **Última lectura**. Si esperabas una más reciente, revisa la conexión del Gateway con el Servidor.

### Documentar estados y límites

La [guía de actualizaciones](https://thingsboard.io/docs/pe/user-guide/ota-updates/) distingue qué equipo comunica cada estado. La [referencia de Modbus](https://thingsboard.io/docs/iot-gateway/config/modbus/) relaciona los campos con ejemplos y unidades. Para una consulta técnica se conserva el identificador que se recibe y se explica qué permite concluir.

**¿Qué significa el estado de una escritura por MQTT?**

| Valor de `state` | Qué se sabe |
| --- | --- |
| `queued` | El Gateway ha puesto la orden en cola. |
| `confirmed` | El dispositivo ha confirmado la escritura en el bus. |
| `verified` | Una lectura vinculada a la orden ha comprobado el valor. |

Compara el `request_id` del resultado con el de la orden. El acuse del servidor MQTT solo acredita la recepción del mensaje. Si desconoces el resultado, comprueba el estado físico del dispositivo antes de repetir la orden. Consulta los [demás estados de una escritura](../../server/external-mqtt.md#escritura-y-resultado).

## Organizar la ayuda por tareas

El [catálogo de IoT Hub](https://thingsboard.io/docs/iot-hub/user-guides/) presenta cada opción con una breve explicación de lo que permite hacer. En ModuLinkr, cada tarea que se busca por separado tiene entrada propia. Una acción que solo tiene sentido dentro de un procedimiento se conserva con sus pasos. La agrupación para imprimir puede ser distinta.

| Área | Qué debe poder hacer el lector |
| --- | --- |
| Primeros pasos | Distinguir el Gateway, el Servidor, los nodos y la radio. Saber qué necesita para empezar. |
| Instalación | Elegir un método. Instalar el Gateway y preparar el equipo del Servidor. |
| Puesta en marcha | Abrir el asistente, comprobar la conexión y la identidad, obtener el código, preparar la radio y configurar LoRa. Instalar o vincular el Servidor, verificar certificados, crear la cuenta, configurar la verificación en dos pasos y comprobar la primera lectura. |
| Dispositivos y comunicaciones | Incorporar nodos, configurar LoRa y NB-IoT, conectar dispositivos Modbus y distinguir las lecturas de las escrituras. |
| Operación y supervisión | Interpretar el resumen de red, la topología y el mapa. Consultar y exportar históricos, gestionar alarmas y notificaciones y usar Lirki. |
| Integraciones | Configurar y comprobar BACnet/IP, MQTT, PostgreSQL y MCP, incluidos los permisos y límites de cada servicio. |
| Administración y seguridad | Gestionar usuarios, permisos, certificados, preferencias y configuración del Gateway y del Servidor. |
| Mantenimiento y recuperación | Actualizar, crear copias, restaurar, consultar el diagnóstico y comprobar el resultado de una operación. |
| Solución de problemas | Reconocer el síntoma, localizar el equipo afectado y recuperar el servicio sin agravar el incidente. |
| Referencia técnica | Consultar términos, requisitos, límites y especificaciones. Abrir la referencia vigente de cada protocolo. |

En el visor, **Ayuda** abre el índice con el buscador. El asistente de puesta en marcha puede enlazar a un paso concreto.

En la Wiki, la portada enlaza el índice de cada idioma. En español se titula «Índice». En las demás lenguas se usa el rótulo breve equivalente. La barra lateral permite volver al índice, abrir las tareas frecuentes y cambiar de área. Así se evita repetir la navegación completa en cada artículo.

Los títulos, el índice, el menú lateral y los enlaces se leen sin números de capítulo. Se enlaza «Comprobar el certificado del Gateway» en el punto en que se necesita.

Los identificadores internos permanecen estables, independientes del orden y del idioma. Al reorganizar se comprueba dónde quedan las tareas, variantes, diagnósticos y vías de recuperación. Si cambia un título, se revisan los enlaces entrantes y se conservan los destinos anteriores siempre que sea posible.

## Dar formato en GitHub Wiki

Se usa Markdown con los elementos HTML que admite GitHub. El título aparece una sola vez. Si GitHub lo presenta a partir del nombre de la página, el contenido comienza con el selector de idioma. La portada identifica la edición. Los artículos solo indican la versión si determina la descarga, la compatibilidad o los pasos. Los manuales empaquetados conservan su edición.

Debajo del título, el selector muestra el idioma actual. Al abrirlo se ofrecen Español, English, Català, Valencià, Euskara, Galego y Aranés. Se distingue el actual con texto y se enlazan los otros seis con el mismo tema, método y versión. Desde la portada se accede directamente a cada idioma. Se comprueba la navegación por teclado y en pantallas estrechas.

Se mantiene una jerarquía continua de títulos. Cada párrafo, lista, tabla o aviso lleva su propio espacio. Se usan viñetas para alternativas sin orden y tablas breves para comparar. Si una celda necesita varios pasos, se da un subtítulo a esa opción.

Las [secciones desplegables](https://docs.github.com/es/get-started/writing-on-github/working-with-advanced-formatting/organizing-information-with-collapsed-sections) sirven para explicaciones complementarias e índices extensos. Los requisitos, riesgos y resultados quedan visibles. Para los avisos se usa una cita con un rótulo explícito. Los enlaces describen el destino.

Antes de un comando se indica en qué equipo y carpeta se ejecuta y para qué sirve. Se identifica el lenguaje del bloque. Se entrega una orden lista para copiar, sin el indicador de la terminal ni valores que haya que adivinar. La salida esperada y la indicación de cuándo detenerse van fuera del bloque.

Las capturas, figuras, animaciones breves y diagramas Mermaid llevan una explicación equivalente accesible en la ayuda local y el PDF.

La [barra lateral y el pie de la Wiki](https://docs.github.com/es/communities/documenting-your-project-with-wikis/creating-a-footer-or-sidebar-for-your-wiki) orientan al lector. Los enlaces anterior y siguiente dependen de la tarea y se colocan al final del artículo. La página funciona con el aspecto nativo de GitHub, sin scripts, hojas de estilo propias ni controles simulados.

### Muestra de formato para Raspberry Pi

La muestra ilustra el comienzo de la guía para una Raspberry Pi Zero 2 W. En el [original de instalación](../help/installation/es.md#descargar-la-imagen) se reúnen los enlaces a los archivos de la edición correspondiente. En la Wiki, el título lo proporciona la página y el selector enlaza las traducciones. Los enlaces a las descargas se colocan junto al nombre de cada archivo.

---

#### Instalar ModuLinkr en Raspberry Pi

<details>
<summary>Idioma · Español</summary>

Español (actual) · English · Català · Valencià · Euskara · Galego · Aranés

</details>

La imagen de ModuLinkr incluye el sistema operativo y el Gateway. Grábala en una microSD desde otro ordenador. Al arrancar la Raspberry Pi podrás abrir el asistente de puesta en marcha.

##### Antes de comenzar

Prepara una microSD, un lector y una fuente de alimentación adecuada para la Raspberry Pi. Si utilizas una Zero 2 W, comprueba también las conexiones.

| Conexión | Qué necesitas |
| --- | --- |
| Red | Wi-Fi de 2,4 GHz o Ethernet con un adaptador compatible. |
| Radio LoRa | Heltec WiFi LoRa 32 V3, antena, cable USB de datos y adaptador USB OTG. Si también conectas un adaptador Ethernet, utiliza un concentrador OTG. |
| Consola | Monitor con cable o adaptador de mini HDMI a HDMI para consultar el código o la huella del certificado. Si vas a crear la cuenta del sistema al arrancar, necesitarás también un teclado. |

Para instalar sin monitor, configura la cuenta de Raspberry Pi OS en Imager antes de grabar la tarjeta. Necesitarás una referencia fiable para comprobar la huella del certificado y la pantalla de la radio LoRa para leer el código.

##### Descargar la imagen

Descarga la imagen `modulinkr-gateway.img.xz`, la lista de huellas `SHA256SUMS` y su firma `SHA256SUMS.sig` de la misma versión. Si vas a utilizar el catálogo de Raspberry Pi Imager, descarga también `imager.json`.

Verifica la firma de la lista con la clave pública de catálogo que hayas comprobado por un medio independiente. Después compara la huella SHA-256 de cada archivo con su entrada en la lista. Si falla alguna comprobación, detén la instalación.

##### Preparar la tarjeta microSD

> **Importante**
>
> Al grabar la imagen se borra todo el contenido de la microSD seleccionada. Guarda los archivos que quieras conservar.

1. Abre Raspberry Pi Imager en el ordenador que tiene el lector de tarjetas.
2. Selecciona Raspberry Pi Zero 2 W.
3. Elige la imagen verificada.
4. Comprueba el nombre y la capacidad de la microSD antes de confirmar el destino.

---

En el artículo completo se coloca la captura de Imager junto a la selección correspondiente. Se continúa con la preparación de la red, la grabación, la verificación, el montaje y el arranque. El pie incluye enlaces a las tareas anterior y siguiente. Se comprueban el selector, los comandos y la navegación en la edición generada.

### Muestra de redacción para obtener el código

Se usa «radio LoRa» para nombrar el equipo. Se reserva la marca para identificar el modelo al elegir la placa o confirmar la instalación del firmware. Se distingue qué dato muestra cada pantalla.

> **Obtener el código de configuración en Raspberry Pi**
>
> El Gateway genera un código de ocho dígitos en el primer arranque. Tienes 15 minutos para utilizarlo. Deja de ser válido al usarlo o tras seis intentos fallidos.
>
> **Antes de continuar**
>
> Compara la huella del certificado del Gateway con la que aparece en la consola HDMI o con una referencia independiente y fiable de ese equipo. La pantalla de la radio LoRa no muestra la huella. Si no puedes comprobar la identidad del Gateway, detente antes de preparar la radio o introducir el código.
>
> **Desbloquear el Gateway**
>
> 1. Busca el código en la pantalla de la radio LoRa o en la consola de la Raspberry Pi.
> 2. Si la radio no muestra el código y necesitas leerlo allí, pulsa **Preparar la radio LoRa**. Si el asistente propone sustituir el firmware, comprueba el modelo y el puerto USB antes de autorizarlo. Si tienes dudas, detente.
> 3. Introduce los ocho dígitos en **Código de configuración**.
> 4. Pulsa **Desbloquear Gateway**. Si el código es válido, el asistente continúa con la preparación de la radio LoRa.

## Conectar la web con la instalación

La web ofrece una sola acción por método. «Instalar en Raspberry Pi», «Instalar en Linux» e «Instalar con Docker Compose» abren la tarea correspondiente en el idioma del visitante. Cada guía contiene las descargas necesarias y la forma de comprobarlas. Se evita obligar a buscar un archivo en la lista general de una versión.

| Método | Recorrido que se debe documentar y comprobar |
| --- | --- |
| Raspberry Pi | Imagen y catálogo de Imager, verificación, preparación de la microSD, conexión de la antena y la radio, arranque y acceso a la consola. |
| Linux nativo | Requisitos del equipo, descarga del instalador, detección de arquitectura, verificación de la firma de la lista y de la huella del paquete `.deb`, instalación con APT y consulta de la dirección, la huella y el código. |
| Docker Compose | Arquitectura, descarga y verificación del paquete, carga de imágenes, permisos y puerto USB, configuración, arranque, servicio de actualizaciones y consulta de la dirección, la huella y el código. |

En Linux, cuando la edición ofrece `install.sh`, se presenta primero el instalador de GitHub Releases. Se explica que instala la última versión disponible para Linux. Para instalar la versión que se describe en la guía se ofrece aparte la instalación manual.

Los comandos de Linux y Compose se agrupan en operaciones breves y comprobables. Se aprovecha la detección disponible y se explica cómo decidir si aparecen varios dispositivos. No se ejecutan como administrador descargas sin verificar. Una simplificación del instalador solo aparece en las instrucciones de las versiones que la incluyen.

Los tres métodos llevan al mismo asistente. Se explica cómo comprobar la identidad del Gateway, preparar la radio LoRa, configurar la red e instalar o vincular el Servidor. El firmware de la radio está incluido en el Gateway. Se distinguen el código de configuración, la verificación en dos pasos y las credenciales de acceso. El recorrido termina con una lectura comprobada en el sistema.

La fuente de las descargas es la publicación firmada de GitHub Releases. Se vinculan imagen, catálogo, paquetes, lista de huellas y firma de una misma versión.

Al publicar una versión se actualizan los destinos que correspondan a la edición vigente. Una edición anterior conserva sus instrucciones y archivos. Se comprueban las tres rutas en los siete idiomas, incluida la disponibilidad real. No se anuncian paquetes inexistentes ni se mantienen avisos de indisponibilidad cuando ya se han publicado.

## Escribir en cada idioma

Se escribe cada versión a partir de la tarea, incluido el original en español. Se usan los términos que emplearía un profesional de esa lengua. Los controles se nombran tal como aparecen en el producto de ese idioma.

Se adaptan el registro, la sintaxis, la puntuación y la forma de expresar las unidades. En una explicación en español se puede escribir «6,4 m/s». Si el ejemplo muestra un valor de un mensaje JSON, se conserva `6.4`. También se conservan los comandos, las claves de configuración y los diagnósticos literales.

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

La imagen se elige al escribir el paso. Se coloca junto a la acción si ayuda a encontrar un control, distinguir dos conectores o reconocer el resultado. El pie explica qué mirar. En un gráfico, «La última lectura de viento es de 6,4 m/s» ayuda a comparar el valor con el umbral. El texto alternativo comunica la información visual necesaria para seguir el procedimiento.

Las capturas se obtienen de la aplicación real en un entorno local aislado con los datos ficticios de Vega Clara. Se comprueba que las cuentas, los nombres, los identificadores, las lecturas y los avisos pertenecen a ese ejemplo. Quedan excluidos los datos y las capturas del banco, incluso retocados. Se revisan también los metadatos.

Se conserva cada imagen que siga correspondiendo a la interfaz, al idioma y al paso. Para las vistas adaptables se comprueban escritorio y móvil. La captura de una herramienta de escritorio se obtiene en su entorno real. El paso debe entenderse aunque la imagen no se cargue. Solo se incorporan a la distribución los recursos utilizados.

## Comprobar si se entiende

Se lee el artículo desde el enlace que encontraría quien busca ayuda. El título y el comienzo deben permitir reconocer el caso y la primera acción. Los subtítulos deben explicar el recorrido incluso cuando se lee solo la parte que interesa.

Se sigue el ejemplo con la información que se ha dado hasta ese punto. Si para continuar hace falta adivinar un valor, conocer una pantalla que aún no se ha presentado o consultar una referencia de programación, falta una explicación en ese paso. En una integración se comprueba también el resultado desde la otra aplicación.

La última comprobación depende de la pregunta. Quien consulta un concepto debe poder reconocerlo en su instalación. Quien sigue un procedimiento debe saber si ha terminado. Quien investiga un fallo debe poder decidir qué comprobar o a quién pedir ayuda sin agravar el problema.

## Aceptar una edición

La Wiki publica al guardar. El flujo de sincronización prepara una propuesta para los cambios de texto admisibles. Se revisan las traducciones, las figuras y los temas vinculados antes de integrar la [edición de distribución](../help/README.md). Si cambian la estructura o los recursos, se sigue la [revisión de la Wiki](../../tools/wiki/README.md) y se comprueba que se conservan las ediciones pendientes.

La comprobación automática cubre lo que puede medirse. Se cotejan temas e idiomas, enlaces, recursos, destinos de instalación, versión y reconstrucción del contenido. Una pérdida de texto, una dirección incorrecta o una base divergente impiden aceptar el cambio. La revisión editorial incluye los avisos en su contexto y la respuesta cuando algo falla.

Antes de integrar se deja constancia de la versión, las tareas y los idiomas revisados, el resultado y los límites de la comprobación. Se distinguen la inspección de la interfaz, la prueba en un entorno aislado y el ensayo en un equipo físico.

Se verifican la apertura de Ayuda, la búsqueda, los enlaces directos y la vuelta al índice. Se comprueban también la consulta por Lirki y los PDF afectados, incluidos los enlaces y los comandos impresos. La ayuda permanece disponible sin conexión.

Tras la integración se generan los PDF y la edición que incorporará la siguiente distribución. Los equipos en uso conservan la ayuda de su versión hasta que se actualicen.
