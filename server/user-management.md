# Gestión de cuentas de ModuLinkr

La API de la VM administra las cuentas de Keycloak y conserva los perfiles, las preferencias y las fotografías de ModuLinkr. El Gateway presenta las pantallas autorizadas y transmite la identidad humana a través de su conexión mTLS. Las credenciales técnicas de administración permanecen en la VM.

## Administración y cuenta personal

La gestión de usuarios se reserva al administrador. Los perfiles y las excepciones individuales no pueden conceder ese permiso a otras cuentas. La exigencia de un segundo factor se evalúa por separado y prevalece la regla más estricta.

El [apartado de usuarios y permisos del manual](../docs/help/manual/es.md#13-administrar-usuarios-y-permisos) describe el alta manual y por correo, la edición de cuentas y la recuperación del acceso. La gestión incluye la activación y desactivación de cuentas, el restablecimiento administrativo de la contraseña y el cierre de sesiones. [`Users46.jsx`](../gateway/pi-web/frontend/src/interface/settings/Users46.jsx) reúne la gestión de usuarios, perfiles y política de acceso. Desde Mi cuenta, en [`Account46.jsx`](../gateway/pi-web/frontend/src/interface/settings/Account46.jsx), el titular gestiona sus datos, fotografía, preferencias y factores de autenticación. La contraseña y los factores propios utilizan los autenticadores nativos de Keycloak. La recuperación por correo conserva el formulario dentro de ModuLinkr.

Al confirmar el alta se consulta el resultado de la misma solicitud. Si la cuenta se ha creado, se abre su ficha. El envío del enlace de activación tiene su propio resultado. Si falla, se puede reenviar el enlace sin crear otra cuenta. Cuando aún se desconoce el resultado del alta, **Consultar estado** permite recuperarlo sin repetir la operación.

## Frontera administrativa

La API exige el certificado del Gateway y un token de acceso del usuario con firma, emisor, audiencia, cliente, instalación y vigencia válidos. Se comprueba además que la cuenta esté habilitada y que su sesión central continúe activa. El navegador no recibe ese token ni el secreto de administración. Las operaciones del Gateway consultan los permisos efectivos; la presentación de un botón no constituye autorización.

Los usuarios y sus credenciales permanecen en Keycloak. Una base SQLite privada de la VM conserva perfiles, excepciones, políticas, preferencias y fotografías. Sus transacciones serializan las modificaciones y comprueban una revisión antes de guardar, evitando sobrescrituras y la retirada simultánea del último administrador. Las operaciones remotas fallidas no se presentan como completadas. El envío por correo es una etapa posterior al alta y su reintento conserva la identidad creada.

Las fotografías se validan y decodifican en el servidor y no se interpretan como HTML o SVG. Los datos propios utilizan una lista cerrada de campos; no admiten perfil, permisos, activación ni política de seguridad. La dirección de correo y el móvil son contactos, no pruebas de propiedad. Su modificación no concede privilegios.

## Permisos y sesiones

El [catálogo de permisos](api/user_policy.py) agrupa las operaciones por función. En **Usuarios y acceso** se comparan los perfiles y se consultan los permisos efectivos de cada cuenta. Las excepciones individuales permiten conceder o retirar operaciones delegables. Las cuentas anteriores conservan sus permisos efectivos al actualizar. La verificación en dos pasos se evalúa por separado.

La exportación requiere acceso a las lecturas. Para ejecutar diagnósticos avanzados o gestionar alarmas se necesita también el permiso de consulta de esa función. Quien tenga permiso para crear copias puede descargar las que genere durante la misma sesión. El administrador puede consultar todas las copias guardadas.

Cada integración tiene sus propios permisos. La consulta del servicio es necesaria para las demás acciones. En MQTT externo y MCP se distingue entre cambiar el estado del servicio, seleccionar puntos y gestionar credenciales. PostgreSQL externo solo admite consultas y se activa al crear el primer cliente. [MQTT externo](external-mqtt.md), [MCP](external-mcp.md) y [PostgreSQL externo](query-access.md) describen las condiciones para conceder y revocar cada acceso.

Solo el administrador puede autorizar escrituras externas o volver a activar un servicio que las conserve. También se reservan al administrador la restauración de copias, la configuración de SMTP, la gestión de usuarios y perfiles, las políticas de seguridad y el restablecimiento del sistema. El permiso para escribir desde el visor es independiente de las escrituras externas.

[`user_permissions.py`](../gateway/pi-web/user_permissions.py) relaciona las rutas del Gateway con sus permisos. Una ruta desconocida no queda autorizada por omisión. El envío de configuración completa de un nodo exige `nodes.configure` y `lora.configure`, porque el contrato actual transmite ambos conjuntos de parámetros. Los sondeos no renuevan la actividad humana. Los límites iniciales son 30 minutos de inactividad y 8 horas de sesión. La política central sustituye esos valores en la siguiente petición autenticada.

Una modificación administrativa de cuenta cierra sus sesiones centrales. Cambiar una política o un perfil sincroniza los roles de 2FA y cierra las sesiones de las cuentas del ámbito.

## Recuperación y seguridad personal

El alta manual asigna una contraseña temporal que Keycloak obliga a sustituir. Con SMTP se envía una acción nativa con vigencia de 15 min. Un proveedor de correo adapta exclusivamente el enlace de clientes ModuLinkr registrados para que abra la GUI del Gateway. El token firmado viaja en el fragmento de la URL, se retira de la barra al comenzar y se consume en el backend. No crea por sí mismo una sesión autenticada de ModuLinkr. Los enlaces repetidos o caducados se rechazan.

La invitación verifica la dirección y permite elegir la contraseña. Una cuenta ya operativa puede solicitar la verificación de su dirección guardada desde Mi cuenta. Al cambiar la dirección, el estado vuelve a pendiente y Keycloak rechaza un enlace anterior que indique otra dirección. La recuperación pública devuelve una respuesta genérica y solo envía enlaces a direcciones verificadas. Se limita a 20 solicitudes por hora y origen y a 20 por hora e instalación. El restablecimiento con una contraseña temporal permanece disponible desde Usuarios.

Los correos de la GUI usan la configuración SMTP de la instalación en la VM. La extensión conserva las plantillas y la validación de Keycloak. La API autoriza la entrega local para el destinatario de la operación mediante un permiso en memoria que caduca y se consume una vez. Las credenciales SMTP quedan en el almacén de la API. La presencia de configuración permite solicitar un envío y la entrega se registra cuando el servidor SMTP acepta el mensaje. Un error de invitación conserva la cuenta y permite reintentar sin recrearla. [Keycloak, validación de acciones por correo](https://github.com/keycloak/keycloak/blob/26.8.1/services/src/main/java/org/keycloak/authentication/actiontoken/execactions/ExecuteActionsActionTokenHandler.java).

Mi cuenta reautentica al titular para cambiar contraseña, registrar o sustituir TOTP, generar códigos o retirar 2FA opcional. La sustitución elimina el factor anterior después de comprobar el nuevo. Retirar el segundo factor opcional elimina también los códigos de recuperación. Ninguna de esas acciones permite retirar el 2FA exigido por instalación, perfil o cuenta. El restablecimiento administrativo de contraseña conserva los factores.

## Historial de seguridad

La consulta administrativa reúne el registro local de ModuLinkr y los eventos de Keycloak para el cliente OIDC vinculado al Gateway. El Gateway y la API comprueban la autoridad de la cuenta administradora. La API devuelve los cien eventos más recientes, con su fecha, acción, fuente e identificadores opacos de cuenta. Indica si hay más registros y si la fuente de acceso está desactivada o no responde. Los cambios administrativos se conservan cuando falla esa fuente.

Las acciones nuevas quedan asociadas a su instalación. Las filas previamente registradas conservan su contenido y se muestran cuando existe una sola instalación en la configuración de gestión. El evento de cambio de permisos se registra cuando cambia el perfil, sus excepciones o la exigencia de segundo factor de la cuenta editada.

En un ámbito nuevo se habilita la captura de inicios de sesión, actualizaciones de credenciales y restablecimientos, con sus resultados de error y treinta días de retención. Se respeta la retención existente. El cliente técnico recibe permiso de consulta y la preparación privilegiada conserva la escritura de la política de captura. [Configuración de auditoría de Keycloak](https://www.keycloak.org/docs/26.8.1/server_admin/#_events).

## Preparación de la gestión de cuentas

La acción `management` de [`install_keycloak.sh`](install_keycloak.sh) prepara el cliente técnico, los roles y el enlace entre el cliente del Gateway y la instalación mTLS vigente. Exige un único identificador de instalación activo en el registro de certificados; si hay más de uno, se detiene para evitar una asociación inferida. Añade el atributo de móvil, la audiencia y la identificación de instalación del token y el retorno de recuperación registrado. Repetir `gateway-client` conserva esas propiedades y el secreto existente.

El secreto técnico se guarda en `/etc/modulinkr/user-management.json`, con modo `0600` y propietario `modulinkr-api`. La preparación no reinicia la API. `management --smtp` requiere terminal interactivo y solicita servidor, puerto, remitente, cifrado y, cuando corresponda, usuario y contraseña sin eco. La configuración se conserva en Keycloak, no en el repositorio. La API incorpora las dependencias PyJWT, Pillow y phonenumbers.

La gestión de cuentas requiere la extensión de formularios y correo de Keycloak, el cliente técnico, la API y los componentes de acceso del Gateway. La copia de seguridad debe incluir tanto la base privada `users.sqlite` como la base de Keycloak.

## Solicitudes y permisos

El Gateway comprueba el origen y la protección CSRF de las solicitudes de modificación en [`user_management_api.py`](../gateway/pi-web/user_management_api.py). La API del Servidor recibe la identidad del Gateway y el token de la sesión humana en [`user_routes.py`](api/user_routes.py). Las reglas de autorización se definen en [`user_policy.py`](api/user_policy.py) y la persistencia se gestiona en [`user_store.py`](api/user_store.py). Las preferencias se guardan por cuenta sin modificar automáticamente la apariencia global ni la zona horaria de la instalación.

## Consulta mínima de autorización

La consulta de permisos se separa de la ficha de la cuenta. Para autorizar una lectura de telemetría se consultan la cuenta, los roles y las sesiones. Se omiten los contactos, la fotografía, las credenciales y la disponibilidad de SMTP.

`GET /api/v1/identity/access`, con operationId `identity_access`, devuelve revisión, permisos efectivos, condición administrativa y política de sesión. El Gateway utiliza esa operación en `current_access`. Las vistas de cuentas conservan `identity/me` e `identity/users`. La consulta mínima sigue comprobando certificado del Gateway, token humano, instalación, firma, vigencia, cuenta habilitada, roles, sesión central y política de 2FA en cada petición. No se añade caché de permisos ni se amplía el tiempo de revocación.

Las [pruebas de gestión](api/tests/test_user_management.py) y las [pruebas del Gateway](../gateway/pi-web/tests/test_user_management_api.py) comprueban la autorización, el aislamiento de las sesiones y el rechazo de solicitudes de modificación sin origen válido o sin protección CSRF.

## Indisponibilidad durante la renovación

Un fallo de conexión, una respuesta HTTP 429 o una respuesta HTTP 5xx de Keycloak durante la renovación bloquean la petición. El Gateway devuelve HTTP 503 y conserva la sesión. La consulta de claves comprueba también el estado HTTP antes de interpretar el contenido. Si se rechaza el token de renovación, la firma es inválida o se revoca la cuenta, se cierra la sesión.

El siguiente acceso vuelve a comprobar renovación y permisos centrales. No se devuelve una autorización anterior durante el fallo, no se actualiza la actividad humana ni se amplían los límites de inactividad y duración máxima. El registro contiene únicamente el tipo de fallo y códigos internos, sin tokens, cookies ni respuestas del proveedor.

Las [pruebas de sesión](../gateway/pi-web/tests/test_identity_session.py) comprueban la recuperación tras un fallo del proveedor, la revocación posterior y la respuesta HTTP 503 sin sustituir la cookie por una sesión nueva.
