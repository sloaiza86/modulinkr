# Redacción de la ayuda

Una persona que llega desde el buscador debe reconocer su situación, decidir qué hacer y saber si lo ha conseguido. La pregunta que trae consigo determina dónde empieza y dónde termina la explicación.

## Observar antes de escribir

Se reproduce la situación en una instalación aislada con datos ficticios. Se conserva el nombre «Planta Norte» en todos los idiomas. Se utiliza una cuenta con los permisos del lector. Si una opción solo existe para el administrador, se comprueba qué ve quien carece de ese permiso y qué debe pedirle al administrador.

Se parte de las herramientas que tiene delante la persona. Se observa qué sabe al empezar, qué dato le falta al cambiar de equipo, cuándo duda entre dos opciones y qué señal le permite continuar. Se prueba también qué sucede si falta un requisito o se interrumpe la operación. Se anota por separado lo observado y lo que aún necesita confirmación técnica.

En un entorno de redacción aislado se trabaja con esta guía, el [glosario](glossary.md), las herramientas de uso y los datos técnicos contrastados para la tarea. Se solicita al responsable técnico cualquier requisito, límite o efecto que la aplicación no permita conocer. Si el resultado contradice las instrucciones recibidas, se conserva la observación y se aclara la discrepancia antes de redactar ese paso.

### Cuando interviene un instalador

La fuente incluye la descarga oficial y el programa que la utiliza. Con una imagen para Raspberry Pi se comprueba lo que ocurre en Imager, en la microSD y al arrancar la placa. En Linux se contrasta el instalador con el paquete de la arquitectura elegida y la salida de la terminal. Con Docker Compose cuentan también los archivos incluidos, los permisos del anfitrión y el acceso al dispositivo USB. Solo se ofrecen las opciones que admite el instalador distribuido.

La comprobación de cada método abarca desde la descarga hasta el primer inicio de sesión en el visor con la cuenta creada en el asistente gráfico. Se comprueba cada variante en el punto donde cambia la decisión. Si varias modalidades coinciden a partir de una pantalla, se enlaza la explicación común al llegar a ella. Una restauración parte de datos existentes y requiere sus propias comprobaciones.

Las descargas se sitúan donde se necesitan. Se comprueba que archivo, lista de huellas y firma correspondan a la misma edición y que se disponga de una referencia fiable para verificar la clave. La verificación precede al uso del archivo. Se explica cuándo detenerse. Una firma incorrecta, una huella distinta o un destino de escritura dudoso impiden continuar.

## Elegir cuánto explicar

Se describe en una frase la situación inicial y en otra el resultado que se podrá reconocer. Si surgen dos objetivos que se pueden buscar por separado, se enlazan sus explicaciones en el punto donde el lector pasa de uno a otro. Si una acción solo tiene sentido dentro de la tarea, se conserva junto a ella. La cantidad de pantallas no determina la cantidad de artículos.

| Pregunta que se intenta resolver | Cómo orientar la respuesta |
| --- | --- |
| ¿Qué significa? | Responder en la primera frase. Mostrar qué decisión cambia al entender ese término. |
| ¿Qué opción me conviene? | Describir primero la situación que distingue cada opción. Enlazar la explicación que permite seguirla. |
| ¿Cómo lo hago? | Partir del equipo o la pantalla disponible. Indicar la acción que acerca al resultado y cómo comprobar su efecto. |
| ¿Por qué ocurre esto? | Partir del síntoma. Cambiar una sola condición cada vez y explicar cómo interpretar cada resultado. |

El funcionamiento interno se explica en la documentación técnica. Si el lector debe saber dónde encontrar un dato para continuar, la respuesta queda junto al campo. Un enlace a una especificación resulta insuficiente para esa decisión.

## Escribir desde el punto de vista del lector

El título permite reconocer la pregunta sin abrir el artículo. Para una tarea se usa un verbo y un resultado concreto. Para un problema se reproduce el síntoma o el mensaje visible. Se evitan los números de capítulo y las fechas de implementación. Solo se indica una versión cuando cambia la descarga, la compatibilidad o la forma de realizar la tarea. La primera frase aporta una condición, una consecuencia o una respuesta. Si basta la primera instrucción, se empieza por ella.

Se escribe en segunda persona, con verbos directos. Al cambiar de equipo o aplicación se nombra el nuevo lugar de trabajo. Se explica una idea por párrafo. Los subtítulos permiten localizar decisiones o resultados intermedios sin releer el procedimiento completo.

### Acciones y decisiones

Se numera únicamente una secuencia cuyo orden importe. Cada paso contiene una acción. Se reproduce en **negrita** el rótulo exacto del control en el idioma de la pantalla. Si solo se ve un icono, se indica la acción y su nombre accesible. Los campos que se completan juntos pueden explicarse bajo la misma instrucción.

Antes de pedir un dato se explica quién lo proporciona, dónde se encuentra y en qué campo se utiliza. Si lo elige el lector, se da un ejemplo realista. Si conviene conservar el valor inicial, se indica en qué caso sirve. Se mantienen los mismos nombres, equipos, unidades y valores a lo largo del ejemplo.

La condición precede a la acción. Para dos recorridos breves bastan frases condicionales. Una tabla sirve cuando se pueden comparar las opciones con los mismos criterios. Si cada opción requiere varios pasos, se separan con subtítulos. Se vuelve al recorrido común cuando coincide el resultado.

Antes de un comando se indica en qué equipo y carpeta se ejecuta y qué va a hacer. Se identifica el lenguaje del bloque. El comando se entrega completo, sin el indicador de la terminal ni valores que haya que adivinar. La salida que se debe reconocer y la condición para detenerse se escriben fuera del bloque.

### Riesgo, espera y comprobación

Antes de sustituir datos, modificar permisos, detener lecturas, enviar información fuera de la instalación o generar un coste, se precisa qué puede ocurrir, a quién afecta y qué hay que conservar. El aviso permanece visible antes de actuar, aunque haya detalles complementarios plegados.

Cuando haya que esperar, se indica qué equipo está trabajando y qué señal permite continuar. Solo se da un plazo si está comprobado. Guardar, enviar, recibir, aplicar y confirmar son hechos distintos. Si intervienen dos equipos, se observa el resultado en el destino. La falta de confirmación deja abierta la posibilidad de que la operación ya se haya aplicado.

Ante un fallo se empieza por la comprobación más segura que permita distinguir dos causas. Se advierte si repetir la acción puede duplicar una orden. Se explica cómo reconocer la recuperación y qué información conservar si hace falta ayuda. La explicación termina al resolver la pregunta. Se enlaza otra tarea solo si el resultado lleva a ella.

## Muestra de redacción

En este caso ficticio de Planta Norte, el navegador pierde el contacto con el Gateway mientras se instala el Servidor. El mensaje permite reconocer el problema, pero todavía se desconoce el resultado en el otro equipo.

> Si el asistente indica **No se pudo confirmar el estado de la instalación**, conserva la sesión en la que empezaste. La instalación puede seguir en curso en el Servidor. Evita iniciar otra mientras desconozcas el resultado de la primera.
>
> Cuando recuperes la conexión con el Gateway, pulsa **Comprobar estado**. Si el aviso indica que se perdió la conexión con el Servidor, pulsa de nuevo **Comprobar estado** para consultarlo en ese equipo.
>
> Si la instalación sigue en curso, espera antes de repetir la consulta. Pulsa **Reanudar instalación** solo cuando aparezca **La instalación puede continuar**.
>
> Si sigues sin saber qué ocurrió, abre **Ver detalles**. Si aparece **Última etapa confirmada**, anota cuál es antes de pedir ayuda.

La decisión depende de lo que se ve tras consultar el estado. Explicar por qué el navegador perdió la conexión requeriría otra evidencia. Tampoco se puede deducir de la última etapa confirmada dónde se detuvo el proceso.

## Usar una imagen cuando aclare una decisión

Se identifica el detalle que cuesta reconocer y se obtiene una captura nueva de la aplicación aislada en el idioma del artículo. Se comprueban escritorio y móvil cuando cambia la disposición. Las herramientas de escritorio se capturan en su entorno real. Se revisan los nombres, datos y metadatos. Se excluyen capturas de instalaciones reales, incluso retocadas.

La imagen se coloca junto a la acción. El pie dirige la atención al detalle relevante y el texto alternativo comunica la información visual necesaria. La instrucción debe poder seguirse sin imagen, sin distinguir colores y sin ampliar el dibujo. Una ilustración de montaje sin texto puede compartirse si se ha comprobado el modelo, la orientación y la conexión. Para diagramas se siguen los criterios de la [guía de diagramas](diagrams.md).

## Entregar un original reutilizable

Se redacta en Markdown con un solo título de primer nivel. Los de segundo y tercer nivel forman el índice del artículo. En `docs/help/` se mantiene un original por tarea e idioma. Para un tema nuevo se usa `docs/help/{id}/{locale}.md`. Los recursos propios se guardan junto al tema, con nombres descriptivos en inglés y en minúsculas, separados por guiones. Una captura localizada se distingue por el idioma. Se enlazan los archivos e imágenes con rutas relativas al Markdown.

En `docs/navigation.json` se registra el tema en `help`. La sección y el `id` en inglés forman la clave del tema. Se mantienen al traducir, mover o cambiar el título. El grupo lleva sus nombres en `labels`. Se indica el patrón de rutas en `source` o las rutas por idioma en `sources`. Para enlazar un apartado se escribe, por ejemplo, `<!-- anchor:check-device -->` en una línea propia justo antes del subtítulo. Las siete versiones comparten el identificador y el fragmento `#check-device`. El portal resuelve la dirección `/docs/{lang}/help/{id}/` según las [correspondencias de idioma](glossary.md).

Los enlaces describen el destino. En el asistente de instalación, la consulta del paso conserva los datos y la posición del usuario. En el visor solo se enlaza una pantalla concreta cuando se conoce el destino. Si hay que elegir un equipo, se indica cómo identificarlo. El artículo sigue siendo legible sin red ni componentes externos.

En un entorno aislado se entrega la misma estructura de originales y recursos, con sus destinos e identificadores, para que se incorpore al repositorio. Se mantienen fuera del contenido publicable las notas de las pruebas, las dudas y los pasos pendientes.

## Revisar como si se llegara por primera vez

Se abre el artículo desde una búsqueda y se sigue con la cuenta prevista, utilizando solo la información disponible hasta cada paso. Si hay que adivinar un valor, un permiso o la forma de continuar, se corrige la explicación. Se comprueba el resultado y se ensaya la recuperación aplicable. Se distingue una observación en pantalla de una simulación y de una prueba física.

Se comprueba primero el español. Se redacta y prueba cada una de las otras seis versiones desde el mismo recorrido, conforme al [glosario](glossary.md). Ante un cambio se revisan también los enlaces entrantes y las variantes afectadas. Se comprueba que el mismo tema se encuentre en el portal, en la ayuda sin conexión del visor y en las consultas de Lirki. Cuando interviene el asistente de instalación, se abre la ayuda desde el paso correspondiente. Se revisan la búsqueda, el cambio de idioma, el regreso al índice y la lectura en pantalla estrecha. Si cambia un destino de instalación, se prueba el acceso directo desde la web en cada idioma. Solo se genera un PDF si se solicita. En ese caso se comprueban enlaces, figuras y comandos impresos.

La entrega identifica la revisión probada y lo que falta por verificar. Los originales revisados alimentan la distribución y el portal de esa edición. La publicación del portal se vincula al éxito de la publicación de la versión. Los equipos conservan la ayuda instalada hasta que se actualizan.
