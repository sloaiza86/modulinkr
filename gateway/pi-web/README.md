# Visor web del Gateway

El visor combina una API FastAPI con una interfaz React. Lee el estado del Gateway mediante SQLite y consulta los históricos en la API HTTPS del Servidor. El [manual](../../docs/help/manual/es.md) describe las tareas del operador.

**Ayuda** abre el índice con el buscador. El asistente de puesta en marcha conserva los enlaces a los pasos correspondientes. Los manuales se incluyen en el visor y se pueden consultar sin conexión.

## Funciones y fuentes

| Función | Fuente y alcance |
| --- | --- |
| Red y topología | Actividad, catálogo y recorridos de la Red ModuLinkr observados en SQLite |
| Medidas e histórico | Últimas lecturas locales y API HTTPS del histórico |
| Configuración | Ajustes del Gateway, alta del nodo por USB y edición mediante **Por USB** o **Por red (LoRa o NB-IoT)**. |
| Control | Escrituras declaradas en el catálogo y operaciones persistidas |
| Actualizaciones | Versiones, progreso e historial del Servidor, el Gateway, la radio LoRa y los nodos. |
| Diagnóstico y actividad | Salud, incidencias, recursos y eventos operativos |

El backend se organiza por módulos de API: [`netstatus.py`](netstatus.py), [`dataapi.py`](dataapi.py), [`configapi.py`](configapi.py), [`commandapi.py`](commandapi.py), [`otaapi.py`](otaapi.py) y los módulos de ajustes y supervisión. [`web_service.py`](web_service.py) reúne las rutas, autenticación y archivos estáticos.

El acceso de lectura a SQLite no convierte todas las API en operaciones de solo lectura. Configuración, comandos y mantenimiento utilizan persistencia y servicios privilegiados con sus propias validaciones. La ausencia de Internet afecta al histórico cloud y a servicios externos, mientras el estado local depende del gateway.

El [acceso integrado](identity-access.md) presenta los formularios en ModuLinkr. Keycloak comprueba las cuentas. El [servicio web](web_service.py) distingue la puesta en marcha, la recuperación y el acceso al espacio de trabajo.

## Interfaz web

La [interfaz](frontend/README.md) utiliza React, TypeScript, Vite y shadcn/ui. El script [`get_vendor.sh`](get_vendor.sh) obtiene los recursos de Topología y de programación mediante Web Serial. Los recursos instalados se sirven desde el propio Gateway.

En la primera configuración se accede a `/setup`. Cuando ya existe una configuración de identidad se requiere una sesión para abrir la raíz. Si falta la sesión, se redirige a `/login`. El módulo [`gui_v2.py`](gui_v2.py) sirve los archivos compilados desde el directorio indicado en `MODULINKR_GUI_V2_DIST` o desde `frontend/dist/`.

El [diseño funcional](../../docs/functional-design/README.md) recoge los recorridos y criterios de aceptación. La [referencia del código](../../docs/api/README.md) explica cómo generar la documentación de módulos y rutas.

## Configuración y seguridad

El [instalador del gateway](../pi-service/installer/README.md) prepara un entorno Python para el visor, HTTPS y `modulinkr-web.service`. La configuración operativa se guarda en `/etc/modulinkr/web.env`.

| Ajustes | Uso |
| --- | --- |
| `MODULINKR_DB` | Buffer SQLite compartido con el servicio del gateway |
| `MODULINKR_IDENTITY_CONFIG` | Archivo operativo privado del cliente Keycloak y de los límites de sesión |
| `MODULINKR_WEB_CERT`, `MODULINKR_WEB_KEY` | Certificado y clave HTTPS |
| `MODULINKR_API_URL` | Endpoint HTTPS de la API, normalizado a `/api/v1` |
| `MODULINKR_API_TRUSTED_ORIGIN` | Origen HTTPS autorizado para la API. Lo fija el operador durante la instalación en el entorno de root. |
| `MODULINKR_API_CERT_FILE`, `MODULINKR_API_KEY_FILE` | Identidad cliente operativa, por defecto `/etc/modulinkr/api-client/client.pem` y `client.key` |
| `MODULINKR_API_CA_FILE` | CA privada del servidor HTTPS; sin valor se usa `server-ca.pem` si existe o el almacén del sistema |
| `MODULINKR_WEB_SETTINGS` | Preferencias del visor |

Sin una configuración de identidad válida no se concede acceso anónimo al espacio de trabajo. El borrado de la cuarentena requiere una sesión y una revisión previa. La autorización se vincula al operador, al destino de la API y a la credencial utilizada. Solo se eliminan los registros revisados. El rechazo de un certificado de la API impide la consulta del histórico sin cerrar la sesión del navegador.

El cliente común reutiliza HTTPS con mTLS y valida nombre y cadena del servidor. Las consultas de `dataapi.py`, `eventsapi.py` y `systemapi.py` ya utilizan ese cliente, sin dependencia de Psycopg ni retorno a SQL. La VM utiliza un pool PostgreSQL local y transmite CSV progresivamente. El cambio de URL o de archivos de identidad sustituye el cliente para las siguientes peticiones y deja terminar las descargas activas. El respaldo de último valor conserva resultados válidos y vacíos durante 300 s, separado por destino, credencial, UID y nodo.

El visor reserva hasta cuatro trabajadores para las solicitudes de identidad. Las comprobaciones simultáneas de una misma sesión comparten la llamada activa. Si una comprobación no termina en 12 segundos, se devuelve un error transitorio a la API protegida y la llamada pendiente conserva su plaza hasta terminar. Las rutas públicas siguen atendiendo. Tras una respuesta transitoria, la comprobación se puede volver a solicitar al cabo de un segundo. Cada comprobación nueva vuelve a validar los permisos y la vigencia de la sesión.

La configuración del cliente incluye la URL, el identificador del Gateway y la vigencia del certificado. Una prueba con una URL en edición no cambia el destino guardado. El módulo [`cloud_identity.py`](cloud_identity.py) genera la solicitud y activa el certificado. El cliente rechaza el material de otro Gateway, las claves accesibles a otros usuarios y los certificados caducados.

El [alta en el Servidor](../../server/api/README.md) y la [renovación del certificado](cloud_renewal.py) mantienen separadas la identidad del equipo y la sesión de la persona que consulta el visor.

Para configurar o programar nodos, Web Serial requiere un navegador compatible y un contexto seguro. Ese USB se abre en el equipo que ejecuta el navegador. La radio LoRa se actualiza exclusivamente en el puerto USB del Gateway mediante la API; el navegador conserva la confirmación y el seguimiento. La preparación del RAK se define en [`rak-onboarding.md`](../../shared/protocol/rak-onboarding.md).

## Operación y mantenimiento

En una instalación nativa se consulta el servicio desde la terminal del Gateway.

```bash
sudo systemctl status modulinkr-web.service --no-pager
sudo journalctl -u modulinkr-web.service -n 100 --no-pager
```

La [guía de compilación](frontend/README.md) detalla las dependencias y las pruebas de la interfaz. Los [paquetes de actualización](../../shared/protocol/software-updates.md) incluyen los archivos del visor de la edición que se instala.

Los contratos de [configuración](../../shared/protocol/mesh-configuration.md), [control](../../shared/protocol/commands-format.md), [identidad](../../shared/protocol/identity-safety.md) y [tramas](../../shared/protocol/frame-format.md) delimitan las capacidades del visor. Las [pruebas locales](tests/) se complementan con la comprobación de cada dispositivo.


## Alta de la radio LoRa

En la primera configuración de la imagen de Raspberry Pi se puede consultar el código en la pantalla de la radio LoRa o en la consola HDMI. La pantalla de la radio no muestra la huella del certificado. Antes de continuar se comprueba la huella por HDMI o con una referencia independiente de confianza.

Si la pantalla de la radio no muestra el código, **Preparar la radio LoRa** comprueba la placa. Se conserva el firmware de una radio que responde. Si hace falta instalarlo, se confirma el modelo Heltec WiFi LoRa 32 V3 y se autoriza la sustitución. Solo cuando lo indique el asistente se desconecta y se vuelve a conectar la misma placa en el mismo puerto USB. Se dispone de 90 segundos para ambas acciones. Se mantiene la antena conectada. Al terminar se lee el código en la pantalla de la radio y se pulsa **Desbloquear Gateway** después de introducirlo.

En Raspberry Pi, Linux nativo y Docker Compose se prepara la radio una vez desbloqueado el Gateway. En **Preparar la radio LoRa** se consulta la versión que responde por USB. Si se necesita instalar o actualizar el firmware, se comprueban el modelo y el puerto antes de confirmar la escritura. La falta de respuesta también puede deberse al cable o a la alimentación. En ese caso se corrige la conexión y se pulsa **Comprobar de nuevo**.

La [API de puesta en marcha](setup_api.py) exige la sesión local para las operaciones posteriores al desbloqueo. En `POST /api/setup/radio-preparation` se envían solo `action` y `confirmation`. Para consultar la placa se usa `check` con `null`. Para escribir se usa la acción propuesta, `install` o `update`, y el identificador de esa comprobación. La confirmación caduca a los cinco minutos. Con `GET` se consulta el estado de la operación sin volver a iniciarla.

Cuando la radio está lista se continúa a **Red LoRa**. En una instalación nueva se elige el perfil. En una restauración se confirma la variante física antes de seleccionar la copia. La [decisión de arquitectura](../../docs/adr/015-heltec-setup.md) describe quién controla el puerto.

## Actualizaciones

En **Configuración**, dentro de **Operación**, se abre **Actualizaciones**. Se muestran primero las operaciones activas y programadas. Descargar un paquete lo prepara para su instalación. La instalación requiere una confirmación aparte.

En **Nodos** se puede programar una actualización por red o conectar un nodo por USB al equipo donde se abre el visor. Por red se consulta el resultado de cada nodo. Un equipo sin conexión se distingue de otro que todavía no ha confirmado el arranque. Por USB se comprueban la identidad y las versiones antes de instalar. El historial permite recuperar los resultados al volver a la pantalla. Las operaciones de radio se conservan en la memoria del servicio hasta un máximo de ocho.

### Actualización de la radio desde el Gateway

Para actualizar la radio LoRa se mantiene su conexión USB con el Gateway. Se comprueba la versión disponible y se confirma la operación. El Gateway programa la imagen verificada, vuelve a iniciar el servicio de comunicaciones y comprueba la versión de la radio. El navegador no abre ese puerto USB.

El [instalador del Gateway](../pi-service/installer/README.md) incorpora la [API de radio](radioapi.py), el [procedimiento de programación](radio_firmware.py) y sus dependencias. El [manual de actualización](../../docs/help/manual/es.md#16-actualizar-el-sistema-y-los-dispositivos) distingue la actualización de la radio y la de los nodos.
