# Consultas externas de PostgreSQL

Se ofrece acceso de lectura para herramientas de análisis mediante un túnel SSH. PostgreSQL conserva su escucha local. El Servidor atiende el puerto TCP 2222 cuando existe al menos una herramienta autorizada. En un entorno con filtrado de red se debe limitar ese puerto a las direcciones de las herramientas autorizadas. El acceso a PostgreSQL desde Internet por el puerto 5432 debe permanecer cerrado.

## Alta y conexión

Se inicia sesión en el Gateway del despliegue con permisos de consulta y gestión de accesos y credenciales de PostgreSQL externo. El primer cliente activa el servicio. En la configuración de integraciones se registra el nombre de la herramienta y su clave pública de OpenSSH, Ed25519 o RSA de 3072 a 8192 bits. La clave privada permanece en el cliente. El registro genera un rol SQL exclusivo y una contraseña aleatoria. Se muestra la contraseña una sola vez. Si se pierde, se revoca el acceso y se crea otro.

En el cliente se indica el host del Servidor, el puerto SSH 2222 y el usuario `modulinkr-query`. Se compara la huella SHA256 de la clave de host con la indicada en la configuración antes de aceptar la conexión. El destino remoto del túnel es `127.0.0.1` en el puerto 5432. Para la conexión SQL se utilizan la base, el nombre de rol y la contraseña de la herramienta. El tramo entre el cliente y el Servidor utiliza el cifrado de SSH. Se requiere la autenticación SCRAM de PostgreSQL dentro del túnel. No se admite exigir una segunda negociación TLS en el enlace local.

El servicio rechaza las sesiones interactivas, la ejecución de comandos, los reenvíos inversos y cualquier destino distinto del autorizado. Se comprueba que la apertura de sesión SQL corresponde al rol de la clave SSH y a la base del despliegue. Cada rol permite cuatro conexiones simultáneas. Se admiten hasta 32 herramientas por despliegue. Al revocar el acceso se retiran los permisos, se finalizan las sesiones SQL activas y se descarta la clave del túnel en la siguiente actualización del servicio.

## Datos disponibles

Cada despliegue dispone de un esquema `query_<deployment_id>`. Se exponen cuatro vistas, con permisos de lectura explícitos. Las restricciones sobre las tablas de origen siguen vigentes aunque el cliente cambie su modo de transacción.

| Vista | Contenido |
| --- | --- |
| `measurements` | Instantes de captura y recepción, nodo, UID físico, versión de catálogo, canal, valor, transporte, estado y calidad. |
| `catalog` | Identificadores, nombres, unidad, vigencia de los canales y dispositivo Modbus asociado cuando se declara. |
| `events` | Identificador, instantes, origen, UID, código, nivel y fuente. Se omite el documento de detalles del suceso. |
| `alarms` | Identificadores de episodio y regla, apertura, cierre, observación y valor. Se omiten las condiciones, los destinatarios y el contenido de los avisos. |

Para relacionar una medida con su definición se utilizan `device_uid`, `catalog_tag` y `channel_id`. La calidad se calcula con el estado del canal en la posición que ocupaba en el catálogo de la muestra. Si no consta el estado se devuelve `unknown`. Un error en los cuatro bits inferiores se identifica como `error` y una lectura válida como `good`. Se conserva el valor recibido, por lo que para un cálculo con medidas válidas se filtra por `quality = 'good'`.

La fuente de las alarmas es la base SQLite del Servidor. El evaluador publica una proyección en PostgreSQL cada 15 segundos para los despliegues con herramientas registradas. El histórico de mediciones y los eventos se consultan directamente.

## Administración y operación

La API privada exige el certificado del Gateway y una sesión de usuario autorizada. Para consultar el estado basta con el permiso de consulta. Para dar de alta o revocar un cliente se necesita además gestionar sus accesos y credenciales. El prefijo es `/api/v1/external-database`. Se consulta `GET /status` para conocer la disponibilidad y los parámetros de conexión. Se utiliza `POST /clients` con `name` y `public_key` y se recibe `client_id`, `password` y `status`, con almacenamiento en caché deshabilitado. Se revoca mediante `DELETE /clients/{client_id}`.

El [instalador nativo](install_query_access.sh) prepara la unidad `modulinkr-query-access.service`. El [despliegue con Docker](../deploy/server/compose.yml) utiliza el servicio `query-access`. El proceso se ejecuta con una cuenta propia. La clave de host se genera con permiso 0600. Se comprueban las autorizaciones cada tres segundos. Ante una pérdida de acceso a PostgreSQL se cierran los túneles. La [política SQL](api/query_access.sql) permite que la API solicite el alta y la revocación mediante funciones acotadas sin otorgarle permisos de superusuario o creación de roles.

En una restauración de la base se recuperan los datos originales. Se excluyen del volcado las autorizaciones de las herramientas y las vistas que contienen sus permisos para evitar reactivar un acceso retirado. Se requiere volver a registrar cada herramienta y comprobar la huella del Servidor de destino.
