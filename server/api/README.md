# API de datos y autoridad de certificados

El paquete `api` contiene el servicio REST, la autorización de certificados, las consultas PostgreSQL locales y la integración con step-ca. [`install_api.sh`](../install_api.sh) prepara su instalación en Ubuntu. El cliente del Gateway está en [`cloud_client.py`](../../gateway/web/cloud_client.py).

## Acceso desde el Gateway

Las consultas de datos, eventos y recursos del Servidor pasan por el cliente HTTPS común del Gateway. Si la API no está disponible, el Gateway no intenta conectarse directamente a PostgreSQL. La decisión y sus límites se describen en [`007-server-boundary.md`](../../docs/adr/007-server-boundary.md).

El Gateway y los supernodos utilizan identidades MQTT independientes. En el alta USB con JSON 3.8, `state: "issued"` acredita la emisión del certificado. La instalación y la conexión se comprueban por separado. Los certificados cliente duran 365 días y su renovación comienza 90 días antes del vencimiento. El [ciclo de vida de los certificados](certificate-lifecycle.md) detalla el alta, la renovación y la revocación. La protección de LoRa se mantiene independiente.

## Frontera de confianza

Nginx exige certificado cliente firmado por la raíz del despliegue. Sobrescribe las cabeceras de identidad con el certificado comprobado y una credencial local compartida con la API. Uvicorn escucha en `127.0.0.1:8081`; no se permite confiar en una cabecera presentada directamente sin esa credencial. El registro SQLite protegido autoriza cada huella y la vincula con UID, finalidad y despliegue. Un certificado MQTT no dispone de permisos de API.

La revocación administrativa de API se comprueba en cada petición, también en conexiones HTTPS reutilizadas. No cancela retroactivamente una respuesta que ya empezó a transmitirse. El comando administrativo `revoke-api` no genera una CRL para Mosquitto ni retira sesiones MQTT.

El rol `modulinkr-api` accede mediante socket Unix y autenticación local `peer`, con el mismo nombre que el usuario Linux. Se concede lectura y únicamente borrado de cuarentena. El pool admite cuatro conexiones; cada préstamo empieza como lectura, fija el esquema a partir del despliegue autorizado, limita las consultas a 10 s y restablece la conexión al devolverla. La confirmación de cuarentena habilita escritura solo para su transacción. El cliente no selecciona esquemas ni aporta SQL.

## Contrato REST

Las operaciones utilizan `/api/v1`, parámetros ingleses y errores JSON con la forma `{"error":{"code":"permission_denied"}}`. El esquema OpenAPI requiere la misma autenticación que los datos. El navegador conserva sus endpoints locales durante la migración.

Las respuestas autenticadas incluyen `X-Modulinkr-Gateway-Uid` y `X-Modulinkr-Deployment-Id` obtenidos del registro de autorización. El Gateway comprueba ambos contra su UID antes de aceptar una respuesta correcta, incluido CSV. Esta igualdad es deliberada en el modelo de un único Gateway autoritativo. El estado de sistema diferencia conexión abierta de lectura completa: un fallo de consultas después de abrir PostgreSQL devuelve `connected: true`, `current: false` y `system_status_incomplete`, sin inventar ceros para las mediciones.

| Método y ruta | Operación |
| --- | --- |
| `GET /catalog/nodes` | Catálogo, canales anteriores y unificación |
| `GET /measurements/series` | Series agregadas, procedencia y huecos |
| `GET /measurements/statistics` | Mínimo y máximo con la hora de la primera muestra que alcanzó cada valor, media y número de lecturas válidas. Admite hasta cuatro medidas y 31 días. Se aplica el mismo criterio de continuidad que en Datos históricos. |
| `GET /measurements/export` | CSV progresivo con cursor de servidor |
| `GET /measurements/last-values` | Últimos valores válidos por lectura |
| `GET /availability` | Disponibilidad ponderada de nodos |
| `GET /resources` | Recursos del Gateway o de la VM |
| `GET /events` | Eventos con filtros y cursor temporal |
| `POST /events/confirmations` | IDs presentes en el histórico central |
| `GET /system/status` | Supervisión, vigencia y cuarentena |
| `GET /quarantine/summary` | Recuentos de cuarentena |
| `GET /quarantine/records` | Revisión paginada y filtrada |
| `POST /quarantine/deletion-plans` | Reserva de los registros exactos revisados |
| `POST /quarantine/deletion-plans/confirm` | Confirmación de un solo uso |
| `POST /devices/enrollments` | Firma autorizada de CSR de supernodo |
| `GET /identity/access` | Permisos efectivos y política de sesión humana, sin cargar la ficha de cuenta |
| `POST /server-address` | Cambio comprobado del nombre del Servidor en un único despliegue |
| `GET /openapi.json` | Contrato OpenAPI protegido |

Las consultas temporales reciben `start`, `end` y, cuando corresponde, `channels`, `max_points`, `source` o `unify`. Se conservan los límites de 50 canales, 2000 puntos solicitados y 500000 filas de muestras en CSV, junto con el significado y formato del histórico existente. Los nombres ya utilizados en el CSV, como `via`, se conservan para mantener su equivalencia.

Los planes de borrado duran 300 s, admiten hasta 200000 registros revisados y se vinculan a despliegue, certificado y operador. El token se guarda como hash y solo puede consumirse una vez. Los registros incorporados después de preparar el plan quedan fuera del borrado. La cabecera `X-Modulinkr-Actor` contiene el SHA-256 de la cookie de sesión que el Gateway comprueba en su API local. No se transmite la cookie a la VM. El token entregado al navegador añade una firma local vinculada a esa sesión, la URL y la versión de la credencial, para rechazar antes del envío una confirmación dirigida a otra conexión.

El alta recibe `request_id`, `device_uid`, `publisher_id` y `csr`. La CSR debe demostrar posesión de la clave, contener solo el CN `supernode-mqtt-<UID>` y no solicitar extensiones. Se aceptan RSA de 2048, 3072 o 4096 bits y ECDSA P-256. La CA emite una hoja `clientAuth`, sin privilegios de autoridad, con validez de 365 días y renovación 90 días antes. El registro conserva UID, despliegue, finalidad, serie, huella, vencimiento y revocación. El reintento de una operación completada recupera su certificado y no permite cambiar de equipo, CSR u operador.

### Cambio de dirección del Servidor

El Gateway envía `action` y `request_id` a `POST /api/v1/server-address`. Genera el identificador con 16 bytes aleatorios en hexadecimal minúsculo y lo conserva para consultar la operación si se pierde una respuesta. Cada petición exige el mismo certificado del Gateway autorizado y el mismo despliegue. El Gateway vincula la operación con la cuenta que la inició. El cambio conserva el origen del visor, los puertos, las rutas locales y las direcciones de retorno de las aplicaciones.

| Acción | Petición y resultado |
| --- | --- |
| `prepare` | Recibe además `previous` y `host`, sin esquema, puerto ni ruta. Requiere el token de administrador por la conexión actual. En `prepared` se dispone del certificado que cubre ambos nombres. |
| `status` | Recupera el estado sin modificar la solicitud. Se consulta durante `preparing`, `applying` y `cancelling`. |
| `apply` | Requiere el token de la misma cuenta administradora por la conexión actual. Se vuelven a comprobar el destino y el certificado antes de cambiar la configuración. El estado `applied` queda pendiente de confirmación. |
| `confirm` | Confirma el cambio después de comprobar el acceso por el nuevo nombre. El estado final es `confirmed`. |
| `cancel` | Cancela una operación pendiente y recupera la configuración anterior. El estado final es `cancelled`. |

La respuesta contiene `request_id`, `previous`, `host`, `state`, `reason`, `expires_at`, `certificate_pem` y `certificate_sha256`. El plazo se expresa en segundos desde el inicio de la época Unix. Antes de completar la preparación, los dos campos del certificado son nulos. El Gateway verifica primero la cadena y el nombre del candidato sin credenciales. Contrasta la huella SHA-256 de la hoja en formato DER con la obtenida por la conexión actual. En la primera conexión autenticada al candidato se fija esa hoja y se comprueban las cabeceras de equipo y despliegue mediante `status`. El token del administrador permanece en la conexión de confianza original.

La preparación caduca como máximo a los 15 minutos. Tras la aplicación se dispone de 5 minutos para confirmar. Si vence el plazo se recupera la configuración anterior. El estado `failed` indica un fallo previo a la aplicación. En `rolled_back` se ha comprobado la reversión. En `recovery_required` se conserva la operación para reintentar la recuperación. El campo `reason` contiene el código del fallo o un valor nulo.

En una instalación ya migrada, `inspect` y `restore` admiten una copia del nombre anterior si el historial confirmado del destino, el despliegue y el firmante coinciden. El campo `host` conserva el nombre firmado y `target_host` indica el nombre actual. En un equipo nuevo y al activar el registro de equipos se exige el nombre firmado original.

## Preparación de la VM

El instalador parcial requiere la base existente con las migraciones hasta 009, su archivo operativo `/etc/modulinkr/database.env`, un certificado de servidor válido para el endpoint y un destino protegido para el respaldo raíz inicial. El parámetro `--host` identifica el DNS o la IP; `--certificate` y `--key` permiten indicar un certificado existente. Si se omiten ambos, se buscan los archivos de Certbot para ese nombre y después los del broker. Se comprueban nombre, vigencia y correspondencia de la clave. La emisión inicial de un certificado público nuevo no forma parte de este instalador.

`--root-backup-dir` indica el destino de custodia durante la primera preparación. Debe ser un directorio existente, separado del estado del servicio y sin permisos para grupo u otros usuarios. Se solicita dos veces, sin eco, una frase de al menos 16 caracteres. La raíz se vuelve a cifrar con esa frase, se comprueba el respaldo y se elimina su copia del estado de step-ca. El instalador no guarda la frase; su custodia corresponde al administrador. El propietario debe retirar el respaldo a custodia fuera de línea; un directorio o montaje que permanezca en la misma VM no completa esa custodia. El programa comprueba archivos y cifrado, pero no acredita la retirada física del soporte ni la ausencia de copias en snapshots.

La instalación prepara usuarios distintos para API y CA, paquetes firmados del repositorio oficial de Smallstep, entorno Python, permisos SQL y unidades systemd. La CA escucha en `127.0.0.1:9000`; solo Nginx publica 443, con listeners IPv4 e IPv6. OpenSSL comprueba el nombre SAN del certificado de servidor también en Python 3.12 y posteriores. El SQL de permisos se entrega por entrada estándar para conservar privada la carpeta de preparación. Los secretos se crean únicamente en las ubicaciones operativas protegidas. La raíz y las solicitudes completadas se conservan al reinstalar. Un estado inicial incompleto requiere revisión y no desencadena la generación automática de otra autoridad. Un hostname ya configurado en otro sitio Nginx detiene la incorporación para resolver la configuración existente.

| Ubicación operativa | Contenido y acceso |
| --- | --- |
| `/opt/modulinkr/api` | Código y entorno Python, sin claves |
| `/etc/modulinkr/api.env` | Configuración local del servicio, modo `0600` |
| `/etc/modulinkr/api-proxy-secret` | Credencial entre Nginx y API, modo `0600` |
| `/etc/modulinkr/pki` | Raíz pública, confianza de clientes y secreto del provisionador |
| `/var/lib/modulinkr-api/identities.sqlite` | Autorizaciones, altas y planes, modo `0600` |
| `/var/lib/modulinkr-api/step` | Estado del cliente local de step, separado de la CA |
| `/var/lib/modulinkr-pki` | Intermedia cifrada, contraseña de servicio y registro de step-ca, directorio `0700` |
| Destino indicado por `--root-backup-dir` | Clave raíz cifrada, certificados y huella para custodia del propietario |

El alta inicial del Gateway se realiza con la operación administrativa `enroll-gateway` de [`admin.py`](admin.py). Requiere el UID, el despliegue, una CSR pública y un archivo de salida nuevo. En el Gateway, [`cloud_identity.py`](../../gateway/web/cloud_identity.py) genera la clave y la CSR con CN `gateway-api-<UID>` y finalidad `gateway_api`. La clave privada permanece en el equipo. La activación verifica la identidad, la clave, la finalidad, la vigencia y la cadena contra la raíz pública recibida por un canal administrativo autenticado. No se expone una ruta de emisión anónima. La operación `revoke-api` retira una huella del registro de la API.

El instalador de la API conserva la configuración de escucha de PostgreSQL y MQTT. La restricción del acceso remoto a PostgreSQL se comprueba por separado. La API solo necesita acceso local a la base de datos.

## Cliente del Gateway

`CloudSettings` recibe `MODULINKR_API_URL`, `MODULINKR_API_CERT_FILE`, `MODULINKR_API_KEY_FILE` y, para una CA de servidor privada, `MODULINKR_API_CA_FILE`. La última variable valida el servidor HTTPS; no debe confundirse con la raíz que firma la identidad cliente. Con certificado público de servidor se utiliza el almacén del sistema.

El cliente exige HTTPS, verifica nombre y cadena del servidor, presenta su certificado y clave y reutiliza conexiones, con un máximo de ocho y cuatro persistentes. Solo admite las operaciones enumeradas, desactiva redirecciones y proxies del entorno y limita JSON a 16 MiB. La descarga CSV se mantiene abierta dentro de un contexto que se cierra al terminar o cancelar. La descompresión HTTP conserva el contenido sin volver a serializar filas. Una clave legible por otros usuarios o un enlace simbólico en su lugar impide abrir el cliente.

`cloud_runtime.py` conserva el cliente y comprueba la correspondencia con la identidad física de SQLite. URL, CA, certificado y clave forman la versión de conexión. Su cambio crea un cliente nuevo y retira el anterior después de terminar sus préstamos activos. El análisis de PEM se conserva en caché por versión de archivo; la vigencia se comprueba en cada préstamo. La renovación automática se ejecuta mediante el temporizador independiente del [ciclo de vida de certificados](certificate-lifecycle.md), con vigencia de 365 días y renovación 90 días antes. Los nuevos ajustes locales utilizan `GET /api/cloud/connection`, `POST /api/cloud/connection` y `POST /api/cloud/connection/test`; solo admiten URL y exponen metadatos públicos. Las rutas locales de datos existentes conservan sus nombres para mantener el contrato del navegador.

## Comprobación de la API y del cliente

Las pruebas de [autorización](tests/test_security.py) y [emisión](tests/test_step_issuer.py) cubren la identidad del Gateway, el alta de supernodos y la firma de solicitudes. Las pruebas de [consultas](tests/test_postgres_queries.py) y [conexiones](tests/test_pool.py) comprueban los permisos SQL y la liberación de las conexiones.

Las [pruebas del cliente HTTPS](../../gateway/web/tests/test_cloud_client.py) cubren la autenticación mutua, la rotación de certificados y la descarga de CSV. Al interrumpir una descarga se liberan tanto la conexión HTTP como la de la base de datos. El rendimiento de las descargas simultáneas y la recuperación de la autoridad requieren comprobaciones específicas de cada instalación.
