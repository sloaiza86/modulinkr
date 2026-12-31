# Installacion deth Gateway ModuLinkr

Premanís eth Gateway en ua Raspberry Pi, en un PC damb Linux o damb Docker Compose e daurís er assistent de mesa en marcha.

## 1. Trigar eth metòde d’installacion

Eth Gateway recep es trames LoRa des nòdes e envie es lectures ath Servidor. Triga er equip a on s’executarà eth Gateway. Pendent era mesa en marcha poderàs installar eth Servidor o vincular-ne un d’existent.

| Equip | Metòde |
| --- | --- |
| Raspberry Pi dedicada damb ua microSD que pogues escafar | [Installar ModuLinkr en ua Raspberry Pi](#chapter-3) |
| PC damb Debian o Ubuntu e servicis gestionadi per systemd | [Installar ModuLinkr en Linux](#chapter-2) |
| Amfitrion Linux damb Docker, Compose e accès ath pòrt USB dera ràdio | [Installar ModuLinkr damb Docker Compose](#chapter-4) |

Era ràdio demore connectada ath Gateway. Eth navegador pòt foncionar en un aute ordenador deth madeish hilat.

Eth Gateway emplegue ua [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) damb SX1262. Abans de connectar-la, verifica eth modèl, era revision e era banda. Triga ua varianta e ua antena compatibles damb es nòdes e era normativa locau.

<!-- figure:01 | Heltec, antena e un cable USB de donades. Opcion A damb Raspberry Pi, microSD, lector, adaptador OTG e hònt d’alimentacion. Opcion B damb er òste Docker -->

Eth fichèr `nodes.tar.gz` conten eth firmware des nòdes. Non te cau descargar `lora-radio.bin` per separat. Er assistent emplegue era imatge de firmware dera Heltec includida en Gateway.

Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena Heltec V3 e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua Heltec HF e CN470 ua Heltec LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Era confirmacion sonque indique qu’era ràdio a acceptat es paramètres: non identifique era antena ne demòstre qu’era varianta fisica sigue corrècta. Ua pèrta d’enlaç en servici non demòstre per era soleta ua incompatibilitat.

## 2. Installar ModuLinkr en Linux

Seguís aguest procediment entà ua installacion naua. S’eth Gateway ja a ua identitat de ModuLinkr, emplega eth procediment d’actualizacion entà conservar-la.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Hilat | Ethernet · IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Cau Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior deth sistèma, systemd e permisi d’administracion. Resèrva ua adreça IPv4 establa. Verifica qu’eth pòrt TCP 443 sigue liure e que pogues accedir as depòsits dera distribucion e a PyPI. Connecta eth PC per Ethernet abans de començar. Er installador hig NetworkManager. Entà recuperar era connexion per Wi-Fi cau un adaptador qu’admete eth mòde de punt d’accès.

Damb er equip atudat, connecta prumèr era antena e dempús era Heltec a un pòrt USB de donades. Aluga er equip e daurís un terminau privat.

<!-- figure:06 | Cable USB de donades entre era ràdio e er equip qu’execute eth Gateway -->

[Connectar era ràdio ath Gateway](#chapter-5)

### Descargar e verificar eth paquet

**ModuLinkr 1.0.0**

- [gateway-linux.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/gateway-linux.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

> **Important**
>
> Verifica era signatura dera lista e era soma SHA-256 de cada fichèr abans d’emplegar-lo. Se bèra comprovacion falle, artura-te.

Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

En equip Linux, daurís Bash en un directòri nau damb era clau de confiança. Te cau curl, OpenSSL 3 o posterior e sha256sum. Executa es ordes ena seqüéncia indicada e artura-te se i a bèth error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0
package=gateway-linux.tar.gz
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

Comprova qu’apareishe `OK` ath costat de cada fichèr. S’era signatura non ei valida o manque bèth resultat, non extragues eth paquet ne graves era carta.

### Installar eth Gateway

En madeish terminau, extrè eth paquet en un directòri nau e inicia er installador.

```bash
mkdir gateway-linux &&
tar -xzf gateway-linux.tar.gz -C gateway-linux &&
cd gateway-linux &&
sudo bash ./install.sh
```

Se i a diuèrsi pòrts, identifica eth dera Heltec. Torna a executar era comanda damb `--radio` seguit dera rota deth pòrt. Se i a un ligam estable en `/dev/serial/by-id/`, emplega-lo. Se non apareish cap de pòrt, verifica eth cable de donades e era connexion USB.

### Comprovar eth resultat

Un còp verificadi es servicis, eth terminau mòstre `URL`, `TLS SHA-256` e `CODE`. Eth còdi caduque ath cap de 15 minutes. Se te cau consultar-lo e non i a cap de session de configuracion activa, executa `sudo bash ./install.sh --setup-code` en madeish directòri, sense redirigir era sortida. Se ja as ua session dubèrta, contunha en aguesta session.

Se s’interromp era installacion iniciau, corregís eth problèma e repetís era comanda damb eth madeish paquet verificat. S’eth contengut a cambiat, torna a extrèir eth paquet en un directòri uet. Consèrva `/var/lib/modulinkr-native.pending`, es claus e es donades. S’eth Gateway ja a ua identitat, er installador non la substituís.

### Daurir er assistent

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era Heltec abans de configurar eth hilat LoRa.

> Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 3. Installar ModuLinkr en ua Raspberry Pi

Era imatge includís eth sistèma operatiu e es servicis deth Gateway. Grava-la en ua microSD des d’un aute ordenador e connecta era ràdio abans d’alugar era Raspberry Pi.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Carta microSD e lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Hilat | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI · Zero 2 W (mini HDMI) |

Eth cablejat e era alimentacion illustradi empleguen era Zero 2 W coma exemple. En un aute modèl, consulta es sòns pòrts e era alimentacion abans de connectar era ràdio. Non supòses que necessite er adaptador OTG o eth pòrt PWR IN dera Zero 2 W.

Entara Raspberry Pi Zero 2 W cau ua microSD, un lector entar ordenador, ua hònt d’alimentacion adequada entara Pi, un adaptador OTG de micro-USB a USB-A femèla e un solet cable de donades USB-A a USB-C. Se tanben cau un adaptador Ethernet USB, un clavièr o d’auti periferics, cau un concentrador OTG damb pro pòrts entà toti en lòc der adaptador simple.

Eth Gateway emplegue ua [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) damb SX1262. Abans de connectar-la, verifica eth modèl, era revision e era banda. Triga ua varianta e ua antena compatibles damb es nòdes e era normativa locau.

Se era Heltec ja a eth firmware de ModuLinkr, era pantalha integrada pòt mostrar era adreça e eth còdi. Se demore en blanc, consulta eth monitor HDMI. Era consòla tanben mòstre era emprenta TLS.

### Descargar era imatge

**ModuLinkr 1.0.0**

- [Imatge · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/modulinkr-gateway.img.xz)
- [Catalòg · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

> **Important**
>
> Verifica era signatura dera lista e era soma SHA-256 de cada fichèr abans d’emplegar-lo. Se bèra comprovacion falle, artura-te.

### Com verificar era integritat dera imatge

Descarga tanben `SHA256SUMS` e `SHA256SUMS.sig` dera madeisha version. Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

Sauva es fichèrs e era clau en un directòri uet. Daurís un terminau Linux en aguest directòri damb OpenSSL 3 o posterior e verifica prumèr era signatura dera lista.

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

Comprova qu’apareishe `OK` ath costat de cada fichèr. S’era signatura non ei valida o manque bèth resultat, non extragues eth paquet ne graves era carta.

### Preparar era microSD

Damb Raspberry Pi Imager installat en Linux, daurís un terminau en directòri des fichèrs verificadi. Entà cargar eth catalòg locau, inicia Imager damb aguesta orde. Se ja as era imatge verificada, tanben pòs daurir Imager des deth menú d’aplicacions e trigar eth fichèr locau.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Important**
>
> Gravar era imatge escafe era microSD seleccionada. Sauva abans es donades de besonh.

1. Inserís era microSD en lector der ordenador. Daurís Raspberry Pi Imager e selecciona eth modèl que vòs utilizar, per exemple Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Modèl de Raspberry Pi · Imager en castelhan | Era Raspberry Pi Zero 2 W ei seleccionada ena lista de quate modèls. -->

2. Triga era imatge locau verificada o **ModuLinkr Gateway** en catalòg verificat. Comprova eth nòm e era capacitat dera microSD.

<!-- screen:installation-imager-os | Imatge deth Gateway · Imager en castelhan | ModuLinkr Gateway ei seleccionat en catalòg imager.json. -->

<!-- screen:installation-imager-storage | Non se detecte cap carta · Imager en castelhan | Era lista ei vuèida e eth boton Siguiente ei desactivat. -->

3. Abans de gravar, premanís ua connexion damb IPv4 d’administracion disponibla e establa, per exemple damb ua resèrva DHCP. Triga Wi-Fi de 2,4 GHz o Ethernet.
   - Se Imager aufrís personalizacion Wi-Fi entà aguesta imatge, introdusís eth nòm deth hilat, era contrasenha e eth país. Se non l’aufrís, aconseguís un catalòg que la permeta o premanís Ethernet abans deth prumèr arranc.
   - Damb era Zero 2 W atudada, entà Ethernet connecta eth cable de hilat a un adaptador compatible e aguest ath concentrador USB OTG que compartirà damb era ràdio. Se auràs besonh d’un clavièr locau, connecta-lo tanben ath concentrador abans deth prumèr arranc.
4. Inícia era gravacion, confirma qu’es donades s’escafaràn e demora era verificacion. Se falle, resol er error abans d’emplegar era carta.
5. Se Imager non l’a expulsada, expulsa era carta de forma segura. Introdusís-la ena Raspberry Pi atudada segontes era orientacion dera ranura.

<!-- figure:02 | Insercion dera microSD ena Raspberry Pi atudada -->

### Connectar era ràdio e alugar era Raspberry Pi

Se era antena ja ei montada, verifica qu’era connexion ei ben encaishada. Se ei solta, centra eth connector deth cable o dera antena sus eth connector dera placa e cauca perpendicularament, sense forçar-lo. Non l’enròsques ena placa. Ua antena de pala pòt emplegar un cable adaptador damb ua ròsca en aute extrèm. Era antena subministrada pòt èster diferenta. Verifica que sigue adequada entara banda.

<!-- figure:03 | Vista ampliada dera Heltec virada entà mostrar era presa LoRa e era connexion dera antena -->

Damb era Zero 2 W atudada, connecta er adaptador o concentrador OTG ath pòrt marcat USB. Connecta era Heltec ar adaptador damb eth cable USB de donades e eth monitor ath pòrt mini HDMI. Dèisha liure PWR IN enquiath darrèr pas.

<!-- figure:04 | Antena LoRa e cable de donades entre era Heltec e er adaptador OTG dera Zero 2 W -->

Entà ua auta Raspberry Pi, consulta es pòrts e era alimentacion d’aqueth modèl. Damb er equip amortat, connecta era antena e dempús era ràdio a un pòrt USB de donades adequat. Premanís era hònt e era pantalla segontes era documentacion deth fabricant abans d’alugar.

1. Connecta ua hònt adequada ath pòrt micro-USB marcat PWR IN dera Raspberry Pi Zero 2 W.
2. Endolha era hònt ara presa de corrent. Era Raspberry Pi arrinque quan recep alimentacion.

<!-- figure:05 | Era Heltec ei connectada ara Raspberry Pi mejançant OTG. Se connecte era hònt a PWR IN e dempús ara presa de corrent. Ua pantalla HDMI ei opcionau se pòs verificar era emprenta TLS per ua auta via independenta e fidabla -->

\* Se era Heltec ja a eth firmware de ModuLinkr, era pantalha integrada pòt mostrar era adreça e eth còdi. Se demore en blanc, consulta eth monitor HDMI. Era consòla tanben mòstre era emprenta TLS.

[Consultar eth còdi ena Raspberry Pi](#chapter-6)

### Daurir er assistent

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era Heltec abans de configurar eth hilat LoRa.

> Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla iniciau der assistent damb seleccion de lengua -->

### S’er assistent non se daurís

Se era Raspberry Pi non arrinque, verifica era alimentacion, qu’era imatge gravada sigue entath modèl de Raspberry Pi, era orientacion dera microSD e era verificacion d’Imager. Se eth navegador non daurís era pagina, verifica eth hilat des dus equips e emplega era IPv4 e eth pòrt indicadi peth Gateway. Se eth navegador avise deth certificat, contrasta era emprenta. Non acceptes ua identitat diferenta.

[Resòlver problèmes d’installacion](#chapter-8)

## 4. Installar ModuLinkr damb Docker Compose

Entà installar eth paquet cau un òste Linux damb ua adreça IPv4 establa, `sudo`, systemd, `python3-venv`, Docker e Docker Compose. A d’auer accès as depòsits de paquets e a PyPI. Entà compartir er òste damb eth Servidor cau Compose 2.24.4 o posterior que supòrte `!override`.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Hilat | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Damb er equip atudat, connecta prumèr era antena e dempús era Heltec a un pòrt USB de donades. Aluga er equip e daurís un terminau privat.

<!-- figure:06 | Cable USB de donades entre era ràdio e er equip qu’execute eth Gateway -->

[Connectar era ràdio ath Gateway](#chapter-5)

Daurís un terminau en directòri de descargues der òste. Verifica era arquitectura e era installacion de Docker.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Descargar e verificar eth paquet

**ModuLinkr 1.0.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

> **Important**
>
> Verifica era signatura dera lista e era soma SHA-256 de cada fichèr abans d’emplegar-lo. Se bèra comprovacion falle, artura-te.

Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

En equip Linux, daurís Bash en un directòri nau damb era clau de confiança. Te cau curl, OpenSSL 3 o posterior e sha256sum. Executa es ordes ena seqüéncia indicada e artura-te se i a bèth error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0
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

Comprova qu’apareishe `OK` ath costat de cada fichèr. S’era signatura non ei valida o manque bèth resultat, non extragues eth paquet ne graves era carta.

### Premanir er equip e es variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Revisa era lista abans dera extraccion. Artura-te se i a ligams, rotes absoludes o components `..`. Verifica que `/opt` sigue un directòri de `root` sense ligams ne permisi d’escritura entath grop o entàs auti usatgèrs. Se `/opt/modulinkr-compose` ja existís, non lo tornes a emplegar ne lo sobrescriues. Artura-te se i a bèra error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

Era comanda `find` non a de mostrar arren. Toti es fichèrs e directòris an d’apertier a `root`, sense ligams ne permisi d’escritura entath grop o entàs auti usatgèrs. Un còp verificat, da accès de lectura as fichèrs d’installacion deth Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Consèrva `server-image` ath costat d’`images.tar`. Abans de cargar es dues imatges, verifica se te cau conservar-ne d’autes damb es madeishes etiquetes locaus. Se premanisses un aute òste sonque entath Servidor, acaba ací dempús de cargar es imatges.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

En òste deth Gateway, entra en directòri de Compose e crea `.env` sonque se non existís encara. Eth fichèr a d’apertier a `root` e auer permisi `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

En terminau der òste Linux executa era consulta següenta. Emplega er ligam estable dera ràdio se existís.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Se eth directòri non existís o non i a cap ligam entara ràdio, executa aguesta dusau consulta en madeish òste Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En totes dues sortides, era prumèra colomna ei era rota e era dusau eth numèro deth grop. Un pòrt sèrie pòt apartiéner a un aute equip. Identifica era ràdio damb certitud e artura era configuracion se non pòs hèr-ac. Era rota tty pòt cambiar en tornar-la a connectar, per açò cau verificar-la.

Emplega `sudoedit .env` entà completar era configuracion. Non sauvès contrasenhes en aguest fichèr. Definís `MODULINKR_RADIO_DEVICE` damb era rota reau dera ràdio e `MODULINKR_RADIO_GROUP` damb eth numèro obtengut.

Hig era linha següenta entà qu’eth Gateway trape eth paquet deth Servidor e ne verifique era signatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escriu ua assignacion per linha. Per exemple, `MODULINKR_WEB_PORT=8443` establís eth pòrt extèrn 8443.

Definís `MODULINKR_SETUP_ORIGIN` coma un unic origen HTTPS damb era IPv4 establa der òste, sense `/setup`. Eth pòrt extèrn predeterminat ei 443. Se n’emplegues un aute, indica-lo tanben en `MODULINKR_WEB_PORT` e hig-lo ar origen. Eth servici web emplegue eth 8443 laguens deth contenidor. Resèrva era IPv4 en hilat.

Conserva es volums `gateway-data`, `gateway-web` e `gateway-connections`, que sauven donades, estat web e connexions. Non les escafes entà reiniciar. Er assistent installe dempús eth Servidor en sòn pròpri projècte. Se eth Gateway e eth Servidor empleguen Docker en madeish òste, indica era madeisha IPv4 entath Servidor en assistent. Sonque se emplegues un nòm addicionau entad aguest òste, declara-lo en `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrincar e verificar

Sauva `.env` e valida era configuracion en madeish directòri. Se falhe era prumèra comanda, corregís era error abans d’iniciar es servicis.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Damb es servicis en marcha, activa es actualizacions deth Gateway en òste. Er installador hig `compose.updates.yml` e reinície eth contenidor deth Gateway. Verifica qu’eth servici d’actualizacions sigue actiu.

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

S’er estat deth servici non ei `active`, corregís eth problèma abans de contunhar. Includís `-f compose.updates.yml` en totes es comandes posteriores de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Verifica que `communications` ei en execucion. Er estat corrècte deth servici web non demòstre era comunicacion per ràdio. Se `communications` non arrinque o manque era ràdio, revisa eth cable, eth camin deth dispositiu e eth grop abans de repetir.

En madeish terminau e directòri, damb era madeisha configuracion, consulta era URL, era emprenta e eth còdi. Non compartisques era sortida.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

Era sortida mòstre `URL` acabada en `/setup`, `TLS SHA-256` e `CODE`. Compara era emprenta deth certificat presentat ath navegador damb `TLS SHA-256` abans d’introdusir eth còdi. Eth còdi ei valid pendent 15 minutes. Se eth còdi a caducat o s’a invalidat sense ua session activa, torna a executar era comanda entà obtier-ne un de vigent.

En exemple de Vega Clara, er ordenador Linux execute eth Gateway e era ràdio i demore connectada. Eth resultat demorat ei er assistent accessible ena URL mostrada. Se non se daurís, revisa er estat de Compose, eth dispositiu USB e eth hilat abans de tornar a sajar. Un còp desblocat eth Gateway, er assistent verificarà era Heltec a trauès deth pòrt USB assignat ath contenidor.

### Daurir er assistent

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era Heltec abans de configurar eth hilat LoRa.

> Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 5. Connectar era ràdio ath Gateway

Damb er equip e era ràdio sense alimentacion, revisa era antena LoRa dera [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). Ena revision indicada, eth petit connector IPEX/U.FL de LoRa ei cap ar extrèm opausat ar USB-C. Verifica es marques dera placa. Eth ressort metallic dera placa ei era antena de Wi-Fi e Bluetooth, non eth connector LoRa.

Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena Heltec V3 e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua Heltec HF e CN470 ua Heltec LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Se era antena ja ei montada, verifica qu’era connexion ei ben encaishada. Se ei solta, centra eth connector deth cable o dera antena sus eth connector dera placa e cauca perpendicularament, sense forçar-lo. Non l’enròsques ena placa. Ua antena de pala pòt emplegar un cable adaptador damb ua ròsca en aute extrèm. Era antena subministrada pòt èster diferenta. Verifica que sigue adequada entara banda.

<!-- figure:03 | Vista ampliada dera Heltec virada entà mostrar era presa LoRa e era connexion dera antena -->

Damb Linux natiu, connecta era ràdio ath PC. Damb Docker Compose, connecta-la ar òste.

Enes dus casi emplega un solet cable de donades. Er extrèm dera Heltec ei USB-C. Eth der òste pòt èster USB-A o USB-C segontes eth pòrt, e eth cable serà USB-A a USB-C o USB-C a USB-C.

<!-- figure:06 | Cable USB de donades entre era ràdio e er equip qu’execute eth Gateway -->

Damb era Zero 2 W atudada, connecta er adaptador o concentrador OTG ath pòrt marcat USB. Connecta era Heltec ar adaptador damb eth cable USB de donades e eth monitor ath pòrt mini HDMI. Dèisha liure PWR IN enquiath darrèr pas.

<!-- figure:04 | Antena LoRa e cable de donades entre era Heltec e er adaptador OTG dera Zero 2 W -->

Entà ua auta Raspberry Pi, consulta es pòrts e era alimentacion d’aqueth modèl. Damb er equip amortat, connecta era antena e dempús era ràdio a un pòrt USB de donades adequat. Premanís era hònt e era pantalla segontes era documentacion deth fabricant abans d’alugar.

[Installar ModuLinkr en ua Raspberry Pi](#chapter-3) · [Installar ModuLinkr en Linux](#chapter-2) · [Installar ModuLinkr damb Docker Compose](#chapter-4)

## 6. Consultar eth còdi ena Raspberry Pi

Se era Heltec ja a eth firmware de ModuLinkr, era pantalha integrada pòt mostrar era adreça e eth còdi. Se demore en blanc, consulta eth monitor HDMI. Era consòla tanben mòstre era emprenta TLS.

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era Heltec abans de configurar eth hilat LoRa.

### Consultar eth còdi

Ena Raspberry Pi, se eth còdi a caducat o s’a invalidat e non i a ua session de configuracion activa, as de besonh accès administratiu ara Pi entà renovar-lo. Emplega un terminau damb `sudo`, mejançant ua session remòta ja disponibla o ua pantalla HDMI e un clavièr locau en un pòrt adequat. Ena Zero 2 W, emplega eth concentrador OTG qu’era ràdio tanben utilize. Executa aguesta comanda. Eth resultat deth servici apareish ena consòla HDMI, non ena session remòta. Era OLED pòt tornar a mostrar eth còdi se era ràdio ei connectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Verificar eth certificat deth Gateway](#chapter-7)

## 7. Verificar eth certificat deth Gateway

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era Heltec abans de configurar eth hilat LoRa.

Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

Eth valor `TLS SHA-256` pòt correspóner a ua autoritat certificadora. En aguest cas, verifica tanben qu’eth certificat deth Gateway forme ua cadena valida enquia aguesta autoritat e cubrisque era adreça d’accès.

> Se non pòs verificar çò d’abans, non as ua referéncia fidabla o era emprenta non coincidís, artura eth procès. Se coincidissen, contunha enquia seleccionar era lengua.

<!-- screen:installation-open-setup | Pantalla iniciau der assistent damb seleccion de lengua -->

[Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 8. Resòlver problèmes d’installacion

### S’er assistent non se daurís

Se era Raspberry Pi non arrinque, verifica era alimentacion, qu’era imatge gravada sigue entath modèl de Raspberry Pi, era orientacion dera microSD e era verificacion d’Imager. Se eth navegador non daurís era pagina, verifica eth hilat des dus equips e emplega era IPv4 e eth pòrt indicadi peth Gateway. Se eth navegador avise deth certificat, contrasta era emprenta. Non acceptes ua identitat diferenta.

[Verificar eth certificat deth Gateway](#chapter-7) · [Consultar eth còdi ena Raspberry Pi](#chapter-6)

### Era ràdio non apareish o un servici non s’inície

Se era ràdio non apareish, revisa era antena e eth cable USB de donades. Ena Raspberry Pi verifica que era ràdio ei connectada ath pòrt USB de donades e, se utilizes un adaptador o concentrador OTG, revisa era sua connexion. Se emplegues Docker Compose, verifica tanben era assignacion deth dispositiu, eth grop e eth servici de comunicacions. Se un servici non arrinque, consulta er estat de Compose e corregís eth requisit indicat. Non escafes volums entà resòlver er arranc.

[Connectar era ràdio ath Gateway](#chapter-5) · [Installar ModuLinkr damb Docker Compose](#chapter-4)
