# Diseño funcional de ModuLinkr

Se utiliza ModuLinkr para identificar equipos, consultar mediciones y operar dispositivos Modbus a través de una red de campo. Se necesita saber de qué equipo procede cada dato, cuándo se capturó y qué sucedió con cada orden, incluso si la comunicación se interrumpe.

Los requisitos y criterios de aceptación corresponden a la revisión consultada. Las pruebas relacionadas con cada requisito cubren aspectos concretos. La aceptación de una instalación completa exige comprobar el recorrido en su entorno.

## Actores y permisos iniciales

| Actor | Alcance de partida |
|---|---|
| Administrador | Configuración, equipos, acceso, operación y mantenimiento. Se exige segundo factor. |
| Operación | Los permisos de Consulta y, además, el envío de escrituras, el reinicio de nodos y la confirmación de avisos. |
| Consulta | Consulta de lecturas, históricos, alarmas, diagnósticos y estado de las integraciones. Exportación de datos. |
| Aplicación externa | Se limita al servicio, la identidad y los puntos que se hayan autorizado. |
| Equipo | Se identifica como nodo, Gateway o Servidor. Su identidad no permite iniciar una sesión humana. |

Solo el administrador gestiona las cuentas. Puede ajustar los permisos de una cuenta sin modificar el perfil que comparte con otras. La política global, la cuenta o el perfil pueden exigir el segundo factor. La [política del Servidor](../../server/api/user_policy.py) define las operaciones disponibles y el [control del Gateway](../../gateway/web/user_permissions.py) las relaciona con cada solicitud.

## Recorridos principales

Para poner en servicio una instalación se prepara el anfitrión, se comprueba su identidad, se vincula el Servidor y se activa la primera cuenta. A continuación se da de alta un nodo, se define un punto y se contrasta su primera lectura. Los requisitos DF-01 a DF-07 describen las condiciones de acceso, configuración y recepción.

Durante la operación se consulta la fecha de la muestra antes de actuar. Una orden puede quedar pendiente mientras llegan otras lecturas. El histórico, las alarmas y los clientes externos utilizan la identidad del punto y su configuración. Los requisitos DF-08 a DF-14 cubren la operación y la consulta desde otras herramientas.

Para mantener el sistema se identifica la versión en uso, se conserva una copia recuperable y se determina el efecto de la intervención. Después se comprueban el acceso, la continuidad de las medidas y las operaciones en curso. Los requisitos DF-15 a DF-18 incluyen el uso del visor durante estas tareas.

## Datos y criterios comunes de aceptación

La dirección operativa permite localizar el equipo y la identidad física permite distinguirlo de otro que use el mismo número. Una medición se interpreta con el punto, la configuración, la fecha de captura, el valor, la unidad y el estado. Una orden requiere además el origen, el destino, la acción solicitada y el resultado conocido. Se conservan las diferencias entre un intento, una confirmación y un efecto observado.

La continuidad se evalúa cotejando muestras y operaciones en origen y destino. Se comprueba que el transporte y los reintentos no introduzcan pérdidas, duplicados ni resultados falsos. Para evaluar el rendimiento se registra la carga, el intervalo de observación y el efecto sobre la captura, la consulta o el control. Una demora aislada no demuestra una pérdida de servicio.

El funcionamiento degradado se hace visible. Cuando falta un servicio se identifica qué operación queda pendiente, qué información sigue disponible y cómo se puede recuperar. La confidencialidad, el acceso con privilegios mínimos, la recuperación y el uso mediante teclado y pantalla táctil se comprueban en los recorridos afectados.

## Requisitos verificables

### DF-01. Activar el sistema

Se parte de un Gateway nuevo o de una copia. Se acredita la posesión del código de configuración, se comprueba la conexión y se instala el Servidor o se vincula uno ya existente. Al vincular un Servidor existente se utiliza el perfil preparado para ese Gateway y esa dirección. Se conserva la identidad del Servidor. [Cada despliegue admite un solo Gateway](../adr/014-single-gateway.md). Se comprueban las huellas antes de entregar credenciales. La activación requiere la cuenta inicial y su segundo factor.

En la [instalación inicial en Debian o Ubuntu](../../gateway/service/installer/README.md#instalación-nativa-en-pc) se descarga el instalador por HTTPS desde GitHub Releases. El instalador incluye la clave pública del catálogo y selecciona el paquete `.deb` de la última versión estable según la arquitectura, amd64 o arm64. Antes de solicitar permisos de administración, verifica la firma de la lista de sumas y la suma SHA-256 del paquete. Para elegir una versión concreta se ofrece la instalación manual con una clave de confianza obtenida por un canal independiente. APT instala el paquete y sus dependencias. Si se detectan varios puertos USB, se pide identificar el de la radio LoRa. Tras el arranque de los servicios se muestran en la terminal privada la dirección de acceso, la huella TLS y el código de configuración.

En equipos Linux con Docker Compose, el mismo instalador acepta `--docker`. Verifica el paquete para la arquitectura detectada antes de cargar las imágenes. Si hay varias radios o direcciones IPv4, pide identificar el puerto o la dirección que corresponde al Gateway. Configura los contenedores y el servicio de actualizaciones. Comprueba el acceso de comunicaciones al dispositivo, el acceso HTTPS al visor y el estado del servicio de actualizaciones. La terminal privada muestra la dirección del asistente, la huella y el código. Una instalación interrumpida solo se reanuda con el mismo paquete y las imágenes verificadas.

Antes de desbloquear una Raspberry Pi nueva, la opción **Preparar la radio LoRa** permite utilizar la imagen incluida en la instalación. Se comprueba el modelo y se pide confirmar que se puede sustituir el contenido de la placa. Una vez comprobado el arranque, el código se puede consultar en la pantalla de la radio LoRa o por HDMI. La huella TLS se comprueba en la consola o por un canal de confianza independiente. El código y las credenciales se mantienen fuera de las respuestas de red.

En Raspberry Pi, Linux nativo y Docker Compose se [prepara la radio LoRa](../adr/015-heltec-setup.md) después de desbloquear el Gateway y antes de configurar la red LoRa. Se admite una placa nueva o una que ya tenga el firmware. Si se necesita programar la placa, se exige confirmar el modelo y el puerto. El Gateway aporta la imagen.

**Criterio de aceptación**

En Linux nativo y Docker Compose, interrumpir la descarga inicial, alterar la firma y modificar el paquete por separado. Comprobar que el proceso se detiene antes de solicitar permisos. Probar la detección sin placa y con varios puertos. Interrumpir el alta y reanudarla con el mismo paquete verificado. Comprobar que se rechaza otro paquete durante la reanudación y que se conservan la identidad, las claves, los datos y la configuración de una instalación existente.

Comprobar que se conserva el firmware de una radio LoRa operativa y que una solicitud de red sin intervención física, una identificación dudosa, un cambio de placa o varios dispositivos posibles impiden la escritura. Comprobar que la opción de preparación previa deja de estar disponible al desbloquear el asistente. Mantener el paso posterior de comprobación de la radio LoRa en las tres modalidades.

Comprobar que una radio LoRa sin respuesta no se programa por el mero hecho de conectarla. Cancelar la confirmación y comprobar que se conserva el firmware. Tras confirmar una escritura, solo se permite continuar cuando la radio LoRa responde con la versión esperada. Si la versión instalada ya coincide o es posterior, se conserva. La restauración también requiere preparar la radio LoRa y confirmar la variante física.

Interrumpir la puesta en marcha antes de la activación. Al volver, el equipo sigue pendiente o permite recuperar el proceso. Una huella incorrecta impide confiar en el destino. Si falta el perfil de vinculación o la dirección del Servidor no coincide, se interrumpe la vinculación antes de usar las credenciales. Tras la activación se exige inicio de sesión.

**Pruebas relacionadas**

[test_native_pc.py](../../gateway/service/installer/tests/test_native_pc.py), [test_setup_api.py](../../gateway/web/tests/test_setup_api.py), [test_setup_first_radio.py](../../gateway/web/tests/test_setup_first_radio.py), [test_radio_gateway_update.py](../../gateway/web/tests/test_radio_gateway_update.py), [test_setup_installation.py](../../gateway/web/tests/test_setup_installation.py), [test_initial_admin.py](../../server/api/tests/test_initial_admin.py).

**Pendiente de validación integral**

Comprobar la puesta en marcha con una radio LoRa física en cada plataforma y verificar por separado el alta inicial y la restauración de una copia.

### DF-02. Aplicar permisos a cada solicitud

Una sesión identifica a una persona. Se aplican los permisos del perfil y los ajustes de la cuenta en el visor, el Gateway y el Servidor, también al solicitar una operación mediante Lirki. Al ampliar el catálogo se conservan los permisos efectivos de las cuentas existentes. Los nuevos permisos predeterminados se aplican a las altas. En la ficha se comparan los permisos efectivos con los del perfil.

Se reserva al administrador la restauración de copias, la configuración de SMTP, la gestión de usuarios y perfiles, las políticas de seguridad y el restablecimiento del sistema. Solo el administrador puede autorizar escrituras externas. Estos permisos no se pueden delegar en una cuenta sin privilegios de administración. Las modificaciones de los permisos quedan registradas en la auditoría.

Con el permiso de creación de copias se pueden listar y descargar las copias creadas en la misma sesión. El administrador conserva el acceso a todas las copias guardadas. Se comprueban de nuevo los permisos al ejecutar una actualización programada. La sesión puede caducar por inactividad o por duración máxima. El cierre y la desactivación de la cuenta invalidan su uso posterior.

**Criterio de aceptación**

Comparar los permisos efectivos de una cuenta existente antes y después de la actualización. Comprobar que dar acceso a una integración no lo concede en las demás. Una cuenta nueva con el perfil Consulta puede leer una medida permitida. Si solicita una escritura directamente o mediante Lirki, se deniega sin enviar la orden. Al retirar un permiso, se rechaza la siguiente operación que lo requiera. Una sesión cerrada no vuelve a autorizar peticiones.

**Pruebas relacionadas**

[test_identity_session.py](../../gateway/web/tests/test_identity_session.py), [test_user_permissions.py](../../gateway/web/tests/test_user_permissions.py), [test_user_management.py](../../server/api/tests/test_user_management.py).

**Pendiente de validación integral**

Contrastar caducidad y revocación en dos navegadores.

### DF-03. Gestionar cuentas y acceso

Se crea la cuenta con una contraseña temporal o mediante un enlace de activación. Se abre la ficha por el identificador de la cuenta, aunque el directorio cambie las mayúsculas del nombre. Se informa por separado del resultado del alta y del envío. Si falla el correo, se puede reenviar el enlace a la misma cuenta. Si se rechaza el alta, se indica el motivo conocido.

Si falta la confirmación, se consulta la solicitud original. Mientras la cuenta no figure en el directorio, se muestra el alta pendiente y se puede consultar de nuevo su estado. No se puede eliminar la cuenta propia, la inicial ni la del último administrador activo.

El administrador puede cambiar la dirección HTTPS del visor desde **Estado del sistema**. Se distingue la dirección configurada de la que se está utilizando. Se puede proponer el dominio ya abierto si está autorizado y difiere de la dirección configurada. El dominio y el certificado deben estar preparados. Tras comprobar el destino, el mismo administrador vuelve a iniciar sesión en la dirección propuesta y confirma el cambio. Hasta entonces se puede cancelar desde cualquiera de las dos direcciones. Se conserva el acceso por las IP de administración de la red local y la VPN. La operación no cambia el nombre ni la IP del equipo ni la dirección del Servidor.

Al abrir la integración MCP y después de confirmar el cambio, se compara la dirección del visor registrada en el Servidor con la del Gateway cuando el Servidor facilita ese dato. Si difieren, se avisa antes de autorizar el acceso. Si se ha abierto el visor por un dominio y sigue configurada una IP privada, se advierte que la autorización puede fallar fuera de la red local o de la VPN.

**Criterio de aceptación**

Comprobar el alta con contraseña temporal, el envío del enlace, el fallo del correo y el rechazo del alta. Repetir la pulsación, retrasar la aparición de la cuenta en el directorio y reenviar una invitación fallida sin duplicar la cuenta. Al eliminar una cuenta admisible, se conservan las mediciones y la actividad y se retira su acceso.

Probar un certificado sin confianza, un destino distinto y una interrupción. Repetir el cambio desde un dominio ya abierto. Comprobar que una sesión anterior a la verificación no permite confirmar y que se puede cancelar desde la dirección propuesta. Verificar los retornos de inicio, cierre y recuperación de contraseña en la dirección nueva, la retirada de la anterior salvo que sea una IP de administración y la conservación de la cuenta y sus permisos. Contrastar el aviso de MCP con un destino distinto, uno coincidente y un Servidor que omite el campo.

**Pruebas relacionadas**

[test_identity_mail.py](../../server/api/tests/test_identity_mail.py), [test_user_management_api.py](../../gateway/web/tests/test_user_management_api.py), [test_lirki_cleanup.py](../../gateway/web/tests/test_lirki_cleanup.py), [test_viewer_address.py](../../gateway/web/tests/test_viewer_address.py), [viewer-address.test.mjs](../../gateway/web/frontend/tests/viewer-address.test.mjs), [test_integration_api.py](../../gateway/web/tests/test_integration_api.py), [test_viewer_binding.py](../../server/api/tests/test_viewer_binding.py).

**Pendiente de validación integral**

Contrastar envío, recepción, caducidad del enlace y recuperación con el servicio de correo elegido.

### DF-04. Identificar y sustituir equipos

Se asocia la identidad física del equipo a su dirección operativa. Una coincidencia de número por sí sola no acredita una sustitución. Los datos con identidad dudosa quedan separados hasta que se resuelve la incidencia.

**Criterio de aceptación**

Presentar dos identidades con el mismo número. La segunda no debe reescribir el historial de la primera. Comprobar qué identidad queda activa tras resolver la sustitución.

**Pruebas relacionadas**

[test_physical_identity.py](../../gateway/service/tests/test_physical_identity.py), [test_identity_quarantine.py](../../gateway/web/tests/test_identity_quarantine.py), [test_physical_ingest.py](../../server/consumer/tests/test_physical_ingest.py).

**Pendiente de validación integral**

Comprobar el intercambio físico con dos equipos de ensayo.

### DF-05. Configurar nodos y puntos Modbus

Se prepara el catálogo con el dispositivo, la dirección, el tipo, la escala y la unidad. El borrador local, el envío y la configuración confirmada son estados distintos. Una lectura de comprobación permite contrastar la interpretación del registro.

El Gateway selecciona la vía de comunicación y mantiene el [seguimiento de las lecturas y los envíos por red](../../shared/protocol/node-config.md#seguimiento-por-red) al salir del editor. Desde la ficha del nodo o la campana se recuperan la operación, la vía utilizada y el resultado sin sobrescribir el borrador. Se registra la entrega de la configuración. Solo se indica que se ha aplicado cuando el nodo lo confirma tras el arranque. Si falta la respuesta, se consulta la misma operación antes de repetir el envío.

La lectura por red omite la clave LoRa y las credenciales del APN de NB-IoT. Al editar otros parámetros se mantienen los valores guardados en el nodo. Para sustituir la clave LoRa en la red se programa un cambio coordinado. Para borrar las credenciales del APN o comprobar el contenido completo de una copia se utiliza USB.

Con el firmware de nodo 1.1.0 se admite un cambio por red si la copia USB pendiente se puede conservar por separado. En caso contrario se rechaza el cambio. Si la copia ya está registrada en el Gateway y se dispone de una clave de recuperación activa, se puede confirmar su recepción durante un envío posterior.

**Criterio de aceptación**

Cerrar el editor durante una lectura y recuperar el resultado sin perder las modificaciones locales. Comprobar que la ausencia de credenciales en la lectura no se presenta como un fallo. Rechazar una configuración inválida. Una solicitud que aún espera confirmación no debe aparecer como aplicada. Con escala 0,1 y sin desplazamiento, el registro 215 se presenta como 21,5.

**Pruebas relacionadas**

[test_config_validation.py](../../nodo/tests/test_config_validation.py), [test_node_config_outbox.py](../../gateway/service/tests/test_node_config_outbox.py), [test_config_responses.py](../../gateway/service/tests/test_config_responses.py), [node-operations.test.mjs](../../gateway/web/frontend/tests/node-operations.test.mjs), [test_mesh_config_api.py](../../gateway/web/tests/test_mesh_config_api.py), [test_usb_config_receipt.py](../../nodo/tests/test_usb_config_receipt.py).

**Pendiente de validación integral**

Contrastar las escalas contra un instrumento conocido y verificar la configuración tras reiniciar.

### DF-06. Transportar mediciones

El nodo transmite por radio LoRa directamente o a través de repetidores. Un supernodo con módem puede usar NB-IoT y prestar esa conexión a vecinos autorizados. Se separa la actividad del enlace de la recepción y persistencia de una muestra.

**Criterio de aceptación**

Recibir de nuevo una muestra por otra ruta. No se debe contar dos veces. Una trama de actividad sin lectura no modifica la hora de captura.

**Pruebas relacionadas**

[test_mesh_beacon.py](../../nodo/tests/test_mesh_beacon.py), [test_mqtt_storage_receipt.py](../../nodo/tests/test_mqtt_storage_receipt.py), [test_register_reassembly.py](../../gateway/service/tests/test_register_reassembly.py), [test_physical_ingest.py](../../server/consumer/tests/test_physical_ingest.py).

**Pendiente de validación integral**

Interrumpir y recuperar los enlaces en una red de prueba. Contrastar las muestras de origen y destino.

### DF-07. Consultar la red y localizar incidencias

El resumen y la ficha del nodo distinguen actividad, última lectura válida y resultado Modbus. En **Topología** se muestran las rutas observadas. En móvil se identifica cada nodo por el nombre, el tipo y el número. Si no tiene nombre propio, se muestra una sola vez el tipo y el número. Al seleccionarlo se consulta el nombre completo y su ruta. El mapa utiliza la ubicación que se haya configurado.

**Criterio de aceptación**

Si una consulta falla tras un valor válido, la interfaz permite reconocer el fallo y no atribuye la hora nueva al valor anterior. Un equipo sin coordenadas no debe aparecer en una posición inventada. Comprobar la identificación de dos nodos con nombres largos y el acceso al detalle de cada uno en móvil.

**Pruebas relacionadas**

[reading-availability.test.mjs](../../gateway/web/frontend/tests/reading-availability.test.mjs), [topology-layout.test.mjs](../../gateway/web/frontend/tests/topology-layout.test.mjs), [test_locations.py](../../server/api/tests/test_locations.py).

**Pendiente de validación integral**

Contrastar las rutas mostradas con los equipos y la cobertura reales.

### DF-08. Ejecutar órdenes

Se comprueban el destino, el permiso y los límites. El envío varía según el control. Una escritura que exige confirmación se detiene antes del envío hasta que se acepte. Las solicitudes en curso y las respuestas se correlacionan con la operación.

**Criterio de aceptación**

Rechazar un valor fuera de rango y una cuenta sin permiso. Si la respuesta se pierde, la interfaz permite distinguir una orden sin confirmar de una ejecución confirmada. No se deduce el efecto físico de la mera aceptación.

**Pruebas relacionadas**

[test_command_api.py](../../gateway/web/tests/test_command_api.py), [test_modbus_commands.py](../../gateway/service/tests/test_modbus_commands.py), [write-history.test.mjs](../../gateway/web/frontend/tests/write-history.test.mjs).

**Pendiente de validación integral**

Verificar el efecto en una carga segura de ensayo antes de repetir una orden incierta.

### DF-09. Conservar y consultar el histórico

Se eligen puntos e intervalo de tiempo. La hora de captura y la unidad acompañan a la medida. Se distinguen las fuentes disponibles, el intervalo sin datos y el valor cero. Las escrituras se consultan por separado. Una vista guardada conserva la selección en el navegador.

**Criterio de aceptación**

Consultar un periodo con un cero, un hueco y una muestra retrasada. El hueco permanece vacío y la muestra se sitúa por su fecha de captura. Comprobar el cambio de día en la zona horaria elegida.

**Pruebas relacionadas**

[test_history_gaps.py](../../gateway/web/tests/test_history_gaps.py), [history-source-segments.test.mjs](../../gateway/web/frontend/tests/history-source-segments.test.mjs), [history-rendering.test.mjs](../../gateway/web/frontend/tests/history-rendering.test.mjs).

**Pendiente de validación integral**

Comparar el recorrido completo desde el nodo hasta el Servidor tras una desconexión prolongada.

### DF-10. Exportar resultados

Se exportan medidas y escrituras en archivos CSV separados según la selección. Se respeta el intervalo solicitado, se conservan unidades y fechas y se requiere acceso a los datos.

**Criterio de aceptación**

Comparar los registros de cada descarga con su selección. Sin escrituras en la tabla no se ofrece su descarga. Un error de consulta no se presenta como archivo correcto.

**Pruebas relacionadas**

[test_csv_export.py](../../server/api/tests/test_csv_export.py), [history-csv.test.mjs](../../gateway/web/frontend/tests/history-csv.test.mjs).

**Pendiente de validación integral**

Abrir las descargas en los navegadores de escritorio y móvil admitidos.

### DF-11. Evaluar alarmas y notificar

Se definen la fuente, la condición y al menos un destinatario verificado. El episodio se abre al cumplirse la regla y se registra su recuperación cuando corresponde. El envío de correo tiene resultado propio. Confirmar una notificación no corrige la causa.

**Criterio de aceptación**

Atravesar el umbral y recuperar la condición normal. Comprobar el mismo episodio en el histórico incluso si falla SMTP. Un reinicio durante el episodio no crea una segunda apertura.

**Pruebas relacionadas**

[test_alarm_sources.py](../../server/api/tests/test_alarm_sources.py), [test_alarm_store.py](../../server/api/tests/test_alarm_store.py), [test_alarm_mail.py](../../server/api/tests/test_alarm_mail.py), [test_alarm_api.py](../../gateway/web/tests/test_alarm_api.py).

**Pendiente de validación integral**

Verificar en un buzón controlado la entrega y los reintentos ante un fallo real de correo.

### DF-12. Publicar puntos por BACnet/IP

Se eligen interfaces y puntos en el Gateway. Una lectura publicada y una escritura habilitada se autorizan por separado. Si se limita por dirección IPv4, se exige al menos una dirección válida para las escrituras.

**Criterio de aceptación**

En la interfaz seleccionada se descubre el objeto publicado y se excluye el deshabilitado. Se deniega una escritura procedente de una dirección fuera de la lista cuando la restricción está activa.

**Pruebas relacionadas**

[test_bacnet_points.py](../../gateway/service/tests/test_bacnet_points.py), [test_bacnet_service.py](../../gateway/service/tests/test_bacnet_service.py), [test_bacnet_api.py](../../gateway/web/tests/test_bacnet_api.py).

**Pendiente de validación integral**

Verificar descubrimiento y operación con un cliente independiente en la misma red.

### DF-13. Delegar acceso a otras aplicaciones

Los permisos de BACnet/IP, MQTT externo, PostgreSQL externo y MCP se conceden por separado. Para operar sobre un servicio se necesita consultar su estado. El permiso de activación solo permite activar y desactivar el servicio. Si se conservan escrituras autorizadas, solo el administrador puede reactivarlo. En PostgreSQL externo se habilita el acceso al crear el primer cliente y se exige el permiso de gestión de accesos y credenciales.

En MQTT externo y MCP se autoriza el acceso por cliente y punto. Para seleccionar puntos al crear un cliente se requieren los permisos de configuración y gestión de accesos. La autorización de escrituras externas es independiente del envío de escrituras desde el visor.

Las lecturas y las escrituras se agrupan por número de nodo en listas independientes. Si solo hay un nodo, se muestra abierto. Si hay varios, se pueden desplegar a la vez. Al buscar se abren los grupos con coincidencias. Al borrar la búsqueda se recuperan los grupos que estaban abiertos y se conserva la selección actual. **Seleccionar todas** incluye los grupos cerrados. **Seleccionar resultados** afecta solo a las coincidencias. Cada lista admite hasta 256 puntos.

En [MQTT externo](../../server/external-mqtt.md) se anticipa el identificador de cliente. Los nuevos temas legibles se asignan al crear el acceso. Distinguen el nodo y el ID del punto aunque se repita su nombre visible. Las suscripciones se conservan al renombrar un equipo. Los accesos anteriores mantienen sus credenciales y sus temas.

En [MCP](../../server/external-mcp.md) se conecta un asistente compatible desde el enlace del servicio, se registra una aplicación desde el visor o se crea un acceso para una automatización. El registro no concede acceso a las mediciones. Se eligen las lecturas, el histórico y las órdenes autorizadas. Se puede consultar la última actividad de cada acceso y revocarlo por separado.

En [PostgreSQL](../../server/query-access.md) se usa una clave SSH existente o se genera en el navegador. El usuario guarda la clave privada en el ordenador desde el que se conectará. Solo se envía al Servidor la parte pública. La ficha muestra los datos de conexión a PostgreSQL y al túnel SSH, la huella y una consulta de las últimas mediciones. La herramienta solo puede consultar las cuatro vistas autorizadas.

**Criterio de aceptación**

Suscribirse a un tema breve y a uno del formato anterior con sus respectivos clientes. Comprobar que se conserva cada tema al renombrar el nodo. En MCP, autorizar la consulta de temperatura y denegar otra medición, el histórico y una orden. Tras la revocación se debe impedir la consulta. En PostgreSQL se rechazan la escritura y el acceso a las tablas de origen. Verificar que revocar un acceso cierra su túnel y conserva los demás.

**Pruebas relacionadas**

[test_external_mqtt.py](../../server/api/tests/test_external_mqtt.py), [test_external_mcp.py](../../server/api/tests/test_external_mcp.py), [test_mcp_keycloak.py](../../server/api/tests/test_mcp_keycloak.py), [test_postgres_queries.py](../../server/api/tests/test_postgres_queries.py), [test_query_access.py](../../server/api/tests/test_query_access.py), [test_mcp_registration.py](../../server/api/tests/test_mcp_registration.py), [database-access.test.mjs](../../gateway/web/frontend/tests/database-access.test.mjs).

**Pendiente de validación integral**

Contrastar la conexión y la revocación con los clientes externos utilizados en cada instalación, incluidos el asistente y un cliente de PostgreSQL con túnel SSH.

### DF-14. Consultar la ayuda y usar Lirki

Al cambiar de idioma en la Wiki se mantiene el tema y, en la guía de instalación, el método elegido. La portada identifica la edición. Los artículos y las guías permiten volver al índice del idioma seleccionado. Los enlaces de descarga corresponden a esa edición.

**Ayuda** abre el inicio del manual instalado en el idioma seleccionado. En escritorio se muestran el índice y la primera página. En móvil se abre el índice. En ambos casos se puede buscar en el manual. Al volver a entrar por **Ayuda** se descartan el capítulo y la búsqueda anteriores. Se conserva el acceso directo a los artículos y a la ayuda de cada paso del asistente.

El lector permite buscar, abrir capítulos, ampliar imágenes y volver al resultado en los siete idiomas. La consulta del manual no requiere conexión al proveedor de IA. Si se configura la API, Lirki puede enviar la consulta y su contexto al proveedor. Analizar un PDF implica transferir el archivo. Se advierte del posible coste.

**Criterio de aceptación**

Abrir **Ayuda** desde dos pantallas distintas y comprobar que se muestra el inicio. Verificar que un enlace a un artículo abre ese artículo. Con la conexión externa deshabilitada se puede seguir leyendo el manual. Sin permiso para el dato, la conversación no debe devolverlo. Una propuesta de operación que requiere confirmación no se ejecuta al mostrarla.

**Pruebas relacionadas**

[help.test.mjs](../../gateway/web/frontend/tests/help.test.mjs), [test_ai_settings.py](../../gateway/web/tests/test_ai_settings.py), [test_lirki_workflow.py](../../gateway/web/tests/test_lirki_workflow.py), [test_lirki.py](../../gateway/web/tests/test_lirki.py).

**Pendiente de validación integral**

Revisar las traducciones con hablantes y validar la correspondencia de la ayuda con los paquetes instalados.

### DF-15. Mantener y actualizar equipos

Se consulta el catálogo, se comprueba la compatibilidad, se verifica el paquete y se instala en el destino previsto. La descarga, la aplicación y la confirmación de arranque tienen resultados distintos. Al programar firmware se identifica el equipo y se advierte de la interrupción de las lecturas.

En **Configuración**, dentro de **Operación**, la pantalla **Actualizaciones** reúne el Servidor, el Gateway, la radio LoRa y los nodos. Se muestran las operaciones en curso y las programadas. **Descargar** prepara el paquete. **Instalar** requiere otra confirmación. La conexión y el puerto de la radio LoRa se configuran en **Red ModuLinkr**.

En **Nodos** se puede elegir **Por red** o **Por USB**. Por red se seleccionan los nodos y el horario y se guarda el borrador o se programa la actualización. El Gateway elige la vía de envío. **Ver progreso** distingue **Esperando conexión** de **Sin confirmar**. Solo se cuenta como actualizado el nodo que confirma el arranque. El historial permite consultar las campañas archivadas.

En un banco aislado habilitado expresamente, al reservar la radio se puede superar el límite de tiempo de transmisión durante el horario elegido. La reserva pausa las mediciones de toda la red LoRa, incluso en los nodos que no se actualizan. Se avisa del intervalo sin lecturas antes de confirmar la programación. Se conservan las muestras pendientes. Al retirar la reserva se desmarca y deshabilita esta opción. La instalación automática se elige por separado.

Si el Gateway no puede verificar el firmware de los nodos, se bloquea la instalación y se indica que el archivo puede estar dañado o firmado con otra clave. Se conserva la comprobación de la imagen en cada nodo.

Por USB se comprueban la identidad y las versiones del nodo conectado. Antes de conectar el cable se indica que se desconecte la fuente externa de la base si la tiene. Durante la actualización se pide mantener el cable conectado y la pestaña abierta. Si el navegador no admite USB, se muestra la alternativa por red cuando los permisos lo permiten.

En **Actualizaciones** se instala primero el paquete del Servidor y se comprueba que recibe lecturas antes de continuar con el Gateway. Si hace falta otro instalador, el equipo lo obtiene del mismo paquete firmado, comprueba su arranque y continúa con la solicitud original. Se conservan el horario y los permisos. Una renovación del Servidor no obliga a renovar el instalador del Gateway.

Si falla la preparación, se conserva el producto instalado y se muestra el resultado en el visor. Se mantiene disponible el instalador anterior. Si la operación alcanzó una migración de datos, se comprueba su compatibilidad antes de restaurar la versión anterior. El [contrato de actualización](../../shared/protocol/software-updates.md#instalación-desde-el-visor) recoge los controles de integridad, el alcance de la recuperación y el mantenimiento de versiones anteriores.

El [catálogo de actualizaciones](../../shared/protocol/software-updates.md#publicación) con esquema 2 incluye en la firma el tamaño de la descarga del Gateway, el tamaño del contenido extraído y el número de archivos. Si los valores reales no coinciden con los firmados, se descarta el paquete. El visor de la 1.0.0 solo admite el esquema 1 y no puede aplicar directamente la 1.1.0.

**Criterio de aceptación**

Después de la activación se comprueba que el servicio y el visor arrancan desde las rutas nuevas y que ninguna unidad activa depende de los directorios anteriores. Si se requiere un retorno compatible, se verifica que las unidades vuelven a utilizar las rutas de la versión recuperada y que se conservan la identidad, los ajustes y las lecturas pendientes.

Volver a una campaña desde el historial y contrastar el resultado individual de cada nodo. Rechazar paquetes con destino equivocado, firma incorrecta o contenido alterado. Una descarga completa no acredita que el firmware esté en ejecución. Comprobar la versión después del arranque.

Antes de descargar la actualización del Gateway y antes de detener los servicios, comprobar que haya espacio para instalar, recuperar la versión anterior y conservar las lecturas. Si falta espacio, indicar el volumen y la cantidad que se debe liberar. Mantener activos los servicios y conservar las lecturas pendientes. Se comprueba con [volúmenes y datos de ensayo](../../tools/tests/test_update_space.py).

**Pruebas relacionadas**

[test_update_nodes.py](../../tools/tests/test_update_nodes.py), [test_update_radio.py](../../tools/tests/test_update_radio.py), [test_update_distribution.py](../../tools/tests/test_update_distribution.py), [test_firmware_flash_guards.py](../../gateway/web/tests/test_firmware_flash_guards.py), [test_rollback_recovery.py](../../gateway/service/tests/test_rollback_recovery.py).

**Pendiente de validación integral**

Validar actualización y retorno por plataforma y modelo, incluidas las transferencias por USB y por radio LoRa.

### DF-16. Guardar copias y recuperar el servicio

Se identifica el origen de la copia y el equipo que se va a recuperar. Los cambios de nodos pendientes de sincronización requieren una copia cifrada del Gateway. La recuperación del Servidor exige conservar por separado su huella. Antes de reemplazar un estado se comprueba la identidad de destino.

**Criterio de aceptación**

Rechazar una copia alterada o destinada a otro equipo. Tras una restauración autorizada en un entorno aislado se contrastan identidad, configuración, mediciones, operaciones y acceso.

**Pruebas relacionadas**

[test_backup_store.py](../../gateway/web/tests/test_backup_store.py), [test_setup_backup_restore.py](../../gateway/web/tests/test_setup_backup_restore.py), [test_backup_snapshot.py](../../gateway/service/tests/test_backup_snapshot.py), [test_equipment_recovery_checkpoint.py](../../server/api/tests/test_equipment_recovery_checkpoint.py).

**Pendiente de validación integral**

Completar el arranque desde la copia en un equipo de sustitución y comparar el último dato confirmado.

### DF-17. Diagnosticar y recuperar fallos

En las gráficas de recursos del Gateway y del Servidor se conservan los picos, los cortes y las muestras aisladas. Al tocar la línea o situar el puntero sobre ella se muestran la hora y el valor con su unidad.

En **Red LoRa** se distinguen la región y la frecuencia en uso de los valores en edición. En **Servidor** se muestran el destino y el estado de cada conexión. En **MQTT interno** y **API del histórico** se consultan el avance y el resultado de cada prueba junto a la acción correspondiente.

La [dirección del Servidor](../adr/019-server-address.md) se configura una vez. Se utiliza para MQTT, la API del histórico, la identidad, MCP y el acceso SSH a PostgreSQL. El visor conserva su propia dirección. Al cambiar la del Servidor, se comprueban el destino y el certificado antes de ofrecer la confirmación. Se muestran los nodos y clientes que pueden necesitar un ajuste y se advierte si la lista está incompleta. Si falla la transición, se recupera la dirección anterior.

La vista del sistema separa servicios, comunicaciones y almacenamiento. Los eventos de actividad y el diagnóstico se conservan con fines distintos. Si falla una escritura local se controla la transacción antes de reutilizar la conexión.

En **Registros**, la pestaña **Diagnóstico** conserva las líneas visibles mientras se leen. Al activar **Desplazamiento automático**, las entradas nuevas aparecen al principio. Al desactivarlo se conserva la posición de lectura. La búsqueda y la descarga corresponden a los registros mostrados.

**Criterio de aceptación**

Comparar una gráfica y su vista ampliada con una serie que contenga un pico, un corte y una lectura aislada. Verificar que la curva se interrumpe donde faltan datos. Tras una interrupción, comprobar la integridad de la base y que no se confirma trabajo incompleto. Determinar por el diagnóstico qué servicio falló sin exponer credenciales. Comprobar que una respuesta recibida después de desactivar el desplazamiento automático conserva las líneas visibles y la posición de lectura.

**Pruebas relacionadas**

[test_storage_recovery.py](../../gateway/service/tests/test_storage_recovery.py), [test_sqlite_contention.py](../../gateway/service/tests/test_sqlite_contention.py), [test_sqlite_recovery.py](../../server/consumer/tests/test_sqlite_recovery.py), [test_operational_events.py](../../gateway/web/tests/test_operational_events.py).

**Pendiente de validación integral**

Contrastar la recuperación de cada servicio después de un reinicio de la plataforma.

### DF-18. Utilizar el visor en escritorio y móvil

Se puede navegar entre red, detalle, histórico, configuración y ayuda. Los iconos de las pestañas se adaptan al tema del navegador. Los permisos siguen vigentes al cambiar tamaño, idioma o tema. La información esencial debe poder leerse y las acciones deben poder completarse sin depender de pasar el puntero por encima.

**Criterio de aceptación**

Repetir una consulta, una exportación y la vuelta desde ayuda con teclado y en pantalla táctil. Comprobar el foco, los mensajes y el acceso a las opciones que queden fuera del área visible. Revisar la alineación de las casillas con los campos y selectores contiguos. En móvil se comprueba la alineación de los avisos de BACnet/IP, las acciones de descarga de certificados, los botones del historial y los resultados de actualización con mensajes de varias líneas.

**Pruebas relacionadas**

[workspace-navigation.test.mjs](../../gateway/web/frontend/tests/workspace-navigation.test.mjs), [interface-preferences.test.mjs](../../gateway/web/frontend/tests/interface-preferences.test.mjs), [help.test.mjs](../../gateway/web/frontend/tests/help.test.mjs).

**Pendiente de validación integral**

Comprobar la interacción y el teclado virtual en dispositivos reales.

## Alcance de esta edición

Las pruebas de integración con hardware, fallos de alimentación, instalación y recuperación dependen de la plataforma, el modelo y la revisión utilizados. Se mantiene la distinción entre el código disponible, un paquete generado, una versión firmada y una versión validada. Se documenta el estado de cada publicación en el [historial de cambios](../../CHANGELOG.md).

Los pasos para realizar las tareas figuran en la [ayuda](../help/README.md). La [arquitectura](../../ARCHITECTURE.md) describe los componentes y los [registros de decisión](../adr/README.md) explican los criterios que han determinado su diseño.
