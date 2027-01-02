# Actualizaciones de ModuLinkr

El [índice de versiones](https://github.com/sloaiza86/modulinkr/releases) reúne las entregas publicadas. Una revisión de código o una compilación de prueba puede existir antes de que haya paquetes disponibles. El Servidor identifica las actualizaciones mediante el catálogo firmado `modulinkr-updates.json`. El Gateway presenta los componentes disponibles y comprueba sus requisitos antes de preparar la instalación.

## Preparación

El flujo de [integración continua](../../.github/workflows/ci.yml) selecciona los componentes afectados por cada cambio. La [compilación](../../.github/workflows/build.yml) y el [montaje de instaladores](../../.github/workflows/installers.yml) utilizan claves de prueba para los ensayos. El material descargable de esos ensayos no se utiliza para actualizar equipos.

El [constructor de la radio](../../tools/radio_package.py) contrasta la imagen de la radio LoRa con el modelo, la versión y las fuentes de la revisión. Al partir de un árbol limpio genera la imagen USB y el archivo de correspondencia `distribution.json` después de compilar. Si se aporta una distribución existente se verifican sus dos archivos antes de usarlos. La imagen para USB y la aplicación para la actualización por radio del nodo se obtienen de la misma compilación firmada del Atom.

## Publicación

El [flujo de publicación](../../.github/workflows/release.yml) se inicia al subir por primera vez a GitHub una etiqueta estable anotada, por ejemplo `v1.0.0`. Se comprueba que la etiqueta esté autorizada, que apunte a la revisión actual de `main` y que coincida con [VERSION](../../VERSION). La anotación debe incluir la constancia de las pruebas de recuperación de SQLite de esa revisión. Se aplica el [criterio de versiones](../../docs/development/versioning.md). Las etiquetas de banco y las versiones preliminares quedan fuera de este flujo.

Antes de etiquetar se revisa la [selección de paquetes](../../.github/release-packages.json) en la misma revisión. Se incluye cada componente que se vaya a publicar con sus requisitos mínimos comprobados en `requires` y sus notas en `notes`. Si se incluyen el Servidor, el Gateway, los nodos y la radio, se generan también los instaladores para Raspberry Pi, Linux y Docker Compose. Con una selección parcial se publican las actualizaciones elegidas y se mantienen en el catálogo las entradas anteriores de los demás componentes.

El [enlace de instalación de Linux](https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh) apunta siempre a `install.sh` en la última publicación estable. El [instalador](../../deploy/gateway/bootstrap.sh) identifica la versión de los paquetes nativos y de Docker Compose. Si cambia el instalador o su modo de empleo, se requiere una publicación con instaladores completos. Antes de anunciar una opción nueva se comprueba que la descarga estable ya la admite. En una publicación parcial se verifica la firma de la lista de sumas anterior y se comprueba la huella de `install.sh` antes de reutilizarlo. Si falla la comprobación, se detiene la publicación. En ambos casos la lista de sumas firmada incluye el script.

Si el firmware de la radio se conserva, se indica la etiqueta de origen en la selección, por ejemplo `"radio": {"reuse": "v1.0.0"}`. El empaquetador compara las fuentes con la revisión que identifica el catálogo anterior firmado. En la 1.0.0 se admite la retirada de `oled_symbol.h`, que no intervenía en la compilación. Se comprueban el tamaño, la huella y la versión del binario descargado. Los instaladores incluyen el archivo original y el catálogo mantiene su procedencia. El binario se sigue descargando desde la publicación de origen.

Se conserva la ejecución manual desde `main` para una etiqueta aprobada que todavía no tenga una versión publicada. En ese caso se utilizan los datos introducidos en `packages` y la opción `installers`. Para generar instaladores se requieren los cuatro componentes.

El [empaquetador](../../tools/release_packages.py) obtiene la versión de cada firmware de los archivos verificados. El Gateway y el Servidor toman la versión de la etiqueta, salvo que se indique su versión de componente. Cada paquete nuevo debe superar la versión anterior de ese componente. Para renovar únicamente un catálogo firmado existente se indica `{}`. En la ejecución manual se deja desactivada la opción `installers`. Las referencias a los componentes conservados mantienen la etiqueta y la revisión que produjeron cada paquete.

La variable `MODULINKR_APPROVED_RELEASE` identifica la etiqueta autorizada. La compilación de publicación recibe la clave pública P-256 del nodo en `MODULINKR_NODE_PUBLIC_PEM`. El entorno protegido `release-signing` custodia las claves de firma del nodo y del catálogo. La comprobación de la firma del catálogo utiliza la [clave pública Ed25519](../../gateway/service/update-catalog.pub). El permiso para publicar corresponde al entorno `release-publication`. Las claves privadas se mantienen fuera del repositorio y de los archivos distribuidos.

Cada entrada del catálogo identifica la versión, la revisión, el destino, el archivo, el tamaño, la huella SHA-256, los requisitos y las notas. El catálogo incluye una secuencia creciente, las fechas de publicación y de vencimiento y el repositorio de procedencia. Su vigencia máxima es de 180 días. El cliente rechaza una secuencia anterior y un contenido diferente con la misma secuencia.

El esquema 2 añade a la entrada del Gateway el tamaño total de los archivos extraídos en bytes (`unpacked_size`) y el número de archivos (`file_count`). La firma cubre ambos valores y el tamaño de la descarga (`size`). Se interrumpe la operación antes de escribir un bloque de descarga o extraer un archivo que supere los valores firmados. Si faltan archivos o bytes, se descarta el paquete. El esquema 1 conserva sus límites de lectura. El visor de la versión 1.0.0 rechaza el esquema 2.

Antes de descargar se calcula el espacio adicional por volumen. Se cuentan las copias temporales que coinciden en disco, la extracción, el reemplazo y la recuperación. El número de archivos permite incluir el redondeo por bloques de cada volumen. En Docker Compose se incluyen la capa de escritura y la de la imagen nueva. La imagen anterior ya ocupa espacio y se conserva para el retorno.

Se reserva espacio para completar la retención del búfer a partir de la capacidad calculada por el Gateway, las lecturas almacenadas, las páginas ocupadas y reutilizables de SQLite y el tamaño del diario. Se vuelve a comprobar el espacio antes de detener los servicios. Si falta espacio, se conserva la instalación y se devuelve `update_space_insufficient` con el volumen (`space.volume`) y los bytes que se deben liberar (`space.missing_bytes`).

En el [índice de versiones](https://github.com/sloaiza86/modulinkr/releases) se ofrece también `licenses.tar.gz`. El archivo reúne la licencia de ModuLinkr, las condiciones de uso y los avisos de terceros de la revisión publicada. Se incluye en la lista de huellas firmada. Al distribuir un componente por separado, se adjuntan las licencias y los avisos aplicables. Por ejemplo, la radio del Gateway utiliza una fuente derivada de Arimo y su distribución incluye el aviso de autoría y la licencia de la fuente.

Para una instalación inicial se verifican también la firma de `SHA256SUMS` y la entrada del archivo descargado. La [guía de instalación](../../docs/help/installation/es.md) describe la comprobación y la elección del paquete. La verificación del catálogo de actualizaciones y la de la lista de huellas son operaciones distintas.

### Instalación desde el visor

El [trabajador nativo](../../gateway/service/update_install.py) y el [trabajador de Compose](../../gateway/service/compose_update_worker.py) reciben la solicitud del visor. Se mantiene el permiso de instalación y se respeta el horario indicado. Si el Gateway depende de una versión nueva del Servidor, se instala primero el Servidor y se comprueba la recepción de lecturas.

El trabajador comprueba el catálogo firmado, el componente, la revisión, la versión y la huella de la copia privada. El primer archivo del paquete es `update-runtime.json`. Contiene el componente, las huellas de mantenimiento del anfitrión y las de los módulos de instalación por modalidad en `engines`. En el Gateway también se identifica el auxiliar del puerto USB para la modalidad nativa. A continuación se incluyen los módulos en `installer/`. La lista de nombres permitidos la determina el trabajador instalado.

[La selección del instalador](../../gateway/service/update_handoff.py) se realiza antes de extraer los archivos del producto. Si hace falta renovar el instalador, se comprueban los módulos del equipo y su arranque en un intérprete aislado. Se conserva la selección anterior y se continúa con la misma operación. Los módulos de instalación se guardan aparte de los archivos del producto. Se comprueba la lista de destinos correspondiente al Servidor o al Gateway incluso después de renovar el instalador.

Un fallo de preparación deja intacto el producto. Si se interrumpe una instalación que ya tiene diario, se conserva el instalador que sabe interpretarlo. La recuperación respeta el bloqueo de la base de datos si se ha iniciado una migración.

### Renovar el actualizador del anfitrión

El siguiente procedimiento de administración corresponde al paso inicial de la 1.1.0 a la 1.2.0. La 1.1.0 desconoce el formato nuevo y el servicio de registro de aplicaciones. La operación prepara las herramientas y conserva el producto instalado hasta que se solicite la actualización en el visor.

El paquete de mantenimiento `update-tools.tar.gz` incluye la [herramienta de renovación](../../tools/install_update_runtime.py) y los módulos de instalación nativos y de Docker Compose. Antes de extraerlo se verifica la firma de `SHA256SUMS` con la clave pública de confianza de la instalación y se coteja la huella del archivo. La clave se obtiene por un canal independiente de la descarga.

Se empieza por el Servidor. En cada equipo se descarga de la misma publicación `update-tools.tar.gz`, `SHA256SUMS`, `SHA256SUMS.sig`, `modulinkr-updates.json` y el paquete del componente. Se comprueba la firma de `SHA256SUMS` con la clave de catálogo de confianza y la suma de cada archivo antes de extraer las herramientas en una carpeta protegida. Se conserva una copia recuperable de la instalación y de sus datos.

Desde la carpeta de las herramientas se utiliza `tools/install_package_updates.sh` con privilegios de administración. La operación es `refresh native server` o `refresh compose server`, según la instalación. Se indican en `--release` la ruta absoluta de la carpeta que contiene el catálogo y `server.tar.gz` y en `--commit` el identificador completo del commit publicado. La herramienta verifica el catálogo, el paquete y la huella de los módulos del actualizador antes de sustituirlos. Si la comprobación falla, se detiene el procedimiento.

Se instala la actualización del Servidor y se comprueba que recibe lecturas. Solo entonces se repite el procedimiento en el Gateway con `gateway.tar.gz` y la operación `refresh native gateway` o `refresh compose gateway`. La imagen de Raspberry Pi utiliza el modo nativo. Al terminar se comprueban la versión y la comunicación entre ambos equipos. Las instalaciones nuevas ya incluyen el actualizador correspondiente.

### Renovación de una instalación nativa anterior

La versión 1.0.0 del visor no puede aplicar el catálogo de la 1.1.0. La transición de mantenimiento descrita aquí es específica de la revisión nativa 0.65.23. Se rechazan otras versiones de origen. Para una instalación nueva se utiliza directamente el instalador de la edición elegida.

Antes de comenzar se comprueba que existe una copia recuperable de la instalación y de sus datos. En cada equipo se reúnen en un directorio protegido el catálogo firmado `modulinkr-updates.json` y el paquete que corresponde al equipo, `server.tar.gz` o `gateway.tar.gz`. Se verifica la herramienta de mantenimiento antes de extraerla. Se utiliza el intérprete de Python del servicio instalado con la herramienta `tools/install_update_runtime.py`. Se indica en `--release` la ruta absoluta de ese directorio y en `--commit` el identificador completo de la revisión publicada. Se contrastan la firma, la versión, la secuencia del catálogo, el origen y la huella del paquete.

1. En el Servidor se usa la operación `upgrade native server`. Se comprueba que han arrancado los servicios, que se reciben lecturas y que la versión instalada es la 1.1.0.
2. En el Gateway se vuelve a consultar el Servidor. La operación `upgrade native gateway` requiere una respuesta correcta de los últimos cinco minutos que acredite la versión 1.1.0 del Servidor.
3. Se comprueba que el servicio de comunicaciones y el visor se ejecutan desde `/opt/modulinkr/service` y `/opt/modulinkr/web`, que se conservan las identidades y que continúa la entrega de las lecturas pendientes.

En cada equipo se guarda el actualizador anterior antes de renovarlo. Si falla la activación, se recuperan los archivos, las rutas y los servicios anteriores. Se recupera el actualizador previo cuando la transacción ha terminado y los datos permiten el retorno. Si queda una recuperación pendiente o se requiere revisar la base de datos, se conserva la copia y se interrumpe el proceso. No se continúa con el segundo equipo hasta resolver la incidencia.

## Consulta pública y conexión con el Gateway

El [servicio de distribución del Servidor](../../server/api/update_distribution.py) consulta las publicaciones públicas de `sloaiza86/modulinkr` sin credenciales de GitHub. Se descartan borradores y versiones preliminares. La comprobación ordinaria se espacia al menos cinco minutos por proceso. El cliente limita las peticiones a la API y respeta la espera indicada por GitHub. Si aún no hay un catálogo utilizable y nunca se había recibido uno, la consulta no ofrece paquetes. Si falla una actualización del catálogo se conserva la última copia verificada y se comprueba su vigencia antes de utilizarla.

La API del Servidor autentica al Gateway mediante su certificado. El Servidor verifica la firma, el origen y la secuencia antes de sustituir el catálogo. Cuando se solicita un paquete comprueba también el tamaño y la huella. El Gateway repite las comprobaciones con su copia de la clave pública. El acceso público a los archivos de distribución no da acceso a los datos del despliegue.

En Linux nativo se utiliza el [instalador del servicio de distribución](../../server/install_update_distribution.sh) y el [actualizador de paquetes](../../tools/install_package_updates.sh). En Docker Compose se instala el [servicio del anfitrión](../../deploy/install_compose_updates.py). El instalador conserva la clave de verificación previamente aprovisionada cuando corresponde. La identidad de las instalaciones permanece separada de las claves de publicación.

## Operación y recuperación

La búsqueda automática del Gateway consulta el catálogo cada 24 horas cuando está activada. La instalación requiere confirmación. Antes de iniciar una actualización se comprueba la compatibilidad con los demás componentes y se instalan primero los requisitos. Una transferencia de firmware en curso conserva la imagen con la que empezó.

La actualización nativa del Gateway prepara los archivos antes de detener el visor y las comunicaciones. Tras el arranque se comprueban los procesos y la actividad del servicio. Si falla la activación se recuperan los archivos anteriores. El procedimiento conserva el búfer SQLite, las identidades y la configuración. Las unidades de recuperación atienden una interrupción antes de volver a iniciar los servicios.

En el Servidor se programa una ventana de mantenimiento. El instalador nativo comprueba el catálogo y el paquete y guarda una copia de PostgreSQL antes de aplicar migraciones. Si la migración ya ha comenzado y falla la activación, la recuperación del software puede requerir una revisión de la base de datos. Los servicios permanecen detenidos cuando existe la marca `/var/lib/modulinkr-package-update/postgres-review`. Se deben comprobar el esquema, la copia y las escrituras posteriores antes de decidir el retorno.

En la terminal de un Servidor nativo con el actualizador instalado se puede consultar la versión y la huella disponibles.

```bash
sudo /opt/modulinkr/api/.venv/bin/python -B /usr/local/libexec/modulinkr-updates/update_install.py server --describe
```

La radio confirma la versión por el puerto USB del Gateway. El nodo verifica la aplicación y confirma la versión en ejecución después de arrancar. Se comprueba la continuidad de las lecturas antes de ampliar la actualización. El [manual de operación](../../docs/help/manual/es.md#16-actualizar-el-sistema-y-los-dispositivos) describe los recorridos y los criterios para detenerse.
