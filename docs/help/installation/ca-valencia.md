# Instal·lació del Gateway ModuLinkr

Prepara el Gateway en una Raspberry Pi, en un PC amb Linux o amb Docker Compose i obri l’assistent de posada en marxa.

## 1. Triar el mètode d’instal·lació

El Gateway rep les trames LoRa dels nodes i envia les lectures al Servidor. Tria l’equip on s’executarà el Gateway. Durant la posada en marxa podràs instal·lar el Servidor o vincular-ne un d’existent.

| Equip | Mètode |
| --- | --- |
| Raspberry Pi dedicada amb una microSD que pugues esborrar | [Instal·lar ModuLinkr en una Raspberry Pi](#chapter-3) |
| PC amb Debian o Ubuntu i servicis gestionats per systemd | [Instal·lar ModuLinkr en Linux](#chapter-2) |
| Amfitrió Linux amb Docker, Compose i accés al port USB de la ràdio | [Instal·lar ModuLinkr amb Docker Compose](#chapter-4) |

La ràdio roman connectada al Gateway. El navegador pot funcionar en un altre ordinador de la mateixa xarxa.

El Gateway utilitza una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) amb un SX1262. Abans de connectar-la, comprova el model, la revisió i la banda. Tria una variant i una antena compatibles amb els nodes i la normativa local.

<!-- figure:01 | Ràdio LoRa, antena i un cable USB de dades. Opció A amb Raspberry Pi, microSD, lector, adaptador OTG i font d’alimentació. Opció B amb l’amfitrió Docker -->

El fitxer `nodes.tar.gz` conté el firmware dels nodes. No cal que descarregues `lora-radio.bin` per separat. L’assistent utilitza la imatge de firmware de la ràdio LoRa inclosa en el Gateway.

Abans de seleccionar, donar d’alta o recuperar un equip, llig la referència impresa en la ràdio LoRa i en la base LoRa del node. Comprova en l’etiqueta o la fitxa del fabricant que cada ràdio i la seua antena admeten la banda triada.

EU868 requerix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincidix, detín el procés fins a identificar l’equip i l’antena.

La confirmació només indica que la ràdio ha acceptat els paràmetres: no identifica l’antena ni demostra que la variant física siga correcta. Una pèrdua d’enllaç en servici no demostra per si sola una incompatibilitat.

## 2. Instal·lar ModuLinkr en Linux

Per a instal·lar un Gateway nou en Debian o Ubuntu, utilitza l’instal·lador de l’última versió disponible per a Linux. Si el Gateway ja està en servici, consulta les notes de la versió i actualitza’l des del visor.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Xarxa | Ethernet · IPv4 · TCP 443 |
| Eines | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Necessites Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior del sistema, systemd i permisos d’administració. Reserva una adreça IPv4 estable, comprova que el port TCP 443 estiga lliure i que tingues accés als repositoris de la distribució i a PyPI. Connecta el PC per Ethernet abans de començar. L’instal·lador afig el NetworkManager. Per a recuperar la connexió per Wi-Fi cal un adaptador que admeta el mode de punt d’accés.

Amb l’equip apagat, connecta primer l’antena i després la ràdio LoRa a un port USB de dades. Encén l’equip i obri un terminal privat.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

[Connectar la ràdio al Gateway](#chapter-5)

### Descarregar, verificar i instal·lar el Gateway

> Descarrega `install.sh` només per HTTPS des del repositori oficial de ModuLinkr en GitHub. Conté la clau pública per a verificar la firma del fitxer de sumes de verificació.

Necessites connexió a Internet. En el terminal, situa’t en un directori buit i apega les dos línies alhora. La segona orde només s’executa si la descàrrega acaba correctament.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

L’instal·lador detecta la distribució i l’arquitectura. Abans de demanar permisos d’administració, verifica la firma i compara l’empremta SHA-256 del paquet amb la de la mateixa versió. Si falla alguna comprovació, para. Si les dos són correctes, APT instal·la el paquet i les dependències.

### Instal·lació manual avançada

Tria esta alternativa només si necessites la versió indicada. Utilitza un únic procediment.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Abans d’usar els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla alguna comprovació, para.

Tin a mà la clau pública Ed25519 del catàleg, `update-catalog.pub`, obtinguda per un canal de confiança independent de la descàrrega. La clau `firmware-release.pem` és per als nodes i no servix per a verificar esta llista.

En l’equip Linux, obri el Bash en la carpeta on has guardat la clau de confiança. Necessites curl, OpenSSL 3 o posterior, sha256sum i sudo. Les ordes detecten l’arquitectura i descarreguen el paquet corresponent, la llista de sumes de verificació i la firma. Només se’t demana autorització per a instal·lar el paquet amb l’APT després de comprovar la firma i la suma del paquet.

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

Comprova que aparega `OK` al costat del nom del paquet. Si la verificació falla, para i revisa la clau i l’origen de la descàrrega.

### Comprovar el resultat i reprendre la instal·lació

Si apareixen diversos ports, introduïx la ruta del port de la ràdio LoRa. Si no es detecta la placa, comprova l’antena i el cable USB de dades.

Quan s’inicien els servicis, consulta `URL` · `TLS SHA-256` · `CODE` en el terminal. Si el codi caduca i no tens cap sessió de configuració activa, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminal privat sense redirigir l’eixida.

Si l’APT ja ha instal·lat el paquet i la configuració s’ha interromput, resol el problema i executa `sudo /usr/lib/modulinkr-gateway/install.sh` en el mateix equip. Conserva les dades, les claus i els fitxers de la instal·lació. Per a les actualitzacions posteriors, utilitza el visor.

### Obrir l’assistent

El codi de huit dígits caduca als 15 minuts. Obri l’URL que acaba en `/setup`. Una vegada verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

> Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seua autoritat de confiança, segons corresponga, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca-valencia.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca-valencia.md#chapter-2)

## 3. Instal·lar ModuLinkr en una Raspberry Pi

La imatge inclou el sistema operatiu i els servicis del Gateway. Grava-la en una microSD des d’un altre ordinador i connecta la ràdio abans d’encendre la Raspberry Pi.

El Gateway necessita la ràdio LoRa per a comunicar-se amb els nodes d’esta xarxa. Pots consultar el codi de configuració en la pantalla de la ràdio o en un monitor connectat a la Raspberry Pi per HDMI.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Targeta microSD i lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Xarxa | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. Pots prescindir del monitor si configures el compte de Raspberry Pi OS en Imager i pots comprovar l’empremta TLS per una altra via fiable. La Zero 2 W té un port mini HDMI. |

El cablejat i l’alimentació il·lustrats usen la Zero 2 W com a exemple. En un altre model, consulta’n els ports i la font abans de connectar la ràdio. No pressuposes que necessita l’adaptador OTG o el port PWR IN de la Zero 2 W.

Per a Raspberry Pi Zero 2 W cal una microSD, un lector per a l’ordinador, una font d’alimentació adequada per a la Pi, un adaptador OTG de micro-USB a USB-A femella i un únic cable de dades USB-A a USB-C. Si també necessites un adaptador Ethernet USB, un teclat o altres perifèrics, cal un concentrador OTG amb prou ports per a tots en lloc de l’adaptador simple.

El Gateway utilitza una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) amb un SX1262. Abans de connectar-la, comprova el model, la revisió i la banda. Tria una variant i una antena compatibles amb els nodes i la normativa local.

Abans de començar, comprova que pots consultar les assignacions DHCP de l’encaminador o demana a l’administrador de la xarxa l’adreça IPv4 de la Raspberry Pi. Si no tens una referència independent per a verificar el certificat del Gateway, prepara un monitor HDMI.

### Baixar la imatge

**ModuLinkr 1.2.0**

- [Imatge · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catàleg · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Abans d’usar els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla alguna comprovació, para.

### Com comprovar la integritat de la imatge

Descarrega també `SHA256SUMS` i `SHA256SUMS.sig` de la mateixa versió. Tin a mà la clau pública Ed25519 del catàleg, `update-catalog.pub`, obtinguda per un canal de confiança independent de la descàrrega. La clau `firmware-release.pem` és per als nodes i no servix per a verificar esta llista.

Guarda els fitxers i la clau en un directori buit. Obri un terminal Linux en eixe directori amb OpenSSL 3 o posterior i verifica primer la signatura de la llista.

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

Comprova que aparega `OK` al costat de cada fitxer. Si la signatura no és vàlida o falta algun resultat, no extragues el paquet ni graves la targeta.

### Preparar la microSD

Amb Raspberry Pi Imager instal·lat en Linux, obri un terminal en el directori dels fitxers verificats. Per a carregar el catàleg local, inicia Imager amb esta orde. Si ja tens la imatge verificada, també pots obrir Imager des del menú d’aplicacions i triar el fitxer local.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Important**
>
> Gravar la imatge esborra la microSD seleccionada. Guarda abans les dades necessàries.

1. Inserix la microSD en el lector de l’ordinador. Obri Raspberry Pi Imager i selecciona el model que usaràs, per exemple Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Model de Raspberry Pi · Imager en català | La Raspberry Pi Zero 2 W està seleccionada en la llista de quatre models. -->

2. Tria la imatge local verificada o **ModuLinkr Gateway** en el catàleg verificat. Comprova el nom i la capacitat de la microSD.

<!-- screen:installation-imager-os | Imatge del Gateway · Imager en català | ModuLinkr Gateway està seleccionat en el catàleg imager.json. -->

<!-- screen:installation-imager-storage | No es detecta cap targeta · Imager en català | La llista està buida i el botó Següent està desactivat. -->

3. Abans de gravar, prepara una connexió amb IPv4 d’administració disponible i estable, per exemple amb una reserva DHCP. Tria Wi-Fi de 2,4 GHz o Ethernet.
   - Si vols instal·lar ModuLinkr sense monitor, utilitza Raspberry Pi Imager per a definir el nom d’usuari i la contrasenya de Raspberry Pi OS. Si no pots fer-ho, connecta un monitor i un teclat per a crear el compte durant la primera arrancada. Més avant crearàs el compte de ModuLinkr amb l’assistent del Gateway.
   - Si Imager oferix personalització Wi-Fi per a la imatge, introduïx el nom de xarxa, la contrasenya i el país. Si no l’oferix, aconseguix un catàleg que ho permeta o prepara Ethernet abans de la primera arrancada.
   - Amb la Zero 2 W apagada, per a Ethernet connecta el cable de xarxa a un adaptador compatible i este al concentrador USB OTG que compartirà amb la ràdio. Si et cal un teclat local, connecta’l també al concentrador abans de la primera arrancada.
4. Inicia la gravació, confirma l’esborrament i espera la verificació. Si falla, resol l’error abans d’usar la targeta.
5. Si Imager no l’ha expulsada, expulsa la targeta de manera segura. Inserix-la a la Raspberry Pi apagada segons l’orientació de la ranura.

<!-- figure:02 | Inserció de la microSD a la Raspberry Pi apagada -->

### Connectar la ràdio i encendre la Raspberry Pi

Si l’antena ja està muntada, comprova que la connexió està ben encaixada. Si està solta, centra el connector del cable o de l’antena sobre el connector de la placa i prem perpendicularment, sense forçar-lo. No l’enrosques a la placa. Una antena de pala pot usar un cable adaptador amb una rosca a l’altre extrem. L’antena subministrada pot ser diferent. Comprova que siga adequada per a la banda.

<!-- figure:03 | Vista ampliada de la ràdio LoRa girada per a mostrar la presa LoRa i la connexió de l’antena -->

Amb la Zero 2 W apagada, connecta l’adaptador o concentrador OTG al port marcat USB. Connecta la ràdio LoRa a l’adaptador amb el cable USB de dades. Si utilitzes un monitor, connecta’l al port mini HDMI. Deixa lliure PWR IN fins a l’últim pas.

<!-- figure:04 | Antena LoRa i cable de dades entre la ràdio LoRa i l’adaptador OTG de la Zero 2 W -->

Per a una altra Raspberry Pi, consulta els ports i l’alimentació d’eixe model. Amb l’equip apagat, connecta l’antena i després la ràdio a un port USB de dades adequat.

1. Connecta una font adequada al port micro-USB marcat PWR IN de la Raspberry Pi Zero 2 W.
2. Endolla la font a la presa de corrent. La Raspberry Pi arranca quan rep alimentació.

<!-- figure:05 | La ràdio LoRa està connectada a la Raspberry Pi mitjançant OTG. Es connecta la font a PWR IN i després a la presa de corrent -->

\* La consola HDMI mostra l’empremta TLS. Quan el firmware està preparat, la pantalla de la ràdio LoRa mostra l’adreça IP i el codi.

### Obrir l’assistent

Busca la Raspberry Pi en la llista de clients DHCP de l’encaminador. Comprova que l’adreça IPv4 coincidisca amb la de la reserva o amb la que t’ha indicat l’administrador de la xarxa. Des d’un equip de la mateixa xarxa, obri eixa adreça per HTTPS amb el camí `/setup`.

> L’adreça IP permet localitzar el Gateway. Abans d’autoritzar la gravació del firmware o d’introduir el codi, compara l’empremta TLS amb la de la consola HDMI o amb una altra referència independent i fiable del mateix Gateway. Si no la pots verificar o no coincidix, para.

[Consultar el codi en la Raspberry Pi](#chapter-6)

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca-valencia.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca-valencia.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla inicial de l'assistent amb selecció d'idioma -->

### Si no s’obri l’assistent

Si la Raspberry Pi no arranca, comprova l’alimentació, que la imatge gravada corresponga al model de Raspberry Pi, l’orientació de la microSD i la verificació d’Imager.

Si no has configurat el compte de Raspberry Pi OS en Imager, connecta un monitor i un teclat a la Pi. Si el sistema et demana que crees el compte, fes-ho perquè es puga iniciar el Gateway.

Si el navegador no obri la pàgina, comprova la xarxa dels dos equips i usa la IPv4 i el port indicats pel Gateway. Si el navegador advertix sobre el certificat, contrasta'n l'empremta. No acceptes una identitat diferent.

[Resoldre problemes d’instal·lació](#chapter-8)

## 4. Instal·lar ModuLinkr amb Docker Compose

Per a instal·lar el paquet necessites un amfitrió Linux amb una adreça IPv4 estable, `sudo`, systemd, `python3-venv`, Docker i Docker Compose. Cal tindre accés als repositoris de paquets i a PyPI. Per a compartir l’amfitrió amb el Servidor cal Compose 2.24.4 o posterior amb suport per a `!override`.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Xarxa | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Amb l’equip apagat, connecta primer l’antena i després la ràdio LoRa a un port USB de dades. Encén l’equip i obri un terminal privat.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

[Connectar la ràdio al Gateway](#chapter-5)

Obri un terminal en el directori de descàrregues de l’amfitrió. Comprova l’arquitectura i la instal·lació de Docker.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Baixar i verificar el paquet

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Abans d’usar els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla alguna comprovació, para.

Tin a mà la clau pública Ed25519 del catàleg, `update-catalog.pub`, obtinguda per un canal de confiança independent de la descàrrega. La clau `firmware-release.pem` és per als nodes i no servix per a verificar esta llista.

En l’equip Linux, obri Bash en un directori nou que continga la clau de confiança. Necessites curl, OpenSSL 3 o posterior i sha256sum. Executa les ordes en la seqüència indicada i para si es produïx cap error.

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

Comprova que aparega `OK` al costat de cada fitxer. Si la signatura no és vàlida o falta algun resultat, no extragues el paquet ni graves la targeta.

### Preparar l’equip i les variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Revisa la llista abans de l’extracció. Para si hi ha enllaços, rutes absolutes o components `..`. Comprova que `/opt` siga un directori de `root` sense enllaços ni permisos d’escriptura per al grup o la resta d’usuaris. Si `/opt/modulinkr-compose` ja existix, no el reutilitzes ni el sobreescrigues. Para si hi ha algun error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

L’orde `find` no ha de mostrar res. Tots els fitxers i directoris han de pertànyer a `root`, sense enllaços ni permisos d’escriptura per al grup o la resta d’usuaris. Una vegada comprovat, dona accés de lectura als fitxers d’instal·lació del Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Conserva `server-image` al costat d’`images.tar`. Abans de carregar les dos imatges, comprova si necessites conservar-ne d’altres amb les mateixes etiquetes locals. Si prepares un altre amfitrió només per al Servidor, acaba ací una vegada carregades les imatges.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

En l’amfitrió del Gateway, entra en el directori de Compose i crea `.env` només si encara no existix. El fitxer ha de pertànyer a `root` i tindre permisos `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

En el terminal de l’amfitrió Linux executa la consulta següent. Usa l’enllaç estable de la ràdio si existix.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Si el directori no existix o no hi ha cap enllaç per a la ràdio, executa esta segona consulta en el mateix amfitrió Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En les dos eixides, la primera columna és el camí i la segona el número del grup. Un port sèrie pot pertànyer a un altre equip. Identifica la ràdio amb certesa i para la configuració si no pots fer-ho. El camí tty pot canviar en tornar-la a connectar, per això convé comprovar-lo.

Usa `sudoedit .env` per a completar la configuració. No hi guardes contrasenyes. Definix `MODULINKR_RADIO_DEVICE` amb la ruta real de la ràdio i `MODULINKR_RADIO_GROUP` amb el número obtingut.

Afig la línia següent perquè el Gateway puga trobar el paquet del Servidor i verificar-ne la signatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

A `.env` escriu una assignació per línia. Per exemple, `MODULINKR_WEB_PORT=8443` fixa el port extern 8443.

Definix `MODULINKR_SETUP_ORIGIN` com un únic origen HTTPS amb la IPv4 estable de l’amfitrió, sense `/setup`. El port extern predeterminat és 443. Si n’uses un altre, indica’l també en `MODULINKR_WEB_PORT` i afig-lo a l’origen. El servei web usa el 8443 dins del contenidor. Reserva la IPv4 en la xarxa.

Conserva els volums `gateway-data`, `gateway-web` i `gateway-connections`, que guarden dades, estat web i connexions. No els elimines per a reiniciar. L’assistent instal·la després el Servidor en el seu propi projecte. Si el Gateway i el Servidor usen Docker en el mateix amfitrió, indica la mateixa IPv4 per al Servidor en l’assistent. Només si uses un nom addicional per a este amfitrió, declara’l en `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrancar i comprovar

Guarda `.env` i valida la configuració en el mateix directori. Si falla la primera orde, corregix l’error abans d’iniciar els serveis.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Amb els serveis en marxa, activa les actualitzacions del Gateway en l’amfitrió. L’instal·lador afig `compose.updates.yml` i reinicia el contenidor del Gateway. Comprova que el servei d’actualitzacions estiga actiu.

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

Si l’estat del servei no és `active`, resol la incidència abans de continuar. Inclou `-f compose.updates.yml` en totes les ordes posteriors de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Comprova que `communications` està en execució. L’estat correcte del servei web no demostra la comunicació de ràdio. Si `communications` no arranca o falta la ràdio, revisa el cable, la ruta del dispositiu i el grup abans de repetir.

Al mateix terminal i directori, amb la mateixa configuració, consulta l’URL, l’empremta i el codi. No compartisques l’eixida.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

L’eixida mostra `URL` acabada en `/setup`, `TLS SHA-256` i `CODE`. Compara l’empremta del certificat presentat al navegador amb `TLS SHA-256` abans d’introduir el codi. El codi caduca al cap de 15 minuts. Si caduca o s’invalida sense una sessió activa, torna a executar l’orde per a obtindre’n un de vigent.

En l’exemple de Vega Clara, l’amfitrió Linux executa el Gateway i la ràdio hi roman connectada. El resultat esperat és l’assistent accessible en l’URL mostrada. Si no s’obri, revisa l’estat de Compose, el dispositiu USB i la xarxa abans de tornar a provar-ho. Quan desbloqueges el Gateway, l’assistent comprovarà la ràdio LoRa a través del port USB assignat al contenidor.

### Obrir l’assistent

El codi de huit dígits caduca als 15 minuts. Obri l’URL que acaba en `/setup`. Una vegada verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

> Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seua autoritat de confiança, segons corresponga, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca-valencia.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca-valencia.md#chapter-2)

## 5. Connectar la ràdio al Gateway

Amb l’equip i la ràdio sense alimentació, revisa l’antena LoRa de la [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). En la revisió indicada, el connector menut IPEX/U.FL de LoRa està cap a l’extrem oposat a l’USB-C. Comprova les marques de la placa. La molla metàl·lica de la placa és l’antena de Wi-Fi i Bluetooth, no el connector LoRa.

Abans de seleccionar, donar d’alta o recuperar un equip, llig la referència impresa en la ràdio LoRa i en la base LoRa del node. Comprova en l’etiqueta o la fitxa del fabricant que cada ràdio i la seua antena admeten la banda triada.

EU868 requerix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincidix, detín el procés fins a identificar l’equip i l’antena.

Si l’antena ja està muntada, comprova que la connexió està ben encaixada. Si està solta, centra el connector del cable o de l’antena sobre el connector de la placa i prem perpendicularment, sense forçar-lo. No l’enrosques a la placa. Una antena de pala pot usar un cable adaptador amb una rosca a l’altre extrem. L’antena subministrada pot ser diferent. Comprova que siga adequada per a la banda.

<!-- figure:03 | Vista ampliada de la ràdio LoRa girada per a mostrar la presa LoRa i la connexió de l’antena -->

Amb Linux natiu, connecta la ràdio al PC. Amb Docker Compose, connecta-la a l’amfitrió.

En els dos casos usa un sol cable de dades. L’extrem de la ràdio LoRa és USB-C. El de l’amfitrió pot ser USB-A o USB-C segons el port, de manera que el cable serà USB-A a USB-C o USB-C a USB-C.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

Amb la Zero 2 W apagada, connecta l’adaptador o concentrador OTG al port marcat USB. Connecta la ràdio LoRa a l’adaptador amb el cable USB de dades. Si utilitzes un monitor, connecta’l al port mini HDMI. Deixa lliure PWR IN fins a l’últim pas.

<!-- figure:04 | Antena LoRa i cable de dades entre la ràdio LoRa i l’adaptador OTG de la Zero 2 W -->

Per a una altra Raspberry Pi, consulta els ports i l’alimentació d’eixe model. Amb l’equip apagat, connecta l’antena i després la ràdio a un port USB de dades adequat. Prepara la font i la pantalla segons la documentació del fabricant abans d’encendre.

[Instal·lar ModuLinkr en una Raspberry Pi](#chapter-3) · [Instal·lar ModuLinkr en Linux](#chapter-2) · [Instal·lar ModuLinkr amb Docker Compose](#chapter-4)

## 6. Consultar el codi en la Raspberry Pi

En la pantalla de la ràdio LoRa pots consultar l’adreça IP i el codi de configuració. També els pots llegir en la consola HDMI de la Raspberry Pi, que mostra, a més, l’empremta TLS. En els dos casos necessites la ràdio per a la comunicació LoRa.

Busca la Raspberry Pi en la llista de clients DHCP de l’encaminador. Comprova que l’adreça IPv4 coincidisca amb la de la reserva o amb la que t’ha indicat l’administrador de la xarxa. Des d’un equip de la mateixa xarxa, obri eixa adreça per HTTPS amb el camí `/setup`.

> L’adreça IP permet localitzar el Gateway. Abans d’autoritzar la gravació del firmware o d’introduir el codi, compara l’empremta TLS amb la de la consola HDMI o amb una altra referència independent i fiable del mateix Gateway. Si no la pots verificar o no coincidix, para.

### Raspberry Pi · Si la ràdio LoRa no mostra el codi

Si ja veus el codi, conserva el firmware instal·lat. Si la ràdio és nova o la pantalla està en blanc, pots preparar-la abans d’introduir el codi. Esta opció només està disponible durant la configuració inicial amb la imatge de Raspberry Pi.

> La instal·lació del firmware substituïx el contingut de la placa. Si no pots identificar el model i el port, para.

<!-- screen:setup-first-radio | Confirmació del model i de la substitució del microprogramari abans de desbloquejar el Gateway | Confirme que és una Heltec WiFi LoRa 32 V3 i autoritze la substitució del microprogramari · Confirma i continua -->

1. En la pantalla del codi, prem **Prepara la ràdio LoRa**. Comprova que en la placa figure **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirme que és una Heltec WiFi LoRa 32 V3 i autoritze la substitució del microprogramari** i prem **Confirma i continua**. Deixa l’antena connectada.
3. Espera que l’assistent t’ho indique. A partir d’eixe moment tens 90 segons en total per a desconnectar la ràdio de la Raspberry Pi i tornar a connectar la mateixa placa al mateix port USB.
4. Espera que el Gateway comprove el port i la compatibilitat. Mantín connectats el cable USB i l’alimentació mentres s’instal·la el firmware inclòs. Quan la ràdio es reinicie, llig el codi vigent en la pantalla.

Si hi ha diversos dispositius possibles, la placa ha canviat o la confirmació no s’ha completat, revisa la connexió abans de tornar-ho a provar. També pots consultar el codi per HDMI.

### Introduir el codi

El codi de huit dígits caduca als 15 minuts. Escriu el codi en **Codi de configuració** i prem **Desbloqueja el Gateway**.

Després de verificar el codi, el Gateway seguix el procediment habitual de preparació de la ràdio LoRa tant en Raspberry Pi com en Linux i Docker Compose.

### Renovar el codi

En la Raspberry Pi, si el codi ha caducat o s’ha invalidat i no hi ha cap sessió de configuració activa, necessites accés administratiu a la Pi per a renovar-lo. Usa un terminal amb `sudo`, mitjançant una sessió remota ja disponible o una pantalla HDMI i un teclat local en un port adequat. En la Zero 2 W, usa el concentrador OTG que compartix amb la ràdio. Executa esta orde. El resultat del servei apareix en la consola HDMI, no en la sessió remota. L’OLED pot tornar a mostrar el codi si la ràdio està connectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Comprovar el certificat del Gateway](#chapter-7)

## 7. Comprovar el certificat del Gateway

El codi de huit dígits caduca als 15 minuts. Obri l’URL que acaba en `/setup`. Una vegada verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seua autoritat de confiança, segons corresponga, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

El valor `TLS SHA-256` pot correspondre a una autoritat certificadora. En eixe cas, comprova també que el certificat del Gateway forme una cadena vàlida fins a eixa autoritat i cobrisca l’adreça d’accés.

> Si no pots comprovar això, no tens una referència fiable o l’empremta no coincidix, para el procés. Si coincidixen, continua fins a la selecció d’idioma.

<!-- screen:installation-open-setup | Pantalla inicial de l'assistent amb selecció d'idioma -->

[Iniciar una instal·lació nova](../setup/ca-valencia.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca-valencia.md#chapter-2)

## 8. Resoldre problemes d’instal·lació

### Si no s’obri l’assistent

Si la Raspberry Pi no arranca, comprova l’alimentació, que la imatge gravada corresponga al model de Raspberry Pi, l’orientació de la microSD i la verificació d’Imager.

Si no has configurat el compte de Raspberry Pi OS en Imager, connecta un monitor i un teclat a la Pi. Si el sistema et demana que crees el compte, fes-ho perquè es puga iniciar el Gateway.

Si el navegador no obri la pàgina, comprova la xarxa dels dos equips i usa la IPv4 i el port indicats pel Gateway. Si el navegador advertix sobre el certificat, contrasta'n l'empremta. No acceptes una identitat diferent.

[Comprovar el certificat del Gateway](#chapter-7) · [Consultar el codi en la Raspberry Pi](#chapter-6)

### No es detecta la ràdio o no s’inicia un servici

Si la ràdio no apareix, revisa l’antena i el cable USB de dades. En Raspberry Pi comprova que la ràdio està connectada al port USB de dades i, si uses un adaptador o concentrador OTG, revisa’n la connexió. Si uses Docker Compose, comprova també l'assignació del dispositiu, el grup i el servei de comunicacions. Si un servei no arranca, consulta l'estat de Compose i corregix el requisit indicat. No elimines volums per resoldre l'arrancada.

[Connectar la ràdio al Gateway](#chapter-5) · [Instal·lar ModuLinkr amb Docker Compose](#chapter-4)
