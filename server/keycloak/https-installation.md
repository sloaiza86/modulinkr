# HTTPS de identidad por instalación

La acción `https` de [`../install_keycloak.sh`](../install_keycloak.sh) ejecuta [`https.py`](https.py). El dominio, el origen del certificado y la confianza se configuran por despliegue. El código no contiene dominios, cuentas o credenciales del banco.

## Alcance y requisitos

Se requiere una instalación nativa de Keycloak comprobada, el ámbito `modulinkr` con estado `ready`, Nginx activo y OpenSSL disponibles. El modo ACME también requiere Certbot. Se comprueban las dependencias antes de modificar archivos; este bloque no instala paquetes ni sustituye la instalación base de la plataforma. Nginx y OpenSSL proceden del instalador de API y Certbot está incluido en el recorrido de certificado público del broker. Un despliegue que no haya utilizado esos componentes debe proporcionar las dependencias antes de activar HTTPS de identidad.

Se utiliza la inclusión `/etc/nginx/conf.d/*.conf` del Nginx nativo. Una configuración que no la incluya se rechaza para evitar editar el archivo principal. No se modifican la API, sus certificados o su exigencia de certificado cliente, el broker, la CA, PostgreSQL o el Gateway. Nginx es compartido: la activación futura requiere comprobar y recargar ese servicio. El runtime de Keycloak solo se reinicia cuando cambia su hostname durante esta preparación inicial.

## Parámetros y certificados

| Parámetro | Uso |
| --- | --- |
| `--host` | Nombre público de identidad; se solicita si falta en la primera ejecución y se conserva después |
| `--certificate` y `--key` | Certificado con su cadena y clave privada aportados por el despliegue; se requieren juntos |
| `--ca-certificate` | Confianza explícita para validar una CA interna, si la instalación la utiliza |
| `--acme-email` | Contacto del titular para emitir un certificado ACME; se solicita si hace falta |
| `--accept-acme-terms` | Aceptación explícita del titular antes de solicitar un certificado nuevo |

Sin certificado aportado, se utiliza ACME de Let's Encrypt con validación HTTP-01 por webroot. El DNS debe resolver al servidor y el puerto 80 debe ser alcanzable por la autoridad. El instalador no configura un proveedor DNS ni necesita una credencial de Cloudflare. La red interna sin esa validación pública utiliza un certificado aportado y la confianza correspondiente. La confianza del navegador debe estar resuelta antes del primer acceso; el instalador no instala una CA en los equipos de las personas ni omite su validación TLS.

Se comprueban propiedad y permisos de los archivos, presencia de SAN, confianza y vigencia de la cadena, coincidencia del hostname y correspondencia entre certificado y clave. La clave debe ser de root y no resultar accesible para grupo u otros. Se admiten los enlaces de certificados mantenidos en ubicaciones protegidas. Se comprueban los permisos y la propiedad tanto de la ruta indicada como de su destino y de sus directorios, para rechazar enlaces que otra cuenta pueda sustituir. No se admiten rutas dentro del repositorio. Los archivos aportados se utilizan sin copiarlos o reescribirlos.

## Sitio Nginx y separación de acceso

El único sitio gestionado es `/etc/nginx/conf.d/modulinkr-keycloak.conf`. Se rechazan un archivo previo sin estado propio, cambios inesperados y conflictos del nombre con otros sitios, incluidos comodines. Se registra el conjunto de archivos de configuración ya cargados y sus hashes y se comprueba que no cambie antes de recargar Nginx. No se copia ni restaura configuración de otros componentes.

HTTPS publica el ámbito `/realms/modulinkr`, sus rutas descendientes y los recursos estáticos `/resources/`. El resto devuelve 404, incluidos la administración, `master`, salud y métricas. La cuenta personal se encuentra dentro del ámbito; no se añade una redirección o página propia en la raíz del dominio. El navegador no presenta el certificado privado del Gateway. El sitio separado conserva el certificado cliente obligatorio de la API actual.

El proxy conecta al puerto HTTP de Keycloak detectado en su manifiesto, siempre por `127.0.0.1`. Se fijan las cabeceras de host, esquema y puerto y se sustituyen las cabeceras de IP, sin aceptar una cadena proporcionada por el cliente. Los listeners internos de Keycloak y administración siguen en loopback. El enlace local entre Nginx y Keycloak utiliza HTTP; la conexión del navegador utiliza HTTPS.

## Emisión y renovación

Certbot ejecuta `certonly` con webroot, sin el instalador Nginx. La configuración, la cuenta ACME, el trabajo, los registros y el certificado pertenecen a directorios propios. Como Certbot combina archivos predeterminados incluso al indicar `--config`, se rechaza el modo ACME si los archivos globales contienen opciones sin revisar, sin alterarlos. Se admiten únicamente los valores predeterminados de Ubuntu `max-log-backups = 0` y `preconfigured-renewal = True`, comprobados en el código de Certbot instalado: afectan a registros y mensajes, no seleccionan certificados, hooks o tareas. El programa de renovación repite esa comprobación antes de ejecutar Certbot. Los archivos ausentes o con solo comentarios son admisibles; cualquier otra opción global activa requiere revisión o utilizar un certificado aportado. Se añade un archivo explícito propio y `--no-directory-hooks`. No se solicita ni renueva el certificado del broker o de la API.

| Elemento | Ruta derivada |
| --- | --- |
| Estado HTTPS, sin secretos | `/var/lib/modulinkr-keycloak/https.json` |
| Configuración, cuenta y certificado ACME | `/etc/modulinkr-keycloak/acme` |
| Webroot del desafío | `/var/lib/modulinkr-keycloak/acme-webroot` |
| Trabajo ACME | `/var/lib/modulinkr-keycloak/acme-work` |
| Registros de Certbot | `/var/log/modulinkr-keycloak-acme` |
| Hook de certificado renovado | `/etc/modulinkr-keycloak/certificate-renewed.sh` |
| Programa de renovación con comprobación previa | `/etc/modulinkr-keycloak/renew-certificate.sh` |
| Renovación y programación | `modulinkr-keycloak-certificate-renew.service` y `.timer` |

El timer propio comprueba dos veces al día únicamente el certificado de Keycloak, con dispersión de hasta una hora. Tras una renovación, el hook comprueba Nginx y lo recarga. El modo de certificado aportado deja su renovación al gestor externo; repetir esta acción después de reemplazarlo valida el nuevo material y recarga Nginx sin reiniciar Keycloak si el hostname no cambia. Una instalación completa que pierde archivos de certificado se rechaza sin retirar el sitio activo ni regenerar claves silenciosamente.

## Activación, reintentos y errores

Durante la emisión solo se publica por HTTP la ruta del desafío. Las demás rutas HTTP devuelven 404. Una vez validado el certificado, se actualizan únicamente el hostname de Keycloak y su manifiesto, se espera la salud del servicio y se comprueba el emisor. Se comprueba el sitio HTTPS con Nginx antes de recargarlo. La recarga es asíncrona: se admite una espera de hasta 30 segundos para que los nuevos workers sirvan el sitio. Cada intento conserva la verificación TLS con SNI, confianza y hostname, consulta discovery y exige 404 para las rutas administrativas y de supervisión; no se acepta un certificado incorrecto al agotar el plazo. Solo entonces se registra `ready` y se habilita el timer propio cuando corresponda.

Una repetición saludable verifica sin reiniciar servicios, recargar Nginx o solicitar certificados. Cambiar el dominio público, el origen del certificado o las rutas ya fijadas requiere una revisión independiente. La preparación del primer hostname HTTPS puede sustituir el valor provisional del runtime; no modifica usuarios, contraseñas, factores o roles.

Ante un error controlado se restauran los archivos propios conservados al iniciar la acción y se intenta recuperar la configuración anterior de Keycloak y Nginx. El estado incompleto se conserva como `preparing`. Una emisión ACME ya realizada no se revoca ni borra automáticamente. Una interrupción abrupta o un fallo durante la restauración requiere comprobar el estado antes del reintento; `identity_https_rollback_requires_review` no acredita una restauración completa. El instalador no restablece archivos ajenos ni oculta cambios concurrentes.
