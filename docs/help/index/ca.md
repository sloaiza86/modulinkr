# Índex de tasques · ModuLinkr 1.0.0

[Idiomes](../README.md)

Fes servir aquest índex per anar a un capítol o consultar les imatges. Els enllaços a les pantalles del Gateway només funcionen des de l’ajuda de ModuLinkr.

[Il·lustracions i captures de pantalla](#illustracions-i-captures-de-pantalla)

## Primers passos

- Abans d’instal·lar el Gateway, [comprova els requisits](../installation/ca.md#1-comprovar-els-requisits).
- Si ja tens l’assistent obert, continua amb la [posada en marxa](#posar-el-sistema-en-marxa).
- Si la xarxa ja funciona, [comprova la primera lectura](../manual/ca.md#1-començar-a-utilitzar-modulinkr).

## Instal·lar el Gateway

- [2. Triar com instal·lar el Gateway](../installation/ca.md#2-triar-com-installar-el-gateway)
  - [Instal·lar el Gateway en un PC amb Linux](../installation/ca.md#installar-el-gateway-en-un-pc-amb-linux). Consulta els requisits i l’índex de versions. Podràs baixar l’instal·lador quan es publiqui.
- [3. Gravar la imatge amb Raspberry Pi Imager](../installation/ca.md#3-preparar-la-raspberry-pi). En gravar la imatge s’esborra tot el contingut de la microSD. Desa abans els fitxers que vulguis conservar.
- [4. Desplegar el Gateway amb Docker Compose](../installation/ca.md#4-desplegar-el-gateway-en-un-contenidor). Necessites un equip amb Docker i accés al port USB de la ràdio.
  - [Preparar l’equip i les variables](../installation/ca.md#preparar-lequip-i-les-variables)
  - [Arrencar i comprovar](../installation/ca.md#arrencar-i-comprovar)
- [5. Connectar la ràdio LoRa](../installation/ca.md#5-connectar-la-ràdio-lora)
- [6. Engegar el Gateway per primer cop](../installation/ca.md#6-engegar-el-gateway-per-primer-cop)
- [7. Obrir l'assistent](../installation/ca.md#7-obrir-lassistent)
- [8. Resoldre problemes d'instal·lació](../installation/ca.md#8-resoldre-problemes-dinstallació)

## Posar el sistema en marxa

- [1. Iniciar una instal·lació nova](../setup/ca.md#1-iniciar-una-installació-nova)
- [2. Restaurar des d'una còpia de seguretat](../setup/ca.md#2-restaurar-des-duna-còpia-de-seguretat). Se substitueixen les dades dels equips que seleccionis.
- [3. Comprovar la connexió del Gateway](../setup/ca.md#3-comprovar-la-connexió-del-gateway)
- [4. Obtenir el codi de configuració](../setup/ca.md#4-obtenir-el-codi-de-configuració)
- [5. Triar com instal·lar el Servidor](../setup/ca.md#5-triar-com-installar-el-servidor)
  - [Instal·lar el Servidor de manera nativa](../setup/ca.md#installar-el-servidor-de-manera-nativa)
  - [Instal·lar el Servidor en contenidors](../setup/ca.md#installar-el-servidor-en-contenidors)
- [6. Vincular un Servidor existent](../setup/ca.md#6-vincular-un-servidor-existent)
- [7. Comprovar l'accés SSH](../setup/ca.md#7-comprovar-laccés-ssh)
- [8. Configurar els certificats](../setup/ca.md#8-configurar-els-certificats)
- [9. Crear el compte d'administrador](../setup/ca.md#9-crear-el-compte-dadministrador)
- [10. Configurar la verificació en dos passos](../setup/ca.md#10-configurar-la-verificació-en-dos-passos)
- [11. Completar l'activació](../setup/ca.md#11-completar-lactivació)
- [12. Resoldre problemes de posada en marxa](../setup/ca.md#12-resoldre-problemes-de-posada-en-marxa)

## Supervisar la xarxa i controlar els equips

- [2. Supervisar la xarxa](../manual/ca.md#2-supervisar-la-xarxa)
- [3. Consultar la topologia i el mapa](../manual/ca.md#3-consultar-la-topologia-i-el-mapa)
- [6. Afegir i configurar nodes](../manual/ca.md#6-afegir-i-configurar-nodes)
  - [Donar d'alta per USB](../manual/ca.md#donar-dalta-per-usb)
  - [Interpretar el LED de l’Atom Lite](../manual/ca.md#interpretar-el-led-de-latom-lite)
- [7. Configurar LoRa i NB-IoT](../manual/ca.md#7-configurar-lora-i-nb-iot)
- [8. Afegir dispositius Modbus](../manual/ca.md#8-afegir-dispositius-modbus)
  - [Connectar el bus](../manual/ca.md#connectar-el-bus)
  - [Definir i comprovar el catàleg](../manual/ca.md#definir-i-comprovar-el-catàleg)
  - [Configurar amb Lirki](../manual/ca.md#configurar-amb-lirki)
- [9. Consultar lectures i fer escriptures](../manual/ca.md#9-consultar-lectures-i-fer-escriptures)
- [10. Consultar dades històriques](../manual/ca.md#10-consultar-dades-històriques)
- [11. Configurar alarmes i notificacions](../manual/ca.md#11-configurar-alarmes-i-notificacions)

## Gestionar els accessos i els serveis

- [4. Configurar el Gateway](../manual/ca.md#4-configurar-el-gateway)
- [5. Administrar el Servidor](../manual/ca.md#5-administrar-el-servidor)
- [13. Administrar usuaris i permisos](../manual/ca.md#13-administrar-usuaris-i-permisos)
- [14. Configurar la seguretat i els certificats](../manual/ca.md#14-configurar-la-seguretat-i-els-certificats)
- [15. Personalitzar ModuLinkr](../manual/ca.md#15-personalitzar-modulinkr)
- [12. Connectar altres eines](../manual/ca.md#12-connectar-altres-eines)
  - [BACnet/IP](../manual/ca.md#bacnetip)
  - [MQTT extern](../manual/ca.md#mqtt-extern)
  - [PostgreSQL de només lectura](../manual/ca.md#postgresql-de-només-lectura)
  - [MCP per a assistents externs](../manual/ca.md#mcp-per-a-assistents-externs)

## Mantenir el sistema i recuperar dades

- [18. Consultar el diagnòstic i les operacions](../manual/ca.md#18-consultar-el-diagnòstic-i-les-operacions)
- [19. Resoldre problemes](../manual/ca.md#19-resoldre-problemes)
  - [No s’obre el Gateway](../manual/ca.md#no-sobre-el-gateway)
  - [Falta l’històric](../manual/ca.md#falta-lhistòric)
  - [No apareix un node](../manual/ca.md#no-apareix-un-node)
  - [Falla una lectura Modbus](../manual/ca.md#falla-una-lectura-modbus)
  - [El navegador no detecta l’Atom per USB](../manual/ca.md#el-navegador-no-detecta-latom-per-usb)
  - [Escriptura sense confirmar](../manual/ca.md#escriptura-sense-confirmar)
  - [No arriba una alerta](../manual/ca.md#no-arriba-una-alerta)
- [16. Actualitzar el sistema i els dispositius](../manual/ca.md#16-actualitzar-el-sistema-i-els-dispositius)
- [17. Crear i restaurar còpies de seguretat](../manual/ca.md#17-crear-i-restaurar-còpies-de-seguretat)
  - [Crear i programar còpies](../manual/ca.md#crear-i-programar-còpies)
  - [Comprovar la còpia d’un node](../manual/ca.md#comprovar-la-còpia-dun-node)
  - [Restaurar el Servidor des d’una sessió](../manual/ca.md#restaurar-el-servidor-des-duna-sessió)
  - [Recuperar el Servidor des de la pantalla d’inici de sessió](../manual/ca.md#recuperar-el-servidor-des-de-la-pantalla-dinici-de-sessió)

## Referència

- [20. Consultar la referència i el glossari](../manual/ca.md#20-consultar-la-referència-i-el-glossari)

## Il·lustracions i captures de pantalla

### 1. Comprovar els requisits

- [Heltec, antena i un cable USB de dades. Opció A amb Raspberry Pi, microSD, lector, adaptador OTG i font d’alimentació. Opció B amb l’amfitrió Docker](../figures/installation/01.svg)

### 3. Preparar la Raspberry Pi

- [Inserció de la microSD a la Raspberry Pi apagada](../figures/installation/02.svg)

### 5. Connectar la ràdio LoRa

- [Vista ampliada de la Heltec girada per mostrar la presa LoRa i la connexió de l’antena](../figures/installation/03.svg)
- [Dues vistes numerades dins de cercles. 1, detall de la figura 03 amb l’antena LoRa a la Heltec girada. 2, adaptador OTG de micro-USB a USB-A femella al port USB de dades de la Raspberry Pi i cable USB-A a USB-C fins a la Heltec](../figures/installation/04.svg)
- [Dues vistes numerades dins de cercles. 1, detall comú de la figura 03 amb l’antena LoRa a la Heltec girada. 2, un cable USB de dades a l’amfitrió físic. Dibuix principal amb USB-A a l’amfitrió i ampliació amb les alternatives USB-A a USB-C i USB-C a USB-C](../figures/installation/06.svg)

### 6. Engegar el Gateway per primer cop

- [La Heltec està connectada a la Raspberry Pi mitjançant OTG. Es connecta la font a PWR IN i després a la presa de corrent. Una pantalla HDMI és opcional si pots verificar l’empremta TLS per un altre canal independent i fiable](../figures/installation/05.svg)

### 7. Obrir l'assistent

- Pantalla inicial de l'assistent amb selecció d'idioma · [Escriptori](../screens/ca/setup-entry.png) · [Mòbil](../screens/ca/setup-entry-mobile.png)

### 1. Iniciar una instal·lació nova

- Selecció d'idioma i opcions per iniciar o restaurar una instal·lació · [Escriptori](../screens/ca/setup-entry.png) · [Mòbil](../screens/ca/setup-entry-mobile.png)

### 2. Restaurar des d'una còpia de seguretat

- Selecció de l’abast i de l’origen de la còpia a l’assistent de recuperació · [Escriptori](../screens/ca/setup-recovery.png) · [Mòbil](../screens/ca/setup-recovery-mobile.png)

### 3. Comprovar la connexió del Gateway

- Adreça i estat de xarxa del Gateway a l'assistent · [Escriptori](../screens/ca/setup-gateway.png) · [Mòbil](../screens/ca/setup-gateway-mobile.png)

### 4. Obtenir el codi de configuració

- Configuració de la regió i la variant de ràdio LoRa del Gateway · [Escriptori](../screens/ca/setup-radio.png) · [Mòbil](../screens/ca/setup-radio-mobile.png)
- [Adreça IP i codi de vuit dígits a l’OLED de la ràdio](../figures/setup/07.ca.svg)

### 5. Triar com instal·lar el Servidor

- Selecció de la instal·lació del Servidor en una màquina virtual · [Escriptori](../screens/ca/setup-server.png) · [Mòbil](../screens/ca/setup-server-mobile.png)
- Configuració del Servidor en contenidors · [Escriptori](../screens/ca/setup-container.png) · [Mòbil](../screens/ca/setup-container-mobile.png)

### 6. Vincular un Servidor existent

- Vinculació d’un Servidor existent · [Escriptori](../screens/ca/setup-link.png) · [Mòbil](../screens/ca/setup-link-mobile.png)

### 7. Comprovar l'accés SSH

- Empremta de la clau SSH de l’equip al diàleg de comprovació · [Escriptori](../screens/ca/setup-ssh.png) · [Mòbil](../screens/ca/setup-ssh-mobile.png)

### 10. Configurar la verificació en dos passos

- Camp per introduir el codi de verificació en dos passos · [Escriptori](../screens/ca/setup-two-factor.png) · [Mòbil](../screens/ca/setup-two-factor-mobile.png)

### 11. Completar l'activació

- Resum d'activació i accés al Gateway · [Escriptori](../screens/ca/setup-ready.png) · [Mòbil](../screens/ca/setup-ready-mobile.png)

### 1. Començar a utilitzar ModuLinkr

- Pantalla d’inici de sessió del Gateway · [Escriptori](../screens/ca/manual-login.png) · [Mòbil](../screens/ca/manual-login-mobile.png)
- Resum de xarxa amb equips, comunicacions i última lectura · [Escriptori](../screens/ca/manual-overview.png) · [Mòbil](../screens/ca/manual-overview-mobile.png)
- Lirki amb consultes suggerides i avís del proveïdor · [Escriptori](../screens/ca/manual-lirki.png) · [Mòbil](../screens/ca/manual-lirki-mobile.png)

### 6. Afegir i configurar nodes

- [Atom Lite, base i antena del node; mòdem, SIM i antena cel·lular addicionals del supernode](../figures/manual/08.svg)
- [Acoblament de l'Atom Lite a la base DTU amb els connectors orientats correctament](../figures/manual/09.svg)
- [Antena LoRa fixada a la base del node](../figures/manual/10.svg)
- [USB de dades de l'Atom connectat a l'ordinador que executa el navegador](../figures/manual/14.svg)
- Pantalla d’alta de node amb l’opció de selecció per USB · [Escriptori](../screens/ca/manual-node-usb.png) · [Mòbil](../screens/ca/manual-node-usb-mobile.png)
- [Ubicació del LED d’estat de l’Atom Lite al node i al supernode](../figures/manual/24.svg)

### 7. Configurar LoRa i NB-IoT

- [Tapa posterior de la U111-B amb tres cargols, gir de la placa, lector interior, tanca OPEN/LOCK i nano-SIM](../figures/manual/11.svg)
- [Antena mòbil exterior connectada al connector SMA de la U111-B tancada](../figures/manual/12.svg)
- [Cable Grove entre NB-IoT 2 Unit i el port de l'Atom Lite, diferenciat del port de la base](../figures/manual/13.svg)

### 8. Afegir dispositius Modbus

- [Entrades de la regleta taronja de quatre pols segons les marques de la base](../figures/manual/15.svg)
- [Preparació del parell A/B i collament vist des de sota, sense girar la regleta](../figures/manual/16.svg)
- [Exemple de sonda de temperatura amb alimentació pròpia i comú de senyal separat](../figures/manual/20.svg)
- [Sonda de temperatura de quatre fils. Aquesta connexió només s’aplica si el fabricant indica que el negatiu d’alimentació de la sonda també serveix com a comú del bus.](../figures/manual/20B.svg)
- [Connexió del comú a GND segons l’alimentació del node, sense mostrar A/B](../figures/manual/18.svg)
- [Terminació entre A i B només on cal](../figures/manual/17.svg)
- [Cadena Modbus amb comú de senyal i terminacions als extrems](../figures/manual/21.svg)
- [Inserció de la regleta sense tensió, amb A/B i el comú connectats (opció USB-C)](../figures/manual/19.svg)
- [Node amb ràdio LoRa, alimentació per USB-C i sonda de temperatura](../figures/manual/22.svg)
- [Node alimentat per la base. La imatge ampliada mostra el negatiu de la font del node unit al comú del bus. El negatiu de la font de la sonda queda separat.](../figures/manual/22B.svg)
- [Supernode amb mòdem, alimentació per USB-C i sonda de temperatura](../figures/manual/23.svg)
- Consola Modbus amb la selecció de la destinació i una consulta preparada · [Escriptori](../screens/ca/manual-modbus.png) · [Mòbil](../screens/ca/manual-modbus-mobile.png)

### 10. Consultar dades històriques

- Històric del vent de l’Estació meteorològica del 14 al 20 de desembre de 2026 · [Escriptori](../screens/ca/manual-history.png) · [Mòbil](../screens/ca/manual-history-mobile.png)

### 11. Configurar alarmes i notificacions

- Alarma de vent activa a Vega Clara · [Escriptori](../screens/ca/manual-alarm.png) · [Mòbil](../screens/ca/manual-alarm-mobile.png)

### 13. Administrar usuaris i permisos

- Llista d’usuaris i accés de la instal·lació · [Escriptori](../screens/ca/manual-users.png) · [Mòbil](../screens/ca/manual-users-mobile.png)

### 16. Actualitzar el sistema i els dispositius

- Estat d’actualització dels components · [Escriptori](../screens/ca/manual-updates.png) · [Mòbil](../screens/ca/manual-updates-mobile.png)

### 17. Crear i restaurar còpies de seguretat

- Pàgina de còpies i recuperació a la configuració · [Escriptori](../screens/ca/manual-backup.png) · [Mòbil](../screens/ca/manual-backup-mobile.png)
- Camp del codi de recuperació del Gateway per restaurar el Servidor · [Escriptori](../screens/ca/manual-recovery.png) · [Mòbil](../screens/ca/manual-recovery-mobile.png)
