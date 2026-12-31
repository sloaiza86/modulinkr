# Avisi de tresaus

[Originau en anglés](../../../THIRD_PARTY_NOTICES.md) · [Lengües](../README.md)

ModuLinkr emplegue bibliotèques, components adaptadi, esturments e servicis de d’auti projèctes. Es autors consèrven es drets que les corresponen. Era [licéncia de ModuLinkr](LICENSING.md) non substituís es condicions d’aguesti materiaus.

Eth registre includís er arbe de còdi e es elements declaradi entara compilacion e eth desplegament. Pòt includir esturments, dependéncies condicionaus o implementacions de referéncia. Era revision dera distribucion indique es versions examinades, es limits des pròves e es verificacions entà un liurament reau.

## Com localizar un avís

Es indèxs son fichèrs de tèxte separadi per tabuladors. Se localize eth paquet e era version o eth camin deth fichèr e se cèrque cada identificador de `notice_ids` en fichèr d’avisi corresponent. Es hònts van abans deth tèxte e cada avís identic apareish un solet còp per fichèr. Se consèrven era lengua e era atribucion originaus. Era expression de licéncia d’origina pòt indicar alternatives, condicions acumulatives o excepcions. Regissen eth tèxte aplicable e es condicions especifiques deth fichèr.

| Component | Inventari | Licéncies e arreconeishements |
| --- | --- | --- |
| Node e ràdio deth Gateway | [Bibliotèques de PlatformIO](../../firmware.tsv) | [Bibliotèques, letra dera pantalha, marc de trabalh, SDK e entorn d’execucion](../../firmware-notices.txt) |
| Tipes de letra dera pantalha OLED | [Inventari de tipes](../../firmware-fonts.tsv) | [Avisi tipografics](../../firmware-notices.txt) |
| Aplicacion web | [Versions fixades per npm](../../npm.tsv) · [Imatges, àudio e vidèo](../../frontend-media.tsv) | [Paquets, interfície adaptada, tipes de letra, icònes e paquets deth navegador](../../frontend-notices.txt) |
| Python | [Distribucions per perfil](../../python.tsv) | [Paquets de Python e materiau de tresaus includit](../../python-notices.txt) |
| Servidor d’identitat | [Fichèrs de Keycloak e coordenades Maven](../../keycloak.tsv) | [Avisi de Keycloak e fichèrs Java](../../keycloak-notices.txt) |
| Plataforma | [Elements deth desplegament](#sistèmes-operatius-e-servicis) | [Avisi seleccionadi de servicis, execucion e compilacion](../../platform-notices.txt) |

Es indèxs distinguissen es pròves deth fichèr, deth projècte d’origina e des metadonades. `UNRESOLVED` indique pròves insufisentes o contradictòries. Se consèrven es avisi originaus de licéncia, drets d’autor, atribucion, modificacions e garantia aplicables, includidi es que sonque consten en còdi hònt o enes paquets binaris d’origina.

## Node e ràdio deth Gateway

Eth [node](../../../nodo/platformio.ini) e era [ràdio LoRa](../../../gateway/lora-radio/platformio.ini) empleguen PlatformIO Espressif 32 e Arduino-ESP32. Eth nuclèu d’Arduino se regís pera LGPL. Era [guida de drets d’autor d’ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) descriu era sua licéncia Apache e es excepcions per component. Es avisi includissen referéncies a FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, era integracion de LittleFS d’Espressif e era GCC Runtime Library Exception. Era licéncia dera plataforma per era soleta non determine es condicions dera imatge de firmware ligada.

| Element | Usatge e condicions especifiques |
| --- | --- |
| M5Atom e M5-LoRaWAN-RAK | Supòrt deth node. Se consèrven es avisi MIT e es pròpris dera implementacion FFT e de M5Timer (LGPL-2.1-or-later) laguens de M5Atom. |
| M5Stack TinyGSM, EspSoftwareSerial e ghostl | Era configuracion deth node remet ara varianta de TinyGSM de M5Stack (LGPLv3). EspSoftwareSerial e era sua dependéncia ghostl empleguen LGPL-2.1-or-later. Se verifiquen es objèctes reaument ligadi. |
| PubSubClient e ArduinoJson | Bibliotèques MQTT e JSON jos MIT. |
| FastLED | Era bibliotèca principau emplegue MIT. Eth fichèr includís controladors addicionaus, ArduinoJson, cq_kernel, KISS FFT e d’aute còdi damb avisi pròpris. Er efècte opcionau Animartrix emplegue [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). Era sua preséncia en fichèr non pròve qu’eth node l’emplegue. |
| RadioLib e ThingPulse OLED | Bibliotèques de ràdio e pantalha jos MIT. RadioLib conten tanben firmware e pedaçi damb avisi de Semtech. |
| Misc Fixed 6×10 | Era ràdio LoRa emplegue [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) entàs tèxtes e es contrasenhes dera OLED. Era capsèra deth BDF declare eth tipe de domeni public. Es glifs se convertissen internament en colomnes damb er espaci ajustat. Er [avís de firmware](../../firmware-notices.txt) consèrve era declaracion originau jos `FW-9b1117cb52ce`. |
| Arimo | En aguesta distribucion era pantalha OLED dera ràdio deth Gateway emplegue entà chifres granes e còdis mapes de bits derivadi d’[Arimo](https://github.com/googlefonts/Arimo). Eth tipe de letra e es taules convertides consèrven era [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) en distribucions de còdi dubèrt e comerciaus. |

Cada distribucion damb eth tipe de letra o es taules includís es avisi de drets d’autor d’Arimo e era OFL intègra. Es [avisi de firmware](../../firmware-notices.txt) les reprodusissen jos `FW-6fbe364a67f5`. Era OFL s’aplique ath materiau tipografic. Eth firmware pròpri de ModuLinkr consèrve era licéncia de logiciau corresponenta.

Era [politica de RAK3172-E](../../../gateway/pi-service/rak_policy.json) identifique era imatge RUI3 de RAKwireless e eth cargador per ubicacion e emprenta. Es donades de descarga non autregen permís de redistribucion. S’aplique eth madeish critèri ath firmware de fabricants de moduls e as binaris d’SDK privatius.

## Aplicacion web

Eth [manifèst](../../../gateway/pi-web/frontend/package.json) e eth [fichèr de versions fixades](../../../gateway/pi-web/frontend/package-lock.json) descriuen es relacions entre paquets, includidi React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts e zxcvbn-ts. Es avisi web amassen tèxtes de paquets, atribucions de diccionaris e donades e materiau incorporat dehòra de npm. Bèri paquets distinguissen entre condicions de còdi e de donades, coma es diccionaris de zxcvbn e es donades de Can I Use en `caniuse-lite`. Lightning CSS emplegue MPL 2.0.

Eth [pedaç de braces](../../../gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) e eth [pedaç de Base UI](../../../gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) modifiquen dependéncies installades. Se consèrven es avisi originaus e es fichèrs entà aplicar es pedaçi damb eth còdi que permet reprodusir era aplicacion liurada.

### Components adaptadi e recorsi grafics

Cau tier en compde era origina de cada adaptacion encara qu’eth paquet non figure entre es versions fixades. Es [nòtes des components d’identitat](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) distinguissen eth còdi copiat des referéncies de dessenh. Es avisi web amassen es avisi locaus de mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet e Vibra UI, damb referéncies a shadcn/ui e Spectrum UI. Intent UI Settings 06 figure coma referéncia de composicion.

Er [avís de Vibra UI](../../../gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) capère quate contròls adaptadi. [Number Input](../../../gateway/pi-web/frontend/src/components/vibra/number-input.tsx) gestione valors numerics. [Task Progress](../../../gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) e [Stage Progress](../../../gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) mòstren eth progrès des actualizacions de firmware. [Phone Input](../../../gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) emplegue [format e normalizacion locaus](../../../gateway/pi-web/frontend/src/components/identity/phone.ts). Era [taula d’usatgèrs](../../../gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) seguís era distribucion de colomnes de Team Directory documentada enes [nòtes de dessenh](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt).

Es [condicions de Vibra UI](https://www.vibraui.com/legal/terms/) permeten er usatge e era modificacion en projèctes, includidi es comerciaus e entà clients, e restrenhissen era republicacion o revenda deth conjunt coma bibliotèca, colleccion de modèls o registre. Non tracten exprèssament er autrejament as destinataris d’ua licéncia AGPL sus eth còdi adaptat.

Er [exemple de seguretat de contrasenhes](https://ui.spectrumhq.in/docs/password-strength) de Spectrum UI inspirèc es quate segments. Eth [registre de dessenh](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) l’identifique coma referéncia visuau. Eth [camp locau](../../../gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) emplegue Base UI Meter, InputGroup e Lucide damb un [estimador zxcvbn locau](../../../gateway/pi-web/frontend/src/lib/password-estimator.ts). Se consèrve coma referéncia era [licéncia deth depòsit public de Spectrum UI](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE). Er inventari non identifique en aguest camp cap paquet de Spectrum UI ne modèl Pro.

Era aplicacion emplegue Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter e Manrope mejançant Fontsource. Damb es fichèrs de cada tipe de letra se consèrven es avisi de drets d’autor e era SIL Open Font License 1.1. Abans de distribuir tipes modificadi se verifiquen es nòms reservadi. Er [avís de Pictogrammers](../../../gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) distinguís entre icònes, tipes de letra e còdi. Es nòms de productes, logotips e captures pòden èster subjèctes a d’auti drets.

### Descargues deth navegador e mapes

Er [script de descarga de tresaus](../../../gateway/pi-web/get_vendor.sh) obten esptool-js entà Web Serial e, exceptat que se limite a recorsi d’execucion, vis-network entara maqueta de topologia. Es [avisi web](../../frontend-notices.txt) includissen es avisi des paquets distribuïdi e tèxtes restacadi. Eth [registre de dependéncies d’esptool-js](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) identifique pako, tslib e atob-lite. Eth [registre de vis-network](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) includís tanben vis-data, vis-util, entorns d’execucion de Babel, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject e uuid.

MapLibre GL JS e eth sòn procès en dusau plan an avisi de logiciau. Er estil, es tessèlles, es glifs e es donades deth mapa an requisits pròpris d’atribucion. Entà OpenFreeMap Liberty se consèrven era atribucion deth provedidor e es ligams a [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) e [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Es donades d’OpenStreetMap s’aufrissen jos era Open Database License. Abans de sauvar-les ena memòria amagada, exportar-les o redistribuir-les se verifiquen era capa e eth provedidor reaus.

## Gateway, servidor e esturments

Eth Gateway e eth servidor empleguen entorns Python independents. Es [requisits deth servidor](../../../server/api/requirements.txt), era [version fixada entà BACnet](../../../gateway/pi-service/bacnet-requirements.txt), es instruccions de desplegament e es [requisits de validacion d’identitat](../../../server/keycloak/embedded_validation/requirements.txt) definissen entrades diferentes. Er indèx de Python registre version, nòm de distribucion, emprenta, pròves e perfil, includides es dependéncies exclusives de desvolopament o validacion.

Paho MQTT aufrís EPL 2.0 o BSD de tres clausules. AsyncSSH aufrís EPL 2.0 o GPL version 2 o posteriora. Paramiko emplegue LGPL e Psycopg 2 emplegue LGPL damb excepcions. Er esturment esptool de Python emplegue GPL version 2 o posteriora. Eth paquet JavaScript esptool-js a licéncia Apache 2.0 pròpria. Es bibliotèques natives e es donades des paquets wheel pòden auer condicions addicionaus.

Eth [servici BACnet](../../../gateway/pi-service/bacnet_service.py) impòrte [BACpypes3 0.1.0 de Joel Bender](https://github.com/JoelBender/BACpypes3). Es [metadonades publicades](https://pypi.org/project/bacpypes3/0.1.0/) indiquen MIT ena expression de licéncia e BSD en un classificador. Eth [debat damb eth responsable](https://github.com/JoelBender/BACpypes3/discussions/212) dèishe es condicions sense resòlver. Er indèx de Python consèrve es dues declaracions. Aguesta atribucion non autrege cap auta licéncia sus era bibliotèca. Era revision dera distribucion identifique es paquets afectadi.

Eth [descriptor de version de Keycloak](../../../server/keycloak/release.json) identifique eth servidor d’origina. Keycloak emplegue Apache 2.0. Includís bibliotèques Java, resultats de compilacion de Quarkus e controladors de bases de donades damb licéncies pròpries. Eth provedidor especific deth projècte e er entorn d’execucion originau an origines diferentes. Se consèrven es avisi originaus e es metadonades des fichèrs damb cada entorn redistribuït.

Er indèx de Keycloak separe es avisi des fichèrs (`notice_ids`) des referéncies complementàries (`reference_ids`). S’examinen es JAR des controladors encara que sonque s’emplegue PostgreSQL. Era distribucion examinada tanben includís [H2](https://h2database.com/html/license.html) (MPL 2.0 o EPL 1.0), Microsoft JDBC (MIT), MariaDB Connector/J (LGPL-2.1-or-later) e MySQL Connector/J (GPLv2 damb Universal FOSS Exception). S’includissen es exempcions de responsabilitat pertinentes. Er exemple d’avís d’H2 s’aplique a un JAR d’H2 sense modificar.

## Sistèmes operatius e servicis

Eth [contenidor deth Gateway](../../../deploy/gateway/Dockerfile) compile damb Node.js e execute Python sus Debian. Era [imatge entà Raspberry Pi](../../../deploy/raspberry-pi/build-image.sh) emplegue Raspberry Pi OS e eth [contenidor deth servidor](../../../deploy/server/Dockerfile) emplegue Ubuntu. Ua imatge basa includís paquets e firmware addicionaus as qu’indiquen es instruccions de construccion.

| Airau | Components que cau tier en compde quan se liuren |
| --- | --- |
| Basa de donades deth servidor | PostgreSQL 16 estandard damb [PostgreSQL License](https://www.postgresql.org/about/licence/), autant en installacions pròpries coma en servicis gestionadi. |
| Emmagazematge locau e messatgeria | [SQLite](https://www.sqlite.org/copyright.html) e Mosquitto. |
| Servidor e identitat | Nginx, OpenJDK, Keycloak, Smallstep CA e CLI, Certbot, OpenSSL, OpenSSH, paquets de certificats, GnuPG e curl. |
| Gateway e equip anfitrion | Linux, firmware e fichèrs d’aviada de Raspberry Pi, Python, pip, interfícies sèrie e D-Bus, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, donades de husi oraris e utilitats d’archiu. |
| Compilacion e automatizacion | PlatformIO, paquets deth compilador e SDK, Node.js, npm, Docker Compose e es accions de GitHub checkout, setup-python, setup-node, upload-artifact e download-artifact. |

Damb cada còpia de PostgreSQL o dera sua documentacion s’includissen er avís de drets d’autor complèt, era autorizacion e es exempcions de responsabilitat. Es [avisi de plataforma](../../platform-notices.txt) contien eth tèxte de PostgreSQL 16 jos `SYS-f8e9a00f1e2f`.

Era colleccion de plataforma amasse tèxtes de referéncia seleccionadi des projèctes originaus. Es revisions exactes, es pedaçi, es excepcions der entorn d’execucion e es obligacions sus eth còdi hònt depenen dera imatge liurada. Se consèrven es fichèrs de cada paquet, coma `/usr/share/doc/<package>/copyright`, e es repertòris de licéncies de Java, Python e d’auti entorns.

Er accès a servicis extèrns, includidi provedidors de mapes, autoritats de certificacion, GitHub Releases e provedidors opcionaus de modèls, se regís pes condicions de cada servici. Era licéncia de logiciau non includís compdes, credenciaus d’accès ne drets sus contenguts de tresaus.
