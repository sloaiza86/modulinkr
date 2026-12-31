# Installacion deth Gateway ModuLinkr

Premanís eth Gateway en ua Raspberry Pi, en un PC damb Linux o damb Docker Compose e daurís er assistent de mesa en marcha.

## 1. Verificar es requisits

Premanís er equip, era ràdio LoRa compatibla e era sua antena. Verifica qu’as accès ath hilat.

Entara Raspberry Pi Zero 2 W cau ua microSD, un lector entar ordenador, ua hònt d’alimentacion adequada entara Pi, un adaptador OTG de micro-USB a USB-A femèla e un solet cable de donades USB-A a USB-C. Se tanben cau un adaptador Ethernet USB, un clavièr o d’auti periferics, cau un concentrador OTG damb pro pòrts entà toti en lòc der adaptador simple.

Entath contenidor cau un òste damb Docker e Docker Compose, alimentacion adequada entar òste, accès ath terminal e ath dispositiu USB e un cable USB de donades adequat entara ràdio.

Se era OLED dera Heltec non mòstre eth còdi de configuracion, te calerà ua pantalla HDMI entà liéger eth còdi ena consòla dera Raspberry Pi. Premanís-la se era ràdio non a encara eth firmware de ModuLinkr. Entara Zero 2 W te cau un cable o adaptador de mini HDMI a HDMI. Tanben te calerà era consòla se non dispòses de cap auta hònt independenta e fidabla entà verificar era emprenta TLS deth Gateway.

Es imatges e es paquets d’installacion encara non se pòden descargar publicament. Quan se publiquen, triga en [indèx de versions de ModuLinkr](https://github.com/sloaiza86/modulinkr/releases) eth fichèr que correspon ath tòn equip.

- PC damb Linux · `gateway-linux.tar.gz`
- Raspberry Pi · `modulinkr-gateway.img.xz`, `imager.json`
- Docker Compose en Linux · `compose-amd64.tar.gz`, `compose-arm64.tar.gz`. Triga eth paquet que correspon ara arquitectura der òste.

Eth fichèr `nodes.tar.gz` conten eth firmware des nòdes. Non te cau descargar `lora-radio.bin` per separat. Er assistent emplegue era imatge de firmware dera Heltec includida en Gateway.

**Verificar es fichèrs abans d’emplegar-les**

Descarga tanben `SHA256SUMS` e `SHA256SUMS.sig` dera madeisha version. Obten era clau publica Ed25519 deth catalòg, `update-catalog.pub`, per ua via de confiança independenta dera descarga. Era clau `firmware-release.pem` ei entàs nòdes e non servís entà verificar aguesta lista.

Sauva es fichèrs e era clau en un directòri uet. Daurís un terminau Linux en aguest directòri damb OpenSSL 3 o posterior e verifica prumèr era signatura dera lista.

```bash
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
  -in SHA256SUMS -sigfile SHA256SUMS.sig
```

Contunha sonque se OpenSSL confirme qu’era signatura ei valida. Dempús, verifica cada fichèr descargat damb era entrada corresponenta dera lista. Aguest exemple verifique eth paquet de Linux.

```bash
entry=$(awk '$2 == "gateway-linux.tar.gz"' SHA256SUMS)
test -n "$entry" && printf '%s\n' "$entry" | LC_ALL=C sha256sum -c -
```

Substituís `gateway-linux.tar.gz` peth nòm exacte de cada fichèr. Entara Raspberry Pi, verifica per separat era imatge e eth catalòg. A d’aparéisher eth nòm deth fichèr seguit d’`OK`. Se manque era clau, era signatura o era entrada, se era comanda non mòstre cap de resultat o se falhe bèra verificacion, artura era installacion. Non extrègues ne emplegues eth fichèr.

Eth Gateway emplegue ua [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) damb SX1262. Abans de connectar-la, verifica eth modèl, era revision e era banda. Triga ua varianta e ua antena compatibles damb es nòdes e era normativa locau.

<!-- figure:01 | Heltec, antena e un cable USB de donades. Opcion A damb Raspberry Pi, microSD, lector, adaptador OTG e hònt d’alimentacion. Opcion B damb er òste Docker -->

Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena Heltec V3 e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua Heltec HF e CN470 ua Heltec LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Era confirmacion sonque indique qu’era ràdio a acceptat es paramètres: non identifique era antena ne demòstre qu’era varianta fisica sigue corrècta. Ua pèrta d’enlaç en servici non demòstre per era soleta ua incompatibilitat.

Eth catalòg d’Imager enumère Raspberry Pi 5, Pi 4, Pi 3 e Zero 2 W. Que siguen en catalòg non acredite pròves fisiques de toti es modèls. Eth cablejat e era alimentacion illustradi empleguen era Zero 2 W coma exemple. En un aute modèl, consulta es sòns pòrts e era alimentacion abans de connectar era ràdio. Non supòses que necessite er adaptador OTG o eth pòrt PWR IN dera Zero 2 W.

## 2. Trigar com installar eth Gateway

Se tries Raspberry Pi, premanís era carta en capítol 3, connecta era ràdio sense alimentacion segontes eth capítol 5 e contunha en 6. Se tries contenidor, seguís eth capítol 4, qu’includís era connexion dera ràdio, e contunha en 6. Eth capítol 5 amplie es detalhs dera connexion fisica. Connecta tostemp era antena abans d’alimentar era ràdio.

Era ràdio demore connectada ath Gateway. Eth navegador pòt foncionar en un aute ordenador deth madeish hilat.

Triga era imatge se destinaràs ua Raspberry Pi ath Gateway e pòs escafar era microSD. Triga Compose se ja dispòses d’un ordenador Linux damb Docker e preferisses executar eth Gateway en contenidors. Entà installar es servicis dirèctament en un PC dedicat, seguís es passi d’aguest capítol.

### Installar eth Gateway en un PC damb Linux

Cau Debian o Ubuntu de 64 bits (amd64 o arm64), Python 3.11 o posterior deth sistèma, systemd e permisi d’administracion. Resèrva ua adreça IPv4 establa. Verifica qu’eth pòrt TCP 443 sigue liure e que pogues accedir as depòsits dera distribucion e a PyPI. Connecta eth PC per Ethernet abans de començar. Er installador hig NetworkManager. Entà recuperar era connexion per Wi-Fi cau un adaptador qu’admete eth mòde de punt d’accès.

Emplega aguest procediment sonque entara prumèra installacion. Entara Raspberry Pi, emplega era imatge deth capítol 3. S’eth PC ja a un Gateway configurat, seguís eth procediment d’actualizacion entà conservar es donades e era identitat der equip.

1. Emplega `gateway-linux.tar.gz` tant entà vincular un Servidor existent coma entà installar-ne un de nau des der assistent. Eth paquet ja includís er installador signat deth Servidor.
2. Abans d’extrèir eth paquet, verifica era signatura de `SHA256SUMS` e era entrada deth paquet segontes eth capítol 1. Er inventari intèrn sonque detecte es cambis posteriors ara extraccion.
3. Damb eth PC amortat, connecta prumèr era antena ara Heltec e dempús era ràdio ath PC damb un cable USB de donades (capítol 5, figura 06). Aluga eth PC. Er assistent verificarà era Heltec un còp desblocat eth Gateway.
4. Extrè eth paquet en un directòri uet qu’ages jos eth tòn contraròtle. Daurís un terminau privat en aguest directòri deth PC e executa er installador.

```bash
sudo bash ./install.sh
```

Se i a diuèrsi pòrts, identifica eth dera Heltec. Torna a executar era comanda damb `--radio` seguit dera rota deth pòrt. Se i a un ligam estable en `/dev/serial/by-id/`, emplega-lo. Se non apareish cap de pòrt, verifica eth cable de donades e era connexion USB.

Un còp verificadi es servicis, eth terminau mòstre `URL`, `TLS SHA-256` e `CODE`. Eth còdi caduque ath cap de 15 minutes. Se te cau consultar-lo e non i a cap de session de configuracion activa, executa `sudo bash ./install.sh --setup-code` en madeish directòri, sense redirigir era sortida. Se ja as ua session dubèrta, contunha en aguesta session.

Seguís eth capítol 7 entà verificar eth certificat abans d’introdusir eth còdi. En assistent, verifica era identitat deth Gateway, premanís era Heltec, confirma era banda e vincula eth Servidor. Damb un nòde configurat, verifica qu’eth Gateway recep trames e qu’es lectures arriben ath Servidor.

Se s’interromp era installacion iniciau, corregís eth problèma e repetís era comanda damb eth madeish paquet verificat. S’eth contengut a cambiat, torna a extrèir eth paquet en un directòri uet. Consèrva `/var/lib/modulinkr-native.pending`, es claus e es donades. S’eth Gateway ja a ua identitat, er installador non la substituís.

## 3. Premanir era Raspberry Pi

Gravar era imatge escafe era microSD seleccionada. Sauva abans es donades de besonh.

1. Inserís era microSD en lector der ordenador. Daurís Raspberry Pi Imager e selecciona eth modèl que vòs utilizar, per exemple Raspberry Pi Zero 2 W.
2. Verifica `modulinkr-gateway.img.xz` e `imager.json` segontes eth capítol 1. En Imager, triga era imatge locau verificada o selecciona **ModuLinkr Gateway** en catalòg verificat. Selecciona era microSD peth nòm e era capacitat.
3. Abans de gravar, premanís ua connexion damb IPv4 d’administracion disponibla e establa, per exemple damb ua resèrva DHCP. Triga Wi-Fi de 2,4 GHz o Ethernet.
   - Se Imager aufrís personalizacion Wi-Fi entà aguesta imatge, introdusís eth nòm deth hilat, era contrasenha e eth país. Se non l’aufrís, aconseguís un catalòg que la permeta o premanís Ethernet abans deth prumèr arranc.
   - Damb era Zero 2 W atudada, entà Ethernet connecta eth cable de hilat a un adaptador compatible e aguest ath concentrador USB OTG que compartirà damb era ràdio. Se auràs besonh d’un clavièr locau, connecta-lo tanben ath concentrador abans deth prumèr arranc.
4. Inícia era gravacion, confirma qu’es donades s’escafaràn e demora era verificacion. Se falle, resol er error abans d’emplegar era carta.
5. Se Imager non l’a expulsada, expulsa era carta de forma segura. Introdusís-la ena Raspberry Pi atudada segontes era orientacion dera ranura.

<!-- figure:02 | Insercion dera microSD ena Raspberry Pi atudada -->

Damb era Raspberry Pi encara atudada, contunha damb era connexion fisica deth capítol 5 e dempús damb er alucament deth capítol 6.

Era gravacion verificada premanís era carta, mès encara non inície eth Gateway. Dempús de connectar era ràdio e alugar era Pi, verifica que pòs daurir er assistent segontes eth capítol 7. Se falle era gravacion, verifica eth modèl e eth supòrt abans d’alugar.

## 4. Desplegar eth Gateway en un contenidor

Entà installar eth paquet cau un òste Linux damb ua adreça IPv4 establa, `sudo`, systemd, `python3-venv`, Docker e Docker Compose. A d’auer accès as depòsits de paquets e a PyPI. Entà compartir er òste damb eth Servidor cau Compose 2.24.4 o posterior que supòrte `!override`.

**Compilacion a compdar deth còdi hònt.** Seguís `docs/development/build.md` entà premanir er arbe de hònts complèt e emplegar `--build`. Es fichèrs YAML deth paquet non son sufisents. Es passi següenti corresponen as imatges premanides.

### Premanir er equip e es variables

1. Damb er òste e era ràdio sense alimentacion, revisa era antena LoRa e connecta eth cable USB de donades segontes eth capítol 5, figura 06.

2. Daurís un terminau en directòri de descargues der òste. Verifica era arquitectura e era installacion de Docker.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

Triga un solet paquet, `compose-amd64.tar.gz` entà `x86_64` o `compose-arm64.tar.gz` entà `aarch64`. Verifica era signatura e era soma de verificacion segontes eth capítol 1. Er exemple ei entà amd64. Entà arm64, cambia eth nòm deth fichèr enes dues comandes `tar`.

```bash
tar -tvzf compose-amd64.tar.gz
ls -ld /opt
```

Revisa era lista abans dera extraccion. Artura-te se i a ligams, rotes absoludes o components `..`. Verifica que `/opt` sigue un directòri de `root` sense ligams ne permisi d’escritura entath grop o entàs auti usatgèrs. Se `/opt/modulinkr-compose` ja existís, non lo tornes a emplegar ne lo sobrescriues. Artura-te se i a bèra error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf compose-amd64.tar.gz \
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

3. En terminau der òste Linux executa era consulta següenta. Emplega er ligam estable dera ràdio se existís.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Se eth directòri non existís o non i a cap ligam entara ràdio, executa aguesta dusau consulta en madeish òste Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En totes dues sortides, era prumèra colomna ei era rota e era dusau eth numèro deth grop. Un pòrt sèrie pòt apartiéner a un aute equip. Identifica era ràdio damb certitud e artura era configuracion se non pòs hèr-ac. Era rota tty pòt cambiar en tornar-la a connectar, per açò cau verificar-la.

4. Emplega `sudoedit .env` entà completar era configuracion. Non sauvès contrasenhes en aguest fichèr. Definís `MODULINKR_RADIO_DEVICE` damb era rota reau dera ràdio e `MODULINKR_RADIO_GROUP` damb eth numèro obtengut.

Hig era linha següenta entà qu’eth Gateway trape eth paquet deth Servidor e ne verifique era signatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escriu ua assignacion per linha. Per exemple, `MODULINKR_WEB_PORT=8443` establís eth pòrt extèrn 8443.

5. Definís `MODULINKR_SETUP_ORIGIN` coma un unic origen HTTPS damb era IPv4 establa der òste, sense `/setup`. Eth pòrt extèrn predeterminat ei 443. Se n’emplegues un aute, indica-lo tanben en `MODULINKR_WEB_PORT` e hig-lo ar origen. Eth servici web emplegue eth 8443 laguens deth contenidor. Resèrva era IPv4 en hilat.

6. Conserva es volums `gateway-data`, `gateway-web` e `gateway-connections`, que sauven donades, estat web e connexions. Non les escafes entà reiniciar. Er assistent installe dempús eth Servidor en sòn pròpri projècte. Se eth Gateway e eth Servidor empleguen Docker en madeish òste, indica era madeisha IPv4 entath Servidor en assistent. Sonque se emplegues un nòm addicionau entad aguest òste, declara-lo en `MODULINKR_COHOSTED_SERVER_HOST`.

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

## 5. Connectar era ràdio LoRa

Damb er equip e era ràdio sense alimentacion, revisa era antena LoRa dera [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). Ena revision indicada, eth petit connector IPEX/U.FL de LoRa ei cap ar extrèm opausat ar USB-C. Verifica es marques dera placa. Eth ressort metallic dera placa ei era antena de Wi-Fi e Bluetooth, non eth connector LoRa.

Se era antena ja ei montada, verifica qu’era connexion ei ben encaishada. Se ei solta, centra eth connector deth cable o dera antena sus eth connector dera placa e cauca perpendicularament, sense forçar-lo. Non l’enròsques ena placa. Ua antena de pala pòt emplegar un cable adaptador damb ua ròsca en aute extrèm. Era antena subministrada pòt èster diferenta. Verifica que sigue adequada entara banda.

Damb era Raspberry Pi Zero 2 W atudada, emplega er adaptador OTG dera figura 04. Se tanben vòs connectar d’auti periferics, emplega en lòc sòn un concentrador OTG. Inserís er extrèm micro-USB der adaptador o deth concentrador en pòrt de donades marcat USB. Connecta er extrèm USB-A deth cable de donades ara presa USB-A femèla der adaptador o a un pòrt USB-A deth concentrador e er extrèm USB-C ara Heltec. Reserva PWR IN entara hònt dera Pi, que connectaràs en capítol 6.

Damb Linux natiu, connecta era ràdio ath PC. Damb Docker Compose, connecta-la ar òste.

Era figura 04 correspon ath montatge damb Raspberry Pi e era figura 06 ar òste fisic deth Gateway, tanben quan s’execute en contenidor. En cada ua, eth nombre 1 mòstre era antena e eth 2 era connexion USB.

Enes dus casi emplega un solet cable de donades. Er extrèm dera Heltec ei USB-C. Eth der òste pòt èster USB-A o USB-C segontes eth pòrt, e eth cable serà USB-A a USB-C o USB-C a USB-C.

<!-- figure:03 | Vista ampliada dera Heltec virada entà mostrar era presa LoRa e era connexion dera antena -->
<!-- figure:04 | Dues vistes numerades laguens de cercles. 1, detalh dera figura 03 damb era antena LoRa ena Heltec virada. 2, adaptador OTG de micro-USB a USB-A femèla en pòrt USB de donades dera Raspberry Pi e cable USB-A a USB-C enquia era Heltec -->
<!-- figure:06 | Dues vistes numerades laguens de cercles. 1, detalh comun dera figura 03 damb era antena LoRa ena Heltec virada. 2, un cable USB de donades ar òste fisic. Diboish principau damb USB-A en òste e ampliacion damb es alternatives USB-A a USB-C e USB-C a USB-C -->

Damb Linux natiu, aluga eth PC e torna ath pas 4 deth capítol 2. En montatge en contenidor, un viatge connectada era ràdio ar òste, aluga-lo. Quan Linux age arrincat, contunha en pas 2 deth capítol 4. Se emplegues Raspberry Pi, manten-la atudada e seguís eth capítol 6.

Entà ua auta Raspberry Pi, consulta es pòrts e era alimentacion d’aqueth modèl. Damb er equip amortat, connecta era antena e dempús era ràdio a un pòrt USB de donades adequat. Premanís era hònt e era pantalla segontes era documentacion deth fabricant abans d’alugar.

## 6. Alucar eth Gateway peth prumèr còp

Se emplegues Raspberry Pi Zero 2 W, verifica qu’era microSD ei inserida e qu’era Heltec ei connectada ath pòrt de donades mejançant OTG, segontes eth capítol 5. Se emplegues ua pantalla HDMI entà consultar era consòla, connecta-la ath mini HDMI abans de dar alimentacion.

1. Connecta ua hònt adequada ath pòrt micro-USB marcat PWR IN dera Raspberry Pi Zero 2 W.
2. Endolha era hònt ara presa de corrent. Era Raspberry Pi arrinque quan recep alimentacion.

Consulta era URL, `TLS SHA-256` e `CODE` ena consòla HDMI dera Raspberry Pi encara qu’era pantalla OLED sigue en blanc. Era OLED pòt mostrar era adreça IPv4 e eth còdi en vigor, mès non era emprenta TLS. Er assistent verifique era Heltec dempús d’introdusir eth còdi.

<!-- figure:05 | Era Heltec ei connectada ara Raspberry Pi mejançant OTG. Se connecte era hònt a PWR IN e dempús ara presa de corrent. Ua pantalla HDMI ei opcionau se pòs verificar era emprenta TLS per ua auta via independenta e fidabla -->

\* Era pantalla HDMI ei opcionau. Era OLED dera Heltec pòt mostrar era adreça e eth còdi de configuracion.

Se emplegues Docker Compose, er òste e es servicis ja s’an iniciat en capítol 4. Verifica-i er estat e emplega era comanda indicada entà veir era URL, era emprenta e eth còdi. Non les reinícies sonque entà consultar aguestes donades.

Ena Raspberry Pi, se eth còdi a caducat o s’a invalidat e non i a ua session de configuracion activa, as de besonh accès administratiu ara Pi entà renovar-lo. Emplega un terminau damb `sudo`, mejançant ua session remòta ja disponibla o ua pantalla HDMI e un clavièr locau en un pòrt adequat. Ena Zero 2 W, emplega eth concentrador OTG qu’era ràdio tanben utilize. Executa aguesta comanda. Eth resultat deth servici apareish ena consòla HDMI, non ena session remòta. Era OLED pòt tornar a mostrar eth còdi se era ràdio ei connectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

## 7. Daurir er assistent

Connecta er ordenador a un hilat des deth quau pogues accedir ath Gateway. Ena Raspberry Pi, se era OLED mòstre era adreça IPv4, escriu `https://` seguit d’aguesta adreça e `/setup` en navegador. Se era OLED non mòstre era adreça, verifica era connexion de hilat o consulta era consòla HDMI. Se emplegues era consòla HDMI o un Gateway en contenidor, introdusís era URL indicada ena consòla o en terminau. S’as installat eth Gateway dirèctament en PC damb Linux, daurís era URL que mòstre er installador en terminau.

Abans d’introdusir un còdi o credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb `TLS SHA-256` dera consòla o damb ua referéncia independenta e fidabla deth madeish Gateway.

Eth valor `TLS SHA-256` pòt correspóner a ua autoritat certificadora. En aguest cas, verifica tanben qu’eth certificat deth Gateway forme ua cadena valida enquia aguesta autoritat e cubrisque era adreça d’accès.

Se non pòs verificar çò d’abans, non as ua referéncia fidabla o era emprenta non coincidís, artura eth procès. Se coincidissen, contunha enquia seleccionar era lengua.

<!-- screen:installation-open-setup | Pantalla iniciau der assistent damb seleccion de lengua -->

## 8. Resòlver problemes d'installacion

Se era Raspberry Pi non arrinque, verifica era alimentacion, qu’era imatge gravada sigue entath modèl de Raspberry Pi, era orientacion dera microSD e era verificacion d’Imager. Se eth navegador non daurís era pagina, verifica eth hilat des dus equips e emplega era IPv4 e eth pòrt indicadi peth Gateway. Se eth navegador avise deth certificat, contrasta era emprenta. Non acceptes ua identitat diferenta.

Se era ràdio non apareish, revisa era antena e eth cable USB de donades. Ena Raspberry Pi verifica que era ràdio ei connectada ath pòrt USB de donades e, se utilizes un adaptador o concentrador OTG, revisa era sua connexion. Se emplegues Docker Compose, verifica tanben era assignacion deth dispositiu, eth grop e eth servici de comunicacions. Se un servici non arrinque, consulta er estat de Compose e corregís eth requisit indicat. Non escafes volums entà resòlver er arranc.
