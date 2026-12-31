# ModuLinkr Gatewayaren instalazioa

Prestatu Gatewaya Raspberry Pi batean, Linux duen PC batean edo Docker Compose erabiliz. Ondoren, ireki konfigurazio-laguntzailea.

## 1. Baldintzak egiaztatu

Prestatu ekipoa, LoRa irrati bateragarria eta haren antena. Egiaztatu sarerako sarbidea duzula.

Raspberry Pi Zero 2 W plakarako microSD txartela, ordenagailurako irakurgailua, Piarentzako elikadura-iturri egokia, mikro-USBtik USB-A emera doan OTG egokigailua eta USB-Atik USB-Cra doan datu-kable bakarra behar dira. Irratiaz gain USB Ethernet egokigailu bat, teklatu bat edo beste periferiko batzuk behar badira, egokigailu soilaren ordez denentzako ataka nahiko dituen OTG kontzentratzailea behar da.

Edukiontzirako Docker eta Docker Compose dituen ostalaria, ostalariarentzako elikadura egokia, terminalerako eta USB gailurako sarbidea eta irratirako USB datu-kable egokia behar dira.

Heltec plakaren OLED pantailan konfigurazio-koderik agertzen ez bada, HDMI pantaila bat beharko duzu kodea Raspberry Piaren kontsolan irakurtzeko. Eduki eskura irratiak oraindik ModuLinkr-en firmwarea ez badu. Zero 2 W modelorako, mini HDMItik HDMIrako kablea edo egokigailua behar duzu. Kontsola beharko duzu, halaber, Gatewayaren TLS hatz-marka egiaztatzeko beste iturri independente eta fidagarririk ez baduzu.

Instalazio-irudiak eta -paketeak oraindik ez daude publikoki deskargatzeko moduan. Argitaratzen direnean, aukeratu zure ekiporako fitxategia [ModuLinkrren bertsioen zerrendan](https://github.com/sloaiza86/modulinkr/releases).

- Linux duen PCa · `gateway-linux.tar.gz`
- Raspberry Pi · `modulinkr-gateway.img.xz`, `imager.json`
- Docker Compose Linuxen · `compose-amd64.tar.gz`, `compose-arm64.tar.gz`. Aukeratu ostalariaren arkitekturari dagokion paketea.

`nodes.tar.gz` fitxategiak nodoen firmwarea dauka. Ez duzu `lora-radio.bin` bereiz deskargatu behar. Laguntzaileak Gatewayarekin datorren Heltec plakaren firmware-irudia erabiltzen du.

**Egiaztatu fitxategiak erabili aurretik**

Deskargatu bertsio bereko `SHA256SUMS` eta `SHA256SUMS.sig` ere. Eskuratu katalogoaren Ed25519 gako publikoa, `update-catalog.pub`, deskargarenaz bestelako konfiantzazko kanal batetik. `firmware-release.pem` gakoa nodoetarako da eta ez du balio zerrenda hau egiaztatzeko.

Gorde fitxategiak eta gakoa direktorio huts batean. Ireki Linux terminal bat direktorio horretan eta egiaztatu lehenik zerrendaren sinadura OpenSSL 3 edo berriagoa erabiliz.

```bash
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
  -in SHA256SUMS -sigfile SHA256SUMS.sig
```

Jarraitu soilik OpenSSLek sinadura baliozkoa dela berresten badu. Ondoren, egiaztatu deskargatutako fitxategi bakoitza zerrendan dagokion sarrerarekin. Adibide honetan Linuxerako paketea egiaztatzen da.

```bash
entry=$(awk '$2 == "gateway-linux.tar.gz"' SHA256SUMS)
test -n "$entry" && printf '%s\n' "$entry" | LC_ALL=C sha256sum -c -
```

Jarri fitxategi bakoitzaren izen zehatza `gateway-linux.tar.gz` izenaren ordez. Raspberry Pirako, egiaztatu irudia eta katalogoa bereizita. Fitxategiaren izenak eta, ondoren, `OK` mezuak agertu behar dute. Gakoa, sinadura edo sarrera falta bada, komandoak emaitzarik erakusten ez badu edo egiaztapen batek huts egiten badu, gelditu. Ez erauzi eta ez erabili fitxategia.

Gatewayak SX1262 txipa duen [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) plaka erabiltzen du. Konektatu aurretik, egiaztatu modeloa, plakaren bertsioa eta banda. Aukeratu nodoekin bateragarriak diren eta tokiko araudia betetzen duten irrati-aldaera eta antena.

<!-- figure:01 | Heltec plaka, antena eta USB datu-kable bakarra. A aukera Raspberry Pi, microSD txartel, irakurgailu, OTG egokigailu eta elikadura-iturri batekin. B aukera Docker ostalariarekin -->

Ekipo bat hautatu, alta eman edo berreskuratu aurretik, irakurri Heltec V3an eta nodoaren LoRa oinarrian inprimatutako erreferentzia. Egiaztatu etiketan edo fabrikatzailearen fitxan irrati bakoitzak eta haren antenak aukeratutako banda onartzen dutela.

EU868rako Heltec HF behar da eta CN470erako Heltec LF. AS923rako, egiaztatu eskualdeko aldaera eta oinarriaren erreferentzia. Erreferentzia irakurgaitza bada edo banda bat ez badator, gelditu prozesua ekipoa eta antena identifikatu arte.

Berrespenak irratiak parametroak onartu dituela soilik adierazten du: ez du antena identifikatzen eta ez du frogatzen aldaera fisikoa zuzena denik. Zerbitzuko lotura-galera batek ez du berez bateraezintasuna frogatzen.

Imager katalogoan Raspberry Pi 5, Pi 4, Pi 3 eta Zero 2 W agertzen dira. Katalogoan agertzeak ez du modelo guztien proba fisikoa egiaztatzen. Irudietako kableatua eta elikadura Zero 2 W modeloaren adibideak dira. Beste modelo batean, kontsultatu haren atakak eta elikadura irratia konektatu aurretik. Ez hartu Zero 2 Wren OTG egokigailua edo PWR IN ataka behar dituenik.

## 2. Gatewaya nola instalatu aukeratu

Raspberry Pi aukeratuz gero, prestatu txartela 3. kapituluan, konektatu irratia elikadurarik gabe 5. kapituluan azaltzen den moduan eta jarraitu 6. kapituluan. Edukiontzia aukeratuz gero, jarraitu 4. kapituluan, irratiaren konexioa barne, eta gero 6.ean. Bosgarren kapituluak konexio fisikoaren xehetasun gehiago ematen ditu. Konektatu antena irratia elikatu aurretik.

Irratiak Gatewayari konektatuta jarraitzen du. Nabigatzailea sare bereko beste ordenagailu batean egon daiteke.

Aukeratu irudia Raspberry Pi bat Gatewayrako erabiliko baduzu eta microSDa ezaba badezakezu. Aukeratu Compose, Docker duen Linux ostalari bat baduzu eta Gatewaya edukiontzietan exekutatu nahi baduzu. Zerbitzuak zuzenean horretarako prestatutako PC batean instalatzeko, jarraitu kapitulu honetako urratsei.

### Instalatu Gatewaya Linux duen PC batean

64 biteko Debian edo Ubuntu (amd64 edo arm64), sistemako Python 3.11 edo berriagoa, systemd eta administrazio-baimenak behar dituzu. Erreserbatu IPv4 helbide egonkor bat. Egiaztatu TCP 443 ataka libre dagoela eta banaketaren biltegietara eta PyPIra sar zaitezkeela. Hasi aurretik, konektatu PCa Ethernet bidez. Instalatzaileak NetworkManager gehitzen du. Wi-Fi konexioa berreskuratzeko, sarbide-puntu gisa funtziona dezakeen egokigailua behar da.

Erabili prozedura hau lehen instalaziorako bakarrik. Raspberry Pirako, erabili 3. kapituluko irudia. PCan Gatewaya lehendik konfiguratuta badago, jarraitu eguneratzeko prozedurari, datuak eta identitatea gordetzeko.

1. Erabili `gateway-linux.tar.gz` lehendik dagoen Zerbitzari bat lotzeko nahiz laguntzailetik berri bat instalatzeko. Paketeak Zerbitzariaren instalatzaile sinatua ere badakar.
2. Paketea erauzi aurretik, egiaztatu `SHA256SUMS` fitxategiaren sinadura eta paketeari dagokion sarrera, 1. kapituluan adierazi bezala. Barneko inbentarioak erauzi ondorengo aldaketak soilik hautematen ditu.
3. PCa itzalita dagoela, konektatu lehenik antena Heltec plakara eta gero irratia PCra USB datu-kable batekin (5. kapitulua, 06 irudia). Piztu PCa. Gatewaya desblokeatutakoan egiaztatuko du laguntzaileak Heltec plaka.
4. Erauzi paketea zure kontrolpeko direktorio huts batean. Ireki terminal pribatu bat PCko direktorio horretan eta exekutatu instalatzailea.

```bash
sudo bash ./install.sh
```

Hainbat ataka agertzen badira, identifikatu Heltec plakari dagokiona. Exekutatu komandoa berriro, amaieran `--radio` eta ondoren atakaren bide-izena erantsita. `/dev/serial/by-id/` direktorioan esteka egonkorrik badago, erabili hura. Atakarik agertzen ez bada, egiaztatu datu-kablea eta USB konexioa.

Zerbitzuak egiaztatu ondoren, terminalean `URL`, `TLS SHA-256` eta `CODE` agertzen dira. Kodea 15 minuturen buruan iraungitzen da. Kodea behar baduzu eta konfigurazio-saiorik ez badago irekita, exekutatu `sudo bash ./install.sh --setup-code` direktorio berean, irteera birbideratu gabe. Saioa irekita baduzu, jarraitu saio horretan.

Kodea sartu aurretik, egiaztatu ziurtagiria 7. kapituluan adierazi bezala. Laguntzailean, egiaztatu Gatewayaren identitatea, prestatu Heltec plaka, berretsi banda eta lotu Zerbitzaria. Nodo bat konfiguratu ondoren, egiaztatu Gatewayak tramak jasotzen dituela eta irakurketak Zerbitzarira iristen direla.

Hasierako instalazioa eteten bada, konpondu arazoa eta exekutatu berriro komandoa egiaztatutako pakete berarekin. Edukia aldatu bada, erauzi berriro direktorio huts batean. Gorde `/var/lib/modulinkr-native.pending` fitxategia, gakoak eta datuak. Gatewayak dagoeneko identitatea badu, instalatzaileak ez du ordezkatzen.

## 3. Raspberry Pia prestatu

Irudia grabatzean hautatutako microSDko datuak ezabatzen dira. Gorde behar dituzun datuak aurretik.

1. Sartu microSD txartela ordenagailuaren irakurgailuan. Ireki Raspberry Pi Imager eta hautatu erabiliko duzun modeloa, adibidez Raspberry Pi Zero 2 W.
2. Egiaztatu `modulinkr-gateway.img.xz` eta `imager.json` 1. kapituluan adierazi bezala. Imager aplikazioan, aukeratu egiaztatutako irudi lokala edo hautatu **ModuLinkr Gateway** egiaztatutako katalogoan. Hautatu microSD txartela izenaren eta edukieraren arabera.
3. Grabatu aurretik, prestatu administraziorako IPv4 helbide erabilgarri eta egonkorra duen konexioa, adibidez DHCP erreserba batekin. Aukeratu 2,4 GHz-eko Wi-Fi edo Ethernet.
   - Imagerrek irudi honetarako Wi-Fi pertsonalizazioa eskaintzen badu, sartu sarearen izena, pasahitza eta herrialdea. Bestela, eskuratu hori ahalbidetzen duen katalogoa edo prestatu Ethernet lehen abiaraztea baino lehen.
   - Zero 2 W itzalita dagoela, Ethernet erabiltzeko konektatu sare-kablea egokigailu bateragarri batera eta egokigailua irratiarekin partekatuko duen USB OTG kontzentratzaileari. Tokiko teklatua behar baduzu, konektatu hori ere kontzentratzaile berera lehen abiaraztea baino lehen.
4. Hasi grabazioa, berretsi ezabaketa eta itxaron egiaztapena amaitu arte. Huts egiten badu, konpondu errorea txartela erabili aurretik.
5. Imagerrek ez badu kanporatu, kanporatu txartela modu seguruan. Sartu itzalitako Raspberry Pian, zirrikituak adierazitako noranzkoan.

<!-- figure:02 | microSD txartela itzalitako Raspberry Pian sartzea -->

Raspberry Pi oraindik itzalita dagoela, jarraitu 5. kapituluko konexio fisikoarekin eta gero 6. kapituluko piztearekin.

Grabaketa egiaztatuak txartela prestatzen du, baina ez du Gatewaya abiarazten. Irratia konektatu eta Pia piztu ondoren, egiaztatu laguntzailea ireki dezakezula, 7. kapituluan azaltzen den moduan. Grabaketak huts egiten badu, egiaztatu modeloa eta euskarria piztu aurretik.

## 4. Gatewaya edukiontzi batean hedatu

Paketea instalatzeko, IPv4 helbide egonkorra duen Linux ostalari bat behar duzu, `sudo`, systemd, `python3-venv`, Docker eta Docker Compose instalatuta dituena. Pakete-biltegietara eta PyPIra sartzeko aukera behar du. Ostalaria Zerbitzariarekin partekatzeko, `!override` onartzen duen Compose 2.24.4 edo berriagoa behar da.

**Iturburu-kodetik konpilatzea.** Jarraitu `docs/development/build.md` gidari iturburu-zuhaitz osoa prestatzeko eta `--build` erabiltzeko. Paketeko YAML fitxategiak bakarrik ez dira nahikoa. Hurrengo urratsetan aurrez prestatutako irudiak erabiltzen dira.

### Ostalaria eta aldagaiak prestatu

1. Ostalaria eta irratia elikadurarik gabe daudela, egiaztatu LoRa antena eta konektatu USB datu-kablea 5. kapituluko 06. irudian azaltzen den moduan.

2. Ireki terminal bat ostalariaren deskargen direktorioan. Egiaztatu arkitektura eta Docker instalazioa.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

Aukeratu pakete bakarra, `compose-amd64.tar.gz` `x86_64` arkitekturarako edo `compose-arm64.tar.gz` `aarch64` arkitekturarako. Egiaztatu sinadura eta kontrol-batura 1. kapituluan adierazi bezala. Adibidea amd64 arkitekturarako da. Arm64 erabiliz gero, aldatu fitxategiaren izena bi `tar` komandoetan.

```bash
tar -tvzf compose-amd64.tar.gz
ls -ld /opt
```

Berrikusi zerrenda erauzi aurretik. Gelditu estekak, bide-izen absolutuak edo `..` osagaiak badaude. Egiaztatu `/opt` direktorioaren jabea `root` dela, direktorioa ez dela esteka eta taldeak eta gainerako erabiltzaileek ez dutela idazteko baimenik. `/opt/modulinkr-compose` badago, ez berrerabili eta ez gainidatzi. Gelditu erroreren bat gertatuz gero.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf compose-amd64.tar.gz \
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

3. Linux ostalariaren terminalean exekutatu kontsulta hau. Irratiaren esteka egonkorra badago, erabili hura.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Direktorioa ez badago edo irratiarentzako estekarik ez badago, exekutatu bigarren kontsulta hau Linux ostalari berean.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

Bi irteeretan, lehen zutabea bide-izena da eta bigarrena taldearen zenbakia. Serie-ataka beste ekipo batena izan daiteke. Identifikatu irratia ziurtasunez eta gelditu konfigurazioa hori ezin baduzu egin. Berriro konektatzean tty bide-izena alda daiteke. Komeni da egiaztatzea.

4. Erabili `sudoedit .env` konfigurazioa osatzeko. Ez gorde pasahitzik fitxategi honetan. Ezarri `MODULINKR_RADIO_DEVICE` irratiaren benetako bide-izenarekin eta `MODULINKR_RADIO_GROUP` lortutako talde-zenbakiarekin.

Gehitu lerro hau Gatewayak Zerbitzariaren paketea aurkitu eta sinadura egiazta dezan.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

Idatzi esleipen bat lerro bakoitzean `.env` fitxategian. Adibidez, `MODULINKR_WEB_PORT=8443` aukerak kanpoko 8443 ataka ezartzen du.

5. Ezarri `MODULINKR_SETUP_ORIGIN` HTTPS jatorri bakar gisa, ostalariaren IPv4 egonkorrarekin eta `/setup` gabe. Kanpoko ataka lehenetsia 443 da. Beste bat erabiltzen baduzu, ezarri `MODULINKR_WEB_PORT` aldagaian eta gehitu jatorriari. Web-zerbitzuak 8443 erabiltzen du edukiontzian. Erreserbatu IPv4a sarean.

6. Gorde `gateway-data`, `gateway-web` eta `gateway-connections` bolumenak. Datuak, webaren egoera eta konexioak gordetzen dituzte. Ez ezabatu berrabiarazteko. Laguntzaileak Zerbitzaria bere proiektuan instalatzen du gero. Gatewayak eta Zerbitzariak ostalari berean Docker erabiltzen badute, sartu IPv4 bera Zerbitzariarentzat laguntzailean. Ostalari horretarako beste izen bat erabiltzen baduzu bakarrik, adierazi `MODULINKR_COHOSTED_SERVER_HOST` aldagaian.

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

Vega Clararen adibidean, Linux ostalariak Gatewaya exekutatzen du eta irratia hari konektatuta dago. Emaitza esperoan, laguntzailea erakutsitako URLan irekitzen da. Irekitzen ez bada, egiaztatu Composeren egoera, USB gailua eta sarea berriro saiatu aurretik. Gatewaya desblokeatutakoan, laguntzaileak edukiontziari esleitutako USB atakaren bidez egiaztatuko du Heltec plaka.

## 5. LoRa irratia konektatu

Ekipoa eta irratia elikadurarik gabe daudela, aztertu [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3) plakaren LoRa antena. Adierazitako plakaren bertsioan, LoRa IPEX/U.FL konektore txikia USB-Cren kontrako muturrerantz dago. Egiaztatu plakaren markak. Plakako malguki metalikoa Wi-Fi eta Bluetooth antena da, ez LoRa konektorea.

Antena muntatuta badago, egiaztatu konexioa ondo ahokatuta dagoela. Solte badago, zentratu kablearen edo antenaren konektorea plakakoaren gainean eta sakatu perpendikularki, behartu gabe. Ez hariztatu plakan. Pala-antena batek beste muturrean haria duen egokigailu-kablea erabil dezake. Emandako antena bestelakoa izan daiteke. Egiaztatu bandarekin bateragarria dela.

Raspberry Pi Zero 2 W itzalita dagoela, erabili 04. irudiko OTG egokigailua. Beste periferiko batzuk ere konektatuko badituzu, erabili OTG kontzentratzailea haren ordez. Sartu egokigailuaren edo kontzentratzailearen mikro-USB muturra USB markatutako datu-atakan. Konektatu datu-kablearen USB-A muturra egokigailuaren USB-A hargune emera edo kontzentratzailearen USB-A ataka batera, eta USB-C muturra Heltec plakara. PWR IN ataka Piaren elikadura-iturrirako dago gordeta. Iturri hori 6. kapituluan konektatzen da.

Linux natiboan, konektatu irratia PCra. Docker Compose erabiliz gero, konektatu ostalarira.

04 irudiak Raspberry Piaren muntaketa erakusten du eta 06 irudiak Gatewayaren ostalari fisikoa, edukiontzian exekutatzen denean ere. Bakoitzean, 1 zenbakiak antena erakusten du eta 2ak USB konexioa.

Bi kasuetan, erabili datu-kable bakarra. Heltec aldeko muturra USB-C da. Ostalariaren atakaren arabera, beste muturra USB-A edo USB-C izan daiteke.

<!-- figure:03 | Biratutako Heltec plakaren ikuspegi handitua, LoRa hartunea eta antenaren konexioa erakusteko -->
<!-- figure:04 | Zirkulu barruko zenbakiz markatutako bi ikuspegi. 1, biratutako Heltec plakako LoRa antenaren 03. irudiko xehetasuna. 2, mikro-USBtik USB-A emera doan OTG egokigailua Raspberry Piaren USB datu-atakan eta USB-Atik USB-Cra doan kablea Heltec plakaraino -->
<!-- figure:06 | Zirkulu barruko zenbakiz markatutako bi ikuspegi. 1, biratutako Heltec plakako LoRa antenaren 03. irudiko xehetasun komuna. 2, USB datu-kable bakarra ostalari fisikora. Irudi nagusian ostalariko USB-A eta handitzean USB-Atik USB-Cra eta USB-Ctik USB-Cra aukerak -->

Linux natiboan, piztu PCa eta itzuli 2. kapituluko 4. urratsera. Edukiontziko instalazioan, irratia ostalarira konektatu ondoren, piztu ostalaria. Linux abiarazi denean, jarraitu 4. kapituluko 2. urratsean. Raspberry Pi erabiltzen baduzu, mantendu itzalita eta jarraitu 6. kapituluan.

Beste Raspberry Pi baterako, kontsultatu modelo horren atakak eta elikadura. Ekipoa itzalita dagoela, konektatu antena eta ondoren irratia USB datu-ataka egoki batera. Prestatu elikadura eta pantaila fabrikatzailearen dokumentazioaren arabera piztu aurretik.

## 6. Gatewaya lehen aldiz piztu

Raspberry Pi Zero 2 W erabiltzen baduzu, egiaztatu microSDa sartuta dagoela eta Heltec plaka datu-atakara OTG bidez konektatuta dagoela, 5. kapituluaren arabera. Kontsola ikusteko HDMI pantaila erabiltzen baduzu, konektatu mini HDMI atakara elikadura eman aurretik.

1. Konektatu elikadura-iturri egokia Raspberry Pi Zero 2 W plakaren PWR IN markako mikro-USB atakara.
2. Entxufatu elikadura-iturria korronte-hargunera. Raspberry Pia elikadura jasotzean abiarazten da.

Begiratu URLa, `TLS SHA-256` eta `CODE` Raspberry Piaren HDMI kontsolan, OLED pantaila hutsik badago ere. OLED pantailak IPv4 helbidea eta indarrean dagoen kodea erakuts ditzake, baina ez TLS hatz-marka. Kodea sartutakoan egiaztatuko du laguntzaileak Heltec plaka.

<!-- figure:05 | Heltec plaka Raspberry Pira OTG bidez konektatuta dago. Elikadura-iturria PWR IN atakara konektatzen da eta ondoren korronte-hargunera. HDMI pantaila aukerakoa da TLS hatz-marka beste kanal independente eta fidagarri batetik egiazta badezakezu -->

\* HDMI pantaila aukerakoa da. Heltecen OLEDak konfigurazioaren helbidea eta kodea erakuts ditzake.

Docker Compose erabiltzen baduzu, ostalaria eta zerbitzuak 4. kapituluan abiarazi dira dagoeneko. Egiaztatu han egoera eta erabili adierazitako komandoa URLa, hatz-marka eta kodea ikusteko. Ez berrabiarazi datu horiek ikusteko soilik.

Raspberry Pian, kodea iraungi edo baliogabetu bada eta konfigurazio-saio aktiborik ez badago, Piara administrazio-sarbidea behar duzu berritzeko. Erabili terminal bat `sudo` baimenarekin, dagoeneko erabilgarri dagoen urruneko saio baten edo HDMI pantaila baten eta ataka egoki batera konektatutako tokiko teklatu baten bidez. Zero 2 W modeloan, erabili irratiak ere erabiltzen duen OTG kontzentratzailea. Exekutatu komando hau. Zerbitzuaren emaitza HDMI kontsolan agertzen da, ez urruneko saioan. Irratia konektatuta badago, OLED pantailak kodea berriro erakuts dezake.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

## 7. Laguntzailea ireki

Konektatu ordenagailua Gatewayra iristeko aukera ematen duen sare batera. Raspberry Pian, OLEDak IPv4 helbidea erakusten badu, idatzi `https://`, ondoren helbide hori eta `/setup` nabigatzailean. OLEDak helbidea erakusten ez badu, egiaztatu sare-konexioa edo kontsultatu HDMI kontsola. HDMI kontsola edo edukiontziko Gateway bat erabiltzen baduzu, sartu kontsolan edo terminalean adierazitako URLa. Gatewaya zuzenean Linux duen PCan instalatu baduzu, ireki instalatzaileak terminalean erakusten duen URLa.

Kodea edo kredentzialak sartu aurretik, alderatu Gatewayaren ziurtagiriaren edo haren konfiantzazko ziurtagiri-agintaritzaren SHA-256 hatz-marka, dagokionaren arabera, kontsolako `TLS SHA-256` balioarekin edo Gateway beraren erreferentzia independente eta fidagarri batekin.

`TLS SHA-256` balioa ziurtagiri-agintaritza batena izan daiteke. Kasu horretan, egiaztatu ere Gatewayaren ziurtagiriak agintaritza horretarainoko kate baliozkoa duela eta sarbide-helbidea estaltzen duela.

Aurrekoa egiaztatu ezin baduzu, erreferentzia fidagarririk ez baduzu edo hatz-markak bat ez badatoz, gelditu prozesua. Bat badatoz, jarraitu hizkuntza-aukeraketara.

<!-- screen:installation-open-setup | Laguntzailearen hasierako pantaila, hizkuntza aukeratzeko -->

## 8. Instalazio-arazoak konpondu

Raspberry Pia abiarazten ez bada, egiaztatu elikadura, grabatutako irudia Raspberry Pi modeloari dagokiola, microSDaren noranzkoa eta Imagerren egiaztapena. Nabigatzaileak orria irekitzen ez badu, egiaztatu bi ekipoen sarea eta erabili Gatewayak adierazitako IPv4a eta ataka. Nabigatzaileak ziurtagiriari buruz ohartarazten badu, kontrastatu hatz-marka. Ez onartu beste identitate bat.

Irratia agertzen ez bada, aztertu antena eta USB datu-kablea. Raspberry Pian egiaztatu irratia USB datu-atakara konektatuta dagoela eta, OTG egokigailua edo kontzentratzailea erabiltzen baduzu, berrikusi haren konexioa. Docker Compose erabiltzen baduzu, egiaztatu gailuaren esleipena, taldea eta komunikazio-zerbitzua ere. Zerbitzu bat abiarazten ez bada, kontsultatu Composeren egoera eta zuzendu adierazitako baldintza. Ez ezabatu bolumenik abiarazte-arazo bat konpontzeko.
