# Índice de tareas · ModuLinkr 1.0.0

[Idiomas](../README.md)

En esta edición, usa el índice para ir a cada capítulo y ver las imágenes. Los enlaces a las pantallas del Gateway solo funcionan desde la ayuda de ModuLinkr.

[Ilustraciones y capturas de pantalla](#ilustraciones-y-capturas-de-pantalla)

## Primeros pasos

- Antes de instalar el Gateway, [comprueba los requisitos](../installation/es.md#1-comprobar-los-requisitos).
- Si ya ves el asistente, continúa con la [puesta en marcha](#poner-en-marcha-el-sistema).
- Si la red ya está en servicio, [comprueba la primera lectura](../manual/es.md#1-empezar-a-usar-modulinkr).

## Instalar el Gateway

- [2. Elegir cómo instalar el Gateway](../installation/es.md#2-elegir-cómo-instalar-el-gateway)
  - [Instalar el Gateway en un PC con Linux](../installation/es.md#instalar-el-gateway-en-un-pc-con-linux). Consulta los requisitos y el índice de versiones. El instalador podrá descargarse cuando se publique.
- [3. Grabar la imagen con Raspberry Pi Imager](../installation/es.md#3-preparar-la-raspberry-pi). Al grabar la imagen se borra todo el contenido de la microSD. Guarda primero los archivos que quieras conservar.
- [4. Desplegar el Gateway con Docker Compose](../installation/es.md#4-desplegar-el-gateway-en-un-contenedor). Necesitas un equipo con Docker y acceso al puerto USB de la radio.
  - [Preparar el equipo y las variables](../installation/es.md#preparar-el-equipo-y-las-variables)
  - [Arrancar y comprobar](../installation/es.md#arrancar-y-comprobar)
- [5. Conectar la radio LoRa](../installation/es.md#5-conectar-la-radio-lora)
- [6. Encender el Gateway por primera vez](../installation/es.md#6-encender-el-gateway-por-primera-vez)
- [7. Abrir el asistente](../installation/es.md#7-abrir-el-asistente)
- [8. Resolver problemas de instalación](../installation/es.md#8-resolver-problemas-de-instalación)

## Poner en marcha el sistema

- [1. Iniciar una instalación nueva](../setup/es.md#1-iniciar-una-instalación-nueva)
- [2. Restaurar desde una copia de seguridad](../setup/es.md#2-restaurar-desde-una-copia-de-seguridad). Se reemplazan los datos de los equipos que selecciones.
- [3. Comprobar la conexión del Gateway](../setup/es.md#3-comprobar-la-conexión-del-gateway)
- [4. Obtener el código de configuración](../setup/es.md#4-obtener-el-código-de-configuración)
- [5. Elegir cómo instalar el Servidor](../setup/es.md#5-elegir-cómo-instalar-el-servidor)
  - [Instalar el Servidor de forma nativa](../setup/es.md#instalar-el-servidor-de-forma-nativa)
  - [Instalar el Servidor en contenedores](../setup/es.md#instalar-el-servidor-en-contenedores)
- [6. Vincular un Servidor existente](../setup/es.md#6-vincular-un-servidor-existente)
- [7. Comprobar el acceso SSH](../setup/es.md#7-comprobar-el-acceso-ssh)
- [8. Configurar los certificados](../setup/es.md#8-configurar-los-certificados)
- [9. Crear la cuenta de administrador](../setup/es.md#9-crear-la-cuenta-de-administrador)
- [10. Configurar la verificación en dos pasos](../setup/es.md#10-configurar-la-verificación-en-dos-pasos)
- [11. Completar la activación](../setup/es.md#11-completar-la-activación)
- [12. Resolver problemas de puesta en marcha](../setup/es.md#12-resolver-problemas-de-puesta-en-marcha)

## Supervisar la red y operar los equipos

- [2. Supervisar la red](../manual/es.md#2-supervisar-la-red)
- [3. Consultar la topología y el mapa](../manual/es.md#3-consultar-la-topología-y-el-mapa)
- [6. Añadir y configurar nodos](../manual/es.md#6-añadir-y-configurar-nodos)
  - [Dar de alta por USB](../manual/es.md#dar-de-alta-por-usb)
  - [Interpretar el LED del Atom Lite](../manual/es.md#interpretar-el-led-del-atom-lite)
- [7. Configurar LoRa y NB-IoT](../manual/es.md#7-configurar-lora-y-nb-iot)
- [8. Añadir dispositivos Modbus](../manual/es.md#8-añadir-dispositivos-modbus)
  - [Conectar el bus](../manual/es.md#conectar-el-bus)
  - [Definir y comprobar el catálogo](../manual/es.md#definir-y-comprobar-el-catálogo)
  - [Configurar con Lirki](../manual/es.md#configurar-con-lirki)
- [9. Consultar lecturas y realizar escrituras](../manual/es.md#9-consultar-lecturas-y-realizar-escrituras)
- [10. Consultar datos históricos](../manual/es.md#10-consultar-datos-históricos)
- [11. Configurar alarmas y notificaciones](../manual/es.md#11-configurar-alarmas-y-notificaciones)

## Administrar el acceso y los servicios

- [4. Configurar el Gateway](../manual/es.md#4-configurar-el-gateway)
- [5. Administrar el Servidor](../manual/es.md#5-administrar-el-servidor)
- [13. Administrar usuarios y permisos](../manual/es.md#13-administrar-usuarios-y-permisos)
- [14. Configurar la seguridad y los certificados](../manual/es.md#14-configurar-la-seguridad-y-los-certificados)
- [15. Personalizar ModuLinkr](../manual/es.md#15-personalizar-modulinkr)
- [12. Conectar otras herramientas](../manual/es.md#12-conectar-otras-herramientas)
  - [BACnet/IP](../manual/es.md#bacnetip)
  - [MQTT externo](../manual/es.md#mqtt-externo)
  - [PostgreSQL de solo lectura](../manual/es.md#postgresql-de-solo-lectura)
  - [MCP para asistentes externos](../manual/es.md#mcp-para-asistentes-externos)

## Mantener el sistema y recuperar datos

- [18. Consultar el diagnóstico y las operaciones](../manual/es.md#18-consultar-el-diagnóstico-y-las-operaciones)
- [19. Solucionar problemas](../manual/es.md#19-solucionar-problemas)
  - [No se abre el Gateway](../manual/es.md#no-se-abre-el-gateway)
  - [Falta el histórico](../manual/es.md#falta-el-histórico)
  - [No aparece un nodo](../manual/es.md#no-aparece-un-nodo)
  - [Falla una lectura Modbus](../manual/es.md#falla-una-lectura-modbus)
  - [El navegador no detecta el Atom por USB](../manual/es.md#el-navegador-no-detecta-el-atom-por-usb)
  - [Escritura sin confirmar](../manual/es.md#escritura-sin-confirmar)
  - [No llega una alerta](../manual/es.md#no-llega-una-alerta)
- [16. Actualizar el sistema y los dispositivos](../manual/es.md#16-actualizar-el-sistema-y-los-dispositivos)
- [17. Crear y restaurar copias de seguridad](../manual/es.md#17-crear-y-restaurar-copias-de-seguridad)
  - [Crear y programar copias](../manual/es.md#crear-y-programar-copias)
  - [Comprobar la copia de un nodo](../manual/es.md#comprobar-la-copia-de-un-nodo)
  - [Restaurar el Servidor desde una sesión](../manual/es.md#restaurar-el-servidor-desde-una-sesión)
  - [Recuperar el Servidor desde la pantalla de inicio de sesión](../manual/es.md#recuperar-el-servidor-desde-la-pantalla-de-inicio-de-sesión)

## Referencia

- [20. Consultar la referencia y el glosario](../manual/es.md#20-consultar-la-referencia-y-el-glosario)

## Ilustraciones y capturas de pantalla

### 1. Comprobar los requisitos

- [Heltec, antena y un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG y fuente de alimentación. Opción B con el anfitrión Docker](../figures/installation/01.svg)

### 3. Preparar la Raspberry Pi

- [Inserción de la microSD en la Raspberry Pi apagada](../figures/installation/02.svg)

### 5. Conectar la radio LoRa

- [Vista ampliada de la Heltec girada para mostrar la toma LoRa y la conexión de su antena](../figures/installation/03.svg)
- [Dos vistas numeradas dentro de círculos. 1, detalle de la figura 03 con la antena LoRa en la Heltec girada. 2, adaptador OTG de micro-USB a USB-A hembra en el puerto USB de datos de la Raspberry Pi y cable USB-A a USB-C hasta la Heltec](../figures/installation/04.svg)
- [Dos vistas numeradas dentro de círculos. 1, detalle común de la figura 03 con la antena LoRa en la Heltec girada. 2, un cable USB de datos al anfitrión físico. Dibujo principal con USB-A en el anfitrión y ampliación con las alternativas USB-A a USB-C y USB-C a USB-C](../figures/installation/06.svg)

### 6. Encender el Gateway por primera vez

- [La Heltec está conectada a la Raspberry Pi mediante OTG. Se conecta la fuente a PWR IN y después a la toma de corriente. Una pantalla HDMI es opcional si puedes verificar la huella TLS por otro canal independiente y fiable](../figures/installation/05.svg)

### 7. Abrir el asistente

- Pantalla inicial del asistente con selección de idioma · [Escritorio](../screens/es/setup-entry.png) · [Móvil](../screens/es/setup-entry-mobile.png)

### 1. Iniciar una instalación nueva

- Selección de idioma e inicio de una instalación nueva o restauración · [Escritorio](../screens/es/setup-entry.png) · [Móvil](../screens/es/setup-entry-mobile.png)

### 2. Restaurar desde una copia de seguridad

- Selección del alcance y del origen de la copia en el asistente de recuperación · [Escritorio](../screens/es/setup-recovery.png) · [Móvil](../screens/es/setup-recovery-mobile.png)

### 3. Comprobar la conexión del Gateway

- Estado de red y dirección del Gateway en el asistente · [Escritorio](../screens/es/setup-gateway.png) · [Móvil](../screens/es/setup-gateway-mobile.png)

### 4. Obtener el código de configuración

- Configuración de región y variante de radio LoRa del Gateway · [Escritorio](../screens/es/setup-radio.png) · [Móvil](../screens/es/setup-radio-mobile.png)
- [Dirección IP y código de ocho dígitos en la OLED de la radio](../figures/setup/07.es.svg)

### 5. Elegir cómo instalar el Servidor

- Selección de instalación del Servidor en una máquina virtual · [Escritorio](../screens/es/setup-server.png) · [Móvil](../screens/es/setup-server-mobile.png)
- Configuración del Servidor en contenedores · [Escritorio](../screens/es/setup-container.png) · [Móvil](../screens/es/setup-container-mobile.png)

### 6. Vincular un Servidor existente

- Vinculación de un Servidor existente · [Escritorio](../screens/es/setup-link.png) · [Móvil](../screens/es/setup-link-mobile.png)

### 7. Comprobar el acceso SSH

- Huella de la clave SSH del equipo en el diálogo de comprobación · [Escritorio](../screens/es/setup-ssh.png) · [Móvil](../screens/es/setup-ssh-mobile.png)

### 10. Configurar la verificación en dos pasos

- Campo para introducir el código de verificación en dos pasos · [Escritorio](../screens/es/setup-two-factor.png) · [Móvil](../screens/es/setup-two-factor-mobile.png)

### 11. Completar la activación

- Resumen de activación y acceso al Gateway · [Escritorio](../screens/es/setup-ready.png) · [Móvil](../screens/es/setup-ready-mobile.png)

### 1. Empezar a usar ModuLinkr

- Pantalla de inicio de sesión del Gateway · [Escritorio](../screens/es/manual-login.png) · [Móvil](../screens/es/manual-login-mobile.png)
- Resumen de red con equipos, comunicaciones y última lectura · [Escritorio](../screens/es/manual-overview.png) · [Móvil](../screens/es/manual-overview-mobile.png)
- Lirki con consultas sugeridas y aviso del proveedor · [Escritorio](../screens/es/manual-lirki.png) · [Móvil](../screens/es/manual-lirki-mobile.png)

### 6. Añadir y configurar nodos

- [Atom Lite, base y antena del nodo; módem, SIM y antena celular adicionales del supernodo](../figures/manual/08.svg)
- [Acoplamiento del Atom Lite a la base DTU según la orientación de sus conectores](../figures/manual/09.svg)
- [Antena LoRa fijada a la base del nodo](../figures/manual/10.svg)
- [USB de datos del Atom conectado al ordenador que ejecuta el navegador](../figures/manual/14.svg)
- Pantalla de alta de nodo con la opción de selección por USB · [Escritorio](../screens/es/manual-node-usb.png) · [Móvil](../screens/es/manual-node-usb-mobile.png)
- [Ubicación del LED de estado del Atom Lite en el nodo y el supernodo](../figures/manual/24.svg)

### 7. Configurar LoRa y NB-IoT

- [Tapa trasera del U111-B con tres tornillos, giro de la placa, lector interior, presilla OPEN/LOCK y nano-SIM](../figures/manual/11.svg)
- [Antena celular exterior conectada al conector SMA del U111-B cerrado](../figures/manual/12.svg)
- [Cable Grove entre NB-IoT 2 Unit y el puerto del Atom Lite, diferenciado del puerto de la base](../figures/manual/13.svg)

### 8. Añadir dispositivos Modbus

- [Entradas de la bornera naranja de cuatro polos, identificadas por las marcas de la base](../figures/manual/15.svg)
- [Preparación del par A/B y apriete visto desde abajo, sin girar la bornera](../figures/manual/16.svg)
- [Ejemplo de sonda de temperatura con alimentación propia y común de señal separado](../figures/manual/20.svg)
- [Sonda de temperatura de cuatro hilos. Esta conexión solo se aplica si el fabricante indica que el negativo de alimentación de la sonda también sirve como común del bus.](../figures/manual/20B.svg)
- [Conexión del común a GND según la alimentación del nodo, sin mostrar A/B](../figures/manual/18.svg)
- [Terminación entre A y B en el extremo que la necesita](../figures/manual/17.svg)
- [Bus en cadena con común de señal y terminación en ambos extremos](../figures/manual/21.svg)
- [Inserción de la bornera sin tensión, con A/B y el común conectados (opción USB-C)](../figures/manual/19.svg)
- [Nodo con radio LoRa, alimentación por USB-C y sonda de temperatura](../figures/manual/22.svg)
- [Nodo alimentado por la base. La ampliación muestra el negativo de la fuente del nodo unido al común del bus. El negativo de la fuente de la sonda queda separado.](../figures/manual/22B.svg)
- [Supernodo con módem, alimentación por USB-C y sonda de temperatura](../figures/manual/23.svg)
- Consola Modbus con la selección del destino y una consulta preparada · [Escritorio](../screens/es/manual-modbus.png) · [Móvil](../screens/es/manual-modbus-mobile.png)

### 10. Consultar datos históricos

- Histórico del viento de la Estación meteorológica del 14 al 20 de diciembre de 2026 · [Escritorio](../screens/es/manual-history.png) · [Móvil](../screens/es/manual-history-mobile.png)

### 11. Configurar alarmas y notificaciones

- Alarma de viento activa en Vega Clara · [Escritorio](../screens/es/manual-alarm.png) · [Móvil](../screens/es/manual-alarm-mobile.png)

### 13. Administrar usuarios y permisos

- Lista de usuarios y acceso de la instalación · [Escritorio](../screens/es/manual-users.png) · [Móvil](../screens/es/manual-users-mobile.png)

### 16. Actualizar el sistema y los dispositivos

- Estado de actualización de los componentes · [Escritorio](../screens/es/manual-updates.png) · [Móvil](../screens/es/manual-updates-mobile.png)

### 17. Crear y restaurar copias de seguridad

- Página de copias y recuperación en la configuración · [Escritorio](../screens/es/manual-backup.png) · [Móvil](../screens/es/manual-backup-mobile.png)
- Campo del código de recuperación del Gateway para restaurar el Servidor · [Escritorio](../screens/es/manual-recovery.png) · [Móvil](../screens/es/manual-recovery-mobile.png)
