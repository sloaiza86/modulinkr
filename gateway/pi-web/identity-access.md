# Acceso integrado de ModuLinkr

El Gateway presenta los formularios y utiliza Keycloak para comprobar la identidad de cada cuenta. El [servicio web](web_service.py) controla el acceso al espacio de trabajo. Las rutas de configuración inicial y recuperación tienen condiciones de acceso propias.

## Componentes y límites de confianza

[`keycloak_auth.py`](keycloak_auth.py) conserva Authorization Code con PKCE S256 y valida el ID token mediante RS256, emisor, destinatario, vigencia, sujeto, nonce y cliente autorizado. El cliente confidencial no dispone de permisos administrativos. El navegador recibe el paso del formulario y una cookie opaca; las cookies de Keycloak, continuaciones, verificador PKCE y tokens permanecen en el Gateway. El verificador y las continuaciones se descartan tras completar el intercambio.

La contraseña atraviesa el backend del Gateway porque el formulario permanece allí, según el requisito aprobado. No se incorpora Direct Grant, no se almacena la contraseña y no se convierte el Gateway en un proxy administrativo. El intercambio con Keycloak requiere HTTPS con validación del certificado. Las URL de continuación se limitan a las acciones nativas previstas del mismo emisor. Las redirecciones de proveedores corporativos no admitidas se rechazan.

[`server/keycloak/embedded`](../../server/keycloak/embedded/) contiene una extensión de representación de formularios y enlaces de correo para Keycloak 26.8.1. Se activa solo en un cliente marcado con `modulinkr.embedded_login=true` y una petición con `X-Modulinkr-Embedded-Login: 1`. Los demás clientes conservan el formulario nativo. La cabecera selecciona la representación, sin sustituir la autenticación del cliente ni los autenticadores nativos. Las plantillas desconocidas fallan de forma cerrada. Esta extensión depende de clases internas de Keycloak; cada actualización requiere repetir las comprobaciones.

## Formularios y sesión

La tarjeta existente muestra credenciales, TOTP, elección de factor, código de recuperación y las acciones iniciales que indique Keycloak. El cambio de contraseña temporal, el alta de la app con QR y clave manual y la custodia de códigos permanecen dentro de ModuLinkr. La ampliación de gestión de cuentas conecta las pantallas administrativas y la recuperación de contraseña descritas en [user-management.md](../../server/user-management.md).

[`identity_session.py`](identity_session.py) mantiene como máximo 128 sesiones y transacciones en memoria, en un solo proceso del servicio. La transacción pendiente caduca a los diez minutos y admite como máximo 30 envíos. No equivale a una política central de bloqueo de cuentas o limitación por dirección IP; esa política sigue pendiente de acordar y comprobar.

La sesión autenticada caduca por defecto a los 1800 segundos sin actividad humana y a los 28800 segundos totales. Ambos valores se configuran por instalación. Las consultas de API y los sondeos automáticos no modifican la actividad. La GUI comunica eventos de entrada reales con frecuencia limitada. El reinicio del Gateway invalida sus sesiones locales; no se persisten tokens en disco ni en el almacenamiento del navegador. No se admite ejecutar varios workers independientes con este almacén en memoria.

La renovación consulta Keycloak como máximo cada 60 segundos de uso, o antes si se aproxima la caducidad del ID token. La pérdida del rol permitido, el rechazo de renovación o un fallo de comunicación en esa comprobación invalidan la sesión local. El plazo se evalúa en la siguiente petición protegida; no existe una revocación instantánea por notificación del proveedor. Los streams del journal repiten la comprobación y terminan al detectar la caducidad. La adquisición y el transporte de telemetría no dependen de esta sesión humana.

El cierre explícito elimina primero la sesión local y solicita RP-Initiated Logout con el ID token de la sesión asociada. Se verifica el retorno y el estado en el servidor, sin enviar al navegador a Keycloak. La prueba nativa comprueba que otra sesión del usuario sigue válida. Si falta confirmación central se informa en ModuLinkr; si ni siquiera se confirma la petición al Gateway, el cierre no se presenta como completado y permite reintentar. La caducidad local y el reinicio no se presentan como cierre global del proveedor.

La ampliación admite `modulinkr-admin` y `modulinkr-user`. La API de la VM verifica la identidad humana y obtiene los permisos efectivos del perfil y sus excepciones. Cada operación protegida del Gateway consulta esa autoridad; una pérdida de sesión o privilegios invalida el acceso correspondiente. El nombre o el correo no conceden privilegios. El rol `modulinkr-2fa-required` refleja la regla más estricta de instalación, perfil y cuenta.

## API del Gateway

[`identity_api.py`](identity_api.py) publica contratos JSON del mismo origen, sin tokens ni continuaciones. Todas las respuestas de estado utilizan `Cache-Control: no-store`. Las operaciones de acceso requieren origen HTTPS exacto y un token CSRF ligado a la sesión del navegador. Las escrituras de las API existentes requieren origen válido y sesión verificada, conservando sus confirmaciones específicas. El actor de cuarentena exige la identidad comprobada y mantiene la vinculación de la revisión a la cookie de sesión.

| Ruta | Operación |
| --- | --- |
| `GET /auth/session` | Consultar el paso y obtener el token CSRF de la sesión |
| `POST /auth/start` | Iniciar una transacción con credenciales |
| `POST /auth/step` | Enviar el paso pendiente |
| `POST /auth/reset` | Descartar una transacción pendiente y volver al acceso |
| `POST /auth/activity` | Registrar actividad humana sin exceder el máximo total |
| `POST /auth/logout` | Cerrar la sesión local y solicitar el cierre central asociado |

La petición `GET /logout` sirve la página desde la que se solicita el cierre de sesión mediante un `POST` protegido. Las cookies utilizan `HttpOnly`, `Secure` y `SameSite=Strict`. Se requiere una configuración de identidad válida y una compilación completa de la interfaz para acceder al espacio de trabajo.
## Preparación del cliente

El [instalador de Keycloak](../../server/keycloak/README.md) incorpora las acciones `embedded` y `gateway-client`. La primera prepara el proveedor de formularios. La segunda crea un cliente confidencial por Gateway, limita la redirección y el retorno de cierre al origen HTTPS autorizado y exige PKCE. Se conserva el secreto al repetir la preparación del mismo cliente.

El Gateway utiliza el archivo indicado en `MODULINKR_IDENTITY_CONFIG`. Su configuración incluye el emisor, el identificador de cliente, el secreto, el origen público, los plazos de sesión y, cuando se necesita, el certificado de la autoridad de confianza. Solo debe tener acceso al secreto la cuenta del servicio. Los registros de acceso se mantienen libres de URL de autorización y de los datos utilizados para cerrar la sesión.

## Gestión y recuperación de cuentas

`/api/identity` conserva en el Gateway el token humano y lo transmite a `/api/v1/identity` mediante la conexión mTLS existente. La credencial administrativa permanece en la VM. `/auth/security/step` reautentica para las acciones personales; `/auth/recovery/session`, `/auth/recovery/request` y `/auth/recovery/step` mantienen la recuperación dentro de la GUI con cookie separada, origen exacto y CSRF.

Las instrucciones ordinarias de Keycloak no se presentan como errores de formulario. Se validan las continuaciones de acciones y los retornos de reautenticación. La recuperación no intercambia el enlace por una sesión autenticada; el usuario vuelve a iniciar sesión después de cambiar la contraseña. Los códigos de recuperación conservan su uso único. La activación del cliente de administración, la instalación y los límites actuales se describen en [user-management.md](../../server/user-management.md).

## Comprobaciones

Las [pruebas de sesión](tests/test_identity_session.py) verifican los pasos de la autenticación y sus plazos. Las [pruebas de la API](tests/test_identity_api.py) y de [pérdida de conexión](tests/test_identity_outage.py) cubren la respuesta del Gateway. El [ensayo de integración con Keycloak](../../server/keycloak/embedded_validation/README.md) requiere un servicio de identidad aislado. La verificación de una instalación incluye el acceso con sus propios certificados, los permisos, el segundo factor cuando corresponda y el cierre de la sesión.
