# Manual d'usuari de ModuLinkr

## 1. Començar a utilitzar ModuLinkr

Aquest manual parteix d'un Gateway i un Servidor activats. Les accions depenen del compte i dels seus permisos.

[Completar l'activació](../setup/ca.md#chapter-11)

Obre l’adreça HTTPS del Gateway i inicia la sessió amb el compte i el segon factor quan es demani. Si no reconeixes el certificat, comprova l’adreça i l’autoritat abans d’introduir credencials. Si oblides la contrasenya, usa l’enllaç de recuperació si està disponible o demana ajuda a l’administrador. Si perds el segon factor, usa els codis personals d’un sol ús desats.

<!-- screen:manual-login | Pantalla d’inici de sessió del Gateway -->

<!-- screen:manual-overview | Resum de xarxa amb equips, comunicacions i última lectura -->

Obre **Lirki** per consultar el manual o les dades a què tens accés. Per canviar l’adreça IP o la xarxa Wi-Fi, obre la configuració del Gateway. El canvi pot interrompre la connexió.

### Obtenir la primera lectura

1. Per obtenir la primera lectura, prepara el node amb totes les fonts desconnectades, inclòs l’USB.
2. Munta l’equip de l’apartat [Afegir i configurar nodes](#chapter-6), el mòdem de l’apartat [Configurar LoRa i NB-IoT](#chapter-7) si uses un supernode i cableja el bus i l’alimentació de l’apartat [Afegir dispositius Modbus](#chapter-8) sense donar tensió.
3. Després connecta l’Atom per USB, configura el node i el catàleg, desa els canvis i confirma l’enviament segons l’apartat [Afegir i configurar nodes](#chapter-6).
4. Comprova la lectura al detall del node segons l’apartat [Consultar lectures i fer escriptures](#chapter-9).

### Vega Clara

Els exemples descriuen una instal·lació de reg fictícia anomenada Vega Clara. El node 3, Sector A, té un dispositiu Modbus amb adreça 1. Les lectures d’exemple són 21,5 °C de temperatura, un 32 % d’humitat del sòl i 2,4 bar de pressió. La temperatura prové del valor brut 215 amb escala 0,1.

<!-- screen:manual-reading | Lectures del node 3 del sector A de Vega Clara | Sector A · Node 3 · Temperatura · 21,5 °C -->

El node 8, Estació meteorològica, mesura un vent de 6,4 m/s. L’històric d’exemple comprèn del 14 al 20 de desembre de 2026 i acaba el dia 20 a les 10:30 CET. L’alarma per sobre de 6 m/s il·lustra el procediment i no és una recomanació de llindar.

[Utilitzar Lirki](#chapter-21)

## 2. Supervisar la xarxa

Al [**Resum de xarxa**](/?screen=overview) consulta l’estat del Gateway, els nodes i les comunicacions. Per revisar un equip prem **Mostra els detalls** a la seva targeta. La del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server) obre **Estat del sistema**. La del node obre el detall amb **Resum**, **Activitat** i **Diagnòstic**. Els comptadors són informatius.

A la targeta del Gateway o del Servidor, selecciona l’indicador que vols consultar. Toca la línia o situa-hi el punter per consultar l’hora, el valor i la unitat. Si falten mostres, la línia s’interromp. Un punt aïllat indica una sola lectura. Per examinar un pic, amplia el gràfic i tria el període.

Una comunicació recent no demostra que totes les lectures siguin vàlides. Revisa’n l’estat al detall del node segons l’apartat [Consultar lectures i fer escriptures](#chapter-9) i la data de captura a [**Dades històriques**](/?screen=visualization), [Consultar dades històriques](#chapter-10). Si encara no hi ha nodes, afegeix-ne un segons l’apartat [Afegir i configurar nodes](#chapter-6).

### Localitzar un node

Per localitzar Sector A, escriu-ne el nom a **Cerca un node**. Comprova l’interval de nodes mostrat i usa la paginació si n’hi ha més. Per comparar l’evolució, tria el període del gràfic de la targeta. Si falten nodes, esborra la cerca i selecciona **Tipus d’escriptura** per treure el filtre d’escriptura. Per obrir el detall de Sector A, prem la fletxa de la seva targeta.

- [Consultar la topologia i el mapa](#chapter-3)
- [Consultar el diagnòstic i les operacions](#chapter-18)

## 3. Consultar la topologia i el mapa

Obre [**Topologia**](/?screen=topology) per veure els equips i les rutes de lliurament observades. En seleccionar un equip, el gràfic s’hi centra. L’activitat es consulta al detall del node, segons l’apartat [Consultar lectures i fer escriptures](#chapter-9).

Al mòbil, cada targeta mostra el nom de l’equip i, a sota, el tipus i el número. Si el nom surt escurçat, toca la targeta per veure el nom sencer i la ruta. Si l’equip no té nom propi, només hi veuràs el tipus i el número.

<!-- screen:manual-topology | Enllaços de ràdio entre el Gateway i els nodes de Vega Clara | 2 · Nodes amb lliurament disponible · 2 · Via Gateway · 0 · Via NB-IoT -->

### Localitzar els nodes al mapa

Obre [**Mapa de nodes**](/?screen=locations) i usa **Cerca el node** per localitzar un node pel nom o l’ID. Només s’hi poden localitzar nodes amb posició disponible. Una ubicació fixa o última coneguda no equival necessàriament a una posició GPS recent. Quan es mostri la data de captura, comprova-la abans d’interpretar la posició.

- [Supervisar la xarxa](#chapter-2)

## 4. Configurar el Gateway

> **Important**
>
> Abans de canviar una adreça, anota l’actual, revisa el certificat i l’origen d’accés registrats i prepara una via alternativa de recuperació. Si uses Docker Compose, l’amfitrió administra la interfície de xarxa.

Amb permisos de configuració, obre [**Configuració**](/?screen=settings&section=home). A [**Wi-Fi**](/?screen=settings&section=wifi) selecciona una xarxa i prem **Connecta**. Per a la IP o el DNS de Wi-Fi o [**Ethernet**](/?screen=settings&section=ethernet) obre **Paràmetres de xarxa**, ajusta les dades i prem **Aplica la configuració**. Si Ethernet està desconnectada, prem **Desa la configuració**. El perfil es conserva.

<!-- screen:manual-ethernet | Estat de la interfície Ethernet | eth0 · Connectada · Adreça IPv4 · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Xarxa Wi-Fi actual i xarxes disponibles | Connectada · Vega Clara · wlan0 · WPA2 · Adreça IPv4 · 192.0.2.42/24 -->

Quan es demani, torna a obrir el Gateway a l’adreça indicada i prem **Conserva la connexió** abans de 120 segons. Si no es confirma a temps, espera la reversió automàtica i prova l’adreça anterior. Comprova l’inici de sessió, la ràdio i la connexió amb el Servidor.

### Configurar el servidor intermediari

El [**Proxy**](/?screen=settings&section=proxy) es configura a part. Tria **Mode de connexió**, usa **Prova la connexió** i després **Desa**.

- [Configurar la seguretat i els certificats](#chapter-14)

## 5. Administrar el Servidor

A [**Configuració**](/?screen=settings&section=home), obre [**Servidor**](/?screen=settings&section=server). Comprova la destinació i l’estat de cada connexió. El Gateway envia les lectures per l’MQTT intern i consulta l’històric a través de l’API. Una lectura visible al Gateway pot estar pendent de desar-se al Servidor.

### Provar la connexió MQTT

Obre [**MQTT intern**](/?screen=settings&section=mqtt). Comprova el nom de l’equip a **Servidor** i el valor de **Port**. Fes servir les dades del servei intern de la instal·lació. Els accessos a l’MQTT extern serveixen per connectar altres clients.

Prem **Prova la connexió**. El botó indica que la prova està en curs. Espera’n el resultat. La prova no desa els canvis. Si funciona i vols conservar la nova destinació, prem **Desa la connexió**. Si falla, revisa l’adreça i el certificat abans de tornar-ho a provar.

### Comprovar l’accés a l’històric

Obre [**API de l’historial**](/?screen=settings&section=database). A **URL de l’API**, comprova l’adreça HTTPS del Servidor. Hi pots incloure el camí `/api/v1`. No hi introdueixis una adreça del PostgreSQL.

Prem **Prova la connexió**. El botó indica que la prova està en curs. Espera’n el resultat. La prova no desa els canvis. Si funciona i vols conservar la nova destinació, prem **Desa la connexió**. Si falla, revisa l’adreça i el certificat abans de tornar-ho a provar.

### Estat del sistema

Al [**Resum de xarxa**](/?screen=overview), prem **Mostra els detalls** a la targeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server) per obrir **Estat del sistema**.

<!-- screen:manual-system | Ús de recursos del Gateway i estat dels serveis | Gateway · Recursos · CPU · 24,5 % · Memòria · 29 % -->

El recompte distingeix errors, serveis principals desactivats i serveis sense dades. Omet els serveis opcionals desactivats. BACnet/IP es mostra al Gateway. MQTT extern, PostgreSQL de només lectura i MCP es mostren al Servidor quan el seu estat està disponible. Si falten dades actuals, revisa la data, la xarxa i el certificat.

**Canviar l’adreça del visor**

A la fitxa del Gateway, **Adreça d’accés** indica l’adreça amb què has obert el visor. **Adreça configurada** mostra la que es fa servir per iniciar la sessió. Només un administrador pot canviar-la. El canvi no modifica la IP local ni el nom del Gateway.

> Abans de començar, comprova que el nom nou ja porta al mateix Gateway i que el certificat és vàlid per a aquest nom. El canvi d’adreça no configura el DNS, el túnel ni el certificat.

1. Prem **Canvia l’adreça** i escriu la nova adreça HTTPS, sense camins ni paràmetres.
2. Prem **Comprova l’adreça**. Espera que ModuLinkr confirmi que l’adreça correspon a aquest Gateway.
3. Prem **Obre l’adreça nova** i inicia la sessió amb el mateix compte d’administrador amb què has sol·licitat el canvi. Comprova que hi veus el mateix Gateway i els mateixos nodes.
4. A la sessió nova, prem **Confirma el canvi**. L’adreça anterior es conserva fins que confirmis el canvi.

Si tanques el visor, torna a la fitxa del Gateway i prem **Revisa el canvi**. Pots completar l’operació des de l’adreça nova o prémer **Cancel·la el canvi** per conservar l’anterior.

Si el certificat no és vàlid, s’obre un altre Gateway o no pots iniciar la sessió, atura’t. Conserva l’accés anterior i revisa la destinació i el certificat abans de tornar-ho a provar.

- [Consultar el diagnòstic i les operacions](#chapter-18)
- [Crear i restaurar còpies de seguretat](#chapter-17)

## 6. Afegir i configurar nodes

El node utilitza Atom Lite i una base Atom DTU LoRaWAN. Tria la referència regional i una antena per a la banda del lloc d’ús. La ràdio del Gateway, la base i les seves antenes han d’admetre la mateixa freqüència segons la normativa local. M5Stack ofereix referències regionals com A152-EU868, A152-US915 i A152-CN470. El supernode hi afegeix NB-IoT 2 Unit, SIM, antena cel·lular i cable Grove. Comprova models i revisió física abans del muntatge.

> **Important**
>
> Abans de seleccionar, donar d’alta o recuperar un equip, llegeix la referència impresa a la ràdio LoRa i a la base LoRa del node. Comprova a l’etiqueta o a la fitxa del fabricant que cada ràdio i la seva antena admeten la banda triada.

EU868 requereix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincideix, atura el procés fins a identificar l’equip i l’antena.

La confirmació només indica que la ràdio ha acceptat els paràmetres: no identifica l’antena ni demostra que la variant física sigui correcta. Una pèrdua d’enllaç en servei no demostra per si sola una incompatibilitat.

El [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) incorpora ESP32-PICO-D4. L’[Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) és la base A152-EU868, amb RS-485 i banda de 863 a 870 MHz. ModuLinkr requereix una revisió amb ràdio RAK3172-E basada en STM32WLE5. Confirma la referència abans d’adquirir-la. La base anterior LoRaWAN868 amb ASR6501 no és equivalent. Usa una antena adequada per a la banda. La [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) del supernode incorpora el mòdem SIM7028. L’Atom i el RAK tenen firmwares independents. Durant l’alta es comprova la ràdio i es pot preparar la versió admesa.

Les il·lustracions i els passos de muntatge, cablejat i preparació de la ràdio fan servir l’A152-EU868 com a exemple. En una altra variant, comprova l’esquema, els borns, l’alimentació, la polaritat i la compatibilitat del firmware abans d’utilitzar-la o actualitzar la ràdio. Triar una regió no acredita aquesta compatibilitat.

<!-- figure:08 | Atom Lite, base i antena del node; mòdem, SIM i antena cel·lular addicionals del supernode -->

Amb el conjunt sense alimentació, alinea els connectors de l’Atom Lite amb els de la base DTU i acobla’ls segons la forma dels connectors, sense forçar-los. Connecta l’antena LoRa adequada a la base abans d’alimentar-la.

<!-- figure:09 | Acoblament de l'Atom Lite a la base DTU amb els connectors orientats correctament -->
<!-- figure:10 | Antena LoRa fixada a la base del node -->

Si és un supernode, prepara ara el mòdem de l’apartat [Configurar LoRa i NB-IoT](#chapter-7). Després cableja el bus i l’alimentació segons la part física de l’apartat [Afegir dispositius Modbus](#chapter-8), amb totes les fonts desconnectades. Torna a aquesta secció per donar d’alta el node per USB. Encara no alimentis el conjunt.

### Donar d'alta per USB

1. Obre el Gateway amb Chrome o Edge a l’ordinador. L’USB alimenta l’Atom i la base. Desconnecta la font d’alimentació externa de la base abans de connectar l’USB i mantén-la desconnectada mentre el facis servir. Connecta l’Atom a l’ordinador amb un cable USB de dades. Deixa la ràdio LoRa connectada al Gateway.

<!-- figure:14 | USB de dades de l'Atom connectat a l'ordinador que executa el navegador -->

2. A [**Configuració**](/?screen=settings&section=home) obre [**Nodes**](/?screen=settings&section=nodes), prem **Afegeix un node** i després **Selecciona un node per USB**.
3. Selecciona i autoritza el port de l’Atom al navegador. Si ja té configuració, l’assistent ofereix **Edita la configuració** o **Configura com a nou**. Conserva la configuració existent si la vols editar. Un Atom nou sense identitat es pot seleccionar per a la primera preparació.

<!-- screen:manual-node-usb | Pantalla d’alta de node amb l’opció de selecció per USB -->

4. Revisa **Identitat**, assigna un número disponible i configura **Comunicacions**. A **Modbus** afegeix el dispositiu i la lectura segons l’apartat [Afegir dispositius Modbus](#chapter-8). Desa el dispositiu a l’esborrany.
5. A **Revisa i desa** tria **Desa la configuració**. A la confirmació, revisa la destinació i l’avís sobre la preparació de l’Atom o l’actualització del RAK. Confirma amb **Desa la configuració**. Mantén l’USB de dades connectat fins que es confirmi el desament.

Si es perd la connexió o l’enviament queda pendent de confirmació, torna a connectar el mateix node per USB i prem **Llegeix la configuració**. Compara la configuració del node amb la que volies desar. Torna-la a enviar només si comproves que els canvis no s’han aplicat.

Si el node ha aplicat els canvis i només falta confirmar la còpia, no els tornis a enviar. El Gateway torna a provar de confirmar-la. Amb el microprogramari 1.1.0 del node i una clau de recuperació activa, pot confirmar a distància la recepció d’una còpia que ja té registrada. Si continua pendent, torna a connectar el mateix node per USB i prem **Llegeix la configuració**. Amb versions anteriors pot caldre aquest pas.

Si el node rebutja un altre enviament perquè no té prou espai per protegir la còpia pendent, resol primer la incidència per USB. Per comparar tot el contingut, incloses les credencials, també cal llegir la configuració per USB. La confirmació a distància només acredita que s’ha rebut la còpia.

Un cop confirmat el desament, desconnecta el cable USB de dades de l’ordinador. Alimenta el node només per la via triada a l’apartat [Afegir dispositius Modbus](#chapter-8). A l’A152-EU868, si fas servir el port USB-C de l’Atom Lite, connecta una font de 5 V i no connectis cap altra font a l’entrada d’alimentació de la base. Si fas servir l’entrada de la base, deixa desconnectat l’USB de l’Atom. Alimenta per separat el dispositiu Modbus amb la tensió i polaritat indicades pel fabricant. Obre el detall del node i comprova la lectura segons l’apartat [Consultar lectures i fer escriptures](#chapter-9).

Per editar un node existent, obre [**Configuració**](/?screen=settings&section=home), [**Nodes**](/?screen=settings&section=nodes) i [**Edita el node**](/?screen=settings&section=nodes&tab=edit), selecciona **Per USB** i prem **Llegeix la configuració** abans de modificar-lo.

### Llegir i enviar la configuració per la xarxa

A **Via de connexió**, tria **Per xarxa (LoRa o NB-IoT)**, selecciona el node i prem **Llegeix la configuració**. Mentre es mostra **S’està establint la comunicació amb el node**, el Gateway tria la via automàticament. El quadre de progrés indica la tecnologia emprada tan bon punt es coneix.

Prem **Tanca** per sortir de l’editor i continuar treballant. La lectura continua al Gateway. Només pots prémer **Cancel·la** si la lectura per LoRa encara és a la cua i es pot cancel·lar. Prem **Mostra el progrés** a la fitxa del node o a l’editor per reprendre el seguiment.

Quan rebis l’avís, obre la campana i prem **Mostra el node** i després **Obre la configuració llegida**. També pots recuperar el resultat des de **Selecciona el node**, fins i tot si tornes a iniciar la sessió. No s’inicia cap altra lectura. Si hi ha canvis sense desar, es conserva l’esborrany. Desa’l o descarta’l abans d’obrir el resultat. La lectura per xarxa omet les credencials.

Després de l’enviament, comprova la data, l’hora, la via i l’identificador de l’operació a la fitxa del node. **Pendent** indica que el Gateway espera el node i **Enviant**, que la transferència és en curs. Només **Configuració aplicada** confirma que el node ha aplicat els canvis. Si els rebutja, consulta’n el motiu i segueix la indicació que es mostra.

Si apareix **Sense confirmar**, consulta l’operació original a la fitxa o a l’avís de la campana. La consulta no repeteix l’ordre. Si encara no tens resposta, llegeix la configuració i compara els valors abans de decidir si cal tornar-la a enviar.

Quan acabi la lectura, obre **Comunicacions**. Si el xifratge està activat, al camp **Clau de xarxa** hi apareix **Sense canvis**. Per canviar la clau, obre [**Xarxa LoRa**](/?screen=settings&section=mesh) i tria **Programa el canvi coordinat**.

A **NB-IoT del supernode**, deixa en blanc els camps **Usuari APN** i **Contrasenya APN** per conservar-ne els valors. El node els desa, però no els retorna en les lectures per xarxa. És normal que els camps apareguin buits. Per enviar valors nous et cal una connexió protegida. Per esborrar-los, connecta el node per USB.

Una configuració desada a l'esborrany encara no està aplicada al node. Comprova el resultat i la sincronització amb el Servidor. Revisa la destinació abans de substituir-ne la identitat.

### Interpretar el LED de l’Atom Lite

Observa el LED de l’Atom Lite al node o al supernode. En verd, groc o cian, la llum fixa indica que s’ha rebut una confirmació recent. Si alterna un segon encès i un altre apagat, falta aquesta confirmació.

<!-- figure:24 | Ubicació del LED d’estat de l’Atom Lite al node i al supernode -->

- **Blanc.** L’equip està arrencant.
- **Blau intermitent.** L’hora encara no s’ha sincronitzat o no s’ha trobat cap via d’enviament. Si continua, comprova l’enllaç LoRa i, en un supernode, el registre NB-IoT.
- **Verd.** La via és LoRa. La llum fixa indica que el Gateway ha confirmat la recepció.
- **Groc.** La via passa per un supernode. La llum fixa indica que aquest es fa càrrec de la mostra per reenviar-la. Això no confirma que hagi arribat al Servidor.
- **Cian.** En un supernode, la llum fixa indica que el broker MQTT ha confirmat la publicació per NB-IoT.
- **Vermell fix.** Falta la configuració, no és vàlida o hi ha un error que impedeix iniciar la comunicació. Comprova la configuració i la ràdio.
- **Vermell amb parpelleig lent.** No hi ha cap via d’enviament després d’esgotar els intents. Comprova la cobertura i l’enllaç LoRa o el registre NB-IoT, segons l’equip.
- **Dos flaixos vermells ràpids cada 6 segons.** Apareixen sobre la indicació normal i assenyalen almenys tres cicles Modbus consecutius amb errors. Revisa el bus i el dispositiu.
- **Violeta intermitent ràpid.** L’equip està rebent firmware. Mantén l’alimentació.
- **Violeta fix.** L’equip pot estar preparant la ràdio RAK o instal·lant firmware abans de reiniciar-se. Mantén l’alimentació.

Si la incidència persisteix, consulta el diagnòstic per USB de l’apartat [Consultar el diagnòstic i les operacions](#chapter-18).

- [Configurar LoRa i NB-IoT](#chapter-7)
- [Afegir dispositius Modbus](#chapter-8)

## 7. Configurar LoRa i NB-IoT

El nom comercial de la base inclou LoRaWAN. ModuLinkr usa LoRa P2P i no necessita infraestructura LoRaWAN. **Actua com a repetidor** retransmet per LoRa i no necessita mòdem. **Ofereix connexió mòbil als nodes veïns** usa la connexió NB-IoT d’un supernode per als nodes veïns. Els paràmetres compartits es gestionen a [**Xarxa LoRa**](/?screen=settings&section=mesh). Aquests ajustos es trien a **Comunicacions** durant l’alta del node, després de muntar l’equip.

A **Xarxa LoRa**, tria **Regió** i ajusta **Freqüència (Hz)** segons el lloc d’ús i la normativa local. La freqüència ha de ser la mateixa al Gateway i als nodes i estar dins la banda de les seves ràdios i antenes. El selector ofereix EU868, US915, CN470 i AS923. Triar una opció no verifica la compatibilitat física.

**Preparar el mòdem NB-IoT**

Cal una nano-SIM de l’operador amb NB-IoT actiu que estigui a punt quan s’encengui l’equip, sense demanar el PIN. El firmware no l’introdueix, de manera que la connexió NB-IoT no arriba a configurar l’APN ni a registrar-se si la targeta el demana. Consulta a l’operador com preparar la targeta abans del muntatge.

La [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B incorpora el SIM7028. Abans d’obrir-la, desconnecta l’alimentació i el cable Grove.

1. A la cara posterior identificada per l’etiqueta, retira els tres cargols amb la clau Allen subministrada i aixeca la tapa amb cura.
2. En obrir-la es veu el revers de la placa. Treu-la amb cura i gira-la per accedir al lector interior. Mantén connectat el cable fi de l’antena, sense estirar-lo ni tensar-lo.
3. Fes lliscar la tanca metàl·lica en la direcció marcada OPEN i aixeca-la.
4. Col·loca la nano-SIM amb els contactes cap als del lector, fent coincidir la cantonada retallada amb la forma de l’allotjament.
5. Baixa la tanca i fes-la lliscar cap a LOCK. Si la teva revisió és diferent, comprova’n les marques.
6. Torna a girar la placa i posa-la en la posició original sense pinçar el cable. Col·loca la tapa i fixa els tres cargols.

<!-- figure:11 | Tapa posterior de la U111-B amb tres cargols, gir de la placa, lector interior, tanca OPEN/LOCK i nano-SIM -->

7. Un cop tancat el mòdem, connecta l’antena mòbil exterior al connector SMA de la U111-B.

<!-- figure:12 | Antena mòbil exterior connectada al connector SMA de la U111-B tancada -->

8. Connecta el cable Grove entre el mòdem i el port Grove de l’Atom Lite. El port Grove de la base DTU té altres senyals i no és intercanviable. Si tens dubtes, contrasta les marques i la revisió física.

En els models indicats, el port Grove de l’Atom Lite exposa GPIO 26 i 32. El de la base DTU exposa GPIO 25 i 21. L’Atom rep dades del mòdem per GPIO 32 i n’hi envia per GPIO 26. Comprova els senyals i la revisió abans de connectar.

<!-- figure:13 | Cable Grove entre NB-IoT 2 Unit i el port de l'Atom Lite, diferenciat del port de la base -->

Amb el mòdem tancat i totes les fonts desconnectades, segueix el cablejat de l’apartat [Afegir dispositius Modbus](#chapter-8) sense alimentar el conjunt.

### Configurar la xarxa LoRa

[Obtenir el codi de configuració](../setup/ca.md#chapter-4)

Abans de donar d’alta el node, comprova que la regió i la freqüència coincideixen amb les del Gateway.

A [**Xarxa LoRa**](/?screen=settings&section=mesh), sota **Paràmetres compartits**, comprova la regió, la freqüència en MHz i el nombre de nodes. Introdueix la freqüència en Hz. Mentre edites els camps, **En ús** continua mostrant els valors aplicats.

Llegeix l’avís abans de triar **Desa només en el Gateway** o **Programa el canvi coordinat**. Si només canvies la configuració del Gateway, els nodes poden perdre la connexió. El canvi coordinat només es pot fer dins la mateixa regió.

### Configurar el supernode

Durant l’alta per USB de l’apartat [Afegir i configurar nodes](#chapter-6), a **Identitat** tria **Tipus** i després **Node** o **Supernode (amb NB-IoT)**. Configura els canals a **Comunicacions**.

A **Comunicacions**, dins de **NB-IoT del supernode**, introdueix a **APN** el valor proporcionat per l’operador, amb un màxim de 32 bytes. Si l’operador exigeix autenticació, consulta-li si ja està configurada a la SIM o al mòdem. **Usuari APN** i **Contrasenya APN** no desbloquegen la SIM ni substitueixen al mòdem l’autenticació configurada per l’operador. Després de desar a l’apartat [Afegir i configurar nodes](#chapter-6), comprova el registre cel·lular i la connexió MQTT i confirma que una mostra nova ha arribat al Servidor. La cobertura sola no acredita el lliurament. No comparteixis credencials.

- [Afegir i configurar nodes](#chapter-6)
- [Afegir dispositius Modbus](#chapter-8)

## 8. Afegir dispositius Modbus

Identifica el model i la revisió de la base i del dispositiu de camp. Desconnecta totes les fonts, inclòs l’USB, i verifica que no hi hagi tensió. Consulta les marques i la documentació de cada equip. A l’A152-EU868, les marques són `485B`, `485A`, `9-24V` i `GND`. No dedueixis la funció dels borns per la posició a les figures ni pel color dels cables.

Les figures i el cablejat d’aquest article corresponen a l’A152-EU868. Per a una altra revisió, consulta’n l’esquema i les especificacions abans de connectar o alimentar.

Amb l’Atom Lite a dalt i les entrades dels cables de cara a tu, els cargols queden a sota. Mantén aquesta orientació de la regleta separada quan la comparis amb les marques de la base. Si gires la peça per tenir els cargols a dalt mentre mires les entrades, l’ordre aparent s’inverteix.

> **Important**
>
> Comprova per separat la tensió i la polaritat admeses per cada equip. No apliquis mai tensió de camp a A, B, USB ni Grove.

<!-- figure:15 | Entrades de la regleta taronja de quatre pols segons les marques de la base -->

### Connectar el bus

1. Comprova als esquemes dels dos equips quins borns corresponen al parell de dades. Les denominacions A i B poden variar segons el fabricant. A més del parell, el bus Modbus de dos fils necessita un tercer conductor per al comú de senyal. A l’A152-EU868 correspon a `GND`.
2. Amb la regleta separada i sense tensió, introdueix cada conductor del parell de dades al seu born i estreny els cargols sense deixar fils de coure solts.

<!-- figure:16 | Preparació del parell A/B i collament vist des de sota, sense girar la regleta -->

Identifica el comú a l’esquema de la sonda abans de connectar-la. Si la fitxa només indica A i B i no aclareix quina és la referència, atura’t i consulta el fabricant.

- Si hi ha un conductor `COM` independent, fes-lo servir com a comú del bus. Si el port RS-485 està aïllat, conserva l’aïllament entre aquest comú i l’alimentació.
- En una sonda de quatre fils, fes servir el retorn d’alimentació com a comú només si ho especifica el fabricant. Si ja hi ha previst un camí comú entre els equips, comprova’l i no el dupliquis.

Connecta el parell i el comú a la sonda segons el seu esquema. Les figures mostren el bus ja connectat. De moment, deixa lliure l’extrem del comú que va al node.

<!-- figure:20 | Exemple de sonda de temperatura amb alimentació pròpia i comú de senyal separat -->
<!-- figure:20B | Sonda de temperatura de quatre fils. Aquesta connexió només s’aplica si el fabricant indica que el negatiu d’alimentació de la sonda també serveix com a comú del bus. -->

3. Amb tot sense tensió, tria només una de les opcions següents i prepara’n les connexions sense connectar encara cap font.

   - Si vols alimentar l’Atom Lite amb 5 V per USB-C, connecta el comú del bus al born `GND` de la base i deixa lliure `9-24V`. No connectis cap font a l’entrada de la base.
   - Si vols alimentar el node per la base, deixa desconnectat l’USB de l’Atom i, amb la font del node sense tensió, connecta’n el conductor positiu al born `9-24V`. El comú del bus i el retorn de la font del node comparteixen `GND`. Fes servir un connector de derivació extern amb tres entrades unides elèctricament, adequat als conductors i al corrent. Connecta per separat a les entrades un conductor curt des de `GND`, el negatiu de la font del node i el comú del bus. Fes servir un conductor per born i per entrada.

   Prepara per separat l’alimentació del dispositiu Modbus amb la tensió i la polaritat que indiqui el fabricant. En els exemples amb `COM` independent, el negatiu de la font de la sonda queda fora de la derivació del node. Mantén totes les fonts desconnectades.

<!-- figure:18 | Connexió del comú a GND segons l’alimentació del node, sense mostrar A/B -->

La guia Modbus sèrie exigeix connectar el comú directament a terra de protecció (`PE`), preferiblement en un sol punt del bus. Requereix cable apantallat i connectar la pantalla a `PE` en un extrem de cada cable. La pantalla no substitueix el comú. Comprova aquestes connexions a l’esquema de la instal·lació. No improvisis ponts al node.

4. Per a diversos dispositius, connecta el bus en cadena i assigna una adreça Modbus diferent a cadascun. Evita derivacions llargues.
5. Comprova si hi ha terminació integrada o activada als dos extrems. Si cal, posa entre A i B una resistència adequada al cable i als equips a l’extrem corresponent. No dupliquis terminacions ni les posis en equips intermedis.

<!-- figure:17 | Terminació entre A i B només on cal -->
<!-- figure:21 | Cadena Modbus amb comú de senyal i terminacions als extrems -->

6. Insereix la regleta a la base sense tensió, amb els cargols cap avall. Comprova la subjecció i l’alimentació prevista per a cada equip. Encara no connectis les fonts.

<!-- figure:19 | Inserció de la regleta sense tensió, amb A/B i el comú connectats (opció USB-C) -->
<!-- figure:22 | Node amb ràdio LoRa, alimentació per USB-C i sonda de temperatura -->
<!-- figure:22B | Node alimentat per la base. La imatge ampliada mostra el negatiu de la font del node unit al comú del bus. El negatiu de la font de la sonda queda separat. -->
<!-- figure:23 | Supernode amb mòdem, alimentació per USB-C i sonda de temperatura -->

Amb el cablejat acabat i el conjunt encara sense alimentació, torna a l’apartat d’alta per USB de l’apartat [Afegir i configurar nodes](#chapter-6). El catàleg següent es configura durant aquesta alta.

### Definir i comprovar el catàleg

Durant l’alta de l’apartat [Afegir i configurar nodes](#chapter-6) obre **Modbus**. Ajusta velocitat, paritat i altres paràmetres del port segons el dispositiu. Selecciona **Afegeix un dispositiu** i introdueix l’adreça Modbus.

<!-- screen:manual-modbus-port | Paràmetres del port Modbus del node | Velocitat de transmissió · 9600 · Paritat · Cap (N) · Bits de parada · 1 · Afegeix un dispositiu -->

<!-- screen:manual-modbus-device | Identificació i adreça del dispositiu Modbus | Modbus 1 · Adreça Modbus 1 · Lectures · Escriptures -->

Obre **Lectures**, prem **Afegeix una lectura** i defineix la lectura amb les dades del fabricant. En aquest exemple, per al sensor d’adreça Modbus 1 del node 3, selecciona **Registres de retenció** per a la funció 0x03. Usa el registre 0 en base zero, tipus `int16`, escala 0,1 i unitat °C. El valor brut 215 representa 21,5 °C. Comprova abans el manual i els paràmetres del dispositiu. Prem **Desa els canvis**. La lectura queda a l’esborrany.

<!-- screen:manual-modbus-read | Registre, tipus i escala de la lectura de temperatura | Registres de retenció · 0x03 · Adreça del registre · 0 · int16 · Escala · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Lectura de temperatura a l’esborrany del dispositiu | Modbus 1 · Temperatura · Registres de retenció · Desa el dispositiu -->

Si el fabricant admet una escriptura concreta, obre **Escriptures** i prem **Afegeix una escriptura**. Defineix l’operació, l’adreça i els valors admesos. Configura la confirmació i la lectura associada quan correspongui. Prem **Desa els canvis**. L’escriptura queda a l’esborrany.

<!-- screen:manual-modbus-write | Opció per afegir una escriptura admesa pel dispositiu | 0 escriptures · Afegeix una escriptura -->

Prem **Desa el dispositiu**. El dispositiu queda a l’esborrany. Després segueix el desament i la confirmació de l’apartat [Afegir i configurar nodes](#chapter-6) per aplicar la configuració al node.

A [**Consola Modbus**](/?screen=modbus) tria el mode **Guiat** o [**RAW manual**](/?screen=modbus&tab=manual) i després el node i el dispositiu. Comprova que l’adreça del registre és en base zero. Revisa la destinació i l’ordre abans de prémer **Envia l’ordre** i consulta la resposta. Una operació que modifica l’equip demana confirmació addicional. No executis una escriptura com a prova. Si el resultat no es confirma, comprova l’estat físic abans de repetir.

<!-- screen:manual-modbus | Consola Modbus amb la selecció de la destinació i una consulta preparada | 0x03 · Llegeix registres de retenció · Adreça inicial (base 0) · 0 · Nombre de registres · 1 · 01 03 00 00 00 01 84 0A -->

### Configurar amb Lirki

> **Important**
>
> Abans de fer servir **Configura amb Lirki**, comprova que el proveïdor, el model i la clau API estiguin configurats a [**Assistent d’IA**](/?screen=settings&section=ai).

1. Amb el dispositiu Modbus obert, prem **Configura amb Lirki** abans de **Desa el dispositiu**. Si ja l’has desat, torna a obrir-lo amb **Edita**.
   - Introdueix el **Model de l’equip** o adjunta el **Manual en PDF**.
   - En prémer **Analitza**, ModuLinkr envia al proveïdor configurat el model del dispositiu, si l’indiques, i el fitxer, si adjuntes un PDF. L’anàlisi pot generar costos.
   - Prem **Analitza**. Les propostes se sol·liciten en l’idioma actual del visor.

<!-- screen:manual-modbus-lirki | Dades del dispositiu que es poden enviar a Lirki per analitzar-les | Escriu el model del dispositiu o adjunta’n el manual. · Un altre (compatible amb OpenAI) rebrà el model de l’equip per cercar-ne la documentació. La consulta pot generar costos. -->

2. A **Lectures** i **Escriptures**, marca **Inclou** per a les propostes que vulguis. Si apareix **Pendents**, revisa aquest apartat. Contrasta les referències, funcions, adreces i formats amb el manual del fabricant. Revisa l’escala i el desplaçament, també en les lectures digitals quan estiguin documentats.

3. Si es proposen el mode de lectura agrupada o individual i la pausa entre transaccions del dispositiu, comprova que constin a la documentació i tria els que vulguis incorporar. La pausa entre transaccions no és el període de mostreig.

4. Per revisar, per exemple, la pausa entre transaccions, prem **Sol·licita una revisió**, escriu la indicació, prem **Envia a Lirki** i comprova la proposta abans d’afegir-la a l’esborrany.

5. Obre **Ajusta el control**. Per escriure en un registre, tria **Entrada numèrica**, **Llista d’opcions** o **Botó d’acció**. Per a les bobines, fes servir **Interruptor**. Revisa els valors admesos pel registre, la ubicació, la confirmació i la lectura associada opcional. La vista prèvia no envia ordres. Prem **Desa els canvis** per tornar a la taula.

6. Després de marcar l’escriptura, si apareix **Afegeix les lectures de comprovació**, fes-lo servir per incloure les que faltin. Per a una escriptura existent, selecciona **Actualitza només la presentació** si la vols modificar. Se’n conserven l’identificador i el registre.

7. Prem **Revisa els canvis** i comprova la destinació i els canvis. Si hi ha actualitzacions o canvis en el mode o la pausa, prem **Aplica els canvis a l’esborrany**. Si només hi ha operacions noves, prem **Afegeix a l’esborrany**. Això no executa escriptures ni envia la configuració al node.

Prem **Desa el dispositiu**. El dispositiu queda a l’esborrany. Després segueix el desament i la confirmació de l’apartat [Afegir i configurar nodes](#chapter-6) per aplicar la configuració al node.

- [Consultar lectures i fer escriptures](#chapter-9)
- [Utilitzar Lirki](#chapter-21)

## 9. Consultar lectures i fer escriptures

Al [**Resum de xarxa**](/?screen=overview), prem la fletxa de la targeta del node Sector A. En l’exemple, el seu dispositiu Modbus té l’adreça 1. Busca a **Lectures** de la pestanya **Resum** el nom configurat per a la seva temperatura. Amb escala 0,1, el valor brut 215 equival a 21,5 °C. Compara **Última lectura** amb **Última activitat**. El node pot haver transmès després de capturar la mostra.

Per comprovar l’estat de les lectures, consulta l’indicador Modbus al peu del detall. Situa-hi el punter o toca’l en una pantalla tàctil. Si falla la consulta següent, 21,5 °C continua sent l’últim valor vàlid, no una mesura nova. La fila pot indicar **Sense dades**. Per comprovar quan es va registrar la temperatura, consulta [**Dades històriques**](/?screen=visualization), [Consultar dades històriques](#chapter-10).

### Comprovar la destinació d’una escriptura

Si el node disposa de controls, la secció **Escriptures** apareix sota **Lectures** a la pestanya **Resum**. Com a exemple independent, revisa una consigna configurada en un altre dispositiu i observa’n la destinació i els límits sense tocar el control ni canviar valors.

> **Important**
>
> Abans d’una ordre real comprova el node, el dispositiu, el valor i el possible efecte físic.

Un interruptor pot enviar l’ordre en canviar d’estat. Per a valors o opcions usa **Aplica** i per a accions **Executa**. Només apareix una confirmació addicional si l’escriptura la té configurada. Consulta el resultat i la lectura associada si n’hi ha. L’acceptació no demostra per si sola el canvi físic. Si no queda confirmat, inspecciona l’equip abans de repetir.

A **Activitat** revisa la data i el resultat de l’ordre, inclòs el valor verificat quan existeixi. A **Diagnòstic** comprova la ruta de les dades, el senyal LoRa i l’últim error registrat si està disponible.

- [Resoldre problemes](#chapter-19)

## 10. Consultar dades històriques

Obre [**Dades històriques**](/?screen=visualization). Selecciona les mesures o escriptures que vols consultar. En mòbil, obre **Dades**; el nombre indica les seleccions actuals. Tria les dades i prem **Fet**. Pots usar **Cerca pel nom** i agrupar **Per node**.

Per a l’exemple de Vega Clara, selecciona el vent de l’Estació meteorològica. A **Tria dates i hores**, indica del 14 de desembre de 2026 a les 00:00 al 20 de desembre a les 10:30 CET i prem **Mostra el període**. Comprova l’interval mostrat i la unitat m/s. L’última mostra de l’exemple és 6,4 m/s.

Per exportar dades necessites permís per consultar les lectures i per exportar-les.

Les mesures apareixen al gràfic i les escriptures en una taula. Amb només mesures, usa **Descarrega CSV**. Si selecciones mesures i escriptures apareixen **CSV de mesures** i **CSV d’escriptures**. La descàrrega d’escriptures requereix registres a la taula.

Per conservar la selecció i el període en aquest navegador, obre **Vistes desades**, prem **Desa la vista actual**, escriu el nom i confirma amb **Desa la vista**. Pots tornar a triar la vista des d’aquest menú.

**Si falten mostres**

Si el gràfic indica **No hi ha mostres en aquest període**, conserva la selecció i prova un altre període. Comprova la data de captura i la connexió al Servidor. Un interval sense mostres no és un valor zero.

Pots demanar a **Lirki** els intents de lectura d’un punt, la tendència o un fitxer CSV. Per programar un informe privat, tria el punt, la freqüència diària o setmanal i l’hora local. Comprova el fus horari. El Gateway conserva els cinc darrers informes de cada programació. Demana a Lirki que et mostri els teus informes.

<!-- screen:manual-history | Històric del vent de l’Estació meteorològica del 14 al 20 de desembre de 2026 -->

- [Resoldre problemes](#chapter-19)

## 11. Configurar alarmes i notificacions

Per gestionar les regles i els destinataris cal tenir permís per consultar les alarmes i per gestionar-ne les regles. Només l’administrador pot configurar l’SMTP.

Per registrar alarmes no cal configurar el correu, però cada regla exigeix almenys un destinatari amb adreça verificada. Per rebre avisos per correu, introdueix les dades del servidor a [**Configuració SMTP**](/?screen=settings&section=smtp), prem **Desa la configuració**, indica el destinatari de prova i usa **Envia un correu de prova**. Comprova que el missatge arriba a la bústia. Si cal verificar una adreça, desa-la a [**El meu compte**](/?screen=settings&section=account). Si està pendent de verificar i l’enviament de correu està disponible, prem **Envia l’enllaç de verificació** i usa l’enllaç del missatge abans de triar-la com a destinatària.

<!-- screen:manual-profile | Adreça electrònica i estat de verificació del compte | Dades personals · Irene Alba · Contacte · Correu electrònic -->

A [**Gestió d’alarmes**](/?screen=settings&section=alarms) obre **Regles**, prem **Crea una regla** i tria l’origen, condició, llindar quan correspongui i almenys un destinatari amb adreça verificada. Perquè l’alarma s’activi quan el vent superi els 6 m/s, tria la lectura de velocitat del vent, selecciona **Lectura per sobre del llindar** i introdueix 6 si la unitat és m/s. Marca **Activa la regla** i prem **Desa la regla**.

Amb una condició de prova segura, comprova l’obertura a **Actives** i la recuperació a **Historial**. Si has configurat el correu, revisa el resultat de l'enviament. L'acceptació pel servidor de correu no garanteix per si sola el lliurament a la bústia. Consulta [**Notificacions**](/?screen=overview&panel=notifications) i la data.

La notificació de recuperació és opcional. Si està activada i has configurat el correu, comprova també l’enviament quan la condició torni a la normalitat.

**Eliminar una regla**

> **Important**
>
> En eliminar una regla es tancaran les seves alarmes obertes i es cancel·laran els avisos pendents. Es conservarà l’historial.

Per eliminar una regla, prem **Edita** i després **Elimina la regla**.

**Crear una regla amb Lirki**

Per crear una regla al xat, demana a **Lirki** que t’avisi quan la velocitat del vent superi els 6 m/s. Comprova el sensor, la unitat i els destinataris. Una lectura de 6 m/s exactes no activa aquesta regla. Si falta configurar l’SMTP, pots fer-ho i reprendre la regla o continuar sense correu. Confirma cada canvi per separat i comprova la regla a [**Gestió d’alarmes**](/?screen=settings&section=alarms).

En l’exemple de Vega Clara, 6,4 m/s supera el llindar de 6 m/s. Aquesta comparació no confirma per si sola l’enviament d’un avís.

<!-- screen:manual-alarm | Alarma de vent activa a Vega Clara -->

- [Resoldre problemes](#chapter-19)

## 12. Connectar altres eines

Cada integració té permisos propis. Perquè un compte pugui activar i desactivar l’MQTT extern sense crear clients ni modificar el BACnet/IP, concedeix-li només els permisos de consulta de l’estat i d’activació de l’MQTT extern.

Per triar punts en crear un accés a l’MQTT extern o a l’MCP cal tenir permís per configurar el servei i gestionar-ne els accessos i les credencials. Només l’administrador pot autoritzar escriptures externes o reactivar un servei que en conservi. El permís per escriure des del visor és independent.

El PostgreSQL extern és només de lectura. S’activa en crear el primer client. Cal tenir permís per gestionar-ne els accessos i les credencials.

Una escriptura pot modificar físicament un dispositiu. Cada accés MQTT extern o MCP pot incloure fins a 256 lectures i 256 escriptures. Cal almenys un punt en total. Els canvis d’identitat o de catàleg poden exigir tornar a autoritzar els punts. En revocar un accés MQTT, PostgreSQL o MCP, el client perdrà el permís per usar-lo. Per revocar un accés MQTT, PostgreSQL o MCP, obre’n el detall, prem **Revoca l’accés** i confirma.

### BACnet/IP

A [**Configuració**](/?screen=settings&section=home), obre [**BACnet/IP**](/?screen=settings&section=bacnet) i la pestanya [**Servei**](/?screen=settings&section=bacnet). Marca **Activa BACnet/IP**, selecciona les interfícies LAN amb IPv4 i introdueix **Nom del dispositiu**, una **Instància del dispositiu** única i el **Port UDP**.

<!-- screen:manual-bacnet | Configuració del dispositiu BACnet/IP i les interfícies | Servei · Desactivat · Instància del dispositiu · 1001 · Port UDP · 47808 -->

Amb el servei habilitat, si selecciones alguna escriptura i marques **Limita les escriptures a les adreces IP autoritzades**, indica almenys una adreça IPv4 d’un client autoritzat a **Adreces IPv4 autoritzades per escriure**. La llista admet fins a 16 adreces IPv4 vàlides, separades per comes. Per a només lectura no cal aquesta llista. Sense la restricció, qualsevol equip amb accés a BACnet/IP pot escriure als punts habilitats.

Si tens canvis sense desar, selecciona **Punts** a la mateixa pantalla per conservar-los. A la pestanya **Punts**, per a cada punt triat, marca **Publica** a les lectures o **Permet** a les escriptures. Prem **Desa els canvis**. Comprova l’estat del servei i descobreix els objectes des del client BACnet.

Per retirar permisos, desmarca els punts de lectura o escriptura que ja no s’hagin de publicar i desa. També pots desactivar el servei. Comprova des del client que l’accés retirat ja no funciona.

### MQTT extern

Si uses un Servidor existent, confirma amb l’administrador del Servidor que MQTT extern està preparat i que TCP 8885 està permès.

1. A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**MQTT extern**](/?screen=settings&section=external-mqtt). Si està preparat i encara no està actiu, prem **Activa l’MQTT extern**. Després prem **Crea un accés**.
2. Introdueix **Nom de l’accés** i tria per node i dispositiu les **Lectures** i **Escriptures** necessàries. **Selecciona-les totes** afecta la seva llista. Amb filtre, marcar o desmarcar **Selecciona els resultats** canvia les coincidències i conserva la selecció de fora del filtre. Abans de crear l’accés, comprova l’identificador proposat. Per a **SCADA** pot ser `scada` o, si ja està ocupat, `scada_2`.
3. Prem **Crea un accés**. Desa la contrasenya que només es mostra una vegada i després prem **He desat la contrasenya**. Si la perds, revoca l’accés i crea’n un altre.

<!-- screen:manual-external-mqtt | Connexió MQTT i accessos externs autoritzats | En servei · Servidor MQTT amb TLS · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Crea un accés -->

A **Accessos autoritzats**, obre **SCADA** per consultar les dades de connexió i copiar els temes. Pots tornar a la fitxa quan calgui. La contrasenya només es mostra en crear l’accés.

A **Dades de connexió**, copia el nom del Servidor, el port TCP `8885`, l’usuari i l’ID de client. Baixa el certificat de l’autoritat de confiança. Configura el client amb MQTT 5 i TLS, valida el certificat del Servidor amb aquesta autoritat i introdueix la contrasenya desada. A l’exemple, tant l’usuari com l’ID de client són `scada`.

A **Rebre mesures**, desplega el node i copia el tema de la variable. Per al node **Invernadero**, subscriu-te a un dels filtres següents. Els comodins només inclouen les lectures autoritzades.

| Subscripció | Filtre o tema |
| --- | --- |
| Totes les lectures | `scada/data/#` |
| Només Invernadero | `scada/data/invernadero/#` |
| Temperatura de tots els nodes | `scada/data/+/temp` |
| Temperatura d’Invernadero | `scada/data/invernadero/temp` |
| Humitat d’Invernadero | `scada/data/invernadero/hum` |
| Pressió d’Invernadero | `scada/data/invernadero/pres` |

Comprova que arribi una mostra nova. Si `quality` no és `good`, `value` és `null`. Si no reps mostres, revisa la connexió TLS, els permisos i el tema.

Els temes s’assignen en crear l’accés. **Depósito Norte** esdevé `deposito-norte`. Un node sense nom pot aparèixer com a `nodo4` i un altre Invernadero, com a `invernadero-5`. El darrer segment identifica la lectura, com ara `temp1` o `temp2`.

Si dos dispositius del node comparteixen l’ID d’escriptura `valvula`, els temes d’enviament i de resultat distingeixen `valvula-d1` de `valvula-d2`. Copia tots dos temes de la mateixa acció.

Si canvies el nom o la llengua, es conserven els temes. Si substitueixes l’equip o canvies el catàleg, torna a autoritzar els punts afectats.

**Enviar ordres** només apareix si hi ha escriptures autoritzades. Per a la bomba, subscriu-te primer a `scada/result/invernadero/bomba` o a `scada/result/#` per rebre tots els resultats.

> Comprova que sigui segur accionar la sortida.

Usa QoS 1 sense retenció i JSON UTF-8 amb `request_id`, `expires_at` en segons Unix UTC i `value`. El venciment ha de ser futur i com a màxim 300 s després de rebre la sol·licitud.

Aquest exemple correspon a una sortida booleana. Canvia el venciment i l’identificador de la sol·licitud abans de l’enviament.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Després publica a `scada/set/invernadero/bomba`.

Cerca el mateix `request_id` al resultat i comprova `state`. Per exemple, si el resultat conté `"request_id":"riego_27"` i `"state":"confirmed"`, el dispositiu ha confirmat l’escriptura al bus. Amb `queued`, l’ordre encara és a la cua. Només `verified` indica que una lectura vinculada ha comprovat el valor.

La confirmació de recepció del broker no acredita l’execució. Consulta el missatge de resultat per saber si el dispositiu ha confirmat o verificat l’acció. Reutilitza `request_id` només per a una sol·licitud idèntica. Si el resultat és incert, comprova l’estat físic abans de repetir. Prova només els permisos concedits.

**Accessos anteriors.** Si la fitxa mostra el prefix `modulinkr/v1/`, conserva les credencials i els missatges actuals. Cada accés té un únic format. Per llegir, subscriu-te a `modulinkr/v1/{client_id}/measurements/{point_key}`. Per escriure, fes servir la clau d’escriptura i subscriu-te a `modulinkr/v1/{client_id}/results/{point_key}` abans de publicar a `modulinkr/v1/{client_id}/commands/{point_key}`.

Substitueix `{client_id}` i `{point_key}` per l’ID de client i la clau del punt que figuren a la fitxa. Les claus de lectura i d’escriptura són diferents.

Desactivar el servei conserva els permisos. Revocar l’accés impedeix noves sol·licituds amb aquelles credencials. Una ordre ja lliurada al Gateway pot acabar.

### PostgreSQL de només lectura

**Consultar les darreres mesures amb el DBeaver**

Fes servir l’ordinador des d’on consultaràs les dades amb el DBeaver. A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**Accés extern a la base de dades**](/?screen=settings&section=external-database).

> Conserva la clau privada en aquest ordinador. No l’enganxis al visor ni l’enviïs a ningú. El fitxer `.pem` es desa sense contrasenya. Restringeix-ne l’accés al teu compte.

1. Prem **Crea un accés** i escriu **DBeaver** a **Nom de l’eina**.
2. Prem **Desa la clau**. El navegador genera el parell de claus. Comprova que s’hagi baixat el fitxer `.pem` i marca **He desat la clau privada**. Només s’envia la clau pública a ModuLinkr. Si ja tens un parell de claus, tria **Utilitza una clau existent** i enganxa la clau pública a **Clau pública SSH**. Fes servir una clau pública en format OpenSSH, Ed25519 o RSA de 3072 a 8192 bits.
3. Prem **Crea un accés**. Desa la contrasenya del PostgreSQL, que només es mostra una vegada. Si la perds, revoca l’accés i crea’n un altre.

Si tornes a obrir la fitxa de DBeaver, fes servir la contrasenya que has desat en crear l’accés.

<!-- screen:manual-external-database | Accés de només lectura a PostgreSQL i dades del túnel SSH | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Configurar la connexió al DBeaver**

1. Crea una connexió de tipus **PostgreSQL** i tria la connexió per nom de servidor. Escriu exactament `127.0.0.1` al camp del servidor i `5432` al del port. Copia la base de dades, l’usuari i la contrasenya del bloc **PostgreSQL**.
2. Prem **+** i tria **SSH**. Copia del bloc **SSH** el servidor, el port i l’usuari. Tria l’autenticació amb clau pública i selecciona el fitxer de clau privada que has desat a l’ordinador.

> Abans d’acceptar la primera connexió, compara l’empremta SHA-256 que mostra el DBeaver amb la del servidor SSH que indica ModuLinkr. Si no coincideixen, cancel·la la connexió i consulta l’administrador del Servidor.

3. Prova la connexió amb **Test Connection**. Si la prova va bé, desa la connexió. Si falla, revisa l’usuari de cada bloc i comprova que la clau privada correspongui a la pública de l’accés.
4. A ModuLinkr, copia la consulta de **Últims mesuraments**. Obre un editor SQL d’aquesta connexió, enganxa-hi la consulta i executa-la. Revisa les dates i els valors. Si no obtens cap fila, comprova que el Servidor hagi rebut mesures. Quan hagis desat la contrasenya, prem **He desat la contrasenya**.

L’accés és de només lectura a les quatre vistes `measurements`, `catalog`, `events` i `alarms`. L’SSH xifra la connexió i el PostgreSQL fa servir SCRAM dins del túnel. Mantén el port 5432 tancat a Internet. Per retirar el permís, obre l’accés del DBeaver, prem **Revoca l’accés** i confirma l’operació. Es tancaran les sessions SQL d’aquest accés.

### MCP per a assistents externs

**Consultar la temperatura des d’un assistent**

A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**MCP**](/?screen=settings&section=external-mcp). Si està preparat i encara no està actiu, prem **Activa MCP**. L’estat **Activat** indica que el servei està actiu. Per consultar una lectura, connecta l’assistent i autoritza’l a accedir-hi.

Si no tens permís per autoritzar la connexió, demana a un administrador que la configuri per al teu compte.

<!-- screen:manual-external-mcp | Estat del servei MCP i accessos autoritzats | Activat · Autenticació · OAuth 2.1 · Afegeix una aplicació -->

1. Copia el valor de **URL del servidor MCP** i enganxa’l a la configuració de servidors MCP de l’assistent. Aquest procediment requereix que l’assistent admeti servidors MCP remots i l’inici de sessió amb OAuth.
2. Inicia la connexió des de l’assistent. Quan s’obri ModuLinkr, inicia la sessió amb el compte que vulguis fer servir. Comprova el nom de l’aplicació i l’adreça de retorn. Si no reconeixes la destinació, cancel·la la sol·licitud.
3. A **Lectures**, cerca **Sensor Ambiental** i marca només **Temperatura**. Deixa desmarcades les consultes de l’històric i les escriptures. Revisa el compte i els permisos abans de prémer **Autoritza**.
4. Torna a l’assistent i pregunta «Quina és la darrera temperatura de Sensor Ambiental i quan s’ha mesurat?». Compara el valor, la unitat i l’hora amb la darrera lectura del node a ModuLinkr.

A **Accessos autoritzats**, obre l’aplicació. Comprova el compte, els punts autoritzats i la darrera activitat, si hi consta. Per retirar només aquest permís, prem **Revoca l’accés** i confirma l’operació.

**Si falla la connexió o la consulta**

- **L’assistent demana un ID de client.** A MCP, prem **Afegeix una aplicació** i indica el nom de l’assistent. A **URL de retorn**, enganxa l’adreça tal com apareix a l’assistent. Comprova el compte a **Compte d’usuari**. Selecciona la lectura i prem **Autoritza**. Copia l’ID de client i les dades d’OAuth que et demani l’assistent. Torna a connectar-t’hi i inicia la sessió amb aquest compte. El registre de l’aplicació per si sol no dona accés a les dades.
- **No hi apareix l’aplicació.** Esborra el filtre. Si la llista és buida, demana a qui gestiona els accessos MCP que registri l’aplicació. Si la llista no es carrega, comprova la connexió amb el Servidor i torna-ho a provar.
- **No s’obre la pàgina d’autorització.** Comprova l’adreça completa del servei i si l’assistent admet OAuth. Si la sol·licitud ha caducat, inicia’n una altra des de l’assistent.
- **No reps cap temperatura.** Comprova que el compte de la sessió tingui accés a **Temperatura** i que el node tingui una lectura recent. Si ha canviat l’equip o el catàleg, revisa el permís del punt.

**Connectar una automatització**

Prem **Connecta una automatització**, escriu el nom del programa, tria els punts que necessita i prem **Autoritza**. Fes servir credencials de servei pròpies del programa. Copia l’ID de client i desa el secret al gestor de credencials de l’automatització abans de sortir. Només es mostra un cop. No comparteixis cap compte personal.

**Administració i permisos**

Si l’aplicació ja figura a **Utilitza una aplicació registrada**, selecciona-la, dona un nom a l’accés i tria el compte i els punts. Si pots concedir accés en nom d’un altre compte, comprova quin has seleccionat abans d’autoritzar l’accés.

Selecciona **Lectures** i **Escriptures** per separat. **Selecciona-les totes** afecta cada llista. Amb un filtre actiu, **Selecciona els resultats** marca o desmarca les coincidències de la llista i conserva la selecció fora del filtre. Una aplicació de només lectura no ofereix punts d’escriptura. Si l’aplicació necessita consultar l’històric, selecciona almenys una lectura i marca **Permet consultar l’històric i les estadístiques**. En treure l’última lectura, la casella es desmarca i queda deshabilitada.

L’administrador del Servidor ha de preparar el servei, la connexió amb el PostgreSQL i l’accés HTTPS a `/mcp` i `/.well-known/oauth-protected-resource/mcp`. El document de descoberta ha d’identificar el recurs i l’emissor correctes.

Configura OAuth al client. Amb un compte d’usuari, inicia la sessió amb una adreça de retorn registrada i PKCE. Un agent usa el compte de servei amb `client_credentials`. El client obté i presenta el token. Sol·licita l’abast bàsic `modulinkr.mcp.read`. Per escriure també cal una aplicació amb escriptura habilitada, sol·licitar `modulinkr.mcp.write` i autoritzar cada punt d’escriptura.

Per comprovar sense actuar sobre un dispositiu, si hi ha lectura usa `list_points` i `get_latest_reading`. Si l’accés és només d’escriptura, usa `list_write_points`. Desactivar MCP conserva les concessions i bloqueja sol·licituds pendents. Una ordre ja recollida pel Gateway pot acabar.

Cada lectura autoritzada permet consultar l’estat del node amb `get_network_status` i la darrera recepció directa per LoRa amb `get_lora_signal`. Els totals només inclouen nodes amb lectures autoritzades. Comprova l’antiguitat del senyal. Si falta l’RSSI o l’SNR, el valor consta com a desconegut.

- [Administrar usuaris i permisos](#chapter-13)

## 13. Administrar usuaris i permisos

Amb un compte d’administrador, obre [**Usuaris i accés**](/?screen=settings&section=users) a [**Configuració**](/?screen=settings&section=home) i selecciona **Crea un usuari**. Introdueix les dades requerides, el perfil i les excepcions de **Permisos**. Tria **Enllaç per correu** si està disponible o **Contrasenya temporal**. Revisa les dades i prem **Crea un usuari**.

En acabar s’obre la fitxa del compte, encara que el nom d’usuari aparegui en minúscules. Si has triat **Contrasenya temporal**, comprova que aparegui **S’ha creat l’usuari correctament.** Comunica la contrasenya per un canal segur. L’usuari l’haurà de canviar quan iniciï la sessió.

Si has triat **Enllaç per correu**, comprova el resultat de l’enviament. Si apareix «S’ha creat l’usuari. S’ha enviat l’enllaç d’activació», demana a l’usuari que obri l’enllaç, verifiqui l’adreça i creï la contrasenya.

Si apareix «S’ha creat l’usuari. No s’ha pogut enviar l’enllaç d’activació», el compte ja existeix. Comprova l’adreça i la configuració de l’SMTP. A la fitxa del compte, obre **Seguretat** i prem **Torna a enviar l’enllaç d’activació**. Només es torna a enviar el correu.

Si l’alta està pendent de confirmació, prem **Consulta l’estat** per veure el resultat sense tornar a enviar la sol·licitud. Si apareix «No s’ha pogut crear l’usuari», revisa’n el motiu i corregeix les dades abans de tornar-ho a provar.

### Comparar perfils i ajustar permisos

Prem **Compara els perfils**. Al mòbil, prem **Perfils** i desplaça la taula en horitzontal. Desplega cada integració per veure’n els permisos.

Els comptes nous de **Consulta** poden consultar lectures i històrics, exportar dades i veure les alarmes, els diagnòstics i l’estat de cada integració. Els d’**Operació** també poden enviar escriptures, reiniciar nodes i confirmar avisos.

Els comptes existents mantenen els permisos que tenien mitjançant excepcions quan cal. A la fitxa, obre **Permisos** i compara els permisos efectius amb els del perfil. Per a cada acció delegable, tria **Segons el perfil**, **Permet** o **Denega**. No et pots ampliar els permisos.

El cadenat identifica les accions reservades a l’administrador, com ara restaurar còpies, configurar l’SMTP, gestionar comptes, perfils i polítiques de seguretat, restablir el sistema i autoritzar escriptures externes.

### Recuperar o modificar l’accés

Per recuperar l’accés es pot demanar un enllaç des de l’inici de sessió o demanar a l’administrador que restableixi la contrasenya.

Per modificar un compte, selecciona’l, edita les dades o els permisos i prem **Desa els canvis**.

Per desactivar-lo, desa o descarta els canvis pendents i prem **Desactiva el compte**. El compte perdrà l’accés i se’n tancaran les sessions. Revisa l’avís abans de confirmar. Per recuperar l’accés, usa **Activa el compte**. Conserva una via de recuperació administrativa. Si la gestió no està disponible o és de només consulta, comprova permisos i disponibilitat del servei d'identitat. Una llista antiga no confirma l'estat actual.

### Eliminar un compte

> **Important**
>
> L’eliminació és irreversible i afecta tots els Gateways d’aquest Servidor. Es tanquen les sessions i s’eliminen les dades personals i les converses de Lirki. Les mesures i el registre d’activitat es conserven.

Per eliminar un compte calen permisos d’administració. Selecciona’l, desa o descarta els canvis pendents i prem **Elimina l’usuari**. Revisa’n les conseqüències, escriu el nom d’usuari exacte i confirma amb **Elimina l’usuari**. No es poden eliminar el compte propi, el de l’administrador inicial ni el de l’últim administrador actiu. Si un Gateway està desconnectat, l’eliminació de les seves dades personals queda pendent fins que es torni a connectar. Prem **Actualitza l’estat** per comprovar-ho.

<!-- screen:manual-users | Llista d’usuaris i accés de la instal·lació -->

- [Configurar la seguretat i els certificats](#chapter-14)

## 14. Configurar la seguretat i els certificats

A [**Certificats**](/?screen=settings&section=certificates), identifica el certificat del Gateway, Servidor o equip i revisa l’emissor, la vigència i les adreces cobertes. Un certificat compartit pot afectar l’API, MQTT extern i l’inici de sessió. Abans de canviar-lo comprova la clau i la confiança dels clients.

<!-- screen:manual-certificates | Certificats i dates de validesa | Visor del Gateway · Venciment · 20 de des. 2027, 10:30 · Vigent -->

### Renovar un certificat

Per a un certificat existent usa **Renova ara**. Si el visor encara no té certificat i s’ofereix l’opció, usa **Prepara el certificat**. Per a l’autoritat de certificació usa **Prepara el canvi**. Quan s’habilitin, usa **Valida el certificat** i després **Instal·la el certificat**. Comprova les connexions afectades. No acceptis una empremta inesperada sense verificar-ne l’origen. El recorregut d’un supernode pot ser diferent.

- [Configurar el Gateway](#chapter-4)

## 15. Personalitzar ModuLinkr

Amb permís de configuració, obre [**Configuració**](/?screen=settings&section=home), [**Aparença**](/?screen=settings&section=appearance) i **Idioma**. En triar l’idioma es desa per al Gateway i la seva pantalla i es recarrega el visor. A [**Aparença**](/?screen=settings&section=appearance) també pots canviar el mode de color. A [**El meu compte**](/?screen=settings&section=account) consulta les dades personals i la seguretat.

<!-- screen:manual-appearance | Previsualització del tema i dels colors | Mode de color · Idioma · Català · Paleta · Tipus de lletra -->

### Revisar el fus horari

A [**Zona horària**](/?screen=settings&section=timezone) revisa la zona i usa **Desa la zona horària** si la canvies. Afecta les noves actualitzacions programades de nodes. A [**Quant al ModuLinkr**](/?screen=settings&section=about) consulta la versió, la llicència i els avisos de tercers.

- [Consultar dades històriques](#chapter-10)

## 16. Actualitzar el sistema i els dispositius

> **Important**
>
> El visor de la versió 1.0.0 no pot instal·lar directament la 1.1.0. No facis servir l’instal·lador d’altes noves per actualitzar un Gateway en ús.

**Actualitzar des de la versió 1.1.0**

La versió 1.2.0 canvia l’actualitzador de l’amfitrió. Abans de continuar al visor, demana a l’administrador de cada equip que segueixi el procediment de l’apartat «Renovar el actualizador del anfitrión» de `shared/protocol/software-updates.md`.

> Abans d’extreure `update-tools.tar.gz` de la versió 1.2.0, verifica la signatura de `SHA256SUMS` amb una clau pública de confiança obtinguda per un canal independent. Compara la suma de verificació del paquet amb la del fitxer signat. Si alguna comprovació falla, atura l’actualització.

1. Renova primer l’actualitzador del Servidor. L’operació és `refresh native server` en una instal·lació nativa o `refresh compose server` amb Docker Compose.
2. Des del visor, instal·la el paquet del Servidor. Comprova que el Servidor rep lectures abans de continuar.
3. Només aleshores renova l’actualitzador del Gateway amb `refresh native gateway` o `refresh compose gateway`, segons el tipus d’instal·lació. La imatge de Raspberry Pi fa servir el mode natiu.
4. Des del visor, instal·la el paquet del Gateway. Comprova la versió instal·lada i la comunicació entre el Gateway i el Servidor.

Les instal·lacions noves ja inclouen l’actualitzador necessari.

A la fitxa del compte pots comprovar si conserves el permís per instal·lar actualitzacions del Gateway immediatament. Per programar-les o actualitzar el Servidor cal tenir el permís d’actualització corresponent.

A [**Configuració**](/?screen=settings&section=home), obre **Operació** i [**Actualitzacions**](/?screen=settings&section=updates). Revisa primer les operacions en curs i les programades. Compara les versions instal·lades i disponibles del Servidor, el Gateway, la ràdio LoRa i els nodes.

Prem **Cerca actualitzacions** o activa **Cerca actualitzacions cada dia**. Comprova el component, la versió, els requisits i les notes de la versió. Fes una còpia de seguretat i planifica la interrupció del servei. Amb **Descarrega** es prepara el paquet i se’n verifica la integritat. Per actualitzar el Gateway o el Servidor, prem **Instal·la** i confirma la instal·lació a part. El Gateway pot reiniciar visor i comunicacions. El Servidor pot aturar temporalment els serveis.

Abans de baixar el paquet i abans d’aturar els serveis, el Gateway comprova l’espai de cada volum. Té en compte els fitxers temporals, la recuperació i la reserva per a les lectures. Amb Docker Compose també hi compta la imatge nova. Si falta espai, allibera la quantitat indicada al volum afectat sense esborrar lectures pendents i torna-ho a provar.

El Gateway comprova la signatura, les mides de la baixada i del contingut extret i l’empremta SHA-256. Si la verificació falla, atura la instal·lació i comprova l’origen i la versió del paquet.

> **No s’ha pogut verificar el firmware dels nodes.** El fitxer pot estar malmès o signat amb una clau diferent. S’ha blocat la instal·lació per seguretat.

<!-- screen:manual-updates | Estat d’actualització dels components | Gateway · Instal·lada · 1.2.0 · Disponible · 1.2.0 -->

A la fila **Nodes**, prem **Mostra els nodes** per obrir **Actualitza els nodes**. Al mòbil, toca la fletxa de la fila. Si pots instal·lar microprogramari però no tens permís de lectura de la xarxa, fes servir la pestanya **Per USB**.

### Actualitzar nodes per USB

> **Important**
>
> Si la base té una font d’alimentació externa, desconnecta-la abans de connectar l’USB.

L’USB alimenta l’Atom i la base. Les sondes poden tenir alimentació pròpia. A [**Per USB**](/?screen=settings&section=updates&tab=usb), connecta l’Atom a l’ordinador amb un cable USB de dades. Prem **Selecciona el node per USB** i autoritza l’accés al port. Per triar un altre equip, prem **Canvia de node**. Si el navegador no admet Web Serial, fes servir Chrome o Edge en un ordinador. També pots actualitzar per xarxa si tens permís per fer-ho.

> **Important**
>
> Mantén el cable USB connectat i aquesta pestanya oberta fins que acabi l’actualització.

Comprova la identitat del node i les versions. Si la base és incompatible, com ara l’ASR6501, atura’t i revisa’n la referència. En una ràdio RAK compatible, prem **Actualitza RAK** només si cal i l’opció està habilitada. Quan s’admeti la ràdio i hi hagi una versió de node diferent, prem **Inicia l’actualització** i comprova el resultat.

### Actualitzar per xarxa

> **Important**
>
> Abans de programar una actualització per xarxa, revisa’n els efectes. La reserva afecta tota la xarxa LoRa, inclosos els nodes que no s’actualitzen. Durant la reserva es pausaran les lectures. L’historial quedarà sense dades d’aquest període. Es conservaran les mostres pendents.

A [**Per xarxa**](/?screen=settings&section=updates&tab=mesh), selecciona els nodes. El Gateway tria la via d’enviament, per LoRa directe, a través d’un repetidor o per NB-IoT. Si falta la imatge, comprova l’estat del paquet al resum.

Si no reserves la ràdio, els nodes continuen prenent lectures i es manté el límit de transmissió habitual. Marca **Reserva la ràdio per al firmware durant la franja programada** per interrompre les lectures durant l’actualització. La reserva per si sola manté el límit.

Només pots activar **Permet l’enviament sense el límit habitual del cicle de treball** en un banc de proves aïllat i habilitat expressament. Reserva primer la ràdio. L’enviament s’accelera dins la franja programada quan tots els equips que poden emetre han confirmat la reserva. Si es perd cap confirmació, es torna al ritme habitual.

En treure la reserva, l’opció d’enviament ràpid es desmarca i queda inhabilitada. La instal·lació automàtica es tria a part. Si poses en pausa, cancel·les o acabes l’actualització, o si s’acaba la franja programada, s’allibera la ràdio i es reprenen les lectures.

Prem **Defineix l’horari**, tria la franja horària i prem **Revisa l’actualització**. Comprova la reserva abans de prémer **Programa**. Si ho vols decidir més endavant, prem **Desa l’esborrany**.

Obre **Mostra el progrés**. Només es compten com a actualitzats els nodes que han confirmat l’arrencada. L’estat **S’està esperant la connexió** indica que encara no hi ha cap via de comunicació. Si hi veus **Sense confirmar**, prem **Comprova la versió** per consultar l’última versió que consta al Gateway abans de tornar a enviar el microprogramari.

### Ràdio USB del Gateway

La ràdio LoRa del Gateway és diferent de la ràdio RAK del node. L’actualització interromp la xarxa LoRa. Deixa la ràdio connectada per USB al Gateway. A la fila **Ràdio LoRa**, prem [**Mostra els detalls**](/?screen=settings&section=updates&tab=radio). Comprova les versions i prem **Actualitza la ràdio**. Si la ràdio no respon, fes servir **Recupera per programari** per reinstal·lar el microprogramari. A **Xarxa ModuLinkr**, obre [**Ràdio LoRa del Gateway**](/?screen=settings&section=radio) per comprovar el port USB i la connexió. Si el resultat és incert, identifica l’equip i la versió abans de tornar-ho a provar.

<!-- screen:manual-radio | Versió instal·lada a la ràdio LoRa del Gateway | Firmware de la ràdio · Instal·lat · 1.0.0 -->

### Consultar l’historial

Prem **Totes les actualitzacions** per tornar al resum. A **Historial**, prem **Mostra-ho tot** i obre [**Historial d’actualitzacions · Per xarxa**](/?screen=settings&section=updates&tab=history). A **Arxivades** també hi trobaràs les campanyes arxivades.

El catàleg conserva l’últim resultat de cada component i la programació vigent. Els intents recents per USB provenen del registre del Gateway. El servei de la ràdio desa a la memòria fins a vuit operacions. Si es reinicia, es pot perdre aquest historial.

- [Consultar el diagnòstic i les operacions](#chapter-18)

## 17. Crear i restaurar còpies de seguretat

Tria l’equip que vols protegir. Per recuperar un Servidor, comprova primer si pots iniciar sessió. Per restaurar el Gateway, obre l’assistent de posada en marxa.

[Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

### Crear i programar còpies

A [**Configuració**](/?screen=settings&section=home), obre [**Còpies i recuperació**](/?screen=settings&section=backups) i la pestanya [**Còpies**](/?screen=settings&section=backups). Tria el Gateway o el Servidor. Si se sol·licita autorització SSH per al Servidor, comprova l’accés. Per incloure els canvis de nodes pendents de sincronització, marca **Xifra la còpia de seguretat** a la còpia del Gateway abans de crear-la. Si la xifres, introdueix i confirma la contrasenya i desa-la a part. Prem **Crea una còpia de seguretat**.

En crear una còpia manual del Servidor, la pantalla mostra **Empremta de recuperació de la còpia**. Copia en aquell moment els 64 caràcters hexadecimals i conserva’ls a part juntament amb la identificació del Servidor i la data. La llista de còpies desades no mostra l’empremta. És l’empremta SHA-256 de la clau pública de signatura del Servidor, no el hash del fitxer ni una empremta SSH o TLS.

Abans de programar còpies del Servidor, es recomana crear-ne una de manual i desar així l’empremta. Serveix per a les còpies automàtiques quan s’usa la mateixa clau de signatura. Si canvia la clau, verifica el canvi amb la persona responsable per un mitjà independent, crea una nova còpia manual per registrar la nova empremta i conserva també l’anterior per identificar les còpies antigues.

Amb el permís per crear còpies pots baixar les que hagis creat durant la sessió actual. L’administrador pot consultar totes les còpies desades. Només l’administrador les pot restaurar.

A **Còpies desades**, comprova l’equip i la data i prem **Descarrega**.

Per a còpies automàtiques, configura [**Emmagatzematge de xarxa**](/?screen=settings&section=backups&tab=schedule) per a cada equip i desa les dades. A [**Programació**](/?screen=settings&section=backups&tab=schedule), selecciona l’equip i marca **Activa les còpies automàtiques**. Tria la freqüència, l’hora, la zona horària i el nombre de còpies que es conservaran. Per incloure els canvis pendents de nodes a la còpia automàtica del Gateway, marca **Xifra les còpies de seguretat** a la programació, introdueix i confirma la contrasenya si se sol·licita i desa-la a part. Prem **Desa els canvis**. Comprova **Última còpia creada** i **Última còpia enviada a la destinació**, i verifica que pots accedir a les còpies.

<!-- screen:manual-schedule | Programació de les còpies de seguretat | Inactiva · Emmagatzematge de xarxa · Sense destinació · Horari -->

<!-- screen:manual-backup | Pàgina de còpies i recuperació a la configuració -->

### Comprovar la còpia d’un node

> **Important**
>
> L’USB alimenta l’Atom i la base. Desconnecta la font d’alimentació externa de la base abans de connectar l’USB i mantén-la desconnectada mentre el facis servir.

Connecta l’Atom per USB a l’ordinador on fas servir el navegador. A [**Configuració**](/?screen=settings&section=home), [**Nodes**](/?screen=settings&section=nodes) i [**Edita el node**](/?screen=settings&section=nodes&tab=edit), selecciona **Per USB** i prem **Llegeix la configuració**. La lectura per xarxa omet credencials. Si hi ha diferències o falta la còpia, comprova la identitat del node i quina versió vols conservar. Quan apareguin les opcions, **Desa la configuració del node** envia la configuració actual del node al Servidor i pot quedar pendent de sincronització. **Aplica la còpia del Servidor** sobreescriu per USB la configuració del node amb la còpia completa del Servidor. Mantén l’USB connectat fins a comprovar el resultat i la sincronització.

### Restaurar el Servidor des d’una sessió

A [**Còpies i recuperació**](/?screen=settings&section=backups), obre [**Restaura el servidor**](/?screen=settings&section=backups&tab=restore). Aquesta operació substitueix les dades del Servidor, no les del Gateway. En restaurar es desactiva MCP i se n’eliminen els accessos. Revisa les integracions i torna a autoritzar només les necessàries després de la recuperació.

<!-- screen:manual-restore-server | Restauració del Servidor des d’una sessió oberta | Origen de la còpia · Fitxer · Emmagatzematge de xarxa · Comprova la còpia -->

### Recuperar el Servidor des de la pantalla d’inici de sessió

Abans de necessitar la recuperació, inicia la sessió amb un compte administrador i obre **Còpies i recuperació** i **Restaura el servidor**. Prem **Genera el codi** i desa’l fora del Gateway: només es mostra una vegada. Si ja hi ha un codi, **Substitueix el codi** demana confirmació, invalida l’anterior i tanca qualsevol sessió de recuperació oberta. Si no es confirma la generació, comprova l’estat abans de tornar-ho a provar.

Si el proveïdor d’identitat no respon i a la pantalla d’inici de sessió s’ofereix [**Recupera el servidor**](/recover-server), obre aquesta opció. Si no apareix l’opció o no tens el codi de recuperació, consulta la persona responsable de la instal·lació per recuperar l’accés. Aquest recorregut no es pot desbloquejar amb el codi inicial, codis personals de segon factor ni l’empremta de la còpia. Si disposes del codi, introdueix-lo a **Codi de recuperació del Gateway**, prem **Continua**.

<!-- screen:manual-recovery | Camp del codi de recuperació del Gateway per restaurar el Servidor -->

### Comprovar la còpia i restaurar el Servidor

> **Important**
>
> Abans de restaurar o recuperar la connexió dels equips, identifica la ràdio LoRa i la base de cada node. Comprova que les ràdios i les antenes admeten la banda de la còpia. Si no les pots identificar o la banda no coincideix, atura la recuperació.

> **Important**
>
> La restauració substitueix les dades del Servidor, desactiva MCP i n’elimina els accessos. Abans de confirmar, comprova la destinació i conserva una còpia de les dades que necessitis.

1. Tria **Fitxer** o **Emmagatzematge de xarxa** com a origen. Si tries **Fitxer**, prem **Tria el fitxer** i selecciona la còpia. Per a una còpia de xarxa, tria’n una de la llista si la destinació està desada. Si no ho està, introdueix-ne les dades, prem **Cerca còpies** i tria la còpia.
2. Prem **Comprova la còpia**. Si està xifrada, introdueix la contrasenya i torna a prémer **Comprova la còpia**. Al resum comprova l’equip i la data i que la versió mostrada coincideixi amb la del Servidor. Si cal, usa un instal·lador de la mateixa versió.
3. Comprova que l’empremta desada correspon a la clau de signatura que es va usar per a aquella còpia. Si no tens una referència fiable, no confirmis la restauració. Introdueix-ne els 64 caràcters hexadecimals a **Empremta de recuperació de la còpia**.
4. Tria el tipus d’instal·lació original a **Tipus d’instal·lació del servidor**. Indica la destinació a **Nom de l’amfitrió o adreça IP per a SSH** i verifica l’accés SSH segons l’apartat [Comprovar l'accés SSH](../setup/ca.md#chapter-7) de posada en marxa.
5. A **Nom de l’amfitrió o adreça IP del servidor**, usa l’adreça que tenia el Servidor en crear la còpia.
6. Prem **Revisa la restauració**. Revisa la destinació i l’abast i només llavors confirma **Restaura el servidor**.
7. Si apareix la recuperació d’equips, segueix les indicacions i espera el resultat final. Les connexions poden quedar suspeses fins que acabi aquesta fase.

Després de restaurar el Servidor, revisa serveis, equips i integracions. Les autoritzacions de MQTT extern i PostgreSQL s’exclouen de la còpia exportada del Servidor i s’han de tornar a crear. Per a MQTT comprova el certificat i la CA del broker. Per a PostgreSQL compara l’empremta SSH de l’amfitrió del túnel. Per restaurar el Gateway segueix l’apartat [Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2) de posada en marxa.

- [Consultar el diagnòstic i les operacions](#chapter-18)

## 18. Consultar el diagnòstic i les operacions

Per executar diagnòstics avançats necessites permís per consultar els diagnòstics i per executar les comprovacions avançades.

Si [**Resum de xarxa**](/?screen=overview) assenyala una incidència, prem **Mostra els detalls** a la targeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server). A **Estat del sistema** localitza el servei afectat. Per a un node consulta l’apartat [Consultar lectures i fer escriptures](#chapter-9). El recompte distingeix errors i estats desconeguts, omet els serveis opcionals desactivats i compta els principals desactivats.

A [**Configuració**](/?screen=settings&section=home), obre [**Registres**](/?screen=settings&section=logs). A [**Esdeveniments de xarxa**](/?screen=settings&section=logs), busca per l’hora a la cronologia i contrasta l’equip, l’operació i el resultat. Si la data queda fora del que es veu, prem **Mostra les entrades anteriors**.

Obre [**Diagnòstic del Gateway**](/?screen=settings&section=logs&tab=diagnostic). En pantalles petites, la pestanya es diu **Diagnòstic**. En obrir-la es carreguen els registres actuals. La casella **Desplaçament automàtic**, a sota de la llista, està desmarcada. Així pots llegir sense que es mogui la llista.

Escriu el nom del servei o una part del missatge a **Cerca en el diagnòstic**. Cada cop que canvies la cerca s’actualitzen les coincidències. Compara la data, l’origen i el missatge.

Marca **Desplaçament automàtic** per seguir el registre. Les entrades noves apareixen al capdamunt de la llista. Desmarca la casella per conservar les línies i el punt de lectura. El Gateway continua registrant l’activitat.

Si tens permís per exportar dades, prem **Descarrega els registres mostrats** per desar les línies de la llista actual.

Per veure els esdeveniments del Gateway en directe, obre [Diagnòstic](/?screen=settings&section=diagnostic), selecciona el Gateway i inicia el seguiment. Filtra per component o nivell i atura el seguiment quan acabis.

<!-- screen:manual-diagnostic | Filtres del seguiment en temps real del Gateway | Gateway · Node USB · Modbus · Seguiment aturat · Inicia el seguiment -->

### Diagnosticar un node per USB

> **Important**
>
> L’USB alimenta l’Atom i la base. Desconnecta la font d’alimentació externa de la base abans de connectar l’USB i mantén-la desconnectada mentre el facis servir.

Per seguir un node en temps real, connecta l’Atom per USB a l’ordinador on fas servir el navegador. A [**Configuració**](/?screen=settings&section=home), obre [**Diagnòstic**](/?screen=settings&section=diagnostic), selecciona [**Node USB**](/?screen=settings&section=diagnostic&tab=usb), prem **Afegeix un node per USB** i autoritza el port. Si una altra aplicació ocupa el port, tanca-la. En acabar usa **Atura el seguiment**.

A [**Configuració**](/?screen=settings&section=home), obre [**Quarantena**](/?screen=settings&section=quarantine) i consulta les mostres retingudes, la data de captura i el motiu. Una mostra retinguda no és una mostra incorporada a l’històric. Comprova’n l’estat abans de donar-la per conservada.

- [Resoldre problemes](#chapter-19)

## 19. Resoldre problemes

Identifica el símptoma i anota l’hora i l’equip afectat. Si el problema continua, consulta el diagnòstic de l’equip i l’estat de l’última operació.

### No s’obre el Gateway

Comprova alimentació, xarxa, adreça HTTPS i certificat. Torna a obrir l’adreça verificada.

### Falta l’històric

Revisa la connexió amb el Servidor i l’[**API de l’historial**](/?screen=settings&section=database). Torna a consultar l’interval.

### No apareix un node

Comprova alimentació, ràdio, identitat i última comunicació. Torna a consultar el resum.

### Falla una lectura Modbus

Verifica l’alimentació del dispositiu, el parell A/B, el comú de senyal, les terminacions, l’adreça i els paràmetres sèrie. Contrasta funció i registre amb el manual abans de tornar a consultar.

### El navegador no detecta l’Atom per USB

Usa Chrome o Edge en un ordinador, comprova el cable de dades i allibera el port abans de tornar-lo a seleccionar.

### Escriptura sense confirmar

Inspecciona el dispositiu i comprova l’estat físic abans de repetir l’ordre.

### No arriba una alerta

Revisa SMTP, el destinatari verificat i l’estat d’enviament. Envia un missatge de prova si escau.

- [Consultar el diagnòstic i les operacions](#chapter-18)

## 20. Consultar la referència i el glossari

- **Servidor.** Equip o desplegament que desa l’històric, gestiona la identitat i allotja els serveis centrals i les integracions habilitades.
- **Gateway.** Equip que connecta la xarxa LoRa amb el visor i el Servidor.
- **Node.** Equip de camp que llegeix dispositius Modbus i comunica les dades.
- **Supernode.** Node amb NB-IoT que també pot reenviar dades rebudes.
- **Dispositiu Modbus.** Equip de camp que respon a lectures o escriptures al bus.
- **Bus RS-485.** Enllaç compartit dels dispositius. El parell A/B transmet les dades i el comú proporciona la referència de senyal.
- **Terminació.** Adaptació als extrems del bus per reduir les reflexions del senyal.
- **Adreça Modbus.** Número del dispositiu al bus. Pertany a un àmbit diferent del número de node, encara que poden tenir el mateix valor.
- **Registre.** Dada adreçable definida pel fabricant.
- **Catàleg.** Definició vigent de dispositius, lectures i escriptures.
- **Lectura.** Consulta d'una dada.
- **Escriptura.** Ordre que pot modificar l'equip.
- **Captura.** Instant en què el node pren la mostra. El Servidor també registra quan la rep.
- **Qualitat.** Estat associat a la mostra que indica si la lectura és vàlida, té un error o no se n’ha pogut determinar l’estat.
- **Últim valor vàlid.** Lectura vàlida més recent, que pot ser anterior a l'últim intent.
- **Històric.** Mostres conservades al Servidor.
- **Certificat.** Identifica un servei o equip.
- **Autoritat de certificació.** Signa certificats. El client comprova la signatura i si confia en l’autoritat.
- **Empremta.** Valor calculat a partir d’una clau, un certificat o un fitxer. Es compara amb una referència obtinguda per un canal independent. Per restaurar el Servidor s’usa l’empremta SHA-256 de la seva clau pública de signatura. El hash del fitxer no serveix per a aquest pas.

La consola admet adreces Modbus d'1 a 247 i trames RAW de fins a 256 bytes amb el CRC inclòs. MQTT extern i MCP permeten fins a 256 punts per llista i accés. Els límits concrets apareixen en configurar l'operació. Les unitats i escales depenen del dispositiu i el catàleg.

- [Afegir dispositius Modbus](#chapter-8)

## 21. Lirki · Consultar dades o demanar un canvi

Obre **Lirki** per consultar el manual o les dades a què tens accés.

Lirki aplica els mateixos permisos que el visor a cada consulta i acció.

> **Important**
>
> ModuLinkr envia la teva consulta i el context pertinent al proveïdor configurat. Aquest context pot incloure el nom de la pantalla i del camp, noms del catàleg i fragments del manual. L’ús de l’API pot generar costos.

### Configurar el proveïdor d’IA

Si tens permís per configurar la IA, obre [**Assistent d’IA**](/?screen=settings&section=ai), tria **Proveïdor**, indica el **Model d’IA** i introdueix la **Clau API**. Si tries **Un altre (compatible amb OpenAI)**, indica també l’**URL del proveïdor**. Prem **Comprova i desa**.

Sense aquest permís, la pantalla és de només lectura. Usa els camps corresponents per a les claus i les contrasenyes. No les escriguis mai al xat.

### Consultar dades o demanar un canvi

Si preguntes com es fa un canvi, Lirki t’explica els passos. Si li demanes que el faci, completa les dades que falten i revisa la destinació i l’efecte del canvi abans de confirmar-lo al xat. Revisa cada suggeriment i decideix si el vols acceptar. Per canviar l’adreça IP o la xarxa Wi‑Fi, obre [**Configuració**](/?screen=settings&section=home). Aquests canvis poden interrompre la connexió amb el Gateway.

<!-- screen:manual-lirki | Lirki amb consultes suggerides i avís del proveïdor -->

A Vega Clara, pregunta per l’última temperatura del Sector A. Compara el valor i l’hora amb el detall del node. Si falta la mostra, comprova quan es va rebre l’última lectura vàlida.

- [Consultar lectures i fer escriptures](#chapter-9)
- [Afegir dispositius Modbus](#chapter-8)
- [Configurar alarmes i notificacions](#chapter-11)
