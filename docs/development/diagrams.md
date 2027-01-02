# Diagramas de ModuLinkr

Una figura sirve para responder una pregunta que cuesta resolver solo con el texto. Antes de dibujar se escribe qué debe poder identificar el lector y qué conclusión podrá sacar. Si basta con un valor o con una frase, se conserva la explicación breve.

En la ayuda se muestra el detalle que permite decidir o actuar. En un artículo técnico se muestra el recorrido, la condición o la estructura que explica el resultado. La figura se coloca junto al pasaje que la necesita. El pie expresa la conclusión. El texto alternativo identifica la información visual necesaria para llegar a ella.

## Elegir una representación

| Pregunta | Representación | Qué se muestra |
| --- | --- | --- |
| ¿Qué componentes intervienen? | Arquitectura | Funciones, límites y dirección de los intercambios. |
| ¿Dónde se ejecuta cada servicio? | Despliegue | Equipos, procesos y contenedores en la modalidad elegida. |
| ¿Por dónde llega la lectura? | Topología | Nodos, repetidores, supernodos, Gateway y enlaces disponibles. |
| ¿Qué confirma cada respuesta? | Secuencia | Participantes, mensajes, esperas, reintentos y resultado. |
| ¿En qué estado quedó la operación? | Estados | Situación inicial, hechos que la cambian, salidas y recuperación. |
| ¿Qué comprobación conviene hacer ahora? | Decisión | Condición observable y acción que corresponde a cada respuesta. |
| ¿Cuándo puede volver a transmitir la radio? | Temporización | Tiempo de emisión, escucha, espera y límite de ocupación aplicable. |
| ¿Qué significan estos bytes? | Trama binaria | Bloques, posiciones, campos, unidades y reglas de interpretación. |
| ¿Qué recibe el cliente? | Mensaje estructurado | Tema MQTT u operación HTTP, campos del mensaje y contrato. |
| ¿Cómo se relacionan los registros? | Entidad y relación | Tablas, claves y número de registros que admite cada relación. |
| ¿Qué autoriza este acceso? | Seguridad | Identidades, certificados, límites de confianza y puntos donde se comprueban los permisos. |
| ¿Dónde se conecta el cable? | Montaje | Modelo, orientación, conector, alimentación y precauciones necesarias. |
| ¿Cómo varía una medida? | Gráfica | Magnitud, unidad, escala, intervalo, picos y periodos sin datos. |

Si cambian la pregunta o la escala, se añade una vista de detalle. Se conserva el nombre de cada participante para poder reconocerlo al pasar de una figura a otra.

## Seguir una lectura de Planta Norte

El nodo 1 registra 24,5 °C y un 60 % de humedad relativa. El mismo caso permite explicar el recorrido de una lectura, interpretar una trama y averiguar qué ocurre si la medida llega dos veces.

### Arquitectura

Se agrupan los equipos por función. Cada componente lleva un icono reconocible y un nombre. Las flechas rotuladas indican el sentido del intercambio. El recorrido principal se distingue del de respaldo por el trazo y por su nombre.

En la vista general se sigue la lectura desde el sensor Modbus hasta el nodo. En la ruta principal, la radio LoRa recibe la trama y la entrega al Gateway por USB. En la alternativa interviene un supernodo con NB-IoT. Los dos recorridos llegan al intermediario MQTT del Servidor. Desde allí se sigue la lectura hasta el proceso que la guarda en PostgreSQL.

Un pie útil permite comparar las rutas. Por ejemplo, «Con el respaldo celular, la lectura puede llegar al Servidor aunque el Gateway no la haya recibido». Las órdenes, las integraciones y la recuperación se explican en vistas propias si cambian los participantes o el sentido de las flechas.

### Trama y selección de un campo

Se representa la trama completa a escala. Se amplía la zona de interés, se identifican sus límites y se desglosa por bytes o bits. Se indica qué origen se toma para contar. En este ejemplo la primera posición de cada bloque es cero y los intervalos incluyen ambos extremos.

| Origen | Posición de la temperatura | Cómo se calcula |
| --- | --- | --- |
| Base de telemetría | 4 a 7 | El instante de captura ocupa los cuatro primeros bytes. |
| Carga útil de `TELEMETRY_ROUTE` | 7 a 10 | La base comienza tras tres bytes del recorrido. |
| Trama sin cifrado | 55 a 58 | La cabecera ocupa 48 bytes antes de la carga útil. |

Al seleccionar **Temperatura** se resaltan los cuatro bytes `00 00 C4 41` y se muestran su posición, tamaño, tipo y valor. Interpretados como `float32` con el byte menos significativo primero, representan 24,5. El catálogo indica la magnitud y la unidad. Si la selección parte de un byte, se señala también el campo al que pertenece.

Con una carga útil de 18 bytes, la trama sin cifrado ocupa 68 bytes y la protegida ocupa 76. Se dibujan por separado. En la segunda se distingue lo transmitido por la radio de los valores que interpreta el receptor después de validar y descifrar el mensaje. Se evita rotular los bytes cifrados como si fueran el valor de la temperatura.

La vista interactiva se acompaña de la tabla completa de campos y de un ejemplo que pueda comprobarse con el lector del producto. La tabla permite consultar las mismas posiciones, tipos, valores y unidades sin utilizar el selector. Se enlaza la definición de referencia cuando ya existe.

### Secuencia de confirmaciones

Se disponen los participantes en columnas y los intercambios de arriba abajo. Se rotula quién inicia el envío, qué recibe cada participante y qué hecho permite contestar. Se añade la espera o el reintento donde cambie el resultado.

En la ruta por radio, el acuse del Gateway confirma la custodia local de la captura. La confirmación de publicación MQTT acredita la recepción por el intermediario. El almacenamiento en PostgreSQL se representa en un paso posterior. Si la secuencia se interrumpe después de publicar, la última respuesta por sí sola no acredita que el dato esté guardado.

### Decisión ante una segunda entrega

Se plantea una condición por bifurcación y se rotulan todas las salidas. En una segunda entrega con la misma identidad de captura, la pregunta es «¿Coincide el contenido?». Si coincide, se conserva una sola copia. Si difiere, se registra el conflicto y se mantiene la primera muestra válida. En un diagnóstico, cada salida conduce a una comprobación, a una acción o al resultado que permite darlo por resuelto.

## Dibujar para escritorio y móvil

Se usa Manrope, la paleta Titanio y la iconografía de la interfaz. El amarillo de ModuLinkr señala el elemento activo. Se mantienen los colores secundarios y las convenciones de trazo a lo largo del artículo. Sobre un fondo discreto se combina el color con rótulos o formas. Una selección y el foco de teclado se distinguen entre sí.

En una pantalla estrecha se reorganizan los grupos. Una arquitectura horizontal puede leerse de arriba abajo. En una trama se distribuyen los bloques en filas conservando la escala de cada fila y las posiciones absolutas. Se evita reducir toda la figura hasta que las etiquetas sean ilegibles. La ampliación a pantalla completa permite explorar el detalle. Al cerrar se vuelve al punto de lectura y al control que la abrió.

Los elementos seleccionables se utilizan con teclado y con pulsación. El nombre del campo y su estado se comunican también sin color. Un dato que solo aparece al pasar el puntero queda fuera del alcance de quien utiliza una pantalla táctil. Se ofrece el mismo resultado mediante selección y en el texto o la tabla.

## Conservar el original

Se guarda el SVG o la definición que lo genera junto al original del contenido, con un nombre descriptivo en inglés y palabras separadas por guiones. Los componentes de Astro que se comparten entre artículos se mantienen en `portal/src/components/`. Se reservan los componentes interactivos para los casos que requieren una selección o un cambio de vista. La lectura básica funciona en Markdown, sin conexión ni servicios externos de dibujo.

Los campos y tamaños se obtienen de la especificación o se contrastan con los datos que produce la implementación. Cuando cambian el formato o el catálogo se regenera o se comprueba la figura a partir de ese mismo ejemplo. Se conserva una geometría común para las siete lenguas. Se adaptan rótulos, pies y textos alternativos según el [glosario](glossary.md). Los identificadores y los bytes se conservan.

Una ilustración de montaje sin texto se puede compartir si el modelo y la conexión son los mismos. Para mostrar un control de la interfaz se obtiene una captura nueva en el idioma del lector, con datos ficticios. El paso se explica de modo que se pueda seguir aunque la imagen no se cargue.

## Comprobar la figura

Se sigue el ejemplo en la implementación. Se comprueban el sentido de cada conexión, el alcance de las confirmaciones y la salida de cada condición. Para una trama se compara la tabla con los bytes emitidos, el resultado del lector y el tratamiento de un valor no válido.

Se abre el artículo en escritorio y en móvil, con los dos temas y en cada idioma. Se leen los rótulos y se revisan los cruces, márgenes y solapamientos. Se prueba la ampliación, la selección por teclado y pulsación y el regreso al artículo. Se comprueba que la explicación dé la misma respuesta sin interacción y, cuando se solicite una copia impresa, en el PDF.
