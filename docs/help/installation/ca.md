# Instal·lació del Gateway ModuLinkr

Prepara el Gateway en una Raspberry Pi, en un PC amb Linux o amb Docker Compose i obre l’assistent de posada en marxa.

## 1. Triar el mètode d’instal·lació

El Gateway rep les trames LoRa dels nodes i envia les lectures al Servidor. Tria l’equip on s’executarà el Gateway. Durant la posada en marxa podràs instal·lar el Servidor o vincular-ne un d’existent.

| Equip | Mètode |
| --- | --- |
| Raspberry Pi dedicada amb una microSD que puguis esborrar | [Instal·lar ModuLinkr en una Raspberry Pi](#chapter-3) |
| PC amb Debian o Ubuntu i serveis gestionats pel systemd | [Instal·lar ModuLinkr al Linux](#chapter-2) |
| Amfitrió Linux amb Docker, Compose i accés al port USB de la ràdio | [Instal·lar ModuLinkr amb Docker Compose](#chapter-4) |

La ràdio roman connectada al Gateway. El navegador pot funcionar en un altre ordinador de la mateixa xarxa.

El Gateway fa servir una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) amb un SX1262. Abans de connectar-la, comprova el model, la revisió i la banda. Tria una variant i una antena compatibles amb els nodes i la normativa local.

<!-- figure:01 | Ràdio LoRa, antena i un cable USB de dades. Opció A amb Raspberry Pi, microSD, lector, adaptador OTG i font d’alimentació. Opció B amb l’amfitrió Docker -->

El fitxer `nodes.tar.gz` conté el firmware dels nodes. No cal que descarreguis `lora-radio.bin` per separat. L’assistent fa servir la imatge de firmware de la ràdio LoRa inclosa al Gateway.

Abans de seleccionar, donar d’alta o recuperar un equip, llegeix la referència impresa a la ràdio LoRa i a la base LoRa del node. Comprova a l’etiqueta o a la fitxa del fabricant que cada ràdio i la seva antena admeten la banda triada.

EU868 requereix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincideix, atura el procés fins a identificar l’equip i l’antena.

La confirmació només indica que la ràdio ha acceptat els paràmetres: no identifica l’antena ni demostra que la variant física sigui correcta. Una pèrdua d’enllaç en servei no demostra per si sola una incompatibilitat.

## 2. Instal·lar ModuLinkr al Linux

Per instal·lar un Gateway nou al Debian o a l’Ubuntu, fes servir l’instal·lador de la darrera versió disponible per a Linux. Si el Gateway ja està en servei, consulta les notes de la versió i actualitza’l des del visor.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Xarxa | Ethernet · IPv4 · TCP 443 |
| Eines | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Cal Debian o Ubuntu de 64 bits (amd64 o arm64), amb Python 3.11 o posterior del sistema, systemd i permisos d’administració. Reserva una adreça IPv4 estable, assegura’t que el port TCP 443 estigui lliure i comprova l’accés als repositoris de la distribució i a PyPI. Connecta el PC per Ethernet abans de començar. L’instal·lador afegeix el NetworkManager. Per recuperar la connexió per Wi-Fi cal un adaptador que admeti el mode de punt d’accés.

Amb l’equip apagat, connecta primer l’antena i després la ràdio LoRa a un port USB de dades. Engega l’equip i obre un terminal privat.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

[Connectar la ràdio al Gateway](#chapter-5)

### Baixar, verificar i instal·lar el Gateway

> Baixa `install.sh` només per HTTPS des del repositori oficial de ModuLinkr a GitHub. Conté la clau pública per verificar la signatura del fitxer de sumes de verificació.

Cal tenir connexió a Internet. Al terminal, situa’t en un directori buit i enganxa les dues línies alhora. La segona ordre només s’executa si la baixada acaba bé.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

L’instal·lador detecta la distribució i l’arquitectura. Abans de demanar permisos d’administració, verifica la signatura i compara l’empremta SHA-256 del paquet amb la de la mateixa versió. Si alguna comprovació falla, atura’t. Si totes dues són correctes, l’APT instal·la el paquet i les dependències.

### Instal·lació manual avançada

Tria aquesta alternativa només si et cal la versió indicada. Fes servir un sol procediment.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Abans de fer servir els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla cap comprovació, atura’t.

Obtén la clau pública Ed25519 del catàleg, `update-catalog.pub`, per un canal de confiança independent de la baixada. La clau `firmware-release.pem` és per als nodes i no serveix per verificar aquesta llista.

A l’equip Linux, obre el Bash a la carpeta on has desat la clau de confiança. Necessites curl, OpenSSL 3 o posterior, sha256sum i sudo. Les ordres detecten l’arquitectura i baixen el paquet corresponent, la llista de sumes de verificació i la signatura. Només se’t demana autorització per instal·lar el paquet amb l’APT un cop comprovades la signatura i la suma del paquet.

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

Comprova que aparegui `OK` al costat del nom del paquet. Si la verificació falla, atura’t i revisa la clau i l’origen de la baixada.

### Comprovar el resultat i reprendre la instal·lació

Si hi ha diversos ports, introdueix el camí del port de la ràdio LoRa. Si no es detecta la placa, comprova l’antena i el cable USB de dades.

Quan s’iniciïn els serveis, consulta `URL` · `TLS SHA-256` · `CODE` al terminal. Si el codi caduca i no tens cap sessió de configuració activa, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminal privat sense redirigir la sortida.

Si l’APT ja ha instal·lat el paquet i la configuració s’ha interromput, resol el problema i executa `sudo /usr/lib/modulinkr-gateway/install.sh` al mateix equip. Conserva les dades, les claus i els fitxers de la instal·lació. Per a les actualitzacions posteriors, fes servir el visor.

### Obrir l’assistent

El codi de vuit dígits caduca al cap de 15 minuts. Obre l’URL que acaba en `/setup`. Un cop verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

> Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seva autoritat de confiança, segons correspongui, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

## 3. Instal·lar ModuLinkr en una Raspberry Pi

La imatge inclou el sistema operatiu i els serveis del Gateway. Enregistra-la en una microSD des d’un altre ordinador i connecta la ràdio abans d’engegar la Raspberry Pi.

El Gateway necessita la ràdio LoRa per comunicar-se amb els nodes d’aquesta xarxa. Pots consultar el codi de configuració a la pantalla de la ràdio o en un monitor connectat a la Raspberry Pi per HDMI.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| Targeta microSD i lector | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Xarxa | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. Pots prescindir del monitor si configures el compte de Raspberry Pi OS a Imager i pots verificar l’empremta TLS per una altra via fiable. La Zero 2 W té un port mini HDMI. |

El cablejat i l’alimentació il·lustrats usen la Zero 2 W com a exemple. En un altre model, consulta’n els ports i la font abans de connectar la ràdio. No pressuposis que necessita l’adaptador OTG o el port PWR IN de la Zero 2 W.

Per a Raspberry Pi Zero 2 W cal una microSD, un lector per a l’ordinador, una font d’alimentació adequada per a la Pi, un adaptador OTG de micro-USB a USB-A femella i un únic cable de dades USB-A a USB-C. Si també necessites un adaptador Ethernet USB, un teclat o altres perifèrics, cal un concentrador OTG amb prou ports per a tots en lloc de l’adaptador simple.

El Gateway fa servir una [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) amb un SX1262. Abans de connectar-la, comprova el model, la revisió i la banda. Tria una variant i una antena compatibles amb els nodes i la normativa local.

Abans de començar, comprova que pots consultar les assignacions DHCP de l’encaminador o demana a l’administrador de la xarxa l’adreça IPv4 de la Raspberry Pi. Si no disposes d’una referència independent per verificar el certificat del Gateway, prepara un monitor HDMI.

### Baixar la imatge

**ModuLinkr 1.2.0**

- [Imatge · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catàleg · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Abans de fer servir els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla cap comprovació, atura’t.

### Com comprovar la integritat de la imatge

Baixa també `SHA256SUMS` i `SHA256SUMS.sig` de la mateixa versió. Obtén la clau pública Ed25519 del catàleg, `update-catalog.pub`, per un canal de confiança independent de la baixada. La clau `firmware-release.pem` és per als nodes i no serveix per verificar aquesta llista.

Desa els fitxers i la clau en un directori buit. Obre-hi un terminal Linux amb OpenSSL 3 o posterior i verifica primer la signatura de la llista.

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

Comprova que aparegui `OK` al costat de cada fitxer. Si la signatura no és vàlida o falta cap resultat, no extreguis el paquet ni enregistris la targeta.

### Preparar la microSD

Amb el Raspberry Pi Imager instal·lat al Linux, obre un terminal al directori dels fitxers verificats. Per carregar el catàleg local, inicia l’Imager amb aquesta ordre. Si ja tens la imatge verificada, també pots obrir l’Imager des del menú d’aplicacions i triar el fitxer local.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Important**
>
> Gravar la imatge esborra la microSD seleccionada. Desa abans les dades necessàries.

1. Insereix la microSD al lector de l’ordinador. Obre Raspberry Pi Imager i selecciona el model que faràs servir, per exemple Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Model de Raspberry Pi · Imager en català | La Raspberry Pi Zero 2 W està seleccionada a la llista de quatre models. -->

2. Tria la imatge local verificada o **ModuLinkr Gateway** al catàleg verificat. Comprova el nom i la capacitat de la microSD.

<!-- screen:installation-imager-os | Imatge del Gateway · Imager en català | ModuLinkr Gateway està seleccionat al catàleg imager.json. -->

<!-- screen:installation-imager-storage | No es detecta cap targeta · Imager en català | La llista és buida i el botó Següent està desactivat. -->

3. Abans de gravar, prepara una connexió amb IPv4 d’administració disponible i estable, per exemple amb una reserva DHCP. Tria Wi-Fi de 2,4 GHz o Ethernet.
   - Si instal·les ModuLinkr sense monitor, fes servir Raspberry Pi Imager per definir el nom d’usuari i la contrasenya de Raspberry Pi OS. Si no ho pots fer, connecta un monitor i un teclat per crear el compte durant la primera arrencada. Més endavant crearàs el compte de ModuLinkr amb l’assistent del Gateway.
   - Si Imager ofereix personalització Wi-Fi per a la imatge, introdueix el nom de xarxa, la contrasenya i el país. Si no l’ofereix, aconsegueix un catàleg que ho permeti o prepara Ethernet abans de la primera arrencada.
   - Amb la Zero 2 W apagada, per a Ethernet connecta el cable de xarxa a un adaptador compatible i aquest al concentrador USB OTG que compartirà amb la ràdio. Si et cal un teclat local, connecta’l també al concentrador abans de la primera arrencada.
4. Inicia la gravació, confirma l’esborrament i espera la verificació. Si falla, resol l’error abans de fer servir la targeta.
5. Si Imager no l’ha expulsada, expulsa la targeta de manera segura. Insereix-la a la Raspberry Pi apagada segons l’orientació de la ranura.

<!-- figure:02 | Inserció de la microSD a la Raspberry Pi apagada -->

### Connectar la ràdio i engegar la Raspberry Pi

Si l’antena ja està muntada, comprova que la connexió està ben encaixada. Si està solta, centra el connector del cable o de l’antena sobre el connector de la placa i prem perpendicularment, sense forçar-lo. No l’enrosquis a la placa. Una antena de pala pot usar un cable adaptador amb una rosca a l’altre extrem. L’antena subministrada pot ser diferent. Comprova que sigui adequada per a la banda.

<!-- figure:03 | Vista ampliada de la ràdio LoRa girada per mostrar la presa LoRa i la connexió de l’antena -->

Amb la Zero 2 W apagada, connecta l’adaptador o concentrador OTG al port marcat USB. Connecta la ràdio LoRa a l’adaptador amb el cable USB de dades. Si fas servir un monitor, connecta’l al port mini HDMI. Deixa lliure PWR IN fins al darrer pas.

<!-- figure:04 | Antena LoRa i cable de dades entre la ràdio LoRa i l’adaptador OTG de la Zero 2 W -->

Per a una altra Raspberry Pi, consulta els ports i l’alimentació d’aquell model. Amb l’equip apagat, connecta l’antena i després la ràdio a un port USB de dades adequat.

1. Connecta una font adequada al port micro-USB marcat PWR IN de la Raspberry Pi Zero 2 W.
2. Endolla la font a la presa de corrent. La Raspberry Pi arrenca quan rep alimentació.

<!-- figure:05 | La ràdio LoRa està connectada a la Raspberry Pi mitjançant OTG. Es connecta la font a PWR IN i després a la presa de corrent -->

\* La consola HDMI mostra l’empremta TLS. Quan el firmware està a punt, la pantalla de la ràdio LoRa mostra l’adreça IP i el codi.

### Obrir l’assistent

Cerca la Raspberry Pi a la llista de clients DHCP de l’encaminador. Comprova que l’adreça IPv4 coincideixi amb la de la reserva o amb la que t’ha indicat l’administrador de la xarxa. Des d’un equip de la mateixa xarxa, obre aquesta adreça per HTTPS amb el camí `/setup`.

> L’adreça IP permet localitzar el Gateway. Abans d’autoritzar l’enregistrament del firmware o d’introduir el codi, contrasta l’empremta TLS amb la de la consola HDMI o amb una altra referència independent i fiable del mateix Gateway. Si no pots verificar-la o no coincideix, atura’t.

[Consultar el codi a la Raspberry Pi](#chapter-6)

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

<!-- screen:installation-open-setup | Pantalla inicial de l'assistent amb selecció d'idioma -->

### Si l’assistent no s’obre

Si la Raspberry Pi no arrenca, comprova l’alimentació, que la imatge gravada correspongui al model de Raspberry Pi, l’orientació de la microSD i la verificació d’Imager.

Si no has configurat el compte de Raspberry Pi OS a Imager, connecta un monitor i un teclat a la Pi. Si el sistema et demana que creïs el compte, fes-ho perquè es pugui iniciar el Gateway.

Si el navegador no obre la pàgina, comprova la xarxa dels dos equips i usa la IPv4 i el port indicats pel Gateway. Si el navegador adverteix sobre el certificat, contrasta'n l'empremta. No acceptis una identitat diferent.

[Resoldre problemes d’instal·lació](#chapter-8)

## 4. Instal·lar ModuLinkr amb Docker Compose

Per instal·lar el paquet cal un amfitrió Linux amb una adreça IPv4 estable, `sudo`, systemd, `python3-venv`, Docker i Docker Compose. Cal tenir accés als repositoris de paquets i a PyPI. Per compartir l’amfitrió amb el Servidor cal Compose 2.24.4 o posterior amb suport per a `!override`.

### Abans de començar

| Component | Requisit |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Xarxa | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Amb l’equip apagat, connecta primer l’antena i després la ràdio LoRa a un port USB de dades. Engega l’equip i obre un terminal privat.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

[Connectar la ràdio al Gateway](#chapter-5)

Obre un terminal al directori de baixades de l’amfitrió. Comprova l’arquitectura i la instal·lació de Docker.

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
> Abans de fer servir els fitxers, verifica la signatura de la llista i la suma SHA-256 de cada fitxer. Si falla cap comprovació, atura’t.

Obtén la clau pública Ed25519 del catàleg, `update-catalog.pub`, per un canal de confiança independent de la baixada. La clau `firmware-release.pem` és per als nodes i no serveix per verificar aquesta llista.

A l’equip Linux, obre el Bash en un directori nou que contingui la clau de confiança. Calen curl, OpenSSL 3 o posterior i sha256sum. Executa les ordres per ordre i atura’t si hi ha cap error.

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

Comprova que aparegui `OK` al costat de cada fitxer. Si la signatura no és vàlida o falta cap resultat, no extreguis el paquet ni enregistris la targeta.

### Preparar l’equip i les variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Revisa la llista abans de l’extracció. Atura’t si hi ha enllaços, camins absoluts o components `..`. Comprova que `/opt` sigui un directori de `root` sense enllaços ni permisos d’escriptura per al grup o la resta d’usuaris. Si `/opt/modulinkr-compose` ja existeix, no el reutilitzis ni el sobreescriguis. Atura’t si hi ha cap error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

L’ordre `find` no ha de mostrar res. Tots els fitxers i directoris han de pertànyer a `root`, sense enllaços ni permisos d’escriptura per al grup o la resta d’usuaris. Un cop comprovat, dona accés de lectura als fitxers d’instal·lació del Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Conserva `server-image` al costat d’`images.tar`. Abans de carregar les dues imatges, comprova si et cal conservar-ne d’altres amb les mateixes etiquetes locals. Si prepares un altre amfitrió només per al Servidor, acaba aquí un cop carregades les imatges.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

A l’amfitrió del Gateway, entra al directori de Compose i crea `.env` només si encara no existeix. El fitxer ha de pertànyer a `root` i tenir permisos `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

Al terminal de l’amfitrió Linux executa la consulta següent. Usa l’enllaç estable de la ràdio si existeix.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Si el directori no existeix o no hi ha cap enllaç per a la ràdio, executa aquesta segona consulta al mateix amfitrió Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En totes dues sortides, la primera columna és el camí i la segona el número del grup. Un port sèrie pot pertànyer a un altre equip. Identifica la ràdio amb certesa i atura la configuració si no pots fer-ho. El camí tty pot canviar en tornar-la a connectar, per tant convé comprovar-lo.

Fes servir `sudoedit .env` per completar la configuració. No hi desis contrasenyes. Defineix `MODULINKR_RADIO_DEVICE` amb la ruta real de la ràdio i `MODULINKR_RADIO_GROUP` amb el número obtingut.

Afegeix la línia següent perquè el Gateway pugui trobar el paquet del Servidor i verificar-ne la signatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

A `.env` escriu una assignació per línia. Per exemple, `MODULINKR_WEB_PORT=8443` fixa el port extern 8443.

Defineix `MODULINKR_SETUP_ORIGIN` com un únic origen HTTPS amb la IPv4 estable de l’amfitrió, sense `/setup`. El port extern predeterminat és 443. Si n’uses un altre, indica’l també a `MODULINKR_WEB_PORT` i afegeix-lo a l’origen. El servei web usa el 8443 dins del contenidor. Reserva la IPv4 a la xarxa.

Conserva els volums `gateway-data`, `gateway-web` i `gateway-connections`, que guarden dades, estat web i connexions. No els eliminis per reiniciar. L’assistent instal·la després el Servidor al seu propi projecte. Si el Gateway i el Servidor usen Docker al mateix amfitrió, indica la mateixa IPv4 per al Servidor a l’assistent. Només si uses un nom addicional per a aquest amfitrió, declara’l a `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrencar i comprovar

Desa `.env` i valida la configuració al mateix directori. Si falla la primera ordre, corregeix l’error abans d’iniciar els serveis.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Amb els serveis en marxa, activa les actualitzacions del Gateway a l’amfitrió. L’instal·lador afegeix `compose.updates.yml` i reinicia el contenidor del Gateway. Comprova que el servei d’actualitzacions estigui actiu.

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

Si l’estat del servei no és `active`, resol la incidència abans de continuar. Inclou `-f compose.updates.yml` a totes les ordres posteriors de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Comprova que `communications` està en execució. L’estat correcte del servei web no demostra la comunicació de ràdio. Si `communications` no arrenca o falta la ràdio, revisa el cable, el camí del dispositiu i el grup abans de repetir.

Al mateix terminal i directori, amb la mateixa configuració, consulta l’URL, l’empremta i el codi. No comparteixis la sortida.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

La sortida mostra `URL` acabada en `/setup`, `TLS SHA-256` i `CODE`. Compara l’empremta del certificat presentat al navegador amb `TLS SHA-256` abans d’introduir el codi. El codi caduca al cap de 15 minuts. Si caduca o s’invalida sense una sessió activa, torna a executar l’ordre per obtenir-ne un de vigent.

En l’exemple de Vega Clara, l’amfitrió Linux executa el Gateway i la ràdio hi roman connectada. El resultat esperat és l’assistent accessible a l’URL mostrada. Si no s’obre, revisa l’estat de Compose, el dispositiu USB i la xarxa abans de tornar-ho a provar. Quan desbloquegis el Gateway, l’assistent comprovarà la ràdio LoRa a través del port USB assignat al contenidor.

### Obrir l’assistent

El codi de vuit dígits caduca al cap de 15 minuts. Obre l’URL que acaba en `/setup`. Un cop verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

> Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seva autoritat de confiança, segons correspongui, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

[Comprovar el certificat del Gateway](#chapter-7) · [Iniciar una instal·lació nova](../setup/ca.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

## 5. Connectar la ràdio al Gateway

Amb l’equip i la ràdio sense alimentació, revisa l’antena LoRa de la [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). En la revisió indicada, el petit connector IPEX/U.FL de LoRa és cap a l’extrem oposat a l’USB-C. Comprova les marques de la teva placa. La molla metàl·lica de la placa és l’antena de Wi-Fi i Bluetooth, no el connector LoRa.

Abans de seleccionar, donar d’alta o recuperar un equip, llegeix la referència impresa a la ràdio LoRa i a la base LoRa del node. Comprova a l’etiqueta o a la fitxa del fabricant que cada ràdio i la seva antena admeten la banda triada.

EU868 requereix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincideix, atura el procés fins a identificar l’equip i l’antena.

Si l’antena ja està muntada, comprova que la connexió està ben encaixada. Si està solta, centra el connector del cable o de l’antena sobre el connector de la placa i prem perpendicularment, sense forçar-lo. No l’enrosquis a la placa. Una antena de pala pot usar un cable adaptador amb una rosca a l’altre extrem. L’antena subministrada pot ser diferent. Comprova que sigui adequada per a la banda.

<!-- figure:03 | Vista ampliada de la ràdio LoRa girada per mostrar la presa LoRa i la connexió de l’antena -->

Amb Linux natiu, connecta la ràdio al PC. Amb Docker Compose, connecta-la a l’amfitrió.

En tots dos casos utilitza un sol cable de dades. L’extrem de la ràdio LoRa és USB-C. El de l’amfitrió pot ser USB-A o USB-C segons el port, de manera que el cable serà USB-A a USB-C o USB-C a USB-C.

<!-- figure:06 | Cable USB de dades entre la ràdio i l’equip que executa el Gateway -->

Amb la Zero 2 W apagada, connecta l’adaptador o concentrador OTG al port marcat USB. Connecta la ràdio LoRa a l’adaptador amb el cable USB de dades. Si fas servir un monitor, connecta’l al port mini HDMI. Deixa lliure PWR IN fins al darrer pas.

<!-- figure:04 | Antena LoRa i cable de dades entre la ràdio LoRa i l’adaptador OTG de la Zero 2 W -->

Per a una altra Raspberry Pi, consulta els ports i l’alimentació d’aquell model. Amb l’equip apagat, connecta l’antena i després la ràdio a un port USB de dades adequat. Prepara la font i la pantalla segons la documentació del fabricant abans d’engegar.

[Instal·lar ModuLinkr en una Raspberry Pi](#chapter-3) · [Instal·lar ModuLinkr al Linux](#chapter-2) · [Instal·lar ModuLinkr amb Docker Compose](#chapter-4)

## 6. Consultar el codi a la Raspberry Pi

A la pantalla de la ràdio LoRa pots consultar l’adreça IP i el codi de configuració. També els pots llegir a la consola HDMI de la Raspberry Pi, que mostra, a més, l’empremta TLS. En tots dos casos cal la ràdio per a la comunicació LoRa.

Cerca la Raspberry Pi a la llista de clients DHCP de l’encaminador. Comprova que l’adreça IPv4 coincideixi amb la de la reserva o amb la que t’ha indicat l’administrador de la xarxa. Des d’un equip de la mateixa xarxa, obre aquesta adreça per HTTPS amb el camí `/setup`.

> L’adreça IP permet localitzar el Gateway. Abans d’autoritzar l’enregistrament del firmware o d’introduir el codi, contrasta l’empremta TLS amb la de la consola HDMI o amb una altra referència independent i fiable del mateix Gateway. Si no pots verificar-la o no coincideix, atura’t.

### Raspberry Pi · Si la ràdio LoRa no mostra el codi

Si ja veus el codi, conserva el firmware instal·lat. Si la ràdio és nova o la pantalla està en blanc, pots preparar-la abans d’introduir el codi. Aquesta opció només està disponible durant la configuració inicial amb la imatge de Raspberry Pi.

> La instal·lació del firmware substitueix el contingut de la placa. Si no pots identificar el model i el port, atura’t.

<!-- screen:setup-first-radio | Confirmació del model i de la substitució del microprogramari abans de desbloquejar el Gateway | Confirmo que és una Heltec WiFi LoRa 32 V3 i autoritzo la substitució del microprogramari · Confirma i continua -->

1. A la pantalla del codi, prem **Prepara la ràdio LoRa**. Comprova que a la placa hi digui **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que és una Heltec WiFi LoRa 32 V3 i autoritzo la substitució del microprogramari** i prem **Confirma i continua**. Deixa l’antena connectada.
3. Espera que l’assistent t’ho indiqui. A partir d’aquell moment tens 90 segons en total per desconnectar la ràdio de la Raspberry Pi i tornar a connectar la mateixa placa al mateix port USB.
4. Espera que el Gateway comprovi el port i la compatibilitat. Mantén connectats el cable USB i l’alimentació mentre s’instal·la el firmware inclòs. Quan la ràdio s’hagi reiniciat, llegeix el codi vigent a la pantalla.

Si hi ha diversos dispositius possibles, la placa ha canviat o no s’ha completat la confirmació, revisa la connexió abans de tornar-ho a provar. També pots consultar el codi per HDMI.

### Introduir el codi

El codi de vuit dígits caduca al cap de 15 minuts. Escriu el codi a **Codi de configuració** i prem **Desbloqueja el Gateway**.

Un cop verificat el codi, el Gateway segueix el procediment habitual de preparació de la ràdio LoRa tant a Raspberry Pi com a Linux i Docker Compose.

### Renovar el codi

A la Raspberry Pi, si el codi ha caducat o s’ha invalidat i no hi ha cap sessió de configuració activa, necessites accés administratiu a la Pi per renovar-lo. Usa un terminal amb `sudo`, mitjançant una sessió remota ja disponible o una pantalla HDMI i un teclat local en un port adequat. A la Zero 2 W, usa el concentrador OTG que comparteix amb la ràdio. Executa aquesta ordre. El resultat del servei apareix a la consola HDMI, no a la sessió remota. L’OLED pot tornar a mostrar el codi si la ràdio està connectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Comprovar el certificat del Gateway](#chapter-7)

## 7. Comprovar el certificat del Gateway

El codi de vuit dígits caduca al cap de 15 minuts. Obre l’URL que acaba en `/setup`. Un cop verificat el certificat i desbloquejat el Gateway, prepara la ràdio LoRa abans de configurar la xarxa LoRa.

Abans d’introduir un codi o credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seva autoritat de confiança, segons correspongui, amb `TLS SHA-256` de la consola o amb una referència independent i fiable del mateix Gateway.

El valor `TLS SHA-256` pot correspondre a una autoritat certificadora. En aquest cas, comprova també que el certificat del Gateway formi una cadena vàlida fins a aquesta autoritat i cobreixi l’adreça d’accés.

> Si no pots comprovar això, no tens una referència fiable o l’empremta no coincideix, atura el procés. Si coincideixen, continua fins a la selecció d’idioma.

<!-- screen:installation-open-setup | Pantalla inicial de l'assistent amb selecció d'idioma -->

[Iniciar una instal·lació nova](../setup/ca.md#chapter-1) · [Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

## 8. Resoldre problemes d’instal·lació

### Si l’assistent no s’obre

Si la Raspberry Pi no arrenca, comprova l’alimentació, que la imatge gravada correspongui al model de Raspberry Pi, l’orientació de la microSD i la verificació d’Imager.

Si no has configurat el compte de Raspberry Pi OS a Imager, connecta un monitor i un teclat a la Pi. Si el sistema et demana que creïs el compte, fes-ho perquè es pugui iniciar el Gateway.

Si el navegador no obre la pàgina, comprova la xarxa dels dos equips i usa la IPv4 i el port indicats pel Gateway. Si el navegador adverteix sobre el certificat, contrasta'n l'empremta. No acceptis una identitat diferent.

[Comprovar el certificat del Gateway](#chapter-7) · [Consultar el codi a la Raspberry Pi](#chapter-6)

### No es detecta la ràdio o no s’inicia un servei

Si la ràdio no apareix, revisa l’antena i el cable USB de dades. A Raspberry Pi comprova que la ràdio està connectada al port USB de dades i, si uses un adaptador o concentrador OTG, revisa’n la connexió. Si uses Docker Compose, comprova també l'assignació del dispositiu, el grup i el servei de comunicacions. Si un servei no arrenca, consulta l'estat de Compose i corregeix el requisit indicat. No eliminis volums per resoldre l'arrencada.

[Connectar la ràdio al Gateway](#chapter-5) · [Instal·lar ModuLinkr amb Docker Compose](#chapter-4)
