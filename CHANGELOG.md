# Historial de cambios

## Cambios pendientes de publicación

### Instalación con Docker Compose

El instalador de GitHub prepara el Gateway con Docker Compose al usar la opción `--docker`. Comprueba la firma y el paquete, identifica la radio LoRa y verifica el arranque de los servicios antes de mostrar los datos del asistente. Sin argumentos se mantiene la instalación nativa en Debian y Ubuntu.

### Selección de variables por nodo

En MCP y MQTT externo se pueden desplegar los nodos por separado para elegir las lecturas y escrituras. Al filtrar por nombre, **Seleccionar resultados** marca solo las coincidencias. Se conservan las variables elegidas al plegar un nodo o borrar la búsqueda.

### Acceso externo a PostgreSQL

La ficha de conexión separa los datos de PostgreSQL y del túnel SSH. Se puede configurar cualquier cliente compatible con ambos servicios y comprobar la huella del Servidor antes de conectarse.

### Acceso de asistentes externos

Al conectar un asistente por MCP, el visor avisa si la autorización apunta a una dirección distinta de la confirmada o si hace falta acceso a la red local. En **Cambiar dirección** se puede confirmar el dominio desde el que ya se ha abierto el visor. Si el asistente envía dos veces el mismo destino, se continúa con la autorización.

### Dirección del Servidor

En una instalación nueva se indica una sola vez la dirección del Servidor. Para cambiarla, se abre **Servidor** en **Configuración** y se comprueba el nuevo destino en **Dirección del Servidor**. Antes de confirmar se pueden revisar los nodos y clientes que podrían necesitar un ajuste. La dirección del visor se conserva. Al cambiar el emisor puede ser necesario volver a iniciar sesión.

## 1.2.0 publicada el 2027-01-01

### Antes de actualizar

Si se actualizan ambos equipos, se instala primero el paquete del Servidor y se comprueba que recibe lecturas. Después se actualiza el Gateway. La radio LoRa conserva su firmware 1.0.0.

A partir de la 1.2.0, si un paquete necesita una versión distinta del instalador, el visor la utiliza durante la misma operación. Se conserva el instalador anterior para la recuperación. El [procedimiento de administración](shared/protocol/software-updates.md#renovar-el-actualizador-del-anfitrión) cubre los equipos anteriores que aún carecen de esta función.

### Instalación en Linux

La [instalación inicial del Gateway en Debian y Ubuntu](gateway/service/installer/README.md#instalación-inicial) se reduce a dos órdenes. El instalador detecta la arquitectura y comprueba la firma y la suma del paquete antes de solicitar permisos de administración. Se conserva el procedimiento manual para elegir otra versión o utilizar una clave de verificación obtenida de forma independiente.

### Actualizaciones por LoRa

En un banco aislado habilitado para la prueba se puede acelerar el envío de firmware cuando todos los equipos que pueden transmitir han confirmado la reserva de la radio. La reserva pausa las mediciones de toda la red LoRa. Se conservan las muestras pendientes. El límite habitual se mantiene si se siguen tomando medidas.

Cuando el Gateway no puede verificar el firmware de los nodos, el visor indica el motivo del rechazo antes de la instalación.

### MQTT externo

Al crear un acceso se muestra el usuario que se utilizará como ID de cliente. Los [temas nuevos](server/external-mqtt.md) identifican el nodo por su nombre y cada lectura u orden por su ID. Por ejemplo, `scada/data/invernadero/temp` recibe la temperatura del Invernadero y `scada/data/#` reúne todas las mediciones autorizadas para ese cliente.

Los accesos anteriores conservan sus credenciales y sus temas. Se actualiza primero el Servidor y después el Gateway. Si se crea un acceso desde el visor anterior durante la actualización, se conserva el formato anterior para ese acceso.

### MCP y PostgreSQL

Con un [asistente compatible con MCP](server/external-mcp.md) se puede iniciar la conexión desde el enlace del servicio. Si la aplicación requiere registro previo, se puede registrar desde el visor. Se eligen los puntos autorizados y se puede consultar el último uso y revocar cada acceso.

Para [consultar PostgreSQL](server/query-access.md) se puede generar la clave SSH en el navegador o utilizar una existente. La ficha reúne los datos del túnel y de la conexión, la huella y una consulta de las últimas mediciones.

### Visor

En **Estado del sistema**, el administrador puede comprobar una dirección HTTPS nueva e iniciar sesión en ella antes de confirmar el cambio. La dirección anterior sigue disponible durante la comprobación.

En móvil, **Topología** muestra el nombre de cada equipo y debajo su tipo y número. Al seleccionar un equipo se puede consultar el nombre completo y su ruta. Se ajustan los avisos de BACnet/IP, las descargas de certificados, los botones del historial y la presentación del resultado de las actualizaciones.

En **Registros**, la pestaña **Diagnóstico** conserva las líneas mientras se leen. Al marcar **Desplazamiento automático**, las entradas más recientes aparecen arriba. Al desmarcar la casilla se mantiene la posición y se puede descargar la lista que se está consultando.

## 1.1.0 publicada el 2027-01-01

### Instalación y compatibilidad

**El visor de la 1.0.0 no puede aplicar directamente la 1.1.0.** Solo admite el esquema 1 del catálogo de actualizaciones. En la 1.0.0, el paquete de actualización del Gateway tiene un límite de 128 MiB para la descarga y de 256 MiB para el contenido extraído.

En el [esquema 2](shared/protocol/software-updates.md#publicación), la firma cubre también el tamaño del contenido extraído del paquete del Gateway y el número de archivos. Antes de descargar y antes de detener los servicios se comprueba que haya espacio para instalar, recuperar la versión anterior y conservar las lecturas pendientes. Si falta espacio, se indica cuánto liberar y en qué volumen.

Para la [instalación inicial en Debian y Ubuntu](gateway/service/installer/README.md#instalación-nativa-en-pc) se prepara un paquete `.deb` para amd64 y otro para arm64. El bloque de instalación detecta el sistema y la arquitectura y comprueba la firma y la suma SHA-256 antes de solicitar permisos de administración. APT instala el paquete local y sus dependencias. Si se interrumpe el alta, se puede reanudar con el mismo paquete verificado. Este procedimiento no sirve para actualizar una instalación existente.

En la primera configuración de Raspberry Pi se puede preparar la radio LoRa antes de introducir el código de configuración. Si la pantalla de la radio ya muestra el código, se conserva su firmware. Cuando hace falta programarla, se exige confirmar el modelo y volver a conectar físicamente la misma placa al mismo puerto USB.

Las instalaciones nuevas incluyen el actualizador de la 1.1.0. El paquete de mantenimiento del actualizador nativo no proporciona una vía de migración desde la 1.0.0.

Las instalaciones del Gateway en Raspberry Pi, Linux nativo y Docker Compose utilizan `/opt/modulinkr/service/` para el servicio y `/opt/modulinkr/web/` para el visor. Los procedimientos de mantenimiento que hagan referencia a las rutas anteriores deben ajustarse a las nuevas.

### Actualizaciones

En **Configuración**, dentro de **Operación**, la pantalla **Actualizaciones** reúne el Servidor, el Gateway, la radio LoRa y los nodos. Desde allí se puede programar una actualización por red, actualizar un nodo por USB y consultar el progreso y el historial. El resultado de cada nodo distingue la espera de conexión de la falta de confirmación tras el envío.

### Configuración de nodos

El Gateway continúa las lecturas y los envíos por red al cerrar el editor. Desde la ficha del nodo o la campana se recuperan la vía utilizada y el resultado sin perder los cambios del borrador. El visor indica por separado si la configuración se entregó y si el nodo confirmó que la aplicó. Si falta la confirmación, se puede consultar el resultado antes de repetir el envío.

El nuevo firmware del nodo admite cambios por red si puede preservar por separado una copia USB pendiente. La lectura por red omite la clave LoRa y las credenciales del APN de NB-IoT. Al editar otros parámetros se mantienen los valores guardados en el nodo.

### Cuentas y permisos

Al crear una cuenta se abre su ficha y se informa por separado del alta y del envío del enlace de activación. Si falla el correo, se puede reenviar el enlace sin crear otra cuenta. Se pueden comparar los permisos del perfil con los efectivos de cada cuenta y gestionar el acceso a cada integración por separado. Las cuentas existentes conservan sus permisos efectivos.

### Consulta y ayuda

La portada de la Wiki identifica la edición. El índice y los enlaces de navegación utilizan un nombre breve en cada idioma. Los requisitos, los comandos y las descargas conservan la versión a la que se aplican.

Las gráficas del Servidor y del Gateway conservan los picos y los intervalos sin datos. Al tocar una lectura o situar el puntero sobre ella se muestran la hora y el valor con su unidad. En **Red LoRa** se distinguen los parámetros activos de los que se están editando. En **Servidor** se muestra el resultado de cada prueba junto a la conexión correspondiente.

Los iconos de las pestañas y de los accesos directos del visor coinciden con los de la web. Se corrige la alineación de las casillas junto a los campos de los formularios. **Ayuda** abre el inicio del manual en el idioma seleccionado, con el índice y el buscador. Los enlaces a artículos concretos mantienen su destino.

## 1.0.0 publicada el 2026-12-31

La [versión 1.0.0](https://github.com/sloaiza86/modulinkr/releases/tag/v1.0.0) incluye el Gateway, el visor, el Servidor y el firmware del nodo y de la radio LoRa. La [guía de instalación de la 1.0.0](https://github.com/sloaiza86/modulinkr/blob/v1.0.0/docs/help/installation/es.md) describe la imagen de Raspberry Pi, el archivo `gateway-linux.tar.gz` para Linux nativo y los paquetes de Docker Compose. En las tres modalidades se prepara la radio LoRa desde el asistente del Gateway antes de configurar la red.

Se recogen medidas Modbus y se transmiten por radio LoRa con respaldo celular opcional. El visor permite consultar el histórico, exportar datos, gestionar alarmas y operar los equipos según los permisos de la cuenta. La edición incluye la gestión de identidades, el acceso de aplicaciones externas, las copias de seguridad y la recuperación. La ayuda sin conexión está disponible en siete idiomas.
