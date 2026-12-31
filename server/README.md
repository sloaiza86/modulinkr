# Servidor ModuLinkr

El Servidor reúne la API, la gestión de identidad, Mosquitto, PostgreSQL y el consumidor MQTT de un despliegue. El intermediario recibe las publicaciones del Gateway y de los supernodos. El consumidor procesa la telemetría, los catálogos y los datos de estado. Los servicios se pueden instalar de forma nativa o mediante [Docker Compose](../deploy/server/).

## Componentes e instalación

[`install.sh`](install.sh) ofrece `broker`, `database`, `consumer` o `all`. El modo interactivo solicita los datos de cada componente; `--components` selecciona el alcance y `--config` carga ajustes no sensibles. El modo `-y` omite preguntas y requiere que los valores necesarios ya estén disponibles.

| Componente | Implementación y resultado |
| --- | --- |
| Broker | [`lib/mosquitto.sh`](lib/mosquitto.sh): Mosquitto, autenticación y listener TLS |
| Base | [`lib/database.sh`](lib/database.sh): PostgreSQL, roles, memoria, swap y migraciones |
| Consumidor | [`lib/consumer.sh`](lib/consumer.sh): código en `/opt/modulinkr/consumer`, entorno Python y unidades systemd |
| API y autoridad de certificación | [`install_api.sh`](install_api.sh) prepara la API REST, Nginx y step-ca |
| Consultas externas | [Acceso de lectura por SSH](query-access.md) con credenciales individuales y cuatro vistas de PostgreSQL |
| Identidad de usuarios | [`install_keycloak.sh`](install_keycloak.sh) prepara el servicio y el ámbito `modulinkr` |

La instalación conjunta prepara el consumidor después de la base, para reutilizar sus credenciales. Se instala PostgreSQL 16 estándar tanto en el sistema nativo como en contenedores. Una reinstalación conserva la precarga configurada en la base existente. Una copia que declare extensiones requiere un destino compatible con esas versiones. El ajuste de memoria y swap depende de la configuración de instalación. Reejecutar reutiliza datos y credenciales, pero puede actualizar paquetes y reiniciar servicios.

Las contraseñas se solicitan o generan en la máquina de destino y se guardan en archivos protegidos bajo `/etc/modulinkr/`. El archivo de [ejemplo](config/modulinkr-server.conf.example) debe contener exclusivamente ajustes no sensibles. Una configuración distribuida no debe copiar secretos de otra instalación.

La [gestión de identidad](keycloak/README.md) permite preparar el ámbito, el administrador inicial y la recuperación de acceso. Para exponer el servicio se configura [HTTPS para el despliegue](keycloak/https-installation.md).

## Broker y seguridad del transporte

El consumidor utiliza el intermediario local. La [configuración de seguridad MQTT](install_mqtt_security.sh) habilita la escucha TLS, de forma predeterminada en el puerto 8883, con identidad individual y permisos por despliegue. La conexión del consumidor permanece en la interfaz local.

El Gateway y el consumidor validan el broker. El SIM7028 configura la CA, el certificado y la clave de cliente, la validación temporal y SNI. La autenticación MQTT y la identidad física incluida en las muestras tienen responsabilidades distintas. La emisión, renovación, revocación y el alcance de la prueba de certificados del SIM7028 se describen en [el ciclo de vida de certificados](api/certificate-lifecycle.md).

La [organización de MQTT](../shared/protocol/mqtt-topics.md) recoge temas, emisores, permisos, sesiones, confirmaciones y límites. Los cuerpos de los lotes y el recibo de almacenamiento están en [el contrato de telemetría](../shared/protocol/batch-format.md). El Gateway coordina los comandos hacia el supernodo.

El [acceso MQTT externo](external-mqtt.md) permite consultar puntos concretos y solicitar escrituras de catálogo mediante una segunda instancia de Mosquitto con TLS en TCP 8885. La autorización se concede por cliente y punto. La integración se instala desactivada.

El [servidor MCP](external-mcp.md) permite consultar mediciones, histórico y estadísticas y solicitar escrituras Modbus. Se conceden permisos por aplicación, cuenta y punto. La administración utiliza la API privada del Gateway y del Servidor. La preparación del servicio es independiente de la instalación general.

## Modelo de datos

PostgreSQL conserva el histórico central. Cada despliegue tiene un Gateway de referencia y su base de datos se identifica mediante `ml_<UID del Gateway>`. SQLite en el Gateway conserva las muestras pendientes y el estado local. Para detectar duplicados se utilizan el equipo, el arranque, la captura, la secuencia y el origen. El catálogo determina cómo se interpreta cada lectura.

[`db/apply_migrations.sh`](db/apply_migrations.sh) aplica los archivos numerados que no consten en `schema_migrations` y comprueba sus hashes. Las migraciones aplicadas son inmutables. El conjunto llega a 009: identidad física, métricas, recursos y eventos operativos complementan las tablas iniciales. El esquema completo y las operaciones excepcionales de recuperación se describen en [`db-schema.md`](../shared/protocol/db-schema.md).

El rol del visor tiene lectura y borrado limitado a cuarentena. La eliminación confirmada se delimita en la API por los registros revisados. No concede borrado general de medidas. Los lectores de despliegues se registran en `public.deployment_readers`.

El visor accede a la [API del Servidor](api/README.md) por HTTPS con autenticación mutua. Cada Gateway utiliza su propio certificado. Los datos se consultan mediante conexiones locales del Servidor a PostgreSQL. El acceso de otras aplicaciones se gestiona por separado mediante [clientes de consulta](query-access.md).

## Validación

Se comprueban por separado la [API](api/README.md), el [consumidor](consumer/README.md) y el estado de las migraciones. Se verifican el acceso por identidad, el almacenamiento y la autorización de consultas en un despliegue de prueba.
