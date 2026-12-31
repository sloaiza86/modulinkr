# Organización de MQTT en ModuLinkr

ModuLinkr utiliza MQTT 3.1.1 sobre TLS para comunicar el Gateway y los supernodos con la VM. El broker enruta mensajes. El consumidor guarda las mediciones en PostgreSQL. El Gateway y los supernodos calculan los temas a partir de su asignación. Los Atom sin módem entregan sus medidas por LoRa y no abren una sesión MQTT.

## Espacio de temas

La raíz es `modulinkr/v2/<deployment_id>/`. `deployment_id` es el UID físico del Gateway autoritativo, con doce dígitos hexadecimales en minúsculas. El segmento `v2` identifica el espacio de temas y `schema_version=4.0` identifica el sobre de la aplicación. MQTT 3.1.1 identifica el protocolo de transporte.

Cada despliegue tiene un Gateway MQTT con dirección lógica 255. Los nodos usan direcciones decimales de 1 a 254 dentro de ese despliegue. El UID físico y el arranque de una muestra viajan en el JSON; un portador puede publicar muestras de otros orígenes. En `register` y `health`, el ID del tema designa al equipo al que pertenece el contenido. En `cmd`, respuestas y telemetría celular designa al supernodo que atiende el intercambio.

| Tema relativo al despliegue | Emisor habitual | Destino principal | Retención |
| --- | --- | --- | --- |
| `255/telemetry` | Gateway | Consumidor | No |
| `<supernode>/telemetry` | Supernodo, por sus muestras y las que tiene en custodia | Consumidor y Gateway observador | No |
| `<supernode>/telemetry/receipt` | Consumidor | Supernodo del lote celular | No |
| `<node>/register` | Gateway | Consumidor | Sí, catálogo vigente |
| `<node>/register/<catalog_tag>` | Gateway | Consumidor | Sí, catálogo por huella |
| `<node>/register/<catalog_tag>/<fragment>` | Supernodo, para sí mismo o por delegación de ese nodo | Consumidor y Gateway observador | No |
| `<node>/health` | Gateway, a partir de la radio | Consumidor | No |
| `255/metrics` | Gateway | Consumidor | No |
| `<supernode>/cmd` y `<supernode>/cmd/response` | Gateway en la petición, supernodo en la respuesta | La otra parte del intercambio | No |
| `<supernode>/identity/request` y `<supernode>/identity/response/<fragment>` | Supernodo en la petición, Gateway en la respuesta | La otra parte del intercambio | No |
| `<supernode>/custody/request` y `<supernode>/custody/response` | Supernodo en la petición, Gateway en la respuesta | La otra parte del intercambio | No |

Los flujos de la tabla utilizan QoS 1. La telemetría, la salud y las métricas se suscriben por su tema concreto dentro del despliegue. `+/register/#` admite el catálogo vigente, las versiones por huella y los fragmentos. Los comodines forman parte del filtro de suscripción y los emisores publican en temas concretos.

Los cuerpos, validaciones e identificadores de cada flujo se definen en los contratos de [telemetría y catálogo](batch-format.md), [órdenes de catálogo](commands-format.md), [Modbus RAW](raw-modbus-format.md), [firmware en red](firmware-network.md), [persistencia](db-schema.md) y [certificados](../../server/api/certificate-lifecycle.md). Las operaciones remotas comparten `cmd` y `cmd/response` y se distinguen por su sobre. El consumidor de PostgreSQL procesa datos y catálogos. Las órdenes las coordina el Gateway.

## Autenticación y ámbitos

La instalación MQTT con certificados cliente utiliza TLS mutuo, identidad del certificado y ACL generadas desde el registro de la VM. El Gateway y el consumidor usan las familias permitidas de su despliegue. El supernodo publica en su dirección asignada y recibe únicamente sus órdenes, recibos y respuestas. Para el catálogo, el broker permite al supernodo escribir en `<node>/register/+/+` para su nodo y para cada propietario delegado. El Gateway publica los catálogos completos. El consumidor y el observador celular del Gateway comprueban que la forma del tema, la huella y el índice coincidan con el fragmento recibido. Las ACL también permiten al supernodo publicar salud propia. El recorrido de salud implementado en el nodo usa la radio y el Gateway lo publica.

La configuración generada vincula el identificador efectivo de cliente a la identidad autenticada en el listener público. El listener local permite al consumidor conservar un identificador de sesión estable. La sonda del visor utiliza una identidad propia y verifica conexión al broker. Para acreditar que una familia funciona se comprueban también la suscripción o la publicación y su procesamiento. Las fuentes vigentes son [la generación de ACL](../../server/api/mqtt_policy.py) y [la configuración de Mosquitto](../../server/api/mqtt_config.py).

El SIM7028 configura la CA, el certificado y la clave del cliente, la validación temporal y SNI. El alcance comprobado de la validación del nombre del broker se registra en el [ciclo de vida de certificados](../../server/api/certificate-lifecycle.md). El [instalador general](../../server/README.md#broker-y-seguridad-del-transporte) ofrece una preparación con contraseña. El modo con ACL por despliegue se habilita mediante la instalación separada de seguridad MQTT.

## Confirmaciones y recuperación

| Confirmación | Destino comprobado y efecto |
| --- | --- |
| ACK LoRa del Gateway | Aceptación de la muestra en SQLite. |
| ACK de custodia LoRa | Aceptación de la muestra por el supernodo. |
| PUBACK al Gateway | Recepción de la publicación por el broker. El Gateway marca las filas del lote como publicadas. |
| ACK MQTT del consumidor | El consumidor termina de procesar la entrada. Para una escritura correcta, el ACK sigue al COMMIT. Los rechazos permanentes detectados también se confirman para cerrar la entrega. |
| Recibo `telemetry/receipt` | PostgreSQL confirma las posiciones del lote celular guardadas. El supernodo libera únicamente esas posiciones al cotejar la huella del lote. |
| Respuesta de comando | La aceptación de la orden y su resultado se correlacionan por operación. Una confirmación MQTT corresponde al transporte. |

El Gateway utiliza la sesión limpia de Paho y reconstruye sus publicaciones pendientes desde SQLite. El supernodo abre sesión limpia, se vuelve a suscribir al conectar y conserva la cola de muestras en LittleFS. El consumidor usa una sesión persistente con identificador estable y confirmación manual. Al reconectar dentro del mismo proceso reutiliza los filtros previamente confirmados si el broker conserva la sesión. Una sesión perdida o un consumidor recién iniciado vuelve a suscribirse y recibe los catálogos retenidos. Ante un fallo de escritura, el consumidor revierte, desconecta sin enviar el ACK e intenta retomar la sesión para recibir de nuevo la entrada. La continuidad depende de la sesión, la capacidad de la cola del broker y su persistencia en disco.

Una muestra puede llegar repetida. El consumidor conserva una fila por `(origin, device_uid, boot_id, ts, seq)` dentro del despliegue. Conserva también el catálogo de captura y la primera vía guardada. El recibo de almacenamiento confirma los duplicados coincidentes. La salud se deduce de las recepciones, métricas y tiempos observados. Los emisores actuales no configuran Last Will.

## Escalabilidad y límites

El despliegue actúa como unidad de acceso y persistencia. El modelo de instalación asigna una VM a cada despliegue. El Gateway agrupa las lecturas pendientes de los nodos LoRa en publicaciones por lotes y conserva el origen en cada muestra. Se cuenta una conexión por Gateway, una por supernodo conectado y las conexiones de los servicios. Para dimensionar se miden la tasa de muestras, la tasa de mensajes, el tiempo de guardado, la cola durante cortes y los catálogos retenidos al suscribir un consumidor.

| Componente | Límite vigente de referencia |
| --- | --- |
| Gateway | Capacidad predeterminada de 1000 filas en SQLite, con descarte FIFO al llenarse. Hasta 50 filas por lote MQTT por defecto. |
| Supernodo | Cola persistente de 128 muestras compartida con la custodia. Un lote celular en vuelo, de hasta 16 muestras y 1024 bytes de JSON completo. |
| Observación celular del Gateway | Colas en memoria de 2000 lotes y 128 respuestas. Al llenarse se retira la entrada más antigua. La cola de fragmentos de catálogo carece de un límite explícito. |
| Mosquitto | Configuración generada por cliente de 20 mensajes salientes en vuelo y 10000 en espera. Hasta 65536 bytes por mensaje de aplicación. Límite de 1024 conexiones en el listener público y 8 en el local. |
| Consumidor | Un bucle de procesamiento por servicio. La inserción y el guardado del estado discurren en ese camino. Un segundo consumidor con el mismo identificador no aporta capacidad concurrente. |

Los límites anteriores son de configuración o implementación. Para establecer capacidad operativa se compara el caudal admitido con la latencia de guardado, la retención, el descarte y el tiempo de recuperación. Se configura la persistencia del broker de forma explícita en el entorno de operación y se verifica su efecto antes de atribuir garantías a un reinicio. Se comprueba la antigüedad de los pendientes, además de su número, y se conserva la distinción entre el PUBACK del Gateway y el guardado en PostgreSQL.

El coste de reentrega de catálogos se mide al suscribir de nuevo un consumidor. Puede crecer con las versiones retenidas. Se conservan las definiciones históricas que necesita el backlog. Una política de limpieza de reensambles completos o de catálogo retenido requiere comprobar que pueda reconstruirse la suscripción y que todas las muestras históricas sigan resolviendo su huella. Para escalar el consumidor, la primera unidad que se puede separar es el despliegue, con una identidad y una sesión por servicio. El paralelismo dentro de un despliegue requiere medir el guardado y revisar la coordinación de catálogo, recepción y confirmación.

El consumidor comprueba los tipos y rangos de las entradas de salud y métricas del Gateway antes de abrir la transacción. En telemetría valida que los valores se puedan almacenar como `real` de PostgreSQL. Los rechazos permanentes detectados cierran la entrega. La instrumentación distingue recepción, guardado y reentrega, y el dimensionamiento incluye los descartes por cola llena y el tiempo de recuperación. El recorrido de alta del instalador general y la activación mTLS requieren su propia comprobación de permisos e ingesta.

## Comparación con estándares e implementaciones

La garantía de QoS 1 y la duración de la sesión siguen el contrato de MQTT 3.1.1. El recibo de PostgreSQL es un contrato de aplicación de ModuLinkr, separado de las confirmaciones MQTT. [OASIS MQTT 3.1.1, secciones 3.1.2.4 y 4.3.2](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html).

AWS IoT Core documenta jerarquías de lo general a lo concreto y temas separados para telemetría y comandos. ModuLinkr utiliza un tema de ingesta por publicador y conserva la identidad del origen en cada lectura. La API de Gateway de ThingsBoard utiliza el mismo patrón de agrupación. La integración MQTT de ChirpStack organiza los eventos y comandos por aplicación y equipo para permitir suscripciones por dispositivo. [Diseño de temas en AWS IoT Core](https://docs.aws.amazon.com/whitepapers/latest/designing-mqtt-topics-aws-iot-core/mqtt-design-best-practices.html) · [API de Gateway de ThingsBoard](https://thingsboard.io/docs/reference/gateway-api/telemetry/) · [Integración MQTT de ChirpStack](https://www.chirpstack.io/docs/chirpstack/integrations/mqtt.html).

Sparkplug define un contrato adicional de temas, mensajes y estado de sesión para integración industrial. Ese contrato se evalúa como interfaz de integración cuando un consumidor lo exige. MQTT 5.0 define suscripciones compartidas. Su adopción como mecanismo de reparto requiere medir el cuello del consumidor y validar el soporte del broker y de los clientes, además de conservar la deduplicación vigente. [Especificación Sparkplug](https://sparkplug.eclipse.org/specification/) · [OASIS MQTT 5.0, sección 4.8.2](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html).

## Verificación

Se comprueba la sesión mediante SUBACK y se observa la retención real de las publicaciones. Una medida se acredita cotejando UID, sesión, hora, secuencia, catálogo y valores en el mensaje y en el destino. Se distinguen las pruebas locales con Mosquitto y PostgreSQL temporal, la observación física y el ensayo de capacidad sostenida. El [manual de Mosquitto](https://mosquitto.org/man/mosquitto-conf-5.html) define el alcance de los límites y de la persistencia del broker.
