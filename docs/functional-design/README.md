# Diseño funcional de ModuLinkr

Se utiliza ModuLinkr para identificar equipos, consultar mediciones y operar dispositivos Modbus a través de una red de campo. Se necesita saber de qué equipo procede cada dato, cuándo se capturó y qué sucedió con cada orden, incluso si la comunicación se interrumpe.

Se describe el comportamiento de la base de código 1.0.0. La descripción se ha reconstruido a partir de la implementación, los manuales y las decisiones técnicas. La existencia de una prueba de componente indica dónde se contrasta una parte del requisito. La aceptación de una instalación completa exige además comprobar el recorrido en su entorno.

## Actores y permisos iniciales

| Actor | Alcance de partida |
|---|---|
| Administrador | Configuración, equipos, acceso, operación y mantenimiento. Se exige segundo factor. |
| Operación | Los permisos de Consulta y, además, el envío de escrituras, el reinicio de nodos y la confirmación de avisos. |
| Consulta | Consulta de lecturas, históricos, alarmas, diagnósticos y estado de las integraciones. Exportación de datos. |
| Aplicación externa | Se limita al servicio, la identidad y los puntos que se hayan autorizado. |
| Equipo | Se identifica como nodo, Gateway o Servidor. Su identidad no permite iniciar una sesión humana. |

En una cuenta sin privilegios de administración se aplican las excepciones del perfil. La gestión de usuarios se reserva a la administración. La política global, la cuenta o el perfil pueden exigir el segundo factor. La [política del Servidor](../../server/api/user_policy.py) define las operaciones disponibles y el [control del Gateway](../../gateway/pi-web/user_permissions.py) las relaciona con cada solicitud.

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

En Raspberry Pi, Linux nativo y Docker Compose se [prepara la Heltec](../adr/015-heltec-setup.md) después de desbloquear el Gateway y antes de configurar la red LoRa. Se admite una placa nueva o una que ya tenga el firmware. Si se necesita programar la placa, se exige confirmar el modelo y el puerto. El Gateway aporta la imagen.

**Criterio de aceptación**

Comprobar que una radio sin respuesta no se programa por el mero hecho de conectarla. Cancelar la confirmación y comprobar que se conserva el firmware. Tras confirmar una escritura, solo se permite continuar cuando la radio responde con la versión esperada. Si la versión instalada ya coincide o es posterior, se conserva. La restauración también requiere preparar la radio y confirmar la variante física.

Interrumpir la puesta en marcha antes de la activación. Al volver, el equipo sigue pendiente o permite recuperar el proceso. Una huella incorrecta impide confiar en el destino. Si falta el perfil de vinculación o la dirección del Servidor no coincide, se interrumpe la vinculación antes de usar las credenciales. Tras la activación se exige inicio de sesión.

**Pruebas relacionadas**

[test_setup_api.py](../../gateway/pi-web/tests/test_setup_api.py), [test_radio_gateway_update.py](../../gateway/pi-web/tests/test_radio_gateway_update.py), [test_setup_installation.py](../../gateway/pi-web/tests/test_setup_installation.py), [test_initial_admin.py](../../server/api/tests/test_initial_admin.py).

**Pendiente de validación integral**

Probar cada instalador desde un equipo vacío, con y sin una instalación previa.

### DF-02. Aplicar permisos a cada solicitud

Una sesión identifica a una persona. Se aplican el perfil y las excepciones de la cuenta en el visor, el Gateway y el Servidor, también al solicitar una operación mediante Lirki. Al ampliar el catálogo se conservan los permisos efectivos de las cuentas existentes. Los nuevos permisos predeterminados se aplican a las altas. En la ficha se comparan los permisos efectivos con los del perfil.

Se reserva al administrador la restauración de copias, la configuración de SMTP, la gestión de usuarios y perfiles, las políticas de seguridad y el restablecimiento del sistema. Solo el administrador puede autorizar escrituras externas. Estas acciones no admiten excepciones individuales. Las modificaciones de los permisos quedan registradas en la auditoría.

Con el permiso de creación de copias se pueden listar y descargar las copias creadas en la misma sesión. El administrador conserva el acceso a todas las copias guardadas. Se comprueban de nuevo los permisos al ejecutar una actualización programada. La sesión puede caducar por inactividad o por duración máxima. El cierre y la desactivación de la cuenta invalidan su uso posterior.

**Criterio de aceptación**

Una cuenta de Consulta puede leer una medida permitida. Si solicita una escritura directamente o mediante Lirki, se deniega sin enviar la orden. Al retirar un permiso, se rechaza la siguiente operación que lo requiera. Una sesión cerrada no vuelve a autorizar peticiones.

**Pruebas relacionadas**

[test_identity_session.py](../../gateway/pi-web/tests/test_identity_session.py), [test_user_permissions.py](../../gateway/pi-web/tests/test_user_permissions.py), [test_user_management.py](../../server/api/tests/test_user_management.py).

**Pendiente de validación integral**

Contrastar caducidad y revocación en dos navegadores.

### DF-03. Gestionar cuentas y acceso

Se crea la cuenta con una contraseña temporal o mediante un enlace de activación. Se abre la ficha por el identificador de la cuenta, aunque el directorio cambie las mayúsculas del nombre. Se informa por separado del resultado del alta y del envío. Si falla el correo, se puede reenviar el enlace a la misma cuenta. Si se rechaza el alta, se indica el motivo conocido.

Si falta la confirmación, se consulta la solicitud original. Mientras la cuenta no figure en el directorio, se muestra el alta pendiente y se puede consultar de nuevo su estado. No se puede eliminar la cuenta propia, la inicial ni la del último administrador activo.

**Criterio de aceptación**

Comprobar el alta con contraseña temporal, el envío del enlace, el fallo del correo y el rechazo del alta. Repetir la pulsación, retrasar la aparición de la cuenta en el directorio y reenviar una invitación fallida sin duplicar la cuenta. Al eliminar una cuenta admisible, se conservan las mediciones y la actividad y se retira su acceso.

**Pruebas relacionadas**

[test_identity_mail.py](../../server/api/tests/test_identity_mail.py), [test_user_management_api.py](../../gateway/pi-web/tests/test_user_management_api.py), [test_lirki_cleanup.py](../../gateway/pi-web/tests/test_lirki_cleanup.py).

**Pendiente de validación integral**

Contrastar envío, recepción, caducidad del enlace y recuperación con el servicio de correo elegido.

### DF-04. Identificar y sustituir equipos

Se asocia la identidad física del equipo a su dirección operativa. Una coincidencia de número por sí sola no acredita una sustitución. Los datos con identidad dudosa quedan separados hasta que se resuelve la incidencia.

**Criterio de aceptación**

Presentar dos identidades con el mismo número. La segunda no debe reescribir el historial de la primera. Comprobar qué identidad queda activa tras resolver la sustitución.

**Pruebas relacionadas**

[test_physical_identity.py](../../gateway/pi-service/tests/test_physical_identity.py), [test_identity_quarantine.py](../../gateway/pi-web/tests/test_identity_quarantine.py), [test_physical_ingest.py](../../server/consumer/tests/test_physical_ingest.py).

**Pendiente de validación integral**

Comprobar el intercambio físico con dos equipos de ensayo.

### DF-05. Configurar nodos y puntos Modbus

Se prepara el catálogo con el dispositivo, la dirección, el tipo, la escala y la unidad. El borrador local, el envío y la configuración confirmada son estados distintos. Una lectura de comprobación permite contrastar la interpretación del registro.

La [configuración por red](../../shared/protocol/node-config.md#seguimiento-por-red) continúa en el Gateway al salir del editor. La ficha y la campana permiten recuperar la operación con la vía utilizada y su resultado. Se conserva el borrador modificado. Si falta la confirmación del envío se consulta la operación y se comparan los valores antes de repetirlo. La copia pendiente de una configuración por USB se conserva de forma independiente.

**Criterio de aceptación**

Rechazar una configuración inválida. Una solicitud que aún espera confirmación no debe aparecer como aplicada. Con escala 0,1 y sin desplazamiento, el registro 215 se presenta como 21,5.

**Pruebas relacionadas**

[test_config_validation.py](../../nodo/tests/test_config_validation.py), [test_node_config_outbox.py](../../gateway/pi-service/tests/test_node_config_outbox.py), [test_config_responses.py](../../gateway/pi-service/tests/test_config_responses.py), [test_mesh_config_api.py](../../gateway/pi-web/tests/test_mesh_config_api.py), [test_usb_config_receipt.py](../../nodo/tests/test_usb_config_receipt.py).

**Pendiente de validación integral**

Contrastar las escalas contra un instrumento conocido y verificar la configuración tras reiniciar.

### DF-06. Transportar mediciones

La radio del nodo envía por LoRa punto a punto, directamente o con repetidores. Un supernodo con módem puede usar NB-IoT y prestar esa conexión a vecinos autorizados. Se separa la actividad del enlace de la recepción y persistencia de una muestra.

**Criterio de aceptación**

Recibir de nuevo una muestra por otra ruta. No se debe contar dos veces. Una trama de actividad sin lectura no modifica la hora de captura.

**Pruebas relacionadas**

[test_mesh_beacon.py](../../nodo/tests/test_mesh_beacon.py), [test_mqtt_storage_receipt.py](../../nodo/tests/test_mqtt_storage_receipt.py), [test_register_reassembly.py](../../gateway/pi-service/tests/test_register_reassembly.py), [test_physical_ingest.py](../../server/consumer/tests/test_physical_ingest.py).

**Pendiente de validación integral**

Interrumpir y recuperar los enlaces en una red de prueba. Contrastar las muestras de origen y destino.

### DF-07. Consultar la red y localizar incidencias

El resumen y la ficha del nodo distinguen actividad, última lectura válida y resultado Modbus. La topología describe las rutas observadas. El mapa utiliza la ubicación que se haya configurado.

**Criterio de aceptación**

Si una consulta falla tras un valor válido, la interfaz permite reconocer el fallo y no atribuye la hora nueva al valor anterior. Un equipo sin coordenadas no debe aparecer en una posición inventada.

**Pruebas relacionadas**

[reading-availability.test.mjs](../../gateway/pi-web/frontend/tests/reading-availability.test.mjs), [topology-layout.test.mjs](../../gateway/pi-web/frontend/tests/topology-layout.test.mjs), [test_locations.py](../../server/api/tests/test_locations.py).

**Pendiente de validación integral**

Contrastar las rutas mostradas con los equipos y la cobertura reales.

### DF-08. Ejecutar órdenes

Se comprueban el destino, el permiso y los límites. El envío varía según el control. Una escritura que exige confirmación se detiene antes del envío hasta que se acepte. Las solicitudes en curso y las respuestas se correlacionan con la operación.

**Criterio de aceptación**

Rechazar un valor fuera de rango y una cuenta sin permiso. Si la respuesta se pierde, la interfaz permite distinguir una orden sin confirmar de una ejecución confirmada. No se deduce el efecto físico de la mera aceptación.

**Pruebas relacionadas**

[test_command_api.py](../../gateway/pi-web/tests/test_command_api.py), [test_modbus_commands.py](../../gateway/pi-service/tests/test_modbus_commands.py), [write-history.test.mjs](../../gateway/pi-web/frontend/tests/write-history.test.mjs).

**Pendiente de validación integral**

Verificar el efecto en una carga segura de ensayo antes de repetir una orden incierta.

### DF-09. Conservar y consultar el histórico

Se eligen puntos e intervalo de tiempo. La hora de captura y la unidad acompañan a la medida. Se distinguen las fuentes disponibles, el intervalo sin datos y el valor cero. Las escrituras se consultan por separado. Una vista guardada conserva la selección en el navegador.

**Criterio de aceptación**

Consultar un periodo con un cero, un hueco y una muestra retrasada. El hueco permanece vacío y la muestra se sitúa por su fecha de captura. Comprobar el cambio de día en la zona horaria elegida.

**Pruebas relacionadas**

[test_history_gaps.py](../../gateway/pi-web/tests/test_history_gaps.py), [history-source-segments.test.mjs](../../gateway/pi-web/frontend/tests/history-source-segments.test.mjs), [history-rendering.test.mjs](../../gateway/pi-web/frontend/tests/history-rendering.test.mjs).

**Pendiente de validación integral**

Comparar el recorrido completo desde el nodo hasta el Servidor tras una desconexión prolongada.

### DF-10. Exportar resultados

Se exportan medidas y escrituras en archivos CSV separados según la selección. Se respeta el intervalo solicitado, se conservan unidades y fechas y se requiere acceso a los datos.

**Criterio de aceptación**

Comparar los registros de cada descarga con su selección. Sin escrituras en la tabla no se ofrece su descarga. Un error de consulta no se presenta como archivo correcto.

**Pruebas relacionadas**

[test_csv_export.py](../../server/api/tests/test_csv_export.py), [history-csv.test.mjs](../../gateway/pi-web/frontend/tests/history-csv.test.mjs).

**Pendiente de validación integral**

Abrir las descargas en los navegadores de escritorio y móvil admitidos.

### DF-11. Evaluar alarmas y notificar

Se definen la fuente, la condición y al menos un destinatario verificado. El episodio se abre al cumplirse la regla y se registra su recuperación cuando corresponde. El envío de correo tiene resultado propio. Confirmar una notificación no corrige la causa.

**Criterio de aceptación**

Atravesar el umbral y recuperar la condición normal. Comprobar el mismo episodio en el histórico incluso si falla SMTP. Un reinicio durante el episodio no crea una segunda apertura.

**Pruebas relacionadas**

[test_alarm_sources.py](../../server/api/tests/test_alarm_sources.py), [test_alarm_store.py](../../server/api/tests/test_alarm_store.py), [test_alarm_mail.py](../../server/api/tests/test_alarm_mail.py), [test_alarm_api.py](../../gateway/pi-web/tests/test_alarm_api.py).

**Pendiente de validación integral**

Verificar en un buzón controlado la entrega y los reintentos ante un fallo real de correo.

### DF-12. Publicar puntos por BACnet/IP

Se eligen interfaces y puntos en el Gateway. Una lectura publicada y una escritura habilitada se autorizan por separado. Si se limita por dirección IPv4, se exige al menos una dirección válida para las escrituras.

**Criterio de aceptación**

En la interfaz seleccionada se descubre el objeto publicado y se excluye el deshabilitado. Se deniega una escritura procedente de una dirección fuera de la lista cuando la restricción está activa.

**Pruebas relacionadas**

[test_bacnet_points.py](../../gateway/pi-service/tests/test_bacnet_points.py), [test_bacnet_service.py](../../gateway/pi-service/tests/test_bacnet_service.py), [test_bacnet_api.py](../../gateway/pi-web/tests/test_bacnet_api.py).

**Pendiente de validación integral**

Verificar descubrimiento y operación con un cliente independiente en la misma red.

### DF-13. Delegar acceso a otras aplicaciones

Los permisos de BACnet/IP, MQTT externo, PostgreSQL externo y MCP se conceden por separado. Para operar sobre un servicio se necesita consultar su estado. El permiso de activación solo permite activar y desactivar el servicio. Si se conservan escrituras autorizadas, solo el administrador puede reactivarlo. En PostgreSQL externo se habilita el acceso al crear el primer cliente y se exige el permiso de gestión de accesos y credenciales.

MQTT externo y MCP limitan el acceso por cliente y punto. Para seleccionar puntos al crear un cliente se requieren los permisos de configuración y gestión de accesos. La autorización de escrituras externas es independiente del envío de escrituras desde el visor. El acceso de consulta de PostgreSQL solo expone las vistas permitidas. Se puede revocar cada cliente sin retirar a los demás.

**Criterio de aceptación**

Con un cliente de solo lectura, obtener un punto autorizado y rechazar un punto excluido y una orden. Tras la revocación se debe impedir la consulta. En PostgreSQL se rechaza el acceso directo a las tablas de origen.

**Pruebas relacionadas**

[test_external_mqtt.py](../../server/api/tests/test_external_mqtt.py), [test_external_mcp.py](../../server/api/tests/test_external_mcp.py), [test_mcp_keycloak.py](../../server/api/tests/test_mcp_keycloak.py), [test_postgres_queries.py](../../server/api/tests/test_postgres_queries.py), [test_query_access.py](../../server/api/tests/test_query_access.py).

**Pendiente de validación integral**

Contrastar la revocación con sesiones reales ya abiertas de cada cliente.

### DF-14. Consultar la ayuda y usar Lirki

El lector permite buscar, abrir capítulos, ampliar imágenes y volver al resultado en los siete idiomas. La consulta del manual no requiere conexión al proveedor de IA. Si se configura la API, Lirki puede enviar la consulta y su contexto al proveedor. Analizar un PDF implica transferir el archivo. Se advierte del posible coste.

**Criterio de aceptación**

Con la conexión externa deshabilitada se puede seguir leyendo el manual. Sin permiso para el dato, la conversación no debe devolverlo. Una propuesta de operación que requiere confirmación no se ejecuta al mostrarla.

**Pruebas relacionadas**

[help.test.mjs](../../gateway/pi-web/frontend/tests/help.test.mjs), [test_ai_settings.py](../../gateway/pi-web/tests/test_ai_settings.py), [test_lirki_workflow.py](../../gateway/pi-web/tests/test_lirki_workflow.py), [test_lirki.py](../../gateway/pi-web/tests/test_lirki.py).

**Pendiente de validación integral**

Revisar las traducciones con hablantes y validar la correspondencia de la ayuda con los paquetes instalados.

### DF-15. Mantener y actualizar equipos

Se consulta el catálogo, se comprueba la compatibilidad, se verifica el paquete y se instala en el destino previsto. La descarga, la aplicación y la confirmación de arranque tienen resultados distintos. Al programar firmware se identifica el equipo y se advierte de la interrupción de las lecturas.

**Criterio de aceptación**

Rechazar paquetes con destino equivocado, firma incorrecta o contenido alterado. Una descarga completa no acredita que el firmware esté en ejecución. Comprobar la versión después del arranque.

Antes de descargar la actualización del Gateway y antes de detener los servicios, comprobar que haya espacio para instalar, recuperar la versión anterior y conservar las lecturas. Si falta espacio, indicar el volumen y la cantidad que se debe liberar. Mantener activos los servicios y conservar las lecturas pendientes. Se comprueba con [volúmenes y datos de ensayo](../../tools/tests/test_update_space.py).

**Pruebas relacionadas**

[test_update_nodes.py](../../tools/tests/test_update_nodes.py), [test_update_radio.py](../../tools/tests/test_update_radio.py), [test_update_distribution.py](../../tools/tests/test_update_distribution.py), [test_firmware_flash_guards.py](../../gateway/pi-web/tests/test_firmware_flash_guards.py), [test_rollback_recovery.py](../../gateway/pi-service/tests/test_rollback_recovery.py).

**Pendiente de validación integral**

Validar actualización y retorno por plataforma y modelo, incluidos USB y radio.

### DF-16. Guardar copias y recuperar el servicio

Se identifica el origen de la copia y el equipo que se va a recuperar. Los cambios de nodos pendientes de sincronización requieren una copia cifrada del Gateway. La recuperación del Servidor exige conservar por separado su huella. Antes de reemplazar un estado se comprueba la identidad de destino.

**Criterio de aceptación**

Rechazar una copia alterada o destinada a otro equipo. Tras una restauración autorizada en un entorno aislado se contrastan identidad, configuración, mediciones, operaciones y acceso.

**Pruebas relacionadas**

[test_backup_store.py](../../gateway/pi-web/tests/test_backup_store.py), [test_setup_backup_restore.py](../../gateway/pi-web/tests/test_setup_backup_restore.py), [test_backup_snapshot.py](../../gateway/pi-service/tests/test_backup_snapshot.py), [test_equipment_recovery_checkpoint.py](../../server/api/tests/test_equipment_recovery_checkpoint.py).

**Pendiente de validación integral**

Completar el arranque desde la copia en un equipo de sustitución y comparar el último dato confirmado.

### DF-17. Diagnosticar y recuperar fallos

La vista del sistema separa servicios, comunicaciones y almacenamiento. Los eventos de actividad y el diagnóstico se conservan con fines distintos. Si falla una escritura local se controla la transacción antes de reutilizar la conexión.

**Criterio de aceptación**

Tras una interrupción, comprobar la integridad de la base y que no se confirma trabajo incompleto. Determinar por el diagnóstico qué servicio falló sin exponer credenciales.

**Pruebas relacionadas**

[test_storage_recovery.py](../../gateway/pi-service/tests/test_storage_recovery.py), [test_sqlite_contention.py](../../gateway/pi-service/tests/test_sqlite_contention.py), [test_sqlite_recovery.py](../../server/consumer/tests/test_sqlite_recovery.py), [test_operational_events.py](../../gateway/pi-web/tests/test_operational_events.py).

**Pendiente de validación integral**

Contrastar la recuperación de cada servicio después de un reinicio de la plataforma.

### DF-18. Utilizar el visor en escritorio y móvil

Se puede navegar entre red, detalle, histórico, configuración y ayuda. Los permisos siguen vigentes al cambiar tamaño, idioma o tema. La información esencial debe poder leerse y las acciones deben poder completarse sin depender de pasar el puntero por encima.

**Criterio de aceptación**

Repetir una consulta, una exportación y la vuelta desde ayuda con teclado y en pantalla táctil. Comprobar foco, controles, mensajes y opciones que queden fuera del área visible.

**Pruebas relacionadas**

[workspace-navigation.test.mjs](../../gateway/pi-web/frontend/tests/workspace-navigation.test.mjs), [interface-preferences.test.mjs](../../gateway/pi-web/frontend/tests/interface-preferences.test.mjs), [help.test.mjs](../../gateway/pi-web/frontend/tests/help.test.mjs).

**Pendiente de validación integral**

Comprobar la interacción y el teclado virtual en dispositivos reales.

## Alcance de esta edición

Las pruebas de integración con hardware, fallos de alimentación, instalación y recuperación dependen de la plataforma, el modelo y la revisión utilizados. Se mantiene la distinción entre el código disponible, un paquete generado, una versión firmada y una versión validada. Se documenta el estado de cada publicación en el [historial de cambios](../../CHANGELOG.md).

Los pasos para realizar las tareas figuran en la [ayuda](../help/README.md). La [arquitectura](../../ARCHITECTURE.md) describe los componentes y los [registros de decisión](../adr/README.md) explican los criterios que han determinado su diseño.
