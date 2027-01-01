# Acceso MQTT externo del Servidor

La integración MQTT publica medidas de los puntos autorizados y acepta solicitudes de escritura del catálogo Modbus. Cada cliente dispone de una identidad revocable y de permisos independientes de lectura y escritura. La instancia de Mosquitto del Servidor dedicada a terceros queda deshabilitada al instalar.

## Conexión

Se utiliza MQTT 5 sobre TLS en el puerto 8885 del nombre de Servidor indicado en la configuración. Se verifica el nombre y la cadena con el certificado de autoridad entregado al administrador. Se usa `client_id` como usuario y como identificador de sesión. El alta muestra la contraseña una sola vez. Si se pierde, se revoca el acceso y se crea otro. Se recomienda una identidad por integración, ya que el broker limita cada usuario a una sesión simultánea.

Al registrar el cliente se eligen los puntos del catálogo vigente por equipo y dispositivo. Se admite un máximo de 64 clientes por despliegue y de 256 puntos por sentido y cliente. Los permisos se vinculan al UID, el nodo, la huella del catálogo, el sentido y la definición del punto. Una sustitución o un cambio de catálogo requiere volver a autorizar el punto. Una sesión ajena carece de acceso a los mensajes de otro cliente aunque solicite una suscripción con comodines.

Los identificadores de los ejemplos son ficticios. Se sustituye `{client_id}` por el identificador de alta y `{point_key}` por la clave de 32 dígitos hexadecimales del punto autorizado. La trama MQTT se publica con QoS 1, sin retención, y contiene JSON UTF-8. La instancia desconecta las publicaciones retenidas. Las marcas de tiempo expresan segundos Unix UTC.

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

Antes de solicitar la operación se establece la suscripción al resultado. Se publica en `commands` la clave del punto que se autorizó para escritura. El cuerpo admite exactamente los tres campos del ejemplo. Se sustituye `expires_at` por una hora futura, como máximo 300 s después de la recepción.

```json
{"request_id":"building_245","expires_at":1800000060,"value":21.5}
```

El identificador de solicitud contiene de 1 a 64 letras ASCII, dígitos, guiones o guiones bajos. Se genera uno nuevo por operación y se conserva al reintentar la misma solicitud. El Servidor conserva la correlación durante siete días. Si llega la misma petición, se recupera el estado disponible. Si cambia el punto, el valor o el vencimiento sin cambiar de identificador, se rechaza por conflicto. Se admiten hasta 30 solicitudes nuevas por minuto y cliente y una operación activa por nodo.

El valor se valida con el mismo [contrato de órdenes Modbus](../shared/protocol/commands-format.md) del Gateway. Los registros aceptan un número en unidades de ingeniería y las bobinas, un booleano o una lista de la longitud configurada. Se comprueba la firma de la acción, la representación, la escala, el intervalo, el paso y las opciones cuando proceda. Se excluyen las acciones avanzadas y las que requieren confirmación manual. El cliente carece de acceso a tramas RTU arbitrarias, mantenimiento, configuración o temas de la red interna.

```json
{
  "request_id": "building_245",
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
| GET | `/status` | Disponibilidad, conexión efectiva, dirección, CA, catálogo y permisos concedidos. |
| PUT | `/settings` | `{"enabled":true}` o `{"enabled":false}`. |
| POST | `/clients` | `name`, `read_points` y `write_points`. Se devuelve `client_id`, `password` y `status`, sin almacenamiento en caché. |
| DELETE | `/clients/{client_id}` | Revocación individual. |
| POST | `/commands/claim` | El trabajador del Gateway recibe `enabled` y una orden o `null`. |
| POST | `/commands/{command_id}/result` | El Gateway comunica `state` de forma idempotente. |

La instalación nativa activa el supervisor `modulinkr-external-mqtt.service` mediante [`install_external_mqtt.sh`](install_external_mqtt.sh) después de preparar la [identidad MQTT interna](install_mqtt_security.sh). En Compose se utiliza el servicio `external-mqtt` de [`compose.yml`](../deploy/server/compose.yml). El puerto reservado en Compose sigue sin listener del broker mientras la integración está desactivada. En una instalación existente se debe preparar el entorno de la API con sus dependencias, regenerar el proxy HTTPS y ejecutar el instalador de la instancia externa. El refresco parcial de código conserva las unidades instaladas y los permisos existentes. La publicación exterior de TCP 8885 depende de la política de red del Servidor. El listener interno de ingesta utiliza TCP 8883 y el consumidor mantiene TCP 8884 en loopback.

El supervisor separa la cuenta del broker externo del trabajador que consulta PostgreSQL. El intercambio local utiliza un socket Unix privado. El broker recibe la lista de permisos y verificadores PBKDF2, sin contraseñas en texto claro. La renovación del certificado TLS y los cambios de permisos reinician únicamente la instancia externa. Las integraciones deben reconectarse y renovar sus suscripciones. El supervisor cierra el listener si deja de recibir la señal del trabajador.

El estado local reside en `external-mqtt.sqlite` junto al registro de identidades de la API. Se excluye de la copia exportada del Servidor para impedir que una restauración recupere credenciales revocadas o reactive órdenes pendientes. En un Servidor nuevo se habilita expresamente la integración y se generan nuevas credenciales.

Las pruebas de [autorización y estados](api/tests/test_external_mqtt.py), [Mosquitto TLS](api/tests/test_external_mqtt_broker.py) y [PostgreSQL](api/tests/test_external_mqtt_postgres.py) usan datos sintéticos. La prueba TLS usa el ejecutable indicado en `MODULINKR_TEST_MOSQUITTO`. La última necesita `MODULINKR_TEST_POSTGRES_BIN` con la ruta de `initdb` y `pg_ctl`. El servidor temporal de prueba solo acepta conexiones por un socket Unix en un directorio privado.
