# ModuLinkr Gatewayaren instalazioa

Prestatu Gatewaya Raspberry Pi batean, Linux duen PC batean edo Docker Compose erabiliz. Ondoren, ireki konfigurazio-laguntzailea.

## 1. Instalazio-metodoa aukeratzea

Gatewayak nodoen LoRa tramak jasotzen ditu eta irakurketak zerbitzarira bidaltzen ditu. Aukeratu Gatewaya zein ekipotan exekutatuko den. Martxan jartzean, zerbitzaria instalatu edo lehendik dagoen bat lotu ahal izango duzu.

| Ekipoa | Metodoa |
| --- | --- |
| Gatewayrako bakarrik erabiliko den Raspberry Pi bat eta ezaba daitekeen microSD txartela | [ModuLinkr Raspberry Pi batean instalatzea](#chapter-3) |
| Debian edo Ubuntu duen PCa, systemd bidez kudeatutako zerbitzuekin | [ModuLinkr Linuxen instalatzea](#chapter-2) |
| Docker eta Compose dituen Linux ostalaria, irratiaren USB ataka erabil dezakeena | [ModuLinkr Docker Compose bidez instalatzea](#chapter-4) |

Irratiak Gatewayari konektatuta jarraitzen du. Nabigatzailea sare bereko beste ordenagailu batean egon daiteke.

Gatewayak SX1262 txipa duen [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) plaka erabiltzen du. Konektatu aurretik, egiaztatu modeloa, plakaren bertsioa eta banda. Aukeratu nodoekin bateragarriak diren eta tokiko araudia betetzen duten irrati-aldaera eta antena.

<!-- figure:01 | LoRa irratia, antena eta USB datu-kable bakarra. A aukera Raspberry Pi, microSD txartel, irakurgailu, OTG egokigailu eta elikadura-iturri batekin. B aukera Docker ostalariarekin -->

`nodes.tar.gz` fitxategiak nodoen firmwarea dauka. Ez duzu `lora-radio.bin` bereiz deskargatu behar. Laguntzaileak Gatewayarekin datorren LoRa irratiaren firmware-irudia erabiltzen du.

Ekipo bat hautatu, alta eman edo berreskuratu aurretik, irakurri LoRa irratian eta nodoaren LoRa oinarrian inprimatutako erreferentzia. Egiaztatu etiketan edo fabrikatzailearen fitxan irrati bakoitzak eta haren antenak aukeratutako banda onartzen dutela.

EU868rako HF motako LoRa irratia behar da eta CN470erako LF motako LoRa irratia. AS923rako, egiaztatu eskualdeko aldaera eta oinarriaren erreferentzia. Erreferentzia irakurgaitza bada edo banda bat ez badator, gelditu prozesua ekipoa eta antena identifikatu arte.

Berrespenak irratiak parametroak onartu dituela soilik adierazten du: ez du antena identifikatzen eta ez du frogatzen aldaera fisikoa zuzena denik. Zerbitzuko lotura-galera batek ez du berez bateraezintasuna frogatzen.

## 2. ModuLinkr Linuxen instalatzea

Debianen edo Ubuntun Gateway berria instalatzeko, erabili Linuxerako dagoen azken instalatzailea. Gatewaya martxan badago, irakurri bertsioaren oharrak eta eguneratu bisoretik.

### Hasi aurretik

| Osagaia | Betekizuna |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Sarea | Ethernet · IPv4 · TCP 443 |
| Tresnak | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

64 biteko Debian edo Ubuntu (amd64 edo arm64), sistemako Python 3.11 edo berriagoa, systemd eta administrazio-baimenak behar dituzu. Erreserbatu IPv4 helbide egonkor bat. Egiaztatu TCP 443 ataka libre dagoela eta banaketaren biltegietara eta PyPIra sar zaitezkeela. Hasi aurretik, konektatu PCa Ethernet bidez. Instalatzaileak NetworkManager gehitzen du. Wi-Fi konexioa berreskuratzeko, sarbide-puntu gisa funtziona dezakeen egokigailua behar da.

Ekipoa itzalita dagoela, konektatu lehenik antena eta gero LoRa irratia USB datu-ataka batera. Piztu ekipoa eta ireki terminal pribatu bat.

<!-- figure:06 | Irratia eta Gatewayaren ostalaria lotzeko USB datu-kablea -->

[Irratia Gatewayra konektatzea](#chapter-5)

### Gatewaya deskargatu, egiaztatu eta instalatu

> Deskargatu `install.sh` GitHubeko ModuLinkren biltegi ofizialetik soilik, HTTPS bidez. Kontrol-baturen fitxategiaren sinadura egiaztatzeko gako publikoa dakar.

Interneteko konexioa behar duzu. Terminalean, joan direktorio huts batera eta itsatsi bi lerroak batera. Deskargak huts egiten badu, bigarren komandoa ez da exekutatuko.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

Instalatzaileak banaketa eta arkitektura hautematen ditu. Administratzaile-baimenak eskatu aurretik, sinadura egiaztatzen du eta paketearen SHA-256 hatz-marka bertsio bereko fitxategian ageri denarekin alderatzen du. Egiaztapenen batek huts egiten badu, gelditu. Biak zuzenak badira, APTk paketea eta mendekotasunak instalatzen ditu.

### Eskuzko instalazio aurreratua

Adierazitako bertsioa behar baduzu bakarrik erabili aukera hau. Erabili bi prozeduretako bat bakarrik.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Garrantzitsua**
>
> Fitxategiak erabili aurretik, egiaztatu zerrendaren sinadura eta fitxategi bakoitzaren SHA-256 batura. Egiaztapenen batek huts egiten badu, ez jarraitu.

Eskuratu katalogoaren Ed25519 gako publikoa, `update-catalog.pub`, deskargarenaz bestelako konfiantzazko kanal batetik. `firmware-release.pem` gakoa nodoetarako da eta ez du balio zerrenda hau egiaztatzeko.

Linux ordenagailuan, ireki Bash konfiantzazko gakoa dagoen direktorioan. curl, OpenSSL 3 edo berriagoa, sha256sum eta sudo behar dituzu. Komandoek arkitektura hauteman eta dagokion paketea, kontrol-baturen zerrenda eta sinadura deskargatzen dituzte. Sinadura eta paketearen kontrol-batura egiaztatu ondoren bakarrik eskatuko zaizu paketea APT bidez instalatzeko baimena.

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

Egiaztatu paketearen izenaren ondoan `OK` agertzen dela. Egiaztapenak huts egiten badu, gelditu eta berrikusi gakoa eta deskargaren jatorria.

### Emaitza egiaztatu eta instalazioari berrekin

Hainbat ataka agertzen badira, idatzi LoRa irratiaren atakaren bidea. Plaka hautematen ez bada, egiaztatu antena eta USB datu-kablea.

Zerbitzuak abiarazten direnean, begiratu `URL` · `TLS SHA-256` · `CODE` terminalean. Kodea iraungi bada eta konfigurazio-saiorik irekita ez badago, exekutatu `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` terminal pribatu batean, irteera birbideratu gabe.

APT bidez paketea instalatu ondoren konfigurazioa eten bada, konpondu arazoa eta exekutatu `sudo /usr/lib/modulinkr-gateway/install.sh` ordenagailu berean. Gorde instalazioaren datuak, gakoak eta fitxategiak. Erabili bisorea hurrengo eguneraketetarako.

### Morroia irekitzea

Zortzi digituko kodea 15 minuturen buruan iraungitzen da. Ireki amaieran `/setup` duen URLa. Ziurtagiria egiaztatu eta Gatewaya desblokeatu ondoren, prestatu LoRa irratia LoRa sarea konfiguratu aurretik.

> Kodea edo kredentzialak sartu aurretik, alderatu Gatewayaren ziurtagiriaren edo haren konfiantzazko ziurtagiri-agintaritzaren SHA-256 hatz-marka, dagokionaren arabera, kontsolako `TLS SHA-256` balioarekin edo Gateway beraren erreferentzia independente eta fidagarri batekin.

[Gatewayaren ziurtagiria egiaztatzea](#chapter-7) · [Instalazio berria hasi](../setup/eu.md#chapter-1) · [Babeskopia batetik leheneratu](../setup/eu.md#chapter-2)

## 3. ModuLinkr Raspberry Pi batean instalatzea

Irudiak sistema eragilea eta Gatewayaren zerbitzuak ditu. Grabatu microSD txartelean beste ordenagailu batetik eta konektatu irratia Raspberry Pi piztu aurretik.

Gatewayak LoRa irratia behar du sare horretako nodoekin komunikatzeko. Konfigurazio-kodea irratiaren pantailan edo Raspberry Piari HDMI bidez konektatutako monitorean ikus dezakezu.

### Hasi aurretik

| Osagaia | Betekizuna |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| microSD txartela eta irakurgailua | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Sarea | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitorea | HDMI. Ez duzu monitorerik behar Raspberry Pi OSeko kontua Imager bidez konfiguratzen baduzu eta TLS hatz-marka beste bide fidagarri batetik egiazta badezakezu. Zero 2 W modeloak mini HDMI ataka du. |

Irudietako kableatua eta elikadura Zero 2 W modeloaren adibideak dira. Beste modelo batean, kontsultatu haren atakak eta elikadura irratia konektatu aurretik. Ez hartu Zero 2 Wren OTG egokigailua edo PWR IN ataka behar dituenik.

Raspberry Pi Zero 2 W plakarako microSD txartela, ordenagailurako irakurgailua, Piarentzako elikadura-iturri egokia, mikro-USBtik USB-A emera doan OTG egokigailua eta USB-Atik USB-Cra doan datu-kable bakarra behar dira. Irratiaz gain USB Ethernet egokigailu bat, teklatu bat edo beste periferiko batzuk behar badira, egokigailu soilaren ordez denentzako ataka nahiko dituen OTG kontzentratzailea behar da.

Gatewayak SX1262 txipa duen [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) plaka erabiltzen du. Konektatu aurretik, egiaztatu modeloa, plakaren bertsioa eta banda. Aukeratu nodoekin bateragarriak diren eta tokiko araudia betetzen duten irrati-aldaera eta antena.

Hasi aurretik, egiaztatu bideratzailearen DHCP esleipenak ikus ditzakezula edo eskatu Raspberry Piaren IPv4 helbidea sareko administratzaileari. Gatewayaren ziurtagiria egiaztatzeko erreferentzia independenterik ez baduzu, prestatu HDMI monitore bat.

### Irudia deskargatzea

**ModuLinkr 1.2.0**

- [Irudia · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Katalogoa · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Garrantzitsua**
>
> Fitxategiak erabili aurretik, egiaztatu zerrendaren sinadura eta fitxategi bakoitzaren SHA-256 batura. Egiaztapenen batek huts egiten badu, ez jarraitu.

### Irudiaren osotasuna nola egiaztatu

Deskargatu bertsio bereko `SHA256SUMS` eta `SHA256SUMS.sig` ere. Eskuratu katalogoaren Ed25519 gako publikoa, `update-catalog.pub`, deskargarenaz bestelako konfiantzazko kanal batetik. `firmware-release.pem` gakoa nodoetarako da eta ez du balio zerrenda hau egiaztatzeko.

Gorde fitxategiak eta gakoa direktorio huts batean. Ireki Linux terminal bat direktorio horretan eta egiaztatu lehenik zerrendaren sinadura OpenSSL 3 edo berriagoa erabiliz.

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

Egiaztatu fitxategi bakoitzaren ondoan `OK` agertzen dela. Sinadura baliogabea bada edo emaitzaren bat falta bada, ez erauzi paketea eta ez grabatu txartela.

### microSD txartela prestatzea

Linuxen Raspberry Pi Imager instalatuta duzula, ireki terminal bat egiaztatutako fitxategien direktorioan. Katalogo lokala kargatzeko, abiarazi Imager komando honekin. Irudia dagoeneko egiaztatu baduzu, aplikazioen menutik ere ireki dezakezu Imager eta fitxategi lokala aukeratu.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Garrantzitsua**
>
> Irudia grabatzean hautatutako microSDko datuak ezabatzen dira. Gorde behar dituzun datuak aurretik.

1. Sartu microSD txartela ordenagailuaren irakurgailuan. Ireki Raspberry Pi Imager eta hautatu erabiliko duzun modeloa, adibidez Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Raspberry Pi modeloa · Imager gaztelaniaz | Lau modeloen zerrendan Raspberry Pi Zero 2 W dago hautatuta. -->

2. Hautatu egiaztatutako irudi lokala edo **ModuLinkr Gateway** egiaztatutako katalogoan. Egiaztatu microSD txartelaren izena eta edukiera.

<!-- screen:installation-imager-os | Gatewayaren irudia · Imager gaztelaniaz | ModuLinkr Gateway dago hautatuta imager.json katalogoan. -->

<!-- screen:installation-imager-storage | Ez da txartelik hauteman · Imager gaztelaniaz | Zerrenda hutsik dago eta Siguiente botoia desgaituta dago. -->

3. Grabatu aurretik, prestatu administraziorako IPv4 helbide erabilgarri eta egonkorra duen konexioa, adibidez DHCP erreserba batekin. Aukeratu 2,4 GHz-eko Wi-Fi edo Ethernet.
   - ModuLinkr monitorerik gabe instalatzeko, ezarri Raspberry Pi OSeko erabiltzaile-izena eta pasahitza Raspberry Pi Imager erabiliz. Ezin baduzu, konektatu monitorea eta teklatua, Raspberry Pi lehen aldiz abiaraztean kontua sortzeko. ModuLinkr-eko kontua geroago sortuko duzu, Gatewayaren konfigurazio-laguntzailean.
   - Imagerrek irudi honetarako Wi-Fi pertsonalizazioa eskaintzen badu, sartu sarearen izena, pasahitza eta herrialdea. Bestela, eskuratu hori ahalbidetzen duen katalogoa edo prestatu Ethernet lehen abiaraztea baino lehen.
   - Zero 2 W itzalita dagoela, Ethernet erabiltzeko konektatu sare-kablea egokigailu bateragarri batera eta egokigailua irratiarekin partekatuko duen USB OTG kontzentratzaileari. Tokiko teklatua behar baduzu, konektatu hori ere kontzentratzaile berera lehen abiaraztea baino lehen.
4. Hasi grabazioa, berretsi ezabaketa eta itxaron egiaztapena amaitu arte. Huts egiten badu, konpondu errorea txartela erabili aurretik.
5. Imagerrek ez badu kanporatu, kanporatu txartela modu seguruan. Sartu itzalitako Raspberry Pian, zirrikituak adierazitako noranzkoan.

<!-- figure:02 | microSD txartela itzalitako Raspberry Pian sartzea -->

### Irratia konektatzea eta Raspberry Pi piztea

Antena muntatuta badago, egiaztatu konexioa ondo ahokatuta dagoela. Solte badago, zentratu kablearen edo antenaren konektorea plakakoaren gainean eta sakatu perpendikularki, behartu gabe. Ez hariztatu plakan. Pala-antena batek beste muturrean haria duen egokigailu-kablea erabil dezake. Emandako antena bestelakoa izan daiteke. Egiaztatu bandarekin bateragarria dela.

<!-- figure:03 | Biratutako LoRa irratiaren ikuspegi handitua, LoRa hartunea eta antenaren konexioa erakusteko -->

Zero 2 W itzalita dagoela, konektatu OTG egokigailua edo kontzentragailua USB markako atakara. Lotu LoRa irratia egokigailura USB datu-kablearekin. Monitorea erabiliz gero, konektatu mini HDMI atakara. Utzi PWR IN ataka libre azken urratsera arte.

<!-- figure:04 | LoRa antena eta LoRa irratia Zero 2 W plakaren OTG egokigailuarekin lotzen duen datu-kablea -->

Beste Raspberry Pi baterako, kontsultatu modelo horren atakak eta elikadura. Ekipoa itzalita dagoela, konektatu antena eta ondoren irratia USB datu-ataka egoki batera.

1. Konektatu elikadura-iturri egokia Raspberry Pi Zero 2 W plakaren PWR IN markako mikro-USB atakara.
2. Entxufatu elikadura-iturria korronte-hargunera. Raspberry Pia elikadura jasotzean abiarazten da.

<!-- figure:05 | LoRa irratia Raspberry Pira OTG bidez konektatuta dago. Elikadura-iturria PWR IN atakara konektatzen da eta ondoren korronte-hargunera -->

\* HDMI kontsolak TLS hatz-marka erakusten du. Firmwarea prest dagoenean, IP helbidea eta kodea LoRa irratiaren pantailan agertuko dira.

### Morroia irekitzea

Bilatu Raspberry Pia bideratzailearen DHCP bezeroen zerrendan. Egiaztatu IPv4 helbidea bat datorrela erreserbatutakoarekin edo sareko administratzaileak emandakoarekin. Sare bereko ekipo batean, ireki helbide hori HTTPS bidez, amaieran `/setup` jarrita.

> IP helbideak Gatewaya aurkitzen laguntzen du. Firmwarea idazteko baimena eman edo kodea sartu aurretik, alderatu TLS hatz-marka HDMI kontsolakoarekin edo Gateway beraren beste erreferentzia independente eta fidagarri batekin. Ezin baduzu egiaztatu edo bat ez badatoz, ez jarraitu.

[Konfigurazio-kodea Raspberry Pian kontsultatzea](#chapter-6)

[Gatewayaren ziurtagiria egiaztatzea](#chapter-7) · [Instalazio berria hasi](../setup/eu.md#chapter-1) · [Babeskopia batetik leheneratu](../setup/eu.md#chapter-2)

<!-- screen:installation-open-setup | Laguntzailearen hasierako pantaila, hizkuntza aukeratzeko -->

### Morroia irekitzen ez bada

Raspberry Pia abiarazten ez bada, egiaztatu elikadura, grabatutako irudia Raspberry Pi modeloari dagokiola, microSDaren noranzkoa eta Imagerren egiaztapena.

Raspberry Pi OSeko kontua Imager bidez konfiguratu ez baduzu, konektatu monitorea eta teklatua Raspberry Piari. Sistemak kontua sortzeko eskatzen badizu, sortu kontua Gatewaya abiarazi ahal izateko.

Nabigatzaileak orria irekitzen ez badu, egiaztatu bi ekipoen sarea eta erabili Gatewayak adierazitako IPv4a eta ataka. Nabigatzaileak ziurtagiriari buruz ohartarazten badu, kontrastatu hatz-marka. Ez onartu beste identitate bat.

[Instalazio-arazoak konpontzea](#chapter-8)

## 4. ModuLinkr Docker Compose bidez instalatzea

Paketea instalatzeko, IPv4 helbide egonkorra duen Linux ostalari bat behar duzu, `sudo`, systemd, `python3-venv`, Docker eta Docker Compose instalatuta dituena. Pakete-biltegietara eta PyPIra sartzeko aukera behar du. Ostalaria Zerbitzariarekin partekatzeko, `!override` onartzen duen Compose 2.24.4 edo berriagoa behar da.

### Hasi aurretik

| Osagaia | Betekizuna |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Sarea | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Ekipoa itzalita dagoela, konektatu lehenik antena eta gero LoRa irratia USB datu-ataka batera. Piztu ekipoa eta ireki terminal pribatu bat.

<!-- figure:06 | Irratia eta Gatewayaren ostalaria lotzeko USB datu-kablea -->

[Irratia Gatewayra konektatzea](#chapter-5)

Ireki terminal bat ostalariaren deskargen direktorioan. Egiaztatu arkitektura eta Docker instalazioa.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Paketea deskargatzea eta egiaztatzea

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Garrantzitsua**
>
> Fitxategiak erabili aurretik, egiaztatu zerrendaren sinadura eta fitxategi bakoitzaren SHA-256 batura. Egiaztapenen batek huts egiten badu, ez jarraitu.

Eskuratu katalogoaren Ed25519 gako publikoa, `update-catalog.pub`, deskargarenaz bestelako konfiantzazko kanal batetik. `firmware-release.pem` gakoa nodoetarako da eta ez du balio zerrenda hau egiaztatzeko.

Linux ekipoan, ireki Bash terminala konfiantzazko gakoa duen direktorio berri batean. curl, OpenSSL 3 edo berriagoa eta sha256sum behar dituzu. Exekutatu komandoak hurrenez hurren. Errorerik badago, ez jarraitu.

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

Egiaztatu fitxategi bakoitzaren ondoan `OK` agertzen dela. Sinadura baliogabea bada edo emaitzaren bat falta bada, ez erauzi paketea eta ez grabatu txartela.

### Ostalaria eta aldagaiak prestatu

```bash
tar -tvzf "$package"
ls -ld /opt
```

Berrikusi zerrenda erauzi aurretik. Gelditu estekak, bide-izen absolutuak edo `..` osagaiak badaude. Egiaztatu `/opt` direktorioaren jabea `root` dela, direktorioa ez dela esteka eta taldeak eta gainerako erabiltzaileek ez dutela idazteko baimenik. `/opt/modulinkr-compose` badago, ez berrerabili eta ez gainidatzi. Gelditu erroreren bat gertatuz gero.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

`find` komandoak ez du ezer erakutsi behar. Fitxategi eta direktorio guztien jabeak `root` izan behar du. Ez da estekarik egon behar, eta taldeak eta gainerako erabiltzaileek ezin dute idazteko baimenik izan. Hori egiaztatu ondoren, eman Zerbitzariaren instalazio-fitxategiak irakurtzeko baimena.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Gorde `server-image` fitxategia `images.tar` fitxategiaren ondoan. Bi irudiak kargatu aurretik, begiratu etiketa berak dituzten beste irudi lokal batzuk gorde behar dituzun. Beste ostalari bat Zerbitzarirako bakarrik prestatzen ari bazara, amaitu hemen irudiak kargatu ondoren.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

Gatewayaren ostalarian, sartu Compose direktorioan. Sortu `.env` fitxategia lehendik ez badago bakarrik. Jabeak `root` izan behar du, eta baimenek `0600` izan behar dute.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

Linux ostalariaren terminalean exekutatu kontsulta hau. Irratiaren esteka egonkorra badago, erabili hura.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Direktorioa ez badago edo irratiarentzako estekarik ez badago, exekutatu bigarren kontsulta hau Linux ostalari berean.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

Bi irteeretan, lehen zutabea bide-izena da eta bigarrena taldearen zenbakia. Serie-ataka beste ekipo batena izan daiteke. Identifikatu irratia ziurtasunez eta gelditu konfigurazioa hori ezin baduzu egin. Berriro konektatzean tty bide-izena alda daiteke. Komeni da egiaztatzea.

Erabili `sudoedit .env` konfigurazioa osatzeko. Ez gorde pasahitzik fitxategi honetan. Ezarri `MODULINKR_RADIO_DEVICE` irratiaren benetako bide-izenarekin eta `MODULINKR_RADIO_GROUP` lortutako talde-zenbakiarekin.

Gehitu lerro hau Gatewayak Zerbitzariaren paketea aurkitu eta sinadura egiazta dezan.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

Idatzi esleipen bat lerro bakoitzean `.env` fitxategian. Adibidez, `MODULINKR_WEB_PORT=8443` aukerak kanpoko 8443 ataka ezartzen du.

Ezarri `MODULINKR_SETUP_ORIGIN` HTTPS jatorri bakar gisa, ostalariaren IPv4 egonkorrarekin eta `/setup` gabe. Kanpoko ataka lehenetsia 443 da. Beste bat erabiltzen baduzu, ezarri `MODULINKR_WEB_PORT` aldagaian eta gehitu jatorriari. Web-zerbitzuak 8443 erabiltzen du edukiontzian. Erreserbatu IPv4a sarean.

Gorde `gateway-data`, `gateway-web` eta `gateway-connections` bolumenak. Datuak, webaren egoera eta konexioak gordetzen dituzte. Ez ezabatu berrabiarazteko. Laguntzaileak Zerbitzaria bere proiektuan instalatzen du gero. Gatewayak eta Zerbitzariak ostalari berean Docker erabiltzen badute, sartu IPv4 bera Zerbitzariarentzat laguntzailean. Ostalari horretarako beste izen bat erabiltzen baduzu bakarrik, adierazi `MODULINKR_COHOSTED_SERVER_HOST` aldagaian.

### Abiarazi eta egiaztatu

Gorde `.env` eta baliozkotu konfigurazioa direktorio berean. Lehen komandoak huts egiten badu, zuzendu errorea zerbitzuak abiarazi aurretik.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Zerbitzuak martxan daudela, aktibatu Gatewayaren eguneratzeak ostalarian. Instalatzaileak `compose.updates.yml` gehitu eta Gatewayaren edukiontzia berrabiarazten du. Egiaztatu eguneratze-zerbitzua aktibo dagoela.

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

Zerbitzuaren egoera `active` ez bada, konpondu arazoa jarraitu aurretik. Gehitu `-f compose.updates.yml` ondorengo Compose komando guztietan.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Egiaztatu `communications` martxan dagoela. Web-zerbitzuaren egoera zuzenak ez du irrati-komunikazioa frogatzen. `communications` abiarazten ez bada edo irratia falta bada, berrikusi kablea, gailuaren bide-izena eta taldea berriro saiatu aurretik.

Terminal eta direktorio berean, konfigurazio berarekin, kontsultatu URLa, hatz-marka eta kodea. Ez partekatu irteera.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

Irteerak `/setup` amaierako `URL`, `TLS SHA-256` eta `CODE` erakusten ditu. Alderatu nabigatzaileari aurkeztutako ziurtagiriaren hatz-marka `TLS SHA-256` balioarekin kodea sartu aurretik. Kodea 15 minutuan iraungitzen da. Saio aktiborik gabe iraungitzen edo baliogabetzen bada, exekutatu berriro komandoa indarreko kodea lortzeko.

Vega Clararen adibidean, Linux ostalariak Gatewaya exekutatzen du eta irratia hari konektatuta dago. Emaitza esperoan, laguntzailea erakutsitako URLan irekitzen da. Irekitzen ez bada, egiaztatu Composeren egoera, USB gailua eta sarea berriro saiatu aurretik. Gatewaya desblokeatutakoan, laguntzaileak edukiontziari esleitutako USB atakaren bidez egiaztatuko du LoRa irratia.

### Morroia irekitzea

Zortzi digituko kodea 15 minuturen buruan iraungitzen da. Ireki amaieran `/setup` duen URLa. Ziurtagiria egiaztatu eta Gatewaya desblokeatu ondoren, prestatu LoRa irratia LoRa sarea konfiguratu aurretik.

> Kodea edo kredentzialak sartu aurretik, alderatu Gatewayaren ziurtagiriaren edo haren konfiantzazko ziurtagiri-agintaritzaren SHA-256 hatz-marka, dagokionaren arabera, kontsolako `TLS SHA-256` balioarekin edo Gateway beraren erreferentzia independente eta fidagarri batekin.

[Gatewayaren ziurtagiria egiaztatzea](#chapter-7) · [Instalazio berria hasi](../setup/eu.md#chapter-1) · [Babeskopia batetik leheneratu](../setup/eu.md#chapter-2)

## 5. Irratia Gatewayra konektatzea

Ekipoa eta irratia elikadurarik gabe daudela, aztertu [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3) plakaren LoRa antena. Adierazitako plakaren bertsioan, LoRa IPEX/U.FL konektore txikia USB-Cren kontrako muturrerantz dago. Egiaztatu plakaren markak. Plakako malguki metalikoa Wi-Fi eta Bluetooth antena da, ez LoRa konektorea.

Ekipo bat hautatu, alta eman edo berreskuratu aurretik, irakurri LoRa irratian eta nodoaren LoRa oinarrian inprimatutako erreferentzia. Egiaztatu etiketan edo fabrikatzailearen fitxan irrati bakoitzak eta haren antenak aukeratutako banda onartzen dutela.

EU868rako HF motako LoRa irratia behar da eta CN470erako LF motako LoRa irratia. AS923rako, egiaztatu eskualdeko aldaera eta oinarriaren erreferentzia. Erreferentzia irakurgaitza bada edo banda bat ez badator, gelditu prozesua ekipoa eta antena identifikatu arte.

Antena muntatuta badago, egiaztatu konexioa ondo ahokatuta dagoela. Solte badago, zentratu kablearen edo antenaren konektorea plakakoaren gainean eta sakatu perpendikularki, behartu gabe. Ez hariztatu plakan. Pala-antena batek beste muturrean haria duen egokigailu-kablea erabil dezake. Emandako antena bestelakoa izan daiteke. Egiaztatu bandarekin bateragarria dela.

<!-- figure:03 | Biratutako LoRa irratiaren ikuspegi handitua, LoRa hartunea eta antenaren konexioa erakusteko -->

Linux natiboan, konektatu irratia PCra. Docker Compose erabiliz gero, konektatu ostalarira.

Bi kasuetan, erabili datu-kable bakarra. LoRa irratiaren aldeko muturra USB-C da. Ostalariaren atakaren arabera, beste muturra USB-A edo USB-C izan daiteke.

<!-- figure:06 | Irratia eta Gatewayaren ostalaria lotzeko USB datu-kablea -->

Zero 2 W itzalita dagoela, konektatu OTG egokigailua edo kontzentragailua USB markako atakara. Lotu LoRa irratia egokigailura USB datu-kablearekin. Monitorea erabiliz gero, konektatu mini HDMI atakara. Utzi PWR IN ataka libre azken urratsera arte.

<!-- figure:04 | LoRa antena eta LoRa irratia Zero 2 W plakaren OTG egokigailuarekin lotzen duen datu-kablea -->

Beste Raspberry Pi baterako, kontsultatu modelo horren atakak eta elikadura. Ekipoa itzalita dagoela, konektatu antena eta ondoren irratia USB datu-ataka egoki batera. Prestatu elikadura eta pantaila fabrikatzailearen dokumentazioaren arabera piztu aurretik.

[ModuLinkr Raspberry Pi batean instalatzea](#chapter-3) · [ModuLinkr Linuxen instalatzea](#chapter-2) · [ModuLinkr Docker Compose bidez instalatzea](#chapter-4)

## 6. Konfigurazio-kodea Raspberry Pian kontsultatzea

LoRa irratiaren pantailan IP helbidea eta konfigurazio-kodea ikus ditzakezu. Raspberry Piaren HDMI kontsolak TLS hatz-marka ere erakusten du, bi datu horiez gain. Bi kasuetan irratia behar da LoRa bidez komunikatzeko.

Bilatu Raspberry Pia bideratzailearen DHCP bezeroen zerrendan. Egiaztatu IPv4 helbidea bat datorrela erreserbatutakoarekin edo sareko administratzaileak emandakoarekin. Sare bereko ekipo batean, ireki helbide hori HTTPS bidez, amaieran `/setup` jarrita.

> IP helbideak Gatewaya aurkitzen laguntzen du. Firmwarea idazteko baimena eman edo kodea sartu aurretik, alderatu TLS hatz-marka HDMI kontsolakoarekin edo Gateway beraren beste erreferentzia independente eta fidagarri batekin. Ezin baduzu egiaztatu edo bat ez badatoz, ez jarraitu.

### Raspberry Pi · LoRa irratiak kodea erakusten ez badu

Kodea ikusten baduzu, utzi instalatutako firmwarea bere horretan. Irratia berria bada edo pantaila hutsik badago, kodea sartu aurretik presta dezakezu irratia. Aukera hori Raspberry Piaren irudiaren hasierako konfigurazioan bakarrik dago erabilgarri.

> Firmwarea instalatzean plakaren edukia ordeztuko da. Modeloa eta ataka identifikatu ezin badituzu, ez jarraitu.

<!-- screen:setup-first-radio | Modeloa eta firmwarea ordezteko baimena berrestea Gatewaya desblokeatu aurretik | Heltec WiFi LoRa 32 V3 bat dela berresten dut eta firmwarea ordezteko baimena ematen dut · Berretsi eta jarraitu -->

1. Kodearen pantailan, sakatu **Prestatu LoRa irratia**. Egiaztatu plakan **Heltec WiFi LoRa 32 V3** jartzen duela.
2. Markatu **Heltec WiFi LoRa 32 V3 bat dela berresten dut eta firmwarea ordezteko baimena ematen dut** eta sakatu **Berretsi eta jarraitu**. Utzi antena konektatuta.
3. Itxaron laguntzaileak adierazi arte. Une horretatik aurrera, 90 segundo dituzu guztira irratia Raspberry Piatik deskonektatzeko eta plaka bera USB ataka berean berriro konektatzeko.
4. Itxaron Gatewayak ataka eta bateragarritasuna egiaztatu arte. Ez deskonektatu USB kablea eta ez eten elikadura Gatewayarekin datorren firmwarea instalatu bitartean. Irratia berrabiarazitakoan, irakurri indarrean dagoen kodea pantailan.

Gailu bat baino gehiago badago, plaka aldatu bada edo berrespena osatu ez bada, egiaztatu konexioa berriro saiatu aurretik. Kodea HDMI bidez ere kontsulta dezakezu.

### Sartu kodea

Zortzi digituko kodea 15 minuturen buruan iraungitzen da. Sartu kodea **Konfigurazio-kodea** eremuan eta sakatu **Desblokeatu Gatewaya**.

Kodea egiaztatu ondoren, Gatewayak LoRa irratia prestatzeko ohiko prozedura erabiltzen du Raspberry Pi, Linux eta Docker Compose instalazioetan.

### Berritu kodea

Raspberry Pian, kodea iraungi edo baliogabetu bada eta konfigurazio-saio aktiborik ez badago, Piara administrazio-sarbidea behar duzu berritzeko. Erabili terminal bat `sudo` baimenarekin, dagoeneko erabilgarri dagoen urruneko saio baten edo HDMI pantaila baten eta ataka egoki batera konektatutako tokiko teklatu baten bidez. Zero 2 W modeloan, erabili irratiak ere erabiltzen duen OTG kontzentratzailea. Exekutatu komando hau. Zerbitzuaren emaitza HDMI kontsolan agertzen da, ez urruneko saioan. Irratia konektatuta badago, OLED pantailak kodea berriro erakuts dezake.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Gatewayaren ziurtagiria egiaztatzea](#chapter-7)

## 7. Gatewayaren ziurtagiria egiaztatzea

Zortzi digituko kodea 15 minuturen buruan iraungitzen da. Ireki amaieran `/setup` duen URLa. Ziurtagiria egiaztatu eta Gatewaya desblokeatu ondoren, prestatu LoRa irratia LoRa sarea konfiguratu aurretik.

Kodea edo kredentzialak sartu aurretik, alderatu Gatewayaren ziurtagiriaren edo haren konfiantzazko ziurtagiri-agintaritzaren SHA-256 hatz-marka, dagokionaren arabera, kontsolako `TLS SHA-256` balioarekin edo Gateway beraren erreferentzia independente eta fidagarri batekin.

`TLS SHA-256` balioa ziurtagiri-agintaritza batena izan daiteke. Kasu horretan, egiaztatu ere Gatewayaren ziurtagiriak agintaritza horretarainoko kate baliozkoa duela eta sarbide-helbidea estaltzen duela.

> Aurrekoa egiaztatu ezin baduzu, erreferentzia fidagarririk ez baduzu edo hatz-markak bat ez badatoz, gelditu prozesua. Bat badatoz, jarraitu hizkuntza-aukeraketara.

<!-- screen:installation-open-setup | Laguntzailearen hasierako pantaila, hizkuntza aukeratzeko -->

[Instalazio berria hasi](../setup/eu.md#chapter-1) · [Babeskopia batetik leheneratu](../setup/eu.md#chapter-2)

## 8. Instalazio-arazoak konpontzea

### Morroia irekitzen ez bada

Raspberry Pia abiarazten ez bada, egiaztatu elikadura, grabatutako irudia Raspberry Pi modeloari dagokiola, microSDaren noranzkoa eta Imagerren egiaztapena.

Raspberry Pi OSeko kontua Imager bidez konfiguratu ez baduzu, konektatu monitorea eta teklatua Raspberry Piari. Sistemak kontua sortzeko eskatzen badizu, sortu kontua Gatewaya abiarazi ahal izateko.

Nabigatzaileak orria irekitzen ez badu, egiaztatu bi ekipoen sarea eta erabili Gatewayak adierazitako IPv4a eta ataka. Nabigatzaileak ziurtagiriari buruz ohartarazten badu, kontrastatu hatz-marka. Ez onartu beste identitate bat.

[Gatewayaren ziurtagiria egiaztatzea](#chapter-7) · [Konfigurazio-kodea Raspberry Pian kontsultatzea](#chapter-6)

### Irratia ez da agertzen edo zerbitzu bat ez da abiarazten

Irratia agertzen ez bada, aztertu antena eta USB datu-kablea. Raspberry Pian egiaztatu irratia USB datu-atakara konektatuta dagoela eta, OTG egokigailua edo kontzentratzailea erabiltzen baduzu, berrikusi haren konexioa. Docker Compose erabiltzen baduzu, egiaztatu gailuaren esleipena, taldea eta komunikazio-zerbitzua ere. Zerbitzu bat abiarazten ez bada, kontsultatu Composeren egoera eta zuzendu adierazitako baldintza. Ez ezabatu bolumenik abiarazte-arazo bat konpontzeko.

[Irratia Gatewayra konektatzea](#chapter-5) · [ModuLinkr Docker Compose bidez instalatzea](#chapter-4)
