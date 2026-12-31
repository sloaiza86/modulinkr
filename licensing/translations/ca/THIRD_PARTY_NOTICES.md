# Avisos de tercers

[Original en anglès](../../../THIRD_PARTY_NOTICES.md) · [Idiomes](../README.md)

ModuLinkr utilitza biblioteques, components adaptats, eines i serveis d’altres projectes. Els autors conserven els drets que els corresponen. La [llicència de ModuLinkr](LICENSING.md) no substitueix les condicions d’aquests materials.

El registre inclou l’arbre de codi i els elements declarats per a la compilació i el desplegament. Pot incloure eines, dependències condicionals o implementacions de referència. La revisió de la distribució indica les versions examinades, els límits de les proves i les comprovacions per a un lliurament real.

## Com es localitza un avís

Els índexs són fitxers de text separats per tabuladors. Es localitzen el paquet i la versió o el camí del fitxer i es busca cada identificador de `notice_ids` al fitxer d’avisos corresponent. Les fonts precedeixen el text i cada avís idèntic apareix un sol cop per fitxer. Es conserven la llengua i l’atribució originals. L’expressió de llicència d’origen pot indicar alternatives, condicions acumulatives o excepcions. Regeixen el text aplicable i les condicions específiques del fitxer.

| Component | Inventari | Llicències i reconeixements |
| --- | --- | --- |
| Node i ràdio del Gateway | [Biblioteques de PlatformIO](../../firmware.tsv) | [Biblioteques, lletra de la pantalla, marc de treball, SDK i entorn d’execució](../../firmware-notices.txt) |
| Tipus de lletra de la pantalla OLED | [Inventari de tipus](../../firmware-fonts.tsv) | [Avisos tipogràfics](../../firmware-notices.txt) |
| Aplicació web | [Versions fixades per npm](../../npm.tsv) · [Imatges, àudio i vídeo](../../frontend-media.tsv) | [Paquets, interfície adaptada, tipus de lletra, icones i paquets del navegador](../../frontend-notices.txt) |
| Python | [Distribucions per perfil](../../python.tsv) | [Paquets de Python i material de tercers inclòs](../../python-notices.txt) |
| Servidor d’identitat | [Fitxers de Keycloak i coordenades Maven](../../keycloak.tsv) | [Avisos de Keycloak i fitxers Java](../../keycloak-notices.txt) |
| Plataforma | [Elements del desplegament](#sistemes-operatius-i-serveis) | [Avisos seleccionats de serveis, execució i compilació](../../platform-notices.txt) |

Els índexs distingeixen les proves del fitxer, del projecte d’origen i de les metadades. `UNRESOLVED` indica proves insuficients o contradictòries. Es conserven els avisos originals de llicència, drets d’autor, atribució, modificacions i garantia aplicables, inclosos els que només consten al codi font o als paquets binaris d’origen.

## Node i ràdio del Gateway

El [node](../../../nodo/platformio.ini) i la [ràdio LoRa](../../../gateway/lora-radio/platformio.ini) utilitzen PlatformIO Espressif 32 i Arduino-ESP32. El nucli d’Arduino es regeix per l’LGPL. La [guia de drets d’autor d’ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) descriu la seva llicència Apache i les excepcions per component. Els avisos inclouen referències a FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, la integració de LittleFS d’Espressif i la GCC Runtime Library Exception. La llicència de plataforma per si sola no determina les condicions de la imatge de microprogramari enllaçada.

| Element | Ús i condicions específiques |
| --- | --- |
| M5Atom i M5-LoRaWAN-RAK | Suport del node. Es conserven els avisos MIT i els propis de la implementació FFT i de M5Timer (LGPL-2.1-or-later) dins de M5Atom. |
| M5Stack TinyGSM, EspSoftwareSerial i ghostl | La configuració del node remet a la variant de TinyGSM de M5Stack (LGPLv3). EspSoftwareSerial i la seva dependència ghostl utilitzen LGPL-2.1-or-later. Es comproven els objectes realment enllaçats. |
| PubSubClient i ArduinoJson | Biblioteques MQTT i JSON sota MIT. |
| FastLED | La biblioteca principal usa MIT. El fitxer inclou controladors addicionals, ArduinoJson, cq_kernel, KISS FFT i altre codi amb avisos propis. L’efecte opcional Animartrix usa [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). La seva presència al fitxer no acredita que el node el faci servir. |
| RadioLib i ThingPulse OLED | Biblioteques de ràdio i pantalla sota MIT. RadioLib també conté microprogramari i pedaços amb avisos de Semtech. |
| Misc Fixed 6×10 | La ràdio LoRa utilitza [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) per als textos i les contrasenyes de l’OLED. La capçalera del BDF declara el tipus de domini públic. Els glifs es converteixen internament en columnes amb l’espaiat ajustat. L’[avís de microprogramari](../../firmware-notices.txt) conserva la declaració original sota `FW-9b1117cb52ce`. |
| Arimo | En aquesta distribució la pantalla OLED de la ràdio del Gateway utilitza per a xifres grans i codis mapes de bits derivats d’[Arimo](https://github.com/googlefonts/Arimo). El tipus de lletra i les taules convertides conserven la [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) en distribucions de codi obert i comercials. |

Cada distribució amb el tipus de lletra o les taules inclou els avisos de drets d’autor d’Arimo i l’OFL íntegra. Els [avisos de microprogramari](../../firmware-notices.txt) els reprodueixen sota `FW-6fbe364a67f5`. L’OFL s’aplica al material tipogràfic. El microprogramari propi de ModuLinkr conserva la llicència de programari corresponent.

La [política de RAK3172-E](../../../gateway/pi-service/rak_policy.json) identifica la imatge RUI3 de RAKwireless i el carregador per ubicació i empremta. Les dades de baixada no atorguen permís de redistribució. S’aplica el mateix criteri al microprogramari de fabricants de mòduls i als binaris d’SDK privatius.

## Aplicació web

El [manifest](../../../gateway/pi-web/frontend/package.json) i el [fitxer de versions fixades](../../../gateway/pi-web/frontend/package-lock.json) descriuen les relacions entre paquets, inclosos React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts i zxcvbn-ts. Els avisos web apleguen textos de paquets, atribucions de diccionaris i dades i material incorporat al marge d’npm. Alguns paquets distingeixen entre condicions de codi i dades, com els diccionaris de zxcvbn i les dades de Can I Use a `caniuse-lite`. Lightning CSS utilitza MPL 2.0.

El [pedaç de braces](../../../gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) i el [pedaç de Base UI](../../../gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) modifiquen dependències instal·lades. Es conserven els avisos originals i els fitxers per aplicar els pedaços amb el codi que permet reproduir l’aplicació lliurada.

### Components adaptats i recursos gràfics

Cal tenir en compte l’origen de cada adaptació encara que el paquet no figuri entre les versions fixades. Les [notes dels components d’identitat](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) distingeixen el codi copiat de les referències de disseny. Els avisos web apleguen els avisos locals de mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet i Vibra UI, amb referències a shadcn/ui i Spectrum UI. Intent UI Settings 06 consta com a referència de composició.

L’[avís de Vibra UI](../../../gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) cobreix quatre controls adaptats. [Number Input](../../../gateway/pi-web/frontend/src/components/vibra/number-input.tsx) gestiona valors numèrics. [Task Progress](../../../gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) i [Stage Progress](../../../gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) mostren el progrés de les actualitzacions de microprogramari. [Phone Input](../../../gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) utilitza [format i normalització locals](../../../gateway/pi-web/frontend/src/components/identity/phone.ts). La [taula d’usuaris](../../../gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) segueix la distribució de columnes de Team Directory documentada a les [notes de disseny](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt).

Les [condicions de Vibra UI](https://www.vibraui.com/legal/terms/) permeten l’ús i la modificació en projectes, inclosos els comercials i per a clients, i restringeixen la republicació o revenda del conjunt com a biblioteca, col·lecció de plantilles o registre. No tracten expressament l’atorgament als destinataris d’una llicència AGPL sobre el codi adaptat.

L’[exemple de seguretat de contrasenyes](https://ui.spectrumhq.in/docs/password-strength) de Spectrum UI va inspirar els quatre segments. El [registre de disseny](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) l’identifica com a referència visual. El [camp local](../../../gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) utilitza Base UI Meter, InputGroup i Lucide amb un [estimador zxcvbn local](../../../gateway/pi-web/frontend/src/lib/password-estimator.ts). Es conserva com a referència la [llicència del repositori públic de Spectrum UI](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE). L’inventari no identifica en aquest camp cap paquet de Spectrum UI ni plantilla Pro.

L’aplicació utilitza Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter i Manrope mitjançant Fontsource. Amb els fitxers de cada tipus de lletra es conserven els avisos de drets d’autor i la SIL Open Font License 1.1. Abans de distribuir tipus modificats es comproven els noms reservats. L’[avís de Pictogrammers](../../../gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) distingeix entre icones, tipus de lletra i codi. Els noms de productes, logotips i captures poden estar subjectes a altres drets.

### Baixades del navegador i mapes

L’[script de baixada de tercers](../../../gateway/pi-web/get_vendor.sh) obté esptool-js per a Web Serial i, tret que es limiti a recursos d’execució, vis-network per a la maqueta de topologia. Els [avisos web](../../frontend-notices.txt) inclouen els avisos dels paquets distribuïts i textos relacionats. El [registre de dependències d’esptool-js](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) identifica pako, tslib i atob-lite. El [registre de vis-network](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) també inclou vis-data, vis-util, entorns d’execució de Babel, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject i uuid.

MapLibre GL JS i el procés en segon pla tenen avisos de programari. L’estil, les tessel·les, els glifs i les dades del mapa tenen requisits d’atribució propis. Per a OpenFreeMap Liberty es conserven l’atribució del proveïdor i els enllaços a [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) i [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Les dades d’OpenStreetMap s’ofereixen sota l’Open Database License. Abans de desar-les a la memòria cau, exportar-les o redistribuir-les es verifiquen la capa i el proveïdor reals.

## Gateway, servidor i eines

El Gateway i el servidor usen entorns Python independents. Els [requisits del servidor](../../../server/api/requirements.txt), la [versió fixada per a BACnet](../../../gateway/pi-service/bacnet-requirements.txt), les instruccions de desplegament i els [requisits de validació d’identitat](../../../server/keycloak/embedded_validation/requirements.txt) defineixen entrades diferents. L’índex de Python registra versió, nom de distribució, empremta, proves i perfil, incloses les dependències exclusives de desenvolupament o validació.

Paho MQTT ofereix EPL 2.0 o BSD de tres clàusules. AsyncSSH ofereix EPL 2.0 o GPL versió 2 o posterior. Paramiko usa LGPL i Psycopg 2 usa LGPL amb excepcions. L’eina esptool de Python utilitza GPL versió 2 o posterior. El paquet JavaScript esptool-js té llicència Apache 2.0 pròpia. Les biblioteques natives i les dades dels paquets wheel poden tenir condicions addicionals.

El [servei BACnet](../../../gateway/pi-service/bacnet_service.py) importa [BACpypes3 0.1.0 de Joel Bender](https://github.com/JoelBender/BACpypes3). Les [metadades publicades](https://pypi.org/project/bacpypes3/0.1.0/) indiquen MIT a l’expressió de llicència i BSD en un classificador. El [debat amb el responsable](https://github.com/JoelBender/BACpypes3/discussions/212) deixa les condicions sense resoldre. L’índex de Python conserva totes dues declaracions. Aquesta atribució no atorga cap altra llicència sobre la biblioteca. La revisió de la distribució identifica els paquets afectats.

El [descriptor de versió de Keycloak](../../../server/keycloak/release.json) identifica el servidor d’origen. Keycloak usa Apache 2.0. Inclou biblioteques Java, productes de compilació de Quarkus i controladors de bases de dades amb llicències pròpies. El proveïdor específic del projecte i l’entorn d’execució original tenen orígens diferents. Es conserven els avisos originals i les metadades dels fitxers amb cada entorn redistribuït.

L’índex de Keycloak separa els avisos dels fitxers (`notice_ids`) de les referències complementàries (`reference_ids`). S’inspeccionen els JAR dels controladors encara que només es faci servir PostgreSQL. La distribució examinada també inclou [H2](https://h2database.com/html/license.html) (MPL 2.0 o EPL 1.0), Microsoft JDBC (MIT), MariaDB Connector/J (LGPL-2.1-or-later) i MySQL Connector/J (GPLv2 amb Universal FOSS Exception). S’inclouen les exempcions de responsabilitat pertinents. L’exemple d’avís d’H2 s’aplica a un JAR d’H2 sense modificar.

## Sistemes operatius i serveis

El [contenidor del Gateway](../../../deploy/gateway/Dockerfile) compila amb Node.js i executa Python sobre Debian. La [imatge per a Raspberry Pi](../../../deploy/raspberry-pi/build-image.sh) utilitza Raspberry Pi OS i el [contenidor del servidor](../../../deploy/server/Dockerfile) usa Ubuntu. Una imatge base inclou paquets i microprogramari addicionals als que indiquen les instruccions de construcció.

| Àrea | Components que cal tenir en compte quan es lliuren |
| --- | --- |
| Base de dades del servidor | PostgreSQL 16 estàndard amb [PostgreSQL License](https://www.postgresql.org/about/licence/), tant en instal·lacions pròpies com en serveis gestionats. |
| Emmagatzematge local i missatgeria | [SQLite](https://www.sqlite.org/copyright.html) i Mosquitto. |
| Servidor i identitat | Nginx, OpenJDK, Keycloak, Smallstep CA i CLI, Certbot, OpenSSL, OpenSSH, paquets de certificats, GnuPG i curl. |
| Gateway i equip amfitrió | Linux, microprogramari i fitxers d’arrencada de Raspberry Pi, Python, pip, interfícies sèrie i D-Bus, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, dades de fusos horaris i utilitats d’arxiu. |
| Compilació i automatització | PlatformIO, paquets del compilador i SDK, Node.js, npm, Docker Compose i les accions de GitHub checkout, setup-python, setup-node, upload-artifact i download-artifact. |

Amb cada còpia de PostgreSQL o la seva documentació s’inclouen l’avís de drets d’autor complet, l’autorització i les exempcions de responsabilitat. Els [avisos de plataforma](../../platform-notices.txt) contenen el text de PostgreSQL 16 sota `SYS-f8e9a00f1e2f`.

La col·lecció de plataforma aplega textos de referència seleccionats dels projectes originals. Les revisions exactes, els pedaços, les excepcions de l’entorn d’execució i les obligacions sobre el codi font depenen de la imatge lliurada. Es conserven els fitxers de cada paquet, com ara `/usr/share/doc/<package>/copyright`, i els directoris de llicències de Java, Python i altres entorns.

L’accés a serveis externs, inclosos proveïdors de mapes, autoritats de certificació, GitHub Releases i proveïdors opcionals de models, es regeix per les condicions de cada servei. La llicència de programari no inclou comptes, credencials d’accés ni drets sobre continguts de tercers.
