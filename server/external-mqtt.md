# Acceso MQTT externo del Servidor

La integración MQTT publica medidas de los puntos autorizados y acepta solicitudes de escritura del catálogo Modbus. Cada cliente dispone de una identidad revocable y de permisos independientes de lectura y escritura. La instancia de Mosquitto del Servidor dedicada a terceros queda deshabilitada al instalar.

## Conexión

Se utiliza MQTT 5 sobre TLS en el puerto 8885 del nombre de Servidor indicado en la configuración. Se verifica el nombre y la cadena con el certificado de autoridad entregado al administrador. Se usa `client_id` como usuario y como identificador de sesión. El alta muestra la contraseña una sola vez. Si se pierde, se revoca el acceso y se crea otro. Se recomienda una identidad por integración, ya que el broker limita cada usuario a una sesión simultánea.

Al registrar el cliente se eligen los puntos del catálogo vigente por equipo y dispositivo. Se admite un máximo de 64 clientes por despliegue y de 256 puntos por sentido y cliente. Los permisos se vinculan al UID, el nodo, la huella del catálogo, el sentido y la definición del punto. Una sustitución o un cambio de catálogo requiere volver a autorizar el punto. Una sesión ajena carece de acceso a los mensajes de otro cliente aunque solicite una suscripción con comodines.

En la instalación ficticia Vega Clara se crea un acceso llamado «SCADA». Antes de confirmar el alta se muestra `scada` como usuario e ID de cliente. Si ya está asignado, se propone `scada_2` y después `scada_3`. El Servidor reserva los nombres de servicio y conserva los identificadores revocados. En «Datos de conexión» se copia cada dato en el cliente MQTT y se descarga el certificado de la CA. Para este ejemplo se utiliza `mqtt.vegaclara.example`, el puerto `8885`, MQTT 5 y TLS.

Se utiliza QoS 1, sin retención, con mensajes JSON en UTF-8. La instancia desconecta al cliente que intenta publicar con retención. Las marcas de tiempo expresan segundos Unix en UTC.

## Temas breves

Se copia el tema o filtro que devuelve el Servidor. Cada tema tiene cuatro niveles, `cliente/operación/nodo/id`. En «Recibir mediciones» se muestra la suscripción general. Al desplegar un nodo se puede elegir una lectura, todas las del nodo o el mismo ID de lectura en todos los nodos autorizados. «Enviar órdenes» solo aparece si hay escrituras autorizadas disponibles.

| Operación del cliente | Tema o filtro de Vega Clara |
| --- | --- |
| Suscribirse a todas las mediciones autorizadas | `scada/data/#` |
| Suscribirse a las mediciones del Invernadero | `scada/data/invernadero/#` |
| Suscribirse a la lectura `temp` en todos los nodos | `scada/data/+/temp` |
| Suscribirse a la temperatura del Invernadero | `scada/data/invernadero/temp` |
| Suscribirse a la humedad del Invernadero | `scada/data/invernadero/hum` |
| Suscribirse a la presión del Invernadero | `scada/data/invernadero/pres` |
| Suscribirse a todos los resultados autorizados | `scada/result/#` |
| Suscribirse al resultado de la orden a la bomba | `scada/result/invernadero/bomba` |
| Publicar la orden a la bomba | `scada/set/invernadero/bomba` |

El Servidor fija los temas al crear el acceso. El nombre del nodo pasa a minúsculas, sin tildes y con guiones entre palabras. «Depósito Norte» se convierte en `deposito-norte` y «Sala de Máquinas» en `sala-de-maquinas`. Si el nodo 4 carece de nombre, se usa `nodo4`. Si el nombre del nodo 5 también da `invernadero` y ya está ocupado, se usa `invernadero-5`. El tema se conserva al cambiar el idioma o el nombre visible del nodo.

Se usa el ID de la lectura, incluso cuando dos variables tienen el mismo nombre visible. Por ejemplo, se distinguen `temp1` y `temp2`. Se escapan los caracteres reservados del ID para conservar un único nivel literal. Si dos dispositivos del nodo comparten el ID de escritura `bomba`, se añade el número de dispositivo, como en `bomba-d1` y `bomba-d2`, tanto en `set` como en `result`. Cada permiso del cliente se aplica a un tema concreto. Los comodines `+` y `#` permiten agrupar suscripciones y mantienen ese límite.

## Accesos anteriores

Cada acceso conserva un solo juego de temas. Si se actualiza primero el Servidor, las altas del visor 1.1.0 omiten `expected_client_id` y reciben el identificador y los temas del formato anterior. Al confirmar el ID previsto se asignan temas breves. Los clientes anteriores siguen utilizando el usuario, la contraseña, los temas y los mensajes originales. En los ejemplos siguientes, `{client_id}` es el identificador de alta y `{point_key}` es la clave de 32 dígitos hexadecimales del punto autorizado.

| Tema | Operación de la integración |
| --- | --- |
| `modulinkr/v1/{client_id}/measurements/{point_key}` | Suscripción a una medida |
| `modulinkr/v1/{client_id}/commands/{point_key}` | Solicitud de una escritura |
| `modulinkr/v1/{client_id}/results/{point_key}` | Suscripción a resultados de esa escritura |

## Medidas

Se consulta el histórico desde una conexión independiente de solo lectura. Una muestra entra en el flujo tras el `COMMIT` de la ingesta. El valor ya incluye la conversión a unidades de ingeniería. Se publican solo capturas del catálogo vigente, recibidas después de autorizar el acceso y habilitarlo, con una antigüedad inferior a 120 s. Se descartan las capturas futuras, las que harían retroceder un punto y las de equipos con conflicto de identidad o de catálogo.

```json
{
  "sample_id": 419,
  "point_key": "00000000000000000000000000000001",
  "device_uid": "212223242526",
  "origin": 7,
  "boot_id": 80,
  "seq": 25,
  "captured_at": 1800000000,
  "received_at": 1800000003,
  "expires_at": 1800000120,
  "value": 21.5,
  "unit": "°C",
  "quality": "good",
  "status": 0
}
```

`quality` admite `good`, `error` y `unknown`. Solo se entrega un valor numérico con calidad `good`. Un error de lectura o la falta de diagnóstico produce `value: null`. El campo `status` conserva el diagnóstico Modbus original si existe. El cliente descarta la muestra al alcanzar `expires_at` aunque conserve el último valor en memoria. El mensaje lleva también el intervalo de caducidad de MQTT 5.

La [ingesta por identidad física](../shared/protocol/batch-format.md) reúne las copias LoRa y NB-IoT en una misma muestra. Se reserva cada captura en SQLite antes de publicarla. Un corte entre la reserva y el envío puede dejar un hueco. QoS 1 permite reentregas de transporte, por lo que se deduplica por `point_key` y `sample_id` en el receptor. Para recuperar un intervalo completo se utiliza el histórico.

## Escritura y resultado

Para activar la bomba del ejemplo se establece primero la suscripción a `scada/result/invernadero/bomba`. Una vez confirmada la suscripción, se publica el mensaje en `scada/set/invernadero/bomba`. En un acceso anterior se sigue el mismo orden con los temas de `results` y `commands` de la misma clave. El cuerpo admite exactamente los tres campos del ejemplo. Antes de enviar se asigna un `request_id` nuevo, se comprueba `value` y se sustituye `expires_at` por una hora futura, como máximo 300 s después de la recepción.

```json
{"request_id":"bomba_245","expires_at":1800000060,"value":true}
```

El identificador de solicitud contiene de 1 a 64 letras ASCII, dígitos, guiones o guiones bajos. Se genera uno nuevo por operación y se conserva al reintentar la misma solicitud. El Servidor conserva la correlación durante siete días. Si llega la misma petición, se recupera el estado disponible. Si cambia el punto, el valor o el vencimiento sin cambiar de identificador, se rechaza por conflicto. Se admiten hasta 30 solicitudes nuevas por minuto y cliente y una operación activa por nodo.

El valor se valida con el mismo [contrato de órdenes Modbus](../shared/protocol/commands-format.md) del Gateway. Los registros aceptan un número en unidades de ingeniería y las bobinas, un booleano o una lista de la longitud configurada. Se comprueba la firma de la acción, la representación, la escala, el intervalo, el paso y las opciones cuando proceda. Se excluyen las acciones avanzadas y las que requieren confirmación manual. El cliente carece de acceso a tramas RTU arbitrarias, mantenimiento, configuración o temas de la red interna.

Se recibe el resultado en el tema de la suscripción y se relaciona con la orden mediante `request_id`.

```json
{
  "request_id": "bomba_245",
  "command_id": "f91df04305574234a98145b69167b6cf",
  "point_key": "00000000000000000000000000000002",
  "state": "confirmed",
  "updated_at": 1800000012
}
```

La confirmación MQTT acredita recepción en el broker. El resultado funcional se publica por separado y caduca a los 300 s. Las solicitudes inválidas sin identificador fiable se descartan. Un rechazo inmediato por conflicto o saturación puede incluir `reason` y carecer de `command_id`.

| Estado | Significado |
| --- | --- |
| `queued` | El Gateway ha incorporado la escritura a la cola ordinaria. |
| `confirmed` | El dispositivo ha confirmado la escritura en el bus. |
| `verified` | Una lectura vinculada ha verificado el valor. Puede seguir a `confirmed`. |
| `rejected` | El punto, la petición o el estado del equipo impiden admitir la operación. |
| `expired` | Ha vencido el plazo de la orden antes de su ejecución. |
| `error` | Se ha recibido un error de escritura. |
| `uncertain` | Falta evidencia del resultado. Una confirmación tardía correlacionada puede resolverlo. |

La entrega al Gateway se reclama una sola vez. Si se pierde la respuesta de entrega se evita repetir la escritura. Transcurridos 30 s desde el vencimiento sin resultado de una orden ya entregada, se informa `uncertain`. La revocación y la desactivación bloquean las solicitudes pendientes. Si el Gateway ya recogió una orden, puede concluir su ejecución dentro del plazo original.

## Administración y operación

La API del Servidor utiliza el prefijo `/api/v1/external-mqtt`. Se comprueba el certificado mTLS del Gateway vigente y el despliegue. La sesión debe tener permiso de consulta de MQTT externo. Cambiar el estado del servicio requiere también el permiso de activación. Dar de alta un cliente y elegir sus puntos requiere los permisos de configuración y gestión de accesos y credenciales. Para revocarlo basta con la consulta y la gestión de accesos y credenciales. Solo el administrador puede autorizar escrituras o reactivar el servicio si conserva puntos de escritura. El cliente MQTT externo no tiene acceso a esta API.

| Método | Ruta | Contenido |
| --- | --- | --- |
| GET | `/status` | Disponibilidad, conexión efectiva, dirección, CA, catálogo, permisos y temas por cliente. |
| PUT | `/settings` | `{"enabled":true}` o `{"enabled":false}`. |
| POST | `/preview` | Recibe `{"name":"SCADA"}` y devuelve `{"client_id":"scada"}` sin reservar el ID ni generar credenciales. |
| POST | `/clients` | Recibe `name`, `read_points`, `write_points` y, de forma opcional, `expected_client_id`. Devuelve `client_id`, `password` y `status`, sin almacenamiento en caché. |
| DELETE | `/clients/{client_id}` | Revocación individual. |
| POST | `/commands/claim` | El trabajador del Gateway recibe `enabled` y una orden o `null`. |
| POST | `/commands/{command_id}/result` | El Gateway comunica `state` de forma idempotente. |

La consulta del ID exige los mismos permisos que el alta de un lector. Al confirmar, el visor envía el ID previsto en `expected_client_id`. Si otra alta lo ha ocupado, el Servidor responde con HTTP 409 y `external_mqtt_client_id_changed`. Se consulta de nuevo el ID antes de confirmar. La asignación y el alta se hacen en una misma transacción.

En `clients`, cada acceso incluye `filters` con las suscripciones generales disponibles, `data` y `result`, y `topics` con las rutas de cada clave de punto. Las lecturas incluyen `data` y, en el formato breve, `node_filter` y `variable_filter`. Las escrituras incluyen `set` y `result`. El campo `example_value` del punto de escritura aporta un valor comprobado con el catálogo para el ejemplo de mensaje. La referencia de identidad que utiliza el Gateway para ejecutar la orden se mantiene separada del usuario MQTT.

La instalación nativa activa el supervisor `modulinkr-external-mqtt.service` mediante [`install_external_mqtt.sh`](install_external_mqtt.sh) después de preparar la [identidad MQTT interna](install_mqtt_security.sh). En Compose se utiliza el servicio `external-mqtt` de [`compose.yml`](../deploy/server/compose.yml). El puerto reservado en Compose sigue sin listener del broker mientras la integración está desactivada. En una instalación existente se debe preparar el entorno de la API con sus dependencias, regenerar el proxy HTTPS y ejecutar el instalador de la instancia externa. El refresco parcial de código conserva las unidades instaladas y los permisos existentes. La publicación exterior de TCP 8885 depende de la política de red del Servidor. El listener interno de ingesta utiliza TCP 8883 y el consumidor mantiene TCP 8884 en loopback.

El supervisor separa la cuenta del broker externo del trabajador que consulta PostgreSQL. El intercambio local utiliza un socket Unix privado. El broker recibe la lista de permisos y verificadores PBKDF2, sin contraseñas en texto claro. La renovación del certificado TLS y los cambios de permisos reinician únicamente la instancia externa. Las integraciones deben reconectarse y renovar sus suscripciones. El supervisor cierra el listener si deja de recibir la señal del trabajador.

El estado local reside en `external-mqtt.sqlite` junto al registro de identidades de la API. Se excluye de la copia exportada del Servidor para impedir que una restauración recupere credenciales revocadas o reactive órdenes pendientes. En un Servidor nuevo se habilita expresamente la integración y se generan nuevas credenciales.

Las pruebas de [autorización y estados](api/tests/test_external_mqtt.py), [Mosquitto TLS](api/tests/test_external_mqtt_broker.py) y [PostgreSQL](api/tests/test_external_mqtt_postgres.py) usan datos sintéticos. La prueba TLS usa el ejecutable indicado en `MODULINKR_TEST_MOSQUITTO`. La última necesita `MODULINKR_TEST_POSTGRES_BIN` con la ruta de `initdb` y `pg_ctl`. El servidor temporal de prueba solo acepta conexiones por un socket Unix en un directorio privado.
