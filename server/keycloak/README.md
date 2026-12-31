# Preparación de Keycloak

Este paquete contiene los metadatos de distribución, el preparador, el instalador, el activador nativo y la preparación del ámbito de Keycloak.

La versión que se instala se fija en [release.json](release.json). La instalación crea el ámbito de ModuLinkr. Se utiliza una cuenta administrativa inicial propia de cada instalación y se prevé la recuperación de acceso sin correo.

## Interfaz de preparación

[`../prepare_keycloak.sh`](../prepare_keycloak.sh) utiliza Python 3.9 o posterior y no requiere Java para comprobar o extraer la distribución. Las acciones se implementan en [`prepare.py`](prepare.py).

| Acción | Entrada | Resultado |
| --- | --- | --- |
| `release` | Sin parámetros adicionales | Metadatos fijados, sin acceso a Internet |
| `download` | `--archive` con destino externo al repositorio | Descarga HTTPS comprobada por tamaño y SHA-256 |
| `verify` | `--archive` con un archivo existente | Comprobación de tamaño y SHA-256 |
| `prepare` | `--archive` comprobado y `--output` nuevo | Runtime extraído y manifiesto `modulinkr-release.json` |

La salida es JSON con acciones y valores reales. Un fallo termina con código distinto de cero. Los errores de red no reproducen direcciones firmadas que puedan aparecer en excepciones del proveedor.

La descarga reutiliza un archivo existente únicamente si coincide con la distribución fijada. Una descarga incompleta no se publica como archivo válido. Se rechazan redirecciones a HTTP. La preparación utiliza una copia privada verificada y no reemplaza directorios existentes; esto evita mezclar el runtime con archivos de una preparación anterior. No se realizan actualizaciones de una instalación mediante esta herramienta.

La extracción conserva los archivos de licencia de la distribución, limita el tamaño expandido y el número de entradas y rechaza rutas fuera del directorio esperado, duplicados, enlaces y archivos especiales. No se conservan modos setuid, setgid o permisos de escritura para otros usuarios procedentes del archivo comprimido.

## Instalador local de la VM

[`../install_keycloak.sh`](../install_keycloak.sh) ejecuta [`installation.py`](installation.py). Requiere root para instalar en Ubuntu con systemd y un único clúster PostgreSQL activo compatible. `--check` comprueba los requisitos sin instalar ni exigir root. `--host` recibe el nombre DNS o IP destinado a HTTPS; si falta, se conserva el registrado o se solicita interactivamente. `--archive` permite aportar la distribución fijada; si falta, se descarga en la caché operativa con progreso real e integridad comprobada.

La comprobación inicial exige 768 MiB de memoria total, 256 MiB disponibles y 3 GiB libres en los sistemas de archivos de configuración, runtime y estado. Si la memoria total es inferior a 1536 MiB, también exige 1 GiB de swap libre. Son los mínimos del instalador. Para dimensionar el servicio se debe medir la carga prevista. Se detecta el puerto del clúster PostgreSQL y se seleccionan puertos libres en los intervalos 9080-9099 y 9180-9199 para HTTP y administración. Ambos listeners se limitan a `127.0.0.1`; el puerto 9000 de la CA no se utiliza.

Se instala `openjdk-21-jre-headless` desde los paquetes de Ubuntu y se fija su `JAVA_HOME` en la unidad y durante la preparación optimizada. La unidad utiliza la cuenta `modulinkr-keycloak`, un heap de 64-256 MiB, un límite de memoria de 640 MiB y un límite de swap de 768 MiB. El heap no representa toda la memoria del proceso. Se utilizan caché local y hasta tres conexiones a PostgreSQL para este banco de una sola instancia. Estos ajustes requieren medición con la carga real; no definen un dimensionamiento para todos los despliegues.

| Elemento | Ubicación operativa |
| --- | --- |
| Configuración y secreto de base | `/etc/modulinkr-keycloak/keycloak.conf` y `/etc/modulinkr-keycloak/runtime.env` |
| Credencial técnica temporal de preparación | `/etc/modulinkr-keycloak/bootstrap.json`, solo root |
| Credencial técnica de recuperación del ámbito | `/etc/modulinkr-keycloak/recovery.json`, solo root |
| Estado del ámbito y del administrador inicial | `/var/lib/modulinkr-keycloak/realm.json`, solo root, sin contraseña humana |
| Estado y datos | `/var/lib/modulinkr-keycloak` |
| Distribución y enlace de versión actual | `/opt/modulinkr/keycloak` |
| Caché de descarga | `/var/cache/modulinkr-keycloak` |
| Unidad nativa | `/etc/systemd/system/modulinkr-keycloak.service` |

La contraseña de base se genera en destino, permanece bajo root con modo `0600` y se entrega al servicio mediante su entorno protegido. No aparece en argumentos o salida del instalador. El rol y la base `modulinkr_identity` son propios de Keycloak. Se rechazan privilegios elevados y pertenencias a otros roles, se revoca acceso público a esa base y se fija la propiedad del esquema `public` para admitir también PostgreSQL 14. No se cambian listeners, `pg_hba.conf`, concesiones ni migraciones del histórico. El aislamiento efectivo respecto a permisos públicos y reglas de autenticación existentes debe verificarse en PostgreSQL real antes de la activación.

La repetición conserva contraseña, datos y runtime preparado. Un fallo de preparación conserva el estado necesario para reintentar y limpia la extracción incompleta. Se rechazan instalaciones ajenas, enlaces en rutas protegidas, configuraciones distintas, cambios de hostname o clúster y actualizaciones de versión. Un servicio activo o habilitado requiere un procedimiento de actualización y respaldo separado; no se detiene automáticamente.

El resultado `runtime_installed` con `activation=pending` significa que se han preparado archivos, cuenta, base y unidad. Esa operación no habilita ni arranca el servicio, no modifica Nginx y no crea el ámbito, clientes o administrador inicial de ModuLinkr.

## Activación y prueba nativas

[`activate.py`](activate.py) comprueba la instalación fijada, prepara una cuenta técnica temporal mediante `bootstrap-admin service`, inicia únicamente `modulinkr-keycloak.service`, espera el estado de salud `UP` y verifica acceso a la API administrativa. La credencial temporal se genera en la VM y permanece en `bootstrap.json` con modo `0600`; no aparece en argumentos ni salida. Se reutiliza al repetir la activación. Debe sustituirse por la administración permanente y retirarse cuando ese recorrido esté preparado. No representa al administrador humano de ModuLinkr ni resuelve su exigencia de 2FA.

La opción `--smoke-test` crea un ámbito con nombre aleatorio reservado a validación. Comprueba alta con contraseña temporal y acciones `UPDATE_PASSWORD` y `CONFIGURE_TOTP`, rechazo de una cuenta incompleta, emisión y renovación de tokens y rechazo del usuario desactivado. El ámbito se elimina al terminar, también si falla una comprobación posterior a su creación. Se completan los campos de perfil exigidos por Keycloak para la cuenta sintética. El ámbito permanente aplica el perfil opcional descrito a continuación, sin modificar esta evidencia histórica.

La prueba acredita persistencia de acciones y operaciones de API; no recorre el cambio de contraseña o la configuración de TOTP en un navegador. La emisión por contraseña directa se habilita solo en el cliente del ámbito temporal y no se utiliza como integración de ModuLinkr. El acceso previsto de la aplicación conserva Authorization Code con PKCE. No se configura SMTP ni se envían correos o SMS.

Tras superar las comprobaciones se habilita el arranque automático de la unidad. Los listeners y la API administrativa permanecen en loopback. Nginx y el acceso vigente del visor no se modifican. La integración con el instalador general sigue pendiente; la publicación HTTPS se comprueba en un despliegue posterior separado. La preparación del ámbito se ejecuta como una acción separada, después de activar el runtime.

## Ámbito permanente y administrador inicial

La acción `realm` de [`../install_keycloak.sh`](../install_keycloak.sh) ejecuta [`realm.py`](realm.py). Requiere root, el runtime fijado ya activo y la credencial técnica de arranque existente. Acepta `--admin-username`. Si falta, solicita el nombre. Se solicita correo opcional y contraseña temporal con confirmación, en una terminal interactiva y sin eco. El instalador no acepta la contraseña por argumento o entrada redirigida ni conserva una copia en archivos. Keycloak almacena su credencial. La entrega inicial se realiza físicamente.

El ámbito se crea deshabilitado durante la preparación, con registro público y recuperación por correo desactivados. Se mantiene `sslRequired=external`. El nombre de usuario es obligatorio; correo, nombre y apellidos son opcionales. Se conservan las validaciones de formato y los permisos de los atributos nativos. La ausencia de SMTP no marca el correo como verificado. La configuración y el alta por SMTP requieren otro bloque.

El rol propio `modulinkr-admin` identifica al administrador de la aplicación. No es un rol administrativo de Keycloak ni recibe permisos de `realm-management`. El control completo de ModuLinkr queda pendiente de integrar y comprobar en el backend; guardar este rol no protege los endpoints actuales ni cambia el acceso del visor.

La cuenta inicial recibe `UPDATE_PASSWORD`, `CONFIGURE_TOTP` y `CONFIGURE_RECOVERY_AUTHN_CODES`. El flujo propio de navegador admite TOTP y códigos de recuperación como alternativas de segundo factor. Si el administrador no dispone de ninguno, exige configurar TOTP. Un factor ya configurado también se exige a una cuenta sin el rol de administrador. Se bloquea el flujo de contraseña directa del ámbito para evitar que sustituya el recorrido de navegador. Los clientes de aplicación OIDC y la selección de permisos y 2FA por instalación, perfil y usuario no se implementan en este bloque.

Los códigos de recuperación se generan y presentan al titular mediante la acción nativa de Keycloak en su primer acceso. Se deben guardar fuera del proyecto. El instalador no los genera, imprime ni archiva. El cambio de contraseña, el registro de TOTP y el uso de un código en navegador siguen pendientes de prueba real con HTTPS ya disponible.

La preparación conserva un identificador de instalación y los identificadores del ámbito y usuario. Rechaza un ámbito ajeno y cambios de identidad, flujos o privilegios. Una repetición completada solo verifica la configuración; no restablece contraseñas, reimpone acciones ya completadas ni cambia factores. Un reintento incompleto reutiliza el usuario y el secreto técnico incluso si se perdió la respuesta de creación. No recrea un ámbito conocido que haya desaparecido ni regenera el secreto de un cliente existente. Si falla la comprobación final, se intenta dejar deshabilitado el ámbito y se conserva `preparing`. Un fallo de conexión durante esa deshabilitación requiere comprobar el estado antes del reintento.

La cuenta técnica `modulinkr-recovery` solo recibe `manage-users` y `view-users` del cliente `realm-management` del ámbito `modulinkr`, con alcance de token delimitado. Su secreto aleatorio permanece en `recovery.json` con modo `0600`, solo root. La preparación comprueba lectura del administrador con esa cuenta y rechazo de acceso al ámbito `master`. Aunque la herramienta solo recupera al administrador inicial, esta credencial permite gestionar usuarios del ámbito y requiere custodia administrativa. No se distribuye al Gateway o navegador ni sustituye la futura cuenta de servicio del backend.

Se conserva la cuenta temporal de arranque. El acceso técnico completo permanente de Keycloak, el primer acceso humano y la recuperación deben comprobarse antes de retirarla. La prueba local no acredita esa transición.

## Recuperación sin SMTP por SSH

La acción `recover` del instalador ejecuta [`recovery.py`](recovery.py) en una sesión administrativa de la VM. Solo utiliza la credencial local de recuperación, sin necesitar la cuenta temporal de arranque. Se verifica el identificador y rol del administrador inicial y se requiere escribir su nombre para confirmar que se ha verificado la identidad por un medio independiente. Escribir el nombre no constituye por sí solo esa verificación. La operación no reactiva cuentas deshabilitadas ni modifica roles.

| Operación | Comportamiento |
| --- | --- |
| `recover reset-password` | Solicita una contraseña temporal sin eco y exige cambiarla; conserva TOTP, códigos y otras acciones pendientes |
| `recover reset-mfa` | Conserva la contraseña, exige registrar de nuevo TOTP y códigos y retira únicamente las credenciales `otp` y `recovery-authn-codes` |

Se cierran las sesiones de Keycloak antes y después de cambiar credenciales. La recuperación de MFA registra primero las acciones obligatorias y después elimina los factores. Una interrupción puede dejar acciones o factores pendientes; se conserva la cuenta y se puede repetir la operación tras verificar el resultado. Si se pierden contraseña y segundo factor se requieren ambas operaciones. El cierre de sesiones de Keycloak no acredita revocación inmediata de un token ya emitido o de la sesión actual del visor, cuya integración sigue pendiente.

La recuperación por SSH requiere que Keycloak y sus archivos operativos sigan disponibles. Si se pierde la base de datos o el material de identidad, se debe seguir el [procedimiento de recuperación](../../docs/help/manual/es.md#17-crear-y-restaurar-copias-de-seguridad) correspondiente. El visor no ofrece una cuenta de emergencia.

## HTTPS por despliegue

La acción `https` del instalador prepara un sitio Nginx propio y admite certificado aportado o ACME con renovación independiente. Se configuran dominio, certificado y confianza para cada instalación. Se conserva la configuración y el certificado cliente obligatorio de la API existente. Se requiere la base nativa con Nginx activo, OpenSSL y Certbot cuando se utiliza ACME; una dependencia ausente se detecta antes de modificar archivos.

## Formulario integrado de ModuLinkr

El acceso se implementa dentro de la GUI del Gateway, con Keycloak como backend. Se consolida una única extensión y adaptador, con [18 comprobaciones nativas](embedded_validation/README.md), 13 pruebas del adaptador y pruebas de la sesión y API del Gateway. Se conservan los autenticadores, las acciones nativas y Authorization Code con PKCE, sin Direct Grant. La [integración](../../gateway/pi-web/identity-access.md) describe los formularios, sesión, renovación, cierre asociado y límites.

Las acciones `embedded` y `gateway-client` del instalador nativo compilan el proveedor con respaldo y preparan un cliente confidencial por Gateway, cuya entrega privada no imprime el secreto. La repetición conserva el proveedor, el cliente y su secreto sin reiniciar Keycloak. La recuperación integral permanece pendiente. La cuenta técnica de arranque permanece en la VM y no se copia al Gateway.
