# Mediciones y escrituras Modbus por MCP

El Servidor ofrece consultas de mediciones y escrituras de catálogo a clientes del protocolo MCP (Model Context Protocol). La administración se realiza desde el Gateway. La solicitud de un asistente externo se atiende en un proceso independiente de la API privada. Se utiliza el [SDK oficial de Python](https://github.com/modelcontextprotocol/python-sdk) con el transporte Streamable HTTP. El asistente que solicita la consulta interpreta la pregunta y redacta la respuesta.

## Herramientas de lectura

La autorización identifica la aplicación de origen, la cuenta de Keycloak y los puntos permitidos. Se consulta el catálogo vigente en cada operación. La clave de cada punto coincide con la que utiliza [MQTT externo](external-mqtt.md). Incluye la identidad física del nodo, su número, la huella del catálogo, el sentido y la definición del punto. Si cambia cualquiera de estos elementos, se requiere una autorización nueva. Un conflicto de identidad o de catálogo excluye los puntos afectados.

| Herramienta | Entrada | Resultado |
| --- | --- | --- |
| `list_nodes` | Ninguna | Número y nombre de los nodos con al menos una lectura autorizada |
| `get_network_status` | `node_id` opcional | Estado y última actividad de cada nodo autorizado, con los recuentos de nodos en línea, desconectados y sin datos |
| `get_lora_signal` | `node_id` opcional | Última recepción directa con RSSI en dBm, SNR en dB, hora y antigüedad |
| `list_points` | `node_id` opcional | Clave de punto, nodo, dispositivo, identificador y nombre de la medida, unidad |
| `get_latest_reading` | `point_key` | Último intento registrado, con hora de captura, antigüedad, vía, estado, calidad y valor |
| `get_measurement_history` | `point_key`, `start`, `end`, `limit` y `before` opcionales para la paginación | Intentos del intervalo en orden descendente y continuación en `next_before` |
| `get_measurement_statistics` | `point_key`, `start`, `end` | Número de intentos, número de valores válidos, mínimo, máximo y media aritmética |

Las dos últimas herramientas requieren `allow_history`. La restricción se comprueba al anunciar las herramientas y al ejecutarlas. La autorización se aplica a las muestras conservadas del catálogo vigente, incluidas las anteriores al alta. Se excluyen capturas futuras. Las fechas se expresan en segundos Unix UTC, con inicio incluido y fin excluido. El intervalo máximo es de 31 días. Se devuelven 100 intentos por página de forma predeterminada y se admiten hasta 200. La consulta siguiente conserva el punto y el intervalo y utiliza `next_before` como `before`. La marca de captura y el identificador de muestra permiten separar registros tomados en el mismo segundo.

Las consultas de red se limitan a los nodos con al menos una lectura autorizada en el catálogo vigente. Se comprueba tanto el número del nodo como la identidad física. La disponibilidad procede de la observación del Gateway de cada 30 s. Al vencer su vigencia de 35 s se indica `unknown`. La última señal directa conserva su propia fecha en `captured_at` aunque se reciba una trama a través de un repetidor. La vigencia de la observación en `observation_current` y la antigüedad de la señal en `age_seconds` son independientes. Un campo nulo indica que falta la medición.

Una lectura sin muestras devuelve `reading: null`. Si el último intento falló, se conserva su estado y se devuelve el valor nulo. La ausencia de diagnóstico con un valor numérico se indica mediante `unknown`. Solo se entrega un valor si la calidad es `good`. Se incluye la antigüedad en segundos para distinguir la última muestra disponible de una medida reciente. La media, el mínimo y el máximo se calculan sobre los valores válidos del intervalo completo y quedan nulos cuando no hay ninguno. El cálculo usa los datos almacenados en unidades de ingeniería, sin el agrupamiento de las gráficas.

La consulta común se encuentra en [`reading_queries.py`](api/reading_queries.py). Recibe un cursor y una autorización explícita. El adaptador de MCP resuelve el despliegue y los permisos antes de invocarla. El cliente carece de parámetros para elegir una base de datos, introducir SQL, cambiar el despliegue o enviar tramas Modbus arbitrarias.

## Escrituras de catálogo

Se exige el alcance OAuth `modulinkr.mcp.write` además del alcance básico `modulinkr.mcp.read` y de la autorización de escritura del punto en ModuLinkr. Se comprueba el permiso al anunciar cada herramienta y al invocarla. Una cuenta que solo puede escribir carece de puntos de lectura e histórico. La clave de una medición no permite modificar el dispositivo.

| Herramienta | Entrada | Resultado |
| --- | --- | --- |
| `list_write_points` | `node_id` opcional | Puntos de escritura, tipo de valor, cantidad, límites aplicables y hora del Servidor en `server_time` |
| `write_point` | `point_key`, `value`, `request_id`, `expires_at` | Identificadores de la solicitud y de la orden, punto, estado, vencimiento y hora de actualización |
| `get_write_status` | `request_id` | Estado de una solicitud de la misma autorización |

Se utiliza el [contrato de órdenes Modbus](../shared/protocol/commands-format.md) de MQTT externo. Los registros reciben el valor en unidades de ingeniería. Las bobinas reciben un booleano o una lista de la longitud configurada. Se validan la representación, la escala, el intervalo, el paso y las opciones. Se excluyen operaciones avanzadas o que requieren confirmación manual. La herramienta `write_point` se anuncia como una operación con efectos físicos. No se exponen configuración, mantenimiento ni administración del sistema.

El cliente genera un `request_id` de 1 a 64 letras ASCII, dígitos, guiones o guiones bajos para cada operación. El vencimiento se expresa en segundos Unix UTC, como máximo 300 s después de la recepción. Si se pierde la respuesta, se consulta el estado o se repiten los mismos argumentos. El cambio de punto, valor o vencimiento con el mismo identificador se rechaza. Se admiten hasta 30 solicitudes nuevas por minuto y autorización y una orden activa por nodo. El Gateway comparte la cola de ejecución con las demás vías de escritura.

La admisión en [`mcp_commands.py`](api/mcp_commands.py) devuelve `pending`. La API privada comprueba de nuevo el permiso y el catálogo antes de entregar la orden una sola vez al Gateway, con estado `claimed`. El Gateway vuelve a validar el equipo y la acción. El estado `queued` indica que se ha encolado. La confirmación del dispositivo produce `confirmed` y una lectura coincidente puede producir `verified`. Se distinguen `rejected`, `error` y `expired`. Si transcurren 30 s tras el vencimiento sin resultado de una orden entregada, se informa `uncertain`. Una confirmación tardía puede resolver la incertidumbre. No se reenvía automáticamente la operación.

El Gateway utiliza las rutas privadas `POST /api/v1/external-mcp/commands/claim` y `POST /api/v1/external-mcp/commands/{command_id}/result` con su certificado vigente. Al recoger solicitudes se eliminan los registros con más de siete días. La desactivación rechaza las solicitudes pendientes. La revocación elimina la concesión y sus solicitudes. Una orden que el Gateway ya recogió puede terminar.

## Administración desde el Gateway

Se necesita una sesión con permiso de consulta de MCP. Para activar o desactivar el servicio se requiere además el permiso de activación. Para registrar una aplicación y elegir sus puntos se necesitan los permisos de configuración y gestión de accesos y credenciales. Para revocarla basta con la consulta y la gestión de accesos y credenciales. Solo el administrador puede autorizar escrituras o reactivar MCP si conserva puntos de escritura. Las modificaciones comprueban el origen y la protección CSRF. La API privada del Servidor comprueba el certificado del Gateway vigente y la autorización humana. Ninguna de sus rutas se publica en el proceso MCP.

| Gateway | API privada del Servidor | Operación |
| --- | --- | --- |
| `GET /api/integrations/mcp` | `GET /api/v1/external-mcp/status` | Consultar la configuración, los puntos de lectura y escritura y las autorizaciones |
| `GET /api/integrations/mcp/directory` | `GET /api/v1/external-mcp/directory` | Obtener las aplicaciones registradas y las cuentas que se pueden seleccionar |
| `POST /api/integrations/mcp/settings` | `PUT /api/v1/external-mcp/settings` | Cambiar `enabled` sin perder las autorizaciones |
| `POST /api/integrations/mcp/clients` | `POST /api/v1/external-mcp/clients` | Autorizar una combinación de aplicación y cuenta |
| `POST /api/integrations/mcp/preview` | `POST /api/v1/external-mcp/preview` | Revisar la solicitud de la aplicación sin conceder acceso |
| `POST /api/integrations/mcp/connect` | `POST /api/v1/external-mcp/connect` | Registrar una aplicación y autorizar sus puntos |
| `POST /api/integrations/mcp/clients/{client_id}/revoke` | `DELETE /api/v1/external-mcp/clients/{client_id}` | Revocar la autorización identificada por `client_id` |

El estado contiene `configured`, `enabled`, `resource`, `issuer`, `viewer_origin`, `points` y `clients`. Antes de preparar el servicio, los dos indicadores son falsos, las direcciones son nulas y ambas listas están vacías. El indicador `configured` acredita la preparación en PostgreSQL. La accesibilidad exterior y la conexión efectiva del asistente requieren comprobaciones independientes.

La dirección de conexión `resource` pertenece al Servidor. La autorización se abre en el origen `viewer_origin` confirmado para el visor del Gateway. El cliente proporciona su propio destino de retorno. Al recibir varias veces el mismo recurso, el Servidor lo comprueba y lo envía una sola vez al emisor. Se rechazan los destinos distintos y las repeticiones de otros parámetros.

Para cambiar el origen se verifica el acceso al mismo Gateway y se confirma desde una sesión nueva de la cuenta administradora. Si la actualización del registro de MCP falla, se puede repetir la confirmación. Las solicitudes que se abrieron con el origen anterior caducan al cambiarlo. Si el origen solo es accesible por la red local o la VPN, se necesita esa conexión para completar la autorización.

En Configuración, dentro de Integraciones, se abre [MCP para asistentes externos](../docs/help/manual/es.md#mcp-para-asistentes-externos). Se copia la dirección del recurso y se pega en el asistente. Si admite registro dinámico, se revisan en el visor el nombre de la aplicación y la dirección de retorno. Se eligen los puntos para la cuenta que ha iniciado sesión. Si el asistente requiere un registro previo, se introduce su dirección de retorno exacta y se copia el identificador de cliente que se obtiene al autorizarlo. Para un agente autónomo se guarda además el secreto en el momento del alta. No se vuelve a mostrar.

El proceso MCP anuncia el registro y la autorización en `/.well-known/oauth-authorization-server/realms/modulinkr`. La solicitud de `/mcp/register` solo reserva un identificador temporal. La autorización en `/mcp/authorize` exige el recurso correcto y una prueba PKCE con S256. El visor recibe en el fragmento de la URL una referencia que caduca a los diez minutos. La API la consulta por el canal local y la consume al tramitar la autorización. Solo entonces se puede registrar el cliente en Keycloak. Una solicitud repetida de la misma cuenta y aplicación conserva los permisos concedidos.

El campo `last_used_at` indica la última operación registrada. Cuando está vacío, el alta por sí sola no acredita una consulta. La revocación elimina la concesión y su marca de actividad. Se conservan las autorizaciones anteriores y la posibilidad de consultar las aplicaciones y cuentas del directorio.

Las listas de Lecturas y Escrituras utilizan la misma selección que MQTT externo. «Seleccionar todas» afecta solo a la lista correspondiente. Con una búsqueda, «Seleccionar resultados» añade o quita las coincidencias y conserva el resto. La selección queda limitada al catálogo vigente en el alta. El permiso de histórico y estadísticas se concede aparte y se retira del borrador al quitar la última lectura.

El alta por la ruta anterior `/clients` recibe `name`, `oauth_client_id`, `subject`, `read_points`, `write_points` y `allow_history`. La aplicación debe estar registrada previamente en Keycloak. Se identifica mediante el valor de `azp`, y la cuenta mediante `sub`. La autorización es propia de la integración y se concede por puntos. El permiso de administración del Gateway se comprueba por separado. Se admiten hasta 64 autorizaciones y hasta 256 puntos distintos por sentido y autorización. Se exige al menos un punto y solo se permite el histórico si se concede alguna lectura. La omisión de `write_points` deja la escritura sin permisos. La respuesta contiene el identificador local `client_id` y el estado actualizado en `status`. El alta no genera una contraseña.

Antes del alta, [el directorio](api/mcp_directory.py) vuelve a comprobar la aplicación, la relación con la cuenta, la habilitación de esta y la posibilidad de solicitar escrituras. La API comprueba también cada clave contra el catálogo vigente. Si el directorio falla, se puede desactivar MCP o revocar una autorización existente desde la página. Cuando se desconoce el tipo de cuenta, el detalle muestra «Sin datos».

## Registro en Keycloak

En el Servidor, [el proceso de registro](keycloak/mcp_registration.py) recibe de la API solicitudes limitadas por un socket Unix. Comprueba la identidad local, el despliegue, el emisor y el recurso. El índice de las aplicaciones creadas desde el visor se guarda en `/etc/modulinkr/mcp-registrations`. Las fichas no contienen secretos. La confirmación del registro no sustituye a la autorización por cuenta y punto. Si esta falla, la aplicación no puede consultar datos.

### Registro administrativo por terminal

La opción `mcp-client` de [`install_keycloak.sh`](install_keycloak.sh) registra una aplicación en el ámbito gestionado. Se indican el identificador de aplicación en `--client-id` y la URL HTTPS completa del recurso en `--resource`. Se obtiene el despliegue de la configuración de administración de usuarios. Debe coincidir con el despliegue de PostgreSQL. El registro comprueba que se conserva la identidad de la instalación y rechaza cambios implícitos de cliente, destino o permisos.

El acceso interactivo utiliza `--redirect-uri` con la dirección de retorno exacta de la aplicación. Se utiliza HTTPS o HTTP en bucle local con puerto explícito. Se exige el código de autorización con PKCE S256 y el consentimiento en Keycloak. El identificador de la cuenta corresponde al usuario que inicia sesión. Para un agente autónomo se utiliza `--service-account` y el flujo `client_credentials`. En este caso se devuelve el identificador de la cuenta de servicio y la ruta del archivo operativo de entrega de la credencial, con modo `0600`. La salida omite el secreto.

El registro con `--allow-writes` permite solicitar el alcance opcional `modulinkr.mcp.write`. La aplicación debe pedirlo expresamente. La autorización del punto se concede aparte desde la API de Integraciones. El registro en Keycloak por sí solo no da acceso a mediciones ni a órdenes. La aplicación conserva el token y lo presenta en la cabecera de autorización de cada petición.

El registro guarda una ficha por aplicación en `/etc/modulinkr/mcp-applications`. La carpeta tiene modo `0750` y cada ficha, `0640`, con propietario `root` y grupo de la API. Se guarda el identificador de aplicación, el nombre, la cuenta de servicio si corresponde, la admisión de escrituras, el despliegue, el emisor y el recurso. La credencial del agente se conserva por separado. La API solo ofrece las fichas del despliegue, emisor y recurso actuales. Un alta realizada directamente en la consola de Keycloak no crea una ficha en ninguno de los dos directorios.

## Servicio e identidad

El proceso [`mcp_service.py`](api/mcp_service.py) escucha en `127.0.0.1`. Requiere las dependencias de [`requirements-mcp.txt`](requirements-mcp.txt), el identificador de despliegue en `MODULINKR_MCP_DEPLOYMENT` y el puerto local en `MODULINKR_MCP_PORT`. La conexión local a PostgreSQL utiliza el rol `modulinkr-mcp` por el socket del Servidor. La base y el puerto se obtienen de `MODULINKR_API_DB_NAME` y `MODULINKR_API_DB_PORT`, con los valores predeterminados del Servidor.

El aprovisionamiento local utiliza `Endpoint.provision` de [`mcp_identity.py`](api/mcp_identity.py) con el despliegue, el emisor HTTPS de Keycloak y la dirección HTTPS del recurso terminada en `/mcp`. Se aplica [`mcp_access.sql`](api/mcp_access.sql) dentro de una transacción administrativa, una vez disponibles el esquema de telemetría y el rol de la API. El servicio queda deshabilitado al crearlo. Una repetición conserva la configuración y rechaza el cambio implícito de despliegue, emisor o recurso. El rol de MCP permite leer el catálogo y las muestras. Puede registrar la última actividad de una concesión e insertar los campos de una solicitud en la cola de MCP. El estado y el resultado quedan fuera de ese permiso. Solo la API privada puede cambiar las autorizaciones y la habilitación durante el funcionamiento ordinario.

La publicación HTTPS debe conservar el nombre de host del recurso y encaminar `/mcp` y `/.well-known/oauth-protected-resource/mcp` al proceso MCP. La API privada mantiene la autenticación TLS mutua. La [autorización MCP](https://modelcontextprotocol.io/specification/latest/basic/authorization) utiliza el recurso como audiencia del token de acceso. Se verifica la firma RS256 con las claves públicas del emisor configurado, la vigencia, el tipo `Bearer`, la audiencia, `modulinkr_deployment_id`, `azp`, `sub` y el alcance `modulinkr.mcp.read`.

La deshabilitación y la revocación se comprueban en la siguiente petición. Las concesiones se vuelven a consultar al abrir la transacción de lectura. Una consulta que ya obtuvo su instantánea puede terminar. La validación local de la firma no consulta el estado de la sesión de Keycloak en cada petición. Si se cierra esa sesión, el token emitido puede conservar su validez hasta que caduque. La revocación de la autorización en ModuLinkr permite cortar el acceso antes.

## Diagnóstico

Con la supervisión del Servidor vigente, la API privada incluye `external_mcp` en los servicios del despliegue. Si el servicio está sin preparar o deshabilitado se informa `disabled`. Para comprobarlo cuando está habilitado, la API y el proceso MCP deben compartir el valor de `MODULINKR_MCP_PORT`. Si falta el puerto, es inválido o no se puede consultar la configuración, se indica `unknown`.

Se consulta `/.well-known/oauth-protected-resource/mcp` en la dirección local con el nombre de host del recurso. Se exige respuesta HTTP 200 con el recurso y el emisor previstos. Se informa `up` si coinciden y `down` si la conexión falla o la respuesta es incorrecta. Esta comprobación local no acredita la publicación HTTPS, la conexión de un cliente ni la ejecución de una orden.

## Comprobaciones y límites

Se prueban la API privada, la autorización, la ingestión y la lectura por el cliente oficial con PostgreSQL temporal y claves de firma de prueba en [`test_external_mcp.py`](api/tests/test_external_mcp.py). El transporte del Gateway se comprueba en [`test_integration_api.py`](../gateway/web/tests/test_integration_api.py). En [`test_mcp_keycloak.py`](api/tests/test_mcp_keycloak.py) se utiliza Keycloak temporal con HTTPS de bucle local, cuentas de prueba y los dos flujos OAuth. Se comprueba la lectura con la cuenta personal, la escritura del agente autorizado y la revocación independiente. La entrega física se simula. El formulario de acceso se integra en [`integration44mcp.jsx`](../gateway/web/frontend/src/interface/settings/integration44mcp.jsx) y la selección de puntos se gestiona en [`integration44points.jsx`](../gateway/web/frontend/src/interface/settings/integration44points.jsx).

El servicio se aprovisiona por separado. La publicación HTTPS y el acceso desde un asistente externo se comprueban en cada instalación. Al restaurar una copia del Servidor se deben revisar las concesiones y las órdenes. Una copia anterior a la revocación puede recuperar la autorización o una solicitud cuyo plazo siga vigente.
