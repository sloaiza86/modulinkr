# Índice de tarefas · ModuLinkr 1.0.0

[Idiomas](../README.md)

Usa este índice para cambiar de capítulo e consultar as imaxes. As ligazóns ás pantallas do Gateway só funcionan na axuda de ModuLinkr.

[Ilustracións e capturas de pantalla](#ilustracións-e-capturas-de-pantalla)

## Primeiros pasos

- Antes de instalar o Gateway, [comproba os requisitos](../installation/gl.md#1-comprobar-os-requisitos).
- Se xa tes o asistente aberto, continúa coa [posta en marcha](#poñer-o-sistema-en-marcha).
- Se a rede xa funciona, [comproba a primeira lectura](../manual/gl.md#1-comezar-a-usar-modulinkr).

## Instalar o Gateway

- [2. Escoller como instalar o Gateway](../installation/gl.md#2-escoller-como-instalar-o-gateway)
  - [Instalar o Gateway nun PC con Linux](../installation/gl.md#instalar-o-gateway-nun-pc-con-linux). Consulta os requisitos e o índice de versións. Poderás descargar o instalador cando se publique.
- [3. Gravar a imaxe con Raspberry Pi Imager](../installation/gl.md#3-preparar-a-raspberry-pi). Ao gravar a imaxe bórrase todo o contido da tarxeta microSD. Garda antes os ficheiros que queiras conservar.
- [4. Despregar o Gateway con Docker Compose](../installation/gl.md#4-despregar-o-gateway-nun-contedor). Necesitas un equipo con Docker e acceso ao porto USB da radio.
  - [Preparar o equipo e as variables](../installation/gl.md#preparar-o-equipo-e-as-variables)
  - [Arrincar e comprobar](../installation/gl.md#arrincar-e-comprobar)
- [5. Conectar a radio LoRa](../installation/gl.md#5-conectar-a-radio-lora)
- [6. Acender o Gateway por primeira vez](../installation/gl.md#6-acender-o-gateway-por-primeira-vez)
- [7. Abrir o asistente](../installation/gl.md#7-abrir-o-asistente)
- [8. Resolver problemas de instalación](../installation/gl.md#8-resolver-problemas-de-instalación)

## Poñer o sistema en marcha

- [1. Iniciar unha instalación nova](../setup/gl.md#1-iniciar-unha-instalación-nova)
- [2. Restaurar desde unha copia de seguranza](../setup/gl.md#2-restaurar-desde-unha-copia-de-seguranza). Substitúense os datos dos equipos que selecciones.
- [3. Comprobar a conexión do Gateway](../setup/gl.md#3-comprobar-a-conexión-do-gateway)
- [4. Obter o código de configuración](../setup/gl.md#4-obter-o-código-de-configuración)
- [5. Escoller como instalar o Servidor](../setup/gl.md#5-escoller-como-instalar-o-servidor)
  - [Instalar o Servidor de forma nativa](../setup/gl.md#instalar-o-servidor-de-forma-nativa)
  - [Instalar o Servidor en contedores](../setup/gl.md#instalar-o-servidor-en-contedores)
- [6. Vincular un Servidor existente](../setup/gl.md#6-vincular-un-servidor-existente)
- [7. Comprobar o acceso SSH](../setup/gl.md#7-comprobar-o-acceso-ssh)
- [8. Configurar os certificados](../setup/gl.md#8-configurar-os-certificados)
- [9. Crear a conta de administrador](../setup/gl.md#9-crear-a-conta-de-administrador)
- [10. Configurar a verificación en dous pasos](../setup/gl.md#10-configurar-a-verificación-en-dous-pasos)
- [11. Completar a activación](../setup/gl.md#11-completar-a-activación)
- [12. Resolver problemas de posta en marcha](../setup/gl.md#12-resolver-problemas-de-posta-en-marcha)

## Supervisar a rede e controlar os equipos

- [2. Supervisar a rede](../manual/gl.md#2-supervisar-a-rede)
- [3. Consultar a topoloxía e o mapa](../manual/gl.md#3-consultar-a-topoloxía-e-o-mapa)
- [6. Engadir e configurar nodos](../manual/gl.md#6-engadir-e-configurar-nodos)
  - [Dar de alta por USB](../manual/gl.md#dar-de-alta-por-usb)
  - [Interpretar o LED do Atom Lite](../manual/gl.md#interpretar-o-led-do-atom-lite)
- [7. Configurar LoRa e NB-IoT](../manual/gl.md#7-configurar-lora-e-nb-iot)
- [8. Engadir dispositivos Modbus](../manual/gl.md#8-engadir-dispositivos-modbus)
  - [Conectar o bus](../manual/gl.md#conectar-o-bus)
  - [Definir e comprobar o catálogo](../manual/gl.md#definir-e-comprobar-o-catálogo)
  - [Configurar con Lirki](../manual/gl.md#configurar-con-lirki)
- [9. Consultar lecturas e facer escrituras](../manual/gl.md#9-consultar-lecturas-e-facer-escrituras)
- [10. Consultar datos históricos](../manual/gl.md#10-consultar-datos-históricos)
- [11. Configurar alarmas e notificacións](../manual/gl.md#11-configurar-alarmas-e-notificacións)

## Xestionar o acceso e os servizos

- [4. Configurar o Gateway](../manual/gl.md#4-configurar-o-gateway)
- [5. Administrar o Servidor](../manual/gl.md#5-administrar-o-servidor)
- [13. Administrar usuarios e permisos](../manual/gl.md#13-administrar-usuarios-e-permisos)
- [14. Configurar a seguridade e os certificados](../manual/gl.md#14-configurar-a-seguridade-e-os-certificados)
- [15. Personalizar ModuLinkr](../manual/gl.md#15-personalizar-modulinkr)
- [12. Conectar outras ferramentas](../manual/gl.md#12-conectar-outras-ferramentas)
  - [BACnet/IP](../manual/gl.md#bacnetip)
  - [MQTT externo](../manual/gl.md#mqtt-externo)
  - [PostgreSQL de só lectura](../manual/gl.md#postgresql-de-só-lectura)
  - [MCP para asistentes externos](../manual/gl.md#mcp-para-asistentes-externos)

## Manter o sistema e recuperar datos

- [18. Consultar o diagnóstico e as operacións](../manual/gl.md#18-consultar-o-diagnóstico-e-as-operacións)
- [19. Resolver problemas](../manual/gl.md#19-resolver-problemas)
  - [Non abre o Gateway](../manual/gl.md#non-abre-o-gateway)
  - [Falta o histórico](../manual/gl.md#falta-o-histórico)
  - [Non aparece un nodo](../manual/gl.md#non-aparece-un-nodo)
  - [Falla unha lectura Modbus](../manual/gl.md#falla-unha-lectura-modbus)
  - [O navegador non detecta o Atom por USB](../manual/gl.md#o-navegador-non-detecta-o-atom-por-usb)
  - [Escritura sen confirmar](../manual/gl.md#escritura-sen-confirmar)
  - [Non chega unha alerta](../manual/gl.md#non-chega-unha-alerta)
- [16. Actualizar o sistema e os dispositivos](../manual/gl.md#16-actualizar-o-sistema-e-os-dispositivos)
- [17. Crear e restaurar copias de seguranza](../manual/gl.md#17-crear-e-restaurar-copias-de-seguranza)
  - [Crear e programar copias](../manual/gl.md#crear-e-programar-copias)
  - [Comprobar a copia dun nodo](../manual/gl.md#comprobar-a-copia-dun-nodo)
  - [Restaurar o Servidor desde unha sesión](../manual/gl.md#restaurar-o-servidor-desde-unha-sesión)
  - [Recuperar o Servidor desde a pantalla de inicio de sesión](../manual/gl.md#recuperar-o-servidor-desde-a-pantalla-de-inicio-de-sesión)

## Referencia

- [20. Consultar a referencia e o glosario](../manual/gl.md#20-consultar-a-referencia-e-o-glosario)

## Ilustracións e capturas de pantalla

### 1. Comprobar os requisitos

- [Heltec, antena e un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG e fonte de alimentación. Opción B co anfitrión Docker](../figures/installation/01.svg)

### 3. Preparar a Raspberry Pi

- [Inserción da microSD na Raspberry Pi apagada](../figures/installation/02.svg)

### 5. Conectar a radio LoRa

- [Vista ampliada da Heltec virada para mostrar a toma LoRa e a conexión da antena](../figures/installation/03.svg)
- [Dúas vistas numeradas dentro de círculos. 1, detalle da figura 03 coa antena LoRa na Heltec virada. 2, adaptador OTG de micro-USB a USB-A femia no porto USB de datos da Raspberry Pi e cable USB-A a USB-C ata a Heltec](../figures/installation/04.svg)
- [Dúas vistas numeradas dentro de círculos. 1, detalle común da figura 03 coa antena LoRa na Heltec virada. 2, un cable USB de datos ao anfitrión físico. Debuxo principal con USB-A no anfitrión e ampliación coas alternativas USB-A a USB-C e USB-C a USB-C](../figures/installation/06.svg)

### 6. Acender o Gateway por primeira vez

- [A Heltec está conectada á Raspberry Pi mediante OTG. Conéctase a fonte a PWR IN e despois á toma de corrente. Unha pantalla HDMI é opcional se podes verificar a pegada TLS por outra canle independente e fiable](../figures/installation/05.svg)

### 7. Abrir o asistente

- Pantalla inicial do asistente coa selección de idioma · [Escritorio](../screens/gl/setup-entry.png) · [Móbil](../screens/gl/setup-entry-mobile.png)

### 1. Iniciar unha instalación nova

- Selección de idioma e opcións para iniciar ou restaurar unha instalación · [Escritorio](../screens/gl/setup-entry.png) · [Móbil](../screens/gl/setup-entry-mobile.png)

### 2. Restaurar desde unha copia de seguranza

- Selección do alcance e da orixe da copia no asistente de recuperación · [Escritorio](../screens/gl/setup-recovery.png) · [Móbil](../screens/gl/setup-recovery-mobile.png)

### 3. Comprobar a conexión do Gateway

- Enderezo e estado de rede do Gateway no asistente · [Escritorio](../screens/gl/setup-gateway.png) · [Móbil](../screens/gl/setup-gateway-mobile.png)

### 4. Obter o código de configuración

- Configuración da rexión e da variante de radio LoRa do Gateway · [Escritorio](../screens/gl/setup-radio.png) · [Móbil](../screens/gl/setup-radio-mobile.png)
- [Enderezo IP e código de oito díxitos na OLED da radio](../figures/setup/07.gl.svg)

### 5. Escoller como instalar o Servidor

- Selección da instalación do Servidor nunha máquina virtual · [Escritorio](../screens/gl/setup-server.png) · [Móbil](../screens/gl/setup-server-mobile.png)
- Configuración do Servidor en contedores · [Escritorio](../screens/gl/setup-container.png) · [Móbil](../screens/gl/setup-container-mobile.png)

### 6. Vincular un Servidor existente

- Vinculación dun Servidor existente · [Escritorio](../screens/gl/setup-link.png) · [Móbil](../screens/gl/setup-link-mobile.png)

### 7. Comprobar o acceso SSH

- Pegada da chave SSH do equipo no diálogo de comprobación · [Escritorio](../screens/gl/setup-ssh.png) · [Móbil](../screens/gl/setup-ssh-mobile.png)

### 10. Configurar a verificación en dous pasos

- Campo para introducir o código de verificación en dous pasos · [Escritorio](../screens/gl/setup-two-factor.png) · [Móbil](../screens/gl/setup-two-factor-mobile.png)

### 11. Completar a activación

- Resumo de activación e acceso ao Gateway · [Escritorio](../screens/gl/setup-ready.png) · [Móbil](../screens/gl/setup-ready-mobile.png)

### 1. Comezar a usar ModuLinkr

- Pantalla de inicio de sesión do Gateway · [Escritorio](../screens/gl/manual-login.png) · [Móbil](../screens/gl/manual-login-mobile.png)
- Resumo da rede con equipos, comunicacións e última lectura · [Escritorio](../screens/gl/manual-overview.png) · [Móbil](../screens/gl/manual-overview-mobile.png)
- Lirki con consultas suxeridas e aviso do provedor · [Escritorio](../screens/gl/manual-lirki.png) · [Móbil](../screens/gl/manual-lirki-mobile.png)

### 6. Engadir e configurar nodos

- [Atom Lite, base e antena do nodo; módem, SIM e antena móbil adicionais do supernodo](../figures/manual/08.svg)
- [Acoplamento do Atom Lite á base DTU cos conectores orientados correctamente](../figures/manual/09.svg)
- [Antena LoRa fixada á base do nodo](../figures/manual/10.svg)
- [USB de datos do Atom conectado ao ordenador que executa o navegador](../figures/manual/14.svg)
- Pantalla de alta de nodo coa opción de selección por USB · [Escritorio](../screens/gl/manual-node-usb.png) · [Móbil](../screens/gl/manual-node-usb-mobile.png)
- [Localización do LED de estado do Atom Lite no nodo e no supernodo](../figures/manual/24.svg)

### 7. Configurar LoRa e NB-IoT

- [Tapa traseira da U111-B con tres parafusos, xiro da placa, lector interior, presilla OPEN/LOCK e nano-SIM](../figures/manual/11.svg)
- [Antena móbil exterior conectada ao conector SMA da U111-B pechada](../figures/manual/12.svg)
- [Cable Grove entre NB-IoT 2 Unit e o porto do Atom Lite, distinto do porto da base](../figures/manual/13.svg)

### 8. Engadir dispositivos Modbus

- [Entradas da regreta laranxa de catro polos segundo as marcas da base](../figures/manual/15.svg)
- [Preparación do par A/B e aperta vista desde abaixo, sen xirar a regreta](../figures/manual/16.svg)
- [Exemplo de sonda de temperatura con alimentación propia e común de sinal separado](../figures/manual/20.svg)
- [Sonda de temperatura de catro fíos. Esta conexión só se aplica se o fabricante indica que o negativo de alimentación da sonda tamén serve como común do bus.](../figures/manual/20B.svg)
- [Conexión do común a GND segundo a alimentación do nodo, sen mostrar A/B](../figures/manual/18.svg)
- [Terminación entre A e B só onde se precisa](../figures/manual/17.svg)
- [Cadea Modbus con común de sinal e terminacións nos extremos](../figures/manual/21.svg)
- [Inserción da regreta sen tensión, con A/B e o común conectados (opción USB-C)](../figures/manual/19.svg)
- [Nodo con radio LoRa, alimentación por USB-C e sonda de temperatura](../figures/manual/22.svg)
- [Nodo alimentado pola base. A ampliación mostra o negativo da fonte do nodo unido ao común do bus. O negativo da fonte da sonda queda separado.](../figures/manual/22B.svg)
- [Supernodo con módem, alimentación por USB-C e sonda de temperatura](../figures/manual/23.svg)
- Consola Modbus coa selección do destino e unha consulta preparada · [Escritorio](../screens/gl/manual-modbus.png) · [Móbil](../screens/gl/manual-modbus-mobile.png)

### 10. Consultar datos históricos

- Histórico do vento da Estación meteorolóxica do 14 ao 20 de decembro de 2026 · [Escritorio](../screens/gl/manual-history.png) · [Móbil](../screens/gl/manual-history-mobile.png)

### 11. Configurar alarmas e notificacións

- Alarma de vento activa en Vega Clara · [Escritorio](../screens/gl/manual-alarm.png) · [Móbil](../screens/gl/manual-alarm-mobile.png)

### 13. Administrar usuarios e permisos

- Lista de usuarios e acceso da instalación · [Escritorio](../screens/gl/manual-users.png) · [Móbil](../screens/gl/manual-users-mobile.png)

### 16. Actualizar o sistema e os dispositivos

- Estado de actualización dos compoñentes · [Escritorio](../screens/gl/manual-updates.png) · [Móbil](../screens/gl/manual-updates-mobile.png)

### 17. Crear e restaurar copias de seguranza

- Páxina de copias e recuperación na configuración · [Escritorio](../screens/gl/manual-backup.png) · [Móbil](../screens/gl/manual-backup-mobile.png)
- Campo do código de recuperación do Gateway para restaurar o Servidor · [Escritorio](../screens/gl/manual-recovery.png) · [Móbil](../screens/gl/manual-recovery-mobile.png)
