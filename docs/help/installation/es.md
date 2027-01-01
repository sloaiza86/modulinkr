# Instalación del Gateway ModuLinkr

Prepara el Gateway en una Raspberry Pi, en un PC con Linux o con Docker Compose. Después abre el asistente de puesta en marcha.

## 1. Elegir el método de instalación

El Gateway recibe las tramas de los nodos a través de la radio LoRa y envía las lecturas al Servidor. Elige dónde se ejecutará el Gateway. Durante la puesta en marcha podrás instalar el Servidor o vincular uno existente.

| Equipo | Método |
| --- | --- |
| Raspberry Pi dedicada con una microSD que se puede borrar | [Instalar ModuLinkr en Raspberry Pi](#chapter-3) |
| PC con Debian o Ubuntu y servicios gestionados por systemd | [Instalar ModuLinkr en Linux](#chapter-2) |
| Anfitrión Linux con Docker, Compose y acceso al USB de la radio | [Instalar ModuLinkr con Docker Compose](#chapter-4) |

La radio permanece conectada al Gateway. El ordenador desde el que se abre el navegador puede ser otro equipo de la misma red.

El Gateway utiliza una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectarla, comprueba el modelo, la revisión y la banda. Elige una variante y una antena compatibles con los nodos y con la normativa local.

<!-- figure:01 | Radio LoRa, antena y un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG y fuente de alimentación. Opción B con el anfitrión Docker -->

El archivo `nodes.tar.gz` contiene el firmware de los nodos. No descargues `lora-radio.bin` por separado. El asistente usa la imagen de firmware de la radio LoRa incluida en el Gateway.

Antes de seleccionar, dar de alta o recuperar un equipo, lee la referencia impresa en la radio LoRa y en la base LoRa del nodo. Comprueba en la etiqueta o ficha del fabricante que cada radio y su antena admiten la banda elegida.

EU868 requiere una radio LoRa HF y CN470 una radio LoRa LF. En AS923, comprueba la variante regional y la referencia de la base. Si la referencia es ilegible o la banda no coincide, detén el proceso hasta identificar el equipo y la antena.

La confirmación solo indica que la radio aceptó los parámetros: no identifica la antena ni demuestra que la variante física sea correcta. Una pérdida de enlace en servicio no demuestra por sí sola una incompatibilidad.

## 2. Instalar ModuLinkr en Linux

Para instalar un Gateway nuevo en Debian o Ubuntu, usa el instalador de la última versión disponible para Linux. Si ya tienes un Gateway en uso, consulta las notas de tu versión y actualízalo desde el visor.

### Antes de comenzar

| Componente | Requisito |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Red | Ethernet · IPv4 · TCP 443 |
| Herramientas | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Necesitas Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior del sistema, systemd y permisos de administración. Reserva una IPv4 estable, deja libre el puerto TCP 443 y comprueba el acceso a los repositorios de la distribución y a PyPI. Conecta el PC por Ethernet antes de empezar. El instalador añade NetworkManager. La recuperación por Wi-Fi requiere un adaptador que admita el modo de punto de acceso.

Con el equipo apagado, conecta primero la antena y después la radio LoRa a un puerto USB de datos. Enciende el equipo y abre un terminal privado.

<!-- figure:06 | Cable USB de datos entre la radio y el equipo que ejecuta el Gateway -->

[Conectar la radio al Gateway](#chapter-5)

### Descargar, verificar e instalar el Gateway

> Descarga `install.sh` solo por HTTPS desde la página oficial de ModuLinkr en GitHub. Contiene la clave pública con la que se verifica la firma de la lista de sumas.

Necesitas conexión a Internet. En el terminal, sitúate en una carpeta vacía. Copia las dos líneas juntas. Si falla la descarga, la segunda orden no se ejecutará.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

El instalador detecta la distribución y la arquitectura. Antes de pedir permisos de administración, verifica la firma y compara la huella SHA-256 del paquete con la de la misma publicación. Si hay un error, detente. Si ambas comprobaciones son correctas, APT instala el paquete y sus dependencias.

### Instalación manual avanzada

Usa esta alternativa solo si necesitas la versión indicada. Elige un único procedimiento.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Verifica la firma de la lista y la suma SHA-256 de cada archivo antes de usarlo. Si falla alguna comprobación, detente.

Obtén la clave pública Ed25519 del catálogo, `update-catalog.pub`, por un canal de confianza independiente de la descarga. La clave `firmware-release.pem` sirve para los nodos. No verifica esta lista.

En el equipo Linux, abre Bash en una carpeta que contenga la clave de confianza. Necesitas curl, OpenSSL 3 o posterior, sha256sum y sudo. El bloque detecta la arquitectura y descarga el paquete adecuado junto con la lista de sumas y su firma. Solo después de comprobar la firma y la suma del paquete se solicita autorización para instalarlo con APT.

```bash
(
  set -eu
  . /etc/os-release
  arch=$(dpkg --print-architecture)
  case "$ID:$arch" in debian:amd64|debian:arm64|ubuntu:amd64|ubuntu:arm64) ;; *) echo "$ID $arch" >&2; exit 1 ;; esac
  key="$PWD/update-catalog.pub"
  version=1.2.0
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

Comprueba que junto al nombre del paquete aparece OK. Si falla la verificación, detente y revisa la clave y el origen de la descarga.

### Comprobar el resultado y reanudar la instalación

Si se muestran varios puertos, introduce la ruta del que corresponde a la radio LoRa. Si no se detecta la placa, comprueba la antena y el cable USB de datos.

Cuando arranquen los servicios, consulta `URL` · `TLS SHA-256` · `CODE` en ese terminal. Si caduca el código y no tienes una sesión de configuración activa, ejecuta `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminal privado sin redirigir la salida.

Si APT ya instaló el paquete y la configuración se interrumpió, corrige la causa y ejecuta `sudo /usr/lib/modulinkr-gateway/install.sh` en el mismo equipo. Conserva los datos, las claves y los archivos de la instalación. Para las actualizaciones posteriores, utiliza el visor.

### Abrir el asistente

El código de ocho dígitos caduca a los 15 minutos. Abre la URL que termina en `/setup`. Tras comprobar el certificado y desbloquear el Gateway, prepara la radio LoRa antes de configurar la red LoRa.

> Antes de introducir un código o credenciales, compara la huella SHA-256 del certificado del Gateway o de su autoridad de confianza, según corresponda, con `TLS SHA-256` de la consola o con una referencia independiente y fiable del mismo Gateway.

[Comprobar el certificado del Gateway](#chapter-7) · [Iniciar una instalación nueva](../setup/es.md#chapter-1) · [Restaurar desde una copia de seguridad](../setup/es.md#chapter-2)

## 3. Instalar ModuLinkr en Raspberry Pi

La imagen incluye el sistema operativo y los servicios del Gateway. Grábala en una microSD desde otro ordenador y conecta la radio antes de encender la Raspberry Pi.

La radio LoRa es necesaria para el enlace inalámbrico con los nodos de esa red. Puedes consultar el código de configuración en la pantalla de la radio o en un monitor conectado a la Raspberry Pi por HDMI.

### Antes de comenzar

| Componente | Requisito |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Tarjeta microSD y lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Red | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. El monitor es opcional si la cuenta de Raspberry Pi OS ya está configurada en Imager y puedes comprobar la huella TLS por otra vía fiable. La Zero 2 W usa mini HDMI. |

El cableado y la alimentación ilustrados usan Zero 2 W como ejemplo. En otro modelo, consulta sus puertos y su fuente antes de conectar la radio. No presupongas que necesita el adaptador OTG o el puerto PWR IN de la Zero 2 W.

Para Raspberry Pi Zero 2 W necesitas una microSD, un lector para el ordenador, una fuente de alimentación adecuada para la Pi, un adaptador OTG de micro-USB a USB-A hembra y un único cable de datos USB-A a USB-C. Si también necesitas un adaptador Ethernet USB, un teclado u otros periféricos, hace falta un concentrador OTG con puertos suficientes para todos en lugar del adaptador simple.

El Gateway utiliza una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectarla, comprueba el modelo, la revisión y la banda. Elige una variante y una antena compatibles con los nodos y con la normativa local.

Antes de empezar, comprueba que puedes consultar las asignaciones DHCP del router o pide al administrador de red la IPv4 de la Raspberry Pi. Si no tienes una referencia independiente para verificar el certificado del Gateway, prepara un monitor HDMI.

### Descargar la imagen

**ModuLinkr 1.2.0**

- [Imagen · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catálogo · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Verifica la firma de la lista y la suma SHA-256 de cada archivo antes de usarlo. Si falla alguna comprobación, detente.

### Cómo comprobar la integridad de la imagen

Descarga también `SHA256SUMS` y `SHA256SUMS.sig` de la misma versión. Obtén la clave pública Ed25519 del catálogo, `update-catalog.pub`, por un canal de confianza independiente de la descarga. La clave `firmware-release.pem` sirve para los nodos. No verifica esta lista.

En un terminal Linux con OpenSSL 3 o posterior, reúne los archivos y la clave en un directorio vacío. Desde ese directorio verifica primero la firma de la lista.

```bash
(
  set -eu
  openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
    -in SHA256SUMS -sigfile SHA256SUMS.sig
  for file in modulinkr-gateway.img.xz imager.json; do
    awk -v file="$file" '$2 == file { print }' SHA256SUMS | LC_ALL=C sha256sum --strict -c -
  done
)
```

Comprueba que cada archivo termina en `OK`. Si la firma no es válida o falta un resultado, no extraigas el paquete ni grabes la tarjeta.

### Preparar la microSD

Con Raspberry Pi Imager instalado en Linux, abre un terminal en la carpeta de los archivos verificados. Para usar el catálogo local, inicia Imager con esta orden. Si ya tienes la imagen verificada, también puedes abrir Imager desde el menú de aplicaciones y elegir el archivo local.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Importante**
>
> Grabar la imagen borra el contenido de la microSD seleccionada. Guarda antes cualquier dato que necesites.

1. Inserta la microSD en el lector del ordenador. Abre Raspberry Pi Imager y selecciona el modelo que vas a usar, por ejemplo Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Modelo de Raspberry Pi · Imager en español | Raspberry Pi Zero 2 W seleccionada en la lista de cuatro modelos. -->

2. Selecciona la imagen local verificada o **ModuLinkr Gateway** en el catálogo verificado. Comprueba el nombre y la capacidad de la microSD.

<!-- screen:installation-imager-os | Imagen del Gateway · Imager en español | ModuLinkr Gateway seleccionado en el catálogo imager.json. -->

<!-- screen:installation-imager-storage | Almacenamiento sin tarjeta · Imager en español | La lista está vacía y el botón Siguiente está desactivado. -->

3. Antes de grabar, prepara una conexión con IPv4 de administración disponible y estable, por ejemplo mediante una reserva DHCP. Elige Wi-Fi de 2,4 GHz o Ethernet.
   - Si vas a instalar ModuLinkr sin monitor, configura en Raspberry Pi Imager el nombre de usuario y la contraseña de Raspberry Pi OS. Si no puedes hacerlo, conecta un monitor y un teclado para crear la cuenta en el primer arranque. La cuenta de ModuLinkr la crearás después en el asistente del Gateway.
   - Si Imager ofrece personalización Wi-Fi para esta imagen, introduce el nombre de red, la contraseña y el país. Si no la ofrece, consigue un catálogo que lo permita o prepara Ethernet antes del primer arranque.
   - Con la Zero 2 W apagada, para Ethernet conecta el cable de red al adaptador compatible y este al concentrador USB OTG que compartirá con la radio. Si vas a necesitar un teclado local, conéctalo también al concentrador antes del primer arranque.
4. Inicia la grabación, confirma el borrado y espera a que termine la verificación. Si falla, resuelve el error antes de usar la tarjeta.
5. Si Imager no la ha expulsado, expulsa la tarjeta de forma segura. Insértala en la Raspberry Pi apagada con la orientación indicada por la ranura.

<!-- figure:02 | Inserción de la microSD en la Raspberry Pi apagada -->

### Conectar la radio y encender la Raspberry Pi

Si la antena ya está montada, comprueba que la conexión está asentada. Si está suelta, centra el conector del cable o de la antena sobre el conector de la placa y presiona perpendicularmente, sin forzarlo. No lo enrosques en la placa. Una antena de pala puede usar un cable adaptador con una rosca en el otro extremo. La antena suministrada puede ser distinta. Comprueba que sea adecuada para la banda.

<!-- figure:03 | Vista ampliada de la radio LoRa girada para mostrar la toma LoRa y la conexión de su antena -->

Con la Zero 2 W apagada, conecta el adaptador o concentrador OTG al puerto marcado USB. Une la radio LoRa al adaptador con el cable USB de datos. Si usas monitor, conéctalo al puerto mini HDMI. Deja libre PWR IN hasta el último paso.

<!-- figure:04 | Antena LoRa y cable de datos entre la radio LoRa y el adaptador OTG de la Zero 2 W -->

Para otra Raspberry Pi, consulta los puertos y la alimentación de ese modelo. Con el equipo apagado, conecta la antena y después la radio a un puerto USB de datos adecuado.

1. Conecta una fuente adecuada al puerto micro-USB marcado PWR IN de la Raspberry Pi Zero 2 W.
2. Enchufa la fuente a la toma de corriente. La Raspberry Pi arranca al recibir alimentación.

<!-- figure:05 | La radio LoRa está conectada a la Raspberry Pi mediante OTG. Se conecta la fuente a PWR IN y después a la toma de corriente -->

\* El monitor permite consultar la huella TLS en la consola. La pantalla de la radio LoRa muestra la dirección IP y el código cuando el firmware está listo.

### Abrir el asistente

Busca la Raspberry Pi en la lista de clientes DHCP del router. Comprueba que la IPv4 coincida con la reserva o con la dirección que te ha facilitado el administrador de red. Desde un equipo de la misma red, abre por HTTPS esa dirección con la ruta `/setup`.

> La dirección IP permite localizar el Gateway. Antes de autorizar la instalación del firmware o introducir el código, comprueba la huella TLS con la consola HDMI u otra referencia independiente y fiable del mismo Gateway. Si no puedes comprobarla o no coincide, detente.

[Consultar el código en Raspberry Pi](#chapter-6)

[Comprobar el certificado del Gateway](#chapter-7) · [Iniciar una instalación nueva](../setup/es.md#chapter-1) · [Restaurar desde una copia de seguridad](../setup/es.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla inicial del asistente con selección de idioma -->

### Si el asistente no se abre

Si la Raspberry Pi no arranca, comprueba la alimentación, que la imagen grabada corresponda al modelo de Raspberry Pi, la orientación de la microSD y el resultado de la verificación de Imager.

Si no configuraste la cuenta de Raspberry Pi OS en Imager, conecta un monitor y un teclado a la Pi. Si el sistema te pide que crees la cuenta, completa ese paso para que se inicie el Gateway.

Si el navegador no abre la página, comprueba la red de ambos equipos y usa la IPv4 y el puerto indicados por el Gateway. Si el navegador advierte sobre el certificado, contrasta su huella antes de continuar. No aceptes una identidad diferente.

[Resolver problemas de instalación](#chapter-8)

## 4. Instalar ModuLinkr con Docker Compose

Para instalar desde el paquete necesitas un anfitrión Linux con IPv4 estable, `sudo`, systemd, `python3-venv`, Docker y Docker Compose. Debe tener acceso a los repositorios de paquetes y a PyPI. Para compartir el anfitrión con el Servidor hace falta Compose 2.24.4 o posterior con `!override`.

### Antes de comenzar

| Componente | Requisito |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Red | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Con el equipo apagado, conecta primero la antena y después la radio LoRa a un puerto USB de datos. Enciende el equipo y abre un terminal privado.

<!-- figure:06 | Cable USB de datos entre la radio y el equipo que ejecuta el Gateway -->

[Conectar la radio al Gateway](#chapter-5)

Abre un terminal en el directorio de descarga del anfitrión. Comprueba Docker y la arquitectura.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Descargar y verificar el paquete

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Verifica la firma de la lista y la suma SHA-256 de cada archivo antes de usarlo. Si falla alguna comprobación, detente.

Obtén la clave pública Ed25519 del catálogo, `update-catalog.pub`, por un canal de confianza independiente de la descarga. La clave `firmware-release.pem` sirve para los nodos. No verifica esta lista.

En el equipo Linux abre Bash en una carpeta nueva con la clave de confianza. Necesitas curl, OpenSSL 3 o posterior y sha256sum. Ejecuta los bloques en orden y detente ante cualquier error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0
case "$(uname -m)" in
  x86_64) package=compose-amd64.tar.gz ;;
  aarch64) package=compose-arm64.tar.gz ;;
  *) package= ;;
esac
(
  set -eu
  test -n "$package"
  for file in SHA256SUMS SHA256SUMS.sig "$package"; do
    test ! -e "$file" && test ! -L "$file" || exit 1
    curl -fsSL --proto '=https' --proto-redir '=https' "$base/$file" -o "$file"
  done
  openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
    -in SHA256SUMS -sigfile SHA256SUMS.sig
  for file in "$package"; do
    awk -v file="$file" '$2 == file { print }' SHA256SUMS | LC_ALL=C sha256sum --strict -c -
  done
)
```

Comprueba que cada archivo termina en `OK`. Si la firma no es válida o falta un resultado, no extraigas el paquete ni grabes la tarjeta.

### Preparar el equipo y las variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Revisa la lista antes de extraer. Detente si hay enlaces, rutas absolutas o componentes `..`. Comprueba que `/opt` sea un directorio de `root` sin enlaces ni permisos de escritura para el grupo u otros. Si `/opt/modulinkr-compose` ya existe, no lo reutilices ni sobrescribas. Detente ante cualquier error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

La consulta `find` no debe mostrar nada. Todos los archivos y directorios deben pertenecer a `root`, sin enlaces ni escritura para el grupo u otros. Si se cumple, da acceso de lectura al material de instalación del Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Conserva `server-image` junto a `images.tar`. Antes de cargar las dos imágenes comprueba si necesitas conservar otras con las mismas etiquetas locales. Si preparas otro anfitrión solo para el Servidor, termina aquí tras cargar las imágenes.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

En el anfitrión del Gateway, entra en el directorio de Compose y crea `.env` solo si aún no existe. Debe pertenecer a `root` y tener permisos `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

En el terminal del anfitrión Linux ejecuta la siguiente consulta. Usa el enlace estable de la radio si existe.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Si no existe el directorio o no hay un enlace para la radio, ejecuta esta segunda consulta en el mismo anfitrión Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En ambas salidas, la primera columna es la ruta y la segunda el número del grupo. Un puerto serie puede pertenecer a otro equipo. Identifica la radio con certeza y detén la configuración si no puedes hacerlo. La ruta tty puede cambiar al reconectarla, por lo que conviene comprobarla.

Usa `sudoedit .env` para completar la configuración. No guardes contraseñas en este archivo. Define `MODULINKR_RADIO_DEVICE` con la ruta real de la radio y `MODULINKR_RADIO_GROUP` con el número obtenido.

Para que el Gateway encuentre el paquete del Servidor y verifique su firma, añade la siguiente línea.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escribe una asignación por línea. Por ejemplo, `MODULINKR_WEB_PORT=8443` fija el puerto externo 8443.

Define `MODULINKR_SETUP_ORIGIN` como un único origen HTTPS formado con la IPv4 estable del anfitrión, sin `/setup`. El puerto externo predeterminado es 443. Si usas otro, ponlo también en `MODULINKR_WEB_PORT` y añádelo al origen. En el contenedor el servicio web usa 8443. Reserva la IPv4 en la red.

Conserva los volúmenes `gateway-data`, `gateway-web` y `gateway-connections`, que guardan datos, estado web y conexiones. No los elimines para reiniciar. El Servidor se instala después desde el asistente en su propio proyecto. Si el Gateway y el Servidor usan Docker en el mismo anfitrión, indica esa misma IPv4 en el asistente para el Servidor. Solo si usas un nombre adicional para ese anfitrión, decláralo en `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrancar y comprobar

Guarda `.env`. Valida la configuración en el mismo directorio. Si el primer comando falla, corrige el error antes de iniciar los servicios.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Con los servicios en marcha, activa las actualizaciones del Gateway en el anfitrión. El instalador añade `compose.updates.yml` y reinicia el contenedor del Gateway. Comprueba que el servicio de actualizaciones esté activo.

```bash
sudo python3 -I /opt/modulinkr-compose/deploy/install_compose_updates.py gateway \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.usb.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.installation.yml \
  --env-file /opt/modulinkr-compose/deploy/gateway/.env
```

```bash
sudo systemctl is-active modulinkr-compose-updates-gateway.service
```

Si el servicio no está `active`, corrige el fallo antes de continuar. Incluye `-f compose.updates.yml` en todos los comandos posteriores de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Comprueba que `communications` está en ejecución. El estado correcto del servicio web no demuestra la comunicación por radio. Si `communications` no arranca o falta la radio, revisa el cable, la ruta del dispositivo y el grupo antes de repetir.

Con la misma configuración y desde el mismo directorio, consulta la URL, la huella y el código. No compartas la salida.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

La salida muestra `URL` terminada en `/setup`, `TLS SHA-256` y `CODE`. Compara la huella del certificado presentado al navegador con `TLS SHA-256` antes de introducir el código. El código caduca a los 15 minutos. Si caduca o se invalida sin una sesión activa, vuelve a ejecutar el comando para obtener uno vigente.

En el ejemplo de Vega Clara, el anfitrión Linux ejecuta el Gateway y la radio permanece conectada a él. El resultado esperado es el asistente accesible desde la URL mostrada. Si no abre, revisa el estado de Compose, el dispositivo USB y la red antes de volver a intentarlo. Después de desbloquear el Gateway, el asistente comprobará la radio LoRa a través del puerto USB asignado al contenedor.

### Abrir el asistente

El código de ocho dígitos caduca a los 15 minutos. Abre la URL que termina en `/setup`. Tras comprobar el certificado y desbloquear el Gateway, prepara la radio LoRa antes de configurar la red LoRa.

> Antes de introducir un código o credenciales, compara la huella SHA-256 del certificado del Gateway o de su autoridad de confianza, según corresponda, con `TLS SHA-256` de la consola o con una referencia independiente y fiable del mismo Gateway.

[Comprobar el certificado del Gateway](#chapter-7) · [Iniciar una instalación nueva](../setup/es.md#chapter-1) · [Restaurar desde una copia de seguridad](../setup/es.md#chapter-2)

## 5. Conectar la radio al Gateway

Con el equipo y la radio sin alimentación, revisa la antena LoRa de la [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). En la revisión indicada, el pequeño conector IPEX/U.FL de LoRa está hacia el extremo opuesto al USB-C. Comprueba las marcas de tu placa. El muelle metálico de la placa es la antena de Wi-Fi y Bluetooth, no el conector LoRa.

Antes de seleccionar, dar de alta o recuperar un equipo, lee la referencia impresa en la radio LoRa y en la base LoRa del nodo. Comprueba en la etiqueta o ficha del fabricante que cada radio y su antena admiten la banda elegida.

EU868 requiere una radio LoRa HF y CN470 una radio LoRa LF. En AS923, comprueba la variante regional y la referencia de la base. Si la referencia es ilegible o la banda no coincide, detén el proceso hasta identificar el equipo y la antena.

Si la antena ya está montada, comprueba que la conexión está asentada. Si está suelta, centra el conector del cable o de la antena sobre el conector de la placa y presiona perpendicularmente, sin forzarlo. No lo enrosques en la placa. Una antena de pala puede usar un cable adaptador con una rosca en el otro extremo. La antena suministrada puede ser distinta. Comprueba que sea adecuada para la banda.

<!-- figure:03 | Vista ampliada de la radio LoRa girada para mostrar la toma LoRa y la conexión de su antena -->

Si usas Linux nativo, conecta la radio al PC. Con Docker Compose, conéctala al anfitrión.

En ambos casos usa un solo cable de datos. El extremo de la radio LoRa es USB-C. El extremo del anfitrión puede ser USB-A o USB-C según su puerto, de modo que el cable será USB-A a USB-C o USB-C a USB-C.

<!-- figure:06 | Cable USB de datos entre la radio y el equipo que ejecuta el Gateway -->

Con la Zero 2 W apagada, conecta el adaptador o concentrador OTG al puerto marcado USB. Une la radio LoRa al adaptador con el cable USB de datos. Si usas monitor, conéctalo al puerto mini HDMI. Deja libre PWR IN hasta el último paso.

<!-- figure:04 | Antena LoRa y cable de datos entre la radio LoRa y el adaptador OTG de la Zero 2 W -->

Para otra Raspberry Pi, consulta los puertos y la alimentación de ese modelo. Con el equipo apagado, conecta la antena y después la radio a un puerto USB de datos adecuado. Prepara la fuente y la pantalla según la documentación del fabricante antes de encender.

[Instalar ModuLinkr en Raspberry Pi](#chapter-3) · [Instalar ModuLinkr en Linux](#chapter-2) · [Instalar ModuLinkr con Docker Compose](#chapter-4)

## 6. Consultar el código en Raspberry Pi

En la pantalla de la radio LoRa puedes consultar la IP y el código de configuración. También puedes leerlos en la consola HDMI de la Raspberry Pi, que muestra además la huella TLS. La radio es necesaria para la comunicación LoRa en ambos casos.

Busca la Raspberry Pi en la lista de clientes DHCP del router. Comprueba que la IPv4 coincida con la reserva o con la dirección que te ha facilitado el administrador de red. Desde un equipo de la misma red, abre por HTTPS esa dirección con la ruta `/setup`.

> La dirección IP permite localizar el Gateway. Antes de autorizar la instalación del firmware o introducir el código, comprueba la huella TLS con la consola HDMI u otra referencia independiente y fiable del mismo Gateway. Si no puedes comprobarla o no coincide, detente.

### Raspberry Pi · Si la radio LoRa no muestra el código

Si ya ves el código, conserva el firmware instalado. Si la radio es nueva o tiene la pantalla en blanco, puedes prepararla antes de introducir el código. Esta opción solo está disponible durante la configuración inicial con la imagen de Raspberry Pi.

> La instalación del firmware sustituye el contenido de la placa. Si no puedes confirmar el modelo y el puerto, no continúes.

<!-- screen:setup-first-radio | Confirmación del modelo y del reemplazo del firmware antes de desbloquear el Gateway | Confirmo que es una Heltec WiFi LoRa 32 V3 y autorizo sustituir su firmware · Confirmar y continuar -->

1. En la pantalla del código, pulsa **Preparar la radio LoRa**. Comprueba que la placa lleva la referencia **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que es una Heltec WiFi LoRa 32 V3 y autorizo sustituir su firmware** y pulsa **Confirmar y continuar**. Deja la antena conectada.
3. Espera a que el asistente te lo indique. A partir de ese momento dispones de 90 segundos en total para desconectar la radio de la Raspberry Pi y volver a conectar la misma placa al mismo puerto USB.
4. Espera a que el Gateway compruebe el puerto y la compatibilidad. Durante la grabación, mantén conectados el cable USB y la alimentación. El Gateway usa el firmware incluido. Tras el reinicio, lee el código vigente en la pantalla de la radio.

Si hay varios dispositivos posibles, la placa ha cambiado o no se completa la confirmación, revisa la conexión antes de repetir la preparación. Puedes consultar el código por HDMI.

### Introducir el código

El código de ocho dígitos caduca a los 15 minutos. Escribe el código en **Código de configuración** y pulsa **Desbloquear Gateway**.

Después de verificar el código, el Gateway sigue el procedimiento habitual de preparación de la radio LoRa en Raspberry Pi, Linux y Docker Compose.

### Renovar el código

En la Raspberry Pi, si el código ha caducado o se ha invalidado y no hay una sesión de configuración activa, necesitas acceso administrativo a la Pi para renovarlo. Usa un terminal con `sudo`, mediante una sesión remota ya disponible o una pantalla HDMI y un teclado local en un puerto adecuado. En Zero 2 W, usa el concentrador OTG que comparte con la radio. Ejecuta este comando. El resultado del servicio aparece en la consola HDMI, no en la sesión remota. La OLED puede volver a mostrar el código si la radio está conectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Comprobar el certificado del Gateway](#chapter-7)

## 7. Comprobar el certificado del Gateway

El código de ocho dígitos caduca a los 15 minutos. Abre la URL que termina en `/setup`. Tras comprobar el certificado y desbloquear el Gateway, prepara la radio LoRa antes de configurar la red LoRa.

Antes de introducir un código o credenciales, compara la huella SHA-256 del certificado del Gateway o de su autoridad de confianza, según corresponda, con `TLS SHA-256` de la consola o con una referencia independiente y fiable del mismo Gateway.

El valor `TLS SHA-256` puede corresponder a una autoridad certificadora. En ese caso, comprueba también que el certificado del Gateway forme una cadena válida hasta esa autoridad y cubra la dirección de acceso.

> Si no puedes comprobar lo anterior, no tienes una referencia fiable o la huella no coincide, detén el proceso. Si coincide, continúa hasta seleccionar el idioma.

<!-- screen:installation-open-setup | Pantalla inicial del asistente con selección de idioma -->

[Iniciar una instalación nueva](../setup/es.md#chapter-1) · [Restaurar desde una copia de seguridad](../setup/es.md#chapter-2)

## 8. Resolver problemas de instalación

### Si el asistente no se abre

Si la Raspberry Pi no arranca, comprueba la alimentación, que la imagen grabada corresponda al modelo de Raspberry Pi, la orientación de la microSD y el resultado de la verificación de Imager.

Si no configuraste la cuenta de Raspberry Pi OS en Imager, conecta un monitor y un teclado a la Pi. Si el sistema te pide que crees la cuenta, completa ese paso para que se inicie el Gateway.

Si el navegador no abre la página, comprueba la red de ambos equipos y usa la IPv4 y el puerto indicados por el Gateway. Si el navegador advierte sobre el certificado, contrasta su huella antes de continuar. No aceptes una identidad diferente.

[Comprobar el certificado del Gateway](#chapter-7) · [Consultar el código en Raspberry Pi](#chapter-6)

### La radio no aparece o un servicio no arranca

Si la radio no aparece, revisa la antena y el cable USB de datos. En Raspberry Pi comprueba que la radio está conectada al puerto USB de datos y, si usas un adaptador o concentrador OTG, revisa su conexión. Si usas Docker Compose, comprueba además la asignación del dispositivo, el grupo y el estado de comunicaciones. Si un servicio no inicia, consulta el estado de Compose y corrige el requisito indicado. No borres volúmenes para resolver un fallo de arranque.

[Conectar la radio al Gateway](#chapter-5) · [Instalar ModuLinkr con Docker Compose](#chapter-4)
