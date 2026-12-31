# ModuLinkr abian jartzea

## 1. Instalazio berria hasi

Gatewaya instalatutakoan, hasi konfigurazioa Zerbitzari berri bat instalatzeko edo lehendik dagoen bat lotzeko.

### Hasi aurretik

| Ekipoa | Baldintza |
| --- | --- |
| Gateway | Gatewaya piztuta eta laguntzailea nabigatzailean irekita. |
| Raspberry Pi | LoRa irratiaren pantaila edo HDMI monitorea kodea irakurtzeko. TLS hatz-marka egiaztatzeko, erabili HDMI kontsola edo beste erreferentzia independente eta fidagarri bat. |
| Zerbitzari berria | Helburuko ekipoaren kontsolarako sarbidea, SSH ostalariaren identitatea egiaztatzeko. |

[Instalatu ModuLinkr Raspberry Pian](../installation/eu.md#chapter-3)

### Aukeratu hizkuntza eta jarraitu

1. Hautatu hizkuntza eta aukeratu **Hasi instalazio berria**.
2. Irakurri **ModuLinkr-en lizentzia** ataleko informazioa eta sakatu **Jarraitu**.

<!-- screen:setup-entry | Hizkuntza aukeratzea eta instalazio bat hasteko edo leheneratzeko aukerak -->

- [Gatewayaren konexioa egiaztatu](#chapter-3)
- [Konfigurazio-kodea eskuratu eta konfiguratu LoRa](#chapter-4)
- [Zerbitzaria nola instalatu aukeratu](#chapter-5)

### Babeskopia baduzu

[Babeskopia batetik leheneratu](#chapter-2)

## 2. Babeskopia batetik leheneratu

> **Garrantzitsua**
>
> Leheneratzeak Gatewayaren datuak ordezten ditu ekipo hori soilik aukeratzen baduzu, edo Gatewayaren eta Zerbitzariaren datuak biak aukeratzen badituzu. Berretsi aurretik egiaztatu jatorria, data, bertsioa eta helburua. Kopia zifratuta badago, prestatu pasahitza. Zerbitzaria leheneratzeko, bereizita gordetako berreskuratze-hatz-marka ere behar da. Hori Gatewayaren TLS hatz-markaren eta Zerbitzariaren SSH gakoaren hatz-markaren desberdina da. Biltegiratzeko SFTP erabiltzen baduzu, haren SSH hatz-markak biltegiratze-helburua identifikatzen du eta bereiz egiaztatu behar da.

Leheneratu edo ekipoen konexioa berreskuratu aurretik, identifikatu LoRa irratia eta nodo bakoitzaren oinarria. Egiaztatu haien irratiek eta antenek kopiaren banda onartzen dutela. Ezin badituzu identifikatu edo banda bat ez badator, gelditu berreskuratzea.

Zerbitzariaren berreskuratze-hatz-markak haren sinadura-gako publikoa identifikatzen du. 64 karaktere hamaseitar ditu (SHA-256). Edozein kopiarako, automatikoa barne, erabili hura sortzean indarrean zegoen hatz-marka. Erreferentzia fidagarririk ez baduzu, ez berretsi leheneratzea.

### Ireki leheneratzeko laguntzailea

Hautatu hizkuntza eta aukeratu **Leheneratu babeskopia batetik**. Irakurri **ModuLinkr-en lizentzia** ataleko informazioa eta sakatu **Jarraitu**.

### Egiaztatu eta leheneratu babeskopiak

1. [Gatewayaren konexioa egiaztatu](#chapter-3) eta [Konfigurazio-kodea eskuratu eta konfiguratu LoRa](#chapter-4) ataletako urratsak amaitutakoan, aukeratu **Gatewaya soilik** edo **Gatewaya eta zerbitzaria**.
2. Prestatu Gatewayaren kopia eta, bi ekipoak leheneratzen badituzu, Zerbitzariarena ere bai. Kopia bakoitzerako hautatu **Fitxategia** edo **Sareko biltegiratzea**.
   - Sareko biltegiratzean, helburua gordeta badago, aukeratu kopia bat zerrendatik. Gordeta ez badago, sartu haren datuak, sakatu **Bilatu babeskopiak** eta aukeratu kopia.
   - Sakatu **Egiaztatu babeskopia**. Pasahitza eskatzen badu, sartu eta sakatu berriro **Egiaztatu babeskopia**.
   - Egiaztatu agertzen den data eta erabili kopiatik gordetako datuak ekipoa eta bertsioa identifikatzeko.
3. Kopiak egiaztatuta daudenean, sakatu **Jarraitu**. **Zerbitzariaren instalazio mota** eremuan aukeratu jatorrizko instalazio mota eta **SSHrako ostalari-izena edo IP helbidea** eremuan sartu SSH helmuga. Konfiguratu sarbidea [SSH sarbidea egiaztatu](#chapter-7) atalaren arabera, Gatewaya bakarrik nahiz biak leheneratu.
4. **Zerbitzariaren ostalari-izena edo IP helbidea** eremuan sartu Zerbitzariaren helbidea.
   - Zerbitzaria leheneratzeko, erabili kopia sortzean zuen helbidea eta sartu **Zerbitzariaren babeskopiaren hatz-marka** eremuan bereizita gordetako 64 karaktereak.
   - Gatewaya ordeztean, mantendu aurreko HTTPS helbidea laguntzaileak hala eskatzen badu.
   - Zerbitzaria leheneratzeko, egiaztatu haren bertsioa kopiaren bertsioarekin bat datorrela. Erabili bertsio bereko instalatzaile bat.
5. Sakatu **Leheneratu**, berrikusi esparrua eta eragina, eta berretsi elkarrizketan **Leheneratu** sakatuta zuzenak badira bakarrik. Biak leheneratzean, lehenik Zerbitzaria eta gero Gatewaya leheneratzen dira. Gatewaya bakarrik leheneratzean, dagoen Zerbitzariarekin lotzen da haren datuak ordeztu gabe.

Ekipoak berreskuratzeko pantaila agertzen bada, sakatu **Egiaztatu erregistroa**. Ezin bada egiaztatu, laguntzaileak **Eman berriro alta gailuei** aukera eskaintzen du. Aukera horrek kredentzial berriak sortzen ditu eta fitxak eta historia gordetzen ditu. Berrikusi eragina berretsi aurretik. Konexioak etenda daude fasea amaitu arte. Konexioa galtzen bada, egiaztatu egoera errepikatu aurretik. Berrikusi integrazioak erabiltzailearen eskuliburuko [Babeskopiak sortu eta leheneratu](../manual/eu.md#chapter-17) atalaren arabera.

<!-- screen:setup-recovery | Babeskopiaren irismena eta jatorria hautatzea berreskuratzeko laguntzailean -->

## 3. Gatewayaren konexioa egiaztatu

Laguntzaileak plataforma, helbidea eta sarearen egoera erakusten ditu. Docker Compose erabiltzen baduzu, egiaztatu sarea eta USB sarbidea ostalarian.

Raspberry Pian, LoRa irratiaren pantailak berreskuratzeko sarbide-puntuaren datuak erakusten baditu, konektatu ordenagailua Wi-Fi sare horretara adierazitako gakoarekin eta ireki pantailan ageri den helbidea. **Berreskuratu Wi-Fi konexioa** atalean sartu helburuko sarearen datuak **Wi-Fi sarearen izena** eta **Sarearen pasahitza** eremuetan eta sakatu **Konektatu sarera**. Sarbide-puntuko konexioa eten daiteke. Konektatu berriro ordenagailua helburuko sarera, ireki Gatewayak adierazitako helbidea eta egiaztatu egoera.

<!-- screen:setup-gateway | Gatewayaren helbidea eta sarearen egoera laguntzailean -->

[Konfigurazio-kodea eskuratu eta konfiguratu LoRa](#chapter-4)

## 4. Konfigurazio-kodea eskuratu eta konfiguratu LoRa

Konfigurazio-kodeak zortzi digitu ditu, 15 minutu irauten du eta erabiltzean edo sei saiakera okerren ondoren baliogabetzen da. Ez da bi urratseko egiaztapen-kodea edo pasahitza.

### Raspberry Pi

LoRa irratiaren pantailan IP helbidea eta konfigurazio-kodea ikus ditzakezu. Raspberry Piaren HDMI kontsolak TLS hatz-marka ere erakusten du, bi datu horiez gain. Bi kasuetan irratia behar da LoRa bidez komunikatzeko.

Bilatu Raspberry Pia bideratzailearen DHCP bezeroen zerrendan. Egiaztatu IPv4 helbidea bat datorrela erreserbatutakoarekin edo sareko administratzaileak emandakoarekin. Sare bereko ekipo batean, ireki helbide hori HTTPS bidez, amaieran `/setup` jarrita.

> IP helbideak Gatewaya aurkitzen laguntzen du. Firmwarea idazteko baimena eman edo kodea sartu aurretik, alderatu TLS hatz-marka HDMI kontsolakoarekin edo Gateway beraren beste erreferentzia independente eta fidagarri batekin. Ezin baduzu egiaztatu edo bat ez badatoz, ez jarraitu.

<!-- figure:07 | IP helbidea eta zortzi digituko konfigurazio-kodea LoRa irratiaren pantailan -->

### Docker Compose

Docker Compose erabiltzen baduzu, kontsultatu kodea eta `TLS SHA-256` ostalariaren komandoaren irteeran.

### Linux

Linux natiboan, kontsultatu kodea eta `TLS SHA-256` instalatzailea exekutatu duzun terminalean.

### Egiaztatu Gatewayaren identitatea

> **Garrantzitsua**
>
> Kredentzialak sartu aurretik, alderatu Gatewayaren ziurtagiriaren edo haren konfiantzazko ziurtagiri-agintaritzaren SHA-256 hatz-marka, dagokionaren arabera, Gateway beraren erreferentzia fidagarri batekin, Piaren HDMI kontsolatik, edukiontziko komandoaren irteeratik edo beste kanal independente eta fidagarri batetik lortutakoa.

`TLS SHA-256` balioa ziurtagiri-agintaritza batena izan daiteke. Kasu horretan, egiaztatu ere Gatewayaren ziurtagiriak agintaritza horretarainoko kate baliozkoa duela eta sarbide-helbidea estaltzen duela.

Aurrekoa egiaztatu ezin baduzu, erreferentzia fidagarririk ez baduzu edo hatz-markak bat ez badatoz, gelditu prozesua eta ez sartu kodea edo beste kredentzialik.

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

Sartu kodea **Konfigurazio-kodea** eremuan eta sakatu **Desblokeatu Gatewaya**.

Kodea egiaztatu ondoren, Gatewayak LoRa irratia prestatzeko ohiko prozedura erabiltzen du Raspberry Pi, Linux eta Docker Compose instalazioetan.

### Berritu kodea iraungi bada

Konfigurazio-saio aktiborik ez badago, hurrengo prozedurek indarreko kodea lortzeko edo beste bat sortzeko aukera ematen dute, iraungi edo baliogabetu bada.

Linux natiboa duen ordenagailuan, exekutatu `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` terminal pribatu batean, edozein direktoriotatik eta irteera birbideratu gabe.

Docker Compose erabiltzen baduzu, exekutatu komando hau ostalarian. Laugarren fitxategiak eguneratze-zerbitzuarekiko konexioari eusten dio.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

Raspberry Pian Piara administrazio-sarbidea behar duzu. Erabili terminal bat `sudo` baimenarekin, dagoeneko erabilgarri dagoen urruneko saio baten edo HDMI pantaila baten eta ataka egoki batera konektatutako tokiko teklatu baten bidez. Zero 2 W modeloan, erabili irratiak ere erabiltzen duen OTG kontzentratzailea. Exekutatu komando hau. Zerbitzuaren emaitza HDMI kontsolan agertzen da, ez urruneko saioan. Irratia konektatuta badago, OLED pantailak kodea berriro erakuts dezake. Administrazio-sarbiderik gabe, prozedura honek ezin du kodea berritu. Instalazio bat martxan badago, egiaztatu egoera esku hartu aurretik.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Prestatu LoRa irratia

«Prestatu LoRa irratia» urratsean, Gatewayak irratia USB bidez egiaztatzen du. Prest badago, ez du ezer idazten plakan. Erantzuten ez badu, aztertu USB datu-kablea eta ataka, eta sakatu «Egiaztatu berriro». Erantzunik ez jasotzeak ez du adierazten zer plaka dagoen konektatuta.

<!-- screen:setup-heltec | LoRa irratiaren egoera eta esleitutako USB ataka | Irratiak ez du erantzun · /dev/ttyUSB0 · Egiaztatu berriro -->

Firmwarea instalatu edo eguneratu behar bada, egiaztatu plakan inprimatutako erreferentzia eta plaka zein USB atakatara konektatuta dagoen. Biak identifikatu badituzu bakarrik berretsi Heltec WiFi LoRa 32 V3 modeloa eta ataka. Sakatu «Instalatu firmwarea» edo «Eguneratu firmwarea», dagokiona. Gatewayak berekin dakarren irudia erabiliko du. Ez eten elikadura eta ez deskonektatu USB kablea irratia berrabiarazi eta Gatewayak prest dagoela baieztatu arte.

<!-- screen:setup-heltec-confirm | Firmwarea instalatu aurretik berretsi beharreko modeloa eta ataka | Berretsi /dev/ttyUSB0 atakara konektatutako plaka Heltec WiFi LoRa 32 V3 bat dela. Gatewayak plakaren firmwarea 1.0.0 bertsioarekin ordeztuko du eta plaka berrabiaraziko du. -->

Gatewayak LoRa irratia prest dagoela baieztatzen duenean, sakatu «Jarraitu LoRa sarera». Ekipo bat hautatu, alta eman edo berreskuratu aurretik, irakurri LoRa irratian eta nodoaren LoRa oinarrian inprimatutako erreferentzia. Egiaztatu etiketan edo fabrikatzailearen fitxan irrati bakoitzak eta haren antenak aukeratutako banda onartzen dutela.

<!-- screen:setup-heltec-ready | LoRa irratia prest LoRa sarea konfiguratzeko | Instalatutako bertsioa 1.0.0 · Jarraitu LoRa sarera -->

### Konfiguratu LoRa sarea

> **Garrantzitsua**
>
> EU868rako HF motako LoRa irratia behar da eta CN470erako LF motako LoRa irratia. AS923rako, egiaztatu eskualdeko aldaera eta oinarriaren erreferentzia. Erreferentzia irakurgaitza bada edo banda bat ez badator, gelditu prozesua ekipoa eta antena identifikatu arte. USB bidezko egiaztapenak ez ditu antena eta banda identifikatzen. Profila berresteak irratiak parametroak onartu dituela baino ez du adierazten. Lotura galtzeak berez ez du frogatzen ekipoak bateraezinak direnik.

<!-- screen:setup-radio | Gatewayaren LoRa irratiaren eskualdea eta aldaera konfiguratzea -->

### Hasi instalazio berria

Ondoren, **LoRa sarea** agertzen da. Instalazio berri batean, hautatu **Eskualdea** eta **Instalatutako LoRa irratiaren aldaera**, irratiaren, antenaren eta erabilera-lekuaren arabera. Berrikusi maiztasuna, banda-zabalera, hedapen-faktorea eta potentzia, ekipoen eta tokiko araudiaren arabera. Markatu **Antenak banda hori onartzen duela egiaztatu dut.** eta sakatu **Jarraitu zerbitzarira**. Laguntzaileak profila aplikatzen du eta irratiaren berrespena itxaroten du. Huts eginez gero, egiaztatu USB konexioa, banda eta parametroak berriro saiatu aurretik.

[Zerbitzaria nola instalatu aukeratu](#chapter-5)

### Leheneratu babeskopia batetik

Leheneratzean, hautatu helburuko irratiaren aldaera, markatu **Antena instalatutako irratiarekin bateragarria dela egiaztatu dut.** eta sakatu **Jarraitu**. Babeskopiaren sare-ezarpenak erabiliko dira, eta irratiaren bandak bateragarria izan behar du.

[Babeskopia batetik leheneratu](#chapter-2)

## 5. Zerbitzaria nola instalatu aukeratu

Dagoeneko instalatutako Zerbitzari baterako aukeratu **Lotu lehendik dagoen zerbitzaria** eta jarraitu [Lehendik dagoen Zerbitzaria lotu](#chapter-6) atala. Berri baterako aukeratu **Instalatu zerbitzari berria** eta hautatu **Instalatu makina birtualean** edo **Instalatu edukiontzietan**.

Instalazio natiboak zerbitzuak makina birtualean exekutatzen ditu. Dockerrek edukiontzietan exekutatzen ditu eta Docker Composek haien ezarpenak bildu eta abiarazten ditu. Helburuak Linux bateragarria, sarea, Python 3, `sudo` sarbidea duen SSH kontua eta datuentzako lekua behar ditu. Instalatzaileak `apt` eta `systemd` dituzten Ubuntu edo Debian sistemetara bideratuta daude. Edukiontzietarako Docker eta Docker Compose ere erabilgarri egon behar dute. Gatewayak eta Zerbitzariak Docker erabiltzen badute, ostalaria parteka dezakete proiektu bereizietan. Zerbitzari berri bat instalatzeko, kontsultatu [SSH sarbidea egiaztatu](#chapter-7) ataleko SSH sarbidea.

### Instalatu Zerbitzaria modu natiboan

Aukeratu aukera hau zerbitzuak Linux makina birtual batean zuzenean exekutatzeko. Adibidez, Vega Clara fikziozko instalazioak Gatewaytik bereizitako makina birtual bat erabil dezake. Prestatu makina bateragarri bat, sarea, biltegiratzea eta sudo sarbidea duen SSH kontu bat. Zerbitzariaren instalazio natiboak ez ditu Dockerren irudiak erabiltzen.

1. Hautatu **Instalatu zerbitzari berria** eta **Instalatu makina birtualean**.
2. Adierazi helburua, baimendu gakoa eta egiaztatu identitatea eta SSH sarbidea [SSH sarbidea egiaztatu](#chapter-7) atalean azaltzen den moduan.
3. Konfiguratu ziurtagiriak eta kontua [Ziurtagiriak konfiguratu](#chapter-8) eta [Administratzaile-kontua sortu](#chapter-9) atalen arabera. Sakatu **Sortu kontua eta instalatu**.

Amaitzean, egiaztatu Zerbitzariaren egoera laburpenean. SSH baztertzen bada, berrikusi erabiltzailea, baimendutako gakoa eta hatz-marka berriro saiatu aurretik.

<!-- screen:setup-server | Zerbitzaria makina birtual batean instalatzeko hautapena -->

### Instalatu Zerbitzaria edukiontzietan

Aukeratu aukera hau zerbitzuak Docker Compose bidez exekutatzeko. Linux ostalari bateragarria behar da, Docker, Compose, sudo duen SSH sarbidea, sarea eta biltegiratzea dituena. Vega Clararen adibidean ostalaria bereizia izan daiteke. Biek Docker erabiltzen badute, Gatewayak eta Zerbitzariak ostalaria parteka dezakete proiektu bereizietan.

Ostalaria Gatewayarekin partekatuz gero, erabili `!override` onartzen duen Compose 2.24.4 edo berriagoa. Zerbitzariaren irudia beste ostalari batean erabiltzeko, laguntzailea ireki aurretik errepikatu bertan [Docker Compose](../installation/eu.md#chapter-4) erabiltzeko prestaketa irudiak kargatu arte. Egiaztatu ekipo horren arkitekturari dagokion paketea. Ez abiarazi beste Gateway bat.

Laguntzaileak `/opt/modulinkr-compose/server-image` eta kargatutako irudia egiaztatzen ditu. Fitxategia falta bada, sinatutako paketetik eraikitzen du Zerbitzariaren irudia eta sarerako konexioa behar du. Fitxategia badago baina bertsioa, arkitektura edo irudiaren identifikatzailea bat ez badator, instalazioa gelditu egiten da irudia erabili edo berreraiki gabe. Berrikusi paketea eta kargatutako irudia. Ez ezabatu fitxategia konpilazioa behartzeko.

1. Hautatu **Instalatu zerbitzari berria** eta **Instalatu edukiontzietan**.
2. Adierazi helburua eta egiaztatu identitatea eta SSH sarbidea [SSH sarbidea egiaztatu](#chapter-7) atalaren arabera. Egiaztatu Docker eta Compose ere ostalarian.
3. Konfiguratu ziurtagiriak eta kontua [Ziurtagiriak konfiguratu](#chapter-8) eta [Administratzaile-kontua sortu](#chapter-9) atalen arabera. Sakatu **Sortu kontua eta instalatu**.

Egiaztatu Zerbitzariaren emaitza laburpenean. Konexioa galtzen bada, begiratu instalazioaren egoera beste saiakera bat hasi aurretik. Zerbitzaria edukiontzietan instalatzean, laguntzaileak Zerbitzariaren eguneratze-zerbitzua ere instalatzen du ostalarian (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Zerbitzaria edukiontzietan instalatzeko konfigurazioa -->

[Abiarazteko arazoak konpondu](#chapter-12)

## 6. Lehendik dagoen Zerbitzaria lotu

Administratzaileak instalazio eta URL horretarako profil babestua prestatu behar izan du Gatewayan. Laguntzailean ez da fitxategirik kargatzen. Idatzi URLa **Zerbitzariaren HTTPS helbidea** eremuan eta sakatu **Egiaztatu konexioa**. Egiaztapenak profil lokala baliozkotzen du, ez administratzailearen kredentzialak. Jarraitu Gatewayaren ziurtagiriarekin [Ziurtagiriak konfiguratu](#chapter-8) atalean. Zerbitzariaren ziurtagiria gordetzen da.

Vega Claran, konexioa egiaztatu ondoren **Lotura-profila egiaztatuta** agertu behar da. Profila falta bada edo bat ez badator, egiaztatu helbidea eta eskatu instalazioaren arduradunari Gatewayan profil zuzena prestatzeko.

<!-- screen:setup-link | Lehendik dagoen Zerbitzari bat lotzea -->

## 7. SSH sarbidea egiaztatu

1. Instalazio berrirako erabili **Ostalari-izena edo IP helbidea**. Leheneratzeko, aukeratu **Zerbitzariaren instalazio mota** eta erabili **SSHrako ostalari-izena edo IP helbidea** helburuko ekiporako. Baimendu laguntzaileak erakusten duen **SSH gako publikoa** helmugako SSH kontuan. Eskuratu aparte ostalariaren SSH gakoaren SHA-256 hatz-marka haren kontsolan edo hornitzailearen panelean.
2. Sakatu **Egiaztatu ostalariaren identitatea**. Elkarrizketa agertzen bada, alderatu erakutsitako hatz-marka kanal independente batetik lortutakoarekin. **Egiaztatu hatz-marka** agertzen bada, sakatu. Eremua agertzen denean sartu modu independentean lortutako hatz-marka **Espero den SSH hatz-marka** eremuan, eta sakatu **Jarraitu** bat badatoz soilik. Ostalaria konfiantzazkoa bada, baliteke elkarrizketa ez agertzea. Hatz-marka aldatu bada edo bat ez badator, gelditu eragiketa identitatea egiaztatu arte.
3. Sartu **SSH erabiltzaile-izena** eta sakatu **Egiaztatu SSH sarbidea**. **sudo pasahitza** eskatzen bada, sartu Zerbitzaria instalatzeko erabiltzen den Linux kontuaren pasahitza. Ez nahastu kopiaren edo sareko biltegiratzearen pasahitzarekin. Zerbitzari berri bat instalatzen baduzu, jarraitu [Ziurtagiriak konfiguratu](#chapter-8) ataleko ziurtagiriekin. Leheneratzen ari bazara, itzuli [Babeskopia batetik leheneratu](#chapter-2) atalera.

Instalazioa edo leheneratzea amaitu eta berriro saiatzea beharrezkoa ez denean, kendu helmugako SSH kontutik instalazioko aldi baterako gako publikoa bakarrik. Mantendu baimendutako gainerako gakoak.

<!-- screen:setup-ssh | Ekipoaren SSH gakoaren hatz-marka egiaztapen-elkarrizketan -->

## 8. Ziurtagiriak konfiguratu

Gatewayaren HTTPSerako laguntzaileak **Sortu tokiko ziurtagiria** edo **Inportatu ziurtagiri bat** eskaintzen ditu. Egiaztatu sarbide-helbidea, IPv4 helbide bat edo baliozko DNS izen bat izan baitaiteke. Ziurtagiria inportatuz gero, eman PEM katea, gako pribatua eta CA ziurtagiria dagokionean. Instalazio berrian konfiguratu Zerbitzariaren ziurtagiria ere. Zerbitzariak bakarrik eskaintzen du **Jaulki Let’s Encrypt bidez**, domeinu publikoa eta DNS balidazioa prestatuta behar dituena. Lehendik dagoen Zerbitzaria lotzean haren ziurtagiria mantentzen da eta Gatewayarena bakarrik konfiguratzen da.

Egiaztatu ziurtagiri bakoitzak erabilitako helbidea estaltzen duela eta dagokion gakoarekin bat datorrela. Sakatu **Jarraitu kontura**. Gatewayaren CA ziurtagiria deskargatzeko eskaintzen bada, amaieran eskuratzen da, [Aktibazioa osatu](#chapter-11) atalean azaltzen den moduan.

<!-- screen:setup-certificates | Gatewayaren eta zerbitzariaren ziurtagiriak | Gatewayaren HTTPSa · Zerbitzariaren TLSa · Sortu tokiko ziurtagiria -->

[Administratzaile-kontua sortu](#chapter-9)

## 9. Administratzaile-kontua sortu

Zerbitzaria nola prestatu den, halako kontua beharko duzu.

### Hasi instalazio berria

Instalazio berrian, idatzi 1 eta 64 karaktere arteko izena **Erabiltzaile-izena** eremuan. Hasi letra xehe batez (`a-z`). Ondoren `a-z`, `0-9`, puntua, marratxoa eta azpimarra bakarrik onartzen dira. Sartu eta berretsi kontrol-karaktererik gabeko 12 eta 256 karaktere arteko pasahitza. Sakatu **Sortu kontua eta instalatu** eta jarraitu aurrerapena laburpenean zerbitzuen emaitza agertu arte.

<!-- screen:setup-account | Administratzailearen kontua sortzeko inprimakia | Erabiltzaile-izena · Pasahitza · Berretsi pasahitza -->

### Lehendik dagoen Zerbitzaria lotu

Lehendik dagoen Zerbitzarian erabili administratzailearen kontua eta sakatu **Lotu zerbitzaria**. Itxaron loturaren emaitza. Huts egiten badu edo zalantza badago, egiaztatu egoera berriro saiatu aurretik.

[Bi urratseko egiaztapena konfiguratu](#chapter-10)

## 10. Bi urratseko egiaztapena konfiguratu

Eduki autentifikazio-aplikazioa eskura eta aukeratu toki seguru bat berreskuratze-kodeak gordetzeko.

### Hasi instalazio berria

Instalazio berrian, zerbitzuak prest daudenean, sakatu **Konfiguratu bi urratseko egiaztapena**. Gehitu kontua autentifikazio-aplikazioan QRarekin edo eskuzko gakoarekin. Sartu uneko kodea **Egiaztapen-kodea** eremuan eta sakatu **Egiaztatu kodea**. Berreskuratzeko pantaila agertzen bada, gorde erabilera bakarreko kodeak, markatu **Berreskuratze-kodeak gorde ditut** eta sakatu **Jarraitu**.

### Lehendik dagoen Zerbitzaria lotu

Lehendik dagoen Zerbitzaria lotzean sakatu **Egiaztatu sarbidea**. Sartu kontua eta pasahitza eskatuz gero, eta bete pantailak erakusten duen bigarren faktorea edo berreskuratzea. Kodea baztertzen bada, egiaztatu kontua eta gailuaren ordua. Gorde Gateway berreskuratzeko kodea kode pertsonaletatik bereizita. Markatu **Kodea gorde dut** eta sakatu **Amaitu konfigurazioa**.

<!-- screen:setup-two-factor | Bi urratseko egiaztapen-kodea sartzeko eremua -->

[Aktibazioa osatu](#chapter-11)

## 11. Aktibazioa osatu

**ModuLinkr prest dago** agertzen denean, aztertu emaitza. **Deskargatu ziurtapen-agintaritzaren ziurtagiria** agertzen bada, sakatu botoia eta instalatu CA ziurtagiria Gatewaya irekiko duen ordenagailu edo gailuaren konfiantza-biltegian. Egiaztatu aurkeztutako HTTPS ziurtagiria Gatewayaren helbideari dagokiola.

Sakatu **Joan Gatewayra**. Lehenik ongietorria agertzen da eta **Saltatu** erabiliz itxi daiteke. Ondoren hasi saioa kontuarekin eta bigarren faktorearekin. Zerbitzuren bat zain badago edo huts egiten badu, aztertu haren egoera sarea martxan dagoela jo aurretik.

<!-- screen:setup-ready | Aktibazioaren laburpena eta Gatewayrako sarbidea -->

[Lortu lehen irakurketa](../manual/eu.md#chapter-1)

## 12. Abiarazteko arazoak konpondu

> **Garrantzitsua**
>
> Egiaztatu egoera etendako instalazioa berriro hasi aurretik.

### Konexioa eten da

Nabigatzaileak konexioa galtzen badu, instalazioak martxan jarrai dezake. Berreskuratu Gatewayrako sarbidea eta sakatu **Egiaztatu egoera** edo **Egiaztatu berriro** beste saiakera bat hasi aurretik. Zerbitzaria erabilgarri badago, erabili **Berrekin instalazioari** agertzen denean. Sakatu **Ikusi xehetasunak** errorearen etapa ikusteko eta, eskuragarri badago, **Deskargatu diagnostikoa**.

### Instalazioak huts egin du

Errorearen arabera, egiaztatu irratiaren USB datu-konexioa, pakete sinatua osorik dagoela eta SSH gakoa eta `sudo` sarbidea baimenduta daudela.

### Saioa iraungi da

Konfigurazio-saioa iraungi dela adierazten bada, lortu kode bat [Konfigurazio-kodea eskuratu eta konfiguratu LoRa](#chapter-4) atalean bezala eta desblokeatu berriro. Egiaztatu egoera eragiketa errepikatu aurretik. SSH gako berri bat agertzen bada, baimendu eta egiaztatu sarbidea [SSH sarbidea egiaztatu](#chapter-7) atalaren arabera.
