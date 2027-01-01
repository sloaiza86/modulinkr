# Instalación do Gateway ModuLinkr

Prepara o Gateway nunha Raspberry Pi, nun PC con Linux ou con Docker Compose e abre o asistente de posta en marcha.

## 1. Escoller o método de instalación

O Gateway recibe as tramas LoRa dos nodos e envía as lecturas ao Servidor. Escolle o equipo no que executarás o Gateway. Durante a posta en marcha poderás instalar o Servidor ou vincular un existente.

| Equipo | Método |
| --- | --- |
| Raspberry Pi dedicada cunha microSD que poidas borrar | [Instalar ModuLinkr nunha Raspberry Pi](#chapter-3) |
| PC con Debian ou Ubuntu e servizos xestionados por systemd | [Instalar ModuLinkr en Linux](#chapter-2) |
| Anfitrión Linux con Docker, Compose e acceso ao porto USB da radio | [Instalar ModuLinkr con Docker Compose](#chapter-4) |

A radio permanece conectada ao Gateway. O navegador pode funcionar noutro ordenador da mesma rede.

O Gateway usa unha [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectala, comproba o modelo, a revisión e a banda. Escolle unha variante e unha antena compatibles cos nodos e coa normativa local.

<!-- figure:01 | Radio LoRa, antena e un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG e fonte de alimentación. Opción B co anfitrión Docker -->

O ficheiro `nodes.tar.gz` contén o firmware dos nodos. Non cómpre descargar `lora-radio.bin` por separado. O asistente usa a imaxe de firmware da radio LoRa incluída no Gateway.

Antes de seleccionar, dar de alta ou recuperar un equipo, le a referencia impresa na radio LoRa e na base LoRa do nodo. Comproba na etiqueta ou na ficha do fabricante que cada radio e a súa antena admiten a banda escollida.

EU868 require unha radio LoRa HF e CN470 unha radio LoRa LF. Para AS923, comproba a variante rexional e a referencia da base. Se a referencia é ilexible ou a banda non coincide, detén o proceso ata identificar o equipo e a antena.

A confirmación só indica que a radio aceptou os parámetros: non identifica a antena nin demostra que a variante física sexa correcta. Unha perda de ligazón en servizo non demostra por si soa unha incompatibilidade.

## 2. Instalar ModuLinkr en Linux

Para instalar un Gateway novo en Debian ou Ubuntu, usa o instalador da última versión dispoñible para Linux. Se o Gateway xa está en servizo, consulta as notas da versión e actualízao desde o visor.

### Antes de comezar

| Compoñente | Requisito |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Rede | Ethernet · IPv4 · TCP 443 |
| Ferramentas | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Precisas Debian ou Ubuntu de 64 bits (amd64 ou arm64), Python 3.11 ou posterior do sistema, systemd e permisos de administración. Reserva un enderezo IPv4 estable, comproba que o porto TCP 443 estea libre e que teñas acceso aos repositorios da distribución e a PyPI. Conecta o PC por Ethernet antes de comezar. O instalador engade NetworkManager. Para recuperar a conexión por Wi-Fi cómpre un adaptador que admita o modo de punto de acceso.

Co equipo apagado, conecta primeiro a antena e despois a radio LoRa a un porto USB de datos. Acende o equipo e abre un terminal privado.

<!-- figure:06 | Cable USB de datos entre a radio e o equipo que executa o Gateway -->

[Conectar a radio ao Gateway](#chapter-5)

### Descargar, verificar e instalar o Gateway

> Descarga `install.sh` só por HTTPS desde o repositorio oficial de ModuLinkr en GitHub. Inclúe a chave pública para verificar a sinatura do ficheiro de sumas de comprobación.

Precisas conexión a Internet. No terminal, sitúate nun directorio baleiro e pega as dúas liñas xuntas. A segunda orde só se executa se a descarga remata correctamente.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

O instalador detecta a distribución e a arquitectura. Antes de pedir permisos de administración, verifica a sinatura e compara a pegada SHA-256 do paquete coa da mesma versión. Se falla algunha comprobación, detente. Se as dúas son correctas, APT instala o paquete e as dependencias.

### Instalación manual avanzada

Escolle esta alternativa só se precisas a versión indicada. Usa un único procedemento.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Antes de usares os ficheiros, verifica a sinatura da lista e a suma SHA-256 de cada un. Se falla algunha comprobación, detente.

Obtén a chave pública Ed25519 do catálogo, `update-catalog.pub`, por unha canle de confianza independente da descarga. A chave `firmware-release.pem` é para os nodos e non serve para verificar esta lista.

No equipo Linux, abre Bash no cartafol que contén a chave de confianza. Necesitas curl, OpenSSL 3 ou posterior, sha256sum e sudo. As ordes detectan a arquitectura e descargan o paquete correspondente, a lista de sumas de comprobación e a sinatura. Só se pide autorización para instalar o paquete con APT despois de comprobar a sinatura e a suma do paquete.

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

Comproba que aparece `OK` a carón do nome do paquete. Se falla a verificación, detente e revisa a chave e a orixe da descarga.

### Comprobar o resultado e retomar a instalación

Se aparecen varios portos, introduce a ruta do porto da radio LoRa. Se non se detecta a placa, comproba a antena e o cable USB de datos.

Cando arrinquen os servizos, consulta `URL` · `TLS SHA-256` · `CODE` no terminal. Se o código caduca e non tes unha sesión de configuración activa, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` nun terminal privado sen redirixir a saída.

Se APT xa instalou o paquete e se interrompeu a configuración, resolve o problema e executa `sudo /usr/lib/modulinkr-gateway/install.sh` no mesmo equipo. Conserva os datos, as chaves e os ficheiros da instalación. Para as actualizacións posteriores, utiliza o visor.

### Abrir o asistente

O código de oito díxitos caduca aos 15 minutos. Abre o URL que remata en `/setup`. Unha vez comprobado o certificado e desbloqueado o Gateway, prepara a radio LoRa antes de configurar a rede LoRa.

> Antes de introducir un código ou credenciais, compara a pegada SHA-256 do certificado do Gateway ou da súa autoridade de confianza, segundo corresponda, con `TLS SHA-256` da consola ou cunha referencia independente e fiable do mesmo Gateway.

[Comprobar o certificado do Gateway](#chapter-7) · [Iniciar unha instalación nova](../setup/gl.md#chapter-1) · [Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2)

## 3. Instalar ModuLinkr nunha Raspberry Pi

A imaxe inclúe o sistema operativo e os servizos do Gateway. Grávaa nunha microSD desde outro ordenador e conecta a radio antes de acender a Raspberry Pi.

O Gateway precisa a radio LoRa para comunicarse cos nodos desa rede. Podes consultar o código de configuración na pantalla da radio ou nun monitor conectado á Raspberry Pi por HDMI.

### Antes de comezar

| Compoñente | Requisito |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Tarxeta microSD e lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Rede | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. Podes prescindir do monitor se configuras a conta de Raspberry Pi OS en Imager e podes comprobar a pegada TLS por outra vía fiable. A Zero 2 W ten un porto mini HDMI. |

O cableado e a alimentación ilustrados usan a Zero 2 W como exemplo. Noutro modelo, consulta os portos e a fonte antes de conectar a radio. Non deas por feito que precisa o adaptador OTG ou o porto PWR IN da Zero 2 W.

Para Raspberry Pi Zero 2 W precísanse unha microSD, un lector para o ordenador, unha fonte de alimentación adecuada para a Pi, un adaptador OTG de micro-USB a USB-A femia e un único cable de datos USB-A a USB-C. Se tamén precisas un adaptador Ethernet USB, un teclado ou outros periféricos, fai falta un concentrador OTG con portos suficientes para todos no canto do adaptador simple.

O Gateway usa unha [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectala, comproba o modelo, a revisión e a banda. Escolle unha variante e unha antena compatibles cos nodos e coa normativa local.

Antes de comezar, comproba que podes consultar as asignacións DHCP do encamiñador ou pídelle ao administrador da rede o enderezo IPv4 da Raspberry Pi. Se non tes unha referencia independente para verificar o certificado do Gateway, prepara un monitor HDMI.

### Descargar a imaxe

**ModuLinkr 1.2.0**

- [Imaxe · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catálogo · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Antes de usares os ficheiros, verifica a sinatura da lista e a suma SHA-256 de cada un. Se falla algunha comprobación, detente.

### Como comprobar a integridade da imaxe

Descarga tamén `SHA256SUMS` e `SHA256SUMS.sig` da mesma versión. Obtén a chave pública Ed25519 do catálogo, `update-catalog.pub`, por unha canle de confianza independente da descarga. A chave `firmware-release.pem` é para os nodos e non serve para verificar esta lista.

Garda os ficheiros e a chave nun directorio baleiro. Abre nese directorio un terminal Linux con OpenSSL 3 ou posterior e verifica primeiro a sinatura da lista.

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

Comproba que apareza `OK` a carón de cada ficheiro. Se a sinatura non é válida ou falta algún resultado, non extraias o paquete nin graves a tarxeta.

### Preparar a microSD

Con Raspberry Pi Imager instalado en Linux, abre un terminal no directorio dos ficheiros verificados. Para cargar o catálogo local, inicia Imager con esta orde. Se xa tes a imaxe verificada, tamén podes abrir Imager desde o menú de aplicacións e escoller o ficheiro local.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Importante**
>
> Gravar a imaxe borra a microSD seleccionada. Garda antes os datos necesarios.

1. Insire a microSD no lector do ordenador. Abre Raspberry Pi Imager e selecciona o modelo que vas usar, por exemplo Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Modelo de Raspberry Pi · Imager en castelán | A Raspberry Pi Zero 2 W está seleccionada na lista de catro modelos. -->

2. Escolle a imaxe local verificada ou **ModuLinkr Gateway** no catálogo verificado. Comproba o nome e a capacidade da microSD.

<!-- screen:installation-imager-os | Imaxe do Gateway · Imager en castelán | ModuLinkr Gateway está seleccionado no catálogo imager.json. -->

<!-- screen:installation-imager-storage | Non se detecta ningunha tarxeta · Imager en castelán | A lista está baleira e o botón Siguiente está desactivado. -->

3. Antes de gravar, prepara unha conexión cunha IPv4 de administración dispoñible e estable, por exemplo cunha reserva DHCP. Escolle Wi-Fi de 2,4 GHz ou Ethernet.
   - Se vas instalar ModuLinkr sen monitor, usa Raspberry Pi Imager para definir o nome de usuario e o contrasinal de Raspberry Pi OS. Se non podes facelo, conecta un monitor e un teclado para crear a conta na primeira arrincada. Máis adiante crearás a conta de ModuLinkr co asistente do Gateway.
   - Se Imager ofrece personalización Wi-Fi para esta imaxe, introduce o nome da rede, o contrasinal e o país. Se non a ofrece, consegue un catálogo que o permita ou prepara Ethernet antes da primeira arrincada.
   - Coa Zero 2 W apagada, para Ethernet conecta o cable de rede a un adaptador compatible e este ao concentrador USB OTG que compartirá coa radio. Se vas necesitar un teclado local, conéctao tamén ao concentrador antes da primeira arrincada.
4. Inicia a gravación, confirma o borrado e agarda pola verificación. Se falla, resolve o erro antes de usar a tarxeta.
5. Se Imager non a expulsou, expulsa a tarxeta de forma segura. Insírea na Raspberry Pi apagada coa orientación da rañura.

<!-- figure:02 | Inserción da microSD na Raspberry Pi apagada -->

### Conectar a radio e acender a Raspberry Pi

Se a antena xa está montada, comproba que a conexión está ben encaixada. Se está solta, centra o conector do cable ou da antena sobre o conector da placa e preme perpendicularmente, sen forzalo. Non o enrosques na placa. Unha antena de pa pode usar un cable adaptador cunha rosca no outro extremo. A antena subministrada pode ser distinta. Comproba que sexa adecuada para a banda.

<!-- figure:03 | Vista ampliada da radio LoRa virada para mostrar a toma LoRa e a conexión da antena -->

Coa Zero 2 W apagada, conecta o adaptador ou concentrador OTG ao porto marcado USB. Conecta a radio LoRa ao adaptador co cable USB de datos. Se usas un monitor, conéctao ao porto mini HDMI. Deixa libre PWR IN ata o último paso.

<!-- figure:04 | Antena LoRa e cable de datos entre a radio LoRa e o adaptador OTG da Zero 2 W -->

Para outra Raspberry Pi, consulta os portos e a alimentación dese modelo. Co equipo apagado, conecta a antena e despois a radio a un porto USB de datos adecuado.

1. Conecta unha fonte adecuada ao porto micro-USB marcado PWR IN da Raspberry Pi Zero 2 W.
2. Enchufa a fonte á toma de corrente. A Raspberry Pi arrinca ao recibir alimentación.

<!-- figure:05 | A radio LoRa está conectada á Raspberry Pi mediante OTG. Conéctase a fonte a PWR IN e despois á toma de corrente -->

\* A consola HDMI amosa a pegada TLS. Cando o firmware está listo, a pantalla da radio LoRa amosa o enderezo IP e o código.

### Abrir o asistente

Busca a Raspberry Pi na lista de clientes DHCP do encamiñador. Comproba que o enderezo IPv4 coincide co da reserva ou co que che facilitou o administrador da rede. Desde un equipo da mesma rede, abre ese enderezo por HTTPS coa ruta `/setup`.

> O enderezo IP permite localizar o Gateway. Antes de autorizar a gravación do firmware ou de introducir o código, compara a pegada TLS coa da consola HDMI ou con outra referencia independente e fiable do mesmo Gateway. Se non a podes comprobar ou non coincide, detente.

[Consultar o código na Raspberry Pi](#chapter-6)

[Comprobar o certificado do Gateway](#chapter-7) · [Iniciar unha instalación nova](../setup/gl.md#chapter-1) · [Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla inicial do asistente coa selección de idioma -->

### Se non se abre o asistente

Se a Raspberry Pi non arrinca, comproba a alimentación, que a imaxe gravada corresponda ao modelo de Raspberry Pi, a orientación da microSD e a verificación de Imager.

Se non configuraches a conta de Raspberry Pi OS en Imager, conecta un monitor e un teclado á Pi. Se o sistema che pide que crees a conta, faino para que se inicie o Gateway.

Se o navegador non abre a páxina, comproba a rede de ambos os equipos e usa a IPv4 e o porto indicados polo Gateway. Se o navegador advirte sobre o certificado, contrasta a pegada. Non aceptes unha identidade distinta.

[Resolver problemas de instalación](#chapter-8)

## 4. Instalar ModuLinkr con Docker Compose

Para instalar o paquete precisas un anfitrión Linux cun enderezo IPv4 estable, `sudo`, systemd, `python3-venv`, Docker e Docker Compose. Debe ter acceso aos repositorios de paquetes e a PyPI. Para compartir o anfitrión co Servidor cómpre Compose 2.24.4 ou posterior que admita `!override`.

### Antes de comezar

| Compoñente | Requisito |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Rede | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Co equipo apagado, conecta primeiro a antena e despois a radio LoRa a un porto USB de datos. Acende o equipo e abre un terminal privado.

<!-- figure:06 | Cable USB de datos entre a radio e o equipo que executa o Gateway -->

[Conectar a radio ao Gateway](#chapter-5)

Abre un terminal no directorio de descargas do anfitrión. Comproba a arquitectura e a instalación de Docker.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Descargar e verificar o paquete

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Importante**
>
> Antes de usares os ficheiros, verifica a sinatura da lista e a suma SHA-256 de cada un. Se falla algunha comprobación, detente.

Obtén a chave pública Ed25519 do catálogo, `update-catalog.pub`, por unha canle de confianza independente da descarga. A chave `firmware-release.pem` é para os nodos e non serve para verificar esta lista.

No equipo Linux, abre Bash nun directorio novo coa chave de confianza. Precisas curl, OpenSSL 3 ou posterior e sha256sum. Executa as ordes na secuencia indicada e detente se se produce algún erro.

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

Comproba que apareza `OK` a carón de cada ficheiro. Se a sinatura non é válida ou falta algún resultado, non extraias o paquete nin graves a tarxeta.

### Preparar o equipo e as variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Revisa a lista antes da extracción. Detente se hai ligazóns, rutas absolutas ou compoñentes `..`. Comproba que `/opt` sexa un directorio de `root` sen ligazóns nin permisos de escritura para o grupo ou o resto de usuarios. Se `/opt/modulinkr-compose` xa existe, non o reutilices nin o sobrescribas. Detente se se produce algún erro.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

O comando `find` non debe mostrar nada. Todos os ficheiros e directorios deben pertencer a `root`, sen ligazóns nin permisos de escritura para o grupo ou o resto de usuarios. Unha vez comprobado, dá acceso de lectura aos ficheiros de instalación do Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Conserva `server-image` a carón de `images.tar`. Antes de cargar as dúas imaxes, comproba se precisas conservar outras coas mesmas etiquetas locais. Se preparas outro anfitrión só para o Servidor, remata aquí tras cargar as imaxes.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

No anfitrión do Gateway, entra no directorio de Compose e crea `.env` só se aínda non existe. O ficheiro debe pertencer a `root` e ter permisos `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

No terminal do anfitrión Linux executa a seguinte consulta. Usa a ligazón estable da radio se existe.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Se o directorio non existe ou non hai unha ligazón para a radio, executa esta segunda consulta no mesmo anfitrión Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En ambas as saídas, a primeira columna é a ruta e a segunda o número do grupo. Un porto serie pode pertencer a outro equipo. Identifica a radio con certeza e detén a configuración se non podes facelo. A ruta tty pode cambiar ao reconectala, polo que convén comprobala.

Usa `sudoedit .env` para completar a configuración. Non gardes contrasinais neste ficheiro. Define `MODULINKR_RADIO_DEVICE` coa ruta real da radio e `MODULINKR_RADIO_GROUP` co número obtido.

Engade a seguinte liña para que o Gateway localice o paquete do Servidor e verifique a súa sinatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escribe unha asignación por liña. Por exemplo, `MODULINKR_WEB_PORT=8443` fixa o porto externo 8443.

Define `MODULINKR_SETUP_ORIGIN` como unha única orixe HTTPS coa IPv4 estable do anfitrión, sen `/setup`. O porto externo predeterminado é 443. Se usas outro, indícao tamén en `MODULINKR_WEB_PORT` e engádeo á orixe. O servizo web usa 8443 dentro do contedor. Reserva a IPv4 na rede.

Conserva os volumes `gateway-data`, `gateway-web` e `gateway-connections`, que gardan datos, estado web e conexións. Non os elimines para reiniciar. O asistente instala despois o Servidor no seu propio proxecto. Se o Gateway e o Servidor usan Docker no mesmo anfitrión, indica a mesma IPv4 para o Servidor no asistente. Só se usas un nome adicional para ese anfitrión, declárao en `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrincar e comprobar

Garda `.env` e valida a configuración no mesmo directorio. Se falla o primeiro comando, corrixe o erro antes de iniciar os servizos.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Cos servizos en marcha, activa as actualizacións do Gateway no anfitrión. O instalador engade `compose.updates.yml` e reinicia o contedor do Gateway. Comproba que o servizo de actualizacións estea activo.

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

Se o estado do servizo non é `active`, resolve o problema antes de continuar. Inclúe `-f compose.updates.yml` en todos os comandos posteriores de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Comproba que `communications` está en execución. O estado correcto do servizo web non demostra a comunicación por radio. Se `communications` non arrinca ou falta a radio, revisa o cable, a ruta do dispositivo e o grupo antes de repetir.

No mesmo terminal e directorio, coa mesma configuración, consulta o URL, a pegada e o código. Non compartas a saída.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

A saída mostra `URL` rematado en `/setup`, `TLS SHA-256` e `CODE`. Compara a pegada do certificado presentado ao navegador con `TLS SHA-256` antes de introducir o código. O código caduca aos 15 minutos. Se caduca ou se invalida sen unha sesión activa, executa o comando de novo para obter un vixente.

No exemplo de Vega Clara, o host Linux executa o Gateway e a radio permanece conectada a el. O resultado esperado é o asistente accesible no URL mostrado. Se non abre, revisa o estado de Compose, o dispositivo USB e a rede antes de tentalo de novo. Cando desbloquees o Gateway, o asistente comprobará a radio LoRa a través do porto USB asignado ao contedor.

### Abrir o asistente

O código de oito díxitos caduca aos 15 minutos. Abre o URL que remata en `/setup`. Unha vez comprobado o certificado e desbloqueado o Gateway, prepara a radio LoRa antes de configurar a rede LoRa.

> Antes de introducir un código ou credenciais, compara a pegada SHA-256 do certificado do Gateway ou da súa autoridade de confianza, segundo corresponda, con `TLS SHA-256` da consola ou cunha referencia independente e fiable do mesmo Gateway.

[Comprobar o certificado do Gateway](#chapter-7) · [Iniciar unha instalación nova](../setup/gl.md#chapter-1) · [Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2)

## 5. Conectar a radio ao Gateway

Co equipo e a radio sen alimentación, revisa a antena LoRa da [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). Na revisión indicada, o pequeno conector IPEX/U.FL de LoRa está cara ao extremo oposto ao USB-C. Comproba as marcas da placa. O resorte metálico da placa é a antena de Wi-Fi e Bluetooth, non o conector LoRa.

Antes de seleccionar, dar de alta ou recuperar un equipo, le a referencia impresa na radio LoRa e na base LoRa do nodo. Comproba na etiqueta ou na ficha do fabricante que cada radio e a súa antena admiten a banda escollida.

EU868 require unha radio LoRa HF e CN470 unha radio LoRa LF. Para AS923, comproba a variante rexional e a referencia da base. Se a referencia é ilexible ou a banda non coincide, detén o proceso ata identificar o equipo e a antena.

Se a antena xa está montada, comproba que a conexión está ben encaixada. Se está solta, centra o conector do cable ou da antena sobre o conector da placa e preme perpendicularmente, sen forzalo. Non o enrosques na placa. Unha antena de pa pode usar un cable adaptador cunha rosca no outro extremo. A antena subministrada pode ser distinta. Comproba que sexa adecuada para a banda.

<!-- figure:03 | Vista ampliada da radio LoRa virada para mostrar a toma LoRa e a conexión da antena -->

Con Linux nativo, conecta a radio ao PC. Con Docker Compose, conéctaa ao anfitrión.

Nos dous casos usa un só cable de datos. O extremo da radio LoRa é USB-C. O do anfitrión pode ser USB-A ou USB-C segundo o porto, así que o cable será USB-A a USB-C ou USB-C a USB-C.

<!-- figure:06 | Cable USB de datos entre a radio e o equipo que executa o Gateway -->

Coa Zero 2 W apagada, conecta o adaptador ou concentrador OTG ao porto marcado USB. Conecta a radio LoRa ao adaptador co cable USB de datos. Se usas un monitor, conéctao ao porto mini HDMI. Deixa libre PWR IN ata o último paso.

<!-- figure:04 | Antena LoRa e cable de datos entre a radio LoRa e o adaptador OTG da Zero 2 W -->

Para outra Raspberry Pi, consulta os portos e a alimentación dese modelo. Co equipo apagado, conecta a antena e despois a radio a un porto USB de datos adecuado. Prepara a fonte e a pantalla segundo a documentación do fabricante antes de acender.

[Instalar ModuLinkr nunha Raspberry Pi](#chapter-3) · [Instalar ModuLinkr en Linux](#chapter-2) · [Instalar ModuLinkr con Docker Compose](#chapter-4)

## 6. Consultar o código na Raspberry Pi

Na pantalla da radio LoRa podes consultar o enderezo IP e o código de configuración. Tamén podes lelos na consola HDMI da Raspberry Pi, que amosa ademais a pegada TLS. En ambos os casos precisas a radio para a comunicación LoRa.

Busca a Raspberry Pi na lista de clientes DHCP do encamiñador. Comproba que o enderezo IPv4 coincide co da reserva ou co que che facilitou o administrador da rede. Desde un equipo da mesma rede, abre ese enderezo por HTTPS coa ruta `/setup`.

> O enderezo IP permite localizar o Gateway. Antes de autorizar a gravación do firmware ou de introducir o código, compara a pegada TLS coa da consola HDMI ou con outra referencia independente e fiable do mesmo Gateway. Se non a podes comprobar ou non coincide, detente.

### Raspberry Pi · Se a radio LoRa non amosa o código

Se xa ves o código, conserva o firmware instalado. Se a radio é nova ou a pantalla está en branco, só podes preparala antes de introducir o código durante a configuración inicial coa imaxe de Raspberry Pi.

> A instalación do firmware substitúe o contido da placa. Se non podes identificar o modelo e o porto, detente.

<!-- screen:setup-first-radio | Confirmación do modelo e da substitución do firmware antes de desbloquear o Gateway | Confirmo que é unha Heltec WiFi LoRa 32 V3 e autorizo a substitución do firmware · Confirmar e continuar -->

1. Na pantalla do código, preme **Preparar a radio LoRa**. Comproba que a placa leva a referencia **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que é unha Heltec WiFi LoRa 32 V3 e autorizo a substitución do firmware** e preme **Confirmar e continuar**. Deixa a antena conectada.
3. Agarda a que cho indique o asistente. A partir dese momento tes 90 segundos en total para desconectar a radio da Raspberry Pi e volver conectar a mesma placa ao mesmo porto USB.
4. Agarda a que o Gateway comprobe o porto e a compatibilidade. Mantén conectados o cable USB e a alimentación mentres se instala o firmware incluído. Cando se reinicie a radio, le o código vixente na pantalla.

Se hai varios dispositivos posibles, a placa cambiou ou non se completou a confirmación, revisa a conexión antes de volver tentalo. Tamén podes consultar o código por HDMI.

### Introducir o código

O código de oito díxitos caduca aos 15 minutos. Escribe o código en **Código de configuración** e preme **Desbloquear o Gateway**.

Tras verificar o código, o Gateway segue o procedemento habitual de preparación da radio LoRa en Raspberry Pi, Linux e Docker Compose.

### Renovar o código

Na Raspberry Pi, se o código caducou ou se invalidou e non hai unha sesión de configuración activa, necesitas acceso administrativo á Pi para renovalo. Usa un terminal con `sudo`, mediante unha sesión remota xa dispoñible ou unha pantalla HDMI e un teclado local nun porto adecuado. Na Zero 2 W, usa o concentrador OTG que comparte coa radio. Executa este comando. O resultado do servizo aparece na consola HDMI, non na sesión remota. A OLED pode volver mostrar o código se a radio está conectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Comprobar o certificado do Gateway](#chapter-7)

## 7. Comprobar o certificado do Gateway

O código de oito díxitos caduca aos 15 minutos. Abre o URL que remata en `/setup`. Unha vez comprobado o certificado e desbloqueado o Gateway, prepara a radio LoRa antes de configurar a rede LoRa.

Antes de introducir un código ou credenciais, compara a pegada SHA-256 do certificado do Gateway ou da súa autoridade de confianza, segundo corresponda, con `TLS SHA-256` da consola ou cunha referencia independente e fiable do mesmo Gateway.

O valor `TLS SHA-256` pode corresponder a unha autoridade certificadora. Nese caso, comproba tamén que o certificado do Gateway forme unha cadea válida ata esa autoridade e cubra o enderezo de acceso.

> Se non podes comprobar o anterior, non tes unha referencia fiable ou a pegada non coincide, detén o proceso. Se coinciden, continúa ata a selección de idioma.

<!-- screen:installation-open-setup | Pantalla inicial do asistente coa selección de idioma -->

[Iniciar unha instalación nova](../setup/gl.md#chapter-1) · [Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2)

## 8. Resolver problemas de instalación

### Se non se abre o asistente

Se a Raspberry Pi non arrinca, comproba a alimentación, que a imaxe gravada corresponda ao modelo de Raspberry Pi, a orientación da microSD e a verificación de Imager.

Se non configuraches a conta de Raspberry Pi OS en Imager, conecta un monitor e un teclado á Pi. Se o sistema che pide que crees a conta, faino para que se inicie o Gateway.

Se o navegador non abre a páxina, comproba a rede de ambos os equipos e usa a IPv4 e o porto indicados polo Gateway. Se o navegador advirte sobre o certificado, contrasta a pegada. Non aceptes unha identidade distinta.

[Comprobar o certificado do Gateway](#chapter-7) · [Consultar o código na Raspberry Pi](#chapter-6)

### Non aparece a radio ou non se inicia un servizo

Se a radio non aparece, revisa a antena e o cable USB de datos. Na Raspberry Pi comproba que a radio está conectada ao porto USB de datos e, se usas un adaptador ou concentrador OTG, revisa a súa conexión. Se usas Docker Compose, comproba tamén a asignación do dispositivo, o grupo e o servizo de comunicacións. Se un servizo non arrinca, consulta o estado de Compose e corrixe o requisito indicado. Non borres volumes para resolver a arrincada.

[Conectar a radio ao Gateway](#chapter-5) · [Instalar ModuLinkr con Docker Compose](#chapter-4)
