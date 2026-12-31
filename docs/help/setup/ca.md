# Posada en marxa de ModuLinkr

## 1. Iniciar una instal·lació nova

Amb el Gateway instal·lat, inicia la configuració per instal·lar un Servidor o vincular-ne un d’existent.

### Abans de començar

| Equip | Requisit |
| --- | --- |
| Gateway | Gateway engegat i assistent obert al navegador. |
| Raspberry Pi | Pantalla de la ràdio LoRa o monitor HDMI per llegir el codi. Per verificar l’empremta TLS, fes servir la consola HDMI o una altra referència independent i fiable. |
| Servidor nou | Accés a la consola de l’equip de destinació per comprovar la identitat de l’amfitrió SSH. |

[Instal·lar ModuLinkr en una Raspberry Pi](../installation/ca.md#chapter-3)

### Triar l’idioma i continuar

1. Selecciona l’idioma i tria **Inicia una instal·lació nova**.
2. Llegeix la informació de **Llicència de ModuLinkr** i prem **Continua**.

<!-- screen:setup-entry | Selecció d'idioma i opcions per iniciar o restaurar una instal·lació -->

- [Comprovar la connexió del Gateway](#chapter-3)
- [Obtenir el codi de configuració i configurar LoRa](#chapter-4)
- [Triar com instal·lar el Servidor](#chapter-5)

### Si ja tens una còpia

[Restaurar des d'una còpia de seguretat](#chapter-2)

## 2. Restaurar des d'una còpia de seguretat

> **Important**
>
> La restauració substitueix les dades del Gateway si tries només aquest equip, o les del Gateway i del Servidor si tries tots dos. Comprova origen, data, versió i destinació abans de confirmar. Si la còpia està xifrada, prepara’n la contrasenya. Per restaurar el Servidor també cal l’empremta de recuperació desada a part. És diferent de l’empremta TLS del Gateway i de l’empremta de la clau SSH del Servidor. Si uses SFTP per a l’emmagatzematge, la seva empremta SSH identifica la destinació d’emmagatzematge i es comprova a part.

Abans de restaurar o recuperar la connexió dels equips, identifica la ràdio LoRa i la base de cada node. Comprova que les ràdios i les antenes admeten la banda de la còpia. Si no les pots identificar o la banda no coincideix, atura la recuperació.

L’empremta de recuperació del Servidor identifica la seva clau pública de signatura. Consta de 64 caràcters hexadecimals (SHA-256). Per a qualsevol còpia, també les automàtiques, usa l’empremta que estava vigent en crear-la. Si no tens una referència fiable, no confirmis la restauració.

### Obrir l’assistent de restauració

Selecciona l’idioma i tria **Restaura des d’una còpia de seguretat**. Llegeix la informació de **Llicència de ModuLinkr** i prem **Continua**.

### Comprovar les còpies i restaurar

1. Un cop completats els apartats [Comprovar la connexió del Gateway](#chapter-3) i [Obtenir el codi de configuració i configurar LoRa](#chapter-4), tria **Només el Gateway** o **Gateway i servidor**.
2. Prepara la còpia del Gateway i, si restaures tots dos equips, també la del Servidor. Per a cada còpia, selecciona **Fitxer** o **Emmagatzematge de xarxa**.
   - En emmagatzematge de xarxa, si la destinació està desada tria una còpia de la llista. Si no està desada, introdueix-ne les dades, prem **Cerca còpies** i tria la còpia.
   - Prem **Comprova la còpia**. Si demana la contrasenya, introdueix-la i torna a prémer **Comprova la còpia**.
   - Comprova la data mostrada i usa les dades conservades de la còpia per identificar l’equip i la versió.
3. Quan les còpies estiguin comprovades, prem **Continua**. A **Tipus d’instal·lació del servidor** tria el tipus d’instal·lació original i indica la destinació SSH a **Nom de l’amfitrió o adreça IP per a SSH**. Configura l’accés segons l’apartat [Comprovar l'accés SSH](#chapter-7), tant si restaures només el Gateway com si restaures tots dos.
4. A **Nom de l’amfitrió o adreça IP del servidor** indica l’adreça del Servidor.
   - Per restaurar-lo, usa l’adreça que tenia en crear la còpia i introdueix a **Empremta de la còpia del servidor** els 64 caràcters desats a part.
   - Si substitueixes el Gateway, conserva l’adreça HTTPS anterior quan l’assistent ho exigeixi.
   - Per restaurar el Servidor, comprova que la seva versió coincideix amb la de la còpia. Usa un instal·lador de la mateixa versió.
5. Prem **Restaura**, revisa l’abast i l’efecte i confirma amb **Restaura** al diàleg només si són correctes. Si es restauren tots dos, primer es restaura el Servidor i després el Gateway. Si només es restaura el Gateway, es vincula al Servidor existent sense substituir-ne les dades.

Si apareix la recuperació d’equips, prem **Verifica el registre**. Si no el pots verificar, l’assistent ofereix **Torna a acreditar els equips**. Aquesta opció emet credencials noves i conserva les fitxes i l’historial. Revisa’n l’efecte abans de confirmar. Les connexions estan suspeses fins que acabi aquesta fase. Si es perd la connexió, comprova l’estat abans de repetir. Revisa les integracions després de restaurar segons l’apartat [Crear i restaurar còpies de seguretat](../manual/ca.md#chapter-17) del manual d’usuari.

<!-- screen:setup-recovery | Selecció de l’abast i de l’origen de la còpia a l’assistent de recuperació -->

## 3. Comprovar la connexió del Gateway

L’assistent mostra la plataforma, l’adreça i l’estat de xarxa. Si uses Docker Compose, comprova la xarxa i l’accés USB a l’amfitrió.

A la Raspberry Pi, si la pantalla de la ràdio LoRa mostra les dades del punt d’accés de recuperació, connecta l’ordinador a aquesta xarxa Wi-Fi amb la clau indicada i obre l’adreça que apareix a la pantalla. A **Recupera la connexió Wi-Fi** introdueix les dades de la xarxa de destinació a **Nom de la xarxa Wi-Fi** i **Contrasenya de la xarxa**, i prem **Connecta’t a la xarxa**. La connexió amb el punt d’accés es pot tallar. Torna a connectar l’ordinador a la xarxa de destinació, obre l’adreça indicada pel Gateway i comprova l’estat.

<!-- screen:setup-gateway | Adreça i estat de xarxa del Gateway a l'assistent -->

[Obtenir el codi de configuració i configurar LoRa](#chapter-4)

## 4. Obtenir el codi de configuració i configurar LoRa

El codi de configuració té vuit dígits, dura 15 minuts i s’invalida en utilitzar-lo o després de sis intents fallits. No és el codi de verificació en dos passos ni la contrasenya.

### Raspberry Pi

A la pantalla de la ràdio LoRa pots consultar l’adreça IP i el codi de configuració. També els pots llegir a la consola HDMI de la Raspberry Pi, que mostra, a més, l’empremta TLS. En tots dos casos cal la ràdio per a la comunicació LoRa.

Cerca la Raspberry Pi a la llista de clients DHCP de l’encaminador. Comprova que l’adreça IPv4 coincideixi amb la de la reserva o amb la que t’ha indicat l’administrador de la xarxa. Des d’un equip de la mateixa xarxa, obre aquesta adreça per HTTPS amb el camí `/setup`.

> L’adreça IP permet localitzar el Gateway. Abans d’autoritzar l’enregistrament del firmware o d’introduir el codi, contrasta l’empremta TLS amb la de la consola HDMI o amb una altra referència independent i fiable del mateix Gateway. Si no pots verificar-la o no coincideix, atura’t.

<!-- figure:07 | Adreça IP i codi de configuració de vuit dígits a la pantalla de la ràdio LoRa -->

### Docker Compose

Si uses Docker Compose, consulta el codi i `TLS SHA-256` a la sortida de l’ordre de l’amfitrió.

### Linux

Amb Linux natiu, consulta el codi i `TLS SHA-256` al terminal on has executat l’instal·lador.

### Verificar la identitat del Gateway

> **Important**
>
> Abans d’introduir credencials, compara l’empremta SHA-256 del certificat del Gateway o de la seva autoritat de confiança, segons correspongui, amb una referència fiable del mateix Gateway, obtinguda de la consola HDMI de la Pi, de la sortida de l’ordre del contenidor o d’un altre canal independent i fiable.

El valor `TLS SHA-256` pot correspondre a una autoritat certificadora. En aquest cas, comprova també que el certificat del Gateway formi una cadena vàlida fins a aquesta autoritat i cobreixi l’adreça d’accés.

Si no pots comprovar això, no tens una referència fiable o l’empremta no coincideix, atura el procés i no introdueixis el codi ni altres credencials.

### Raspberry Pi · Si la ràdio LoRa no mostra el codi

Si ja veus el codi, conserva el firmware instal·lat. Si la ràdio és nova o la pantalla està en blanc, pots preparar-la abans d’introduir el codi. Aquesta opció només està disponible durant la configuració inicial amb la imatge de Raspberry Pi.

> La instal·lació del firmware substitueix el contingut de la placa. Si no pots identificar el model i el port, atura’t.

<!-- screen:setup-first-radio | Confirmació del model i de la substitució del microprogramari abans de desbloquejar el Gateway | Confirmo que és una Heltec WiFi LoRa 32 V3 i autoritzo la substitució del microprogramari · Confirma i continua -->

1. A la pantalla del codi, prem **Prepara la ràdio LoRa**. Comprova que a la placa hi digui **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que és una Heltec WiFi LoRa 32 V3 i autoritzo la substitució del microprogramari** i prem **Confirma i continua**. Deixa l’antena connectada.
3. Espera que l’assistent t’ho indiqui. A partir d’aquell moment tens 90 segons en total per desconnectar la ràdio de la Raspberry Pi i tornar a connectar la mateixa placa al mateix port USB.
4. Espera que el Gateway comprovi el port i la compatibilitat. Mantén connectats el cable USB i l’alimentació mentre s’instal·la el firmware inclòs. Quan la ràdio s’hagi reiniciat, llegeix el codi vigent a la pantalla.

Si hi ha diversos dispositius possibles, la placa ha canviat o no s’ha completat la confirmació, revisa la connexió abans de tornar-ho a provar. També pots consultar el codi per HDMI.

### Introduir el codi

Escriu el codi a **Codi de configuració** i prem **Desbloqueja el Gateway**.

Un cop verificat el codi, el Gateway segueix el procediment habitual de preparació de la ràdio LoRa tant a Raspberry Pi com a Linux i Docker Compose.

### Renovar el codi si ha caducat

Sense una sessió de configuració activa, els procediments següents permeten obtenir el codi vigent o generar-ne un altre si ha caducat o s’ha invalidat.

A l’equip amb Linux natiu, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminal privat, des de qualsevol directori i sense redirigir la sortida.

Si fas servir Docker Compose, executa aquesta ordre a l’amfitrió. El quart fitxer manté la connexió amb el servei d’actualitzacions.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

A Raspberry Pi necessites accés administratiu a la Pi. Usa un terminal amb `sudo`, mitjançant una sessió remota ja disponible o una pantalla HDMI i un teclat local en un port adequat. A la Zero 2 W, usa el concentrador OTG que comparteix amb la ràdio. Executa aquesta ordre. El resultat del servei apareix a la consola HDMI, no a la sessió remota. L’OLED pot tornar a mostrar el codi si la ràdio està connectada. Sense accés administratiu, aquest procediment no permet renovar-lo. Si hi ha una instal·lació en curs, comprova’n l’estat abans d’intervenir.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Prepara la ràdio LoRa

A «Prepara la ràdio LoRa», el Gateway comprova la ràdio per USB. Si ja està a punt, no hi escriu res. Si no respon, revisa el cable USB de dades i el port i prem «Torna a comprovar». La manca de resposta no permet identificar la placa.

<!-- screen:setup-heltec | Estat de la ràdio LoRa i port USB assignat | La ràdio no ha respost · /dev/ttyUSB0 · Torna a comprovar -->

Si cal instal·lar o actualitzar el firmware, comprova la referència impresa a la placa i el port USB on està connectada. Confirma el model Heltec WiFi LoRa 32 V3 i el port només si has identificat tots dos. Prem «Instal·la el firmware» o «Actualitza el firmware», segons el cas. El Gateway fa servir la imatge inclosa. Mantén l’alimentació i el cable USB connectats fins que el Gateway confirmi que la ràdio està a punt després de reiniciar-se.

<!-- screen:setup-heltec-confirm | Confirmació del model i del port abans d’instal·lar el microprogramari | Confirma que la placa connectada a /dev/ttyUSB0 és una Heltec WiFi LoRa 32 V3. El Gateway substituirà el firmware de la placa per la versió 1.0.0 i la reiniciarà. -->

Quan el Gateway confirmi que la ràdio LoRa està a punt, prem «Continua a la xarxa LoRa». Abans de seleccionar, donar d’alta o recuperar un equip, llegeix la referència impresa a la ràdio LoRa i a la base LoRa del node. Comprova a l’etiqueta o a la fitxa del fabricant que cada ràdio i la seva antena admeten la banda triada.

<!-- screen:setup-heltec-ready | Ràdio LoRa a punt per configurar la xarxa LoRa | Versió instal·lada 1.0.0 · Continua a la xarxa LoRa -->

### Configurar la xarxa LoRa

> **Important**
>
> EU868 requereix una ràdio LoRa HF i CN470 una ràdio LoRa LF. Per a AS923, comprova la variant regional i la referència de la base. Si la referència és il·legible o la banda no coincideix, atura el procés fins a identificar l’equip i l’antena. La comprovació per USB no identifica l’antena ni la banda. La confirmació del perfil només indica que la ràdio ha acceptat els paràmetres. La pèrdua de l’enllaç, per si sola, no demostra cap incompatibilitat.

<!-- screen:setup-radio | Configuració de la regió i la variant de ràdio LoRa del Gateway -->

### Inicia una instal·lació nova

A continuació apareix **Xarxa LoRa**. En una instal·lació nova, selecciona **Regió** i **Variant de la ràdio LoRa** segons la ràdio, l’antena i el lloc d’ús. Revisa la freqüència, l’amplada de banda, el factor de dispersió i la potència segons els equips i la normativa local. Marca **He comprovat que l’antena correspon a aquesta banda.** i prem **Continua al Servidor**. L’assistent aplica el perfil i espera la confirmació de la ràdio. Si falla, revisa la connexió USB, la banda i els paràmetres abans de tornar-ho a provar.

[Triar com instal·lar el Servidor](#chapter-5)

### Restaura des d’una còpia de seguretat

En una restauració, selecciona la variant de la ràdio de destinació, marca **He comprovat que l’antena és compatible amb la ràdio instal·lada.** i prem **Continua**. S’utilitzarà la configuració de xarxa de la còpia i la banda de la ràdio hi ha de ser compatible.

[Restaurar des d'una còpia de seguretat](#chapter-2)

## 5. Triar com instal·lar el Servidor

Per a un Servidor ja instal·lat tria **Vincula’n un d’existent** i segueix l’apartat [Vincular un Servidor existent](#chapter-6). Per a un de nou, tria **Instal·la’n un de nou** i selecciona **Instal·la en una màquina virtual** o **Instal·la en contenidors**.

La instal·lació nativa executa els serveis a la màquina virtual. Docker els executa en contenidors i Docker Compose en reuneix la configuració i els inicia. La destinació necessita Linux compatible, xarxa, Python 3, un compte SSH amb accés a `sudo` i espai per a les dades. Els instal·ladors estan orientats a Ubuntu o Debian amb `apt` i `systemd`. Per a contenidors també han d’estar disponibles Docker i Docker Compose. Si Gateway i Servidor usen Docker, poden compartir l’amfitrió en projectes separats. Per instal·lar-ne un de nou, consulta l’accés SSH de l’apartat [Comprovar l'accés SSH](#chapter-7).

### Instal·lar el Servidor de manera nativa

Tria aquesta opció per executar els serveis directament en una màquina virtual Linux. Per exemple, la instal·lació fictícia Vega Clara pot usar una màquina virtual independent del Gateway. Prepara una màquina compatible, xarxa, espai i un compte SSH amb accés a sudo. La instal·lació nativa del Servidor no fa servir les imatges de Docker.

1. Tria **Instal·la’n un de nou** i **Instal·la en una màquina virtual**.
2. Indica la destinació, autoritza la clau i verifica la identitat i l’accés SSH segons l’apartat [Comprovar l'accés SSH](#chapter-7).
3. Configura els certificats i el compte segons els apartats [Configurar els certificats](#chapter-8) i [Crear el compte d'administrador](#chapter-9). Prem **Crea el compte i instal·la**.

En acabar, comprova l’estat del Servidor al resum. Si es rebutja l’SSH, revisa l’usuari, la clau autoritzada i l’empremta abans de repetir-ho.

<!-- screen:setup-server | Selecció de la instal·lació del Servidor en una màquina virtual -->

### Instal·lar el Servidor en contenidors

Tria aquesta opció per executar els serveis amb Docker Compose. Necessites un amfitrió Linux compatible amb Docker, Compose, accés SSH amb sudo, xarxa i espai. En l’exemple de Vega Clara pot ser un amfitrió independent. Si tots dos usen Docker, Gateway i Servidor poden compartir amfitrió en projectes separats.

Si comparteixes l’amfitrió amb el Gateway, utilitza Compose 2.24.4 o posterior amb suport per a `!override`. Per utilitzar la imatge del Servidor en un altre amfitrió, abans d’obrir l’assistent repeteix-hi la preparació de [Docker Compose](../installation/ca.md#chapter-4) fins a carregar les imatges. Verifica el paquet de l’arquitectura d’aquell equip. No hi iniciïs un altre Gateway.

L’assistent comprova `/opt/modulinkr-compose/server-image` i la imatge carregada. Si falta el fitxer, construeix la imatge del Servidor a partir del paquet signat i necessita accés a la xarxa. Si el fitxer existeix però no coincideix la versió, l’arquitectura o l’identificador de la imatge, la instal·lació s’atura sense utilitzar ni reconstruir la imatge. Revisa el paquet i la imatge carregada. No esborris el fitxer per forçar la compilació.

1. Tria **Instal·la’n un de nou** i **Instal·la en contenidors**.
2. Indica la destinació i verifica la identitat i l’accés SSH segons l’apartat [Comprovar l'accés SSH](#chapter-7). Comprova també Docker i Compose a l’amfitrió.
3. Configura els certificats i el compte segons els apartats [Configurar els certificats](#chapter-8) i [Crear el compte d'administrador](#chapter-9). Prem **Crea el compte i instal·la**.

Comprova el resultat del Servidor al resum. Si es perd la connexió, consulta l’estat de la instal·lació abans d’iniciar un altre intent. En instal·lar el Servidor en contenidors, l’assistent també instal·la a l’amfitrió un servei d’actualitzacions propi del Servidor (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Configuració del Servidor en contenidors -->

[Resoldre problemes de posada en marxa](#chapter-12)

## 6. Vincular un Servidor existent

L’administrador ha d’haver preparat al Gateway el perfil protegit específic per a aquesta instal·lació i aquesta URL. No es carrega cap fitxer a l’assistent. Escriu l’URL a **Adreça HTTPS del Servidor** i prem **Comprova la connexió**. La comprovació valida el perfil local, no les credencials d’administrador. Continua amb el certificat del Gateway a l’apartat [Configurar els certificats](#chapter-8). El certificat del Servidor es conserva.

A Vega Clara, després de comprovar la connexió ha d’aparèixer **Perfil de vinculació comprovat**. Si el perfil falta o no coincideix, verifica l’adreça i demana a la persona responsable de la instal·lació que prepari el perfil correcte al Gateway.

<!-- screen:setup-link | Vinculació d’un Servidor existent -->

## 7. Comprovar l'accés SSH

1. Per a una instal·lació nova usa **Nom de l’amfitrió o adreça IP**. Per a una restauració, tria **Tipus d’instal·lació del servidor** i usa **Nom de l’amfitrió o adreça IP per a SSH** per a l’equip de destinació. Autoritza al compte SSH de destinació la **Clau pública SSH** que mostra l’assistent. Obtén per separat l’empremta SHA-256 de la clau SSH de l’amfitrió a la seva consola o al tauler del proveïdor.
2. Prem **Verifica la identitat de l’amfitrió**. Si apareix el diàleg, compara l’empremta mostrada amb l’obtinguda per un canal independent. Si apareix **Verifica l’empremta**, prem el botó. Introdueix l’empremta independent a **Empremta SSH esperada** quan es mostri el camp i prem **Continua** només si coincideix. Si l’amfitrió ja és de confiança, el diàleg es pot ometre. Si l’empremta ha canviat o no coincideix, atura l’operació fins a verificar la identitat.
3. Introdueix **Nom d’usuari SSH** i prem **Comprova l’accés SSH**. Si se sol·licita **Contrasenya de sudo**, introdueix la contrasenya del compte Linux amb què s’instal·la el Servidor. No la confonguis amb la contrasenya de la còpia o la de l’emmagatzematge de xarxa. Si instal·les un Servidor nou, continua amb els certificats de l’apartat [Configurar els certificats](#chapter-8). Si restaures, torna a l’apartat [Restaurar des d'una còpia de seguretat](#chapter-2).

Un cop acabada la instal·lació o restauració i quan ja no calguin reintents, retira del compte SSH de destinació només la clau pública temporal d’instal·lació. Conserva les altres claus autoritzades.

<!-- screen:setup-ssh | Empremta de la clau SSH de l’equip al diàleg de comprovació -->

## 8. Configurar els certificats

Per a HTTPS del Gateway l’assistent ofereix **Genera un certificat local** o **Importa un certificat**. Comprova l’adreça d’accés, que pot ser una IPv4 o un nom DNS vàlid. Si importes un certificat, proporciona la cadena PEM, la clau privada i el certificat de la CA quan calgui. En una instal·lació nova configura també el certificat del Servidor. Només el Servidor ofereix **Emet amb Let’s Encrypt**, que necessita un domini públic i validació DNS preparada. Si vincules un Servidor existent, se’n conserva el certificat i només es configura el del Gateway.

Comprova que cada certificat cobreix l’adreça utilitzada i correspon a la seva clau. Prem **Continua al compte**. Si s’ofereix descarregar el certificat de la CA del Gateway, s’obté al final com indica l’apartat [Completar l'activació](#chapter-11).

<!-- screen:setup-certificates | Certificats del Gateway i del Servidor | HTTPS del Gateway · TLS del Servidor · Genera un certificat local -->

[Crear el compte d'administrador](#chapter-9)

## 9. Crear el compte d'administrador

El compte que necessites depèn de com s’ha preparat el Servidor.

### Inicia una instal·lació nova

En una instal·lació nova, al camp **Nom d’usuari** escriu un nom d’entre 1 i 64 caràcters. Comença amb una lletra minúscula (`a-z`). Després només s’admeten `a-z`, `0-9`, punt, guionet i guió baix. Introdueix i confirma una contrasenya de 12 a 256 caràcters sense caràcters de control. Prem **Crea el compte i instal·la** i segueix el progrés fins que el resum mostri el resultat dels serveis.

<!-- screen:setup-account | Creació del compte d’administrador | Nom d’usuari · Contrasenya · Confirma la contrasenya -->

### Vincular un Servidor existent

Per a un Servidor existent, usa el compte administrador i prem **Vincula el Servidor**. Espera el resultat de la vinculació. Si falla o és incert, consulta l’estat abans de repetir.

[Configurar la verificació en dos passos](#chapter-10)

## 10. Configurar la verificació en dos passos

Tingues a mà l’aplicació d’autenticació i un lloc segur per desar els codis de recuperació.

### Inicia una instal·lació nova

En una instal·lació nova, quan els serveis estiguin preparats, prem **Configura la verificació en dos passos**. Afegeix el compte a una aplicació d’autenticació amb el QR o la clau manual. Introdueix el codi actual a **Codi de verificació** i prem **Verifica el codi**. Si apareix la pantalla de recuperació, desa els codis d’un sol ús, marca **He desat els meus codis de recuperació** i prem **Continua**.

### Vincular un Servidor existent

Quan vinculis un Servidor existent, prem **Verifica l’accés**. Introdueix el compte i la contrasenya si es demanen i completa el segon factor o la recuperació que mostri la pantalla. Si es rebutja un codi, comprova el compte i l’hora del dispositiu. Desa el codi de recuperació del Gateway separat dels codis personals. Marca **He desat el codi** i prem **Acaba la configuració**.

<!-- screen:setup-two-factor | Camp per introduir el codi de verificació en dos passos -->

[Completar l'activació](#chapter-11)

## 11. Completar l'activació

Quan aparegui **ModuLinkr està a punt**, revisa el resultat. Si apareix **Descarrega el certificat de la CA**, prem el botó i instal·la el certificat de la CA al magatzem de confiança de l’ordinador o dispositiu des del qual obriràs el Gateway. Comprova que el certificat HTTPS presentat correspon a l’adreça del Gateway.

Prem **Ves al Gateway**. Primer apareix la benvinguda, que pots tancar amb **Omet**. Després inicia sessió amb el compte i el segon factor. Si un servei continua pendent o falla, revisa’n l’estat abans de considerar operativa la xarxa.

<!-- screen:setup-ready | Resum d'activació i accés al Gateway -->

[Obtenir la primera lectura](../manual/ca.md#chapter-1)

## 12. Resoldre problemes de posada en marxa

> **Important**
>
> Comprova l’estat abans de repetir una instal·lació interrompuda.

### Connexió interrompuda

Si el navegador perd la connexió, la instal·lació pot continuar. Recupera l’accés al Gateway i prem **Comprova l’estat** o **Torna a comprovar** abans d’iniciar un altre intent. Si el Servidor està disponible, usa **Reprèn la instal·lació** quan aparegui. Prem **Mostra els detalls** per consultar l’etapa de l’error i, si està disponible, **Descarrega el diagnòstic**.

### Error d’instal·lació

Segons l’error, comprova la connexió USB de dades de la ràdio, que el paquet signat sigui complet i que la clau SSH i l’accés a `sudo` estiguin autoritzats.

### Sessió caducada

Si s’indica que la sessió de configuració ha caducat, obtén un codi segons l’apartat [Obtenir el codi de configuració i configurar LoRa](#chapter-4) i torna a desbloquejar. Comprova l’estat abans de repetir una operació. Si es mostra una clau SSH nova, autoritza-la i comprova l’accés segons l’apartat [Comprovar l'accés SSH](#chapter-7).
