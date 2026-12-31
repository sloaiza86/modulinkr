# Instalación del Gateway ModuLinkr

Prepara el Gateway en una Raspberry Pi, en un PC con Linux o con Docker Compose. Después abre el asistente de puesta en marcha.

## 1. Comprobar los requisitos

Prepara el equipo, la radio LoRa compatible y su antena. Comprueba que tienes acceso a la red.

Para Raspberry Pi Zero 2 W necesitas una microSD, un lector para el ordenador, una fuente de alimentación adecuada para la Pi, un adaptador OTG de micro-USB a USB-A hembra y un único cable de datos USB-A a USB-C. Si también necesitas un adaptador Ethernet USB, un teclado u otros periféricos, hace falta un concentrador OTG con puertos suficientes para todos en lugar del adaptador simple.

Para el contenedor necesitas un anfitrión con Docker y Docker Compose, alimentación adecuada para el anfitrión, acceso a su terminal y al dispositivo USB, y un cable USB de datos adecuado para la radio.

Si la OLED de la Heltec no muestra el código de configuración, necesitarás una pantalla HDMI para leerlo en la consola de la Raspberry Pi. Tenla a mano si la radio aún no tiene el firmware de ModuLinkr. En la Zero 2 W necesitas un cable o adaptador de mini HDMI a HDMI. También necesitarás la consola si no dispones de otra referencia independiente y fiable de la huella TLS del Gateway.

Las imágenes y los paquetes de instalación aún no están disponibles para su descarga pública. Cuando se publiquen, elige en el [índice de versiones de ModuLinkr](https://github.com/sloaiza86/modulinkr/releases) el archivo adecuado para tu equipo.

- PC con Linux · `gateway-linux.tar.gz`
- Raspberry Pi · `modulinkr-gateway.img.xz`, `imager.json`
- Docker Compose en Linux · `compose-amd64.tar.gz`, `compose-arm64.tar.gz`. Elige el paquete que corresponda a la arquitectura del anfitrión.

El archivo `nodes.tar.gz` contiene el firmware de los nodos. No descargues `lora-radio.bin` por separado. El asistente usa la imagen de firmware de la Heltec incluida en el Gateway.

**Verificar los archivos antes de usarlos**

Descarga también `SHA256SUMS` y `SHA256SUMS.sig` de la misma versión. Obtén la clave pública Ed25519 del catálogo, `update-catalog.pub`, por un canal de confianza independiente de la descarga. La clave `firmware-release.pem` sirve para los nodos. No verifica esta lista.

En un terminal Linux con OpenSSL 3 o posterior, reúne los archivos y la clave en un directorio vacío. Desde ese directorio verifica primero la firma de la lista.

```bash
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
  -in SHA256SUMS -sigfile SHA256SUMS.sig
```

Continúa solo si OpenSSL confirma que la firma es válida. Comprueba después la entrada de cada archivo descargado. Este ejemplo corresponde al paquete de Linux.

```bash
entry=$(awk '$2 == "gateway-linux.tar.gz"' SHA256SUMS)
test -n "$entry" && printf '%s\n' "$entry" | LC_ALL=C sha256sum -c -
```

Para cada archivo sustituye `gateway-linux.tar.gz` por su nombre exacto. En Raspberry Pi comprueba por separado la imagen y el catálogo. Exige una línea con el nombre del archivo y el resultado `OK`. Si falta la clave, la firma o la entrada, no hay salida o falla una comprobación, detente. No extraigas ni uses el archivo.

El Gateway utiliza una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectarla, comprueba el modelo, la revisión y la banda. Elige una variante y una antena compatibles con los nodos y con la normativa local.

<!-- figure:01 | Heltec, antena y un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG y fuente de alimentación. Opción B con el anfitrión Docker -->

Antes de seleccionar, dar de alta o recuperar un equipo, lee la referencia impresa en la Heltec V3 y en la base LoRa del nodo. Comprueba en la etiqueta o ficha del fabricante que cada radio y su antena admiten la banda elegida.

EU868 requiere una Heltec HF y CN470 una Heltec LF. En AS923, comprueba la variante regional y la referencia de la base. Si la referencia es ilegible o la banda no coincide, detén el proceso hasta identificar el equipo y la antena.

La confirmación solo indica que la radio aceptó los parámetros: no identifica la antena ni demuestra que la variante física sea correcta. Una pérdida de enlace en servicio no demuestra por sí sola una incompatibilidad.

El catálogo de Imager enumera Raspberry Pi 5, Pi 4, Pi 3 y Zero 2 W. Que aparezcan en el catálogo no acredita pruebas físicas de todos los modelos. El cableado y la alimentación ilustrados usan Zero 2 W como ejemplo. En otro modelo, consulta sus puertos y su fuente antes de conectar la radio. No presupongas que necesita el adaptador OTG o el puerto PWR IN de la Zero 2 W.

## 2. Elegir cómo instalar el Gateway

Si eliges Raspberry Pi, prepara la tarjeta en el capítulo 3, conecta la radio sin alimentación según el capítulo 5 y continúa en el capítulo 6. Si eliges contenedor, sigue el capítulo 4, que incluye la conexión de la radio, y continúa en el 6. El capítulo 5 amplía los detalles de la conexión física. Conecta siempre la antena antes de alimentar la radio.

La radio permanece conectada al Gateway. El ordenador desde el que se abre el navegador puede ser otro equipo de la misma red.

Elige la imagen si vas a dedicar una Raspberry Pi al Gateway y puedes borrar la microSD. Elige Compose si ya dispones de un anfitrión Linux con Docker y prefieres ejecutar el Gateway en contenedores. Para instalar los servicios directamente en un PC dedicado, sigue los pasos de este capítulo.

### Instalar el Gateway en un PC con Linux

Necesitas Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior del sistema, systemd y permisos de administración. Reserva una IPv4 estable, deja libre el puerto TCP 443 y comprueba el acceso a los repositorios de la distribución y a PyPI. Conecta el PC por Ethernet antes de empezar. El instalador añade NetworkManager. La recuperación por Wi-Fi requiere un adaptador que admita el modo de punto de acceso.

Usa este procedimiento solo para la primera instalación. Para Raspberry Pi utiliza la imagen del capítulo 3. Si el PC ya tiene un Gateway configurado, conserva sus datos y su identidad y utiliza el procedimiento de actualización.

1. Usa `gateway-linux.tar.gz` tanto para vincular un Servidor existente como para instalar uno nuevo desde el asistente. El paquete ya incluye el instalador firmado del Servidor.
2. Antes de extraerlo, verifica la firma de `SHA256SUMS` y la entrada del paquete según el capítulo 1. El inventario interno solo detecta cambios tras la extracción.
3. Con el PC apagado, conecta primero la antena a la Heltec y después la radio al PC con un cable USB de datos (capítulo 5, figura 06). Enciende el PC. El asistente comprobará la Heltec después de desbloquear el Gateway.
4. Extrae el paquete en un directorio vacío bajo tu control. Abre un terminal privado en ese directorio del PC y ejecuta el instalador.

```bash
sudo bash ./install.sh
```

Si el instalador muestra varios puertos, identifica el de la Heltec. Repite el comando añadiendo `--radio` seguido de la ruta del puerto. Si existe un enlace estable en `/dev/serial/by-id/`, úsalo. Si no aparece ningún puerto, comprueba el cable de datos y la conexión USB.

Una vez comprobados los servicios, el terminal muestra `URL`, `TLS SHA-256` y `CODE`. El código caduca a los 15 minutos. Si necesitas consultarlo y no hay una sesión de configuración activa, ejecuta `sudo bash ./install.sh --setup-code` en el mismo directorio, sin redirigir la salida. Si ya hay una sesión abierta, continúa en ella.

Sigue el capítulo 7 para verificar el certificado antes de introducir el código. En el asistente, comprueba la identidad del Gateway, prepara la Heltec, confirma la banda y vincula el Servidor. Con un nodo configurado, comprueba que el Gateway recibe tramas y que las lecturas llegan al Servidor.

Si se interrumpe la instalación inicial, corrige el fallo y repite el comando con el mismo paquete verificado. Si el contenido ha cambiado, vuelve a extraerlo en un directorio vacío. Conserva `/var/lib/modulinkr-native.pending`, las claves y los datos. Si el Gateway ya tiene una identidad, el instalador no la sustituye.

## 3. Preparar la Raspberry Pi

Grabar la imagen borra el contenido de la microSD seleccionada. Guarda antes cualquier dato que necesites.

1. Inserta la microSD en el lector del ordenador. Abre Raspberry Pi Imager y selecciona el modelo que vas a usar, por ejemplo Raspberry Pi Zero 2 W.
2. Verifica `modulinkr-gateway.img.xz` e `imager.json` según el capítulo 1. En Imager selecciona la imagen local verificada o **ModuLinkr Gateway** en el catálogo verificado. Selecciona la microSD por su nombre y capacidad.
3. Antes de grabar, prepara una conexión con IPv4 de administración disponible y estable, por ejemplo mediante una reserva DHCP. Elige Wi-Fi de 2,4 GHz o Ethernet.
   - Si Imager ofrece personalización Wi-Fi para esta imagen, introduce el nombre de red, la contraseña y el país. Si no la ofrece, consigue un catálogo que lo permita o prepara Ethernet antes del primer arranque.
   - Con la Zero 2 W apagada, para Ethernet conecta el cable de red al adaptador compatible y este al concentrador USB OTG que compartirá con la radio. Si vas a necesitar un teclado local, conéctalo también al concentrador antes del primer arranque.
4. Inicia la grabación, confirma el borrado y espera a que termine la verificación. Si falla, resuelve el error antes de usar la tarjeta.
5. Si Imager no la ha expulsado, expulsa la tarjeta de forma segura. Insértala en la Raspberry Pi apagada con la orientación indicada por la ranura.

<!-- figure:02 | Inserción de la microSD en la Raspberry Pi apagada -->

Con la Raspberry Pi todavía apagada, continúa con la conexión física del capítulo 5 y después con el encendido del capítulo 6.

La grabación verificada prepara la tarjeta, pero aún no inicia el Gateway. Después de conectar la radio y encender la Pi, comprueba que puedes abrir el asistente como indica el capítulo 7. Si la tarjeta falla al grabarse, vuelve a comprobar el modelo y el soporte antes de encender.

## 4. Desplegar el Gateway en un contenedor

Para instalar desde el paquete necesitas un anfitrión Linux con IPv4 estable, `sudo`, systemd, `python3-venv`, Docker y Docker Compose. Debe tener acceso a los repositorios de paquetes y a PyPI. Para compartir el anfitrión con el Servidor hace falta Compose 2.24.4 o posterior con `!override`.

**Compilación desde las fuentes.** Sigue `docs/development/build.md` para preparar el árbol completo y usar `--build`. Los archivos YAML del paquete no bastan. Los pasos siguientes corresponden a las imágenes preparadas.

### Preparar el equipo y las variables

1. Con el anfitrión y la radio sin alimentación, revisa la antena LoRa y conecta el cable USB de datos según el capítulo 5, figura 06.

2. Abre un terminal en el directorio de descarga del anfitrión. Comprueba Docker y la arquitectura.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

Elige solo `compose-amd64.tar.gz` para `x86_64` o `compose-arm64.tar.gz` para `aarch64`. Verifica la firma y la suma según el capítulo 1. El ejemplo usa amd64. Para arm64 cambia el nombre del archivo en los dos comandos de `tar`.

```bash
tar -tvzf compose-amd64.tar.gz
ls -ld /opt
```

Revisa la lista antes de extraer. Detente si hay enlaces, rutas absolutas o componentes `..`. Comprueba que `/opt` sea un directorio de `root` sin enlaces ni permisos de escritura para el grupo u otros. Si `/opt/modulinkr-compose` ya existe, no lo reutilices ni sobrescribas. Detente ante cualquier error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf compose-amd64.tar.gz \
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

3. En el terminal del anfitrión Linux ejecuta la siguiente consulta. Usa el enlace estable de la radio si existe.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Si no existe el directorio o no hay un enlace para la radio, ejecuta esta segunda consulta en el mismo anfitrión Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En ambas salidas, la primera columna es la ruta y la segunda el número del grupo. Un puerto serie puede pertenecer a otro equipo. Identifica la radio con certeza y detén la configuración si no puedes hacerlo. La ruta tty puede cambiar al reconectarla, por lo que conviene comprobarla.

4. Usa `sudoedit .env` para completar la configuración. No guardes contraseñas en este archivo. Define `MODULINKR_RADIO_DEVICE` con la ruta real de la radio y `MODULINKR_RADIO_GROUP` con el número obtenido.

Para que el Gateway encuentre el paquete del Servidor y verifique su firma, añade la siguiente línea.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escribe una asignación por línea. Por ejemplo, `MODULINKR_WEB_PORT=8443` fija el puerto externo 8443.

5. Define `MODULINKR_SETUP_ORIGIN` como un único origen HTTPS formado con la IPv4 estable del anfitrión, sin `/setup`. El puerto externo predeterminado es 443. Si usas otro, ponlo también en `MODULINKR_WEB_PORT` y añádelo al origen. En el contenedor el servicio web usa 8443. Reserva la IPv4 en la red.

6. Conserva los volúmenes `gateway-data`, `gateway-web` y `gateway-connections`, que guardan datos, estado web y conexiones. No los elimines para reiniciar. El Servidor se instala después desde el asistente en su propio proyecto. Si el Gateway y el Servidor usan Docker en el mismo anfitrión, indica esa misma IPv4 en el asistente para el Servidor. Solo si usas un nombre adicional para ese anfitrión, decláralo en `MODULINKR_COHOSTED_SERVER_HOST`.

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

En el ejemplo de Vega Clara, el anfitrión Linux ejecuta el Gateway y la radio permanece conectada a él. El resultado esperado es el asistente accesible desde la URL mostrada. Si no abre, revisa el estado de Compose, el dispositivo USB y la red antes de volver a intentarlo. Después de desbloquear el Gateway, el asistente comprobará la Heltec a través del puerto USB asignado al contenedor.

## 5. Conectar la radio LoRa

Con el equipo y la radio sin alimentación, revisa la antena LoRa de la [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). En la revisión indicada, el pequeño conector IPEX/U.FL de LoRa está hacia el extremo opuesto al USB-C. Comprueba las marcas de tu placa. El muelle metálico de la placa es la antena de Wi-Fi y Bluetooth, no el conector LoRa.

Si la antena ya está montada, comprueba que la conexión está asentada. Si está suelta, centra el conector del cable o de la antena sobre el conector de la placa y presiona perpendicularmente, sin forzarlo. No lo enrosques en la placa. Una antena de pala puede usar un cable adaptador con una rosca en el otro extremo. La antena suministrada puede ser distinta. Comprueba que sea adecuada para la banda.

Con la Raspberry Pi Zero 2 W apagada, usa el adaptador OTG de la figura 04. Si también vas a conectar otros periféricos, usa en su lugar un concentrador OTG. Inserta el extremo micro-USB del adaptador o del concentrador en el puerto de datos marcado USB. Conecta el extremo USB-A del cable de datos a la toma USB-A hembra del adaptador o a un puerto USB-A del concentrador y el extremo USB-C a la Heltec. Reserva PWR IN para la fuente de la Pi, que conectarás en el capítulo 6.

Si usas Linux nativo, conecta la radio al PC. Con Docker Compose, conéctala al anfitrión.

La figura 04 corresponde al montaje con Raspberry Pi y la figura 06 al anfitrión físico del Gateway, también cuando se ejecuta en contenedor. En cada una, el número 1 muestra la antena y el 2 la conexión USB.

En ambos casos usa un solo cable de datos. El extremo de la Heltec es USB-C. El extremo del anfitrión puede ser USB-A o USB-C según su puerto, de modo que el cable será USB-A a USB-C o USB-C a USB-C.

<!-- figure:03 | Vista ampliada de la Heltec girada para mostrar la toma LoRa y la conexión de su antena -->
<!-- figure:04 | Dos vistas numeradas dentro de círculos. 1, detalle de la figura 03 con la antena LoRa en la Heltec girada. 2, adaptador OTG de micro-USB a USB-A hembra en el puerto USB de datos de la Raspberry Pi y cable USB-A a USB-C hasta la Heltec -->
<!-- figure:06 | Dos vistas numeradas dentro de círculos. 1, detalle común de la figura 03 con la antena LoRa en la Heltec girada. 2, un cable USB de datos al anfitrión físico. Dibujo principal con USB-A en el anfitrión y ampliación con las alternativas USB-A a USB-C y USB-C a USB-C -->

En el PC con Linux nativo, enciende el equipo y vuelve al paso 4 del capítulo 2. En el montaje con contenedor, una vez conectada la radio al anfitrión, enciéndelo. Cuando Linux haya arrancado, continúa en el paso 2 del capítulo 4. Si usas Raspberry Pi, mantenla apagada y sigue el capítulo 6.

Para otra Raspberry Pi, consulta los puertos y la alimentación de ese modelo. Con el equipo apagado, conecta la antena y después la radio a un puerto USB de datos adecuado. Prepara la fuente y la pantalla según la documentación del fabricante antes de encender.

## 6. Encender el Gateway por primera vez

Si usas Raspberry Pi Zero 2 W, comprueba que la microSD está insertada y que la Heltec está conectada al puerto de datos mediante OTG, según el capítulo 5. Si utilizas una pantalla HDMI para consultar la consola, conéctala al mini HDMI antes de dar alimentación.

1. Conecta una fuente adecuada al puerto micro-USB marcado PWR IN de la Raspberry Pi Zero 2 W.
2. Enchufa la fuente a la toma de corriente. La Raspberry Pi arranca al recibir alimentación.

En la consola HDMI de la Raspberry Pi, consulta la URL, `TLS SHA-256` y `CODE`. Puedes obtener los tres datos aunque la OLED esté en blanco. La OLED puede mostrar la dirección IPv4 y el código vigente, pero no la huella TLS. La comprobación de la Heltec se realiza en el asistente después de introducir el código.

<!-- figure:05 | La Heltec está conectada a la Raspberry Pi mediante OTG. Se conecta la fuente a PWR IN y después a la toma de corriente. Una pantalla HDMI es opcional si puedes verificar la huella TLS por otro canal independiente y fiable -->

\* La pantalla HDMI es opcional. La OLED de la Heltec puede mostrar la dirección y el código de configuración.

Si usas Docker Compose, el anfitrión y los servicios ya se iniciaron en el capítulo 4. Comprueba allí su estado y usa el comando indicado para ver URL, huella y código. No los reinicies solo para consultar estos datos.

En la Raspberry Pi, si el código ha caducado o se ha invalidado y no hay una sesión de configuración activa, necesitas acceso administrativo a la Pi para renovarlo. Usa un terminal con `sudo`, mediante una sesión remota ya disponible o una pantalla HDMI y un teclado local en un puerto adecuado. En Zero 2 W, usa el concentrador OTG que comparte con la radio. Ejecuta este comando. El resultado del servicio aparece en la consola HDMI, no en la sesión remota. La OLED puede volver a mostrar el código si la radio está conectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

## 7. Abrir el asistente

Conecta el ordenador a una red desde la que puedas acceder al Gateway. En Raspberry Pi, si la OLED muestra la dirección IPv4, escribe `https://` seguido de esa dirección y `/setup` en el navegador. Si la OLED no muestra la dirección, comprueba la conexión de red o consulta la consola HDMI. Si usas la consola HDMI o un Gateway en contenedor, introduce la URL indicada en su consola o terminal. En un PC con Linux nativo, abre la URL que muestra el instalador en el terminal.

Antes de introducir un código o credenciales, compara la huella SHA-256 del certificado del Gateway o de su autoridad de confianza, según corresponda, con `TLS SHA-256` de la consola o con una referencia independiente y fiable del mismo Gateway.

El valor `TLS SHA-256` puede corresponder a una autoridad certificadora. En ese caso, comprueba también que el certificado del Gateway forme una cadena válida hasta esa autoridad y cubra la dirección de acceso.

Si no puedes comprobar lo anterior, no tienes una referencia fiable o la huella no coincide, detén el proceso. Si coincide, continúa hasta seleccionar el idioma.

<!-- screen:installation-open-setup | Pantalla inicial del asistente con selección de idioma -->

## 8. Resolver problemas de instalación

Si la Raspberry Pi no arranca, comprueba la alimentación, que la imagen grabada corresponda al modelo de Raspberry Pi, la orientación de la microSD y el resultado de la verificación de Imager. Si el navegador no abre la página, comprueba la red de ambos equipos y usa la IPv4 y el puerto indicados por el Gateway. Si el navegador advierte sobre el certificado, contrasta su huella antes de continuar. No aceptes una identidad diferente.

Si la radio no aparece, revisa la antena y el cable USB de datos. En Raspberry Pi comprueba que la radio está conectada al puerto USB de datos y, si usas un adaptador o concentrador OTG, revisa su conexión. Si usas Docker Compose, comprueba además la asignación del dispositivo, el grupo y el estado de comunicaciones. Si un servicio no inicia, consulta el estado de Compose y corrige el requisito indicado. No borres volúmenes para resolver un fallo de arranque.
