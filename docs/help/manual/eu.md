# ModuLinkrren erabiltzailearen eskuliburua

## 1. ModuLinkr erabiltzen hasi

Eskuliburu honek Gatewaya eta Zerbitzaria aktibatuta daudela hartzen du oinarri. Eragiketak kontuaren eta baimenen araberakoak dira.

[Aktibazioa osatu](../setup/eu.md#chapter-11)

Ireki Gatewayaren HTTPS helbidea eta hasi saioa kontuarekin eta bigarren faktorearekin eskatzen denean. Ziurtagiria ezagutzen ez baduzu, egiaztatu helbidea eta agintaritza kredentzialak sartu aurretik. Pasahitza ahaztuz gero, erabili berreskuratzeko esteka eskuragarri badago edo eskatu laguntza administratzaileari. Bigarren faktorea galtzen baduzu, erabili gordetako erabilera bakarreko kode pertsonalak.

<!-- screen:manual-login | Gatewayaren saioa hasteko pantaila -->

<!-- screen:manual-overview | Sarearen laburpena, ekipoak, komunikazioak eta azken irakurketa erakusten dituena -->

Ireki **Lirki** eskuliburua eta zure baimenekin ikus ditzakezun datuak kontsultatzeko. IP helbidea edo Wi-Fi sarea aldatzeko, ireki Gatewayaren ezarpenak. Aldaketak konexioa eten dezake.

### Lortu lehen irakurketa

1. Lehen irakurketa lortzeko, prestatu nodoa elikadura guztiak deskonektatuta, USBa barne.
2. Muntatu [Nodoak gehitu eta konfiguratu](#chapter-6) ataleko ekipoa, prestatu [LoRa eta NB-IoT konfiguratu](#chapter-7) ataleko modema supernodoa bada, eta kableatu [Modbus gailuak gehitu](#chapter-8) ataleko busa eta elikadura tentsiorik eman gabe.
3. Ondoren konektatu Atoma USB bidez, konfiguratu nodoa eta katalogoa, gorde aldaketak eta berretsi bidalketa [Nodoak gehitu eta konfiguratu](#chapter-6) atalean bezala.
4. Egiaztatu irakurketa nodoaren xehetasunean, [Irakurketak kontsultatu eta idazketak egin](#chapter-9) atalaren arabera.

### Vega Clara

Adibideek Vega Clara izeneko ureztatze-instalazio fikziozko bat deskribatzen dute. 3. nodoak, Sector A izenekoak, 1. helbideko Modbus gailu bat du. Adibideko irakurketak 21,5 °C-ko tenperatura, lurzoruaren % 32ko hezetasuna eta 2,4 bar-eko presioa dira. Tenperatura 215 balio gordinetik dator, 0,1 eskalarekin.

<!-- screen:manual-reading | Vega Clarako A sektoreko 3. nodoaren irakurketak | A sektorea · 3 nodoa · Tenperatura · 21,5 °C -->

8. nodoak, Meteorologia-estazioa, 6,4 m/s-ko haizea neurtzen du. Adibideko historikoa 2026ko abenduaren 14tik 20ra doa, eta azken lagina hilaren 20koa da, 10:30 CET ordukoa. 6 m/s-tik gorako alarma prozeduraren adibide bat da, ez gomendatutako atalasea.

[Erabili Lirki](#chapter-21)

## 2. Sarea gainbegiratu

[**Sarearen laburpena**](/?screen=overview) atalean kontsultatu Gatewayaren, nodoen eta komunikazioen egoera. Ekipo bat aztertzeko, sakatu haren txarteleko **Ikusi xehetasunak**. [**Gatewayaren**](/?screen=settings&section=system&equipment=gateway) edo [**Zerbitzariaren**](/?screen=settings&section=system&equipment=server) txartelak **Sistemaren egoera** irekitzen du. Nodoarenak **Laburpena**, **Jarduera** eta **Diagnostikoa** dituen xehetasuna irekitzen du. Kontagailuak informaziozkoak dira.

Hautatu ikusi nahi duzun adierazlea Gatewayaren edo Zerbitzariaren txartelean. Ukitu lerroa edo jarri erakuslea gainean ordua, balioa eta unitatea ikusteko. Laginak falta diren tarteetan lerroa eten egiten da. Puntu bakartu batek irakurketa bakarra adierazten du. Gailur bat xeheago aztertzeko, handitu grafikoa eta hautatu denbora-tartea.

Komunikazio berriak ez du irakurketa guztiak baliozkoak direnik frogatzen. Aztertu haien egoera nodoaren xehetasunean, [Irakurketak kontsultatu eta idazketak egin](#chapter-9) atalaren arabera, eta harrapaketa-data [**Datu historikoak**](/?screen=visualization) atalean, [Datu historikoak kontsultatu](#chapter-10) atalean. Oraindik nodorik ez badago, gehitu bat [Nodoak gehitu eta konfiguratu](#chapter-6) atalaren arabera.

### Bilatu nodo bat

Sector A aurkitzeko, idatzi haren izena **Bilatu nodoa** eremuan. Egiaztatu agertzen den nodoen tartea eta erabili orrikatzea gehiago badaude. Bilakaera alderatzeko, aukeratu txarteleko grafikoaren aldia. Nodoak falta badira, garbitu bilaketa eta hautatu **Idazketa mota** idazketa-iragazkia kentzeko. Sector Aren xehetasuna irekitzeko, sakatu haren txarteleko gezia.

- [Topologia eta mapa kontsultatu](#chapter-3)
- [Diagnostikoa eta eragiketak kontsultatu](#chapter-18)

## 3. Topologia eta mapa kontsultatu

Ireki [**Topologia**](/?screen=topology) ekipoak eta ikusitako entrega-ibilbideak ikusteko. Ekipo bat hautatzeak grafikoa haren gainean zentratzen du. Jarduera nodoaren xehetasunean kontsultatzen da, [Irakurketak kontsultatu eta idazketak egin](#chapter-9) atalean bezala.

Mugikorrean, txartel bakoitzak ekipoaren izena erakusten du, eta azpian, mota eta zenbakia. Izena moztuta ageri bada, ukitu txartela izen osoa eta ibilbidea ikusteko. Ekipoak berezko izenik ez badu, mota eta zenbakia bakarrik ageri dira.

<!-- screen:manual-topology | Gatewayaren eta Vega Clarako nodoen arteko irrati-loturak | 2 · Datuak bidal ditzaketen nodoak · 2 · Gateway bidez · 0 · NB-IoT bidez -->

### Bilatu nodoak mapan

Ireki [**Nodoen mapa**](/?screen=locations) eta erabili **Bilatu nodoa** nodo bat izenez edo IDz aurkitzeko. Kokapena eskuragarri duten nodoak bakarrik aurki daitezke. Kokapen finkoa edo azken ezaguna ez da nahitaez GPS posizio berria. Harrapaketa-data agertzen denean, egiaztatu posizioa interpretatu aurretik.

- [Sarea gainbegiratu](#chapter-2)

## 4. Gatewaya konfiguratu

> **Garrantzitsua**
>
> Helbidea aldatu aurretik, idatzi unekoa, berrikusi erregistratutako ziurtagiria eta sarbidearen jatorria, eta prestatu berreskuratzeko beste bide bat. Docker Compose erabiltzen baduzu, ostalariak kudeatzen du sare-interfazea.

Konfiguratzeko baimenarekin, ireki [**Ezarpenak**](/?screen=settings&section=home). [**Wi-Fi**](/?screen=settings&section=wifi) atalean hautatu sarea eta sakatu **Konektatu**. Wi-Fi edo [**Etherneten**](/?screen=settings&section=ethernet) IPa edo DNSa aldatzeko, ireki **Sareko parametroak**, doitu datuak eta sakatu **Aplikatu konfigurazioa**. Ethernet deskonektatuta badago, sakatu **Gorde konfigurazioa**. Profila mantendu egiten da.

<!-- screen:manual-ethernet | Ethernet interfazearen egoera | eth0 · Konektatuta · IPv4 helbidea · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Uneko Wi-Fi sarea eta sare erabilgarriak | Konektatuta · Vega Clara · wlan0 · WPA2 · IPv4 helbidea · 192.0.2.42/24 -->

Eskatzen denean, ireki Gatewaya berriro adierazitako helbidean eta sakatu **Mantendu konexioa** 120 segundo igaro aurretik. Garaiz baieztatzen ez bada, itxaron aldaketa automatikoki leheneratu arte eta saiatu aurreko helbidearekin. Egiaztatu saio-hasiera, irratia eta Zerbitzariarekiko konexioa.

### Konfiguratu proxya

[**Proxy**](/?screen=settings&section=proxy) bereiz konfiguratzen da. Aukeratu **Konexioaren modua**, erabili **Probatu konexioa** eta ondoren **Gorde**.

- [Segurtasuna eta ziurtagiriak konfiguratu](#chapter-14)

## 5. Zerbitzaria administratu

[**Ezarpenak**](/?screen=settings&section=home) atalean, ireki [**Zerbitzaria**](/?screen=settings&section=server). Egiaztatu konexio bakoitzaren helburua eta egoera. Gatewayak barneko MQTT bidez bidaltzen ditu irakurketak eta APIaren bidez kontsultatzen ditu datu historikoak. Baliteke Gatewayean ikusten duzun irakurketa bat oraindik Zerbitzarian gorde gabe egotea.

### Irakurketak bidaltzeko konexioa probatu

Ireki [**Barneko MQTT**](/?screen=settings&section=mqtt). Egiaztatu ordenagailuaren izena **Zerbitzaria** eremuan eta atakaren zenbakia **Ataka** eremuan. Erabili instalazioaren barneko zerbitzuaren datuak. Kanpoko MQTT sarbideak beste bezero batzuk konektatzeko dira.

Sakatu **Probatu konexioa**. Botoiak proba abian dela adieraziko du. Itxaron emaitza agertu arte. Probak ez ditu aldaketak gordetzen. Proba ondo atera bada eta helburu berria gorde nahi baduzu, sakatu **Gorde konexioa**. Huts egin badu, egiaztatu helbidea eta ziurtagiria berriro saiatu aurretik.

### Datu historikoen sarbidea egiaztatu

Ireki [**Datu historikoen APIa**](/?screen=settings&section=database). Egiaztatu Zerbitzariaren HTTPS helbidea **APIaren URLa** eremuan. `/api/v1` bidea ere sar dezakezu. Ez sartu PostgreSQL helbiderik hemen.

Sakatu **Probatu konexioa**. Botoiak proba abian dela adieraziko du. Itxaron emaitza agertu arte. Probak ez ditu aldaketak gordetzen. Proba ondo atera bada eta helburu berria gorde nahi baduzu, sakatu **Gorde konexioa**. Huts egin badu, egiaztatu helbidea eta ziurtagiria berriro saiatu aurretik.

### Sistemaren egoera

[**Sarearen laburpena**](/?screen=overview) atalean sakatu [**Gatewayaren**](/?screen=settings&section=system&equipment=gateway) edo [**Zerbitzariaren**](/?screen=settings&section=system&equipment=server) txarteleko **Ikusi xehetasunak**, **Sistemaren egoera** irekitzeko.

<!-- screen:manual-system | Gatewayaren baliabideen erabilera eta zerbitzuen egoera | Gatewaya · Baliabideak · CPU · % 24,5 · Memoria · % 29 -->

Zenbaketak hutsegiteak, desgaitutako zerbitzu nagusiak eta daturik gabeko zerbitzuak bereizten ditu. Desgaitutako aukerako zerbitzuak baztertzen ditu. BACnet/IP Gatewayan erakusten da. Kanpoko MQTT, irakurtzeko soilik den PostgreSQL eta MCP Zerbitzarian erakusten dira haien egoera eskuragarri dagoenean. Uneko datuak falta badira, berrikusi data, sarea eta ziurtagiria.

**Bisorearen helbidea aldatzea**

Gatewayaren fitxan, **Sarbide-helbidea** eremuak bisorea irekitzeko erabili duzun helbidea erakusten du. **Konfiguratutako helbidea** eremuan saioa hasteko helbidea ageri da. Administratzaileak bakarrik alda dezake. Gatewayaren izena eta IP helbide lokala bere horretan geratuko dira.

> Hasi aurretik, egiaztatu izen berriak Gateway berera eramaten zaituela eta ziurtagiria izen horretarako baliozkoa dela. ModuLinkr-ek ez ditu DNSa, tunela edo ziurtagiria konfiguratzen helbidea aldatzean.

1. Sakatu **Aldatu helbidea** eta idatzi HTTPS helbide berria, bide-izenik eta parametrorik gabe.
2. Sakatu **Egiaztatu helbidea**. Itxaron ModuLinkr-ek helbidea Gateway honi dagokiola egiaztatu arte.
3. Sakatu **Ireki helbide berria** eta hasi saioa aldaketa eskatzeko erabili duzun administratzaile-kontu berarekin. Egiaztatu Gateway bera eta nodo berak ikusten dituzula.
4. Saio berrian, sakatu **Berretsi aldaketa**. Aurreko helbideak indarrean jarraituko du aldaketa berretsi arte.

Bisorea ixten baduzu, itzuli Gatewayaren fitxara eta sakatu **Berrikusi aldaketa**. Helbide berritik amaitu dezakezu eragiketa. Aurreko helbideari eusteko, sakatu **Utzi aldaketa bertan behera**.

Ziurtagiria baliozkoa ez bada, beste Gateway bat agertzen bada edo ezin baduzu saioa hasi, gelditu. Jarraitu aurreko helbidea erabiltzen eta egiaztatu helmuga eta ziurtagiria berriro saiatu aurretik.

- [Diagnostikoa eta eragiketak kontsultatu](#chapter-18)
- [Babeskopiak sortu eta leheneratu](#chapter-17)

## 6. Nodoak gehitu eta konfiguratu

Nodoak Atom Lite eta Atom DTU LoRaWAN oinarria erabiltzen ditu. Aukeratu erabilera-lekuko bandarako eskualdeko erreferentzia eta antena. Gatewayaren irratiak, oinarriak eta haien antenek maiztasun bera onartu behar dute, tokiko araudiaren arabera. M5Stackek eskualdeko erreferentziak eskaintzen ditu, hala nola A152-EU868, A152-US915 eta A152-CN470. Supernodoak NB-IoT 2 Unit, SIMa, antena zelularra eta Grove kablea gehitzen ditu. Egiaztatu modeloak eta plaken bertsio fisikoak muntatu aurretik.

> **Garrantzitsua**
>
> Ekipo bat hautatu, alta eman edo berreskuratu aurretik, irakurri LoRa irratian eta nodoaren LoRa oinarrian inprimatutako erreferentzia. Egiaztatu etiketan edo fabrikatzailearen fitxan irrati bakoitzak eta haren antenak aukeratutako banda onartzen dutela.

EU868rako HF motako LoRa irratia behar da eta CN470erako LF motako LoRa irratia. AS923rako, egiaztatu eskualdeko aldaera eta oinarriaren erreferentzia. Erreferentzia irakurgaitza bada edo banda bat ez badator, gelditu prozesua ekipoa eta antena identifikatu arte.

Berrespenak irratiak parametroak onartu dituela soilik adierazten du: ez du antena identifikatzen eta ez du frogatzen aldaera fisikoa zuzena denik. Zerbitzuko lotura-galera batek ez du berez bateraezintasuna frogatzen.

[M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) gailuak ESP32-PICO-D4 du. [Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) A152-EU868 oinarria da, RS-485 eta 863 eta 870 MHz arteko bandarekin. ModuLinkr sistemak STM32WLE5ean oinarritutako RAK3172-E irratia duen plakaren bertsioa behar du. Egiaztatu erreferentzia erosi aurretik. ASR6501 duen aurreko LoRaWAN868 oinarria ez da baliokidea. Erabili bandarako antena egokia. Supernodoaren [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) gailuak SIM7028 modema du. Atomak eta RAKek firmware bereiziak dituzte. Nodoa erregistratzean irratia egiaztatzen da eta onartutako bertsioa prestatu daiteke.

Irudiek eta muntaketa-, kableatze- eta irratia prestatzeko urratsek A152-EU868 erabiltzen dute adibidetzat. Beste aldaera bat erabili edo haren irratia eguneratu aurretik, egiaztatu eskema, borneak, elikadura, polaritatea eta firmwarearekiko bateragarritasuna. Eskualdea aukeratzeak ez du bateragarritasun hori egiaztatzen.

<!-- figure:08 | Nodoaren Atom Lite, oinarria eta antena; supernodoaren modem, SIM eta antena zelular osagarriak -->

Multzoa elikadurarik gabe dagoela, lerrokatu Atom Litearen konektoreak DTU oinarrikoekin eta ahokatu konektoreen formaren arabera, behartu gabe. Konektatu LoRa antena egokia oinarrira elikatu aurretik.

<!-- figure:09 | Atom Lite DTU oinarrian ahokatzea, konektoreak behar bezala orientatuta -->
<!-- figure:10 | Nodoaren oinarrian finkatutako LoRa antena -->

Supernodoa bada, prestatu orain [LoRa eta NB-IoT konfiguratu](#chapter-7) ataleko modema. Ondoren kableatu busa eta elikadura [Modbus gailuak gehitu](#chapter-8) ataleko atal fisikoaren arabera, iturri guztiak deskonektatuta daudela. Itzuli atal honetara nodoa USB bidez erregistratzeko. Ez eman elikadurarik oraindik.

### USB bidez erregistratu

1. Ireki Gatewaya ordenagailuan Chrome edo Edge erabiliz. USBak elikatzen ditu bai Atoma bai haren oinarria. USBa konektatu aurretik, deskonektatu oinarriaren kanpoko elikatze-iturria. Utzi deskonektatuta USBa erabiltzen duzun bitartean. Konektatu Atoma ordenagailura USB datu-kable batekin. Utzi LoRa irratia Gatewayari konektatuta.

<!-- figure:14 | Nabigatzailea exekutatzen duen ordenagailura konektatutako Atomaren USB datu-kablea -->

2. [**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**Nodoak**](/?screen=settings&section=nodes), hautatu **Gehitu nodoa** eta sakatu **Hautatu nodoa USB bidez**.
3. Hautatu eta baimendu Atomaren ataka nabigatzailean. Konfigurazioa badu, laguntzaileak **Editatu konfigurazioa** edo **Konfiguratu berri gisa** eskaintzen ditu. Mantendu lehendik dagoena editatu nahi baduzu. Identitaterik gabeko Atom berri bat hauta daiteke lehen prestaketarako.

<!-- screen:manual-node-usb | Nodoa erregistratzeko pantaila, USB bidez hautatzeko aukerarekin -->

4. Aztertu **Identitatea**, esleitu zenbaki erabilgarri bat eta konfiguratu **Komunikazioak**. **Modbus** atalean gehitu gailua eta irakurketa [Modbus gailuak gehitu](#chapter-8) atalaren arabera. Gorde gailua zirriborroan.
5. **Berrikusi eta gorde** atalean aukeratu **Gorde konfigurazioa**. Berrespenean, berrikusi helburua eta Atoma prestatzeari edo RAK eguneratzeari buruzko abisua. Berretsi **Gorde konfigurazioa** aukerarekin. Mantendu USB datu-kablea konektatuta gordetzea baieztatu arte.

Konexioa galtzen bada edo bidalketa baieztatu gabe geratzen bada, konektatu berriro nodo bera USB bidez eta sakatu **Irakurri konfigurazioa**. Alderatu nodoaren konfigurazioa gorde nahi zenuenarekin. Aldaketak ez direla aplikatu egiaztatzen baduzu soilik bidali berriro konfigurazioa.

Nodoak aldaketak aplikatu baditu eta kopia baieztatzea besterik falta ez bada, ez bidali aldaketak berriro. Gatewaya berriro saiatuko da kopia baieztatzen. Nodoak 1.1.0 firmwarea eta berreskuratze-gako aktibo bat baditu, Gatewayak urrunetik baiezta dezake dagoeneko erregistratuta duen kopia jaso duela. Baieztatu gabe jarraitzen badu, konektatu berriro nodo bera USB bidez eta sakatu **Irakurri konfigurazioa**. Baliteke aurreko bertsioetan urrats hori behar izatea.

Nodoak beste bidalketa bat baztertzen badu baieztatu gabeko kopia babesteko lekurik ez duelako, konpondu lehenik kopiarena USB bidez. Eduki osoa alderatzeko, kredentzialak barne, konfigurazioa USB bidez irakurri behar da. Urruneko baieztapenak kopia jaso dela baino ez du adierazten.

Gordetzea baieztatu ondoren, deskonektatu USB datu-kablea ordenagailutik. Elikatu nodoa [Modbus gailuak gehitu](#chapter-8) atalean aukeratutako bide bakarretik. A152-EU868 oinarrian, Atom Litearen USB-C ataka erabiltzen baduzu, konektatu 5 V-eko elikadura-iturri bat eta ez konektatu beste elikadura-iturririk oinarriaren elikadura-sarrerara. Oinarriaren sarrera erabiltzen baduzu, utzi Atomaren USB ataka deskonektatuta. Elikatu Modbus gailua bereiz, fabrikatzaileak adierazitako tentsioarekin eta polaritatearekin. Ireki nodoaren xehetasuna eta egiaztatu irakurketa [Irakurketak kontsultatu eta idazketak egin](#chapter-9) atalaren arabera.

Lehendik dagoen nodo bat editatzeko, ireki [**Ezarpenak**](/?screen=settings&section=home), [**Nodoak**](/?screen=settings&section=nodes) eta [**Editatu nodoa**](/?screen=settings&section=nodes&tab=edit), hautatu **USB bidez** eta sakatu **Irakurri konfigurazioa** aldatu aurretik.

### Konfigurazioa sare bidez irakurri eta bidali

**Konexio-metodoa** eremuan, aukeratu **Sare bidez (LoRa edo NB-IoT)**, hautatu nodoa eta sakatu **Irakurri konfigurazioa**. Pantailan **Nodoarekin konektatzen** ageri den bitartean, Gatewayak automatikoki aukeratzen du konexioa. Zein teknologia erabiltzen ari den jakin bezain laster, aurrerapen-leihoan agertuko da.

Sakatu **Itxi** editoretik irten eta lanean jarraitzeko. Gatewayak konfigurazioa irakurtzen jarraituko du. LoRa bidezko irakurketa ilaran badago eta bertan behera utz badaiteke soilik erabil dezakezu **Utzi**. Sakatu **Ikusi aurrerapena** nodoaren fitxan edo editorean, egoera berriro ikusteko.

Abisua jasotzean, ireki jakinarazpenak kanpaiaren bidez. Sakatu **Ikusi nodoa** eta gero **Ireki irakurritako konfigurazioa**. **Hautatu nodoa** aukeratik ere berreskura dezakezu emaitza, baita saioa berriro hasi ondoren ere. Ez da beste irakurketa bat hasten. Gorde gabeko aldaketarik badago, zirriborroa mantenduko da. Gorde edo baztertu emaitza ireki aurretik. Sare bidezko irakurketak ez ditu kredentzialak jasotzen.

Konfigurazioa bidali ondoren, egiaztatu eragiketaren data, ordua, konexio mota eta identifikatzailea nodoaren fitxan. **Zain** egoeran, Gatewaya nodoaren zain dago. **Bidaltzen** egoeran, transferentzia abian da. **Konfigurazioa aplikatu da** egoerak soilik baieztatzen du nodoak aldaketak aplikatu dituela. Baztertu baditu, begiratu arrazoia eta jarraitu pantailako argibideei.

**Baieztatu gabe** agertzen bada, kontsultatu jatorrizko eragiketa fitxan edo jakinarazpenean. Kontsultatzeak ez du agindua errepikatzen. Oraindik erantzunik ez badago, irakurri konfigurazioa eta alderatu balioak berriro bidali behar den erabaki aurretik.

Irakurketa amaitzean, ireki **Komunikazioak**. Zifratzea aktibatuta badago, **Aldaketarik ez** agertuko da **Sareko gakoa** eremuan. Gakoa aldatzeko, ireki [**LoRa sarea**](/?screen=settings&section=mesh) eta hautatu **Programatu aldaketa koordinatua**.

**Supernodoaren NB-IoT konexioa** atalean, utzi **APN erabiltzaile-izena** eta **APN pasahitza** eremuak hutsik uneko balioei eusteko. Nodoak bi balioak gordetzen ditu, baina ez ditu sare bidezko irakurketan itzultzen. Normala da eremuak hutsik agertzea. Balio berriak bidaltzeko, konexio segurua behar da. Balioak ezabatzeko, konektatu nodoa USB bidez.

Zirriborroan gordetako konfigurazioa ez dago oraindik nodoan aplikatuta. Egiaztatu emaitza eta Zerbitzariarekiko sinkronizazioa. Identitatea ordeztu aurretik egiaztatu helburua.

### Atom Litearen LEDa interpretatu

Begiratu Atom Litearen LEDari, nodoan edo supernodoan. Berdea, horia edo ziana finko dagoenean, berriki berrespen bat jaso da. Segundo batez piztuta eta beste batez itzalita txandakatzen bada, ez da berriki berrespenik jaso.

<!-- figure:24 | Atom Litearen egoera-LEDaren kokapena nodoan eta supernodoan -->

- **Zuria.** Ekipoa abiarazten ari da.
- **Urdina keinuka.** Ordua oraindik sinkronizatu gabe dago edo ez da bidaltzeko biderik aurkitu. Egoerak jarraitzen badu, egiaztatu LoRa lotura eta, supernodo batean, NB-IoT erregistroa.
- **Berdea.** LoRa bidea adierazten du. Argi finkoak Gatewayak harrera baieztatu duela adierazten du.
- **Horia.** Bidalketa supernodo baten bidez egiten da. Argi finkoak supernodoak lagina berriro bidaltzeko hartu duela adierazten du. Horrek ez du esan nahi lagina Zerbitzarira iritsi denik.
- **Ziana.** Supernodoan, argi finkoak MQTT brokerrak NB-IoT bidezko argitalpena baieztatu duela adierazten du.
- **Gorria finko.** Konfigurazioa falta da, baliogabea da edo komunikazioa abiaraztea eragozten duen akats bat dago. Egiaztatu konfigurazioa eta irratia.
- **Gorria poliki keinuka.** Saiakerak agortu ondoren ez dago bidaltzeko biderik. Egiaztatu LoRa estaldura eta lotura edo NB-IoT erregistroa, ekipoaren arabera.
- **Bi distira gorri azkar 6 segundoz behin.** Ohiko adierazpenaren gainetik agertzen dira eta gutxienez Modbusen hiru ziklok jarraian huts egin dutela adierazten dute. Berrikusi busa eta gailua.
- **Morea azkar keinuka.** Ekipoa firmwarea jasotzen ari da. Mantendu elikadura.
- **Morea finko.** Ekipoa RAK irratia prestatzen edo firmwarea instalatzen ari daiteke berrabiarazi aurretik. Mantendu elikadura.

Gorabeherak jarraitzen badu, kontsultatu [Diagnostikoa eta eragiketak kontsultatu](#chapter-18) ataleko USB bidezko diagnostikoa.

- [LoRa eta NB-IoT konfiguratu](#chapter-7)
- [Modbus gailuak gehitu](#chapter-8)

## 7. LoRa eta NB-IoT konfiguratu

Oinarriaren izen komertzialak LoRaWAN aipatzen du. ModuLinkr sistemak LoRa P2P erabiltzen du eta ez du LoRaWAN azpiegiturarik behar. **Jardun errepikagailu gisa** aukerak LoRa bidez birbidaltzen du eta ez du modemik behar. **Eskaini konexio mugikorra inguruko nodoei** aukerak supernodo baten NB-IoT konexioa erabiltzen du inguruko nodoentzat. Partekatutako parametroak [**LoRa sarea**](/?screen=settings&section=mesh) atalean kudeatzen dira. Aukera horiek **Komunikazioak** atalean ezartzen dira nodoa erregistratzean, ekipoa muntatu ondoren.

**LoRa sarea** atalean, aukeratu **Eskualdea** eta doitu **Maiztasuna (Hz)** erabilera-lekuaren eta tokiko araudiaren arabera. Gatewayak eta nodoek maiztasun bera erabili behar dute, haien irratiek eta antenek onartzen duten bandaren barruan. Hautatzaileak EU868, US915, CN470 eta AS923 eskaintzen ditu. Aukera bat hautatzeak ez du bateragarritasun fisikoa egiaztatzen.

**Prestatu NB-IoT modema**

NB-IoT aktibatuta duen operadorearen nano-SIM bat behar da, ekipoa piztean PINik eskatu gabe erabiltzeko prest dagoena. Firmwareak ez du PINa sartzen eta, txartelak eskatzen badu, NB-IoT konexioa ez da APNa konfiguratzera iristen, ezta sarean erregistratzera ere. Galdetu operadoreari txartela muntatu aurretik nola prestatu.

[NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B gailuak SIM7028 du. Ireki aurretik, deskonektatu elikadura eta Grove kablea.

1. Etiketak identifikatzen duen atzeko aldean, kendu hiru torlojuak emandako Allen giltzarekin eta altxatu estalkia kontu handiz.
2. Irekitzean plakaren atzealdea agerian geratzen da. Atera plaka kontu handiz eta irauli barneko irakurgailura iristeko. Mantendu antenaren kable mehea konektatuta, tira egin edo tenkatu gabe.
3. Irristatu metalezko lokailua OPEN markatutako noranzkoan eta altxatu.
4. Jarri nano-SIMa bere kontaktuak irakurgailuko kontaktuei begira dituela, izkina ebakia txartel-euskarriaren formarekin bat etor dadin.
5. Jaitsi lokailua eta irristatu LOCK aldera. Zure bertsioa desberdina bada, egiaztatu bertako markak.
6. Irauli berriz plaka eta jarri jatorrizko posizioan, kablea harrapatu gabe. Jarri estalkia eta finkatu hiru torlojuak.

<!-- figure:11 | U111-Bren atzeko estalkia hiru torlojurekin, plakaren biraketa, barneko irakurgailua, OPEN/LOCK lokailua eta nano-SIMa -->

7. Modema itxi ondoren, konektatu kanpoko antena zelularra U111-Bren SMA konektorera.

<!-- figure:12 | Kanpoko antena zelularra itxitako U111-Bren SMA konektorera konektatuta -->

8. Konektatu Grove kablea modemaren eta Atom Litearen Grove atakaren artean. DTU oinarriaren Grove atakak beste seinale batzuk ditu eta ezin dira trukatu. Zalantzarik izanez gero, egiaztatu markak eta plaken bertsio fisikoak.

Adierazitako modeloetan, Atom Lite plakaren Grove atakak GPIO 26 eta 32 eskaintzen ditu. DTU oinarriarenak GPIO 25 eta 21. Atomak modemaren datuak GPIO 32 bidez jasotzen ditu eta modemera GPIO 26 bidez bidaltzen ditu. Egiaztatu seinaleak eta plakaren bertsioa konektatu aurretik.

<!-- figure:13 | NB-IoT 2 Unit eta Atom Literen ataka lotzen dituen Grove kablea, oinarriaren atakatik bereizita -->

Modema itxita eta elikadura guztiak deskonektatuta daudela, jarraitu [Modbus gailuak gehitu](#chapter-8) ataleko kableatzea multzoari elikadurarik eman gabe.

### Konfiguratu LoRa sarea

[Konfigurazio-kodea eskuratu](../setup/eu.md#chapter-4)

Nodoa erregistratu aurretik, egiaztatu eskualdea eta maiztasuna Gatewayaren berberak direla.

Ireki [**LoRa sarea**](/?screen=settings&section=mesh) eta begiratu **Parametro partekatuak** atalean eskualdea, maiztasuna (MHz) eta nodo kopurua. Maiztasuna Hz-tan sartu behar da. Eremuak editatu bitartean, **Erabiltzen** atalak indarrean dauden balioak erakusten ditu.

Irakurri abisua **Gorde Gatewayan bakarrik** edo **Programatu aldaketa koordinatua** aukeratu aurretik. Gatewayaren konfigurazioa bakarrik aldatuz gero, nodoek konexioa gal dezakete. Aldaketa koordinatua eskualde berean bakarrik egin daiteke.

### Konfiguratu supernodoa

[Nodoak gehitu eta konfiguratu](#chapter-6) ataleko USB erregistroan, **Identitatea** atalean aukeratu **Mota** eta ondoren **Nodoa** edo **Supernodoa (NB-IoTrekin)**. Konfiguratu kanalak **Komunikazioak** atalean.

**Komunikazioak** atalean, **Supernodoaren NB-IoT konexioa** barruan, sartu operadoreak emandako balioa **APN** eremuan, gehienez 32 byte. Operadoreak autentifikazioa eskatzen badu, egiaztatu harekin SIMean edo modemean dagoeneko konfiguratuta dagoela. **APN erabiltzaile-izena** eta **APN pasahitza** eremuek ez dute SIMa desblokeatzen eta ez dute operadoreak modemean konfiguratutako autentifikazioa ordezten. [Nodoak gehitu eta konfiguratu](#chapter-6) atalean gorde ondoren, egiaztatu sare zelularreko erregistroa eta MQTT konexioa, eta baieztatu lagin berri bat Zerbitzarira iritsi dela. Estaldurak bakarrik ez du entrega frogatzen. Ez partekatu kredentzialak.

- [Nodoak gehitu eta konfiguratu](#chapter-6)
- [Modbus gailuak gehitu](#chapter-8)

## 8. Modbus gailuak gehitu

Identifikatu oinarriaren eta landa-gailuaren modeloa eta bertsioa. Deskonektatu elikadura guztiak, USBa barne, eta egiaztatu tentsiorik ez dagoela. Kontsultatu ekipo bakoitzaren markak eta dokumentazioa. A152-EU868 oinarriaren markak `485B`, `485A`, `9-24V` eta `GND` dira. Ez ondorioztatu borneen funtzioa irudietako kokapenetik edo kableen koloretik.

Artikulu honetako irudiak eta kableatzea A152-EU868 oinarriari dagozkio. Beste bertsio bat baduzu, kontsultatu haren eskema eta zehaztapenak konektatu edo elikatu aurretik.

Atom Litea goian eta kable-sarrerak zure aldera daudela, torlojuak behean geratzen dira. Mantendu borne-bloke askea orientazio horretan, oinarriaren markekin alderatzean. Sarrerak begiratzean torlojuak goian uzteko pieza biratzen baduzu, itxurazko ordena alderantzikatzen da.

> **Garrantzitsua**
>
> Egiaztatu ekipo bakoitzak onartzen duen tentsioa eta polaritatea bereizita. Ez aplikatu inoiz landako tentsioa A eta B borneetan, ezta USB edo Grove ataketan ere.

<!-- figure:15 | Lau poloko borne-bloke laranjaren sarrerak, oinarriaren marken arabera -->

### Busa konektatu

1. Egiaztatu bi ekipoen eskemetan zein borne dagozkion datu-pareari. A eta B izenak fabrikatzailearen arabera alda daitezke. Pareaz gain, bi hariko Modbus busak hirugarren eroale bat behar du seinale komunerako. A152-EU868 oinarrian `GND` da borne hori.
2. Borne-blokea askatuta eta tentsiorik gabe dagoela, sartu datu-parearen eroale bakoitza bere bornean eta estutu torlojuak, kobrezko hari solterik utzi gabe.

<!-- figure:16 | A/B parea prestatzea eta torlojuak estutzea, behetik ikusita eta pieza biratu gabe -->

Zunda konektatu aurretik, identifikatu seinale komuna haren eskeman. Fitxak A eta B bakarrik adierazten baditu eta erreferentzia argitzen ez badu, gelditu eta kontsultatu fabrikatzaileari.

- `COM` eroale bereizi bat badago, erabili busaren seinale komun gisa. RS-485 ataka isolatuta badago, mantendu seinale komun horren eta elikaduraren arteko isolamendua.
- Lau hariko zunda batean, erabili elikaduraren itzulera seinale komun gisa fabrikatzaileak hala zehazten badu bakarrik. Ekipoen artean bide komun bat aurreikusita badago, egiaztatu eta ez bikoiztu.

Konektatu parea eta seinale komuna zundara haren eskemaren arabera. Irudietan, busa konektatuta ageri da. Oraingoz, utzi libre nodora doan seinale komunaren muturra.

<!-- figure:20 | Elikadura propioa eta seinale komunerako eroale bereizia dituen tenperatura-zunda -->
<!-- figure:20B | Lau hariko tenperatura-zunda. Konexio hau fabrikatzaileak zundaren elikaduraren negatiboa busaren seinale komun gisa ere erabil daitekeela adierazten badu bakarrik aplikatzen da. -->

3. Dena tentsiorik gabe dagoela, aukeratu hurrengo aukeretako bakarra eta prestatu konexioak, oraindik inolako iturririk konektatu gabe.

   - Atom Litea USB-C bidez 5 V-ekin elikatu nahi baduzu, konektatu busaren seinale komuna oinarriaren `GND` bornera eta utzi `9-24V` libre. Ez konektatu elikadura-iturririk oinarriaren sarrerara.
   - Nodoa oinarritik elikatu nahi baduzu, utzi Atomaren USBa deskonektatuta eta, nodoaren elikadura-iturria tentsiorik gabe dagoela, konektatu haren eroale positiboa `9-24V` bornera. Busaren seinale komunak eta nodoaren elikadura-iturriaren itzulerak `GND` partekatzen dute. Erabili elektrikoki elkartutako hiru sarrerako kanpoko deribazio-konektore bat, eroaleetarako eta korronterako egokia. Konektatu sarreretan bereiz `GND`-tik datorren eroale labur bat, nodoaren iturriaren negatiboa eta busaren seinale komuna. Erabili eroale bakarra borne eta sarrera bakoitzean.

   Prestatu Modbus gailuaren elikadura bereiz, fabrikatzaileak adierazitako tentsioarekin eta polaritatearekin. `COM` bereizia duten adibideetan, zundaren elikadura-iturriaren negatiboa nodoaren deribaziotik kanpo geratzen da. Mantendu iturri guztiak deskonektatuta.

<!-- figure:18 | Seinale komuna GNDra konektatzea nodoaren elikaduraren arabera, A/B erakutsi gabe -->

Modbus serieko gidak seinale komuna zuzenean babes-lurrera (`PE`) konektatzea eskatzen du, ahal dela busaren puntu bakar batean. Kable pantailatua behar da, eta kable bakoitzaren mutur batean pantaila `PE`ra konektatu behar da. Pantailak ez du seinale komuna ordezkatzen. Egiaztatu konexio horiek instalazioaren eskeman. Ez inprobisatu zubirik nodoan.

4. Gailu bat baino gehiago badago, konektatu busa katean eta esleitu Modbus helbide desberdina bakoitzari. Saihestu adar luzeak.
5. Egiaztatu bi muturretan terminazio integratua edo aktibatua dagoen. Behar bada, jarri kableari eta ekipoei dagokien erresistentzia A eta B artean dagokion muturrean. Ez bikoiztu terminazioak eta ez jarri tarteko ekipoetan.

<!-- figure:17 | A eta B arteko terminazioa behar den lekuan bakarrik -->
<!-- figure:21 | Modbus katea, seinale komunarekin eta terminazioak muturretan -->

6. Sartu borne-blokea tentsiorik gabeko oinarrian, torlojuak behera begira dituela. Egiaztatu finkapena eta ekipo bakoitzerako aurreikusitako elikadura. Ez konektatu oraindik iturriak.

<!-- figure:19 | Borne-blokea tentsiorik gabe sartzea, A/B eta seinale komuna konektatuta (USB-C aukera) -->
<!-- figure:22 | LoRa irratia, USB-C bidezko elikadura eta tenperatura-zunda dituen nodoa -->
<!-- figure:22B | Oinarritik elikatutako nodoa. Handitutako irudian nodoaren elikadura-iturriaren negatiboa busaren seinale komunari lotuta ageri da. Zundaren elikadura-iturriaren negatiboa bereiz dago. -->
<!-- figure:23 | USB-C bidezko elikadura, modema eta tenperatura-zunda dituen supernodoa -->

Kableatzea amaituta eta multzoa oraindik elikadurarik gabe dagoela, itzuli [Nodoak gehitu eta konfiguratu](#chapter-6) ataleko USB erregistrora. Hurrengo katalogoa erregistro horretan konfiguratzen da.

### Katalogoa definitu eta egiaztatu

[Nodoak gehitu eta konfiguratu](#chapter-6) atalean nodoa erregistratzean, ireki **Modbus**. Doitu abiadura, parekotasuna eta gainerako ataka-parametroak gailuaren arabera. Hautatu **Gehitu gailua** eta sartu haren Modbus helbidea.

<!-- screen:manual-modbus-port | Nodoaren Modbus atakaren parametroak | Transmisio-abiadura · 9600 · Parekotasuna · Bat ere ez (N) · Gelditze-bitak · 1 · Gehitu gailua -->

<!-- screen:manual-modbus-device | Modbus gailuaren identifikazioa eta helbidea | Modbus 1 · Modbus helbidea 1 · Irakurketak · Idazketak -->

Ireki **Irakurketak**, sakatu **Gehitu irakurketa** eta definitu irakurketa fabrikatzailearen datuekin. Adibide honetan, 3. nodoko Modbus 1 helbideko sentsorerako, hautatu **Atxikitze-erregistroak** 0x03 funtziorako. Erabili zero oinarriko 0 erregistroa, `int16` mota, 0,1 eskala eta °C unitatea. 215 balio gordinak 21,5 °C adierazten du. Egiaztatu aurretik gailuaren eskuliburua eta komunikazio-parametroak. Sakatu **Gorde aldaketak**. Irakurketa zirriborroan geratzen da.

<!-- screen:manual-modbus-read | Tenperatura irakurtzeko erregistroa, mota eta eskala | Atxikitze-erregistroak · 0x03 · Erregistroaren helbidea · 0 · int16 · Eskala · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Tenperatura-irakurketa gailuaren zirriborroan | Modbus 1 · Tenperatura · Atxikitze-erregistroak · Gorde gailua -->

Fabrikatzaileak idazketa jakin bat onartzen badu, ireki **Idazketak** eta sakatu **Gehitu idazketa**. Definitu eragiketa, helbidea eta onartutako balioak. Konfiguratu berrespena eta lotutako irakurketa dagokionean. Sakatu **Gorde aldaketak**. Idazketa zirriborroan geratzen da.

<!-- screen:manual-modbus-write | Gailuak onartzen duen idazketa gehitzeko aukera | 0 idazketa · Gehitu idazketa -->

Sakatu **Gorde gailua**. Gailua zirriborroan geratzen da. Ondoren jarraitu [Nodoak gehitu eta konfiguratu](#chapter-6) ataleko gordetze eta berrespen urratsak konfigurazioa nodoari aplikatzeko.

[**Modbus kontsola**](/?screen=modbus) atalean aukeratu **Gidatua** edo [**Eskuzko RAW**](/?screen=modbus&tab=manual) modua, eta ondoren nodoa eta gailua. Egiaztatu erregistroaren helbidea zero oinarrikoa dela. Berrikusi helburua eta komandoa **Bidali komandoa** sakatu aurretik, eta aztertu erantzuna. Ekipoa aldatzen duen eragiketak berrespen gehigarria eskatzen du. Ez egin idazketarik proba gisa. Emaitza baieztatu gabe badago, egiaztatu egoera fisikoa errepikatu aurretik.

<!-- screen:manual-modbus | Modbus kontsola, helburuaren hautapena eta prestatutako kontsulta | 0x03 · Irakurri atxikitze-erregistroak · Hasierako helbidea (0tik hasita) · 0 · Erregistro kopurua · 1 · 01 03 00 00 00 01 84 0A -->

### Konfiguratu Lirkirekin

> **Garrantzitsua**
>
> **Konfiguratu Lirkirekin** erabili aurretik, egiaztatu hornitzailea, eredua eta API gakoa [**AA laguntzailea**](/?screen=settings&section=ai) atalean konfiguratuta daudela.

1. Modbus gailua irekita dagoela, sakatu **Konfiguratu Lirkirekin** **Gorde gailua** sakatu aurretik. Dagoeneko gorde baduzu, ireki berriro **Editatu** erabiliz.
   - Sartu **Gailuaren eredua** edo erantsi **PDF eskuliburua**.
   - **Aztertu** sakatzean, ModuLinkr-ek konfiguratutako hornitzaileari bidaltzen dio gailuaren eredua, adierazi baduzu. PDF bat erantsi baduzu, fitxategia ere bidaltzen du. Analisiak kostuak sor ditzake.
   - Sakatu **Aztertu**. Proposamenak bisorearen uneko hizkuntzan eskatzen dira.

<!-- screen:manual-modbus-lirki | Lirkiri aztertzeko bidal dakizkiokeen gailuaren datuak | Idatzi gailuaren eredua edo erantsi eskuliburua. · Beste bat (OpenAIrekin bateragarria) zerbitzuak gailuaren modeloa jasoko du dokumentazioa bilatzeko. Kontsultak kostuak eragin ditzake. -->

2. **Irakurketak** eta **Idazketak** ataletan, markatu **Sartu** nahi dituzun proposamenetan. **Zain** atala agertzen bada, berrikusi. Alderatu erreferentziak, funtzioak, helbideak eta formatuak fabrikatzailearen eskuliburuarekin. Egiaztatu eskala eta desplazamendua, baita irakurketa digitaletan ere, dokumentatuta daudenean.

3. Gailurako irakurketa multzokatua edo banakakoa eta transakzioen arteko etena proposatzen badira, egiaztatu dokumentatuta daudela eta aukeratu sartu nahi dituzunak. Transakzioen arteko etena ez da laginketa-aldia.

4. Adibidez, transakzioen arteko etena berrikusteko, sakatu **Eskatu berrikuspena**, idatzi zer berrikusi nahi duzun, sakatu **Bidali Lirkiri** eta egiaztatu proposamena zirriborroan sartu aurretik.

5. Ireki **Doitu kontrola**. Erregistro batean idazteko, aukeratu **Zenbakizko sarrera**, **Aukera-zerrenda** edo **Ekintza-botoia**. Bobinetarako, erabili **Etengailua**. Egiaztatu erregistroak onartzen dituen balioak, kokapena, berrespena eta aukerako irakurketa lotua. Aurrebistak ez du agindurik bidaltzen. Sakatu **Gorde aldaketak** taulara itzultzeko.

6. Idazketa markatu ondoren, **Gehitu egiaztapen-irakurketak** agertzen bada, erabili falta direnak sartzeko. Lehendik dagoen idazketa baten aurkezpena aldatu nahi baduzu, hautatu **Eguneratu aurkezpena soilik**. Identifikatzailea eta erregistroa mantentzen dira.

7. Sakatu **Berrikusi aldaketak** eta egiaztatu helmuga eta aldaketak. Aurkezpenaren eguneraketak edo moduaren edo etenaren aldaketak badaude, sakatu **Aplikatu zirriborroari**. Eragiketa berriak bakarrik badaude, sakatu **Gehitu zirriborroari**. Horrek ez du idazketarik exekutatzen eta ez du konfigurazioa nodora bidaltzen.

Sakatu **Gorde gailua**. Gailua zirriborroan geratzen da. Ondoren jarraitu [Nodoak gehitu eta konfiguratu](#chapter-6) ataleko gordetze eta berrespen urratsak konfigurazioa nodoari aplikatzeko.

- [Irakurketak kontsultatu eta idazketak egin](#chapter-9)
- [Erabili Lirki](#chapter-21)

## 9. Irakurketak kontsultatu eta idazketak egin

[**Sarearen laburpena**](/?screen=overview) atalean, sakatu Sector A nodoaren txarteleko gezia. Adibidean, haren Modbus gailuak 1 helbidea du. Bilatu haren tenperaturarako konfiguratutako izena **Laburpena** fitxako **Irakurketak** atalean. 0,1 eskalarekin, 215 balio gordina 21,5 °C da. Alderatu **Azken irakurketa** eta **Azken jarduera**. Baliteke nodoak lagina hartu ondoren transmititu izana.

Irakurketen egoera egiaztatzeko, kontsultatu xehetasunaren beheko Modbus adierazlea. Jarri erakuslea gainean edo ukitu ukipen-pantailan. Hurrengo kontsultak huts egiten badu, 21,5 °C azken balio balioduna da oraindik, ez neurketa berria. Errenkadak **Daturik ez** adieraz dezake. Tenperatura noiz erregistratu zen egiaztatzeko, kontsultatu [**Datu historikoak**](/?screen=visualization), [Datu historikoak kontsultatu](#chapter-10) atalean.

### Egiaztatu idazketaren helburua

Nodoak kontrolak baditu, **Idazketak** atala **Irakurketak** atalaren azpian agertzen da **Laburpena** fitxan. Adibide bereizi gisa, berrikusi beste gailu batean konfiguratutako kontsigna, eta begiratu helburua eta mugak kontrola ukitu edo balioak aldatu gabe.

> **Garrantzitsua**
>
> Benetako agindua eman aurretik, egiaztatu nodoa, gailua, balioa eta izan dezakeen eragin fisikoa.

Etengailu batek agindua bidal dezake egoera aldatzean. Balio edo aukeretarako erabili **Aplikatu** eta ekintzetarako **Exekutatu**. Berrespen gehigarria idazketan konfiguratuta badago bakarrik agertzen da. Kontsultatu emaitza eta lotutako irakurketa, halakorik badago. Onartzeak berez ez du aldaketa fisikoa frogatzen. Emaitza baieztatu gabe badago, aztertu ekipoa berriro saiatu aurretik.

**Jarduera** atalean berrikusi aginduaren data eta emaitza, eta balio egiaztatua halakorik badago. **Diagnostikoa** atalean egiaztatu datuen ibilbidea, LoRa seinalea eta azken hutsegite erregistratua eskuragarri badago.

- [Arazoak konpondu](#chapter-19)

## 10. Datu historikoak kontsultatu

Ireki [**Datu historikoak**](/?screen=visualization). Hautatu kontsultatu nahi dituzun neurketak edo idazketak. Mugikorrean, ireki **Datuak**; zenbakiak unean hautatutakoen kopurua adierazten du. Aukeratu datuak eta sakatu **Eginda**. **Bilatu izenaren arabera** erabil dezakezu eta **Nodoka** multzokatu.

Vega Clararen adibiderako, hautatu Meteorologia-estazioko haizea. **Hautatu datak eta orduak** atalean, adierazi 2026ko abenduaren 14ko 00:00etatik abenduaren 20ko 10:30 CET arte eta sakatu **Erakutsi aldia**. Egiaztatu agertzen den tartea eta m/s unitatea. Adibideko azken lagina 6,4 m/s da.

Datuak esportatzeko, irakurketak kontsultatzeko eta datuak esportatzeko baimenak behar dituzu.

Neurketak grafikoan eta idazketak taula batean agertzen dira. Neurketak soilik hautatuta, erabili **Deskargatu CSV**. Neurketak eta idazketak hautatuz gero, **Neurketen CSV fitxategia** eta **Idazketen CSV fitxategia** agertzen dira. Idazketak deskargatzeko taulan erregistroak egon behar dira.

Hautapena eta aldia nabigatzaile honetan gordetzeko, ireki **Gordetako ikuspegiak**, sakatu **Gorde uneko ikuspegia**, idatzi izena eta berretsi **Gorde ikuspegia** aukerarekin. Menu horretatik berriro hauta dezakezu ikuspegia.

**Laginak falta badira**

Grafikoak **Aldi honetan ez dago laginik** adierazten badu, mantendu hautapena eta saiatu beste aldi bat. Egiaztatu kaptura-data eta Zerbitzariarekiko konexioa. Laginik gabeko tartea ez da zero balioa.

Eskatu **Lirki** laguntzaileari puntu baten irakurketa-saiakerak, joera edo CSV fitxategia. Txosten pribatu bat programatzeko, aukeratu puntua, maiztasuna (egunero edo astero) eta tokiko ordua. Egiaztatu ordu-eremua. Gatewayak programazio bakoitzeko azken bost txostenak gordetzen ditu. Eskatu Lirkiri zure txostenak erakusteko.

<!-- screen:manual-history | Meteorologia-estazioko haizearen historikoa 2026ko abenduaren 14tik 20ra -->

- [Arazoak konpondu](#chapter-19)

## 11. Alarmak eta jakinarazpenak konfiguratu

Arauak eta hartzaileak kudeatzeko, alarmak kontsultatzeko eta arauak kudeatzeko baimenak behar dituzu. Administratzaileak soilik konfigura dezake SMTP.

Alarmak erregistratzeko ez da posta konfiguratu behar, baina arau bakoitzak gutxienez helbide egiaztatua duen hartzaile bat behar du. Posta bidezko abisuak jasotzeko, sartu posta-zerbitzariaren datuak [**SMTP ezarpenak**](/?screen=settings&section=smtp) atalean, sakatu **Gorde konfigurazioa**, adierazi proba-hartzailea eta erabili **Bidali probako mezua**. Egiaztatu mezua postontzira iristen dela. Helbide bat egiaztatu behar baduzu, gorde [**Nire kontua**](/?screen=settings&section=account) atalean. Egiaztatzeko zain badago eta posta-bidalketa erabilgarri badago, sakatu **Bidali egiaztapen-esteka** eta erabili mezuaren esteka hartzaile gisa aukeratu aurretik.

<!-- screen:manual-profile | Kontuaren helbide elektronikoa eta egiaztapen-egoera | Datu pertsonalak · Irene Alba · Kontaktua · Posta elektronikoa -->

[**Alarmen kudeaketa**](/?screen=settings&section=alarms) atalean ireki **Arauak**, sakatu **Sortu araua** eta aukeratu jatorria, baldintza, dagokionean atalasea eta gutxienez helbide egiaztatua duen hartzaile bat. Haizearen abiadura 6 m/s-tik gorakoa denean alarma aktibatzeko, aukeratu haizearen abiaduraren irakurketa, hautatu **Irakurketa atalasearen gainetik** eta idatzi 6, unitatea m/s bada. Markatu **Aktibatu araua** eta sakatu **Gorde araua**.

Proba-baldintza seguru batekin, egiaztatu irekiera **Aktiboak** atalean eta berreskuratzea **Historia** atalean. Posta konfiguratu baduzu, aztertu bidalketaren emaitza. Posta-zerbitzariak onartzeak ez du berez postontzira iristea bermatzen. Kontsultatu [**Jakinarazpenak**](/?screen=overview&panel=notifications) eta data.

Berreskuratze-jakinarazpena aukerakoa da. Aktibatuta badago eta posta konfiguratu baduzu, egiaztatu bidalketa ere baldintza normaltasunera itzultzean.

**Ezabatu arau bat**

> **Garrantzitsua**
>
> Arau bat ezabatzean, haren alarma irekiak itxi eta zain dauden abisuak bertan behera utziko dira. Historia gordeko da.

Arau bat ezabatzeko, sakatu **Editatu** eta ondoren **Ezabatu araua**.

**Sortu arau bat Lirkirekin**

Txatean arau bat sortzeko, eskatu **Lirki** laguntzaileari abisatzeko haizearen abiadura 6 m/s-tik gorakoa denean. Egiaztatu sentsorea, unitatea eta hartzaileak. Irakurketa zehazki 6 m/s-koa bada, araua ez da aktibatuko. SMTP konfiguratu gabe badago, konfiguratu eta arauari berrekin diezaiokezu, edo posta elektronikorik gabe jarraitu. Baieztatu aldaketa bakoitza bereizita eta egiaztatu araua [**Alarmen kudeaketa**](/?screen=settings&section=alarms) atalean.

Vega Clararen adibidean, 6,4 m/s balioak 6 m/s-ko atalasea gainditzen du. Konparazio horrek bakarrik ez du baieztatzen abisu bat bidali denik.

<!-- screen:manual-alarm | Vega Clarako haize-alarma aktiboa -->

- [Arazoak konpondu](#chapter-19)

## 12. Beste tresna batzuk konektatu

Integrazio bakoitzak bere baimenak ditu. Kontu batek kanpoko MQTT aktibatu eta desaktibatu ahal izateko, bezerorik sortu edo BACnet/IP aldatu gabe, eman kanpoko MQTTaren egoera kontsultatzeko eta zerbitzua aktibatzeko baimenak soilik.

Kanpoko MQTTrako edo MCPrako sarbidea sortzean puntuak aukeratzeko, zerbitzua konfiguratzeko eta haren sarbideak eta kredentzialak kudeatzeko baimenak behar dituzu. Administratzaileak soilik baimendu ditzake kanpoko idazketak edo berraktibatu baimen horiek gordetzen dituen zerbitzu bat. Bisoretik idazteko baimena apartekoa da.

Kanpoko PostgreSQL irakurtzeko soilik da. Lehen bezeroa sortzean aktibatzen da. Horretarako, zerbitzuaren sarbideak eta kredentzialak kudeatzeko baimena behar duzu.

Idazketa batek gailu fisiko bat alda dezake. Kanpoko MQTT edo MCP sarbide bakoitzean gehienez 256 irakurketa eta 256 idazketa hauta daitezke. Guztira puntu bat gutxienez behar da. Identitate edo katalogo aldaketek puntuak berriro baimentzea eska dezakete. MQTT, PostgreSQL edo MCP sarbidea kentzean, bezeroak hura erabiltzeko baimena galduko du. MQTT, PostgreSQL edo MCP sarbidea kentzeko, ireki haren xehetasuna, sakatu **Kendu sarbidea** eta berretsi.

### BACnet/IP

[**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**BACnet/IP**](/?screen=settings&section=bacnet) eta [**Zerbitzua**](/?screen=settings&section=bacnet) fitxa. Markatu **Aktibatu BACnet/IP**, hautatu IPv4 duten LAN interfazeak eta sartu **Gailuaren izena**, **Gailuaren instantzia** bakarra eta **UDP ataka**.

<!-- screen:manual-bacnet | BACnet/IP gailuaren eta sare-interfazeen ezarpenak | Zerbitzua · Desgaituta · Gailuaren instantzia · 1001 · UDP ataka · 47808 -->

Zerbitzua gaituta dagoela, idazketaren bat hautatu eta **Baimendu idazketak baimendutako IP helbideetatik soilik** markatzen baduzu, adierazi baimendutako bezero baten IPv4 helbide bat gutxienez **Idazteko baimena duten IPv4 helbideak** eremuan. Zerrendak gehienez 16 IPv4 helbide baliodun onartzen ditu, komaz bereizita. Irakurketarako soilik ez da zerrenda hau behar. Murrizketarik gabe, BACnet/IPrako sarbidea duen edozein ekipok idatz dezake gaitutako puntuetan.

Gorde gabeko aldaketak badituzu, hautatu **Puntuak** pantaila berean, aldaketak mantentzeko. **Puntuak** fitxan, aukeratutako puntu bakoitzean markatu **Argitaratu** irakurketetan edo **Baimendu** idazketetan. Sakatu **Gorde aldaketak**. Egiaztatu zerbitzuaren egoera eta bilatu objektuak BACnet bezerotik.

Baimenak kentzeko, desmarkatu argitaratu behar ez diren irakurketa- edo idazketa-puntuak eta gorde. Zerbitzua desgaitu ere egin daiteke. Egiaztatu bezeroan kendutako sarbideak ez duela funtzionatzen.

### Kanpoko MQTT

Dagoen Zerbitzari bat erabiltzen baduzu, egiaztatu Zerbitzariaren administratzailearekin kanpoko MQTT prestatuta dagoela eta TCP 8885 baimenduta dagoela.

1. [**Ezarpenak**](/?screen=settings&section=home) atalean, **Integrazioak** taldean, ireki [**Kanpoko MQTT**](/?screen=settings&section=external-mqtt). Prestatuta baina aktibatu gabe badago, sakatu **Gaitu kanpoko MQTTa**. Ondoren sakatu **Sortu sarbidea**.
2. Sartu **Sarbidearen izena** eta hautatu behar diren **Irakurketak** eta **Idazketak** nodo eta gailuaren arabera. **Hautatu guztiak** dagokion zerrendari aplikatzen zaio. Iragazkiarekin, **Hautatu emaitzak** markatu edo desmarkatzeak emaitzak aldatzen ditu eta iragazkitik kanpoko hautapena mantentzen du. Sarbidea sortu aurretik, egiaztatu proposatutako identifikatzailea. **SCADA** izenari `scada` egokitu dakioke edo, hori hartuta badago, `scada_2`.
3. Sakatu **Sortu sarbidea**. Gorde behin bakarrik erakusten den pasahitza eta sakatu **Pasahitza gorde dut**. Galtzen baduzu, kendu sarbidea eta sortu beste bat.

<!-- screen:manual-external-mqtt | MQTT konexioa eta baimendutako kanpoko sarbideak | Martxan · TLS darabilen MQTT zerbitzaria · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Sortu sarbidea -->

**Baimendutako sarbideak** atalean, ireki **SCADA** konexioaren datuak ikusteko eta gaiak kopiatzeko. Nahi duzunean ireki dezakezu fitxa berriro. Pasahitza sarbidea sortzean bakarrik agertzen da.

**Konexioaren datuak** atalean, kopiatu zerbitzariaren izena, `8885` TCP ataka, erabiltzailea eta bezeroaren IDa. Deskargatu konfiantzazko ziurtagiri-emailearen ziurtagiria. Konfiguratu bezeroa MQTT 5 eta TLS erabiliz, egiaztatu zerbitzariaren ziurtagiria ziurtagiri horrekin eta idatzi gordetako pasahitza. Adibide honetan, erabiltzailea eta bezeroaren IDa `scada` dira.

**Jaso neurketak** atalean, zabaldu nodoa eta kopiatu aldagaiaren gaia. **Invernadero** nodoaren kasuan, harpidetu beheko iragazkietako batera. Komodinek baimendutako irakurketak baino ez dituzte hartzen.

| Harpidetza | Iragazkia edo gaia |
| --- | --- |
| Irakurketa guztiak | `scada/data/#` |
| Invernadero bakarrik | `scada/data/invernadero/#` |
| Nodo guztien tenperatura | `scada/data/+/temp` |
| Invernadero nodoko tenperatura | `scada/data/invernadero/temp` |
| Invernadero nodoko hezetasuna | `scada/data/invernadero/hum` |
| Invernadero nodoko presioa | `scada/data/invernadero/pres` |

Egiaztatu lagin berri bat iristen dela. `quality` eremuak `good` ez badio, `value` eremuaren balioa `null` izango da. Laginik jasotzen ez baduzu, egiaztatu TLS konexioa, baimenak eta gaia.

Sarbidea sortzean finkatzen dira gaiak. **Depósito Norte** izenari `deposito-norte` dagokio. Izenik gabeko nodo bati `nodo4` egokitu dakioke, eta Invernadero izeneko bigarren bati `invernadero-5`. Azken zatiak irakurketa identifikatzen du, adibidez `temp1` edo `temp2`.

Nodo bateko bi gailuk `valvula` idazketa-IDa badute, aginduaren eta emaitzaren gaietan `valvula-d1` eta `valvula-d2` bereizten dira. Kopiatu bi gaiak ekintza beretik.

Izena edo hizkuntza aldatuta ere, gaiek bere horretan jarraitzen dute. Ekipoa ordezten baduzu edo katalogoa aldatzen baduzu, baimendu berriro eragindako puntuak.

**Bidali aginduak** aukera idazketak baimenduta badaude soilik agertzen da. Ponparen kasuan, harpidetu lehenik `scada/result/invernadero/bomba` gaira edo, emaitza guztiak jasotzeko, `scada/result/#` iragazkira.

> Ziurtatu irteera aktibatzea segurua dela.

Erabili QoS 1 atxikipenik gabe eta UTF-8 JSON `request_id`, Unix UTC segundoko `expires_at` eta `value` eremuekin. Iraungipena etorkizunean eta jasotzetik gehienez 300 segundora izan behar da.

Adibide hau irteera boolear bati dagokio. Aldatu iraungitze-unea eta eskaeraren identifikatzailea mezua bidali aurretik.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Ondoren, argitaratu mezua `scada/set/invernadero/bomba` gaian.

Bilatu `request_id` bera emaitzan eta egiaztatu `state` eremua. Adibidez, emaitzan `"request_id":"riego_27"` eta `"state":"confirmed"` ageri badira, gailuak idazketa berretsi du busean. `queued` ageri bada, agindua ilaran dago oraindik. Lotutako irakurketa batek balioa egiaztatu duela adierazten du `verified` egoerak soilik.

Brokerraren berrespenak harrera bakarrik baieztatzen du, ez exekuzioa. Kontsultatu emaitza-mezua gailuak ekintza baieztatu edo egiaztatu duen jakiteko. Berrerabili `request_id` eskaera berdinerako bakarrik. Emaitza zalantzazkoa bada, egiaztatu egoera fisikoa errepikatu aurretik. Probatu emandako baimenak bakarrik.

**Lehendik dauden sarbideak.** Fitxan `modulinkr/v1/` aurrizkia agertzen bada, mantendu oraingo kredentzialak eta mezuak. Sarbide bakoitzak formatu bakarra du. Irakurtzeko, harpidetu `modulinkr/v1/{client_id}/measurements/{point_key}` gaira. Idazteko, erabili idazketa-gakoa eta harpidetu `modulinkr/v1/{client_id}/results/{point_key}` gaira `modulinkr/v1/{client_id}/commands/{point_key}` gaian argitaratu aurretik.

Jarri fitxako bezeroaren IDa eta puntuaren gakoa `{client_id}` eta `{point_key}` eremuen ordez, hurrenez hurren. Irakurtzeko eta idazteko gakoak desberdinak dira.

Zerbitzua desgaitzeak baimenak mantentzen ditu. Sarbidea kentzeak kredentzial horiekin eskaera berriak egitea eragozten du. Gatewayari jada emandako agindua amaitu daiteke.

### Irakurtzeko soilik den PostgreSQL

**Azken neurketak DBeaver bidez kontsultatzea**

Erabili DBeaver exekutatuko duzun ordenagailua. [**Ezarpenak**](/?screen=settings&section=home) atalean, **Integrazioak** taldean, ireki [**Datu-baserako kanpoko sarbidea**](/?screen=settings&section=external-database).

> Gorde gako pribatua ordenagailu horretan. Ez itsatsi bisorean eta ez bidali inori. `.pem` fitxategia pasahitzik gabe gordetzen da. Zure kontuari bakarrik eman fitxategia irakurtzeko baimena.

1. Sakatu **Sortu sarbidea** eta idatzi **DBeaver** **Tresnaren izena** eremuan.
2. Sakatu **Gorde gakoa**. Nabigatzaileak gako-parea sortuko du. Egiaztatu `.pem` fitxategia deskargatu dela eta markatu **Gako pribatua gorde dut**. Gako publikoa bakarrik bidaliko zaio ModuLinkr-i. Gako-pare bat baduzu, hautatu **Erabili lehendik dagoen gako bat** eta itsatsi gako publikoa **SSH gako publikoa** eremuan. Erabili OpenSSH formatuko Ed25519 gako publikoa edo 3072 eta 8192 bit arteko RSA gako publikoa.
3. Sakatu **Sortu sarbidea**. Gorde PostgreSQLren pasahitza. Behin bakarrik erakusten da. Galtzen baduzu, kendu sarbidea eta sortu beste bat.

DBeaver-en fitxa berriro irekitzen baduzu, erabili sarbidea sortzean gordetako pasahitza.

<!-- screen:manual-external-database | PostgreSQL datuak irakurtzeko sarbidea eta SSH tunelaren ezarpenak | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Konexioa DBeaver-en konfiguratzea**

1. Sortu **PostgreSQL** motako konexioa eta hautatu ostalariaren bidezko konexioa. Idatzi zehazki `127.0.0.1` zerbitzariaren eremuan eta `5432` atakaren eremuan. Kopiatu datu-basea, erabiltzailea eta pasahitza **PostgreSQL** ataletik.
2. Sakatu **+** eta hautatu **SSH**. Kopiatu **SSH** ataleko zerbitzaria, ataka eta erabiltzailea. Hautatu gako publiko bidezko autentifikazioa eta aukeratu ordenagailuan gordetako gako pribatuaren fitxategia.

> Lehen konexioa onartu aurretik, alderatu DBeaver-ek erakusten duen SHA-256 hatz-marka eta ModuLinkr-ek SSH zerbitzariarentzat erakusten duena. Bat ez badatoz, bertan behera utzi konexioa eta galdetu Zerbitzariaren administratzaileari.

3. Sakatu **Test Connection** konexioa probatzeko. Probak ondo funtzionatzen badu, gorde konexioa. Huts egiten badu, egiaztatu atal bakoitzeko erabiltzailea eta gako pribatua erregistratutako gako publikoari dagokiola.
4. ModuLinkr-en, kopiatu **Azken neurketak** ataleko kontsulta. Ireki SQL editore bat konexio horretan, itsatsi kontsulta eta exekutatu. Egiaztatu datak eta balioak. Errenkadarik agertzen ez bada, egiaztatu Zerbitzariak neurketak jaso dituela. Pasahitza gordetakoan, sakatu **Pasahitza gorde dut**.

`measurements`, `catalog`, `events` eta `alarms` ikuspegiak irakurtzeko baimena bakarrik izango duzu. SSHk konexioa zifratzen du, eta PostgreSQLk SCRAM erabiltzen du tunelaren barruan. Ez ireki 5432 ataka Internetera. Baimena kentzeko, ireki DBeaver-en sarbidea, sakatu **Kendu sarbidea** eta berretsi eragiketa. Sarbide horren SQL saioak itxiko dira.

### Kanpoko laguntzaileentzako MCP

**Laguntzaile batetik tenperatura kontsultatzea**

[**Ezarpenak**](/?screen=settings&section=home) atalean, **Integrazioak** taldean, ireki [**MCP**](/?screen=settings&section=external-mcp). Prestatuta baina aktibatu gabe badago, sakatu **Aktibatu MCP**. **Aktibatuta** egoerak zerbitzua martxan dagoela adierazten du. Irakurketa bat kontsultatzeko, konektatu laguntzailea eta eman irakurketa hori eskuratzeko baimena.

Baimenik ez baduzu, eskatu administratzaile bati zure konturako konexioa baimentzeko.

<!-- screen:manual-external-mcp | MCP zerbitzuaren egoera eta baimendutako sarbideak | Aktibatuta · Autentifikazioa · OAuth 2.1 · Gehitu aplikazioa -->

1. Kopiatu **MCP zerbitzariaren URLa** eta itsatsi laguntzailearen MCP zerbitzarien konfigurazioan. Urrats hauek egiteko, laguntzaileak urruneko MCP zerbitzariak eta OAuth bidezko saio-hasiera onartu behar ditu.
2. Hasi konexioa laguntzailetik. ModuLinkr irekitzen denean, hasi saioa erabili nahi duzun kontuarekin. Egiaztatu aplikazioaren izena eta itzulera-helbidea. Helmuga ezagutzen ez baduzu, utzi eskaera bertan behera.
3. **Irakurketak** atalean, bilatu **Sensor Ambiental** eta markatu **Tenperatura** bakarrik. Utzi markatu gabe historiako kontsultak eta idazketak. Berrikusi kontua eta baimenak **Baimendu** sakatu aurretik.
4. Itzuli laguntzailera eta galdetu «Zein da Sensor Ambiental nodoaren azken tenperatura eta noiz neurtu da?». Alderatu balioa, unitatea eta ordua ModuLinkr-eko nodoaren azken irakurketarekin.

Ireki aplikazioa **Baimendutako sarbideak** atalean. Egiaztatu kontua, baimendutako puntuak eta azken jarduera, halakorik ageri bada. Baimen hori bakarrik kentzeko, sakatu **Kendu sarbidea** eta berretsi eragiketa.

**Konexioak edo kontsultak huts egiten badu**

- **Laguntzaileak bezeroaren IDa eskatzen du.** MCP atalean, sakatu **Gehitu aplikazioa** eta idatzi laguntzailearen izena. Itsatsi laguntzaileak emandako helbidea **Birbideratze-URLa** eremuan, aldatu gabe. Egiaztatu kontua **Erabiltzaile-kontua** eremuan. Hautatu irakurketa eta sakatu **Baimendu**. Kopiatu bezeroaren IDa eta laguntzaileak eskatzen dituen OAuth datuak. Konektatu berriro eta hasi saioa kontu horrekin. Aplikazioa erregistratzeak berez ez du datuak eskuratzeko baimenik ematen.
- **Aplikazioa ez da agertzen.** Garbitu iragazkia. Zerrenda hutsik badago, eskatu MCP sarbideak kudeatzen dituenari aplikazioa erregistratzeko. Zerrenda kargatzen ez bada, egiaztatu Zerbitzariarekiko konexioa eta saiatu berriro.
- **Baimena emateko orria ez da irekitzen.** Egiaztatu zerbitzuaren helbide osoa eta laguntzaileak OAuth onartzen duela. Eskaera iraungi bada, hasi beste bat laguntzailetik.
- **Ez duzu tenperaturarik jasotzen.** Egiaztatu saioa hasi duen kontuak **Tenperatura** irakurtzeko baimena duela eta nodoak duela gutxiko irakurketa bat duela. Ekipoa edo katalogoa aldatu bada, berrikusi puntuaren baimena.

**Automatizazio bat konektatzea**

Sakatu **Konektatu automatizazioa**, idatzi programaren izena, aukeratu behar dituen puntuak eta sakatu **Baimendu**. Erabili programaren zerbitzu-kredentzialak. Kopiatu bezeroaren IDa eta gorde sekretua automatizazioaren kredentzial-kudeatzailean irten aurretik. Behin bakarrik erakusten da. Ez partekatu kontu pertsonalik.

**Administrazioa eta baimenak**

Aplikazioa **Erabili erregistratutako aplikazioa** atalean ageri bada, hautatu aplikazioa, jarri izena sarbideari eta aukeratu kontua eta puntuak. Beste kontu baten izenean baimena eman badezakezu, egiaztatu zer kontu hautatu duzun baimena eman aurretik.

Hautatu **Irakurketak** eta **Idazketak** bereizita. **Hautatu guztiak** zerrenda bakoitzari dagokio. Iragazkia aktibo dagoela, **Hautatu emaitzak** aukerak zerrenda horretako emaitzak markatu edo desmarkatzen ditu, eta iragazkitik kanpoko hautapena mantentzen du. Irakurtzeko soilik den aplikazioak ez du idazketa-punturik eskaintzen. Aplikazioak historikoa kontsultatu behar badu, hautatu gutxienez irakurketa bat eta markatu **Baimendu historikoa eta estatistikak kontsultatzea**. Azken irakurketa kentzean, laukia desmarkatu eta desgaitu egiten da.

Zerbitzariaren administratzaileak zerbitzua, PostgreSQLrekiko konexioa eta `/mcp` eta `/.well-known/oauth-protected-resource/mcp` bideetarako HTTPS sarbidea prestatu behar ditu. Egiaztatu aurkikuntza-dokumentuak baliabide eta jaulkitzaile zuzenak adierazten dituela.

Konfiguratu OAuth bezeroan. Erabiltzaile-kontu batekin, hasi saioa erregistratutako itzulera-helbidea eta PKCE erabiliz. Agenteak zerbitzu-kontua erabiltzen du `client_credentials` bidez. Bezeroak tokena lortu eta aurkezten du. Eskatu oinarrizko `modulinkr.mcp.read` esparrua. Idazteko, gainera, idazketa gaituta duen aplikazioa, `modulinkr.mcp.write` eskatzea eta idazketa-puntu bakoitzaren baimena behar dira.

Gailuan eragin gabe egiaztatzeko, irakurketa badago erabili `list_points` eta `get_latest_reading`. Sarbidea idazteko bakarrik bada, erabili `list_write_points`. MCP desgaitzeak baimenak mantendu eta zain dauden eskaerak blokeatzen ditu. Gatewayak bildutako agindua amaitu daiteke.

Baimendutako irakurketa bakoitzari dagokion nodoaren egoera kontsultatzeko, erabili `get_network_status`. LoRa bidez zuzenean jasotako azken seinalea kontsultatzeko, erabili `get_lora_signal`. Baimendutako irakurketak dituzten nodoak soilik zenbatzen dira. Egiaztatu noiz jaso zen seinalea. RSSI edo SNR daturik ez badago, balioa ezezaguna dela adierazten da.

- [Erabiltzaileak eta baimenak administratu](#chapter-13)

## 13. Erabiltzaileak eta baimenak administratu

Administratzaile-kontu batekin, ireki [**Erabiltzaileak eta sarbidea**](/?screen=settings&section=users) [**Ezarpenak**](/?screen=settings&section=home) atalean eta hautatu **Sortu erabiltzailea**. Sartu beharrezko datuak, profila eta **Baimenak** salbuespenak. Aukeratu **Esteka posta elektronikoz** eskuragarri badago edo **Aldi baterako pasahitza**. Berrikusi datuak eta sakatu **Sortu erabiltzailea**.

Amaitzean, kontuaren fitxa irekiko da, baita erabiltzaile-izena letra xehez agertzen bada ere. **Aldi baterako pasahitza** aukeratu baduzu, egiaztatu «Erabiltzailea behar bezala sortu da.» mezua agertzen dela. Eman pasahitza kanal seguru baten bidez. Erabiltzaileak aldatu egin beharko du saioa hastean.

**Esteka posta elektronikoz** aukeratu baduzu, egiaztatu bidalketaren emaitza. «Erabiltzailea sortu da. Aktibazio-esteka bidali da.» agertzen bada, eskatu erabiltzaileari esteka irekitzeko, helbidea egiaztatzeko eta pasahitza sortzeko.

«Erabiltzailea sortu da. Ezin izan da aktibazio-esteka bidali.» agertzen bada, kontua sortuta dago. Egiaztatu helbidea eta SMTP konfigurazioa. Kontuaren fitxan, ireki **Segurtasuna** eta sakatu **Bidali berriro aktibazio-esteka**. Mezua soilik bidaliko da berriro.

Kontua sortu den baieztatzeke badago, sakatu **Kontsultatu egoera** emaitza ikusteko, eskaera berriro bidali gabe. «Ezin izan da erabiltzailea sortu.» agertzen bada, begiratu arrazoia eta zuzendu datuak berriro saiatu aurretik.

### Profilak alderatu eta baimenak doitu

Sakatu **Konparatu profilak**. Mugikorrean, sakatu **Profilak** eta mugitu taula horizontalean. Zabaldu integrazio bakoitza haren baimenak ikusteko.

**Kontsulta** profileko kontu berriek irakurketak eta datu historikoak kontsulta ditzakete, datuak esportatu eta alarmak, diagnostikoak eta integrazio bakoitzaren egoera ikusi. **Eragiketa** profilekoek idazketa-aginduak bidali, nodoak berrabiarazi eta abisuak baieztatu ere egin dezakete.

Lehendik dauden kontuek aurreko baimenei eusten diete, behar denean salbuespenak ezarrita. Ireki **Baimenak** kontuaren fitxan eta alderatu benetako baimenak profilekoekin. Eskuordetu daitekeen ekintza bakoitzerako, aukeratu **Profilaren arabera**, **Baimendu** edo **Ukatu**. Ezin dituzu zeure baimenak zabaldu.

Giltzarrapoak administratzaileak bakarrik egin ditzakeen ekintzak adierazten ditu, hala nola babeskopiak leheneratzea, SMTP konfiguratzea, kontuak, profilak eta segurtasun-politikak kudeatzea, sistema berrezartzea eta kanpoko idazketak baimentzea.

### Berreskuratu edo aldatu sarbidea

Sarbidea berreskuratzeko, saioa hasteko orrian esteka eskatu edo administratzaileari pasahitza berrezartzeko eskatu daiteke.

Kontua aldatzeko, hautatu, editatu datuak edo baimenak eta sakatu **Gorde aldaketak**.

Desgaitzeko, gorde edo baztertu egiteko dauden aldaketak eta sakatu **Desgaitu kontua**. Kontuak sarbidea galduko du eta haren saioak itxiko dira. Berrikusi abisua berretsi aurretik. Sarbidea berreskuratzeko, erabili **Gaitu kontua**. Mantendu administrazio-sarbidea berreskuratzeko bide bat. Kudeaketa erabilgarri ez badago edo kontsultarako soilik bada, egiaztatu baimenak eta identitate-zerbitzuaren erabilgarritasuna. Zerrenda zaharrak ez du uneko egoera baieztatzen.

### Ezabatu kontua

> **Garrantzitsua**
>
> Ezabatzea ezin da desegin eta Zerbitzari honetako Gateway guztiei eragiten die. Saioak itxi eta datu pertsonalak eta Lirkiko elkarrizketak ezabatzen dira. Neurketak eta jarduera-erregistroa gordetzen dira.

Kontu bat ezabatzeko administrazio-baimenak behar dira. Hautatu kontua, gorde edo baztertu egiteko dauden aldaketak eta sakatu **Ezabatu erabiltzailea**. Berrikusi ondorioak, idatzi erabiltzaile-izen zehatza eta berretsi **Ezabatu erabiltzailea** aukerarekin. Ezin dira ezabatu norberaren kontua, hasierako administratzailearena eta azken administratzaile aktiboarena. Gateway bat deskonektatuta badago, haren datu pertsonalak ezabatzeko zain geratzen dira berriro konektatu arte. Sakatu **Eguneratu egoera** hori egiaztatzeko.

<!-- screen:manual-users | Instalazioko erabiltzaileen eta sarbidearen zerrenda -->

- [Segurtasuna eta ziurtagiriak konfiguratu](#chapter-14)

## 14. Segurtasuna eta ziurtagiriak konfiguratu

[**Ziurtagiriak**](/?screen=settings&section=certificates) atalean identifikatu Gatewayaren, Zerbitzariaren edo ekipoaren ziurtagiria eta berrikusi jaulkitzailea, indarraldia eta estalitako helbideak. Ziurtagiri partekatu batek APIari, kanpoko MQTTri eta saio-hasierari eragin diezaieke. Aldatu aurretik egiaztatu gakoa eta bezeroen konfiantza.

<!-- screen:manual-certificates | Ziurtagiriak eta baliozkotasun-datak | Gatewayaren web-interfazea · Iraungitzea · 2027-12-20 10:30 · Indarrean -->

### Berritu ziurtagiria

Dagoen ziurtagiri baterako erabili **Berritu orain**. Ikusleak oraindik ziurtagiririk ez badu eta aukera eskaintzen bada, erabili **Prestatu ziurtagiria**. Ziurtapen-agintaritzarako erabili **Prestatu aldaketa**. Gaitzen direnean, erabili **Baliozkotu ziurtagiria** eta ondoren **Instalatu ziurtagiria**. Egiaztatu eragindako konexioak. Ez onartu ustekabeko hatz-markarik jatorria egiaztatu gabe. Supernodoaren prozedura desberdina izan daiteke.

- [Gatewaya konfiguratu](#chapter-4)

## 15. ModuLinkr pertsonalizatu

Konfiguratzeko baimenarekin, ireki [**Ezarpenak**](/?screen=settings&section=home), [**Itxura**](/?screen=settings&section=appearance) eta **Hizkuntza**. Hizkuntza hautatzean Gatewayarentzat eta haren pantailarentzat gordetzen da eta ikuslea birkargatzen da. [**Itxura**](/?screen=settings&section=appearance) atalean kolore modua ere alda dezakezu. [**Nire kontua**](/?screen=settings&section=account) atalean kontsultatu datu pertsonalak eta segurtasuna.

<!-- screen:manual-appearance | Gaiaren eta koloreen aurrebista | Kolore-modua · Hizkuntza · Euskara · Paleta · Letra-tipoa -->

### Egiaztatu ordu-eremua

[**Ordu-eremua**](/?screen=settings&section=timezone) atalean egiaztatu ordu-eremua eta erabili **Gorde ordu-eremua** aldatzen baduzu. Ondoren programatzen diren nodo-eguneratzeei eragiten die. [**ModuLinkr-i buruz**](/?screen=settings&section=about) atalean kontsultatu bertsioa, lizentzia eta hirugarrenen oharrak.

- [Datu historikoak kontsultatu](#chapter-10)

## 16. Sistema eta gailuak eguneratu

> **Garrantzitsua**
>
> 1.0.0 bertsioko bisoreak ezin du 1.1.0 bertsioa zuzenean instalatu. Ez erabili instalazio berrietarako instalatzailea martxan dagoen Gateway bat eguneratzeko.

**1.1.0 bertsiotik eguneratzea**

1.2.0 bertsioan aldatu egin da ostalariaren eguneratzailea. Bisorean jarraitu aurretik, eskatu ekipo bakoitzeko administratzaileari `shared/protocol/software-updates.md` fitxategiko «Renovar el actualizador del anfitrión» ataleko urratsak egiteko.

> 1.2.0 bertsioko `update-tools.tar.gz` erauzi aurretik, egiaztatu `SHA256SUMS` fitxategiaren sinadura beste bide batetik lortutako konfiantzazko gako publiko batekin. Alderatu paketearen kontrol-batura sinatutako fitxategian ageri denarekin. Egiaztapenen batek huts egiten badu, eten eguneratzea.

1. Berritu lehenik Zerbitzariaren eguneratzailea. Erabili `refresh native server` eragiketa jatorrizko instalazioetan eta `refresh compose server` Docker Compose bidezkoetan.
2. Instalatu Zerbitzariaren paketea bisoretik. Jarraitu aurretik, egiaztatu Zerbitzaria irakurketak jasotzen ari dela.
3. Hori egiaztatu ondoren bakarrik berritu Gatewayaren eguneratzailea. Erabili `refresh native gateway` edo `refresh compose gateway`, instalazio motaren arabera. Raspberry Pi-ren irudiak jatorrizko modua erabiltzen du.
4. Instalatu Gatewayaren paketea bisoretik. Egiaztatu instalatutako bertsioa eta Gatewayaren eta Zerbitzariaren arteko komunikazioa.

Instalazio berriek badute dagoeneko behar den eguneratzailea.

Kontuaren fitxan egiazta dezakezu Gatewayaren eguneraketak berehala instalatzeko baimena mantentzen duzun. Eguneraketak programatzeko edo Zerbitzaria eguneratzeko, dagokion eguneratze-baimena behar duzu.

Ireki [**Ezarpenak**](/?screen=settings&section=home) atala, hautatu **Eragiketa** eta ireki [**Eguneratzeak**](/?screen=settings&section=updates). Berrikusi lehenik abian dauden eta programatutako eragiketak. Alderatu Zerbitzariaren, Gatewayaren, LoRa irratiaren eta nodoen bertsio instalatuak eta erabilgarriak.

Sakatu **Bilatu eguneratzeak** edo aktibatu **Bilatu eguneratzeak egunero**. Egiaztatu osagaia, bertsioa, baldintzak eta bertsioaren oharrak. Egin babeskopia eta planifikatu zerbitzuaren etenaldia. **Deskargatu** sakatzean, paketea prestatu eta osorik dagoela egiaztatzen da. Gatewaya edo Zerbitzaria eguneratzeko, sakatu **Instalatu** eta berretsi instalazioa beste urrats batean. Gatewayak ikuslea eta komunikazioak berrabiaraz ditzake. Zerbitzariak zerbitzuak aldi baterako geldi ditzake.

Paketea deskargatu aurretik eta zerbitzuak gelditu aurretik, Gatewayak bolumen bakoitzean dagoen leku librea egiaztatzen du. Aldi baterako fitxategiak, berreskuratzea eta irakurketetarako lekua hartzen ditu kontuan. Docker Compose erabiliz gero, irudi berria ere bai. Lekurik falta bada, askatu adierazitako tokia dagokion bolumenean, bidaltzeke dauden irakurketak ezabatu gabe, eta saiatu berriro.

Gatewayak sinadura, deskargaren eta erauzitako edukiaren tamainak eta SHA-256 aztarna egiaztatzen ditu. Egiaztapenak huts egiten badu, gelditu instalazioa eta egiaztatu paketearen jatorria eta bertsioa.

> **Ezin izan da nodoen firmwarea egiaztatu.** Baliteke fitxategia hondatuta egotea edo beste gako batekin sinatuta egotea. Segurtasunagatik blokeatu da instalazioa.

<!-- screen:manual-updates | Osagaien eguneratze-egoera | Gatewaya · Instalatuta · 1.2.0 · Erabilgarri · 1.2.0 -->

Sakatu **Ikusi nodoak** aukera **Nodoak** errenkadan, **Eguneratu nodoak** irekitzeko. Mugikorrean, ukitu errenkadako gezia. Firmwarea instalatzeko baimena baduzu baina sareko datuak irakurtzekorik ez, erabili **USB bidez** fitxa.

### Eguneratu nodoak USB bidez

> **Garrantzitsua**
>
> Oinarriak kanpoko elikatze-iturri bat badu, deskonektatu iturria USB kablea konektatu aurretik.

USBak elikatzen ditu Atoma eta haren oinarria. Zundek beren elikatze-iturria izan dezakete. Ireki [**USB bidez**](/?screen=settings&section=updates&tab=usb) fitxa eta konektatu Atoma ordenagailura USB datu-kable batekin. Sakatu **Hautatu nodoa USB bidez** eta eman ataka erabiltzeko baimena. Beste gailu bat hautatzeko, sakatu **Aldatu nodoa**. Nabigatzaileak Web Serial onartzen ez badu, erabili Chrome edo Edge ordenagailu batean. Baimena baduzu, sare bidez ere egunera dezakezu.

> **Garrantzitsua**
>
> Utzi USB kablea konektatuta eta fitxa hau irekita eguneratzea amaitu arte.

Egiaztatu nodoaren identitatea eta bertsioak. Oinarria bateragarria ez bada, ASR6501 adibidez, gelditu eta egiaztatu erreferentzia. RAK irrati bateragarria baduzu, sakatu **Eguneratu RAK** beharrezkoa bada eta aukera gaituta badago soilik. Irratia onartu eta nodoarentzako beste bertsio bat erabilgarri dagoenean, sakatu **Hasi eguneratzen** eta egiaztatu emaitza.

### Eguneratu sarearen bidez

> **Garrantzitsua**
>
> Sare bidezko eguneratzea programatu aurretik, berrikusi haren ondorioak. Erreserbak LoRa sare osoari eragiten dio, eguneratzen ez diren nodoei ere bai. Irratia erreserbatuta dagoen bitartean ez da irakurketarik egingo. Tarte horretan ez da daturik egongo historian. Zain dauden laginak gordeko dira.

Hautatu nodoak [**Sare bidez**](/?screen=settings&section=updates&tab=mesh) fitxan. Gatewayak erabakitzen du firmwarea nola bidali, LoRa bidez zuzenean edo errepikagailu baten bitartez, edo NB-IoT bidez. Irudia falta bada, egiaztatu paketearen egoera laburpenean.

Irratia erreserbatu ezean, nodoek irakurketak egiten jarraituko dute eta ohiko transmisio-mugari eutsiko zaio. Eguneratzeak iraun bitartean irakurketak eteteko, markatu **Erreserbatu irratia firmwarea eguneratzeko ezarritako ordutegian**. Erreserbak berez ez du muga aldatzen.

**Baimendu bidalketa lan-zikloaren ohiko mugarik gabe** aukera berariaz gaitutako saiakuntza-banku isolatu batean soilik erabil daiteke. Erreserbatu irratia lehenik. Transmiti dezaketen ekipo guztiek erreserba berretsitakoan azkartuko da bidalketa, ezarritako ordutegiaren barruan. Berrespenen bat galduz gero, bidalketa ez da gehiago azkartuko.

Erreserba kentzean, bidalketa azkarraren aukera desmarkatu eta desgaitu egiten da. Instalazio automatikoa bereiz hautatzen da. Eguneratzea pausatu, bertan behera utzi edo amaitzean, edo ordutegia bukatzean, irratia libre geldituko da eta irakurketak berriz hasiko dira.

Sakatu **Ezarri ordutegia**, hautatu ordutegia eta sakatu **Berrikusi eguneratzea**. Egiaztatu erreserba **Programatu** sakatu aurretik. Geroago erabaki nahi baduzu, sakatu **Gorde zirriborroa**.

Ireki **Ikusi aurrerapena**. Abioa berretsi duten nodoak soilik zenbatzen dira eguneratutakoen artean. **Konexioaren zain** egoerak adierazten du oraindik ez dagoela komunikazio-biderik. **Baieztatu gabe** agertzen bada, sakatu **Egiaztatu bertsioa** Gatewayak jasotako azken bertsioa kontsultatzeko, firmwarea berriro bidali aurretik.

### Gatewayaren USB irratia

Gatewayaren LoRa irratia eta nodoaren RAK irratia gailu desberdinak dira. Eguneratzeak LoRa sarea eteten du. Utzi irratia Gatewayari USB bidez konektatuta. Sakatu [**Ikusi xehetasunak**](/?screen=settings&section=updates&tab=radio) aukera **LoRa irratia** errenkadan. Egiaztatu bertsioak eta sakatu **Eguneratu irratia**. Irratiak erantzuten ez badu, erabili **Berreskuratu software bidez** firmwarea berriro instalatzeko. USB ataka eta konexioa egiaztatzeko, ireki [**Gatewayaren LoRa irratia**](/?screen=settings&section=radio) orria **ModuLinkr sarea** atalean. Emaitza argi ez badago, egiaztatu gailuaren identitatea eta bertsioa berriro saiatu aurretik.

<!-- screen:manual-radio | Gatewayaren LoRa irratian instalatutako bertsioa | Irratiaren firmwarea · Instalatuta · 1.0.0 -->

### Eguneratzeen historia kontsultatzea

Sakatu **Eguneratze guztiak** laburpenera itzultzeko. Sakatu **Ikusi dena** aukera **Historia** atalean eta ireki [**Eguneratzeen historia · Sare bidez**](/?screen=settings&section=updates&tab=history). Artxibatutako kanpainak ere ikus ditzakezu **Artxibatuak** fitxan.

Katalogoak osagai bakoitzaren azken emaitza eta uneko programazioa gordetzen ditu. USB bidezko azken saiakerak Gatewayaren erregistrotik hartzen dira. Irratiaren zerbitzuak gehienez zortzi eragiketa gordetzen ditu memorian. Zerbitzua berrabiaraziz gero, historia hori gal daiteke.

- [Diagnostikoa eta eragiketak kontsultatu](#chapter-18)

## 17. Babeskopiak sortu eta leheneratu

Aukeratu babestu nahi duzun ekipoa. Zerbitzaria berreskuratzeko, egiaztatu lehenik saioa has dezakezun. Gatewaya leheneratzeko, ireki abian jartzeko laguntzailea.

[Babeskopia batetik leheneratu](../setup/eu.md#chapter-2)

### Babeskopiak sortu eta programatu

[**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**Babeskopiak eta berreskuratzea**](/?screen=settings&section=backups) eta [**Babeskopiak**](/?screen=settings&section=backups) fitxa. Aukeratu Gatewaya edo Zerbitzaria. Zerbitzarirako SSH baimena eskatzen bada, egiaztatu sarbidea. Sinkronizatzeko zain dauden nodoen aldaketak sartzeko, markatu **Zifratu babeskopia** Gatewayaren kopian, sortu aurretik. Kopia zifratzen baduzu, sartu eta berretsi pasahitza eta gorde bereizita. Sakatu **Egin babeskopia**.

Zerbitzariaren eskuzko kopia bat sortzean, pantailak **Babeskopia berreskuratzeko hatz-marka** erakusten du. Kopiatu une horretan 64 karaktere hamaseitarrak eta gorde bereizita, Zerbitzariaren identifikazioarekin eta datarekin batera. Gordetako kopien zerrendak ez du hatz-marka erakusten. Zerbitzariaren sinadura-gako publikoaren SHA-256 hatz-marka da, ez fitxategiaren hash balioa, ez SSH edo TLS hatz-marka bat.

Zerbitzariaren kopiak programatu aurretik, eskuzko kopia bat sortzea eta hatz-marka horrela gordetzea gomendatzen da. Sinadura-gako bera erabiltzen den kopia automatikoetarako balio du. Gakoa aldatzen bada, egiaztatu aldaketa arduradunarekin bide independente baten bidez, sortu beste eskuzko kopia bat hatz-marka berria erregistratzeko eta gorde aurrekoa ere kopia zaharrak identifikatzeko.

Babeskopiak sortzeko baimena baduzu, saio honetan sortutakoak deskarga ditzakezu. Administratzaileak gordetako babeskopia guztiak ikus ditzake. Administratzaileak soilik lehenera ditzake.

**Gordetako babeskopiak** atalean egiaztatu ekipoa eta data, eta sakatu **Deskargatu**.

Kopia automatikoetarako konfiguratu [**Sareko biltegiratzea**](/?screen=settings&section=backups&tab=schedule) ekipo bakoitzerako eta gorde datuak. [**Programazioa**](/?screen=settings&section=backups&tab=schedule) atalean aukeratu ekipoa eta markatu **Gaitu babeskopia automatikoak**. Hautatu maiztasuna, ordua, ordu-zona eta gordeko diren kopien kopurua. Gatewayaren kopia automatikoan sinkronizatzeko zain dauden nodoen aldaketak sartzeko, markatu **Zifratu babeskopiak** programazioan, eskatzen bada, sartu eta berretsi pasahitza, eta gorde bereizita. Sakatu **Gorde aldaketak**. Egiaztatu **Egindako azken babeskopia** eta **Helburura bidalitako azken babeskopia**, eta egiaztatu kopietara sar zaitezkeela.

<!-- screen:manual-schedule | Babeskopien programazioa | Inaktibo · Sareko biltegiratzea · Helbururik ez · Ordutegia -->

<!-- screen:manual-backup | Babeskopien eta berreskuratzearen orria ezarpenetan -->

### Nodo baten kopia egiaztatu

> **Garrantzitsua**
>
> USBak elikatzen ditu bai Atoma bai haren oinarria. USBa konektatu aurretik, deskonektatu oinarriaren kanpoko elikatze-iturria. Utzi deskonektatuta USBa erabiltzen duzun bitartean.

Konektatu Atoma USB bidez nabigatzailea duen ordenagailura. [**Ezarpenak**](/?screen=settings&section=home), [**Nodoak**](/?screen=settings&section=nodes) eta [**Editatu nodoa**](/?screen=settings&section=nodes&tab=edit) atalean hautatu **USB bidez** eta sakatu **Irakurri konfigurazioa**. Sare bidezko irakurketak kredentzialak baztertzen ditu. Aldeak badaude edo kopia falta bada, egiaztatu nodoaren identitatea eta zein bertsio gorde nahi duzun. Aukerak agertzen direnean, **Gorde nodoaren konfigurazioa** aukerak nodoaren uneko konfigurazioa Zerbitzarira bidaltzen du eta sinkronizatzeko zain gera daiteke. **Aplikatu zerbitzariaren kopia** aukerak nodoaren konfigurazioa gainidazten du USB bidez, Zerbitzariaren kopia osoarekin. Mantendu USBa konektatuta emaitza eta sinkronizazioa egiaztatu arte.

### Zerbitzaria saioa hasteko pantailatik leheneratu

[**Babeskopiak eta berreskuratzea**](/?screen=settings&section=backups) atalean ireki [**Leheneratu zerbitzaria**](/?screen=settings&section=backups&tab=restore). Eragiketak Zerbitzariaren datuak ordezten ditu, ez Gatewayarenak. Leheneratzean MCP desgaitu eta haren sarbideak ezabatzen dira. Berrikusi integrazioak eta baimendu berriro beharrezkoak direnak soilik berreskuratu ondoren.

<!-- screen:manual-restore-server | Zerbitzaria saio ireki batetik leheneratzea | Babeskopiaren jatorria · Fitxategia · Sareko biltegiratzea · Egiaztatu babeskopia -->

### Zerbitzaria sarreratik berreskuratu

Berreskuratzea behar izan aurretik, hasi saioa administratzaile-kontu batekin eta ireki **Babeskopiak eta berreskuratzea** eta **Leheneratu zerbitzaria**. Sakatu **Sortu kodea** eta gorde Gatewaytik kanpo: behin bakarrik erakusten da. Kode bat badago, **Ordeztu kodea** aukerak berrespena eskatzen du, aurrekoa baliogabetzen du eta irekita dagoen berreskuratze-saioa ixten du. Kodearen sorrera baieztatzen ez bada, egiaztatu egoera berriro saiatu aurretik.

Identitate-hornitzaileak ez badu erantzuten eta saioa hasteko pantailan [**Berreskuratu zerbitzaria**](/recover-server) eskaintzen bada, ireki aukera hori. Aukera agertzen ez bada edo berreskuratzeko koderik ez baduzu, kontsultatu instalazioaren arduradunari sarbidea berreskuratzeko. Prozedura hau ezin da desblokeatu hasierako kodearekin, bigarren faktoreko kode pertsonalekin edo kopiaren hatz-markarekin. Kodea baduzu, sartu **Gatewaya berreskuratzeko kodea** eremuan, sakatu **Jarraitu**.

<!-- screen:manual-recovery | Zerbitzaria leheneratzeko Gatewayaren berreskuratze-kodearen eremua -->

### Egiaztatu babeskopia eta leheneratu Zerbitzaria

> **Garrantzitsua**
>
> Leheneratu edo ekipoen konexioa berreskuratu aurretik, identifikatu LoRa irratia eta nodo bakoitzaren oinarria. Egiaztatu haien irratiek eta antenek kopiaren banda onartzen dutela. Ezin badituzu identifikatu edo banda bat ez badator, gelditu berreskuratzea.

> **Garrantzitsua**
>
> Leheneratzean, Zerbitzariko datuak ordeztu, MCP desgaitu eta haren sarbideak ezabatuko dira. Berretsi aurretik, egiaztatu helburua eta gorde behar dituzun datuen kopia bat.

1. Aukeratu **Fitxategia** edo **Sareko biltegiratzea** jatorri gisa. **Fitxategia** aukeratzen baduzu, sakatu **Aukeratu fitxategia** eta hautatu kopia. Sareko kopiarako, helburua gordeta badago aukeratu kopia bat zerrendatik. Bestela, sartu haren datuak, sakatu **Bilatu babeskopiak** eta aukeratu kopia.
2. Sakatu **Egiaztatu babeskopia**. Zifratuta badago, sartu pasahitza eta sakatu berriro **Egiaztatu babeskopia**. Laburpenean egiaztatu ekipoa eta data, eta agertzen den bertsioa Zerbitzariarenarekin bat datorrela. Beharrezkoa bada, erabili bertsio bereko instalatzailea.
3. Egiaztatu gordetako hatz-marka kopia horretarako erabili zen sinadura-gakoari dagokiola. Erreferentzia fidagarririk ez baduzu, ez berretsi leheneratzea. Sartu haren 64 karaktere hamaseitarrak **Babeskopia berreskuratzeko hatz-marka** eremuan.
4. Aukeratu jatorrizko instalazio mota **Zerbitzariaren instalazio mota** eremuan. Adierazi helburua **SSHrako ostalari-izena edo IP helbidea** eremuan eta egiaztatu SSH sarbidea martxan jartzeko gidaren [SSH sarbidea egiaztatu](../setup/eu.md#chapter-7) atalaren arabera.
5. **Zerbitzariaren ostalari-izena edo IP helbidea** eremuan erabili Zerbitzariak kopia sortzean zuen helbidea.
6. Sakatu **Berrikusi leheneratzea**. Berrikusi helburua eta eragina, eta orduan bakarrik berretsi **Leheneratu zerbitzaria**.
7. Ekipoak berreskuratzeko urratsa agertzen bada, jarraitu haren jarraibideak eta itxaron azken emaitzari. Konexioak etenda gera daitezke fase hori amaitu arte.

Zerbitzaria leheneratu ondoren berrikusi zerbitzuak, ekipoak eta integrazioak. Kanpoko MQTT eta PostgreSQL baimenak Zerbitzariaren esportatutako kopiatik kanpo geratzen dira eta berriro sortu behar dira. MQTTrako egiaztatu brokerreko ziurtagiria eta CA. PostgreSQLrako alderatu tunelaren ostalariaren SSH hatz-marka. Gatewaya leheneratzeko, jarraitu martxan jartzeko gidaren [Babeskopia batetik leheneratu](../setup/eu.md#chapter-2) atala.

- [Diagnostikoa eta eragiketak kontsultatu](#chapter-18)

## 18. Diagnostikoa eta eragiketak kontsultatu

Diagnostiko aurreratuak egiteko, diagnostikoak kontsultatzeko eta egiaztapen aurreratuak egiteko baimenak behar dituzu.

[**Sarearen laburpena**](/?screen=overview) atalean gorabehera bat agertzen bada, sakatu [**Gatewayaren**](/?screen=settings&section=system&equipment=gateway) edo [**Zerbitzariaren**](/?screen=settings&section=system&equipment=server) txarteleko **Ikusi xehetasunak**. **Sistemaren egoera** atalean bilatu eragindako zerbitzua. Nodoetarako ikusi [Irakurketak kontsultatu eta idazketak egin](#chapter-9) atala. Zenbaketak bereizten ditu akatsak eta egoera ezezagunak, desgaitutako aukerako zerbitzuak baztertzen ditu eta desgaitutako zerbitzu nagusiak zenbatzen ditu.

[**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**Erregistroak**](/?screen=settings&section=logs). [**Sarearen gertaerak**](/?screen=settings&section=logs) atalean bilatu ordua kronologian eta alderatu ekipoa, eragiketa eta emaitza. Data ikusgai dauden sarreretatik kanpo badago, sakatu **Erakutsi aurreko sarrerak**.

Ireki [**Gatewayaren diagnostikoa**](/?screen=settings&section=logs&tab=diagnostic) fitxa. Pantaila txikietan **Diagnostikoa** izena du. Fitxa irekitzean, uneko erregistroak kargatzen dira. Zerrendaren azpiko **Desplazamendu automatikoa** kontrol-laukia markatu gabe dago hasieran. Horrela, zerrenda ez da mugitzen irakurri bitartean.

Idatzi zerbitzuaren izena edo mezuaren zati bat **Bilatu diagnostikoan** eremuan. Bilaketa aldatzen duzun bakoitzean, emaitzak eguneratzen dira. Alderatu data, jatorria eta mezua.

Markatu **Desplazamendu automatikoa** erregistroari jarraitzeko. Sarrera berriak zerrendaren hasieran agertzen dira. Kendu marka uneko lerroak eta irakurtzen ari zaren tokia mantentzeko. Gatewayak jarduera erregistratzen jarraitzen du.

Datuak esportatzeko baimena baduzu, sakatu **Deskargatu ikusgai dauden erregistroak** uneko zerrendako lerroak gordetzeko.

Gatewayaren gertaerak zuzenean ikusteko, ireki [diagnostikoa](/?screen=settings&section=diagnostic), hautatu Gatewaya eta hasi jarraipena. Iragazi osagaiaren edo mailaren arabera eta amaitzean gelditu jarraipena.

<!-- screen:manual-diagnostic | Gatewayaren gertaerak zuzenean iragazteko aukerak | Gatewaya · USB nodoa · Modbus · Jarraipena geldituta · Hasi jarraipena -->

### Egin nodoaren diagnostikoa USB bidez

> **Garrantzitsua**
>
> USBak elikatzen ditu bai Atoma bai haren oinarria. USBa konektatu aurretik, deskonektatu oinarriaren kanpoko elikatze-iturria. Utzi deskonektatuta USBa erabiltzen duzun bitartean.

Nodo baten jarraipena denbora errealean egiteko, konektatu Atoma USB bidez nabigatzailea duen ordenagailura. [**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**Diagnostikoa**](/?screen=settings&section=diagnostic), hautatu [**USB nodoa**](/?screen=settings&section=diagnostic&tab=usb), sakatu **Gehitu nodoa USB bidez** eta baimendu ataka. Beste aplikazio batek ataka erabiltzen badu, itxi aplikazioa. Amaitzean erabili **Gelditu jarraipena**.

[**Ezarpenak**](/?screen=settings&section=home) atalean ireki [**Berrogeialdia**](/?screen=settings&section=quarantine) eta kontsultatu atxikitako laginak, harrapaketa-data eta arrazoia. Atxikitako lagina ez da historikoan sartutako lagina. Egiaztatu egoera gordetzat jo aurretik.

- [Arazoak konpondu](#chapter-19)

## 19. Arazoak konpondu

Identifikatu sintoma eta idatzi ordua eta zein ekipotan gertatu den. Arazoak bere horretan badirau, begiratu ekipoaren diagnostikoa eta azken eragiketaren egoera.

### Gatewaya ez da irekitzen

Egiaztatu elikadura, sarea, HTTPS helbidea eta ziurtagiria. Ireki berriro egiaztatutako helbidea.

### Historikoa falta da

Egiaztatu Zerbitzariarekiko konexioa eta [**Datu historikoen APIa**](/?screen=settings&section=database). Kontsultatu tartea berriro.

### Nodo bat falta da

Egiaztatu elikadura, irratia, identitatea eta azken komunikazioa. Kontsultatu laburpena berriro.

### Modbus irakurketak huts egin du

Egiaztatu gailuaren elikadura, A/B parea, seinale komuna, terminazioak, helbidea eta serie-parametroak. Kontrastatu funtzioa eta erregistroa eskuliburuarekin berriro kontsultatu aurretik.

### Nabigatzaileak ez du Atoma USB bidez detektatzen

Erabili Chrome edo Edge ordenagailuan, egiaztatu datu-kablea eta askatu ataka berriro hautatu aurretik.

### Idazketa baieztatu gabe

Ikuskatu gailua eta egiaztatu haren egoera fisikoa agindua errepikatu aurretik.

### Alerta ez da iristen

Aztertu SMTP, egiaztatutako hartzailea eta bidalketaren egoera. Bidali proba-mezu bat behar bada.

- [Diagnostikoa eta eragiketak kontsultatu](#chapter-18)

## 20. Erreferentzia eta glosarioa kontsultatu

- **Zerbitzaria.** Historikoa gorde, identitatea kudeatu eta zerbitzu nagusiak eta gaitutako integrazioak hartzen dituen ekipoa edo hedapena.
- **Gatewaya.** LoRa sarea ikuslearekin eta Zerbitzariarekin lotzen duen ekipoa.
- **Nodoa.** Modbus gailuak irakurri eta datuak komunikatzen dituen landa-ekipoa.
- **Supernodoa.** NB-IoT duen nodoa, jasotako datuak ere birbidal ditzakeena.
- **Modbus gailua.** Buseko irakurketak edo idazketak erantzuten dituen landa-ekipoa.
- **RS-485 busa.** Gailuen lotura partekatua. A/B pareak datuak transmititzen ditu eta eroale komunak seinalearen erreferentzia ematen du.
- **Terminazioa.** Busaren muturretako egokitzapena, seinalearen islak murrizteko.
- **Modbus helbidea.** Gailuak busean duen zenbakia. Nodo-zenbakiaren beste esparru batekoa da, nahiz eta balio bera izan dezaketen.
- **Erregistroa.** Fabrikatzaileak definitutako datu helbideragarria.
- **Katalogoa.** Gailuen, irakurketen eta idazketen indarreko definizioa.
- **Irakurketa.** Datu baten kontsulta.
- **Idazketa.** Ekipoa alda dezakeen agindua.
- **Harrapaketa.** Nodoak lagina hartu duen unea. Zerbitzariak lagina noiz jaso duen ere erregistratzen du.
- **Kalitatea.** Laginari lotutako egoera, irakurketa balioduna den, errorea duen edo egoera zehaztu ezin izan den adierazten duena.
- **Azken balio balioduna.** Irakurketa baliodun berriena, azken saiakeraren aurrekoa izan daitekeena.
- **Historikoa.** Zerbitzarian gordetako laginak.
- **Ziurtagiria.** Zerbitzu edo ekipo bat identifikatzen du.
- **Ziurtapen-agintaritza.** Ziurtagiriak sinatzen ditu. Bezeroak sinadura egiaztatzen du, eta agintaritzan konfiantza duen ala ez.
- **Hatz-marka.** Gako, ziurtagiri edo fitxategi batetik kalkulatutako balioa. Kanal independente batetik lortutako erreferentziarekin alderatzen da. Zerbitzaria leheneratzeko haren sinadura-gako publikoaren SHA-256 hatz-marka erabiltzen da. Fitxategiaren hash balioak ez du balio urrats horretarako.

Kontsolak 1etik 247ra bitarteko Modbus helbideak eta gehienez 256 byteko RAW tramak onartzen ditu, CRC barne. Kanpoko MQTTk eta MCPk gehienez 256 puntu onartzen dituzte zerrenda eta sarbide bakoitzeko. Eragiketaren muga zehatzak konfigurazioan agertzen dira. Unitateak eta eskalak gailuaren eta katalogoaren araberakoak dira.

- [Modbus gailuak gehitu](#chapter-8)

## 21. Lirki · Kontsultatu datuak edo eskatu aldaketa bat

Ireki **Lirki** eskuliburua eta zure baimenekin ikus ditzakezun datuak kontsultatzeko.

Lirkik bisorearen baimen berak aplikatzen ditu kontsulta eta ekintza bakoitzean.

> **Garrantzitsua**
>
> ModuLinkr-ek zure kontsulta eta dagokion testuingurua konfiguratutako hornitzaileari bidaltzen dizkio. Testuinguru horretan pantailaren eta eremuaren izenak, katalogoko izenak eta eskuliburuko pasarteak egon daitezke. APIaren erabilerak kostuak sor ditzake.

### Konfiguratu AA hornitzailea

IA konfiguratzeko baimena baduzu, ireki [**AA laguntzailea**](/?screen=settings&section=ai) atala, aukeratu **Hornitzailea**, adierazi **AA eredua** eta sartu **API gakoa**. **Beste bat (OpenAIrekin bateragarria)** aukeratzen baduzu, sartu **Hornitzailearen URLa** ere. Sakatu **Egiaztatu eta gorde**.

Baimenik gabe, pantaila irakurtzeko soilik izango da. Erabili dagozkien eremuak gakoetarako eta pasahitzetarako. Ez idatzi inoiz txatean.

### Kontsultatu datuak edo eskatu aldaketa bat

Aldaketa bat nola egin galdetzen baduzu, Lirkik urratsak azalduko dizkizu. Aldaketa egiteko eskatzen badiozu, osatu falta diren datuak eta egiaztatu zer aldatuko den eta zer ondorio izango dituen, txatean baieztatu aurretik. Aztertu iradokizun bakoitza eta erabaki onartu nahi duzun. IP helbidea edo Wi‑Fi sarea aldatzeko, ireki [**Ezarpenak**](/?screen=settings&section=home). Aldaketa horiek Gatewayarekiko konexioa eten dezakete.

<!-- screen:manual-lirki | Lirki, iradokitako kontsultekin eta hornitzailearen oharrarekin -->

Vega Claran, galdetu Sector A nodoko azken tenperatura. Alderatu balioa eta ordua nodoaren xehetasunekin. Lagina falta bada, egiaztatu noiz jaso zen azken irakurketa balioduna.

- [Irakurketak kontsultatu eta idazketak egin](#chapter-9)
- [Modbus gailuak gehitu](#chapter-8)
- [Alarmak eta jakinarazpenak konfiguratu](#chapter-11)
