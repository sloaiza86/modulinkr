# Consultas externas de PostgreSQL

Se ofrece acceso de lectura para herramientas de análisis mediante un túnel SSH. PostgreSQL conserva su escucha local. El Servidor atiende el puerto TCP 2222 cuando existe al menos una herramienta autorizada. En un entorno con filtrado de red se debe limitar ese puerto a las direcciones de las herramientas autorizadas. El acceso a PostgreSQL desde Internet por el puerto 5432 debe permanecer cerrado.

## Alta y conexión

Se necesita una cuenta del Gateway con permisos para consultar la integración y gestionar sus accesos y credenciales. Cada herramienta utiliza una clave SSH y un usuario de PostgreSQL propios. El alta se puede completar desde el navegador y DBeaver sin abrir una terminal.

### Guardar la clave y crear el acceso

1. En el ordenador donde se va a utilizar DBeaver, se abre el visor por HTTPS. En **Configuración** se elige **Acceso externo a la base de datos** y se pulsa **Crear acceso**.
2. En **Nombre de la herramienta** se escribe un nombre que permita distinguir este acceso, por ejemplo, `DBeaver de operaciones`.
3. Se pulsa **Guardar clave**. El navegador genera una clave RSA de 3072 bits con Web Crypto y descarga la parte privada en un archivo `.pem` de formato PKCS#8. El archivo no tiene contraseña. Se guarda en una carpeta privada del usuario y se comprueba que la descarga se ha completado antes de marcar **He guardado la clave privada**.
4. Se pulsa **Crear acceso**. Solo se envían el nombre y la clave pública en formato OpenSSH. Se guarda la contraseña de PostgreSQL antes de cerrar la pantalla. Se muestra una sola vez.

Si no aparece el archivo, **Volver a guardar la clave** permite repetir la descarga de la misma clave mientras se prepara el alta. Si el navegador no permite generarla o descargarla, se comprueban la conexión HTTPS y los permisos de descarga. También se puede elegir **Usar una clave existente** y pegar únicamente la **Clave pública SSH** en formato OpenSSH. Se admiten Ed25519 y RSA de 3072 a 8192 bits. La clave privada correspondiente se selecciona después en DBeaver.

### Configurar DBeaver

Se crea una conexión de PostgreSQL por host. Con el botón de copia de cada campo del visor se trasladan los datos a la pestaña correspondiente de DBeaver.

| Pestaña | Campo | Valor |
| --- | --- | --- |
| Principal | Servidor y puerto | `127.0.0.1` y `5432` |
| Principal | Base de datos | El nombre que aparece en **PostgreSQL** |
| Principal | Usuario y contraseña | El usuario de PostgreSQL y la contraseña que se mostró al crear el acceso |
| SSH | Servidor y puerto | La dirección del Servidor y el puerto `2222` |
| SSH | Usuario | `modulinkr-query` |
| SSH | Autenticación | **Clave pública**. En el campo de la clave privada se selecciona el archivo guardado en el ordenador. |

La pestaña **SSH** se añade con el botón **+**. Se mantiene la verificación de la identidad del Servidor. Al probar el túnel se compara la huella SHA256 que indica DBeaver con la **Huella del Servidor SSH** del visor. La huella de la clave del cliente identifica la herramienta. Si la huella del Servidor no coincide o no se puede comprobar, se cancela la conexión.

El destino que admite ModuLinkr es exactamente `127.0.0.1` en el puerto `5432`. Se escribe esa dirección numérica incluso si la [guía general de SSH de DBeaver](https://dbeaver.com/docs/dbeaver/SSH-Configuration/) muestra `localhost`. Con una [conexión por host](https://dbeaver.com/docs/dbeaver/Database-driver-PostgreSQL/) DBeaver selecciona el puerto local del túnel. SSH cifra el tráfico hasta el Servidor. PostgreSQL exige autenticación SCRAM dentro del túnel y no admite que se exija una segunda negociación TLS en el enlace local.

### Consultar las últimas mediciones

Se pulsa **Probar conexión** en DBeaver. Si la prueba es satisfactoria, se completa la conexión y se abre un editor SQL asociado a ella. En el visor se copia la consulta de **Últimas mediciones** y se ejecuta en el editor.

```sql
SELECT measured_at, node_id, channel_id, value, quality
FROM measurements
ORDER BY measured_at DESC, sample_id DESC, channel_id
LIMIT 20;
```

La consulta devuelve hasta 20 mediciones del despliegue, empezando por las más recientes. Si todavía no hay mediciones, el resultado queda vacío. Se pulsa **He guardado la contraseña** para volver a la lista de accesos.

### Revisar o revocar un acceso

Al seleccionar una herramienta en **Accesos autorizados** se recuperan los datos de conexión y la consulta. Si se ha perdido la clave privada o la contraseña, se elige **Revocar acceso**, se confirma y se crea un acceso nuevo. La revocación retira los permisos de esa herramienta, finaliza sus sesiones SQL activas y descarta su clave del túnel en la siguiente actualización del servicio. Los demás accesos se conservan.

El servicio rechaza las sesiones interactivas, la ejecución de comandos, los reenvíos inversos y cualquier destino distinto del autorizado. Se comprueba que la sesión SQL corresponda al rol de la clave SSH y a la base del despliegue. Cada rol permite cuatro conexiones simultáneas. Se admiten hasta 32 herramientas por despliegue.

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
