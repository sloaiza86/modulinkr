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

Una comunicació recent no demostra que totes les lectures siguin vàlides. Revisa’n l’estat al detall del node segons l’apartat [Consultar lectures i fer escriptures](#chapter-9) i la data de captura a [**Dades històriques**](/?screen=visualization), [Consultar dades històriques](#chapter-10). Si encara no hi ha nodes, afegeix-ne un segons l’apartat [Afegir i configurar nodes](#chapter-6).

### Localitzar un node

Per localitzar Sector A, escriu-ne el nom a **Cerca un node**. Comprova l’interval de nodes mostrat i usa la paginació si n’hi ha més. Per comparar l’evolució, tria el període del gràfic de la targeta. Si falten nodes, esborra la cerca i selecciona **Tipus d’escriptura** per treure el filtre d’escriptura. Per obrir el detall de Sector A, prem la fletxa de la seva targeta.

- [Consultar la topologia i el mapa](#chapter-3)
- [Consultar el diagnòstic i les operacions](#chapter-18)

## 3. Consultar la topologia i el mapa

Obre [**Topologia**](/?screen=topology) per veure els equips i les rutes de lliurament observades. En seleccionar un equip, el gràfic s’hi centra. L’activitat es consulta al detall del node, segons l’apartat [Consultar lectures i fer escriptures](#chapter-9).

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

Al [**Resum de xarxa**](/?screen=overview), prem **Mostra els detalls** a la targeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server) per obrir **Estat del sistema**. A [**Configuració**](/?screen=settings&section=home), [**Servidor**](/?screen=settings&section=server), [**MQTT intern**](/?screen=settings&section=mqtt) i [**API de l’historial**](/?screen=settings&section=database) són apartats propis on pots comprovar les connexions. Una lectura visible localment no demostra que ja s’hagi conservat a l’històric.

<!-- screen:manual-system | Ús de recursos del Gateway i estat dels serveis | Gateway · Recursos · CPU · 24,5 % · Memòria · 29 % -->

El recompte distingeix errors, serveis principals desactivats i serveis sense dades. Omet els serveis opcionals desactivats. BACnet/IP es mostra al Gateway. MQTT extern, PostgreSQL de només lectura i MCP es mostren al Servidor quan el seu estat està disponible. Si falten dades actuals, revisa la data, la xarxa i el certificat.

- [Consultar el diagnòstic i les operacions](#chapter-18)
- [Crear i restaurar còpies de seguretat](#chapter-17)

## 6. Afegir i configurar nodes

El node utilitza Atom Lite i una base Atom DTU LoRaWAN. Tria la referència regional i una antena per a la banda del lloc d’ús. La ràdio del Gateway, la base i les seves antenes han d’admetre la mateixa freqüència segons la normativa local. M5Stack ofereix referències regionals com A152-EU868, A152-US915 i A152-CN470. El supernode hi afegeix NB-IoT 2 Unit, SIM, antena cel·lular i cable Grove. Comprova models i revisió física abans del muntatge.

> **Important**
>
> Abans de seleccionar, donar d’alta o recuperar un equip, llegeix la referència impresa a la Heltec V3 i a la base LoRa del node. Comprova a l’etiqueta o a la fitxa del fabricant que cada ràdio i la seva antena admeten la banda triada.

EU868 requereix una Heltec HF i CN470 una Heltec LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincideix, atura el procés fins a identificar l’equip i l’antena.

La confirmació només indica que la ràdio ha acceptat els paràmetres: no identifica l’antena ni demostra que la variant física sigui correcta. Una pèrdua d’enllaç en servei no demostra per si sola una incompatibilitat.

El [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) incorpora ESP32-PICO-D4. L’[Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) és la base A152-EU868, amb RS-485 i banda de 863 a 870 MHz. ModuLinkr requereix una revisió amb ràdio RAK3172-E basada en STM32WLE5. Confirma la referència abans d’adquirir-la. La base anterior LoRaWAN868 amb ASR6501 no és equivalent. Usa una antena adequada per a la banda. La [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) del supernode incorpora el mòdem SIM7028. L’Atom i el RAK tenen firmwares independents. Durant l’alta es comprova la ràdio i es pot preparar la versió admesa.

Les il·lustracions i els passos de muntatge, cablejat i preparació de la ràdio fan servir l’A152-EU868 com a exemple. En una altra variant, comprova l’esquema, els borns, l’alimentació, la polaritat i la compatibilitat del firmware abans d’utilitzar-la o actualitzar la ràdio. Triar una regió no acredita aquesta compatibilitat.

<!-- figure:08 | Atom Lite, base i antena del node; mòdem, SIM i antena cel·lular addicionals del supernode -->

Amb el conjunt sense alimentació, alinea els connectors de l’Atom Lite amb els de la base DTU i acobla’ls segons la forma dels connectors, sense forçar-los. Connecta l’antena LoRa adequada a la base abans d’alimentar-la.

<!-- figure:09 | Acoblament de l'Atom Lite a la base DTU amb els connectors orientats correctament -->
<!-- figure:10 | Antena LoRa fixada a la base del node -->

Si és un supernode, prepara ara el mòdem de l’apartat [Configurar LoRa i NB-IoT](#chapter-7). Després cableja el bus i l’alimentació segons la part física de l’apartat [Afegir dispositius Modbus](#chapter-8), amb totes les fonts desconnectades. Torna a aquesta secció per donar d’alta el node per USB. Encara no alimentis el conjunt.

### Donar d'alta per USB

1. Obre el Gateway amb Chrome o Edge a l’ordinador. Si el node té una font connectada, desconnecta-la abans de connectar o tornar a connectar el cable USB de dades. Connecta l’Atom a l’ordinador amb aquest cable. Durant l’alta de l’A152-EU868, l’Atom rep alimentació per USB i la font de la base es manté desconnectada. La ràdio LoRa continua connectada al Gateway.

<!-- figure:14 | USB de dades de l'Atom connectat a l'ordinador que executa el navegador -->

2. A [**Configuració**](/?screen=settings&section=home) obre [**Nodes**](/?screen=settings&section=nodes), prem **Afegeix un node** i després **Selecciona un node per USB**.
3. Selecciona i autoritza el port de l’Atom al navegador. Si ja té configuració, l’assistent ofereix **Edita la configuració** o **Configura com a nou**. Conserva la configuració existent si la vols editar. Un Atom nou sense identitat es pot seleccionar per a la primera preparació.

<!-- screen:manual-node-usb | Pantalla d’alta de node amb l’opció de selecció per USB -->

4. Revisa **Identitat**, assigna un número disponible i configura **Comunicacions**. A **Modbus** afegeix el dispositiu i la lectura segons l’apartat [Afegir dispositius Modbus](#chapter-8). Desa el dispositiu a l’esborrany.
5. A **Revisa i desa** tria **Desa la configuració**. A la confirmació, revisa la destinació i l’avís sobre la preparació de l’Atom o l’actualització del RAK. Confirma amb **Desa la configuració**. Mantén l’USB de dades connectat fins que es confirmi el desament.

Si es perd la connexió o l’enviament queda pendent de confirmació, torna a connectar el mateix node per USB i prem **Llegeix la configuració**. Compara la configuració del node amb la que volies desar. Torna-la a enviar només si comproves que els canvis no s’han aplicat.

Un cop confirmat el desament, desconnecta el cable USB de dades de l’ordinador. Alimenta el node només per la via triada a l’apartat [Afegir dispositius Modbus](#chapter-8). A l’A152-EU868, si fas servir el port USB-C de l’Atom Lite, connecta una font de 5 V i no connectis cap altra font a l’entrada d’alimentació de la base. Si fas servir l’entrada de la base, deixa desconnectat l’USB de l’Atom. Alimenta per separat el dispositiu Modbus amb la tensió i polaritat indicades pel fabricant. Obre el detall del node i comprova la lectura segons l’apartat [Consultar lectures i fer escriptures](#chapter-9).

Per editar un node existent, obre [**Configuració**](/?screen=settings&section=home), [**Nodes**](/?screen=settings&section=nodes) i [**Edita el node**](/?screen=settings&section=nodes&tab=edit), selecciona **Per USB** i prem **Llegeix la configuració** abans de modificar-lo.

Si tanques el quadre de diàleg mentre es llegeix la configuració per la xarxa LoRa, la lectura continua. A **Nodes**, prem **Mostra el progrés** per seguir-la. Quan acaba la lectura, ModuLinkr carrega la configuració a l’editor.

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

Les mesures apareixen al gràfic i les escriptures en una taula. Amb només mesures, usa **Descarrega CSV**. Si selecciones mesures i escriptures apareixen **CSV de mesures** i **CSV d’escriptures**. La descàrrega d’escriptures requereix registres a la taula.

Per conservar la selecció i el període en aquest navegador, obre **Vistes desades**, prem **Desa la vista actual**, escriu el nom i confirma amb **Desa la vista**. Pots tornar a triar la vista des d’aquest menú.

**Si falten mostres**

Si el gràfic indica **No hi ha mostres en aquest període**, conserva la selecció i prova un altre període. Comprova la data de captura i la connexió al Servidor. Un interval sense mostres no és un valor zero.

Pots demanar a **Lirki** els intents de lectura d’un punt, la tendència o un fitxer CSV. Per programar un informe privat, tria el punt, la freqüència diària o setmanal i l’hora local. Comprova el fus horari. El Gateway conserva els cinc darrers informes de cada programació. Demana a Lirki que et mostri els teus informes.

<!-- screen:manual-history | Històric del vent de l’Estació meteorològica del 14 al 20 de desembre de 2026 -->

- [Resoldre problemes](#chapter-19)

## 11. Configurar alarmes i notificacions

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

Aquestes integracions requereixen permisos d’administració. Una escriptura pot modificar físicament un dispositiu. Cada accés MQTT extern o MCP pot incloure fins a 256 lectures i 256 escriptures. Cal almenys un punt en total. Els canvis d’identitat o de catàleg poden exigir tornar a autoritzar els punts. En revocar un accés MQTT, PostgreSQL o MCP, el client perdrà el permís per usar-lo. Per revocar un accés MQTT, PostgreSQL o MCP, obre’n el detall, prem **Revoca l’accés** i confirma.

### BACnet/IP

A [**Configuració**](/?screen=settings&section=home), obre [**BACnet/IP**](/?screen=settings&section=bacnet) i la pestanya [**Servei**](/?screen=settings&section=bacnet). Marca **Activa BACnet/IP**, selecciona les interfícies LAN amb IPv4 i introdueix **Nom del dispositiu**, una **Instància del dispositiu** única i el **Port UDP**.

<!-- screen:manual-bacnet | Configuració del dispositiu BACnet/IP i les interfícies | Servei · Desactivat · Instància del dispositiu · 1001 · Port UDP · 47808 -->

Amb el servei habilitat, si selecciones alguna escriptura i marques **Limita les escriptures a les adreces IP autoritzades**, indica almenys una adreça IPv4 d’un client autoritzat a **Adreces IPv4 autoritzades per escriure**. La llista admet fins a 16 adreces IPv4 vàlides, separades per comes. Per a només lectura no cal aquesta llista. Sense la restricció, qualsevol equip amb accés a BACnet/IP pot escriure als punts habilitats.

Si tens canvis sense desar, selecciona **Punts** a la mateixa pantalla per conservar-los. A la pestanya **Punts**, per a cada punt triat, marca **Publica** a les lectures o **Permet** a les escriptures. Prem **Desa els canvis**. Comprova l’estat del servei i descobreix els objectes des del client BACnet.

Per retirar permisos, desmarca els punts de lectura o escriptura que ja no s’hagin de publicar i desa. També pots desactivar el servei. Comprova des del client que l’accés retirat ja no funciona.

### MQTT extern

Si uses un Servidor existent, confirma amb l’administrador del Servidor que MQTT extern està preparat i que TCP 8885 està permès.

1. A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**MQTT extern**](/?screen=settings&section=external-mqtt). Si està preparat i encara no està actiu, prem **Activa l’MQTT extern**. Després prem **Crea un accés**.
2. Introdueix **Nom de l’accés** i tria per node i dispositiu les **Lectures** i **Escriptures** necessàries. **Selecciona-les totes** afecta la seva llista. Amb filtre, marcar o desmarcar **Selecciona els resultats** canvia les coincidències i conserva la selecció de fora del filtre.
3. Prem **Crea un accés**. Desa la contrasenya que només es mostra una vegada i després prem **He desat la contrasenya**. Si la perds, revoca l’accés i crea’n un altre.

<!-- screen:manual-external-mqtt | Connexió MQTT i accessos externs autoritzats | En servei · Servidor MQTT amb TLS · servidor.vegaclara.example:8885 · Crea un accés -->

Al detall de l’accés consulta l’identificador de client i els temes de cada punt. En aquests temes, `{client_id}` identifica l’accés i `{point_key}` identifica el punt concret. Les claus de lectura i escriptura són diferents.

Configura el client amb MQTT 5 sobre TLS, l’adreça i la CA indicades. Introdueix l’identificador del client com a usuari i ID de sessió. Introdueix també la contrasenya desada en crear l’accés. Per provar una lectura autoritzada, subscriu-te a `modulinkr/v1/{client_id}/measurements/{point_key}` amb la clau del punt de lectura i comprova una mostra nova. Una lectura amb qualitat diferent de `good` no retorna cap nombre.

Per exemple, concedeix només la lectura de temperatura de Sector A i comprova que arriba una mostra nova. Si no arriba, revisa l’adreça, la CA, els permisos de l’accés i la clau del punt abans de tornar-ho a provar.

Per escriure usa la clau del punt d’escriptura autoritzat, diferent de la de lectura. Subscriu-te primer a `modulinkr/v1/{client_id}/results/{point_key}` i publica després a `modulinkr/v1/{client_id}/commands/{point_key}` amb aquella clau.

Usa QoS 1 sense retenció i JSON UTF-8 amb `request_id`, `expires_at` en segons Unix UTC i `value`. El venciment ha de ser futur i com a màxim 300 s després de rebre la sol·licitud.

La confirmació de recepció del broker no acredita l’execució. Consulta el missatge de resultat per saber si el dispositiu ha confirmat o verificat l’acció. Reutilitza `request_id` només per a una sol·licitud idèntica. Si el resultat és incert, comprova l’estat físic abans de repetir. Prova només els permisos concedits.

Desactivar el servei conserva els permisos. Revocar l’accés impedeix noves sol·licituds amb aquelles credencials. Una ordre ja lliurada al Gateway pot acabar.

### PostgreSQL de només lectura

A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**Accés extern a la base de dades**](/?screen=settings&section=external-database). Prem **Crea un accés**, introdueix **Nom de l’accés** i enganxa a **Clau pública SSH** una clau Ed25519 o RSA de 3072 a 8192 bits en format OpenSSH. Prem **Crea un accés** per confirmar. Desa la contrasenya SQL que només es mostra una vegada i prem **He desat la contrasenya**. Si la perds, revoca l’accés i crea’n un altre. Conserva la clau privada al client.

<!-- screen:manual-external-database | Accés de només lectura a PostgreSQL i dades del túnel SSH | Servidor SSH · servidor.vegaclara.example:2222 · Destinació del túnel · 127.0.0.1:5432 -->

Configura el túnel al Servidor amb port SSH 2222, usuari `modulinkr-query` i destí remot `127.0.0.1:5432`. Abans d’acceptar, compara l’empremta que presenta el client SSH amb l’empremta del Servidor obtinguda per un canal independent.

Connecta l’eina SQL al port local del túnel amb la base, usuari i contrasenya indicats. SSH xifra el trajecte i PostgreSQL usa SCRAM dins del túnel. No exigeixis una segona negociació TLS a l’enllaç local. L’esquema exposa les quatre vistes `measurements`, `catalog`, `events` i `alarms`. No es trien per accés. Consulta una vista i executa `SELECT has_table_privilege(current_user, 'measurements', 'INSERT');` per comprovar que retorna `false` sense escriure dades. La consulta `has_table_privilege` només comprova el permís `INSERT` sobre la vista `measurements`. No publiquis el port 5432 a Internet.

### MCP per a assistents externs

L’administrador del Servidor ha de preparar el servei MCP, l’accés a PostgreSQL i l’adreça HTTPS del servei que acaba en `/mcp`, amb `/.well-known/oauth-protected-resource/mcp` dirigit al servei. Ha de registrar l’aplicació amb el procediment `mcp-client` d’`install_keycloak.sh` per al recurs i desplegament correctes. Registrar-la només a Keycloak no l’incorpora al directori de ModuLinkr. Comprova que el document de descobriment identifica el recurs i l’emissor.

1. A [**Configuració**](/?screen=settings&section=home), dins del grup **Integracions**, obre [**MCP**](/?screen=settings&section=external-mcp). Si està preparat i encara no està actiu, prem **Activa MCP**. Després prem **Crea un accés**.
2. Introdueix **Nom de l’accés**. Tria primer **Compte d’usuari** o **Agent autònom** i després **Aplicació registrada**. Si tries un compte d’usuari, selecciona l’usuari a qui es concedeix l’accés. L’agent usa el compte de servei de la seva aplicació.
3. Selecciona **Lectures** i **Escriptures** per separat. **Selecciona-les totes** afecta cada llista. Amb un filtre actiu, **Selecciona els resultats** marca o desmarca les coincidències de la llista i conserva la selecció fora del filtre. Una aplicació de només lectura no ofereix punts d’escriptura. Si l’aplicació necessita consultar l’històric, selecciona almenys una lectura i marca **Permet consultar l’històric i les estadístiques**. En treure l’última lectura, la casella es desmarca i queda deshabilitada.
4. Prem **Crea un accés** per confirmar. Copia **URL del servidor MCP** a la configuració del client.

<!-- screen:manual-external-mcp | Estat del servei MCP i accessos autoritzats | Activat · Autenticació · OAuth 2.1 · Crea un accés -->

Configura OAuth al client. Amb un compte d’usuari, inicia la sessió amb una adreça de retorn registrada i PKCE. Un agent usa el compte de servei amb `client_credentials`. El client obté i presenta el token. La interfície no genera cap contrasenya MCP. Sol·licita l’abast bàsic `modulinkr.mcp.read`. Per escriure també cal una aplicació amb escriptura habilitada, sol·licitar `modulinkr.mcp.write` i autoritzar cada punt d’escriptura.

Per comprovar sense actuar sobre un dispositiu, si hi ha lectura usa `list_points` i `get_latest_reading`. Si l’accés és només d’escriptura, usa `list_write_points`. Desactivar MCP conserva les concessions i bloqueja sol·licituds pendents. Una ordre ja recollida pel Gateway pot acabar.

Cada lectura autoritzada permet consultar l’estat del node amb `get_network_status` i la darrera recepció directa per LoRa amb `get_lora_signal`. Els totals només inclouen nodes amb lectures autoritzades. Comprova l’antiguitat del senyal. Si falta l’RSSI o l’SNR, el valor consta com a desconegut.

Per exemple, concedeix al client la lectura de temperatura de Sector A i comprova que la pot consultar. Si no apareix, comprova que el servei està preparat, l’aplicació registrada i el punt autoritzat.

- [Administrar usuaris i permisos](#chapter-13)

## 13. Administrar usuaris i permisos

Amb un compte autoritzat, obre [**Usuaris i accés**](/?screen=settings&section=users) a [**Configuració**](/?screen=settings&section=home) i selecciona **Crea un usuari**. Introdueix les dades requerides, el perfil i les excepcions de **Permisos**. Tria **Enllaç per correu** si està disponible o **Contrasenya temporal**. Revisa les dades i prem **Crea un usuari**.

Si has triat **Enllaç per correu**, el nou usuari rep l’enllaç, verifica l’adreça i crea la contrasenya. Si l’enviament falla, el compte ja existeix. Comprova l’adreça i la configuració SMTP, obre la fitxa del compte i prem **Reintenta l’enviament**. Si has triat **Contrasenya temporal**, lliura-la per un canal protegit després de crear el compte. L’usuari l’haurà de canviar en iniciar la sessió.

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

A [**Actualitzacions**](/?screen=settings&section=updates), prem **Cerca actualitzacions**. Revisa versió, component, requisits i notes. Abans d’instal·lar, conserva una còpia adequada i planifica la interrupció. Prem **Descarrega** i espera que es verifiqui el paquet. Per al Gateway o el Servidor prem **Instal·la** i segueix el progrés. El Gateway pot reiniciar visor i comunicacions. El Servidor pot aturar temporalment els serveis.

<!-- screen:manual-updates | Estat d’actualització dels components | Gateway · Instal·lada · 1.0.0 · Disponible · 1.0.0 -->

### Actualitzar nodes per USB

> **Important**
>
> Abans de connectar l’Atom per USB, desconnecta la font d’alimentació de la base.

Per als nodes, descarrega primer el firmware i obre [**Actualitza els nodes**](/?screen=settings&section=firmware). A [**Per USB**](/?screen=settings&section=firmware&tab=usb) connecta l’Atom a l’ordinador amb el navegador, prem **Selecciona el node** i autoritza el port. Si la base és incompatible, com l’ASR6501, atura’t i comprova’n la referència. En una ràdio RAK compatible, usa **Actualitza RAK** només si necessita actualitzar-se i l’opció està habilitada. Espera que la ràdio sigui admesa. **Inicia l’actualització** s’habilita quan la ràdio està aprovada i hi ha una versió de node diferent disponible. Mantén l’USB connectat durant l’actualització i comprova el resultat.

### Actualitzar per xarxa

> **Important**
>
> Abans de programar una actualització per xarxa, revisa’n els efectes. La reserva afecta tota la xarxa LoRa, inclosos els nodes que no s’actualitzen. Durant la reserva es pausaran les lectures. L’historial quedarà sense dades d’aquest període. Es conservaran les mostres pendents.

A [**Per xarxa**](/?screen=settings&section=firmware&tab=mesh) prem **Nova actualització**, selecciona nodes, horari i opcions, revisa i prem **Programa**. El Gateway indica si pot enviar el microprogramari per LoRa directe, per repetidor o per NB-IoT. Els nodes sense ruta disponible queden pendents. Revisa recepció, verificació i arrencada.

### Ràdio USB del Gateway

La ràdio USB del Gateway és diferent de la ràdio RAK del node. La xarxa LoRa s’interromprà durant la seva actualització. Amb la ràdio connectada a l’USB del Gateway, obre [**Ràdio LoRa del Gateway**](/?screen=settings&section=radio) i prem **Actualitza la ràdio**. Comprova la versió i la comunicació després. Si el resultat és incert, identifica l’equip i la versió abans de repetir.

<!-- screen:manual-radio | Versió instal·lada a la ràdio LoRa del Gateway | Connectat · Port USB · /dev/ttyUSB0 · Firmware de la ràdio · Instal·lat · 1.0.0 -->

- [Consultar el diagnòstic i les operacions](#chapter-18)

## 17. Crear i restaurar còpies de seguretat

Tria l’equip que vols protegir. Per recuperar un Servidor, comprova primer si pots iniciar sessió. Per restaurar el Gateway, obre l’assistent de posada en marxa.

[Restaurar des d'una còpia de seguretat](../setup/ca.md#chapter-2)

### Crear i programar còpies

A [**Configuració**](/?screen=settings&section=home), obre [**Còpies i recuperació**](/?screen=settings&section=backups) i la pestanya [**Còpies**](/?screen=settings&section=backups). Tria el Gateway o el Servidor. Si se sol·licita autorització SSH per al Servidor, comprova l’accés. Per incloure els canvis de nodes pendents de sincronització, marca **Xifra la còpia de seguretat** a la còpia del Gateway abans de crear-la. Si la xifres, introdueix i confirma la contrasenya i desa-la a part. Prem **Crea una còpia de seguretat**.

En crear una còpia manual del Servidor, la pantalla mostra **Empremta de recuperació de la còpia**. Copia en aquell moment els 64 caràcters hexadecimals i conserva’ls a part juntament amb la identificació del Servidor i la data. La llista de còpies desades no mostra l’empremta. És l’empremta SHA-256 de la clau pública de signatura del Servidor, no el hash del fitxer ni una empremta SSH o TLS.

Abans de programar còpies del Servidor, es recomana crear-ne una de manual i desar així l’empremta. Serveix per a les còpies automàtiques quan s’usa la mateixa clau de signatura. Si canvia la clau, verifica el canvi amb la persona responsable per un mitjà independent, crea una nova còpia manual per registrar la nova empremta i conserva també l’anterior per identificar les còpies antigues.

A **Còpies desades**, comprova l’equip i la data i prem **Descarrega**.

Per a còpies automàtiques, configura [**Emmagatzematge de xarxa**](/?screen=settings&section=backups&tab=schedule) per a cada equip i desa les dades. A [**Programació**](/?screen=settings&section=backups&tab=schedule), selecciona l’equip i marca **Activa les còpies automàtiques**. Tria la freqüència, l’hora, la zona horària i el nombre de còpies que es conservaran. Per incloure els canvis pendents de nodes a la còpia automàtica del Gateway, marca **Xifra les còpies de seguretat** a la programació, introdueix i confirma la contrasenya si se sol·licita i desa-la a part. Prem **Desa els canvis**. Comprova **Última còpia creada** i **Última còpia enviada a la destinació**, i verifica que pots accedir a les còpies.

<!-- screen:manual-schedule | Programació de les còpies de seguretat | Inactiva · Emmagatzematge de xarxa · Sense destinació · Horari -->

<!-- screen:manual-backup | Pàgina de còpies i recuperació a la configuració -->

### Comprovar la còpia d’un node

> **Important**
>
> Abans de connectar l’Atom per USB, desconnecta la font d’alimentació de la base.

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
> Abans de restaurar o recuperar la connexió dels equips, identifica la Heltec i la base de cada node. Comprova que les ràdios i les antenes admeten la banda de la còpia. Si no les pots identificar o la banda no coincideix, atura la recuperació.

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

Si [**Resum de xarxa**](/?screen=overview) assenyala una incidència, prem **Mostra els detalls** a la targeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server). A **Estat del sistema** localitza el servei afectat. Per a un node consulta l’apartat [Consultar lectures i fer escriptures](#chapter-9). El recompte distingeix errors i estats desconeguts, omet els serveis opcionals desactivats i compta els principals desactivats.

A [**Configuració**](/?screen=settings&section=home), obre [**Registres**](/?screen=settings&section=logs). A [**Esdeveniments de xarxa**](/?screen=settings&section=logs), busca per l’hora a la cronologia i contrasta l’equip, l’operació i el resultat. Si la data queda fora del que es veu, prem **Mostra les entrades anteriors**.

A [**Diagnòstic del Gateway**](/?screen=settings&section=logs&tab=diagnostic), escriu el nom del servei o part del missatge a **Cerca en el diagnòstic**. Compara la data, l’origen i el missatge. **Descarrega els registres mostrats** desa només les línies visibles.

Per veure els esdeveniments del Gateway en directe, obre [Diagnòstic](/?screen=settings&section=diagnostic), selecciona el Gateway i inicia el seguiment. Filtra per component o nivell i atura el seguiment quan acabis.

<!-- screen:manual-diagnostic | Filtres del seguiment en temps real del Gateway | Gateway · Node USB · Modbus · Seguiment aturat · Inicia el seguiment -->

### Diagnosticar un node per USB

> **Important**
>
> Abans de connectar l’Atom per USB, desconnecta la font d’alimentació de la base.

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
