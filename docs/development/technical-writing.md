# Redacción de la documentación técnica

Una explicación técnica permite anticipar el resultado de una operación y contrastarlo con el sistema. Antes de redactar se identifica quién necesita la respuesta, qué decisión depende de ella y qué observación permitiría refutarla.

## Delimitar la afirmación

Se elige una situación que distinga dos resultados posibles. Si el Servidor recibe una consulta y devuelve un valor nulo, ¿faltaban muestras o falló la última lectura? La distinción determina qué parte del contrato se debe explicar y qué datos hacen falta para probarla.

Se identifica el productor, el consumidor y el límite entre ambos. Se sigue el dato desde su origen hasta el lugar donde se interpreta. Se cotejan la declaración, la implementación que escribe o valida, el código que consume y una prueba representativa. Un tipo admitido por el receptor puede abarcar más valores que los que genera el emisor.

Se describe el comportamiento en presente. Las fechas y versiones se reservan para especificaciones, requisitos, restricciones de compatibilidad y ejemplos que las necesiten. Las razones de una decisión de arquitectura se conservan en su [ADR](../adr/README.md). La evolución del producto corresponde al [historial de cambios](../../CHANGELOG.md). Las notas de trabajo y los resultados de la revisión se mantienen fuera del artículo.

## Localizar el original

| Qué se quiere explicar | Dónde se mantiene |
| --- | --- |
| Responsabilidades y límites entre componentes | [Arquitectura del sistema](../../ARCHITECTURE.md) y [descripciones de arquitectura](../architecture/README.md). |
| Intercambio entre equipos, tramas, unidades y reglas de interpretación | [Especificación del protocolo](../../shared/protocol/README.md). |
| Funciones, tipos, operaciones HTTP y errores | Declaración y documentación junto al código. La [referencia generada](../api/README.md) selecciona y reúne esos contratos. |
| Condición que cambia una decisión de uso | En el original técnico se define la condición. La [ayuda](help-writing.md) explica cómo reconocerla y actuar. |

Se enlaza la definición en el punto donde hace falta. Un ejemplo puede aplicar una fórmula con datos concretos sin reproducir toda la tabla de campos. Si hay dos definiciones incompatibles, se aísla un caso en que produzcan resultados distintos, se prueba y se resuelve la discrepancia con el responsable del contrato. No se convierte un fallo accidental en una garantía.

## Ordenar la explicación

El título nombra el objeto y la propiedad que se quiere consultar. La primera frase explica para qué sirve o qué garantiza. A continuación se sigue un caso de principio a fin. Los detalles que permiten comprobarlo se introducen cuando intervienen. Un título de sección debe seguir teniendo sentido si se llega directamente desde el buscador.

En una descripción de arquitectura se identifica qué decide cada componente, qué conserva y qué necesita de los demás. Cuando se almacena un dato se precisa su identidad, dónde reside, durante cuánto tiempo se conserva si existe un límite y qué ocurre al reiniciar.

En una integración se indica quién inicia el intercambio, cómo se identifica, qué permisos necesita y dónde se aplican. Se distingue lo que la aplicación permite solicitar de lo que el servicio autoriza.

Para comparar campos se usa una tabla corta. Se indica si un valor puede faltar, qué significa un valor nulo, la unidad, los límites inclusivos o exclusivos y el valor que se aplica si se omite. Si no hay valor predeterminado, se explica qué ocurre al omitir el dato. Para un cambio de estado se identifica el hecho que lo provoca y qué puede concluir el receptor.

En una operación distribuida se distingue la aceptación de una solicitud de la entrega, la aplicación y la verificación posterior. Se indican los plazos que mide cada participante y el efecto de recibir una respuesta tarde o repetir la petición. Si se desconoce el resultado, se explica cómo consultarlo antes de considerar un reintento.

### Muestra de interpretación de un resultado

En Planta Norte se consulta un punto de temperatura autorizado. La última muestra válida fue de 24,5 °C. El intento siguiente agotó el tiempo de espera del dispositivo.

> La operación `get_latest_reading` devuelve el último intento registrado para el punto. Si ese intento falló, la respuesta conserva la información del fallo. El cliente no debe presentar los 24,5 °C anteriores como el resultado del último intento.
>
> | Resultado | Interpretación |
> | --- | --- |
> | `reading` es `null` | La consulta no encontró una muestra para ese punto. |
> | `reading.quality` es `error` y `reading.value` es `null` | Hay un intento registrado. Consulta `reading.status` para conocer el estado comunicado. |
> | `reading.quality` es `good` y `reading.value` es `0` | El valor medido es cero. La unidad viene en `unit`. |
>
> La hora de captura está en `reading.captured_at`. La antigüedad en segundos en el momento de la consulta está en `reading.age_seconds`. Si transcurren 105 minutos entre la captura y la consulta, la antigüedad es de 6300 s.

La muestra compara tres respuestas que requieren decisiones distintas. Para enumerar todos los estados se enlaza la definición del contrato. La denegación de acceso se trata por separado. No permite concluir si existen muestras.

### Muestra de comprobación de una trama

Se parte de una captura ficticia del nodo 1 de Planta Norte. El catálogo asocia la primera posición a la temperatura en °C y la segunda a la humedad relativa en %. La pregunta es cómo comprobar que los estados se han asociado a las lecturas correctas.

> En la [base de telemetría](../../shared/protocol/frame-format.md#telemetria) los valores van juntos y los estados se leen a continuación, en el mismo orden. Las posiciones se cuentan desde el primer byte de la base, una vez separado el recorrido de `TELEMETRY_ROUTE`.
>
> | Posición en la base | Bytes hexadecimales | Interpretación |
> | --- | --- | --- |
> | 0 a 3 | `A4 15 75 67` | `1735726500` segundos desde el origen Unix. Corresponde al 2025-01-01 a las 10:15 UTC. |
> | 4 a 7 | `00 00 C4 41` | Temperatura de 24,5 °C. |
> | 8 a 11 | `00 00 70 42` | Humedad relativa del 60 %. |
> | 12 y 13 | `00 00` | Ambas lecturas se completaron sin error. |
>
> Los valores son `float32` con el byte menos significativo primero. Con dos lecturas, la base completa ocupa 14 bytes. El byte en la posición 8 pertenece al segundo valor. El estado de la primera lectura está en la posición 12. Si los dos últimos bytes de la base cambian a `01 00`, la lectura de temperatura ha agotado el tiempo de espera. Aunque el lector devuelva ambos números, solo la humedad del 60 % tiene un estado válido.
>
> Si el recorrido indica una base de 13 bytes y tanto la longitud de la trama como el CRC son correctos, el lector rechaza el contenido con `invalid_payload`. Si se corta un byte de la trama completa y se conserva la longitud original, devuelve `invalid_length`.

Para comprobar la interpretación se varía el estado de una sola lectura y se mantiene el orden del catálogo. Se compara lo emitido con lo recibido usando el lector del producto. Se distinguen tamaño del mensaje, envoltura y datos interpretados. Un ejemplo de bytes sin catálogo no permite deducir por sí solo la magnitud ni la unidad.

## Documentar la referencia que se genera desde el código

Se añade el comentario al elemento público que establece el contrato. Se empieza por el efecto observable. Se explica lo que el generador no puede deducir de la firma. Los identificadores y valores literales se mantienen en inglés. La descripción se escribe una vez en español.

| Generador | Qué documentar y dónde comprobarlo |
| --- | --- |
| Doxygen | En la cabecera incluida por [Doxyfile](../api/Doxyfile), usar `@brief` para el efecto, `@param` para dirección, propiedad o capacidad de un búfer y `@return` para la interpretación del resultado. Precisar precondiciones y validez de la memoria. |
| Sphinx con Autodoc | En la cadena de documentación de Python, precisar unidades, efectos, valores ausentes y excepciones que llegan al llamador. Usar `:raises:` solo para una excepción que se propaga. Comprobar la inclusión en [los módulos de referencia](../api/python.rst). |
| TypeDoc | Sobre el símbolo exportado, indicar qué representa el tipo. En `@param` explicar el significado y en `@returns` qué obtiene quien llama. Distinguir una propiedad omitida de un valor nulo y explicar el rechazo de una promesa cuando corresponda. |
| OpenAPI | Documentar en la operación y el modelo el permiso, las restricciones entre campos, las respuestas y sus errores. Revisar también la validación manual del cuerpo. Comparar método, ruta, `operationId` y esquema con la [aplicación que los ofrece](../api/http.rst). |

Por ejemplo, para `parse_frame` importa que una trama rechazada puede producir un diccionario con `error_code`. Documentar ese resultado como una excepción obligaría al consumidor a buscar el error en el lugar equivocado. Para `jobFailureMessage` interesa qué texto se devuelve si se desconoce el código y por qué cambia según se trate de una lectura o una escritura. Volver a escribir los tipos de sus parámetros no aclara esa diferencia.

Se genera la referencia con el [procedimiento de compilación](../api/README.md#generación-local-y-en-integración-continua). Se abre el símbolo o la operación desde la página generada y se comprueba que aparezca una sola vez en el contexto correcto. Se revisan los ejemplos, los valores predeterminados y cualquier dato privado que pudiera aparecer en la salida. Se modifica la fuente cuando haya un error.

## Preparar el artículo y los recursos

Se usa Markdown con un solo título de primer nivel y subtítulos de segundo y tercer nivel. Se elige un identificador en inglés, en minúsculas y con guiones. En `docs/navigation.json` el artículo pertenece a `technical`. Se mantiene el mismo `id` al cambiar el título o el grupo. La dirección del portal sigue el patrón `/docs/{lang}/technical/{id}/`.

Si los originales comparten una ruta que solo varía por idioma se usa `source` con `{locale}`. Si ya existe un original de referencia, `sources` permite conservarlo. Por ejemplo, a `shared/protocol/frame-format.md` en español le corresponde `shared/protocol/frame-format.en.md` en inglés. Los enlaces entre originales y recursos son relativos al archivo. Un apartado compartido puede llevar `<!-- anchor:frame-header -->` en línea propia antes del subtítulo. Se comprueba que su fragmento se conserve en las siete variantes y que sigan funcionando los enlaces entrantes.

Se elige una figura solo si permite seguir mejor una relación, una secuencia o una distribución de bytes. Se guarda el original junto a la especificación, con un nombre descriptivo en inglés y en minúsculas con guiones. Se sigue [la guía de diagramas](diagrams.md) para representar la misma geometría con rótulos localizados. El pie expresa la conclusión y el texto alternativo conserva la información necesaria sin color ni interacción. Se comprueban las posiciones y tamaños con la definición real. Se reserva MDX para las funciones interactivas del portal. Lo imprescindible para interpretar el caso se mantiene en el texto.

## Comprobar y mantener

Se contrasta el español con el producto y se aplican los [criterios de localización](glossary.md) a cada uno de los otros seis idiomas desde la misma evidencia. Se verifica que se conserven el ejemplo, la interpretación, los permisos, las unidades y el tratamiento del error. Se corrige toda afirmación que solo sea cierta en otra configuración.

Se prueba un caso válido, el límite que cambia el resultado y el fallo o la recuperación correspondiente. Se comprueba si el artículo contesta la pregunta sin exigir que el lector reconstruya el comportamiento desde el código. Se elimina lo redundante y se buscan omisiones comparando las condiciones que acepta la implementación con las que explica el texto.

Cuando cambia el contrato se revisan productor, consumidor, ejemplo, artículos enlazados y referencia generada. Se comprueban en el portal las páginas afectadas, los vínculos, el índice, la búsqueda y el cambio de idioma. La ayuda vinculada se comprueba también sin conexión. Solo se genera un PDF si se solicita.

La entrega identifica los originales, la revisión, el resultado y las limitaciones de las pruebas. Se distingue el análisis del código del ensayo aislado y de la prueba con equipos físicos. El portal, la referencia y el contenido distribuido se preparan desde la misma revisión. La publicación del portal requiere que se haya publicado correctamente la versión.
