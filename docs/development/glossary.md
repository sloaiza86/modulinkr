# Glosario y criterios de localización

Se elige la palabra por lo que identifica en ese momento. Un campo pide un dato, un botón describe una acción y un estado dice hasta dónde ha llegado la operación. Una misma palabra del código puede necesitar expresiones distintas en esos tres contextos.

## Idiomas de los originales y del portal

La ayuda y los artículos técnicos se escriben en las siete lenguas. El identificador de origen selecciona el archivo. El de la dirección pública permite cambiar de idioma conservando el tema y el apartado.

| Idioma | Original | Dirección | Cómo resolver una duda |
| --- | --- | --- | --- |
| Español | `es` | `es` | Usar el término profesional habitual en España. Distinguir el nombre del equipo de la función que desempeña. |
| English | `en` | `en` | Elegir el verbo propio de la operación. Distinguir una acción, como *read*, del dato obtenido, *reading*. |
| Català | `ca` | `ca` | Contrastar el término sectorial y los usos informáticos en catalán. Mantener el tratamiento elegido durante el procedimiento. |
| Valencià | `ca-valencia` | `val` | Comprobar la forma verbal, los acentos y el vocabulario en fuentes valencianas y en la pantalla en valenciano. |
| Euskara | `eu` | `eu` | Redactar la frase completa en euskera. Comprobar el caso, el artículo y la concordancia del verbo con sus argumentos. |
| Galego | `gl` | `gl` | Contrastar el léxico técnico en gallego y revisar las contracciones y el uso de los pronombres en la instrucción. |
| Aranés | `oc-aranes` | `oc` | Confirmar que la fuente esté escrita en aranés. Comprobar artículos, contracciones, formas verbales y grafía de los términos técnicos. |

La referencia que se genera desde el código tiene una sola descripción en español. Las claves, campos, rutas, comandos, valores enumerados, registros de ejecución y diagnósticos literales conservan la forma que exige su origen. El nombre propio «Planta Norte» se mantiene en todos los ejemplos y capturas que identifiquen la instalación ficticia.

## Equipos y datos

El Gateway de ModuLinkr es el equipo que comunica la red de nodos con el Servidor. En una configuración IP, la puerta de enlace predeterminada es un parámetro de encaminamiento. Se comprueba a cuál de los dos conceptos se refiere el texto.

Un nodo puede recoger lecturas de varios dispositivos. Al identificar una lectura se conserva el nodo, el dispositivo y la magnitud cuando hagan falta para distinguirla. Una escritura solicita un cambio. Un valor solicitado y otro leído después de la orden tienen distinto origen.

Las tablas recogen formas visibles del producto para contextos concretos. Al citar un control se conserva su rótulo completo en la pantalla correspondiente. En prosa se adapta la forma a la frase.

| Idioma | Servidor | Nodo | Lecturas | Escrituras | Sin datos |
| --- | --- | --- | --- | --- | --- |
| Español | Servidor | Nodo | Lecturas | Escrituras | Sin datos |
| English | Server | Node | Readings | Writes | No data |
| Català | Servidor | Node | Lectures | Escriptures | Sense dades |
| Valencià | Servidor | Node | Lectures | Escriptures | Sense dades |
| Euskara | Zerbitzaria | Nodoa | Irakurketak | Idazketak | Daturik ez |
| Galego | Servidor | Nodo | Lecturas | Escrituras | Sen datos |
| Aranés | Servidor | Nòd | Lectures | Escritures | Sense donades |

La radio LoRa es el equipo. La red LoRa identifica el conjunto al que se conecta. Se reserva la marca y el modelo para los casos en que haya que identificar el hardware. El nombre de una banda solo se indica si afecta al ejemplo, la elección o la compatibilidad.

| Idioma | Preparación del equipo | Red |
| --- | --- | --- |
| Español | Preparar la radio LoRa | Red LoRa |
| English | Prepare the LoRa radio | LoRa network |
| Català | Prepara la ràdio LoRa | Xarxa LoRa |
| Valencià | Prepara la ràdio LoRa | Xarxa LoRa |
| Euskara | Prestatu LoRa irratia | LoRa sarea |
| Galego | Preparar a radio LoRa | Rede LoRa |
| Aranés | Premanir era ràdio LoRa | Hilat LoRa |

## Acceso e identidad

Una contraseña permite iniciar sesión con una cuenta. El código de configuración permite desbloquear el Gateway. El código de verificación corresponde al segundo factor. La huella del certificado se compara con una referencia fiable para comprobar la identidad del equipo. No sirve como credencial.

| Idioma | Contraseña | Código de configuración | Desbloqueo | Segundo factor |
| --- | --- | --- | --- | --- |
| Español | Contraseña | Código de configuración | Desbloquear Gateway | Verificar código |
| English | Password | Setup code | Unlock Gateway | Verify code |
| Català | Contrasenya | Codi de configuració | Desbloqueja el Gateway | Verifica el codi |
| Valencià | Contrasenya | Codi de configuració | Desbloqueja el Gateway | Verifica el codi |
| Euskara | Pasahitza | Konfigurazio-kodea | Desblokeatu Gatewaya | Egiaztatu kodea |
| Galego | Contrasinal | Código de configuración | Desbloquear o Gateway | Verificar o código |
| Aranés | Contrasenha | Còdi de configuracion | Desblocar eth Gateway | Verificar eth còdi |

## Alcance de una confirmación

Se nombra el componente que acredita cada resultado. Si el visor guarda los cambios, todavía puede faltar el envío. El acuse de recepción permite identificar quién recibió la orden. Afirmar que el dispositivo aplicó el cambio exige una confirmación de ese alcance. Si se compara el resultado con una lectura posterior, se identifica qué se leyó y cuándo. Una respuesta ausente deja el resultado sin confirmar.

| Idioma | Guardar cambios | Comprobar estado | Reanudar instalación |
| --- | --- | --- | --- |
| Español | Guardar cambios | Comprobar estado | Reanudar instalación |
| English | Save changes | Check status | Resume installation |
| Català | Desa els canvis | Comprova l’estat | Reprèn la instal·lació |
| Valencià | Guarda els canvis | Comprova l’estat | Reprén la instal·lació |
| Euskara | Aldaketak gorde | Egiaztatu egoera | Berrekin instalazioari |
| Galego | Gardar cambios | Comprobar o estado | Retomar a instalación |
| Aranés | Sauva es cambis | Verificar er estat | Repréner era installacion |

«Comprobar estado» consulta qué ocurrió. «Reanudar instalación» solicita que continúe el proceso. En catalán y valenciano coinciden los rótulos de la consulta y difieren los de la reanudación. Se cotejan ambos por separado.

## Cifras y tiempo

Se conserva la magnitud, la precisión relevante y la unidad. En español se escribe «24,5 °C» y en inglés «24.5 °C». El número JSON es `24.5` en los siete idiomas. En un valor que deba introducirse se comprueba qué separador acepta el campo. En fechas y horas se indica la zona cuando pueda cambiar la interpretación. Se distingue la hora de captura de la de recepción y de la hora de consulta.

Una lectura de cero tiene valor. La ausencia de muestras, un intento fallido y una muestra válida pero antigua requieren explicaciones diferentes. Se evita deducir la salud de un nodo o imponer un umbral de antigüedad a partir de un ejemplo.

## Revisar y ampliar el glosario

Se verifica primero el hecho en español. Cada versión se redacta desde la misma operación o especificación y el mismo ejemplo. Se lee por separado en su contexto. Después se contrastan las siete versiones para detectar diferencias de sujeto, negación, permisos, límites, riesgos, valores, fechas y resultado. Se incluyen títulos, pies, texto alternativo y nombres accesibles.

Para un término nuevo se anota qué significa, qué lo distingue del término más próximo y en qué contexto se utiliza. Se consulta el producto en esa lengua para los rótulos, la documentación del fabricante para el equipo y una fuente terminológica de la variedad para los conceptos especializados. Se comprueba el idioma del texto, además del selector de la página.

La revisión registra aparte la fuente concreta, la expresión encontrada, el uso que respalda y las dudas pendientes. Se distingue el cotejo documental de la revisión por hablantes. Si falta una traducción se señala como pendiente. Al cambiar una denominación se revisan las dos clases de artículos y sus recursos sin traducir los identificadores del contrato.
