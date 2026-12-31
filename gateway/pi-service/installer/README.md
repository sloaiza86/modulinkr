# Instalador del Gateway

El Gateway y el visor se instalan con APT, Python y systemd. La imagen para Raspberry Pi ejecuta el instalador durante el primer arranque. En PC se utiliza el paquete de instalación nativa. Docker Compose tiene su propia composición y su actualizador del anfitrión.

## Instalación nativa en PC

Se necesita un PC dedicado con Debian o Ubuntu de 64 bits, arquitectura amd64 o arm64, Python del sistema 3.11 o posterior, systemd, acceso administrativo, IPv4 estable y el puerto TCP 443 libre. Se requiere acceso a los repositorios de la distribución y a PyPI. Se instala NetworkManager. No se añade un repositorio APT de ModuLinkr. Se recomienda conectar Ethernet antes de empezar. La recuperación por Wi-Fi requiere un adaptador compatible con el modo de punto de acceso.

Con el PC apagado se conecta la antena a la radio LoRa (Heltec WiFi LoRa 32 V3) y después la radio a un puerto USB de datos del PC. Se enciende el equipo. Se puede utilizar una placa nueva. El paquete del Gateway incluye el firmware de la radio y el material firmado para instalar el Servidor.

### Instalación inicial

Se necesita Bash, curl, OpenSSL 3 y la clave pública de confianza de ModuLinkr. Se obtiene la clave por un canal independiente y se guarda como `update-catalog.pub` en el directorio desde el que se va a ejecutar el bloque. Se comprueba que la guía corresponde a la versión publicada.

En una terminal privada del PC se ejecuta el bloque completo. Antes de solicitar permisos de administración se comprueban la firma de la lista de sumas y la suma SHA-256 del paquete elegido para el equipo. Si falla una comprobación, se detiene el proceso.

```bash
(
  set -eu
  . /etc/os-release
  arch=$(dpkg --print-architecture)
  case "$ID:$arch" in debian:amd64|debian:arm64|ubuntu:amd64|ubuntu:arm64) ;; *) echo "$ID $arch" >&2; exit 1 ;; esac
  key="$PWD/update-catalog.pub"
  version=1.1.0
  file="modulinkr-gateway_${version}_$arch.deb"
  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  cd "$dir"
  for f in SHA256SUMS SHA256SUMS.sig "$file"; do
    curl -q -fsSLO --proto '=https' "https://github.com/sloaiza86/modulinkr/releases/download/v$version/$f"
  done
  openssl pkeyutl -verify -rawin -pubin -inkey "$key" -in SHA256SUMS -sigfile SHA256SUMS.sig
  awk -v f="$file" '$2 == f {print $1 "  " f}' SHA256SUMS | sha256sum --strict -c -
  sudo apt-get update
  sudo apt-get install --no-install-recommends --no-remove --reinstall "./$file"
  sudo /usr/lib/modulinkr-gateway/install.sh
)
```

APT instala el paquete y sus dependencias. Si hay varios puertos, se elige en la lista la ruta del puerto de la radio LoRa. Se da preferencia al enlace estable de `/dev/serial/by-id/`. Si falta la placa, se conecta y se reanuda con `sudo /usr/lib/modulinkr-gateway/install.sh`.

Tras el arranque de los servicios, la terminal muestra la dirección de acceso, la huella TLS y el código de configuración. Antes de introducirlo se comprueban la dirección y la huella del certificado del Gateway o de su autoridad de confianza. El código caduca a los 15 minutos. Para consultarlo desde una terminal privada se ejecuta `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code`. La salida no admite redirección. Si ya hay una sesión abierta, se continúa en ella.

Tras desbloquear el Gateway se sigue el [mismo procedimiento de alta](../../pi-web/README.md#alta-de-la-radio-lora) que en Raspberry Pi y Docker Compose. Con la radio preparada se confirma la banda, se configura la red LoRa y se vincula el Servidor. Se comprueban la identidad del Gateway, la recepción de tramas y la llegada de medidas al Servidor.

### Reanudación

Si se interrumpe el alta, se corrige el fallo y se repite el bloque con la misma versión. La marca en `/var/lib/modulinkr-native.pending` identifica el contenido verificado. Se conserva junto con las claves, los datos y la configuración. El instalador rechaza otra instalación sobre un Gateway ya preparado. La versión instalada queda en `/opt/modulinkr/update-versions/gateway`. Las actualizaciones posteriores se gestionan desde el visor.

## Preparación del paquete

En el entorno de compilación de Linux se parte del visor compilado en `gateway/pi-web/frontend/dist`, de los recursos de `gateway/pi-web/get_vendor.sh` y de la imagen de radio verificada y del archivo firmado `nodes.tar.gz` de la misma revisión. Se verifica la firma del nodo y su correspondencia con el código fuente antes de incluir las dos imágenes en el instalador. Se indica en `MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY` la ruta a la clave pública de publicación del nodo. Desde la raíz de la revisión se genera el paquete para un Servidor existente con Python 3.12 y las dependencias de verificación instaladas.

```bash
python3 -IB tools/build_gateway_install.py "$RUNNER_TEMP/packages" --version "$VERSION" \
    --nodes "$RUNNER_TEMP/nodes.tar.gz" --revision "$GITHUB_SHA" --gateway-only
```

Para incluir el instalador del Servidor se usa en su lugar el directorio con `server-install.tar.gz` y `server-install.sig` de la misma versión.

```bash
python3 -IB tools/build_gateway_install.py "$RUNNER_TEMP/packages" --version "$VERSION" \
    --nodes "$RUNNER_TEMP/nodes.tar.gz" --revision "$GITHUB_SHA" --server-material "$RUNNER_TEMP/server-material"
```

`VERSION` contiene la versión numérica sin prefijo. Se usa `dpkg-deb` para crear un paquete por arquitectura en `$RUNNER_TEMP/packages`. Se muestra la suma SHA-256 de cada paquete. La firma de la entrega y su publicación se realizan por separado. El comando de preparación no acredita que el paquete esté publicado.

## Instalador interno

[`install.sh`](install.sh) coordina [`lib/gateway.sh`](lib/gateway.sh) y [`lib/web.sh`](lib/web.sh). [`lib/common.sh`](lib/common.sh) contiene preguntas, comprobaciones y lectura de configuración. El archivo de [ejemplo](config/modulinkr-gateway.conf.example) describe ajustes no sensibles.

El modo directo del instalador interno es interactivo. `--config` permite cargar ajustes y `-y` evita preguntas cuando ya se dispone de los datos necesarios. Los puertos se detectan o seleccionan según los dispositivos disponibles.

## Resultado de la instalación

El instalador crea la cuenta de sistema `modulinkr-svc`, con contraseña bloqueada y sin inicio de sesión. El gateway y el visor usan esa cuenta, que recibe acceso al puerto serie, al journal y a las operaciones privilegiadas concretas del visor. Se conserva la cuenta administrativa que ejecuta el instalador.

El código y los entornos Python se instalan bajo `/opt/modulinkr`, con propiedad de root. El buffer y el estado compartido se mantienen en `/var/lib/modulinkr-data`, con acceso de la cuenta de servicio. Se instalan las dependencias, se escribe `/etc/modulinkr/gateway.env` y se genera `modulinkr-gateway.service`.

Si se selecciona el visor, se prepara su entorno, se comprueba la compilación del visor, se configura HTTPS y se genera `modulinkr-web.service`. Se instala también el procedimiento de radio USB del Gateway: esptool 5.6.0, el helper protegido de pausa y restauración y su regla sudo acotada. Los ajustes del visor se guardan en `/etc/modulinkr/web.env`.

El histórico requiere una URL HTTPS y una identidad de cliente. El instalador prepara HTTPX y Cryptography y crea `/etc/modulinkr/api-client` con modo `0700`. La solicitud de certificado se asocia a la identidad física del Gateway. Los reintentos conservan la clave. Tras el [alta en el Servidor](../../../server/api/README.md) se activa la respuesta pública en el Gateway. El acceso al estado local y la consulta del histórico se comprueban por separado.

Con el visor habilitado se instala también el actualizador y la clave pública con la que verifica las Releases. El apartado Actualizaciones se conecta a la VM con la misma identidad del Gateway que utiliza el histórico. La credencial de lectura de GitHub se configura una vez en la VM por el administrador.

La reejecución del instalador interno sobre esa estructura reutiliza la cuenta, el buffer, la configuración y los secretos. Actualiza dependencias y unidades y puede reiniciar los servicios. Si encuentra unidades o datos con rutas anteriores, el instalador se detiene y conserva la instalación existente para una migración explícita.

Con el visor habilitado, las acciones de configuración se instalan desde el paquete seleccionado en `/usr/local/libexec/modulinkr-web`, bajo propiedad de root. La regla `/etc/sudoers.d/modulinkr-web` se valida y reemplaza la anterior. Solo autoriza los ejecutables instalados, sin argumentos para las acciones que leen la entrada estándar y con dos operaciones explícitas para Wi-Fi. Los intérpretes de los ayudantes no importan módulos del entorno del visor.

El instalador completo se ejecuta desde una copia verificada preparada por el administrador y aplica la separación de cuentas en instalaciones nuevas.

## Credenciales y conservación

La clave de red y las contraseñas se solicitan sin eco. Los archivos de entorno quedan protegidos para root; systemd los lee antes de iniciar el proceso con el usuario operativo. El archivo de configuración distribuido no debe contener secretos.

El buffer contiene identidad, muestras y operaciones. Se conserva junto con los archivos operativos al actualizar una instalación; sustituirlo por uno vacío no es un procedimiento de actualización. Los paquetes parciales de mantenimiento requieren el árbol y las unidades que cada instalador comprueba.

## Comprobación operativa

Después de ejecutar el instalador desde la ubicación elegida para el árbol del gateway, en una terminal del gateway se comprueban las unidades:

```bash
sudo systemctl status modulinkr-gateway.service modulinkr-web.service --no-pager
sudo journalctl -u modulinkr-gateway.service -u modulinkr-web.service -n 100 --no-pager
```

Se contrasta recepción de radio, acceso HTTPS, publicación MQTT y permisos de almacenamiento. Que las unidades estén activas no demuestra esos recorridos. La [documentación del servicio](../README.md) y la del [visor](../../pi-web/README.md) describen sus dependencias y límites.

## Acceso por Ethernet y Wi-Fi

El visor atiende en el puerto 443 con la cuenta del servicio y la capacidad de abrir puertos reservados. En la instalación nativa se detectan las direcciones IPv4 con enlace y se da prioridad a Ethernet. La variable `MODULINKR_MANAGEMENT_IPV4` permite indicar las direcciones de administración separadas por comas. El acceso sigue utilizando un único origen registrado para el cliente de identidad. Una solicitud que llega por Wi-Fi debe tener el origen de esa misma interfaz.

En la [composición del Gateway](../../../deploy/gateway/compose.yml) se indica la URL principal en `MODULINKR_SETUP_ORIGIN` y las direcciones adicionales en `MODULINKR_MANAGEMENT_IPV4`. El contenedor conserva el puerto 8443 en su red privada. Se publica el 443 del anfitrión. Si se instala el Servidor en contenedores en una dirección del Gateway, se selecciona la [composición conjunta](../../../deploy/server/compose.cohosted.yml). Cuando se utiliza un nombre adicional para el equipo se puede declarar en `MODULINKR_COHOSTED_SERVER_HOST`.

El visor reenvía las rutas del ámbito de identidad y sus recursos por una red privada de Docker. En el enlace interno se comprueba el certificado del Servidor para el nombre o la IPv4 del emisor. El navegador recibe el certificado del Gateway. El acceso de la API con certificado de cliente se conserva en 8444. Si el Servidor ocupa otro equipo, su entrada de identidad conserva el puerto 443.
