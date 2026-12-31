# Mesa en marcha de ModuLinkr

## 1. Iniciar ua installacion naua

Un còp installat eth Gateway, inicia era configuracion entà installar un Servidor o vincular-ne un d’existent.

### Abans de començar

| Equip | Requisit |
| --- | --- |
| Gateway | Gateway alugat e assistent dubèrt en navegador. |
| Raspberry Pi | Monitor HDMI entà consultar eth còdi e verificar era emprenta TLS ena consòla. |
| Servidor nau | Accès ara consòla der equip de destinacion entà verificar era identitat der òste SSH. |

[Installar ModuLinkr ena Raspberry Pi](../installation/oc-aranes.md#chapter-3)

### Trigar era lengua e contunhar

1. Selecciona era lengua e triga **Iniciar ua installacion naua**.
2. Lieg era informacion de **Licéncia de ModuLinkr** e cauca **Contunhar**.

<!-- screen:setup-entry | Seleccion de lengua e opcions entà iniciar o restaurar ua installacion -->

- [Verificar era connexion deth Gateway](#chapter-3)
- [Obtier eth còdi de configuracion e configurar LoRa](#chapter-4)
- [Trigar com installar eth Servidor](#chapter-5)

### Se ja as ua còpia

[Restaurar des d'ua còpia de seguretat](#chapter-2)

## 2. Restaurar des d'ua còpia de seguretat

> **Important**
>
> Era restauracion remplace es donades deth Gateway se tries sonque aguest equip, o es deth Gateway e deth Servidor se tries toti dus. Verifica origina, data, version e destinacion abans de confirmar. Se era còpia ei chifrada, cau era contrasenha. Entath Servidor tanben cau era emprenta de recuperacion sauvada a despart. Ei diferenta dera emprenta TLS deth Gateway e dera emprenta dera clau SSH deth Servidor. Se emplegues SFTP entar emmagazinatge, era sua emprenta SSH identifique era destinacion d’emmagazinatge e se verifique a despart.

Abans de restaurar o recuperar era connexion des equips, identifica era Heltec e era basa de cada nòde. Verifica qu’es ràdios e antenes admeten era banda dera còpia. Se non les pòs identificar o era banda non coincidís, artura era recuperacion.

Era emprenta de recuperacion deth Servidor identifique era sua clau publica de signatura. A 64 caractèrs hexadecimaus (SHA-256). Entà quinsevolh còpia, tanben automatica, emplega era emprenta qu’èra vigenta en crear-la. Se non as ua referéncia fisabla, non confirmes era restauracion.

### Daurir er assistent de restauracion

Selecciona era lengua e triga **Restaurar des d’ua còpia de seguretat**. Lieg era informacion de **Licéncia de ModuLinkr** e cauca **Contunhar**.

### Verificar es còpies e restaurar

1. Un còp completadi es apartats [Verificar era connexion deth Gateway](#chapter-3) e [Obtier eth còdi de configuracion e configurar LoRa](#chapter-4), triga **Solet eth Gateway** o **Gateway e Servidor**.
2. Premanís era còpia deth Gateway e, se restaures toti dus equips, tanben era deth Servidor. Entà cada còpia, selecciona **Fichèr** o **Emmagazinatge en hilat**.
   - En emmagazinatge en hilat, se era destinacion ei sauvada triga ua còpia dera lista. Se non ei sauvada, introdusís es sues donades, cauca **Cercar còpies** e triga era còpia.
   - Cauca **Verificar còpia**. Se demane era contrasenha, introdusís-la e torna a caucar **Verificar còpia**.
   - Verifica era data mostrada e emplega es donades conservades dera còpia entà identificar er equip e era version.
3. Quan es còpies siguen verificades, cauca **Contunhar**. En **Tipe d’installacion deth Servidor** triga eth tipe d’installacion originau e en **Nòm d’ordenador o adreça IP tà SSH** indica era destinacion SSH. Configura er accès segontes eth apartat [Verificar er accès SSH](#chapter-7), tant se restaures sonque eth Gateway coma se restaures toti dus.
4. En **Nòm d’ordenador o adreça IP deth Servidor** indica era adreça deth Servidor.
   - Entà restaurar-lo, emplega era adreça qu’auie en crear era còpia e introdusís en **Emprenta dera còpia deth Servidor** es 64 caractèrs sauvadi a despart.
   - Se remplaces eth Gateway, conserva era adreça HTTPS anteriora quan er assistent ac requerisque.
   - Entà restaurar eth Servidor, verifica qu’era sua version coincidís damb era dera còpia. Emplega un installador dera madeisha version.
5. Cauca **Restaurar**, revisa er abast e er efècte e confirma damb **Restaurar** en dialòg sonque se son corrèctes. Se se restablissen toti dus, prumèr se restablís eth Servidor e dempús eth Gateway. Se sonque se restablís eth Gateway, se vincule ath Servidor existent sense remplaçar-ne es donades.

Se apareish era recuperacion d’equips, cauca **Verificar registre**. Se non lo pòs verificar, er assistent aufrís **Tornar a acreditar equips**. Aguesta opcion emet credenciaus naues e conserve es fiches e er istoriau. Revisa-ne er efècte abans de confirmar. Es connexions demoren suspenudes enquia completar aguesta fasa. Se se pèrd era connexion, verifica er estat abans de repetir. Revisa es integracions dempús de restaurar segontes eth apartat [Crear e restaurar còpies de seguretat](../manual/oc-aranes.md#chapter-17) deth manuau d’usatgèr.

<!-- screen:setup-recovery | Seleccion der abast e dera origina dera còpia en assistent de recuperacion -->

## 3. Verificar era connexion deth Gateway

Er assistent mòstre era plataforma, era adreça e er estat deth hilat. Se emplegues Docker Compose, verifica eth hilat e er accès USB en òste.

Ena Raspberry Pi, se era pantalha dera placa de ràdio Heltec mòstre es donades deth punt d’accès de recuperacion, connecta er ordenador ad aguest hilat Wi-Fi damb era clau indicada e daurís era adreça que apareish ena pantalla. En **Recuperar era connexion Wi-Fi** introdusís es donades deth hilat de destinacion en **Nòm deth hilat Wi-Fi** e **Contrasenha deth hilat**, e cauca **Connectar ath hilat**. Era connexion damb eth punt d’accès se pòt talhar. Torna a connectar er ordenador ath hilat de destinacion, daurís era adreça indicada peth Gateway e verifica er estat.

<!-- screen:setup-gateway | Adreça e estat deth hilat deth Gateway en assistent -->

[Obtier eth còdi de configuracion e configurar LoRa](#chapter-4)

## 4. Obtier eth còdi de configuracion e configurar LoRa

Eth còdi de configuracion a ueit chifres, dure 15 minutes e s’invalide en utilizar-lo o dempús de sies assagi fallidi. Non ei eth còdi de verificacion en dus passi ne era contrasenha.

### Raspberry Pi

Connècta un monitor ara Raspberry Pi per HDMI. Consulta ena consòla era adreça, eth còdi e era emprenta TLS. Se era placa de ràdio Heltec ja a eth firmware de ModuLinkr, era pantalha pòt mostrar era adreça IP e eth còdi. Verifica era emprenta ena consòla o per un aute canau independent e de confiança.

<!-- figure:07 | Adreça IP e còdi de ueit chifres ena OLED dera ràdio -->

### Docker Compose

Se emplegues Docker Compose, consulta eth còdi e `TLS SHA-256` ena sortida dera comanda der òste.

### Linux

Damb Linux natiu, consulta eth còdi e `TLS SHA-256` en terminau a on as executat er installador.

### Verificar era identitat deth Gateway

> **Important**
>
> Abans d’introdusir credenciaus, compara era emprenta SHA-256 deth certificat deth Gateway o dera sua autoritat de confiança, segontes correspongue, damb ua referéncia fidabla deth madeish Gateway, obtenguda dera consòla HDMI dera Pi, dera sortida dera comanda deth contenidor o d’ua auta via independenta e fidabla.

Eth valor `TLS SHA-256` pòt correspóner a ua autoritat certificadora. En aguest cas, verifica tanben qu’eth certificat deth Gateway forme ua cadena valida enquia aguesta autoritat e cubrisque era adreça d’accès.

Se non pòs verificar çò d’abans, non as ua referéncia fidabla o era emprenta non coincidís, artura eth procès e non introdusisques eth còdi ne d’autes credenciaus.

Escriu eth còdi en **Còdi de configuracion** e cauca **Desblocar eth Gateway**.

### Renauir eth còdi se s’a escadut

Sense ua session de configuracion activa, es procediments següents permeten obtier eth còdi vigent o generar-ne un aute se a caducat o s’a invalidat.

Damb Linux natiu, daurís un terminau privat en directòri deth paquet d’installacion deth PC e executa `sudo bash ./install.sh --setup-code` sense redirigir era sortida.

S’as installat eth Gateway damb eth paquet, executa aguesta comanda en òste damb es quate fichèrs de Compose. Eth quatau manten era connexion damb eth servici d’actualizacions.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

Ena Raspberry Pi as de besonh accès administratiu ara Pi. Emplega un terminau damb `sudo`, mejançant ua session remòta ja disponibla o ua pantalla HDMI e un clavièr locau en un pòrt adequat. Ena Zero 2 W, emplega eth concentrador OTG qu’era ràdio tanben utilize. Executa aguesta comanda. Eth resultat deth servici apareish ena consòla HDMI, non ena session remòta. Era OLED pòt tornar a mostrar eth còdi se era ràdio ei connectada. Sense accès administratiu, aguest procediment non permet renovar-lo. Se i a ua installacion en cors, verifica er estat abans d’intervier.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Premanir era placa de ràdio Heltec

En «Premanir era Heltec», eth Gateway verifique era ràdio per USB. Se ja ei prèsta, non i escriu arren. Se non respon, revisa eth cable USB de donades e eth pòrt e cauca «Tornar a verificar». Era manca de responsa non permet identificar era placa.

<!-- screen:setup-heltec | Estat dera Heltec e pòrt USB assignat | Era ràdio non a responut · /dev/ttyUSB0 · Tornar a verificar -->

Se cau installar o actualizar eth firmware, verifica era referéncia imprimida ena placa e eth pòrt USB a on ei connectada. Confirma eth modèl Heltec WiFi LoRa 32 V3 e eth pòrt sonque s’as identificat es dus. Cauca «Installar eth firmware» o «Actualizar eth firmware», segontes eth cas. Eth Gateway emplegue era imatge includida. Manten era alimentacion e eth cable USB connectadi enquia qu’eth Gateway confirme qu’era ràdio ei prèsta dempús de reiniciar-se.

<!-- screen:setup-heltec-confirm | Confirmacion deth modèl e deth pòrt abans d’installar eth firmware | Confirma qu’era placa connectada a /dev/ttyUSB0 ei ua Heltec WiFi LoRa 32 V3. Eth Gateway substituirà eth firmware dera placa pera version 1.0.0 e la reiniciarà. -->

Quan eth Gateway confirme qu’era Heltec ei prèsta, cauca «Contunhar tath hilat LoRa». Abans de seleccionar, dar de nauta o recuperar un equip, lie era referéncia imprimida ena Heltec V3 e ena basa LoRa deth nòde. Verifica ena etiqueta o ena ficha deth fabricant que cada ràdio e era sua antena admeten era banda trigada.

<!-- screen:setup-heltec-ready | Heltec prèsta entà configurar eth hilat LoRa | Version installada 1.0.0 · Contunhar tath hilat LoRa -->

### Configurar eth hilat LoRa

> **Important**
>
> EU868 requerís ua Heltec HF e CN470 ua Heltec LF. Entà AS923, verifica era varianta regionau e era referéncia dera basa. Se era referéncia non se pòt liéger o era banda non coincidís, arrèsta eth procès enquia identificar er equip e era antena. Era verificacion per USB non identifique era antena ne era banda. Era confirmacion deth perfil sonque indique qu’era ràdio a acceptat es paramètres. Era pèrta der enlaç, per era soleta, non demòstre cap incompatibilitat.

<!-- screen:setup-radio | Configuracion dera region e era varianta de ràdio LoRa deth Gateway -->

### Iniciar ua installacion naua

Dempús apareish **Hilat LoRa**. En ua installacion naua, selecciona **Region** e **Varianta de Heltec V3 installada** segontes era ràdio, era antena e eth lòc d’usatge. Revisa era frequéncia, er ample de banda, eth factor de dispersion e era poténcia segontes es equips e era normativa locau. Marca **È verificat qu’era antena correspon ad aguesta banda.** e cauca **Contunhar tath Servidor**. Er assistent aplique eth perfil e demore era confirmacion dera ràdio. Se falle, revisa era connexion USB, era banda e es paramètres abans de tornar a sajar.

[Trigar com installar eth Servidor](#chapter-5)

### Restaurar des d’ua còpia de seguretat

En ua restauracion, selecciona era varianta dera ràdio de destinacion, marca **È verificat qu’era antena ei compatibla damb era ràdio installada.** e cauca **Contunhar**. S’utilizarà era configuracion de hilat dera còpia e era banda dera ràdio a d’èster compatibla.

[Restaurar des d'ua còpia de seguretat](#chapter-2)

## 5. Trigar com installar eth Servidor

Entà un Servidor ja installat triga **Vincular-ne un d’existent** e seguís eth apartat [Vincular un Servidor existent](#chapter-6). Entà un de nau, triga **Installar-ne un de nau** e selecciona **Installa en ua maquina virtuau** o **Installa en contenidors**.

Era installacion nativa execute es servicis ena maquina virtuau. Docker les execute en contenidors e Docker Compose n’amasse era configuracion e les inície. Era destinacion necessite Linux compatible, hilat, Python 3, un compde SSH damb accès a `sudo` e espaci entàs donades. Es installadors son orientadi a Ubuntu o Debian damb `apt` e `systemd`. Entà contenidors tanben an d’èster disponibles Docker e Docker Compose. Se Gateway e Servidor empleguen Docker, pòden compartir er òste en projèctes separadi. Entà installar-ne un de nau, consulta er accès SSH deth apartat [Verificar er accès SSH](#chapter-7).

### Installar eth Servidor de manèra nativa

Triga aguesta opcion entà executar es servicis dirèctament en ua maquina virtuau Linux. Per exemple, era installacion fictícia Vega Clara pòt utilizar ua maquina virtuau independenta deth Gateway. Premanís ua maquina compatibla, hilat, espaci e un compde SSH damb accès a sudo. Era installacion nativa deth Servidor non emplegue es imatges de Docker.

1. Triga **Installar-ne un de nau** e **Installa en ua maquina virtuau**.
2. Indica era destinacion, autoriza era clau e verifica era identitat e er accès SSH segontes eth apartat [Verificar er accès SSH](#chapter-7).
3. Configura es certificats e eth compde segontes es apartats [Configurar es certificats](#chapter-8) e [Crear eth compde d'administrator](#chapter-9). Cauca **Crear eth compde e installar**.

En acabar, verifica er estat deth Servidor en resumit. Se se refúse SSH, revisa er usatgèr, era clau autorizada e era emprenta abans de tornar a sajar.

<!-- screen:setup-server | Seleccion dera installacion deth Servidor en ua maquina virtuau -->

### Installar eth Servidor en contenidors

Triga aguesta opcion entà executar es servicis damb Docker Compose. Cau un ordenador Linux compatible damb Docker, Compose, accès SSH damb sudo, hilat e espaci. En exemple de Vega Clara pòt èster un ordenador independent. Se es dus utilizen Docker, Gateway e Servidor pòden compartir ordenador en projèctes separadi.

Se compartisses er òste damb eth Gateway, emplega Compose 2.24.4 o posterior que supòrte `!override`. Entà emplegar era imatge deth Servidor en un aute òste, abans de daurir er assistent repetís aquiu era preparacion de [Docker Compose](../installation/oc-aranes.md#chapter-4) enquia cargar es imatges. Verifica eth paquet entara arquitectura d’aqueth equip. Non inícies un aute Gateway.

Er assistent verifique `/opt/modulinkr-compose/server-image` e era imatge cargada. Se manque eth fichèr, bastís era imatge deth Servidor a compdar deth paquet signat e a de poder accedir ath hilat. S’eth fichèr existís mès non coincidís era version, era arquitectura o er identificador dera imatge, era installacion s’arture sense emplegar ne tornar a bastir era imatge. Revisa eth paquet e era imatge cargada. Non escafes eth fichèr entà forçar era compilacion.

1. Triga **Installar-ne un de nau** e **Installa en contenidors**.
2. Indica era destinacion e verifica era identitat e er accès SSH segontes eth apartat [Verificar er accès SSH](#chapter-7). Verifica tanben Docker e Compose en ordenador.
3. Configura es certificats e eth compde segontes es apartats [Configurar es certificats](#chapter-8) e [Crear eth compde d'administrator](#chapter-9). Cauca **Crear eth compde e installar**.

Verifica eth resultat deth Servidor en resumit. Se se pèrd era connexion, consulta er estat dera installacion abans d’iniciar un aute assag. En installar eth Servidor en contenidors, er assistent installe tanben en òste un servici d’actualizacions pròpri deth Servidor (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Configuracion deth Servidor en contenidors -->

[Resòlver problemes de mesa en marcha](#chapter-12)

## 6. Vincular un Servidor existent

Er administrator a d’auer premanit en Gateway eth perfil protegit especific entà aguesta installacion e aguesta URL. Non se cargue cap de fichèr en assistent. Escriu era URL en **Adreça HTTPS deth Servidor** e cauca **Comprovar era connexion**. Era verificacion valide eth perfil locau, non es credenciaus d’administrator. Continua damb eth certificat deth Gateway en apartat [Configurar es certificats](#chapter-8). Eth certificat deth Servidor se consèrve.

En Vega Clara, dempús de verificar era connexion a d’aparéisher **Perfil de vinculacion comprovat**. Se eth perfil manque o non coincidís, verifica era adreça e demana ara persona responsabla dera installacion que premanisque eth perfil corrècte en Gateway.

<!-- screen:setup-link | Vinculacion d’un Servidor existent -->

## 7. Verificar er accès SSH

1. Entà ua installacion naua emplega **Nòm der ordenador o adreça IP**. Entà ua restauracion, triga **Tipe d’installacion deth Servidor** e emplega **Nòm d’ordenador o adreça IP tà SSH** entar equip de destinacion. Autoriza en compde SSH de destinacion era **Clau publica SSH** que mòstre er assistent. Obtien separadament era emprenta SHA-256 dera clau SSH der òste ena sua consòla o en panèu deth provesidor.
2. Cauca **Verificar era identitat der ordenador**. Se apareish eth dialòg, compara era emprenta mostrada damb era obtenguda per un canau independent. Se apareish **Verificar era emprenta**, cauca eth boton. Introdusís era emprenta independenta en **Emprenta SSH demorada** quan se mòstre eth camp e cauca **Contunhar** sonque se coincidís. Se er òste ja ei de confiança, eth dialòg se pòt ométer. Se era emprenta a cambiat o non coincidís, artura era operacion enquia verificar era identitat.
3. Introdusís **Nòm d’usatgèr SSH** e cauca **Comprovar er accès SSH**. Se se sollicite **Contrasenha de sudo**, introdusís era contrasenha deth compde Linux damb eth que s’installe eth Servidor. Non la confongues damb era contrasenha dera còpia o era der emmagazinatge en hilat. Se instàlles un Servidor nau, contunha damb es certificats deth apartat [Configurar es certificats](#chapter-8). Se restaures, torna ath apartat [Restaurar des d'ua còpia de seguretat](#chapter-2).

Un còp acabada era installacion o restauracion e quan ja non calgue tornar a ensajar, retire deth compde SSH de destinacion sonque era clau publica temporau d’installacion. Conserva es autes claus autorizades.

<!-- screen:setup-ssh | Emprenta dera clau SSH der equip en dialòg de verificacion -->

## 8. Configurar es certificats

Entà HTTPS deth Gateway er assistent aufrís **Generar un certificat locau** o **Importar un certificat**. Verifica era adreça d’accès, que pòt èster ua IPv4 o un nòm DNS valid. Se impòrtes un certificat, balha era cadena PEM, era clau privada e eth certificat dera CA quan calgue. En ua installacion naua configura tanben eth certificat deth Servidor. Sonque eth Servidor aufrís **Eméter damb Let’s Encrypt**, que requerís un domeni public e validacion DNS premanida. Quan se vincule un Servidor existent, eth sòn certificat se conserve e sonque se configure eth deth Gateway.

Verifica que cada certificat cobrís era adreça utilizada e correspon ara sua clau. Cauca **Contunhar tath compde**. Se s’aufrís descargar eth certificat dera CA deth Gateway, s’obten ara fin coma indique eth apartat [Completar era activacion](#chapter-11).

<!-- screen:setup-certificates | Certificats deth Gateway e deth Servidor | HTTPS deth Gateway · TLS deth Servidor · Generar un certificat locau -->

[Crear eth compde d'administrator](#chapter-9)

## 9. Crear eth compde d'administrator

Eth compde que te cau depen de com s’a premanit eth Servidor.

### Iniciar ua installacion naua

En ua installacion naua, en camp **Nòm d’usatgèr** escriu un nòm d’entre 1 e 64 caractèrs. Comença damb ua letra minuscula (`a-z`). Dempús sonque s’admeten `a-z`, `0-9`, punt, jonhent e jonhent baish. Introdusís e confirma ua contrasenha de 12 a 256 caractèrs sense caractèrs de contraròtle. Cauca **Crear eth compde e installar** e seguís eth progrès enquia qu’eth resumit mòstre eth resultat des servicis.

<!-- screen:setup-account | Creacion deth compde d’administrator | Nòm d’usatgèr · Contrasenha · Confirma era contrasenha -->

### Vincular un Servidor existent

Entà un Servidor existent emplega eth compde administrador e cauca **Vincular eth Servidor**. Demora eth resultat dera vinculacion. Se falle o ei incèrt, consulta er estat abans de repetir.

[Configurar era verificacion en dus passi](#chapter-10)

## 10. Configurar era verificacion en dus passi

Ages a man era aplicacion d’autenticacion e un lòc segur entà sauvar es còdis de recuperacion.

### Iniciar ua installacion naua

En ua installacion naua, quan es servicis siguen prèsti, cauca **Configurar era verificacion en dus passi**. Hig eth compde a ua aplicacion d’autenticacion damb eth QR o era clau manuau. Introdusís eth còdi actuau en **Còdi de verificacion** e cauca **Verificar eth còdi**. Se apareish era pantalla de recuperacion, sauva es còdis d’un solet usatge, marca **È sauvat es mèns còdis de recuperacion** e cauca **Contunhar**.

### Vincular un Servidor existent

Quan vincules un Servidor existent, cauca **Verificar er accès**. Introdusís eth compde e era contrasenha se se solliciten e complèta eth dusau factor o era recuperacion qu’indique era pantalla. Se se rebute un còdi, verifica eth compde e era ora deth dispositiu. Sauva eth còdi de recuperacion deth Gateway separat des còdis personaus. Marca **È sauvat eth còdi** e cauca **Acabar era configuracion**.

<!-- screen:setup-two-factor | Camp entà introdusir eth còdi de verificacion en dus passi -->

[Completar era activacion](#chapter-11)

## 11. Completar era activacion

Quan apareish **ModuLinkr ei prèst**, revisa eth resultat. Se apareish **Descargar eth certificat dera CA**, cauca eth boton e installa eth certificat dera CA en depaus de confiança der ordenador o dispositiu des deth quau dauriràs eth Gateway. Verifica qu’eth certificat HTTPS presentat correspón ara adreça deth Gateway.

Cauca **Anar tath Gateway**. Prumèr apareish era benvenguda, que pòs barrar damb **Omet**. Dempús inícia session damb eth compde e eth dusau factor. Se un servici demore pendent o falle, revisa-ne er estat abans de considerar operatiu eth hilat.

<!-- screen:setup-ready | Resum d'activacion e accès ath Gateway -->

[Obtíer era prumèra lectura](../manual/oc-aranes.md#chapter-1)

## 12. Resòlver problemes de mesa en marcha

> **Important**
>
> Verifica er estat abans de repetir ua installacion interrompuda.

### Connexion interrompuda

Se eth navegador pèrd era connexion, era installacion pòt seguir en cors. Recupèra er accès ath Gateway e triga **Verificar er estat** o **Tornar a verificar** abans d’iniciar un aute assag. Se eth Servidor ei disponible, emplega **Repréner era installacion** quan apareish. Cauca **Veir es detalhs** entà consultar era etapa der error e, se ei disponible, **Descargar eth diagnostic**.

### Error d’installacion

Segontes er error, verifica era connexion USB de donades dera ràdio, qu’eth paquet signat sigue complèt e qu’era clau SSH e er accès a `sudo` siguen autorizadi.

### Session caducada

Se s’indique qu’era session de configuracion a caducat, obtien un còdi segontes eth apartat [Obtier eth còdi de configuracion e configurar LoRa](#chapter-4) e torna a desblocar. Verifica er estat abans de repetir ua operacion. Se se mòstre ua clau SSH naua, autoriza-la e verifica er accès segontes eth apartat [Verificar er accès SSH](#chapter-7).
