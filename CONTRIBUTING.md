# Cómo contribuir a ModuLinkr

Se trabaja con [GitHub Flow](https://docs.github.com/es/get-started/using-github/github-flow). Cada cambio tiene un motivo, un resultado observable y una rama corta que parte de `main`. Se conserva la posibilidad de retirar el cambio sin afectar al resto del producto.

## Preparar el cambio

Se comprueba si existe una incidencia o una propuesta. Se describe el comportamiento esperado, el alcance y la forma de comprobarlo. Para un fallo que pueda comprometer datos o accesos se utiliza el [canal de seguridad](SECURITY.md).

Antes de programar, se compara lo que hace hoy el usuario con lo que tendrá que hacer después del cambio. Si se añaden pasos manuales, se exige la terminal, se complica una tarea, se altera un recorrido aprobado o se interrumpe la actualización desde la edición anterior, se explica el efecto en la propuesta y se espera la aprobación de quien mantiene el producto. Mientras tanto se conserva el recorrido actual.

Se eligen el tipo y el ámbito según el resultado. Los nombres de las ramas y los mensajes de commit se escriben en inglés. Se separan las palabras del nombre con guiones. Los nombres de código, los campos de los contratos y los mensajes de registro se mantienen en inglés. La documentación técnica y los comentarios se redactan en español. Se conservan las denominaciones originales de terceros.

| Trabajo | Rama de ejemplo | Mensaje de ejemplo |
|---|---|---|
| Función nueva | `feat/device-groups` | `feat(gateway): group devices by area` |
| Corrección | `fix/smtp-validation` | `fix(server): validate the sender address` |
| Corrección urgente | `hotfix/session-expiry` | `fix(auth): reject expired sessions` |
| Documentación | `docs/linux-installation` | `docs(gateway): explain USB selection on Linux` |
| Cambio interno sin modificar el comportamiento | `refactor/mqtt-client` | `refactor(mqtt): share subscription setup` |
| Pruebas | `test/modbus-timeout` | `test(modbus): cover a missing response` |
| Rendimiento | `perf/history-query` | `perf(server): limit history reads to the selected interval` |
| Integración continua | `ci/release-packages` | `ci(build): verify package contents` |
| Mantenimiento | `chore/dependencies` | `chore(web): update build dependencies` |

Se sigue [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/). Se utiliza un verbo en imperativo y un asunto sin punto final. Cuando se rompe la compatibilidad se explica el efecto y la migración en el cuerpo del cambio. Una corrección urgente sigue el mismo control de integración. Si la versión afectada es anterior a `main`, se identifica su revisión y se incorpora también la corrección a la línea vigente.

## Reproducir y depurar un fallo

1. Registrar versión del producto y del componente, plataforma, pasos mínimos, resultado observado y resultado esperado. Sustituir cuentas, equipos, datos y direcciones por ejemplos ficticios.
2. Reproducir en una instalación aislada. Separar el fallo del producto de un problema del entorno o del instrumento de prueba. Si se analiza una demora, registrar la operación afectada y su consecuencia.
3. Identificar dónde se produce el primer resultado incorrecto. En una lectura se comparan captura, entrega, almacenamiento y consulta. En una orden se distingue la aceptación de la solicitud, la respuesta y el efecto físico.
4. Si procede, preparar una prueba que reproduzca el fallo y contrastarla antes y después de corregirlo. Añadir trazas locales solo durante el diagnóstico y retirarlas al terminar. Mantener el registro operativo del producto.
5. Comprobar el caso original, el tratamiento del error y los recorridos que compartan el código modificado. Señalar qué se ha simulado y qué falta por probar.

La depuración se realiza en la rama del cambio que la motiva. Si solo se investiga un comportamiento, se conserva la evidencia depurada fuera del paquete y se abre una corrección cuando se haya identificado la causa.

## Desarrollar y comprobar

La [guía de compilación](docs/development/build.md) permite preparar una copia de ensayo de la revisión. Se evita mezclar una corrección con una reorganización independiente. Se mantienen las pruebas de regresión reproducibles con datos ficticios. El código de prueba, las muestras del entorno de desarrollo y las credenciales se excluyen del material instalable.

| Cambio | Comprobación mínima relacionada |
|---|---|
| Firmware | Compilar el modelo afectado, comprobar el contrato de trama y distinguir la prueba en anfitrión de la carga física. |
| Persistencia o migraciones | Contrastar lectura, escritura, reintento, integridad y recuperación con datos anteriores y nuevos. |
| Acceso o identidad | Probar una operación autorizada y otra denegada, incluida la revocación cuando corresponda. |
| Interfaz | Comprobar escritorio y móvil, teclado, foco, mensajes, temas e idiomas afectados. |
| Protocolos | Cotejar emisor, receptor, versión y rechazo de entradas incompatibles. |
| Instalación o actualizaciones | Utilizar un entorno vacío y otro con datos. Verificar el paquete, la interrupción, el arranque y el retorno aplicable. |
| Ayuda | Seguir la [guía de ayuda](docs/development/help-writing.md) y completar la tarea en los siete idiomas desde el portal y sin conexión. Comprobar la búsqueda y la consulta desde Lirki. |
| Documentación técnica | Aplicar la [guía técnica](docs/development/technical-writing.md) y contrastar el ejemplo con el contrato, las fuentes y el resultado de la operación. Verificar los enlaces y la referencia generada. |

Si un cambio modifica una tarea, un control, un permiso, un instalador o una descarga, se consulta la [guía editorial de ModuLinkr](docs/development/documentation.md) antes de redactar. Se actualizan las instrucciones en los siete idiomas y se comprueban el índice de Ayuda, los enlaces al asistente y a los artículos, las imágenes y las consultas de Lirki. Los [manuales en PDF](tools/wiki/README.md#generar-los-pdf-a-petición) se generan y comprueban solo cuando se solicitan. Se conserva la correspondencia con la versión instalada. La solicitud de incorporación indica qué recorrido se ha seguido, cómo se ha comprobado el resultado y qué queda pendiente. Si el cambio no afecta al uso, basta con explicar el motivo.

Se documentan las reglas de producto en el [diseño funcional](docs/functional-design/README.md), las decisiones que cambian la arquitectura en un [ADR](docs/adr/README.md) y los contratos compartidos en [protocolos](shared/protocol/README.md). Para el código se escribe el contrato junto al elemento que se modifica y se genera la [referencia](docs/api/README.md). Los textos y nombres accesibles del visor se mantienen en los siete idiomas.

La documentación de uso y de desarrollo corresponde a la revisión del código que la acompaña. Para consultar la versión general se utiliza [VERSION](VERSION). Se indican números concretos cuando identifican una descarga, un requisito de compatibilidad, una decisión de migración, un cambio publicado o la versión propia de un contrato. El estado de la publicación se consulta en [GitHub Releases](https://github.com/sloaiza86/modulinkr/releases).

## Solicitar la integración

Antes de enviar se revisan todos los commits de la rama y el contenido de cada archivo, incluidos ejemplos, imágenes, metadatos y archivos eliminados en un commit posterior. Se comprueba que se dispone de los derechos necesarios para aportar el cambio con la [licencia del proyecto](LICENSING.md). Se identifican los recursos de terceros, su procedencia y sus condiciones. Antes de incorporar material se resuelve cualquier duda sobre los permisos.

Se abre una solicitud de incorporación con el problema, el cambio, las pruebas realizadas, el riesgo y la forma de recuperar el estado anterior. Se esperan las comprobaciones aplicables y se resuelven los comentarios de revisión. Después de integrar se comprueba la revisión resultante en `main`. Se retira la rama cuando se haya preservado su trabajo y exista autorización para hacerlo.

Una integración no implica publicar una versión ni instalarla en equipos. Se sigue el [procedimiento de versiones y publicación](docs/development/versioning.md).
