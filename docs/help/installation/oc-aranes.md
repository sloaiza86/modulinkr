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

<!-- figure:01 | Ràdio LoRa, antena e un cable USB de donades. Opcion A damb Raspberry Pi, microSD, lector, adaptador OTG e hònt d’alimentacion. Opcion B damb er òste Docker -->

Eth fichèr `nodes.tar.gz` conten eth firmware des nòdes. Non te cau descargar `lora-radio.bin` per separat. Er assistent emplegue era imatge de firmware dera ràdio LoRa includida en Gateway.

Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena ràdio LoRa e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua ràdio LoRa HF e CN470 ua ràdio LoRa LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Era confirmacion sonque indique qu’era ràdio a acceptat es paramètres: non identifique era antena ne demòstre qu’era varianta fisica sigue corrècta. Ua pèrta d’enlaç en servici non demòstre per era soleta ua incompatibilitat.

## 2. Installar ModuLinkr en Linux

Entà installar un Gateway nau en Debian o Ubuntu, emplega er installador dera darrèra version disponibla entà Linux. S’eth Gateway ja ei en servici, consulta es nòtes dera version e actualiza-lo des deth visor.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Hilat | Ethernet · IPv4 · TCP 443 |
| Aisines | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Cau Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior deth sistèma, systemd e permisi d’administracion. Resèrva ua adreça IPv4 establa. Verifica qu’eth pòrt TCP 443 sigue liure e que pogues accedir as depòsits dera distribucion e a PyPI. Connecta eth PC per Ethernet abans de començar. Er installador hig NetworkManager. Entà recuperar era connexion per Wi-Fi cau un adaptador qu’admete eth mòde de punt d’accès.

Damb er equip atudat, connecta prumèr era antena e dempús era ràdio LoRa a un pòrt USB de donades. Aluga er equip e daurís un terminau privat.

<!-- figure:06 | Cable USB de donades entre era ràdio e er equip qu’execute eth Gateway -->

[Connectar era ràdio ath Gateway](#chapter-5)

### Descargar, verificar e installar eth Gateway

> Descarga `install.sh` sonque per HTTPS deth depaus oficiau de ModuLinkr en GitHub. Conten era clau publica entà verificar era signatura deth fichèr de somes de verificacion.

Te cau ua connexion a Internet. En terminau, plaça-te en un repertòri uet e pega es dues linhes amassa. Era dusau orde sonque s’execute s’era descarga acabe corrèctament.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

Er installador detecte era distribucion e era arquitectura. Abans de demanar permisi d’administracion, verifique era signatura e compare era emprenta SHA-256 deth paquet damb era dera madeisha version. Se bèra verificacion falle, artura-te. Se totes dues son corrèctes, APT installe eth paquet e es dependéncies.

### Installacion manuau auançada

Triga aguesta alternativa sonque se te cau era version indicada. Emplega un solet procediment.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Verifica era signatura dera lista e era soma SHA-256 de cada fichèr abans d’emplegar-lo. Se bèra comprovacion falle, artura-te.

Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

En equip Linux, daurís Bash en repertòri a on as sauvat era clau de confiança. Te cau curl, OpenSSL 3 o ua version posteriora, sha256sum e sudo. Es comandes detecten era arquitectura e descarguen eth paquet corresponent, era lista de sommes de verificacion e era signatura. Sonque se demane autorizacion entà installar eth paquet damb APT dempús de verificar era signatura e era soma deth paquet.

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

Verifica que se mòstre `OK` ath cant deth nòm deth paquet. Se era verificacion falle, artura-te e revisa era clau e era origina dera descarga.

### Verificar eth resultat e repréner era installacion

Se apareishen diuèrsi pòrts, introdusís eth camin deth pòrt dera ràdio LoRa. Se non se detecte era placa, verifica era antena e eth cable USB de donades.

Quan s’inícien es servicis, consulta `URL` · `TLS SHA-256` · `CODE` en terminau. Se eth còdi a caducat e non as cap de session de configuracion activa, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminau privat sense redirigir era gessuda.

Se APT ja a installat eth paquet e era configuracion s’a interromput, resòlv eth problèma e executa `sudo /usr/lib/modulinkr-gateway/install.sh` en madeish equip. Sauva es donades, es claus e es fichèrs dera installacion. Entàs actualizacions posteriores, utiliza eth visor.

### Daurir er assistent

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era ràdio LoRa abans de configurar eth hilat LoRa.

> Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 3. Installar ModuLinkr en ua Raspberry Pi

Era imatge includís eth sistèma operatiu e es servicis deth Gateway. Grava-la en ua microSD des d’un aute ordenador e connecta era ràdio abans d’alugar era Raspberry Pi.

Eth Gateway a de besonh era ràdio LoRa entà comunicar-se damb es nòdes d’aguest hilat. Pòs consultar eth còdi de configuracion ena pantalha dera ràdio o en un monitor connectat ara Raspberry Pi per HDMI.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Carta microSD e lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Hilat | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. Pòs prescindir deth monitor se configures eth compde de Raspberry Pi OS en Imager e pòs verificar era emprenta TLS per ua auta via fidabla. Era Zero 2 W a un pòrt mini HDMI. |

Eth cablejat e era alimentacion illustradi empleguen era Zero 2 W coma exemple. En un aute modèl, consulta es sòns pòrts e era alimentacion abans de connectar era ràdio. Non supòses que necessite er adaptador OTG o eth pòrt PWR IN dera Zero 2 W.

Entara Raspberry Pi Zero 2 W cau ua microSD, un lector entar ordenador, ua hònt d’alimentacion adequada entara Pi, un adaptador OTG de micro-USB a USB-A femèla e un solet cable de donades USB-A a USB-C. Se tanben cau un adaptador Ethernet USB, un clavièr o d’auti periferics, cau un concentrador OTG damb pro pòrts entà toti en lòc der adaptador simple.

Eth Gateway emplegue ua [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) damb SX1262. Abans de connectar-la, verifica eth modèl, era revision e era banda. Triga ua varianta e ua antena compatibles damb es nòdes e era normativa locau.

Abans de començar, verifica que pòs consultar es assignacions DHCP der encaminador o demana ar administrador deth hilat era adreça IPv4 dera Raspberry Pi. Se non as ua referéncia independenta entà verificar eth certificat deth Gateway, premanís un monitor HDMI.

### Descargar era imatge

**ModuLinkr 1.2.0**

- [Imatge · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catalòg · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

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
   - Se vòs installar ModuLinkr sense monitor, emplega Raspberry Pi Imager entà configurar eth nòm d’usuari e era contrasenha de Raspberry Pi OS. Se non ac pòs hèr, connècta un monitor e un clavièr entà crear eth compde pendent eth prumèr arranc. Dempús crearàs eth compde de ModuLinkr damb er assistent deth Gateway.
   - Se Imager aufrís personalizacion Wi-Fi entà aguesta imatge, introdusís eth nòm deth hilat, era contrasenha e eth país. Se non l’aufrís, aconseguís un catalòg que la permeta o premanís Ethernet abans deth prumèr arranc.
   - Damb era Zero 2 W atudada, entà Ethernet connecta eth cable de hilat a un adaptador compatible e aguest ath concentrador USB OTG que compartirà damb era ràdio. Se auràs besonh d’un clavièr locau, connecta-lo tanben ath concentrador abans deth prumèr arranc.
4. Inícia era gravacion, confirma qu’es donades s’escafaràn e demora era verificacion. Se falle, resol er error abans d’emplegar era carta.
5. Se Imager non l’a expulsada, expulsa era carta de forma segura. Introdusís-la ena Raspberry Pi atudada segontes era orientacion dera ranura.

<!-- figure:02 | Insercion dera microSD ena Raspberry Pi atudada -->

### Connectar era ràdio e alugar era Raspberry Pi

Se era antena ja ei montada, verifica qu’era connexion ei ben encaishada. Se ei solta, centra eth connector deth cable o dera antena sus eth connector dera placa e cauca perpendicularament, sense forçar-lo. Non l’enròsques ena placa. Ua antena de pala pòt emplegar un cable adaptador damb ua ròsca en aute extrèm. Era antena subministrada pòt èster diferenta. Verifica que sigue adequada entara banda.

<!-- figure:03 | Vista ampliada dera ràdio LoRa virada entà mostrar era presa LoRa e era connexion dera antena -->

Damb era Zero 2 W atudada, connecta er adaptador o concentrador OTG ath pòrt marcat USB. Connecta era ràdio LoRa ar adaptador damb eth cable USB de donades. Se emplegues un monitor, connècta-lo ath pòrt mini HDMI. Dèisha liure PWR IN enquiath darrèr pas.

<!-- figure:04 | Antena LoRa e cable de donades entre era ràdio LoRa e er adaptador OTG dera Zero 2 W -->

Entà ua auta Raspberry Pi, consulta es pòrts e era alimentacion d’aqueth modèl. Damb er equip amortat, connecta era antena e dempús era ràdio a un pòrt USB de donades adequat.

1. Connecta ua hònt adequada ath pòrt micro-USB marcat PWR IN dera Raspberry Pi Zero 2 W.
2. Endolha era hònt ara presa de corrent. Era Raspberry Pi arrinque quan recep alimentacion.

<!-- figure:05 | Era ràdio LoRa ei connectada ara Raspberry Pi mejançant OTG. Se connecte era hònt a PWR IN e dempús ara presa de corrent -->

\* Era consòla HDMI mòstre era emprenta TLS. Quan eth firmware ei prèst, era pantalha dera ràdio LoRa mòstre era adreça IP e eth còdi.

### Daurir er assistent

Cèrca era Raspberry Pi ena lista de clients DHCP der encaminador. Verifica qu’era adreça IPv4 coincidís damb era dera resèrva o damb era que t’a indicat er administrador deth hilat. Des d’un equip deth madeish hilat, daurís aguesta adreça per HTTPS damb eth camin `/setup`.

> Era adreça IP permet localizar eth Gateway. Abans d’autorizar era gravacion deth firmware o d’introdusir eth còdi, compara era emprenta TLS damb era dera consòla HDMI o damb ua auta referéncia independenta e fidabla deth madeish Gateway. Se non la pòs verificar o non coincidís, artura-te.

[Consultar eth còdi ena Raspberry Pi](#chapter-6)

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla iniciau der assistent damb seleccion de lengua -->

### S’er assistent non se daurís

Se era Raspberry Pi non arrinque, verifica era alimentacion, qu’era imatge gravada sigue entath modèl de Raspberry Pi, era orientacion dera microSD e era verificacion d’Imager.

Se non as configurat eth compde de Raspberry Pi OS en Imager, connècta un monitor e un clavièr ara Pi. Se eth sistèma te demane de crear eth compde, hè-ac entà que s’inície eth Gateway.

Se eth navegador non daurís era pagina, verifica eth hilat des dus equips e emplega era IPv4 e eth pòrt indicadi peth Gateway. Se eth navegador avise deth certificat, contrasta era emprenta. Non acceptes ua identitat diferenta.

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

Damb er equip atudat, connecta prumèr era antena e dempús era ràdio LoRa a un pòrt USB de donades. Aluga er equip e daurís un terminau privat.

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

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Verifica era signatura dera lista e era soma SHA-256 de cada fichèr abans d’emplegar-lo. Se bèra comprovacion falle, artura-te.

Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

En equip Linux, daurís Bash en un directòri nau damb era clau de confiança. Te cau curl, OpenSSL 3 o posterior e sha256sum. Executa es ordes ena seqüéncia indicada e artura-te se i a bèth error.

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

En exemple de Vega Clara, er ordenador Linux execute eth Gateway e era ràdio i demore connectada. Eth resultat demorat ei er assistent accessible ena URL mostrada. Se non se daurís, revisa er estat de Compose, eth dispositiu USB e eth hilat abans de tornar a sajar. Un còp desblocat eth Gateway, er assistent verificarà era ràdio LoRa a trauès deth pòrt USB assignat ath contenidor.

### Daurir er assistent

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era ràdio LoRa abans de configurar eth hilat LoRa.

> Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

[Verificar eth certificat deth Gateway](#chapter-7) · [Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 5. Connectar era ràdio ath Gateway

Damb er equip e era ràdio sense alimentacion, revisa era antena LoRa dera [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). Ena revision indicada, eth petit connector IPEX/U.FL de LoRa ei cap ar extrèm opausat ar USB-C. Verifica es marques dera placa. Eth ressort metallic dera placa ei era antena de Wi-Fi e Bluetooth, non eth connector LoRa.

Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena ràdio LoRa e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua ràdio LoRa HF e CN470 ua ràdio LoRa LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Se era antena ja ei montada, verifica qu’era connexion ei ben encaishada. Se ei solta, centra eth connector deth cable o dera antena sus eth connector dera placa e cauca perpendicularament, sense forçar-lo. Non l’enròsques ena placa. Ua antena de pala pòt emplegar un cable adaptador damb ua ròsca en aute extrèm. Era antena subministrada pòt èster diferenta. Verifica que sigue adequada entara banda.

<!-- figure:03 | Vista ampliada dera ràdio LoRa virada entà mostrar era presa LoRa e era connexion dera antena -->

Damb Linux natiu, connecta era ràdio ath PC. Damb Docker Compose, connecta-la ar òste.

Enes dus casi emplega un solet cable de donades. Er extrèm dera ràdio LoRa ei USB-C. Eth der òste pòt èster USB-A o USB-C segontes eth pòrt, e eth cable serà USB-A a USB-C o USB-C a USB-C.

<!-- figure:06 | Cable USB de donades entre era ràdio e er equip qu’execute eth Gateway -->

Damb era Zero 2 W atudada, connecta er adaptador o concentrador OTG ath pòrt marcat USB. Connecta era ràdio LoRa ar adaptador damb eth cable USB de donades. Se emplegues un monitor, connècta-lo ath pòrt mini HDMI. Dèisha liure PWR IN enquiath darrèr pas.

<!-- figure:04 | Antena LoRa e cable de donades entre era ràdio LoRa e er adaptador OTG dera Zero 2 W -->

Entà ua auta Raspberry Pi, consulta es pòrts e era alimentacion d’aqueth modèl. Damb er equip amortat, connecta era antena e dempús era ràdio a un pòrt USB de donades adequat. Premanís era hònt e era pantalla segontes era documentacion deth fabricant abans d’alugar.

[Installar ModuLinkr en ua Raspberry Pi](#chapter-3) · [Installar ModuLinkr en Linux](#chapter-2) · [Installar ModuLinkr damb Docker Compose](#chapter-4)

## 6. Consultar eth còdi ena Raspberry Pi

Ena pantalha dera ràdio LoRa pòs consultar era adreça IP e eth còdi de configuracion. Tanben les pòs liéger ena consòla HDMI dera Raspberry Pi, que mòstre ath delà era emprenta TLS. Enes dus casi te cau era ràdio entara comunicacion LoRa.

Cèrca era Raspberry Pi ena lista de clients DHCP der encaminador. Verifica qu’era adreça IPv4 coincidís damb era dera resèrva o damb era que t’a indicat er administrador deth hilat. Des d’un equip deth madeish hilat, daurís aguesta adreça per HTTPS damb eth camin `/setup`.

> Era adreça IP permet localizar eth Gateway. Abans d’autorizar era gravacion deth firmware o d’introdusir eth còdi, compara era emprenta TLS damb era dera consòla HDMI o damb ua auta referéncia independenta e fidabla deth madeish Gateway. Se non la pòs verificar o non coincidís, artura-te.

### Raspberry Pi · Se era ràdio LoRa non mòstre eth còdi

Se ja ves eth còdi, conserva eth firmware installat. Se era ràdio ei naua o era pantalha ei en blanc, sonque la pòs premanir abans d’introdusir eth còdi ena configuracion iniciau damb era imatge de Raspberry Pi.

> Era installacion deth firmware substituís eth contengut dera placa. Se non pòs identificar eth modèl e eth pòrt, artura-te.

<!-- screen:setup-first-radio | Confirmacion deth modèl e dera substitucion deth firmware abans de desbloquejar eth Gateway | Confirmi qu’ei ua Heltec WiFi LoRa 32 V3 e autorizi era substitucion deth firmware · Confirmar e contunhar -->

1. Ena pantalha deth còdi, cauca **Premanir era ràdio LoRa**. Verifica qu’era placa pòrte era referéncia **Heltec WiFi LoRa 32 V3**.
2. Mèrca **Confirmi qu’ei ua Heltec WiFi LoRa 32 V3 e autorizi era substitucion deth firmware** e cauca **Confirmar e contunhar**. Dèisha era antena connectada.
3. Demora qu’er assistent t’ac indique. A compdar d’aqueth moment as 90 segons en totau entà desconnectar era ràdio dera Raspberry Pi e tornar a connectar era madeisha placa ath madeish pòrt USB.
4. Demora qu’eth Gateway verifique eth pòrt e era compatibilitat. Mantien connectadi eth cable USB e era alimentacion mentre s’installe eth firmware includit. Quan era ràdio se torne a iniciar, lieg eth còdi en vigor ena pantalha.

Se i a diuèrsi dispositius possibles, era placa a cambiat o non s’a completat era confirmacion, verifica era connexion abans de tornar-ac a sajar. Tanben pòs consultar eth còdi per HDMI.

### Introdusir eth còdi

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Escriu eth còdi en **Còdi de configuracion** e cauca **Desblocar eth Gateway**.

Dempús de verificar eth còdi, eth Gateway seguís eth procediment abituau de preparacion dera ràdio LoRa en Raspberry Pi, Linux e Docker Compose.

### Renovar eth còdi

Ena Raspberry Pi, se eth còdi a caducat o s’a invalidat e non i a ua session de configuracion activa, as de besonh accès administratiu ara Pi entà renovar-lo. Emplega un terminau damb `sudo`, mejançant ua session remòta ja disponibla o ua pantalla HDMI e un clavièr locau en un pòrt adequat. Ena Zero 2 W, emplega eth concentrador OTG qu’era ràdio tanben utilize. Executa aguesta comanda. Eth resultat deth servici apareish ena consòla HDMI, non ena session remòta. Era OLED pòt tornar a mostrar eth còdi se era ràdio ei connectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Verificar eth certificat deth Gateway](#chapter-7)

## 7. Verificar eth certificat deth Gateway

Eth còdi de ueit chifres caduque ath cap de 15 minuts. Daurís era URL qu’acabe en `/setup`. Un còp verificat eth certificat e desbloquejat eth Gateway, prepara era ràdio LoRa abans de configurar eth hilat LoRa.

Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

Eth valor `TLS SHA-256` pòt correspóner a ua autoritat certificadora. En aguest cas, verifica tanben qu’eth certificat deth Gateway forme ua cadena valida enquia aguesta autoritat e cubrisque era adreça d’accès.

> Se non pòs verificar çò d’abans, non as ua referéncia fidabla o era emprenta non coincidís, artura eth procès. Se coincidissen, contunha enquia seleccionar era lengua.

<!-- screen:installation-open-setup | Pantalla iniciau der assistent damb seleccion de lengua -->

[Iniciar ua installacion naua](../setup/oc-aranes.md#chapter-1) · [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

## 8. Resòlver problèmes d’installacion

### S’er assistent non se daurís

Se era Raspberry Pi non arrinque, verifica era alimentacion, qu’era imatge gravada sigue entath modèl de Raspberry Pi, era orientacion dera microSD e era verificacion d’Imager.

Se non as configurat eth compde de Raspberry Pi OS en Imager, connècta un monitor e un clavièr ara Pi. Se eth sistèma te demane de crear eth compde, hè-ac entà que s’inície eth Gateway.

Se eth navegador non daurís era pagina, verifica eth hilat des dus equips e emplega era IPv4 e eth pòrt indicadi peth Gateway. Se eth navegador avise deth certificat, contrasta era emprenta. Non acceptes ua identitat diferenta.

[Verificar eth certificat deth Gateway](#chapter-7) · [Consultar eth còdi ena Raspberry Pi](#chapter-6)

### Era ràdio non apareish o un servici non s’inície

Se era ràdio non apareish, revisa era antena e eth cable USB de donades. Ena Raspberry Pi verifica que era ràdio ei connectada ath pòrt USB de donades e, se utilizes un adaptador o concentrador OTG, revisa era sua connexion. Se emplegues Docker Compose, verifica tanben era assignacion deth dispositiu, eth grop e eth servici de comunicacions. Se un servici non arrinque, consulta er estat de Compose e corregís eth requisit indicat. Non escafes volums entà resòlver er arranc.

[Connectar era ràdio ath Gateway](#chapter-5) · [Installar ModuLinkr damb Docker Compose](#chapter-4)
