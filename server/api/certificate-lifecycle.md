# Ciclo de vida de certificados

La API, el Gateway, los supernodos y el consumidor MQTT utilizan identidades separadas. La autoridad intermedia se ejecuta en la VM dedicada de cada despliegue. El respaldo cifrado de la raíz permanece bajo custodia del administrador, fuera de la VM y del repositorio; el ordenador de custodia no participa en la operación ni firma las altas ordinarias.

## Vigencia y renovación

Los certificados cliente nuevos duran 365 días. La renovación comienza 90 días antes del vencimiento y conserva la clave privada del equipo. Ese margen permite reintentar durante periodos sin conectividad. Una credencial que ya ha caducado requiere recuperación administrativa o USB, según el equipo; no se acepta como autenticación vigente.

Se fija el aviso a 30 días y el nivel crítico a 7 días para las hojas de un año. En hojas de menor duración se usa el menor plazo entre 30 días y un tercio de la vigencia para el aviso, y entre 7 días y un décimo de la vigencia para el nivel crítico. Las fechas se calculan en UTC a partir de la hoja pública. La vigencia empieza en `notBefore` y el vencimiento se alcanza en `notAfter`. La política informa de fechas e intervalos; la confianza, revocación y disponibilidad se comprueban por sus mecanismos propios.

| Certificado | Vigencia y renovación |
| --- | --- |
| Cliente de API del Gateway, publicación y sonda MQTT del Gateway, supernodo y consumidor MQTT | 365 días. El cliente empieza a renovar con 90 días de margen. Se verifica la hoja candidata antes de sustituir la activa. |
| Servidor MQTT del listener local del consumidor | La preparación local genera hojas de 365 días. Vuelve a generar la hoja cuando quedan 90 días, conservando la clave y la confianza local del consumidor. |
| HTTPS del visor en el Gateway | Se mide la hoja instalada. El instalador actual genera un certificado local de 3650 días al no haber un par instalado. Un visor existente conserva su certificado y su confianza. La emisión y renovación administradas se aplican al aprovisionamiento de certificados. |
| TLS público o de la organización para visor, API o broker | Se mide la vigencia expedida por la autoridad. Con ACME se sigue la ventana de renovación del emisor cuando está disponible. Con un certificado aportado se sigue el procedimiento de la organización. |
| Raíz e intermedia de la autoridad privada | Se supervisa el vencimiento de cada autoridad. El recambio se prepara con solapamiento y distribución previa de confianza a los clientes. La raíz privada conserva su custodia fuera de la VM. |

El plazo de 365 días pertenece al perfil de clientes de la autoridad privada. El máximo público de certificados TLS de servidor es de 200 días para emisiones desde el 15 de marzo de 2026, 100 días desde el 15 de marzo de 2027 y 47 días desde el 15 de marzo de 2029. La emisión pública necesita un identificador que la autoridad pueda autorizar. El nombre local que utiliza el Gateway conserva la opción de confianza privada. [CA/B Forum SC081v3](https://cabforum.org/2025/04/11/ballot-sc081v3-introduce-schedule-of-reducing-validity-and-data-reuse-periods/BR-SC081v3.pdf) · [ACME Renewal Information](https://www.rfc-editor.org/rfc/rfc9773.html)

Cuando la instalación usa plazos propios, el valor emitido por la autoridad gobierna la caducidad. El bloque de gestión de certificados decide los ajustes que se exponen para cada emisor. Los avisos por correo utilizan el sistema de alarmas de la VM una vez configurado SMTP.

El temporizador horario `modulinkr-api-identity.timer` ejecuta la renovación del certificado cliente de API del Gateway y la de sus dos identidades cliente de MQTT. Intenta las tres operaciones aunque falle una y conserva el resultado fallido de la unidad cuando alguna no termina. La operación utiliza la URL actual de `web.env`, conserva el identificador de solicitud ante errores y aplica reintentos con espera. La sustitución del certificado API exige comprobar finalidad, UID, clave, cadena y acceso con el candidato. Los clientes HTTP anteriores terminan sus consultas o descargas antes de retirarse. No se reinicia el visor ni se incorpora la firma a cada consulta.

La respuesta de renovación de API y MQTT incorpora las fechas de renovación y de aviso. El estado local del Gateway expone `local.certificates` con cuatro hojas, el HTTPS del visor y los tres clientes del Gateway. Los tiempos se expresan en segundos UTC. Se distingue una hoja ausente, ilegible, todavía no válida, activa, próxima a vencer, crítica o caducada. La indicación de renovación automática describe la política del tipo de certificado. La configuración efectiva del temporizador se verifica por separado.

El Gateway tiene certificados distintos para API, publicación MQTT y prueba de conexión MQTT. La prueba utiliza su propia identidad para evitar expulsar la sesión operativa al conectarse al broker. El publicador detecta los archivos renovados y cambia su conexión cuando se han confirmado sus publicaciones en curso. Un fallo conserva los datos pendientes en SQLite y no reinicia el servicio de radio.

El supernodo solicita la renovación por su conexión MQTT autenticada. El Gateway comprueba su asignación local y tramita la CSR ante la API. La VM exige la misma clave pública de una identidad vigente, limita el propósito y firma. La respuesta pública se fragmenta en bloques de 480 bytes, con longitud, identificador y SHA-256; cada publicación cabe en el límite de 1024 bytes del SIM7028. El nodo conserva el certificado anterior hasta comprobar la conexión con el nuevo. Una firma fallida puede reintentarse después de una desconexión larga con el mismo actor, UID, propósito y CSR, sin regenerar la clave.

El consumidor dispone de su propio certificado y renovación horaria. Se conecta mediante mTLS al listener local `127.0.0.1:8884`, cuya identidad de servidor se fija con un certificado público local. Ese listener permite conservar el `client_id` de su sesión persistente durante el retiro de la contraseña. El listener exterior exige que el broker derive el `client_id` del certificado para impedir que un supernodo expulse al Gateway copiando su identificador.

## Alta desde la GUI y configuración

### Aprovisionamiento del HTTPS del visor

La VM autoriza la emisión para el despliegue autenticado por el certificado cliente de API del Gateway. El Gateway prepara la CSR y conserva la clave que corresponde al visor. La política de la VM fija modo, UID del despliegue y nombres autorizados en `/etc/modulinkr/viewer-certificate-policy.json`. El nombre del visor debe figurar en esa autorización. El perfil privado `viewer_https` usa una credencial de emisión propia y entrega hojas solo para TLS de servidor. Las hojas del visor se guardan en un registro separado de las identidades cliente de API y MQTT. [Plantillas de step-ca](https://smallstep.com/docs/step-ca/templates/)

El modo de organización recibe la hoja firmada para la CSR y su cadena pública. Si la organización usa una raíz privada, se instala la raíz autorizada por el administrador en el Gateway y en los navegadores que corresponda. Si se usa el almacén público del sistema, la cadena debe quedar validada por ese almacén. El modo público trabaja con un nombre DNS verificable y emite mediante el proveedor ACME configurado en la VM. La verificación DNS-01 permite un visor en LAN con un dominio controlado. El nombre `gateway.local` utiliza confianza privada. [Validación DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge) · [Certbot con CSR](https://eff-certbot.readthedocs.io/en/stable/using.html)

El almacén de organización utiliza `organization-chain.pem` y, cuando hace falta, `organization-root.pem` bajo el directorio del despliegue en `/etc/modulinkr/viewer-certificates`. El modo público utiliza `certbot.ini` en el mismo directorio, con el proveedor DNS y sus credenciales configurados por el administrador fuera del repositorio. La clave del visor no forma parte de esos archivos. La misma solicitud conserva su identidad mientras se firma. En ACME el Gateway consulta el resultado con el mismo identificador mientras el emisor valida el dominio.

En la primera instalación, cuando falta la identidad cliente o no se alcanza la VM, el Gateway puede preparar localmente el HTTPS. El instalador conserva el par cuando ya existe. Un par de servidor nuevo debe corresponder a la clave local, cubrir el nombre HTTPS del visor y encadenar a la autoridad prevista. El archivo descargado desde `/cert` se reconstruye solo con certificados públicos. Una raíz privada debe instalarse como confianza antes de que Chrome abra el visor con la hoja nueva. El HTTPS local permite iniciar el servicio del Gateway sin Internet. El inicio de sesión sigue el flujo de identidad del despliegue. [Confianza local en Chrome](https://chromium.googlesource.com/chromium/src/+/main/net/data/ssl/chrome_root_store/faq.md#how-does-the-chrome-certificate-verifier-integrate-with-platform-trust-stores-for-local-trust-decisions)

Para verificar el perfil de HTTPS se comprueba la cadena del certificado, su uso exclusivo para el servidor, la correspondencia con la solicitud de firma y el rechazo de un nombre fuera de la política.

Se comprueban por separado el certificado local y el firmado por la autoridad de la organización. Si el nombre o la cadena de confianza no coinciden, se detiene la conexión. La reinstalación debe conservar el certificado vigente y mantenerlo disponible si se rechaza el nuevo. La emisión pública requiere un dominio y un proveedor DNS autorizados para el despliegue.

### Identidades de los nodos

La configuración nueva del nodo utiliza JSON 3.8. Un supernodo declara `transport.mqtt` con `host`, `port`, `tls: true` y `authentication: "client_certificate"`. No se aceptan `user` ni `password`. El APN permanece en `transport.nbiot`. Los nodos normales no reciben una identidad MQTT y la seguridad LoRa permanece sin cambios.

Al guardar un supernodo conectado por USB, el ESP32 genera o recupera su clave RSA de 2048 bits y entrega únicamente la CSR pública. El Gateway vincula la solicitud con la sesión humana y la identidad física, y la VM firma automáticamente. La GUI transmite el certificado y las cadenas públicas al equipo. La clave privada permanece en NVS, en el espacio `ml-mqtt`, y solo se entrega al módem por su UART local. El certificado y su candidato se conservan fuera de `config.json`. Este almacenamiento no acredita resistencia a extracción física ni cifrado de la flash.

La GUI distingue emisión, instalación y conexión comprobada. Una confirmación USB posterior consulta el registro de la VM y admite la huella cambiada por una renovación automática. Cambiar el número del supernodo exige el alta autorizada desde la sesión humana; la renovación MQTT no puede cambiarlo. Los permisos de custodia anteriores se retiran y se vuelven a comprobar cuando cambia una asignación.

## Inventario y solicitudes desde el visor

Configuración incluye Certificados en Conexiones de GUI V2. El Gateway consulta las hojas públicas instaladas y el inventario del despliegue en la VM. El inventario central identifica el certificado cliente con el que se autenticó la consulta y señala dónde consta una emisión, dónde hay una hoja configurada y dónde se ha comprobado la conexión. Cuando la consulta central falla, el visor conserva la información local accesible con una sesión vigente.

En la VM, `server/install_api.sh --certificate-inventory` habilita la publicación periódica de las hojas públicas configuradas en Nginx y Mosquitto, además de la del consumidor. Las copias quedan en `/var/lib/modulinkr-certificate-inventory` con acceso para el servicio API. El manifiesto manual de `/etc/modulinkr/certificate-inventory.json` tiene prioridad. Las rutas y la vigencia se leen de archivos configurados. La publicación de una hoja no certifica qué presenta un listener hasta comprobar el enlace.

Las solicitudes del Gateway conservan la huella esperada, el identificador y la fase. El operador que inicia una solicitud interrumpida puede reintentar con el mismo identificador. El alta o la renovación de clientes MQTT del Gateway requiere una identidad API utilizable. Los clientes que alcanzan su fecha de renovación utilizan los mecanismos de la API y del broker. La recuperación de la identidad API del Gateway se realiza por la ruta administrativa de la VM. La recuperación del supernodo se realiza por USB con una clave nueva cuando la anterior haya sido revocada.

En el visor se prepara una hoja conforme al emisor habilitado para el despliegue. La solicitud a la organización permite descargar la CSR y conservar la clave en el Gateway. La organización devuelve su cadena mediante `organization-chain.pem` y, si corresponde, `organization-root.pem` bajo el directorio operativo de certificados de ese despliegue en la VM. Se instala previamente la raíz de confianza de esa organización en el Gateway. Tras registrar el material se reintenta la misma solicitud. La descarga de confianza del visor activo se mantiene separada de la del candidato.

Para un certificado del visor gestionado mediante ACME público, el instalador habilita `modulinkr-viewer-renewal.timer` cuando se selecciona el par administrado. Se empieza a renovar al entrar en el último tercio de la vigencia, con un máximo de 30 días de margen. La VM emite la hoja para el mismo nombre y el Gateway conserva la clave. El Gateway valida el candidato con la confianza pública antes de sustituir la hoja. Comprueba después una conexión HTTPS al nombre del visor y restaura la hoja anterior si falla. Un diario conserva el estado si se interrumpe la comprobación. La selección de otra autoridad parte del procedimiento de aprovisionamiento del despliegue.

El administrador puede registrar la retirada de una credencial de supernodo vinculada y vigente. Si hay varias hojas vigentes para la identidad, se usa el procedimiento administrativo de retirada completa. La aplicación de la revocación sigue el sincronizador MQTT. Este publica la CRL y reinicia el broker cuando hace falta retirar sesiones. La interfaz distingue el registro de la revocación de su aplicación al broker.

## Permisos y retirada de identidades

Mosquitto utiliza certificados cliente, ACL y CRL firmada por step-ca. El consumidor solo lee su despliegue. El Gateway conserva sus operaciones de telemetría, catálogos, salud y comandos. Cada supernodo publica bajo su propio número y solo recibe los comandos y respuestas destinados a él.

Los temas actuales de catálogos se conservan. Para publicar un catálogo ajeno, el supernodo solicita permiso indicando propietario y UID. El Gateway contrasta ambos con su registro y la VM prepara la autorización exacta. La respuesta autoriza la publicación después de que el sincronizador haya aplicado esa versión de la ACL. No se confirma al propietario una publicación pendiente de permiso.

El sincronizador revisa permisos y revocaciones cada diez segundos. Los cambios ordinarios recargan Mosquitto. Una nueva revocación o caducidad provoca un reinicio para retirar sesiones abiertas y cachés TLS anteriores. Si la CA no está disponible, la ACL bloquea el propósito y UID afectados mientras se publica la revocación firmada. Una clave revocada no puede obtener otro número de serie mediante renovación automática.

La retirada administrativa utiliza `api.admin revoke-identity` con UID y propósito. La recuperación del supernodo requiere retirar primero sus certificados, aplicar la política y restablecer únicamente su identidad MQTT con `CFG.MQTT.RESET` por USB. El siguiente guardado genera una clave nueva. Ese comando no borra claves, contadores ni configuración LoRa. La recuperación del Gateway exige una nueva clave en su directorio operativo y autorización administrativa; no se realiza desde el navegador.

## Instalación y alcance de la evidencia

`server/install_api.sh` actualiza el perfil de step-ca a 365 días sin recuperar la raíz privada. `server/install_mqtt_security.sh` prepara certificados, confianza, ACL, CRL y temporizadores. Sin `--activate` conserva el listener y la entrada de mediciones existentes. La activación explícita cambia el broker y el consumidor, conserva su sesión persistente y restaura la configuración anterior si falla el arranque.

En Ubuntu, la preparación conserva AppArmor y añade al perfil local de Mosquitto permiso de lectura sobre los dos archivos concretos del listener privado: `/etc/mosquitto/modulinkr-local/server.pem` y `server.key`. Se respetan las reglas locales existentes. Si la recarga falla, se restaura el archivo anterior y se detiene la preparación antes de activar el broker. Los permisos ordinarios de Unix no sustituyen esta autorización de AppArmor.

La plantilla de certificados cliente y la CRL declaran la misma distribución, `http://127.0.0.1:9001/1.0/crl`. El sincronizador obtiene esa CRL en la VM y la instala para Mosquitto; el Gateway y el supernodo no necesitan alcanzar esa dirección local. La coincidencia entre el punto de distribución del certificado y el alcance de la CRL evita el rechazo `different CRL scope` de OpenSSL. El ajuste del perfil conserva las claves y actualiza la plantilla de futuras emisiones; un certificado ya emitido requiere renovación para incorporar ese campo. Este requisito de step-ca se describe en su [guía de producción](https://smallstep.com/docs/step-ca/certificate-authority-server-production/).

Antes de exigir certificados de cliente en el acceso externo se comprueba el aprovisionamiento de todos los publicadores y se verifica la conexión física del SIM7028. Se prueba también que el broker rechace una conexión sin certificado.

Las pruebas locales ejercitan HTTPS con mTLS, firma y CRL reales de step-ca, rechazo y permisos con Mosquitto, conservación de mensajes QoS 1 y catálogos retenidos, y el código criptográfico y el reensamblado C++ con mbedTLS 2.28.7. La compilación de ESP32 se realiza desde PlatformIO en VS Code. Esta evidencia se distingue de la instalación en Ubuntu, la verificación en el equipo y la comprobación del módem.

Permanecen pendientes las pruebas físicas del módem con CA o nombre incorrectos, certificado revocado o caducado, corte de alimentación y recuperación completa por USB. SNI y `authmode=2` configurados no bastan para declarar comprobada la validación de nombre del SIM7028. Renovar una hoja por USB no equivale a comprobar esos escenarios ni a validar una renovación autónoma a los 90 días del vencimiento.
