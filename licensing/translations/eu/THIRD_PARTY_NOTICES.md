# Hirugarrenen oharrak

[Jatorrizkoa ingelesez](../../../THIRD_PARTY_NOTICES.md) · [Hizkuntzak](../README.md)

ModuLinkr-ek beste proiektu batzuetako liburutegiak, egokitutako osagaiak, tresnak eta zerbitzuak erabiltzen ditu. Egileek dagozkien eskubideak gordetzen dituzte. [ModuLinkr-en lizentziak](LICENSING.md) ez ditu material horien baldintzak ordezten.

Erregistroak kode-zuhaitza eta konpilatzeko eta hedatzeko adierazitako elementuak hartzen ditu. Tresnak, baldintzapeko mendekotasunak edo erreferentziazko inplementazioak jaso ditzake. Banaketaren berrikuspenak aztertutako bertsioak, frogen mugak eta benetako entrega baterako egiaztapenak zehazten ditu.

## Ohar bat aurkitzea

Aurkibideak tabuladorez bereizitako testu-fitxategiak dira. Paketea eta bertsioa edo fitxategiaren bidea aurkitu ondoren, `notice_ids` eremuko identifikatzaile bakoitza dagokion ohar-fitxategian bilatzen da. Iturriak testuaren aurretik daude eta ohar bera behin bakarrik agertzen da fitxategi bakoitzean. Jatorrizko hizkuntza eta egiletza gordetzen dira. Jatorrizko lizentzia-adierazpenak aukerak, metatzen diren baldintzak edo salbuespenak jaso ditzake. Dagokion testua eta fitxategiaren baldintza zehatzak dira nagusi.

| Osagaia | Inbentarioa | Lizentziak eta aintzatespenak |
| --- | --- | --- |
| Nodoa eta Gatewayaren irratia | [PlatformIO liburutegiak](../../firmware.tsv) | [Liburutegiak, pantailako letra-tipoa, lan-esparrua, SDK eta exekuzio-ingurunea](../../firmware-notices.txt) |
| OLED pantailaren letra-tipoak | [Letra-tipoen inbentarioa](../../firmware-fonts.tsv) | [Letra-tipoen oharrak](../../firmware-notices.txt) |
| Web-aplikazioa | [npm-k finkatutako bertsioak](../../npm.tsv) · [Irudiak, audioa eta bideoa](../../frontend-media.tsv) | [Paketeak, egokitutako interfazea, letra-tipoak, ikonoak eta nabigatzailerako paketeak](../../frontend-notices.txt) |
| Python | [Banaketak profilaren arabera](../../python.tsv) | [Python paketeak eta barneko hirugarrenen materiala](../../python-notices.txt) |
| Identitate-zerbitzaria | [Keycloak fitxategiak eta Maven koordenatuak](../../keycloak.tsv) | [Keycloak eta Java fitxategien oharrak](../../keycloak-notices.txt) |
| Plataforma | [Hedatzeko elementuak](#sistema-eragileak-eta-zerbitzuak) | [Zerbitzu, exekuzio eta konpilazioko ohar hautatuak](../../platform-notices.txt) |

Aurkibideek fitxategiko, jatorrizko proiektuko eta metadatuetako frogak bereizten dituzte. `UNRESOLVED` markak froga falta edo kontraesana adierazten du. Lizentziaren, egile-eskubideen, egiletzaren, aldaketen eta bermearen jatorrizko ohar aplikagarriak gordetzen dira, baita jatorrizko iturburuan edo pakete bitarretan bakarrik daudenak ere.

## Nodoa eta Gatewayaren irratia

[Nodoak](../../../nodo/platformio.ini) eta [LoRa irratiak](../../../gateway/lora-radio/platformio.ini) PlatformIO Espressif 32 eta Arduino-ESP32 erabiltzen dituzte. Arduino nukleoak LGPL du. [ESP-IDFren egile-eskubideen gidak](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) Apache lizentzia eta osagaien salbuespenak azaltzen ditu. Oharretan FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, Espressif-en LittleFS integrazioa eta GCC Runtime Library Exception aipatzen dira. Plataformaren lizentziak bakarrik ez ditu estekatutako firmware-irudiaren baldintzak zehazten.

| Elementua | Erabilera eta baldintza bereziak |
| --- | --- |
| M5Atom eta M5-LoRaWAN-RAK | Nodoaren euskarria. MIT oharrak eta M5Atom barruko FFT inplementazioaren eta M5Timer (LGPL-2.1-or-later) osagaiaren oharrak gordetzen dira. |
| M5Stack TinyGSM, EspSoftwareSerial eta ghostl | Nodoaren konfigurazioak M5Stack-en TinyGSM aldaera aipatzen du (LGPLv3). EspSoftwareSerial eta haren ghostl mendekotasuna LGPL-2.1-or-later lizentziapean daude. Benetan estekatutako objektuak egiaztatzen dira. |
| PubSubClient eta ArduinoJson | MQTT eta JSON liburutegiak MIT lizentziapean. |
| FastLED | Liburutegi nagusiak MIT du. Fitxategian kontrolatzaile osagarriak, ArduinoJson, cq_kernel, KISS FFT eta ohar bereziak dituen beste kode bat dago. Aukerako Animartrix efektuak [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/) du. Fitxategian egoteak ez du frogatzen nodoak erabiltzen duenik. |
| RadioLib eta ThingPulse OLED | Irratiaren eta pantailaren liburutegiak MIT lizentziapean. RadioLib-ek Semtech oharrak dituzten firmwarea eta adabakiak ere baditu. |
| Misc Fixed 6×10 | LoRa irratiak [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) darabil OLEDko testu eta pasahitzetarako. BDF fitxategiaren goiburuak letra-tipoa jabari publikokoa dela adierazten du. Glifoak zutabe bihurtzen dira barnean, tartea egokituta. [Firmwarearen oharrak](../../firmware-notices.txt) jatorrizko adierazpena gordetzen du `FW-9b1117cb52ce` identifikatzailearekin. |
| Arimo | Banaketa honetan Gatewayaren irratiaren OLED pantailak [Arimo](https://github.com/googlefonts/Arimo) letra-tipotik eratorritako bit-mapak erabiltzen ditu zenbaki handietarako eta kodeetarako. Letra-tipoak eta bihurtutako taulek [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) lizentzia gordetzen dute kode irekiko zein merkataritzako banaketetan. |

Letra-tipoa edo haren taulak dituen banaketa bakoitzean Arimoren egile-eskubideen oharrak eta OFL osoa sartzen dira. [Firmwarearen oharretan](../../firmware-notices.txt) `FW-6fbe364a67f5` identifikatzailearekin daude. OFL letra-tipoari aplikatzen zaio. ModuLinkr-en firmwareak dagokion software-lizentzia gordetzen du.

[RAK3172-E politikak](../../../gateway/pi-service/rak_policy.json) RAKwireless-en RUI3 irudia eta kargatzailea kokapenaren eta laburpen kriptografikoaren bidez identifikatzen ditu. Deskarga-datuek ez dute birbanatzeko baimenik ematen. Gauza bera gertatzen da modulu-fabrikatzaileen firmwarearekin eta SDK jabedunen bitarrekin.

## Web-aplikazioa

[Manifestuak](../../../gateway/pi-web/frontend/package.json) eta [bertsioak finkatzeko fitxategiak](../../../gateway/pi-web/frontend/package-lock.json) paketeen arteko erlazioak jasotzen dituzte, React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts eta zxcvbn-ts barne. Web-oharrek paketeen testuak, hiztegien eta datuen egiletza eta npm-tik kanpo gehitutako materiala biltzen dituzte. Zenbait paketek baldintza desberdinak dituzte koderako eta datuetarako, hala nola zxcvbn hiztegiek eta `caniuse-lite` paketeko Can I Use datuek. Lightning CSS proiektuak MPL 2.0 erabiltzen du.

[braces adabakiak](../../../gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) eta [Base UI adabakiak](../../../gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) instalatutako mendekotasunak aldatzen dituzte. Jatorrizko oharrak eta adabakiak aplikatzeko fitxategiak emandako aplikazioa erreproduzitzeko kodearekin batera gordetzen dira.

### Egokitutako osagaiak eta baliabide grafikoak

Egokitzapenaren jatorria garrantzitsua da paketea bertsioen fitxategian agertzen ez bada ere. [Identitate-osagaien oharrek](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) kopiatutako kodea eta diseinu-erreferentziak bereizten dituzte. Web-oharrek mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet eta Vibra UI proiektuen tokiko oharrak eta shadcn/ui eta Spectrum UI erreferentziak biltzen dituzte. Intent UI Settings 06 konposizio-erreferentzia da.

[Vibra UI oharrak](../../../gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) egokitutako lau kontrol hartzen ditu. [Number Input](../../../gateway/pi-web/frontend/src/components/vibra/number-input.tsx) kontrolak zenbakiak kudeatzen ditu. [Task Progress](../../../gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) eta [Stage Progress](../../../gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) kontrolek firmware-eguneraketen aurrerapena erakusten dute. [Phone Input](../../../gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) kontrolak [tokiko formatua eta normalizazioa](../../../gateway/pi-web/frontend/src/components/identity/phone.ts) erabiltzen ditu. [Erabiltzaileen taulak](../../../gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) Team Directory-ren zutabe-antolaketa jarraitzen du, [diseinu-oharrek](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) diotenez.

[Vibra UI baldintzek](https://www.vibraui.com/legal/terms/) proiektuetan erabiltzea eta aldatzea onartzen dute, merkataritzako eta bezeroentzako lanetan ere bai. Multzoa liburutegi, txantiloi-bilduma edo erregistro gisa berrargitaratzea edo birsaltzea mugatzen dute. Ez dute berariaz arautzen hartzaileei egokitutako kodea AGPLren pean lizentziatzea.

Spectrum UIren [pasahitzaren sendotasunaren adibidea](https://ui.spectrumhq.in/docs/password-strength) lau zatien eredua izan zen. [Diseinu-erregistroan](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) ikusizko erreferentzia da. [Tokiko eremuak](../../../gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) Base UI Meter, InputGroup eta Lucide erabiltzen ditu [tokiko zxcvbn zenbateslearekin](../../../gateway/pi-web/frontend/src/lib/password-estimator.ts). [Spectrum UIren biltegi publikoko lizentzia](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE) erreferentzia gisa gordetzen da. Inbentarioak ez du eremu horretan Spectrum UI paketerik edo Pro txantiloirik identifikatzen.

Aplikazioak Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter eta Manrope darabiltza Fontsource bidez. Letra-tipo bakoitzaren fitxategiekin egile-eskubideen oharrak eta SIL Open Font License 1.1 gordetzen dira. Aldatutako letra-tipoak banatu aurretik izen erreserbatuak egiaztatzen dira. [Pictogrammers oharrak](../../../gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) ikonoen, letra-tipoen eta kodearen baldintzak bereizten ditu. Produktuen izenek, logotipoek eta pantaila-argazkiek bestelako eskubideak izan ditzakete.

### Nabigatzaileko deskargak eta mapak

[Hirugarrenen baliabideak deskargatzeko scriptak](../../../gateway/pi-web/get_vendor.sh) esptool-js lortzen du Web Serial-erako eta, exekuzio-baliabideetara mugatu ezean, vis-network topologia-maketarako. [Web-oharrek](../../frontend-notices.txt) banatutako multzoen oharrak eta paketeen testuak biltzen dituzte. [esptool-js mendekotasunen erregistroak](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) pako, tslib eta atob-lite jasotzen ditu. [vis-network erregistroak](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) vis-data, vis-util, Babel exekuzio-inguruneak, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject eta uuid ere jasotzen ditu.

MapLibre GL JS eta haren atzeko prozesuak software-oharrak dituzte. Maparen estiloak, lauzek, glifoek eta datuek egiletza aitortzeko baldintza propioak dituzte. OpenFreeMap Liberty geruzan hornitzailearen aipamena eta [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) eta [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) estekak gordetzen dira. OpenStreetMap datuak Open Database License lizentziapean daude. Cachean gorde, esportatu edo birbanatu aurretik benetako geruza eta hornitzailea egiaztatzen dira.

## Gatewaya, zerbitzaria eta tresnak

Gatewayak eta zerbitzariak Python ingurune bereiziak dituzte. [Zerbitzariaren eskakizunek](../../../server/api/requirements.txt), [BACnet-erako finkatutako bertsioak](../../../gateway/pi-service/bacnet-requirements.txt), hedapen-jarraibideek eta [identitatea baliozkotzeko eskakizunek](../../../server/keycloak/embedded_validation/requirements.txt) sarrera desberdinak zehazten dituzte. Python aurkibideak bertsioa, banaketaren izena, laburpena, frogak eta profila jasotzen ditu, garapenean edo baliozkotzean soilik erabiltzen diren mendekotasunak barne.

Paho MQTTk EPL 2.0 edo hiru klausulako BSD eskaintzen du. AsyncSSHk EPL 2.0 edo GPL 2. bertsioa edo geroagokoa eskaintzen du. Paramikok LGPL du eta Psycopg 2-k LGPL salbuespenekin. Python-eko esptool tresnak GPL 2. bertsioa edo geroagokoa du. JavaScript-eko esptool-js paketeak Apache 2.0 lizentzia propioa du. Wheel paketeetako jatorrizko liburutegiek eta datuek baldintza osagarriak izan ditzakete.

[BACnet zerbitzuak](../../../gateway/pi-service/bacnet_service.py) [Joel Benderren BACpypes3 0.1.0](https://github.com/JoelBender/BACpypes3) inportatzen du. [Argitaratutako metadatuek](https://pypi.org/project/bacpypes3/0.1.0/) MIT adierazten dute lizentzia-adierazpenean eta BSD sailkatzaile batean. [Arduradunarekiko eztabaidak](https://github.com/JoelBender/BACpypes3/discussions/212) baldintzak argitu gabe uzten ditu. Python aurkibideak bi adierazpenak gordetzen ditu. Egiletza aitortzeak ez du liburutegirako aparteko lizentziarik ematen. Banaketaren berrikuspenean daude ukitutako paketeak.

[Keycloak bertsioaren deskribatzaileak](../../../server/keycloak/release.json) jatorrizko zerbitzaria identifikatzen du. Keycloak-ek Apache 2.0 du. Java liburutegiak, Quarkus konpilazioaren emaitzak eta lizentzia propioak dituzten datu-baseen kontrolatzaileak ditu. Proiektuaren hornitzaileak eta jatorrizko exekuzio-inguruneak jatorri desberdinak dituzte. Birbanatutako ingurunearekin jatorrizko oharrak eta fitxategien metadatuak gordetzen dira.

Keycloak aurkibideak fitxategietako oharrak (`notice_ids`) eta erreferentzia osagarriak (`reference_ids`) bereizten ditu. Kontrolatzaileen JAR fitxategiak aztertzen dira PostgreSQL soilik erabili arren. Aztertutako banaketan [H2](https://h2database.com/html/license.html) (MPL 2.0 edo EPL 1.0), Microsoft JDBC (MIT), MariaDB Connector/J (LGPL-2.1-or-later) eta MySQL Connector/J (GPLv2, Universal FOSS Exception salbuespenarekin) ere badaude. Dagozkion erantzukizun-salbuespenak eransten dira. H2 oharraren adibidea aldatu gabeko H2 JAR bati dagokio.

## Sistema eragileak eta zerbitzuak

[Gatewayaren edukiontziak](../../../deploy/gateway/Dockerfile) Node.js bidez konpilatzen du eta Python exekutatzen du Debian gainean. [Raspberry Pi irudiak](../../../deploy/raspberry-pi/build-image.sh) Raspberry Pi OS darabil eta [zerbitzariaren edukiontziak](../../../deploy/server/Dockerfile) Ubuntu. Oinarrizko irudiak jarraibideetan aipatutakoez gain beste pakete eta firmware batzuk ditu.

| Arloa | Entregatuz gero kontuan hartu beharreko osagaiak |
| --- | --- |
| Zerbitzariaren datu-basea | PostgreSQL 16 estandarra, [PostgreSQL License](https://www.postgresql.org/about/licence/) lizentziapean, bai instalazio propioetan bai kudeatutako zerbitzuetan. |
| Tokiko biltegiratzea eta mezularitza | [SQLite](https://www.sqlite.org/copyright.html) eta Mosquitto. |
| Zerbitzaria eta identitatea | Nginx, OpenJDK, Keycloak, Smallstep CA eta CLI, Certbot, OpenSSL, OpenSSH, ziurtagiri-sortak, GnuPG eta curl. |
| Gatewaya eta ostalaria | Linux, Raspberry Pi firmwarea eta abio-fitxategiak, Python, pip, serieko eta D-Bus loturak, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, ordu-eremuen datuak eta artxibo-tresnak. |
| Konpilazioa eta automatizazioa | PlatformIO, konpilatzailearen eta SDKaren paketeak, Node.js, npm, Docker Compose eta GitHub Actions-eko checkout, setup-python, setup-node, upload-artifact eta download-artifact. |

PostgreSQLren edo haren dokumentazioaren kopia bakoitzarekin egile-eskubideen ohar osoa, baimena eta erantzukizun-salbuespenak ematen dira. [Plataformaren oharretan](../../platform-notices.txt) PostgreSQL 16 testuak `SYS-f8e9a00f1e2f` identifikatzailea du.

Plataformaren bildumak hautatutako jatorrizko erreferentzia-testuak ditu. Berrikuspen zehatzak, adabakiak, exekuzio-salbuespenak eta iturburu-kodearen betebeharrak emandako irudiaren araberakoak dira. Pakete bakoitzaren fitxategiak, hala nola `/usr/share/doc/<package>/copyright`, eta Java, Python eta beste inguruneetako lizentzia-direktorioak gordetzen dira.

Kanpoko zerbitzuetarako sarbidea, mapa-hornitzaileak, ziurtagiri-agintariak, GitHub Releases eta aukerako modelo-hornitzaileak barne, zerbitzu bakoitzaren baldintzek arautzen dute. Software-lizentziak ez du konturik, sarbide-kredentzialik edo hirugarrenen edukien gaineko eskubiderik ematen.
