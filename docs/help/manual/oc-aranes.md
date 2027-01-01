# Manuau d'usatgèr de ModuLinkr

## 1. Començar a emplegar ModuLinkr

Aguest manuau partís d'un Gateway e un Servidor activadi. Es accions depenen deth compde e des sòns permisi.

[Completar era activacion](../setup/oc-aranes.md#chapter-11)

Daurís era adreça HTTPS deth Gateway e inícia session damb eth compde e eth dusau factor quan se demane. Se non coneishes eth certificat, verifica era adreça e era autoritat abans d’introdusir credenciaus. Se desbrembes era contrasenha, emplega eth ligam de recuperacion se ei disponible o demana ajuda ar administrator. Se pèrs eth dusau factor, emplega es còdis personaus d’un solet usatge sauvadi.

<!-- screen:manual-login | Pantalla d’inici de session deth Gateway -->

<!-- screen:manual-overview | Resum deth hilat damb equips, comunicacions e darrèra lectura -->

Daurís **Lirki** entà consultar eth manuau o es donades a qué as accès. Entà cambiar era adreça IP o eth hilat Wi-Fi, daurís era configuracion deth Gateway. Eth cambi pòt interromper era connexion.

### Obtíer era prumèra lectura

1. Entà obtier era prumèra lectura, premanís eth nòde damb totes es alimentacions desconnectades, includit er USB.
2. Munta er equip deth apartat [Híger e configurar nòdes](#chapter-6), eth modèm deth apartat [Configurar LoRa e NB-IoT](#chapter-7) se emplegues un supernòde e cableja eth bus e era alimentacion deth apartat [Híger dispositius Modbus](#chapter-8) sense dar tension.
3. Dempús connecta er Atom per USB, configura eth nòde e eth catalòg, sauva es cambis e confirma er enviament segontes eth apartat [Híger e configurar nòdes](#chapter-6).
4. Verifica era lectura en detalh deth nòde segontes eth apartat [Consultar lectures e hèr escritures](#chapter-9).

### Vega Clara

Es exemples descriuen ua installacion de regatge fictícia nomentada Vega Clara. Eth nòde 3, Sector A, a un dispositiu Modbus damb adreça 1. Es lectures d’exemple son 21,5 °C de temperatura, un 32 % d’umiditat deth solèr e 2,4 bar de pression. Era temperatura proven dera valor bruta 215 damb escala 0,1.

<!-- screen:manual-reading | Lectures deth nòde 3 deth sector A de Vega Clara | Sector A · Nòde 3 · Temperatura · 21,5 °C -->

Eth nòde 8, Estacion meteorologica, mesure un vent de 6,4 m/s. Er istoric d’exemple compren deth 14 ath 20 de deseme de 2026 e acabe eth dia 20 as 10:30 CET. Era alarma per dessús de 6 m/s illustre eth procediment e non ei ua recomanacion de lindau.

[Utilizar Lirki](#chapter-21)

## 2. Supervisar eth hilat

En [**Resumit de hilat**](/?screen=overview) consulta er estat deth Gateway, des nòdes e des comunicacions. Entà revisar un equip cauca **Veir detalh** ena sua carta. Era deth [**Gateway**](/?screen=settings&section=system&equipment=gateway) o deth [**Servidor**](/?screen=settings&section=system&equipment=server) daurís **Estat deth sistèma**. Era deth nòde daurís eth detalh damb **Resumit**, **Activitat** e **Diagnostic**. Es compdadors son informatius.

Ena targeta deth Gateway o deth Servidor, triga er indicador que vòs consultar. Tòca era linha o plaça-i eth puntèr entà consultar era ora, eth valor e era unitat. Se manquen mòstres, era linha s’interromp. Un punt isolat represente ua soleta lectura. Entà examinar un pic, amplia eth grafic e triga eth periòde.

Ua comunicacion recenta non demòstre que totes es lectures siguen valides. Revisa-ne er estat en detalh deth nòde segontes eth apartat [Consultar lectures e hèr escritures](#chapter-9) e era data de captura en [**Donades istoriques**](/?screen=visualization), [Consultar donades istoriques](#chapter-10). Se encara non i a nòdes, hig-ne un segontes eth apartat [Híger e configurar nòdes](#chapter-6).

### Localizar un nòde

Entà localizar Sector A, escriu eth sòn nòm en **Cercar un nòde**. Verifica er interval de nòdes mostrat e emplega era paginacion se n’i a mès. Entà comparar era evolucion, triga eth periòde deth grafic dera carta. Se manquen nòdes, escafa era cèrca e selecciona **Tipe d’escritura** entà trèir eth filtre d’escritura. Entà daurir eth detalh de Sector A, cauca era sageta dera sua carta.

- [Consultar era topologia e eth mapa](#chapter-3)
- [Consultar eth diagnostic e es operacions](#chapter-18)

## 3. Consultar era topologia e eth mapa

Daurís [**Topologia**](/?screen=topology) entà veir es equips e es rotes de liurament observades. En seleccionar un equip, eth grafic se centre sus aqueth equip. Era activitat se consulte en detalh deth nòde, segontes eth apartat [Consultar lectures e hèr escritures](#chapter-9).

En mobil, cada ficha mòstre eth nòm der equip e, dejós, eth tipe e eth numèro. S’eth nòm apareish abreujat, tòca era ficha entà veir eth nòm sancer e era rota. S’er equip non a nòm pròpri, sonque i apareishen eth tipe e eth numèro.

<!-- screen:manual-topology | Enlaçi de ràdio entre eth Gateway e es nòdes de Vega Clara | 2 · Nòdes damb liurament disponible · 2 · Via Gateway · 0 · Via NB-IoT -->

### Localizar es nòdes en mapa

Daurís [**Mapa de nòdes**](/?screen=locations) e emplega **Cercar nòde** entà localizar un nòde peth nòm o ID. Sonque se pòden localizar es nòdes damb posicion disponibla. Ua ubicacion fixa o darrèra coneishuda non equival necessàriament a ua posicion GPS recenta. Quan se mòstre era data de captura, verifica-la abans d’interpretar era posicion.

- [Supervisar eth hilat](#chapter-2)

## 4. Configurar eth Gateway

> **Important**
>
> Abans de cambiar ua adreça, anòta era actuau, revisa eth certificat e er origen d’accès registradi e premanís ua auta via de recuperacion. Se emplegues Docker Compose, er òste administre era interfàcia de hilat.

Damb permisi de configuracion, daurís [**Configuracion**](/?screen=settings&section=home). En [**Wi-Fi**](/?screen=settings&section=wifi) selecciona un hilat e cauca **Connectar**. Entara IP o eth DNS de Wi-Fi o [**Ethernet**](/?screen=settings&section=ethernet) daurís **Paramètres de hilat**, ajusta es donades e cauca **Aplicar configuracion**. Se Ethernet ei desconnectada, cauca **Sauvar era configuracion**. Eth perfil se conserve.

<!-- screen:manual-ethernet | Estat dera interfàcia Ethernet | eth0 · Connectada · Adreça IPv4 · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Hilat Wi-Fi actuau e hilats disponibles | Connectada · Vega Clara · wlan0 · WPA2 · Adreça IPv4 · 192.0.2.42/24 -->

Quan se demane, torna a daurir eth Gateway ena adreça indicada e cauca **Conservar connexion** abans de 120 segondes. Se non se confirme a temps, demora era reversion automatica e ensaja era adreça anteriora. Verifica er inici de session, era ràdio e era connexion damb eth Servidor.

### Configurar eth proxy

Eth [**Proxy**](/?screen=settings&section=proxy) se configure a despart. Triga **Manièra de connexion**, emplega **Provar era connexion** e dempús **Sauvar**.

- [Configurar era seguretat e es certificats](#chapter-14)

## 5. Administrar eth Servidor

En [**Configuracion**](/?screen=settings&section=home), daurís [**Servidor**](/?screen=settings&section=server). Verifica era destinacion e er estat de cada connexion. Eth Gateway envie es lectures per MQTT intèrn e consulte er istoriau per miei dera API. Ua lectura visibla en Gateway pòt demorar pendenta de sauvar-se en Servidor.

### Provar era connexion MQTT

Daurís [**MQTT intèrn**](/?screen=settings&section=mqtt). Verifica eth nòm der equip en **Servidor** e eth valor de **Pòrt**. Utiliza es donades deth servici intèrn dera installacion. Es accèssi a MQTT extèrn servissen entà connectar d’auti clients.

Cauca **Provar era connexion**. Eth boton indique qu’era pròva ei en cors. Demora eth resultat. Era pròva non sauve es cambis. Se foncione e vòs conservar era naua destinacion, cauca **Sauvar era connexion**. Se falle, revisa era adreça e eth certificat abans de repetir era pròva.

### Verificar er accès ar istoriau

Daurís [**API der istoriau**](/?screen=settings&section=database). En **URL dera API**, verifica era adreça HTTPS deth Servidor. I pòdes includir eth camin `/api/v1`. Non i introdusisques ua adreça de PostgreSQL.

Cauca **Provar era connexion**. Eth boton indique qu’era pròva ei en cors. Demora eth resultat. Era pròva non sauve es cambis. Se foncione e vòs conservar era naua destinacion, cauca **Sauvar era connexion**. Se falle, revisa era adreça e eth certificat abans de repetir era pròva.

### Estat deth sistèma

En [**Resumit de hilat**](/?screen=overview), cauca **Veir detalh** ena carta deth [**Gateway**](/?screen=settings&section=system&equipment=gateway) o deth [**Servidor**](/?screen=settings&section=system&equipment=server) entà daurir **Estat deth sistèma**.

<!-- screen:manual-system | Usatge des recorsi deth Gateway e estat des servicis | Gateway · Recorsi · CPU · 24,5 % · Memòria · 29 % -->

Eth recompde distinguís errors, servicis principaus desactivadi e servicis sense donades. Excludís es servicis opcionaus desactivadi. BACnet/IP se mòstre en Gateway. MQTT extèrn, PostgreSQL de sonque lectura e MCP se mòstren en Servidor quan es sòns estats son disponibles. Se manquen donades actuaus, revisa era data, eth hilat e eth certificat.

**Cambiar era adreça deth visor**

Ena ficha deth Gateway, **Adreça d’accès** indique era adreça qu’as emplegat entà daurir eth visor. **Adreça configurada** mòstre era que s’emplegue entà iniciar era session. Sonque un administrador pòt cambiar-la. Eth cambi non modifique era IP locau ne eth nòm deth Gateway.

> Abans de començar, verifica qu’eth nòm nau ja pòrte ath madeish Gateway e qu’eth certificat sigue valid entad aqueth nòm. Eth cambi d’adreça non configure eth DNS, eth tunèl ne eth certificat.

1. Cauca **Cambiar era adreça** e escriu era naua adreça HTTPS, sense camins ne paramètres.
2. Cauca **Verificar era adreça**. Demora que ModuLinkr confirme qu’era adreça correspon ad aguest Gateway.
3. Cauca **Daurir era naua adreça** e inicia era session damb eth madeish compde d’administrador qu’as emplegat entà sollicitar eth cambi. Verifica que ves eth madeish Gateway e es madeishi nòdes.
4. Ena naua session, cauca **Confirmar eth cambi**. Era adreça anteriora se consèrve enquiara confirmacion deth cambi.

Se barres eth visor, torna ena ficha deth Gateway e cauca **Revisar eth cambi**. Pòs completar era operacion des dera naua adreça o caucar **Anullar eth cambi** entà conservar era anteriora.

S’eth certificat non ei valid, se se daurís un aute Gateway o se non pòs iniciar era session, artura-te. Consèrva er accès anterior e revisa era destinacion e eth certificat abans de tornar a provar.

- [Consultar eth diagnostic e es operacions](#chapter-18)
- [Crear e restaurar còpies de seguretat](#chapter-17)

## 6. Híger e configurar nòdes

Eth nòde emplegue Atom Lite e ua basa Atom DTU LoRaWAN. Triga era referéncia regionau e ua antena entara banda deth lòc d’ús. Era ràdio deth Gateway, era basa e es sues antenes an d’adméter era madeisha frequéncia segontes era normativa locau. M5Stack aufrís referéncies regionaus coma A152-EU868, A152-US915 e A152-CN470. Eth supernòde includís NB-IoT 2 Unit, SIM, antena cellulara e cable Grove. Verifica es modèls e era revision fisica abans deth montatge.

> **Important**
>
> Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena ràdio LoRa e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

EU868 requerís ua ràdio LoRa HF e CN470 ua ràdio LoRa LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena.

Era confirmacion sonque indique qu’era ràdio a acceptat es paramètres: non identifique era antena ne demòstre qu’era varianta fisica sigue corrècta. Ua pèrta d’enlaç en servici non demòstre per era soleta ua incompatibilitat.

Er [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) incorpòre ESP32-PICO-D4. Era [Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) ei era basa A152-EU868, damb RS-485 e banda de 863 a 870 MHz. ModuLinkr requerís ua revision damb ràdio RAK3172-E basada en STM32WLE5. Confirma era referéncia abans d’aquerir-la. Era basa anteriora LoRaWAN868 damb ASR6501 non ei equivalenta. Emplega ua antena adequada entara banda. Era [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) deth supernòde incorpòre eth modèm SIM7028. Er Atom e eth RAK an firmwares independents. Pendent eth registre deth nòde se verifique era ràdio e se pòt premanir era version admetuda.

Es illustracions e es passi de montatge, cablejat e preparacion dera ràdio empleguen era A152-EU868 coma exemple. En ua auta varianta, verifica eth sòn esquèma, es bornes, era alimentacion, era polaritat e era compatibilitat deth firmware abans d’emplegar-la o d’actualizar era ràdio. Trigar ua region non confirme aguesta compatibilitat.

<!-- figure:08 | Atom Lite, basa e antena deth nòde; modèm, SIM e antena cellulara adicionaus deth supernòde -->

Damb eth conjunt sense alimentacion, alinha es connectors der Atom Lite damb es dera basa DTU e acòpla-les segontes era forma des connectors, sense forçar-les. Connecta era antena LoRa adequada ara basa abans d’alimentar-la.

<!-- figure:09 | Acoblament der Atom Lite ara basa DTU damb es connectors orientadi corrèctament -->
<!-- figure:10 | Antena LoRa fixada ara basa deth nòde -->

Se ei un supernòde, premanís ara eth modèm deth apartat [Configurar LoRa e NB-IoT](#chapter-7). Dempús cableja eth bus e era alimentacion segontes era part fisica deth apartat [Híger dispositius Modbus](#chapter-8), damb totes es hònts desconnectades. Torna a aguesta seccion entà registrar eth nòde per USB. Non alimentes encara eth conjunt.

### Registrar eth nòde per USB

1. Daurís eth Gateway damb Chrome o Edge en ordenador. Er USB alimente er Atom e era sua basa. Desconnecta era hònt d’alimentacion extèrna dera basa abans de connectar er USB e manten-la desconnectada mentre l’utilizes. Connècta er Atom ar ordenador damb un cable USB de donades. Deisha era ràdio LoRa connectada ath Gateway.

<!-- figure:14 | USB de donades der Atom connectat ar ordenador qu'execute eth navegador -->

2. En [**Configuracion**](/?screen=settings&section=home) daurís [**Nòdes**](/?screen=settings&section=nodes), triga **Híger nòde** e cauca **Seleccionar nòde per USB**.
3. Selecciona e autoriza eth pòrt der Atom en navegador. Se ja a configuracion, er assistent aufrís **Editar era configuracion** o **Configurar coma nau**. Conserva era existenta se la vòs editar. Un Atom nau sense identitat se pòt seleccionar entara prumèra preparacion.

<!-- screen:manual-node-usb | Pantalla de nauta de nòde damb era opcion de seleccion per USB -->

4. Revisa **Identitat**, assigna un numèro disponible e configura **Comunicacions**. En **Modbus** hige eth dispositiu e era lectura segontes eth apartat [Híger dispositius Modbus](#chapter-8). Sauva eth dispositiu en borrolhon.
5. En **Revisar e sauvar** triga **Sauvar era configuracion**. Ena confirmacion, revisa era destinacion e er avís sus era preparacion der Atom o era actualizacion deth RAK. Confirma damb **Sauvar era configuracion**. Manten er USB de donades connectat enquia que se confirme eth sauvament.

Se se pèrd era connexion o er enviament demore pendent de confirmacion, torna a connectar eth madeish nòde per USB e cauca **Liéger configuracion**. Compara era configuracion deth nòde damb era que volies sauvar. Torna-la a enviar sonque se verifiques que non s’an aplicat es cambis.

Se eth nòde a aplicat es cambis e sonque manque confirmar era còpia, non les tornes a enviar. Eth Gateway torne a sajar de confirmar-la. Damb eth firmware 1.1.0 deth nòde e ua clau de recuperacion activa, pòt confirmar a distància era recepcion d’ua còpia que ja a enregistrat. Se demore pendenta, torna a connectar eth madeish nòde per USB e cauca **Liéger configuracion**. Enes versions anteriores pòt èster de besonh hèr aguest pas.

Se eth nòde refuse un aute enviament per manca d’espaci entà protegir era còpia pendenta, resòlv prumèr era incidéncia per USB. Entà comparar tot eth contengut, includides es credenciaus, cau tanben liéger era configuracion per USB. Era confirmacion a distància sonque indique que s’a recebut era còpia.

Dempús de confirmar eth sauvament, desconnecta eth cable USB de donades der ordenador. Alimenta eth nòde sonque pera via trigada en [Híger dispositius Modbus](#chapter-8). Ena A152-EU868, se emplegues eth pòrt USB-C der Atom Lite, connecta ua hònt de 5 V e non connectes cap auta hònt ara entrada d’alimentacion dera basa. Se emplegues era entrada dera basa, dèisha desconnectat er USB der Atom. Alimenta a despart eth dispositiu Modbus damb era tension e polaritat indicades peth fabricant. Daurís eth detalh deth nòde e verifica era lectura segontes eth apartat [Consultar lectures e hèr escritures](#chapter-9).

Entà editar un nòde existent, daurís [**Configuracion**](/?screen=settings&section=home), [**Nòdes**](/?screen=settings&section=nodes) e [**Editar eth nòde**](/?screen=settings&section=nodes&tab=edit), selecciona **Per USB** e cauca **Liéger configuracion** abans de modificar-lo.

### Liéger e enviar era configuracion peth hilat

En **Via de connexion**, triga **Per hilat (LoRa o NB-IoT)**, selecciona eth nòde e cauca **Liéger configuracion**. Mentre se mòstre **En tot establir era comunicacion damb eth nòde**, eth Gateway trigue era via automaticament. Eth quadre d’auanç indique era tecnologia utilizada tanlèu se coneish.

Cauca **Barrar** entà gésser der editor e seguir trabalhant. Era lectura contunhe en Gateway. Sonque pòdes caucar **Anullar** se era lectura per LoRa demore ena coa e se pòt anullar. Cauca **Veir auanç** ena ficha deth nòde o en editor entà repréner eth seguiment.

Quan recebes er avís, daurís era campana e cauca **Veir nòde** e dempús **Daurir era configuracion liejuda**. Tanben pòdes recuperar eth resultat des de **Seleccionar nòde**, enquia e tot dempús de tornar a iniciar era session. Era consulta non inície ua auta lectura. Se i a cambis sense sauvar, se consèrve er esborranh. Sauva-lo o descarta-lo abans de daurir eth resultat. Era lectura peth hilat omet es credenciaus.

Dempús der enviament, verifica ena ficha deth nòde era data, era ora, era via e er identificador dera operacion. **Pendent** indique qu’eth Gateway demore eth nòde e **En tot enviar**, qu’era transferéncia ei en cors. Sonque **Configuracion aplicada** confirme qu’eth nòde a aplicat es cambis. Se les refuse, consulta eth motiu e seguís era indicacion que se mòstre.

Se apareish **Sense confirmar**, consulta era operacion originau ena ficha o en avís dera campana. Era consulta non repetís era orde. Se seguisses sense responsa, lieg era configuracion e compara es valors abans de decidir se cau tornar-la a enviar.

En acabar era lectura, daurís **Comunicacions**. Se eth chifrat ei actiu, en camp **Clau de hilat** apareish **Sense cambis**. Entà cambiar era clau, daurís [**Hilat LoRa**](/?screen=settings&section=mesh) e triga **Programar cambi coordinat**.

En **NB-IoT deth supernòde**, dèisha en blanc es camps **Usatgèr APN** e **Contrasenha APN** entà conservar es valors actuaus. Eth nòde les sauve, mès non les torne enes lectures per hilat. Ei normau qu’es camps apareishen en blanc. Entà enviar valors naui, te cau ua connexion protegida. Entà esfaçar-les, connècta eth nòde per USB.

Ua configuracion sauvada en borrolhon encara non ei aplicada ath nòde. Verifica eth resultat e era sincronizacion damb eth Servidor. Revisa era destinacion abans de remplaçar-ne era identitat.

### Interpretar eth LED der Atom Lite

Obsèrva eth LED der Atom Lite en nòde o en supernòde. En verd, auriò o cian, era lutz fixa indique qu’a arribat ua confirmacion recenta. Se s’aluge un segon e s’amòrte un aute, manque aguesta confirmacion.

<!-- figure:24 | Ubicacion deth LED d’estat der Atom Lite en nòde e en supernòde -->

- **Blanc.** Er equip arrinque.
- **Blu intermitent.** Era ora encara non ei sincronizada o non s’a trapat ua via d’enviament. Se aguesta situacion contunhe, verifica era connexion LoRa e, en un supernòde, eth registre NB-IoT.
- **Verd.** Era via ei LoRa. Era lutz fixa indique qu’eth Gateway a confirmat era recepcion.
- **Auriò.** Era via passe per un supernòde. Era lutz fixa indique qu’aguest se hè cargue dera mòstra entà tornar-la a enviar. Açò non confirme qu’age arribat ath Servidor.
- **Cian.** En un supernòde, era lutz fixa indique qu’eth broker MQTT a confirmat era publicacion per NB-IoT.
- **Vermelh fix.** Mànque era configuracion, non ei valida o i a un error qu’empache iniciar era comunicacion. Verifica era configuracion e era ràdio.
- **Vermelh damb intermiténcia lenta.** Non i a ua via d’enviament dempús d’esgotar es assagi. Verifica era cobertura e era connexion LoRa o eth registre NB-IoT, segontes er equip.
- **Dues lutzes vermelhes rapides cada 6 segons.** Eth LED s’aluge dus còps rapidaments sus era indicacion normau. Açò senhale ath mens tres cicles Modbus consecutius damb errors. Revisa eth bus e eth dispositiu.
- **Violeta intermitent rapid.** Er equip recep firmware. Manten era alimentacion.
- **Violeta fix.** Er equip pòt estar premanint era ràdio RAK o installant firmware abans de reiniciar er equip. Manten era alimentacion.

Se era incidéncia contunhe, consulta eth diagnostic per USB deth apartat [Consultar eth diagnostic e es operacions](#chapter-18).

- [Configurar LoRa e NB-IoT](#chapter-7)
- [Híger dispositius Modbus](#chapter-8)

## 7. Configurar LoRa e NB-IoT

Eth nòm comerciau dera basa includís LoRaWAN. ModuLinkr emplegue LoRa P2P e non requerís infrastructura LoRaWAN. **Actuar coma repetidor** retransmet per LoRa e non requerís modèm. **Aufrir connexion mobila a nòdes vesins** emplegue era connexion NB-IoT d’un supernòde entàs nòdes vesins. Es paramètres compartidi se gestionen en [**Hilat LoRa**](/?screen=settings&section=mesh). Aguesti ajustaments se triguen en **Comunicacions** pendent eth registre deth nòde, dempús de montar er equip.

En **Hilat LoRa**, triga **Region** e ajusta **Frequéncia (Hz)** segontes eth lòc d’ús e era normativa locau. Era frequéncia a d’èster era madeisha en Gateway e enes nòdes, laguens dera banda des sues ràdios e antenes. Eth selector aufrís EU868, US915, CN470 e AS923. Trigar ua opcion non verifique era compatibilitat fisica.

**Premanir eth modèm NB-IoT**

Cau ua nano-SIM der operador damb NB-IoT actiu que sigue prèsta en alugar er equip, sense demanar eth PIN. Eth firmware non l’introdusís, per tant era connexion NB-IoT non arribe a configurar er APN ne a registrar-se se era carta lo demane. Consulta damb er operador com preparar era carta abans deth montatge.

Era [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B incorpòre eth SIM7028. Abans de daurir-la, desconnecta era alimentacion e eth cable Grove.

1. Ena cara posteriora identificada pera etiqueta, retira es tres tornilhs damb era clau Allen subministrada e lhèua era tapa damb suenh.
2. En daurir-la se ve eth revers dera placa. Trè-la damb suenh e vira-la entà arribar ath lector interior. Manten connectat eth cable prim dera antena, sense estirar-lo ne tensar-lo.
3. Hè a eslissar era presilha metallica ena direccion marcada OPEN e lhèua-la.
4. Plaça era nano-SIM damb es sòns contactes de cara as deth lector, en hèr coincidir era cantonada retalhada damb era forma der allotjament.
5. Baisha era presilha e hè-la a eslissar cap a LOCK. Se era tua revision ei diferenta, verifica-ne es marques.
6. Torna a virar era placa e plaça-la ena posicion originau sense pinçar eth cable. Plaça era tapa e fixa es tres tornilhs.

<!-- figure:11 | Tapa posteriora dera U111-B damb tres tornilhs, virada dera placa, lector interior, presilha OPEN/LOCK e nano-SIM -->

7. Un viatge barrat eth modèm, connecta era antena cellulara exteriora ath connector SMA dera U111-B.

<!-- figure:12 | Antena cellulara exteriora connectada ath connector SMA dera U111-B barrada -->

8. Connecta eth cable Grove entre eth modèm e eth pòrt Grove der Atom Lite. Eth pòrt Grove dera basa DTU a d’auti senhaus e non ei intercambiable. Se i a dobtes, contrasta es marques e era revision fisica.

Enes modèls indicadi, eth pòrt Grove der Atom Lite expòse GPIO 26 e 32. Eth dera basa DTU expòse GPIO 25 e 21. Er Atom recep donades deth modèm per GPIO 32 e les envie ath modèm per GPIO 26. Verifica es senhaus e era revision abans de connectar.

<!-- figure:13 | Cable Grove entre NB-IoT 2 Unit e eth pòrt der Atom Lite, diferenciat deth pòrt dera basa -->

Damb eth modèm barrat e totes es hònts desconnectades, seguís eth cablejat deth apartat [Híger dispositius Modbus](#chapter-8) sense alimentar eth conjunt.

### Configurar eth hilat LoRa

[Obtier eth còdi de configuracion](../setup/oc-aranes.md#chapter-4)

Abans de dar de nauta eth nòde, verifica qu’era region e era freqüéncia coincidissen damb es deth Gateway.

En [**Hilat LoRa**](/?screen=settings&section=mesh), dejós de **Paramètres compartidi**, verifica era region, era freqüéncia en MHz e eth nombre de nòdes. Introdusís era freqüéncia en Hz. Mentre edites es camps, **En usatge** seguís en tot mostrar es valors aplicadi.

Lieg er avís abans de trigar **Sauvar solet en Gateway** o **Programar cambi coordinat**. Se sonque càmbies era configuracion deth Gateway, es nòdes pòden pèrder era connexion. Eth cambi coordinat sonque se pòt hèr laguens dera madeisha region.

### Configurar eth supernòde

Pendent eth registre per USB deth apartat [Híger e configurar nòdes](#chapter-6), en **Identitat** triga **Tipe** e dempús **Nòde** o **Supernòde (damb NB-IoT)**. Configura es canaus en **Comunicacions**.

En **Comunicacions**, laguens de **NB-IoT deth supernòde**, introdusís en **APN** eth valor proporcionat peth operador, damb un maxim de 32 bytes. Se er operador requerís autenticacion, verifica damb eth qu’ei ja configurada ena SIM o en modèm. **Usatgèr APN** e **Contrasenha APN** non desblòquen era SIM ne substituïssen en modèm era autenticacion configurada peth operador. Dempús de sauvar en [Híger e configurar nòdes](#chapter-6), verifica eth registre cellular e era connexion MQTT e confirma qu’ua mòstra naua a arribat ath Servidor. Era cobertura per era madeisha non acredite eth liurament. Non compartisques credenciaus.

- [Híger e configurar nòdes](#chapter-6)
- [Híger dispositius Modbus](#chapter-8)

## 8. Híger dispositius Modbus

Identifica eth modèl e era revision dera basa e deth dispositiu de camp. Desconnecta totes es hònts, includit er USB, e verifica era abséncia de tension. Consulta es marques e era documentacion de cada equip. Ena A152-EU868, es marques son `485B`, `485A`, `9-24V` e `GND`. Non dedusisques era foncion des bornes pera posicion enes figures ne pera color des cables.

Es figures e eth cablejat d’aguest article corresponen ara A152-EU868. Entà ua auta revision, consulta eth sòn esquèma e es especificacions abans de connectar o alimentar.

Damb er Atom Lite naut e es entrades des cables cap a tu, es tornilhs queden dejós. Manten aguesta orientacion dera bornera separada quan la compares damb es marques dera basa. Se vires era pèça entà auer es tornilhs naut en tot mirar es entrades, er orde aparent s’invertís.

> **Important**
>
> Verifica per separat era tension e era polaritat admetudes per cada equip. Non apliques jamès tension de camp a A, B, USB ne Grove.

<!-- figure:15 | Entrades dera bornera iranja de quate pòls segontes es marques dera basa -->

### Connectar eth bus

1. Verifica enes esquèmes des dus equips quini bornes corresponen ath parelh de donades. Es denominacions A e B pòden variar segontes eth fabricant. Ath delà deth parelh, eth bus Modbus de dus hius necessite un tresau conductor entath comun de senhau. Ena basa A152-EU868 correspon a `GND`.
2. Damb era bornera separada e sense tension, introdusís cada conductor deth parelh de donades en sòn borne e estrenh es tornilhs sense deishar hius de coire solti.

<!-- figure:16 | Preparacion deth parelh A/B e estrenhuda vista des de dejós, sense virar era bornera -->

Identifica eth comun en esquèma dera sonda abans de connectar-la. Se era ficha sonque indique A e B e non aclarís era referéncia, non contunhes e consulta eth fabricant.

- Se i a un conductor `COM` independent, emplega-lo coma comun deth bus. Se eth pòrt RS-485 ei isolat, manten er isolament entre aguest comun e era alimentacion.
- En ua sonda de quate hius, emplega eth retorn d’alimentacion coma comun sonque se lo indique eth fabricant. Se ja i a un camin comun previst entre es equips, verifica-lo e non lo dupliques.

Connecta eth parelh e eth comun ara sonda segontes eth sòn esquèma. Es figures mòstren eth bus ja connectat. De moment, dèisha liure er extrèm deth comun que va ath nòde.

<!-- figure:20 | Exemple de sonda de temperatura damb alimentacion pròpria e comun de senhau separat -->
<!-- figure:20B | Sonda de temperatura de quate hius. Aguesta connexion sonque s’aplique se eth fabricant indique qu’eth negatiu d’alimentacion dera sonda tanben servís coma comun deth bus. -->

3. Damb tot sense tension, triga sonque ua des opcions següentes e premanís es connexions sense connectar encara cap hònt.

   - Se vòs alimentar er Atom Lite damb 5 V per USB-C, connecta eth comun deth bus ath borne `GND` dera basa e dèisha liure `9-24V`. Non connectes cap hònt ara entrada dera basa.
   - Se vòs alimentar eth nòde pera basa, dèisha desconnectat er USB der Atom e, damb era hònt deth nòde sense tension, connecta-ne eth conductor positiu ath borne `9-24V`. Eth comun deth bus e eth retorn dera hònt deth nòde compartissen `GND`. Emplega un connector de derivacion exterior damb tres entrades unides electricament, adequat as conductors e ara intensitat. Connecta per separat as sues entrades un conductor cuert des de `GND`, eth negatiu dera hònt deth nòde e eth comun deth bus. Emplega un conductor per borne e per entrada.

   Premanís a despart era alimentacion deth dispositiu Modbus damb era tension e era polaritat qu’indique eth fabricant. Enes exemples damb `COM` independent, eth negatiu dera hònt dera sonda demore dehòra dera derivacion deth nòde. Manten totes es hònts desconnectades.

<!-- figure:18 | Connexion deth comun a GND segontes era alimentacion deth nòde, sense mostrar A/B -->

Era guia Modbus de linha seriau exigís connectar eth comun dirèctament ara tèrra de proteccion (`PE`), preferentaments en un solet punt deth bus. Exigís un cable damb pantalla e connectar era pantalla a `PE` en un extrèm de cada cable. Era pantalla non substituís eth comun. Verifica aguestes connexions en esquèma dera installacion. Non improvises ponts en nòde.

4. Entà diuèrsi dispositius, connecta eth bus en cadena e assigna ua adreça Modbus diferenta a cada un. Evita derivacions longues.
5. Verifica se i a terminason integrada o activada enes dus extrèms. Se cau, plaça entre A e B ua resisténcia adequada ath cable e as equips en extrèm corresponent. Non dupliques terminasons ne les places en equips intermediàris.

<!-- figure:17 | Terminason entre A e B sonque a on cau -->
<!-- figure:21 | Cadena Modbus damb comun de senhau e terminasons enes extrèms -->

6. Inserís era bornera ena basa sense tension, damb es tornilhs cap enjós. Verifica era subjeccion e era alimentacion prevista entà cada equip. Non connectes encara es hònts.

<!-- figure:19 | Encaish dera bornera sense tension, damb A/B e eth comun connectadi (opcion USB-C) -->
<!-- figure:22 | Nòde damb ràdio LoRa, alimentacion per USB-C e sonda de temperatura -->
<!-- figure:22B | Nòde alimentat pera basa. Er ampliament mòstre eth negatiu dera hònt deth nòde unit ath comun deth bus. Eth negatiu dera hònt dera sonda ei separat. -->
<!-- figure:23 | Supernòde damb modèm, alimentacion per USB-C e sonda de temperatura -->

Damb eth cablejat acabat e eth conjunt encara sense alimentacion, torna ar apartat de registre per USB deth apartat [Híger e configurar nòdes](#chapter-6). Eth catalòg següent se configure pendent aguest registre.

### Definir e verificar eth catalòg

Pendent eth registre deth nòde deth apartat [Híger e configurar nòdes](#chapter-6) daurís **Modbus**. Ajusta velocitat, paritat e es auti paramètres deth pòrt segontes eth dispositiu. Selecciona **Híger dispositiu** e introdusís era sua adreça Modbus.

<!-- screen:manual-modbus-port | Paramètres deth pòrt Modbus deth nòde | Velocitat de transmission · 9600 · Paritat · Cap (N) · Bits d’arturada · 1 · Híger dispositiu -->

<!-- screen:manual-modbus-device | Identificacion e adreça deth dispositiu Modbus | Modbus 1 · Adreça Modbus 1 · Lectures · Escritures -->

Daurís **Lectures**, cauca **Híger lectura** e definís era lectura damb es donades deth fabricant. En aguest exemple, entath sensor d’adreça Modbus 1 deth nòde 3, selecciona **Registres de retenguda** entara foncion 0x03. Emplega eth registre 0 en basa zèro, tipe `int16`, escala 0,1 e unitat °C. Eth valor brut 215 represente 21,5 °C. Verifica abans eth manuau e es paramètres deth dispositiu. Cauca **Sauvar es cambis**. Era lectura demore en borrolhon.

<!-- screen:manual-modbus-read | Registre, tipe e escala dera lectura de temperatura | Registres de retenguda · 0x03 · Adreça deth registre · 0 · int16 · Escala · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Lectura de temperatura en borrolhon deth dispositiu | Modbus 1 · Temperatura · Registres de retenguda · Sauvar eth dispositiu -->

Se eth fabricant admet ua escritura concreta, daurís **Escritures** e cauca **Híger escritura**. Definís era operacion, era adreça e es valors admetudi. Configura era confirmacion e era lectura associada quan correspongue. Cauca **Sauvar es cambis**. Era escritura demore en borrolhon.

<!-- screen:manual-modbus-write | Opcion entà híger ua escritura admetuda peth dispositiu | 0 escritures · Híger escritura -->

Cauca **Sauvar eth dispositiu**. Eth dispositiu demore en borrolhon. Dempús seguís eth sauvament e era confirmacion deth apartat [Híger e configurar nòdes](#chapter-6) entà aplicar era configuracion ath nòde.

En [**Consòla Modbus**](/?screen=modbus) triga eth mòde **Guidat** o [**RAW manuau**](/?screen=modbus&tab=manual) e dempús eth nòde e eth dispositiu. Verifica qu’era adreça deth registre ei en basa zèro. Revisa era destinacion e era comanda abans de caucar **Enviar comanda** e consulta era responsa. Ua operacion que modifique er equip demane confirmacion addicionau. Non executes ua escritura coma pròva. Se eth resultat non se confirme, verifica er estat fisic abans de repetir.

<!-- screen:manual-modbus | Consòla Modbus damb era seleccion dera destinacion e ua consulta premanida | 0x03 · Liéger registres de retenguda · Adreça iniciau (basa 0) · 0 · Nombre de registres · 1 · 01 03 00 00 00 01 84 0A -->

### Configurar damb Lirki

> **Important**
>
> Abans d’emplegar **Configurar damb Lirki**, verifica qu’eth provesidor, eth modèl e era clau API son configuradi en [**Assistent d’IA**](/?screen=settings&section=ai).

1. Damb eth dispositiu Modbus dubèrt, cauca **Configurar damb Lirki** abans de **Sauvar eth dispositiu**. Se ja l’as sauvat, daurís-lo tornarmai damb **Editar**.
   - Introdusís eth **Modèl deth dispositiu** o adjonta eth **Manuau en PDF**.
   - En caucar **Analisar**, ModuLinkr envie ath provesidor configurat eth modèl deth dispositiu, se l’indiques, e eth fichèr, se adjontes un PDF. Era analisi pòt auer un còst.
   - Cauca **Analisar**. Es propaustes se solliciten en idioma actuau deth visor.

<!-- screen:manual-modbus-lirki | Donades deth dispositiu que se pòden enviar a Lirki entà analisar-les | Escriu eth modèl deth dispositiu o adjunta eth sòn manuau. · Un aute (compatible damb OpenAI) receberà eth modèl der equip entà cercar-ne era documentacion. Era consulta pòt generar còsti. -->

2. En **Lectures** e **Escritures**, marca **Includir** entàs propaustes que vòs. Se apareish **Pendents**, revisa aguest apartat. Contrasta es referéncies, foncions, adreces e formats damb eth manuau deth fabricant. Revisa era escala e eth desplaçament, tanben enes lectures digitaus quan siguen documentadi.

3. Se se prepausen era manèra de lectura agropada o individuau e era pausa entre transaccions deth dispositiu, verifica que siguen ena documentacion e triga es que vòs híger. Era pausa entre transaccions non ei eth periòde de mostratge.

4. Entà revisar, per exemple, era pausa entre transaccions, cauca **Sollicitar revision**, escriu çò que vòs revisar, cauca **Enviar a Lirki** e verifica era propausta abans de híger-la ath borrolhon.

5. Daurís **Ajustar eth contraròtle**. Entà escríuer en un registre, triga **Entrada numerica**, **Lista d’opcions** o **Boton d’accion**. Entàs bobines, emplega **Interruptor**. Revisa es valors admetudi peth registre, era ubicacion, era confirmacion e era lectura associada opcionau. Era vista preliminara non envie ordes. Cauca **Sauvar es cambis** entà tornar ara taula.

6. Dempús de marcar era escritura, se apareish **Ahíger lectures de verificacion**, emplega-lo entà includir es que manquen. Entà ua escritura existenta, selecciona **Actualizar sonque era presentacion** se la vòs modificar. Se consèrven eth sòn identificador e eth registre.

7. Cauca **Revisar cambis** e verifica era destinacion e es cambis. Se i a actualizacions o cambis ena manèra o ena pausa, cauca **Aplicar ath borrolhon**. Se sonque i a operacions naues, cauca **Híger ath borrolhon**. Açò non execute escritures ne envie era configuracion ath nòde.

Cauca **Sauvar eth dispositiu**. Eth dispositiu demore en borrolhon. Dempús seguís eth sauvament e era confirmacion deth apartat [Híger e configurar nòdes](#chapter-6) entà aplicar era configuracion ath nòde.

- [Consultar lectures e hèr escritures](#chapter-9)
- [Utilizar Lirki](#chapter-21)

## 9. Consultar lectures e hèr escritures

En [**Resumit de hilat**](/?screen=overview), cauca era sageta dera carta deth nòde Sector A. En exemple, eth sòn dispositiu Modbus a era adreça 1. Cèrca en **Lectures** dera pestanha **Resumit** eth nòm configurat entara sua temperatura. Damb escala 0,1, eth valor brut 215 equival a 21,5 °C. Compara **Darrèra lectura** damb **Darrèra activitat**. Eth nòde pòt auer transmetut dempús de capturar era mòstra.

Entà verificar er estat des lectures, consulta er indicador Modbus ath pè deth detalh. Plaça-i eth puntèr o tòca-lo en ua pantalla tactila. Se falle era consulta seguenta, 21,5 °C seguís coma darrèr valor valid, non coma ua mesura naua. Era linha pòt indicar **Sense donades**. Entà verificar quan se registrèc era temperatura, consulta [**Donades istoriques**](/?screen=visualization), [Consultar donades istoriques](#chapter-10).

### Verificar era destinacion d’ua escritura

Se eth nòde a contròtles, era seccion **Escritures** apareish dejós de **Lectures** ena pestanha **Resumit**. Coma exemple independent, revisa ua consigna configurada en un aute dispositiu e observa-ne era destinacion e es limits sense tocar eth contròtle ne cambiar valors.

> **Important**
>
> Abans d’ua orde reau verifica eth nòde, eth dispositiu, eth valor e eth possible efècte fisic.

Un interruptor pòt enviar era orde en cambiar d’estat. Entà valors o opcions emplega **Aplicar** e entà accions **Executar**. Sonque apareish ua confirmacion addicionau se era escritura la a configurada. Consulta eth resultat e era lectura associada se n’i a. Era acceptacion non demòstre per era madeisha eth cambi fisic. Se demore sense confirmar, inspecciona er equip abans de tornar a ensajar.

En **Activitat** revisa era data e eth resultat dera orde, includit eth valor verificat quan n’i age. En **Diagnostic** verifica era rota des donades, eth senhau LoRa e eth darrèr error registrat se ei disponible.

- [Resòlver problemes](#chapter-19)

## 10. Consultar donades istoriques

Daurís [**Donades istoriques**](/?screen=visualization). Selecciona es mesures o escritures que vòs consultar. En mobil, daurís **Donades**; eth nombre indique es seleccions actuaus. Triga es donades e cauca **Hèt**. Pòs emplegar **Cercar per nòm** e agrupar **Per nòde**.

Entar exemple de Vega Clara, selecciona eth vent dera Estacion meteorologica. En **Escuélher dates e ores**, indica deth 14 de deseme de 2026 as 00:00 ath 20 de deseme as 10:30 CET e cauca **Mostrar periòde**. Verifica er interval mostrat e era unitat m/s. Era darrèra mòstra der exemple ei 6,4 m/s.

Entà exportar donades, te cau permís entà consultar es lectures e entà exportar-les.

Es mesures apareishen en grafic e es escritures en ua taula. Damb sonque mesures, emplega **Descargar eth CSV**. Se selecciones mesures e escritures apareishen **CSV de mesures** e **CSV d’escritures**. Era descarga d’escritures requerís registres ena taula.

Entà conservar era seleccion e eth periòde en aguest navegador, daurís **Vistes sauvades**, cauca **Sauvar era vista actuau**, escriu eth nòm e confirma damb **Sauvar era vista**. Pòs tornar a trigar era vista des d’aqueth menú.

**Se manquen mòstres**

Se eth grafic indique **Non i a mòstres en aguest periòde**, manten era seleccion e pròva un aute periòde. Verifica era data de captura e era connexion damb eth Servidor. Un interval sense mòstres non ei ua valor zèro.

Pòs demanar a **Lirki** es assagi de lectura d’un punt, era tendéncia o un fichèr CSV. Entà programar un informe privat, triga eth punt, era freqüéncia diària o setmanau e era ora locau. Verifica eth hus orari. Eth Gateway sauve es cinc darrèri informes de cada programacion. Demana a Lirki que te mòstre es tòns informes.

<!-- screen:manual-history | Istoric deth vent dera Estacion meteorologica deth 14 ath 20 de deseme de 2026 -->

- [Resòlver problemes](#chapter-19)

## 11. Configurar alarmes e notificacions

Entà gestionar es règles e es destinataris, te cau permís entà consultar es alarmes e gestionar-ne es règles. Sonque er administrador pòt configurar SMTP.

Entà registrar alarmes non cau configurar eth corrèu, mès cada règla requerís athmens un destinatari damb adreça verificada. Entà recéber avisi per corrèu, introdusís es donades deth servidor en [**Configuracion SMTP**](/?screen=settings&section=smtp), cauca **Sauvar era configuracion**, indica eth destinatari de pròva e emplega **Enviar un corrèu de pròva**. Verifica qu’eth messatge arribe ara bóstia. Se cau verificar ua adreça, sauva-la en [**Eth mèn compde**](/?screen=settings&section=account). Se demore pendenta de verificacion e er enviament de corrèu ei disponible, cauca **Enviar eth ligam de verificacion** e emplega eth ligam deth messatge abans de trigar-la coma destinatària.

<!-- screen:manual-profile | Adreça de corrèu e estat de verificacion deth compde | Donades personaus · Irene Alba · Contacte · Corrèu electronic -->

En [**Gestion d’alarmes**](/?screen=settings&section=alarms) daurís **Regles**, cauca **Crear règla** e triga era origina, condicion, lindau quan correspongue e athmens un destinatari damb adreça verificada. Entà qu’era alarma s’active quan eth vent supère es 6 m/s, triga era lectura dera velocitat deth vent, selecciona **Lectura peth dessús deth lindau** e introdusís 6 se era unitat ei m/s. Marca **Activar era règla** e cauca **Sauvar règla**.

Damb ua condicion de pròva segura, verifica era dubertura en **Actives** e era recuperacion en **Istoriau**. Se as configurat eth corrèu, revisa eth resultat der enviament. Era acceptacion peth servidor de corrèu non garantís per era madeisha eth liurament ara bóstia. Consulta [**Notificacions**](/?screen=overview&panel=notifications) e era sua data.

Era notificacion de recuperacion ei opcionau. Se ei activada e as configurat eth corrèu, verifica tanben er enviament quan era condicion torne ara normalitat.

**Eliminar ua règla**

> **Important**
>
> En eliminar ua règla se barraràn es sues alarmes dubèrtes e s’anullaràn es avisi pendents. Se conservarà er istoriau.

Entà eliminar ua règla, cauca **Editar** e dempús **Eliminar era règla**.

**Crear ua règla damb Lirki**

Entà crear ua règla en chat, demana a **Lirki** que t’avise quan era velocitat deth vent supère es 6 m/s. Verifica eth sensor, era unitat e es destinataris. Ua lectura de 6 m/s exactes non active aguesta règla. Se manque configurar er SMTP, pòs hè’c e repréner era règla o contunhar sense corrèu. Confirma cada cambi per separat e verifica era règla en [**Gestion d’alarmes**](/?screen=settings&section=alarms).

En exemple de Vega Clara, 6,4 m/s supere eth lindau de 6 m/s. Aguesta comparason non confirme per era soleta er enviament d’un avís.

<!-- screen:manual-alarm | Alarma de vent activa en Vega Clara -->

- [Resòlver problemes](#chapter-19)

## 12. Connectar d'auti esturments

Cada integracion a es sòns permisi. Entà qu’un compde pogue activar e desactivar MQTT extèrn sense crear clients ne modificar BACnet/IP, autreja-li sonque es permisi de consulta der estat e d’activacion de MQTT extèrn.

Entà trigar punts quan crees un accès a MQTT extèrn o a MCP, te cau permís entà configurar eth servici e gestionar-ne es accèssi e es credenciaus. Sonque er administrador pòt autorizar escritures extèrnes o reactivar un servici que ne consèrve. Eth permís entà escríuer des deth visor ei independent.

PostgreSQL extèrn ei sonque de lectura. S’active quan crees eth prumèr client. Te cau permís entà gestionar es accèssi e es credenciaus deth servici.

Ua escritura pòt modificar fisicament un dispositiu. Cada accès MQTT extèrn o MCP pòt includir enquia 256 lectures e 256 escritures. Cau athmens un punt en totau. Es cambis d’identitat o catalòg pòden requerir tornar a autorizar es punts. En revocar un accès MQTT, PostgreSQL o MCP, eth client pèrderà eth permís entà emplegar-lo. Entà revocar un accès MQTT, PostgreSQL o MCP, daurís-ne eth detalh, cauca **Revocar er accès** e confirma.

### BACnet/IP

En [**Configuracion**](/?screen=settings&section=home), daurís [**BACnet/IP**](/?screen=settings&section=bacnet) e era pestanha [**Servici**](/?screen=settings&section=bacnet). Marca **Activar BACnet/IP**, selecciona es interfícies LAN damb IPv4 e introdusís **Nòm deth dispositiu**, ua **Instància deth dispositiu** unica e eth **Pòrt UDP**.

<!-- screen:manual-bacnet | Configuracion deth dispositiu BACnet/IP e des interfàcies | Servici · Desactivat · Instància deth dispositiu · 1001 · Pòrt UDP · 47808 -->

Damb eth servici abilitat, se selecciones quauqua escritura e marques **Limitar es escritures as adreces IP autorizades**, indica aumens ua adreça IPv4 d’un client autorizat en **Adreces IPv4 autorizades entà escríuer**. Era lista admet enquia 16 adreces IPv4 valides, separades per comes. Entà sonque lectura non cau aguesta lista. Sense era restriccion, quinsevolh equip damb accès a BACnet/IP pòt escríuer enes punts abilitadi.

Se as cambis sense sauvar, selecciona **Punts** ena madeisha pantalla entà conservar-les. Ena pestanha **Punts**, entà cada punt trigat, marca **Publicar** enes lectures o **Perméter** enes escritures. Cauca **Sauvar es cambis**. Verifica er estat deth servici e descorbís es objèctes des deth client BACnet.

Entà retirar permisi, desmarca es punts de lectura o escritura que ja non s’an de publicar e sauva. Tanben pòs desactivar eth servici. Verifica des deth client qu’er accès retirat ja non foncione.

### MQTT extèrn

Se emplegues un Servidor existent, confirma damb er administrator deth Servidor que MQTT extèrn ei premanit e que TCP 8885 ei permetut.

1. En [**Configuracion**](/?screen=settings&section=home), laguens deth grop **Integracions**, daurís [**MQTT extèrn**](/?screen=settings&section=external-mqtt). Se ei premanit e encara non ei actiu, cauca **Activar er MQTT extèrn**. Dempús cauca **Crear un accès**.
2. Introdusís **Nòm der accès** e triga per nòde e dispositiu es **Lectures** e **Escritures** necessàries. **Selecciona-les totes** afecte era sua lista. Damb filtre, marcar o desmarcar **Selecciona es resultats** càmbie es coincidéncies e conserve era seleccion dehòra deth filtre. Abans de crear er accès, verifica er identificador prepausat. Entà **SCADA** pòt èster `scada` o, s’ei ja ocupat, `scada_2`.
3. Cauca **Crear un accès**. Sauva era contrasenha que sonque se mòstre un còp e dempús cauca **È guardat era contrasenha**. Se la pèrs, revòca er accès e crea-ne un aute.

<!-- screen:manual-external-mqtt | Connexion MQTT e accèssi extèrns autorizadi | En servici · Servidor MQTT damb TLS · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Crear un accès -->

En **Accèssi autorizadi**, daurís **SCADA** entà consultar es donades de connexion e copiar es tèmes. Pòs tornar ena ficha quan te calgue. Era contrasenha sonque se mòstre en crear er accès.

En **Donades de connexion**, còpia eth nòm deth Servidor, eth pòrt TCP `8885`, er usuari e er ID de client. Descarga eth certificat dera autoritat de confiança. Configura eth client damb MQTT 5 e TLS, valida eth certificat deth Servidor damb aguesta autoritat e introdusís era contrasenha sauvada. En exemple, er usuari e er ID de client son `scada`.

En **Receber mesures**, desplega eth nòde e còpia eth tèma dera variabla. Entath nòde **Invernadero**, soscriu-te a un des filtres següenti. Es comodins sonque includissen es lectures autorizades.

| Soscripcion | Filtre o tèma |
| --- | --- |
| Totes es lectures | `scada/data/#` |
| Sonque Invernadero | `scada/data/invernadero/#` |
| Temperatura de toti es nòdes | `scada/data/+/temp` |
| Temperatura d’Invernadero | `scada/data/invernadero/temp` |
| Umiditat d’Invernadero | `scada/data/invernadero/hum` |
| Pression d’Invernadero | `scada/data/invernadero/pres` |

Verifica qu’arribe ua mòstra naua. Se `quality` non ei `good`, `value` serà `null`. Se non recebes mòstres, revisa era connexion TLS, es permisi e eth tèma.

Es tèmes se fixen en crear er accès. **Depósito Norte** passe a èster `deposito-norte`. Un nòde sense nòm pòt aparéisher coma `nodo4` e un aute Invernadero coma `invernadero-5`. Eth darrèr segment identifique era lectura, per exemple `temp1` o `temp2`.

Se dus dispositius deth nòde compartissen er ID d’escritura `valvula`, es tèmes d’enviament e de resultat distinguissen `valvula-d1` de `valvula-d2`. Còpia es dus tèmes dera madeisha accion.

Se càmbies eth nòm o era lengua, se consèrven es tèmes. Se substituïsses er equip o càmbies eth catalòg, torna a autorizar es punts afectadi.

**Enviar ordes** sonque apareish se i a escritures autorizades. Entara bomba, soscriu-te prumèr a `scada/result/invernadero/bomba` o a `scada/result/#` entà recéber toti es resultats.

> Verifica que sigue segur accionar era gessuda.

Emplega QoS 1 sense retencion e JSON UTF-8 damb `request_id`, `expires_at` en segondes Unix UTC e `value`. Eth venciment a d’èster futur e coma maxim 300 s dempús dera recepcion.

Aguest exemple correspon a ua gessuda booleana. Càmbia eth venciment e er identificador dera sollicitud abans der enviament.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Dempús publica en `scada/set/invernadero/bomba`.

Cèrca eth madeish `request_id` en resultat e verifica `state`. Per exemple, s’eth resultat conten `"request_id":"riego_27"` e `"state":"confirmed"`, eth dispositiu a confirmat era escritura en bus. Damb `queued`, era orde encara ei ena coa. Sonque `verified` indique qu’ua lectura vinculada a verificat eth valor.

Era recepcion confirmada peth broker non demòstre era execucion. Consulta eth messatge de resultat entà saber se eth dispositiu a confirmat o verificat era accion. Torna a emplegar `request_id` sonque entara madeisha sollicitud. Se eth resultat ei incèrt, verifica er estat fisic abans de repetir. Pròva sonque es permisi concedidi.

**Accèssi anteriors.** Se era ficha mòstre eth prefix `modulinkr/v1/`, consèrva es credenciaus e es messatges actuaus. Cada accès emplegue un solet format. Entà liéger, soscriu-te a `modulinkr/v1/{client_id}/measurements/{point_key}`. Entà escríuer, emplega era clau d’escritura e soscriu-te a `modulinkr/v1/{client_id}/results/{point_key}` abans de publicar en `modulinkr/v1/{client_id}/commands/{point_key}`.

Substituís `{client_id}` e `{point_key}` per ID deth client e era clau deth punt qu’apareishen ena ficha. Es claus de lectura e d’escritura son diferentes.

Desactivar eth servici conserve es permisi. Revocar er accès empache naues sollicituds damb aguestes credenciaus. Ua orde ja liurada ath Gateway pòt acabar.

### PostgreSQL de sonque lectura

**Consultar es darrères mesures damb DBeaver**

Emplega er ordenador a on consultaràs es donades damb DBeaver. En [**Configuracion**](/?screen=settings&section=home), laguens deth grop **Integracions**, daurís [**Accès extèrne ara basa de donades**](/?screen=settings&section=external-database).

> Consèrva era clau privada en aguest ordenador. Non la pègues en visor ne l’envies a arrés. Eth fichèr `.pem` se sauve sense contrasenha. Limita er accès ath fichèr ath tòn compde.

1. Cauca **Crear un accès** e escriu **DBeaver** en **Nòm der estrument**.
2. Cauca **Guardar era clau**. Eth navegador genère eth parelh de claus. Verifica que s’age descargat eth fichèr `.pem` e mèrca **È guardat era clau privada**. Sonque s’envie era clau publica a ModuLinkr. Se ja as un parelh de claus, triga **Utilizar ua clau existenta** e pèga era clau publica en **Clau publica SSH**. Emplega ua clau publica en format OpenSSH, Ed25519 o RSA de 3072 a 8192 bits.
3. Cauca **Crear un accès**. Sauva era contrasenha de PostgreSQL, que sonque se mòstre un còp. Se la pèrdes, revòca er accès e crea-ne un aute.

Se tornes a daurir era ficha de DBeaver, emplega era contrasenha qu’as sauvat en crear er accès.

<!-- screen:manual-external-database | Accès de lectura a PostgreSQL e donades deth tunèl SSH | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Configurar era connexion en DBeaver**

1. Crea ua connexion de tipe **PostgreSQL** e triga era connexion per servidor. Escriu exactament `127.0.0.1` en camp deth servidor e `5432` en deth pòrt. Còpia era basa de donades, er usuari e era contrasenha deth blòc **PostgreSQL**.
2. Cauca **+** e triga **SSH**. Còpia deth blòc **SSH** eth servidor, eth pòrt e er usuari. Triga era autenticacion damb clau publica e selecciona eth fichèr dera clau privada qu’as sauvat en ordenador.

> Abans d’acceptar era prumèra connexion, compara era emprenta SHA-256 que mòstre DBeaver damb era deth servidor SSH qu’indique ModuLinkr. Se non coincidissen, anulla era connexion e consulta er administrador deth Servidor.

3. Pròva era connexion damb **Test Connection**. Se era pròva va ben, sauva era connexion. Se falle, revisa er usuari de cada blòc e verifica qu’era clau privada correspone ara publica der accès.
4. En ModuLinkr, còpia era consulta de **Darrères mesures**. Daurís un editor SQL d’aguesta connexion, pège era consulta e executa-la. Verifica es dates e es valors. Se non obties cap de linha, verifica qu’eth Servidor age recebut mesures. Quan ages sauvat era contrasenha, cauca **È guardat era contrasenha**.

Er accès ei de lectura sonque entàs quate vistes `measurements`, `catalog`, `events` e `alarms`. SSH chifre era connexion e PostgreSQL emplegue SCRAM laguens deth tunèl. Mantien eth pòrt 5432 barrat a Internet. Entà retirar eth permís, daurís er accès de DBeaver, cauca **Revocar er accès** e confirma era operacion. Se barraran es sessions SQL d’aguest accès.

### MCP entà assistents extèrns

**Consultar era temperatura des d’un assistent**

En [**Configuracion**](/?screen=settings&section=home), laguens deth grop **Integracions**, daurís [**MCP**](/?screen=settings&section=external-mcp). Se ei premanit e encara non ei actiu, cauca **Activar MCP**. Er estat **Activat** indique qu’eth servici ei actiu. Entà consultar ua lectura, connècta er assistent e autoriza-lo a accedir-i.

Se non as permís entà autorizar era connexion, demana a un administrador que la configure entath tòn compde.

<!-- screen:manual-external-mcp | Estat deth servici MCP e accèssi autorizadi | Activat · Autenticacion · OAuth 2.1 · Ahíger ua aplicacion -->

1. Còpia **URL deth servidor MCP** e pège-la ena configuracion de servidors MCP der assistent. Entà seguir aguesti passi, er assistent a d’adméter servidors MCP remòts e er inici de session damb OAuth.
2. Inicia era connexion des der assistent. Quan se daurisque ModuLinkr, inicia era session damb eth compde que vòs emplegar. Verifica eth nòm dera aplicacion e era adreça de retorn. Se non reconeishes era destinacion, anulla era sollicitud.
3. En **Lectures**, cèrca **Sensor Ambiental** e mèrca sonque **Temperatura**. Dèisha sense mercar es consultes der istoric e es escritures. Revisa eth compde e es permisi abans de caucar **Autorizar**.
4. Torna en assistent e demana «Quina ei era darrèra temperatura de Sensor Ambiental e quan s’a mesurat?». Compara eth valor, era unitat e era ora damb era darrèra lectura deth nòde en ModuLinkr.

En **Accèssi autorizadi**, daurís era aplicacion. Verifica eth compde, es punts autorizadi e era darrèra activitat, se i cònste. Entà retirar sonque aguest permís, cauca **Revocar er accès** e confirma era operacion.

**Se era connexion o era consulta falle**

- **Er assistent demane un ID de client.** En MCP, cauca **Ahíger ua aplicacion** e indica eth nòm der assistent. En **URL de retorn**, pèga era adreça tau coma apareish en assistent. Verifica eth compde en **Compte d’usuari**. Selecciona era lectura e cauca **Autorizar**. Còpia er ID de client e es donades d’OAuth que te demane er assistent. Torna a connectar-te e inicia session damb aguest compde. Eth registre dera aplicacion per eth solet non da accès as donades.
- **Era aplicacion non apareish.** Escafa eth filtre. Se era lista ei ueda, demana a qui gestione es accèssi MCP que registre era aplicacion. Se era lista non se cargue, verifica era connexion damb eth Servidor e torna a provar.
- **Non se daurís era pagina d’autorizacion.** Verifica era adreça completa deth servici e s’er assistent admet OAuth. Se era sollicitud a caducat, inicia-ne ua auta des der assistent.
- **Non recebes era temperatura.** Verifica qu’eth compde dera session age accès a **Temperatura** e qu’eth nòde age ua lectura recenta. S’a cambiat er equip o eth catalòg, revisa eth permís deth punt.

**Connectar ua automatizacion**

Cauca **Connectar ua automatizacion**, escriu eth nòm deth programa, triga es punts que li hèn falta e cauca **Autorizar**. Emplega credenciaus de servici pròpries deth programa. Còpia er ID de client e sauva eth secrèt en gestor de credenciaus dera automatizacion abans de gésser. Sonque se mòstre un còp. Non compartisques cap de compde personau.

**Administracion e permisi**

S’era aplicacion ja figure en **Utilizar ua aplicacion registrada**, selecciona-la, da un nòm ar accès e triga eth compde e es punts. Se pòs autrejar er accès en nòm d’un aute compde, verifica quin as seleccionat abans d’autorizar er accès.

Selecciona **Lectures** e **Escritures** per separat. **Selecciona-les totes** afecte cada lista. Damb un filtre actiu, **Selecciona es resultats** marque o desmarque es coincidéncies d’aquera lista e conserve era seleccion dehòra deth filtre. Ua aplicacion de sonque lectura non aufrís punts d’escritura. Se era aplicacion a besonh de consultar er istoric, selecciona athmens ua lectura e marca **Perméter consultes der istoric e des estadistiques**. En retirar era darrèra lectura, era casa se desmarque e demore desabilitada.

Er administrador deth Servidor a de premanir eth servici, era connexion damb PostgreSQL e er accès HTTPS a `/mcp` e `/.well-known/oauth-protected-resource/mcp`. Eth document de descubèrta a d’identificar eth recors e er emissor corrèctes.

Configura OAuth en client. Damb un compde d’usatgèr, inícia session damb ua adreça de retorn registrada e PKCE. Un agent emplegue eth compde de servici damb `client_credentials`. Eth client obtien e presente eth token. Sollicita er abast basic `modulinkr.mcp.read`. Entà escríuer cau tanben ua aplicacion damb escritura abilitada, sollicitar `modulinkr.mcp.write` e autorizar cada punt d’escritura.

Entà verificar sense actuar sus un dispositiu, se i a lectura emplega `list_points` e `get_latest_reading`. Se er accès ei sonque d’escritura, emplega `list_write_points`. Desactivar MCP conserve es concessions e blòque sollicituds pendentes. Ua orde ja recuelhuda peth Gateway pòt acabar.

Cada lectura autorizada permet consultar er estat deth nòde damb `get_network_status` e era darrèra recepcion dirècta per LoRa damb `get_lora_signal`. Es totaus includissen sonque es nòdes damb lectures autorizades. Verifica era antiquitat deth senhau. Se manque er RSSI o era SNR, eth valor figure coma desconeishut.

- [Administrar usatgèrs e permisi](#chapter-13)

## 13. Administrar usatgèrs e permisi

Damb un compde d’administrador, daurís [**Usatgèrs e accès**](/?screen=settings&section=users) en [**Configuracion**](/?screen=settings&section=home) e selecciona **Crear usatgèr**. Introdusís es donades requerides, eth perfil e es excepcions de **Permisi**. Triga **Ligam per corrèu** se ei disponible o **Contrasenha temporau**. Revisa es donades e cauca **Crear usatgèr**.

En acabar, se daurís era ficha deth compde encara qu’eth nòm d’usatgèr apareishe en minuscules. Se as trigat **Contrasenha temporau**, verifica que se mòstre **S’a creat er usatgèr corrèctament.** Comunica era contrasenha per un canau segur. Er usatgèr l’aurà de cambiar quan inície era session.

Se as trigat **Ligam per corrèu**, verifica eth resultat der enviament. Se apareish «S’a creat er usatgèr. S’a enviat eth ligam d’activacion», demana ar usatgèr que daurisque eth ligam, verifique era adreça e cree era contrasenha.

Se apareish «S’a creat er usatgèr. Non s’a pogut enviar eth ligam d’activacion», eth compde ja existís. Verifica era adreça e era configuracion SMTP. Ena ficha deth compde, daurís **Seguretat** e cauca **Tornar a enviar eth ligam d’activacion**. Sonque se torne a enviar eth corrèu.

Se era nauta demore pendenta de confirmacion, cauca **Consultar er estat** entà veir eth resultat sense tornar a enviar era sollicitud. Se apareish «Non s’a pogut crear er usatgèr», revisa eth motiu e corregís es donades abans de tornar-ac a sajar.

### Comparar perfils e ajustar permisi

Cauca **Comparar perfils**. En mobil, cauca **Perfils** e desplaça era taula en orizontau. Desplega cada integracion entà consultar-ne es permisi.

Es compdes naui de **Consulta** pòden consultar lectures e istorics, exportar donades e veir es alarmes, es diagnostics e er estat de cada integracion. Es d’**Operacion** tanben pòden enviar escritures, reiniciar nòdes e confirmar avisi.

Es compdes existenti consèrven es permisi anteriors per miei d’excepcions quan cau. Ena ficha, daurís **Permisi** e compara es permisi efectius damb es deth perfil. Entà cada accion que se pòt delegar, triga **Segontes eth perfil**, **Perméter** o **Denegar**. Non pòdes ampliar es tòns pròpris permisi.

Eth padenaç identifique es accions reservades ar administrador, coma restaurar còpies, configurar SMTP, gestionar compdes, perfils e politiques de seguretat, restablir eth sistèma e autorizar escritures extèrnes.

### Recuperar o modificar er accès

Entà recuperar er accès se pòt sollicitar un ligam des der inici de session o demanar ar administrator que restablisque era contrasenha.

Entà modificar un compde, selecciona-lo, edita es donades o permisi e cauca **Sauvar es cambis**.

Entà desactivar-lo, sauva o descarte es cambis pendents e cauca **Desactivar compde**. Eth compde pèrderà er accès e se barraràn es sues sessions. Revisa er avís abans de confirmar. Entà recuperar er accès, emplega **Activar compde**. Conserva ua via de recuperacion administrativa. Se era gestion non ei disponibla o ei sonque de consulta, verifica permisi e disponibilitat deth servici d'identitat. Ua lista anciana non confirme er estat actuau.

### Eliminar un compde

> **Important**
>
> Era eliminacion ei irreversibla e afècte toti es Gateways d’aguest Servidor. Se barren es sessions e s’eliminen es donades personaus e es convèrses de Lirki. Se consèrven es mesures e eth registre d’activitat.

Entà eliminar un compde cau auer permisi d’administracion. Selecciona-lo, sauva o descarte es cambis pendents e cauca **Eliminar usatgèr**. Revisa es consequéncies, escriu eth nòm d’usatgèr exacte e confirma damb **Eliminar usatgèr**. Non se pòden eliminar eth compde pròpri, eth der administrador iniciau ne eth deth darrèr administrador actiu. Se un Gateway ei desconnectat, era eliminacion des sues donades personaus demore pendenta enquia que se torne a connectar. Cauca **Actualizar er estat** entà verificar-ho.

<!-- screen:manual-users | Lista d’usatgèrs e accès dera installacion -->

- [Configurar era seguretat e es certificats](#chapter-14)

## 14. Configurar era seguretat e es certificats

En [**Certificats**](/?screen=settings&section=certificates), identifica eth certificat deth Gateway, Servidor o equip e revisa er emissor, era vigéncia e es adreces cobèrtes. Un certificat compartit pòt afectar era API, MQTT extèrn e er inici de session. Abans de cambiar-lo verifica era clau e era confiança des clients.

<!-- screen:manual-certificates | Certificats e dates de validitat | Visor deth Gateway · Venciment · 2027-12-20 10:30 · En vigor -->

### Renauir un certificat

Entà un certificat existent emplega **Renauir ara**. Se eth visor encara non a certificat e s’aufrís era opcion, emplega **Premanir certificat**. Entara autoritat de certificacion emplega **Premanir cambi**. Quan s’abiliten, emplega **Validar certificat** e dempús **Installar certificat**. Verifica es connexions afectades. Non acceptes ua emprenta inesperada sense verificar-ne era origina. Eth recorrut d’un supernòde pòt èster diferent.

- [Configurar eth Gateway](#chapter-4)

## 15. Personalizar ModuLinkr

Damb permís de configuracion, daurís [**Configuracion**](/?screen=settings&section=home), [**Aparença**](/?screen=settings&section=appearance) e **Lengua**. En trigar era lengua se sauve entath Gateway e era sua pantalla e eth visor se torne a cargar. En [**Aparença**](/?screen=settings&section=appearance) tanben pòs cambiar eth mòde de color. En [**Eth mèn compde**](/?screen=settings&section=account) consulta es donades personaus e era seguretat.

<!-- screen:manual-appearance | Vista prealabla deth tèma e des colors | Mòde de color · Lengua · Aranés · Paleta · Tipe de letra -->

### Revisar eth hus orari

En [**Hus orari**](/?screen=settings&section=timezone) revisa eth hus e emplega **Sauvar era zòna orària** se lo cambies. Afècte es naues actualizacions programades de nòdes. En [**Sus ModuLinkr**](/?screen=settings&section=about) consulta era version, era licéncia e es avisi de tercèrs.

- [Consultar donades istoriques](#chapter-10)

## 16. Actualizar eth sistèma e es dispositius

> **Important**
>
> Eth visor dera version 1.0.0 non pòt installar dirèctament era 1.1.0. Non utilizes er installador de naues nautes entà actualizar un Gateway en usatge.

**Actualizar des dera version 1.1.0**

Era version 1.2.0 càmbie er actualizador der ordenador anfitrion. Abans de contunhar en visor, demana ar administrador de cada equip que seguisque eth procediment der apartat «Renovar el actualizador del anfitrión» de `shared/protocol/software-updates.md`.

> Abans d’extrèir `update-tools.tar.gz` dera version 1.2.0, verifica era signatura de `SHA256SUMS` damb ua clau publica de confiança obtenguda per un canau independent. Compara era soma de verificacion deth paquet damb era deth fichèr signat. Se falle bèra verificacion, artura era actualizacion.

1. Renauís prumèr er actualizador deth Servidor. Era operacion ei `refresh native server` en ua installacion nativa o `refresh compose server` damb Docker Compose.
2. Des deth visor, installa eth paquet deth Servidor. Abans de contunhar, verifica qu’eth Servidor recep lectures.
3. Sonque alavetz renauís er actualizador deth Gateway damb `refresh native gateway` o `refresh compose gateway`, segontes eth tipe d’installacion. Era imatge de Raspberry Pi emplegue eth mòde natiu.
4. Des deth visor, installa eth paquet deth Gateway. Verifica era version installada e era comunicacion entre eth Gateway e eth Servidor.

Es installacions naues ja includissen er actualizador de besonh.

Ena ficha deth compde pòdes verificar se consèrves eth permís entà installar de seguida es actualizacions deth Gateway. Entà programar-les o actualizar eth Servidor te cau eth permís d’actualizacion corresponent.

En [**Configuracion**](/?screen=settings&section=home), daurís **Operacion** e [**Actualizacions**](/?screen=settings&section=updates). Revisa prumèr es operacions en cors e es programades. Compara es versions installades e disponibles deth Servidor, deth Gateway, dera ràdio LoRa e des nòdes.

Cauca **Cercar actualizacions** o activa **Cercar actualizacions cada dia**. Verifica eth component, era version, es requisits e es nòtes dera version. Hè ua còpia de seguretat e planifica era interrupcion deth servici. Quan cauques **Descargar**, se premanís eth paquet e se’n verifique era integritat. Entà actualizar eth Gateway o eth Servidor, cauca **Installar** e confirma era installacion per separat. Eth Gateway pòt reiniciar eth visor e es comunicacions. Eth Servidor pòt arturar temporaument es servicis.

Abans de descargar eth paquet e abans d’arturar es servicis, eth Gateway verifique er espaci de cada volum. Ten en compde es fichèrs temporaus, era recuperacion e era resèrva entàs lectures. Damb Docker Compose tanben compde era imatge naua. Se manque espaci, libera era quantitat indicada en volum afectat sense esfaçar lectures pendentes e torna-ac a sajar.

Eth Gateway verifique era signatura, era mida dera descarga e deth contengut extret e era emprenta SHA-256. Se era verificacion falle, artura era installacion e verifica era origina e era version deth paquet.

> **Non s’a podut verificar eth firmware des nòdes.** Eth fichèr pòt èster damnat o signat damb ua clau diferenta. S’a blocat era installacion per seguretat.

<!-- screen:manual-updates | Estat d’actualizacion des components | Gateway · Installada · 1.2.0 · Disponible · 1.2.0 -->

Ena linha **Nòdes**, cauca **Veir es nòdes** entà daurir **Actualizar es nòdes**. En mobil, tòca era sageta dera linha. Se pòs installar firmware mès non as permís de lectura deth hilat, emplega era pestanha **Per USB**.

### Actualizar nòdes per USB

> **Important**
>
> Se era basa a ua hònt d’alimentacion extèrna, desconnècta-la abans de connectar er USB.

Er USB alimente er Atom e era sua basa. Es sondes pòden auer alimentacion pròpria. En [**Per USB**](/?screen=settings&section=updates&tab=usb), connècta er Atom ar ordenador damb un cable USB de donades. Cauca **Seleccionar eth nòde per USB** e autoriza er accès ath pòrt. Entà trigar un aute equip, cauca **Cambiar de nòde**. S’eth navegador non admet Web Serial, emplega Chrome o Edge en un ordenador. Tanben pòs actualizar peth hilat s’as permís entà hè’c.

> **Important**
>
> Mantien eth cable USB connectat e aguesta pestanha dubèrta enquia que s’acabe era actualizacion.

Verifica era identitat deth nòde e es versions. Se era basa ei incompatibla, coma era ASR6501, artura-te e revisa era referéncia. En ua ràdio RAK compatibla, cauca **Actualizar era ràdio RAK** sonque se cau e era opcion ei abilitada. Quan s’admete era ràdio e i age ua version diferenta entath nòde, cauca **Iniciar actualizacion** e verifica eth resultat.

### Actualizar per hilat

> **Important**
>
> Abans de programar ua actualizacion per hilat, revisa-ne es efèctes. Era resèrva afècte tota era hilat LoRa, includidi es nòdes que non s’actualizen. Pendent era resèrva se pausaràn es lectures. Er istoriau demorarà sense donades d’aguest periòde. Se conservaràn es mòstres pendentes.

En [**Per hilat**](/?screen=settings&section=updates&tab=mesh), selecciona es nòdes. Eth Gateway trigue era via d’enviament, per LoRa dirècte, a trauès d’un repetidor o per NB-IoT. Se manque era imatge, verifica er estat deth paquet en resum.

Se non resèrves era ràdio, es nòdes contunhen de préner lectures e se manten eth limit abituau de transmission. Mèrca **Reservar ràdio entà firmware pendent er orari** entà arturar es lectures pendent era actualizacion. Era resèrva per era soleta non càmbie eth limit.

Sonque pòs activar **Perméter er enviament sense eth limit abituau deth cicle de trabalh** en un banc de pròves isolat e abilitat exprèssament. Resèrva prumèr era ràdio. Er enviament s’accelère laguens der orari programat quan toti es equips que pòden transméter an confirmat era resèrva. Se se pèrd ua confirmacion, s’arture era acceleracion.

En trèir era resèrva, era opcion d’enviament rapid se desmèrque e rèste desabilitada. Era installacion automatica se trigue a despart. En méter en pausa, anullar o acabar era actualizacion, o quan s’acabe er orari, se libère era ràdio e se reprenen es lectures.

Cauca **Definir er orari**, triga era franja orària e cauca **Revisar actualizacion**. Verifica era resèrva abans de caucar **Programar**. Se preferisses decidir-ac mès tard, cauca **Sauvar borrolhon**.

Daurís **Veir eth progrès**. Sonque se compden coma actualizadi es nòdes qu’an confirmat era aviada. Er estat **En tot esperar connexion** indique qu’encara non i a cap via de comunicacion. Se ges **Sense confirmar**, cauca **Verificar era version** entà consultar era darrèra version que cònste en Gateway abans de repetir er enviament.

### Ràdio USB deth Gateway

Era ràdio LoRa deth Gateway ei diferenta dera ràdio RAK deth nòde. Era actualizacion interromp eth hilat LoRa. Deisha era ràdio connectada per USB ath Gateway. Ena linha **Ràdio LoRa**, cauca [**Veir es detalhs**](/?screen=settings&section=updates&tab=radio). Verifica es versions e cauca **Actualizar era ràdio**. S’era ràdio non respon, emplega **Recuperar per logiciau** entà tornar a installar eth firmware. En **Hilat ModuLinkr**, daurís [**Ràdio LoRa deth Gateway**](/?screen=settings&section=radio) entà verificar eth pòrt USB e era connexion. S’eth resultat ei incèrt, identifica er equip e era version abans de tornar a provar.

<!-- screen:manual-radio | Version installada ena ràdio LoRa deth Gateway | Firmware dera ràdio · Installat · 1.0.0 -->

### Consultar er istoriau

Cauca **Totes es actualizacions** entà tornar ath resum. En **Istoriau**, cauca **Veir-ho tot** e daurís [**Istoriau d’actualizacions · Per hilat**](/?screen=settings&section=updates&tab=history). En **Archivadas** tanben pòs consultar es campanhes archivades.

Eth catalòg sauve eth darrèr resultat de cada component e era programacion en vigor. Es darrèrs intents per USB provien deth registre deth Gateway. Eth servici dera ràdio sauve en memòria enquia ueit operacions. Se se reinície, se pòt pèrder aguest istoriau.

- [Consultar eth diagnostic e es operacions](#chapter-18)

## 17. Crear e restaurar còpies de seguretat

Triga er equip que vòs protegir. Entà recuperar un Servidor, verifica prumèr se pòs iniciar session. Entà restaurar eth Gateway, daurís er assistent de mesa en marcha.

[Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2)

### Crear e programar còpies

En [**Configuracion**](/?screen=settings&section=home), daurís [**Còpies e recuperacion**](/?screen=settings&section=backups) e era pestanha [**Còpies**](/?screen=settings&section=backups). Triga eth Gateway o eth Servidor. Se se demane autorizacion SSH entath Servidor, verifica er accès. Entà includir es cambis de nòdes pendents de sincronizacion, marca **Chifrar era còpia de seguretat** ena còpia deth Gateway abans de crear-la. Se chifres era còpia, introdusís e confirma era contrasenha e sauva-la a despart. Cauca **Crear còpia de seguretat**.

En crear ua còpia manuau deth Servidor, era pantalla mòstre **Emprenta de recuperacion dera còpia**. Còpia en aqueth moment es 64 caractèrs hexadecimaus e conserva-les a despart amassa damb era identificacion deth Servidor e era data. Era lista de còpies sauvades non mòstre era emprenta. Ei era emprenta SHA-256 dera clau publica de signatura deth Servidor, non eth hash deth fichèr ne ua emprenta SSH o TLS.

Abans de programar còpies deth Servidor, se recomane crear-ne ua de manuau e sauvar atau era emprenta. Servís entàs còpies automatiques quan s’emplegue era madeisha clau de signatura. Se cambie era clau, verifica eth cambi damb era persona responsabla per un mejan independent, crèa ua naua còpia manuau entà registrar era naua emprenta e conserva tanben era anteriora entà identificar es còpies antigues.

Damb eth permís entà crear còpies pòdes descargar es qu’as creat en aguesta session. Er administrador pòt consultar totes es còpies sauvades. Sonque er administrador les pòt restaurar.

En **Còpies sauvades**, verifica er equip e era data e cauca **Descargar**.

Entà còpies automatiques, configura [**Emmagazinatge en hilat**](/?screen=settings&section=backups&tab=schedule) entà cada equip e sauva es donades. En [**Programacion**](/?screen=settings&section=backups&tab=schedule), selecciona er equip e marca **Activar còpies automatiques**. Triga era frequéncia, era ora, era zòna orària e eth nombre de còpies que se conservaràn. Entà includir es cambis pendents de nòdes ena còpia automatica deth Gateway, marca **Chifrar es còpies de seguretat** ena programacion, introdusís e confirma era contrasenha se se sollicite e sauva-la a despart. Cauca **Sauvar es cambis**. Verifica **Darrèra còpia creada** e **Darrèra còpia enviada ara destinacion**, e comprova que pòs accedir as còpies.

<!-- screen:manual-schedule | Programacion des còpies de seguretat | Inactiva · Emmagazinatge en hilat · Sense destinacion · Orari -->

<!-- screen:manual-backup | Pagina de còpies e recuperacion ena configuracion -->

### Verificar era còpia d’un nòde

> **Important**
>
> Er USB alimente er Atom e era sua basa. Desconnecta era hònt d’alimentacion extèrna dera basa abans de connectar er USB e manten-la desconnectada mentre l’utilizes.

Connecta er Atom per USB ar ordenador a on emplegues eth navegador. En [**Configuracion**](/?screen=settings&section=home), [**Nòdes**](/?screen=settings&section=nodes) e [**Editar eth nòde**](/?screen=settings&section=nodes&tab=edit), selecciona **Per USB** e cauca **Liéger configuracion**. Era lectura per hilat omitís credenciaus. Se i a diferéncies o manque era còpia, verifica era identitat deth nòde e quina version vòs conservar. Quan apareishen es opcions, **Sauvar era configuracion deth nòde** envie era configuracion actuau deth nòde ath Servidor e pòt demorar pendent de sincronizacion. **Aplicar còpia deth Servidor** sobrescriu per USB era configuracion deth nòde damb era còpia completa deth Servidor. Manten er USB connectat enquia verificar eth resultat e era sincronizacion.

### Restaurar eth Servidor des d’ua session

En [**Còpies e recuperacion**](/?screen=settings&section=backups), daurís [**Restaurar eth Servidor**](/?screen=settings&section=backups&tab=restore). Aguesta operacion remplace es donades deth Servidor, non es deth Gateway. En restaurar se desactive MCP e s’eliminen es sòns accèssi. Revisa es integracions e torna a autorizar sonque es de besonh dempús dera recuperacion.

<!-- screen:manual-restore-server | Restauracion deth Servidor des d’ua session dubèrta | Origina dera còpia · Fichèr · Emmagazinatge en hilat · Verificar còpia -->

### Recuperar eth Servidor des dera pantalla d’inici de session

Abans de besonhar era recuperacion, inícia session damb un compde administrador e daurís **Còpies e recuperacion** e **Restaurar eth Servidor**. Cauca **Generar eth còdi** e sauva-lo dehòra deth Gateway: sonque se mòstre un còp. Se ja i a un còdi, **Substituïr eth còdi** demane confirmacion, invalide er anterior e barre quina que sigue session de recuperacion dubèrta. Se non se confirme era generacion, verifica er estat abans de tornar a sajar.

Se eth provedidor d’identitat non respon e ena pantalla d’inici de session s’aufrís [**Recuperar eth Servidor**](/recover-server), daurís aguesta opcion. Se era opcion non apareish o non as eth còdi de recuperacion, consulta era persona responsabla dera installacion entà recuperar er accès. Aguest recorrut non se pòt desblocar damb eth còdi iniciau, còdis personaus de dusau factor ne era emprenta dera còpia. Se dispòses deth còdi, introdusís-lo en **Còdi de recuperacion deth Gateway**, cauca **Contunhar**.

<!-- screen:manual-recovery | Camp deth còdi de recuperacion deth Gateway entà restaurar eth Servidor -->

### Verificar era còpia e restaurar eth Servidor

> **Important**
>
> Abans de restaurar o recuperar era connexion des equips, identifica era ràdio LoRa e era basa de cada nòde. Verifica qu’es ràdios e antenes admeten era banda dera còpia. Se non les pòs identificar o era banda non coincidís, artura era recuperacion.

> **Important**
>
> Era restauracion substituís es donades deth Servidor, desactive MCP e n’elimine es accèssi. Abans de confirmar, verifica era destinacion e sauva ua còpia des donades que te calen.

1. Triga **Fichèr** o **Emmagazinatge en hilat** coma origina. Se tries **Fichèr**, cauca **Seleccionar un fichèr** e selecciona era còpia. Entà ua còpia en hilat, triga-ne ua dera lista se era destinacion ei sauvada. Se non ac ei, introdusís es sues donades, cauca **Cercar còpies** e triga era còpia.
2. Cauca **Verificar còpia**. Se ei chifrada, introdusís era contrasenha e torna a caucar **Verificar còpia**. En resumit verifica er equip e era data e qu’era version mostrada coincidisque damb era deth Servidor. Se cau, emplega un installador dera madeisha version.
3. Verifica qu’era emprenta sauvada correspon ara clau de signatura que s’empleguèc entà aquera còpia. Se non as ua referéncia fisabla, non confirmes era restauracion. Introdusís es sòns 64 caractèrs hexadecimaus en **Emprenta de recuperacion dera còpia**.
4. Triga eth tipe d’installacion originau en **Tipe d’installacion deth Servidor**. Indica era destinacion en **Nòm d’ordenador o adreça IP tà SSH** e verifica er accès SSH segontes eth apartat [Verificar er accès SSH](../setup/oc-aranes.md#chapter-7) dera mesa en marcha.
5. En **Nòm d’ordenador o adreça IP deth Servidor**, emplega era adreça qu’auie eth Servidor en crear era còpia.
6. Cauca **Revisar restauracion**. Revisa era destinacion e er abast e sonque alavetz confirma **Restaurar eth Servidor**.
7. Se apareish era recuperacion d’equips, seguís es indicacions e demora eth resultat finau. Es connexions pòden demorar suspenudes enquia completar aguesta etapa.

Dempús de restaurar eth Servidor, revisa servicis, equips e integracions. Es autorizacions de MQTT extèrn e PostgreSQL s’excludissen dera còpia exportada deth Servidor e cau tornar a crear-les. Entà MQTT verifica eth certificat e era CA deth broker. Entà PostgreSQL compara era emprenta SSH der òste deth tunèl. Entà restaurar eth Gateway seguís eth apartat [Restaurar des d'ua còpia de seguretat](../setup/oc-aranes.md#chapter-2) dera mesa en marcha.

- [Consultar eth diagnostic e es operacions](#chapter-18)

## 18. Consultar eth diagnostic e es operacions

Entà executar diagnostics auançadi, te cau permís entà consultar es diagnostics e entà executar es verificacions auançades.

Se [**Resumit de hilat**](/?screen=overview) mòstre ua incidéncia, cauca **Veir detalh** ena carta deth [**Gateway**](/?screen=settings&section=system&equipment=gateway) o deth [**Servidor**](/?screen=settings&section=system&equipment=server). En **Estat deth sistèma** tròba eth servici afectat. Entà un nòde consulta eth apartat [Consultar lectures e hèr escritures](#chapter-9). Eth recompde distinguís errors e estats desconeishudi, excludís es servicis opcionaus desactivadi e compde es principaus desactivadi.

En [**Configuracion**](/?screen=settings&section=home), daurís [**Registres**](/?screen=settings&section=logs). En [**Eveniments deth hilat**](/?screen=settings&section=logs), cèrca era ora ena cronologia e compara er equip, era operacion e eth resultat. Se era data demore dehòra deth qu’ei visible, cauca **Mostrar es entrades anteriores**.

Daurís [**Diagnostic deth Gateway**](/?screen=settings&section=logs&tab=diagnostic). En pantalhes petites, era pestanha se ditz **Diagnostic**. En daurir-la se carguen es registres actuaus. Era opcion **Desplaçament automatic**, dejós dera lista, non ei mercada. Atau pòs liéger sense qu’era lista se mògue.

Escriu eth nòm deth servici o ua part deth messatge en **Cercar en diagnostic**. Cada viatge que càmbies era cèrca s’actualizen es coincidéncies. Compara era data, era origina e eth messatge.

Mèrca **Desplaçament automatic** entà seguir eth registre. Es entrades naues apareishen ath començament dera lista. Desmèrca aguesta opcion entà conservar es linhes e era posicion de lectura. Eth Gateway contunhe de registrar era activitat.

Se as permís entà exportar donades, cauca **Descargar registres mostradi** entà sauvar es linhes dera lista actuau.

Entà veir es eveniments deth Gateway en dirècte, daurís [Diagnostic](/?screen=settings&section=diagnostic), selecciona eth Gateway e inicia eth seguiment. Filtra per component o nivèu e artura eth seguiment quan acabes.

<!-- screen:manual-diagnostic | Filtres deth seguiment en temps reau deth Gateway | Gateway · Nòde USB · Modbus · Seguiment detengut · Iniciar seguiment -->

### Diagnosticar un nòde per USB

> **Important**
>
> Er USB alimente er Atom e era sua basa. Desconnecta era hònt d’alimentacion extèrna dera basa abans de connectar er USB e manten-la desconnectada mentre l’utilizes.

Entà seguir un nòde en temps reau, connecta er Atom per USB ar ordenador a on emplegues eth navegador. En [**Configuracion**](/?screen=settings&section=home), daurís [**Diagnostic**](/?screen=settings&section=diagnostic), selecciona [**Nòde USB**](/?screen=settings&section=diagnostic&tab=usb), cauca **Híger nòde USB** e autoriza eth pòrt. Se ua auta aplicacion ocupe eth pòrt, barra-la. En acabar emplega **Detier seguiment**.

En [**Configuracion**](/?screen=settings&section=home), daurís [**Quarantena**](/?screen=settings&section=quarantine) e consulta es mòstres retengudes, era data de captura e eth motiu. Ua mòstra retenguda non ei ua mòstra incorporada ar istoric. Verifica-ne er estat abans de dar-la per conservada.

- [Resòlver problemes](#chapter-19)

## 19. Resòlver problemes

Identifica eth simptòma e anòta era ora e er equip afectat. Se eth problèma contunhe, consulta eth diagnostic der equip e er estat dera darrèra operacion.

### Eth Gateway non s’aurís

Verifica alimentacion, hilat, adreça HTTPS e certificat. Torna a daurir era adreça verificada.

### Manque er istoric

Revisa era connexion ath Servidor e era [**API der istoriau**](/?screen=settings&section=database). Torna a consultar er intervau.

### Non apareish un nòde

Verifica alimentacion, ràdio, identitat e darrèra comunicacion. Torna a consultar eth resumit.

### Falle ua lectura Modbus

Verifica era alimentacion deth dispositiu, eth parelh A/B, eth comun de senhau, es terminasons, era adreça e es paramètres sèrie. Contrasta foncion e registre damb eth manuau abans de tornar a consultar.

### Eth navegador non detecte er Atom per USB

Emplega Chrome o Edge en un ordenador, verifica eth cable de donades e libera eth pòrt abans de tornar a seleccionar-lo.

### Escritura sense confirmar

Inspecciona eth dispositiu e verifica er estat fisic abans de repetir era orde.

### Non arribe ua alèrta

Revisa SMTP, eth destinatari verificat e er estat d’enviament. Envia un messatge de pròva se cau.

- [Consultar eth diagnostic e es operacions](#chapter-18)

## 20. Consultar era referéncia e eth glossari

- **Servidor.** Equip o desplegament que sauve er istoric, gestione era identitat e alòtge es servicis centraus e es integracions abilitades.
- **Gateway.** Equip que connecte eth hilat LoRa damb eth visor e eth Servidor.
- **Nòde.** Equip de camp que lieg dispositius Modbus e comunique es donades.
- **Supernòde.** Nòde damb NB-IoT que tanben pòt reenviar donades recebudes.
- **Dispositiu Modbus.** Equip de camp que respon a lectures o escritures en bus.
- **Bus RS-485.** Ligam compartit des dispositius. Eth parelh A/B transmet es donades e eth comun proporcione era referéncia de senhau.
- **Terminason.** Adaptacion enes extrèms deth bus entà redusir es reflexions deth senhau.
- **Adreça Modbus.** Numèro deth dispositiu en bus. Apartien a un ambit diferent deth numèro de nòde, encara que pòden auer eth madeish valor.
- **Registre.** Donada adreçabla definida peth fabricant.
- **Catalòg.** Definicion vigenta de dispositius, lectures e escritures.
- **Lectura.** Consulta d'ua donada.
- **Escritura.** Orde que pòt modificar er equip.
- **Captura.** Instant en qué eth nòde pren era mòstra. Eth Servidor tanben registre quan la recep.
- **Qualitat.** Estat associat ara mòstra qu’indique se era lectura ei valida, a un error o non s’a podut determinar er estat.
- **Darrèr valor valid.** Lectura valida mès recenta, que pòt èster anteriora ar darrèr assag.
- **Istoric.** Mòstres conservades en Servidor.
- **Certificat.** Identifique un servici o equip.
- **Autoritat de certificacion.** Signe certificats. Eth client verifique era signatura e se confie ena autoritat.
- **Emprenta.** Valor calculada a partir d’ua clau, un certificat o un fichèr. Se compare damb ua referéncia obtenguda per un canau independent. Entà restaurar eth Servidor s’emplegue era emprenta SHA-256 dera sua clau publica de signatura. Eth hash deth fichèr non servís entà aguest pas.

Era consòla admet adreces Modbus d'1 a 247 e trames RAW de 256 bytes coma maxim, CRC includit. MQTT extèrn e MCP permeten enquia 256 punts per lista e accès. Es limits concrèts apareishen en configurar era operacion. Es unitats e escales depenen deth dispositiu e deth catalòg.

- [Híger dispositius Modbus](#chapter-8)

## 21. Lirki · Consultar donades o demanar un cambi

Daurís **Lirki** entà consultar eth manuau o es donades a qué as accès.

Lirki aplique es madeishi permisi qu’eth visor en cada consulta e accion.

> **Important**
>
> ModuLinkr envie era tua consulta e eth contèxte pertinent ath provesidor configurat. Aguest contèxte pòt includir eth nòm dera pantalha e deth camp, nòms deth catalòg e fragments deth manuau. Er usatge dera API pòt auer un còst.

### Configurar eth provedidor d’IA

Se as permisi entà configurar era IA, daurís [**Assistent d’IA**](/?screen=settings&section=ai), triga **Provedidor**, indica eth **Modèl d’IA** e introdusís era **Clau API**. Se tries **Un aute (compatible damb OpenAI)**, introdusís tanben era **URL deth provedidor**. Cauca **Verificar e sauvar**.

Sense aguest permís, era pantalla ei sonque de lectura. Emplega es camps corresponents entàs claus e es senhaus d’accès. Non les escrigues jamès en chat.

### Consultar donades o demanar un cambi

Se preguntes com hèr un cambi, Lirki t’explique es passi. Se li demanes que lo hèsque, completa es donades que manquen e verifica era destinacion e er efècte deth cambi abans de confirmar-lo en chat. Revisa cada suggeriment e decidís se lo vòs acceptar. Entà cambiar era adreça IP o eth hilat Wi‑Fi, daurís [**Configuracion**](/?screen=settings&section=home). Aguesti cambis pòden interromper era connexion damb eth Gateway.

<!-- screen:manual-lirki | Lirki damb consultes suggerides e avís deth provedidor -->

En Vega Clara, demana era darrèra temperatura deth Sector A. Compara era valor e era ora damb eth detalh deth nòde. Se manque era mòstra, verifica quan s’a recebut era darrèra lectura valida.

- [Consultar lectures e hèr escritures](#chapter-9)
- [Híger dispositius Modbus](#chapter-8)
- [Configurar alarmes e notificacions](#chapter-11)
