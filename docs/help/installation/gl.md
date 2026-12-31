# Instalación do Gateway ModuLinkr

Prepara o Gateway nunha Raspberry Pi, nun PC con Linux ou con Docker Compose e abre o asistente de posta en marcha.

## 1. Comprobar os requisitos

Prepara o equipo, a radio LoRa compatible e a súa antena. Comproba que tes acceso á rede.

Para Raspberry Pi Zero 2 W precísanse unha microSD, un lector para o ordenador, unha fonte de alimentación adecuada para a Pi, un adaptador OTG de micro-USB a USB-A femia e un único cable de datos USB-A a USB-C. Se tamén precisas un adaptador Ethernet USB, un teclado ou outros periféricos, fai falta un concentrador OTG con portos suficientes para todos no canto do adaptador simple.

Para o contedor cómpre un anfitrión con Docker e Docker Compose, alimentación adecuada para o anfitrión, acceso ao terminal e ao dispositivo USB, e un cable USB de datos adecuado para a radio.

Se a OLED da Heltec non amosa o código de configuración, precisarás unha pantalla HDMI para lelo na consola da Raspberry Pi. Tena á man se a radio aínda non ten o firmware de ModuLinkr. Para a Zero 2 W precisas un cable ou adaptador de mini HDMI a HDMI. Tamén necesitarás a consola se non dispós doutra fonte independente e fiable para comprobar a pegada TLS do Gateway.

As imaxes e os paquetes de instalación aínda non están dispoñibles para a descarga pública. Cando se publiquen, escolle no [índice de versións de ModuLinkr](https://github.com/sloaiza86/modulinkr/releases) o ficheiro axeitado para o teu equipo.

- PC con Linux · `gateway-linux.tar.gz`
- Raspberry Pi · `modulinkr-gateway.img.xz`, `imager.json`
- Docker Compose en Linux · `compose-amd64.tar.gz`, `compose-arm64.tar.gz`. Escolle o paquete que corresponda á arquitectura do anfitrión.

O ficheiro `nodes.tar.gz` contén o firmware dos nodos. Non cómpre descargar `lora-radio.bin` por separado. O asistente usa a imaxe de firmware da Heltec incluída no Gateway.

**Verificar os ficheiros antes de usalos**

Descarga tamén `SHA256SUMS` e `SHA256SUMS.sig` da mesma versión. Obtén a chave pública Ed25519 do catálogo, `update-catalog.pub`, por unha canle de confianza independente da descarga. A chave `firmware-release.pem` é para os nodos e non serve para verificar esta lista.

Garda os ficheiros e a chave nun directorio baleiro. Abre nese directorio un terminal Linux con OpenSSL 3 ou posterior e verifica primeiro a sinatura da lista.

```bash
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
  -in SHA256SUMS -sigfile SHA256SUMS.sig
```

Continúa só se OpenSSL confirma que a sinatura é válida. Comproba despois cada ficheiro descargado coa entrada correspondente da lista. Este exemplo verifica o paquete de Linux.

```bash
entry=$(awk '$2 == "gateway-linux.tar.gz"' SHA256SUMS)
test -n "$entry" && printf '%s\n' "$entry" | LC_ALL=C sha256sum -c -
```

Substitúe `gateway-linux.tar.gz` polo nome exacto de cada ficheiro. Para a Raspberry Pi, comproba por separado a imaxe e o catálogo. Debe aparecer o nome do ficheiro seguido de `OK`. Se falta a chave, a sinatura ou a entrada, se o comando non mostra ningún resultado ou se falla algunha comprobación, detente. Non extraías nin uses o ficheiro.

O Gateway usa unha [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) con SX1262. Antes de conectala, comproba o modelo, a revisión e a banda. Escolle unha variante e unha antena compatibles cos nodos e coa normativa local.

<!-- figure:01 | Heltec, antena e un cable USB de datos. Opción A con Raspberry Pi, microSD, lector, adaptador OTG e fonte de alimentación. Opción B co anfitrión Docker -->

Antes de seleccionar, dar de alta ou recuperar un equipo, le a referencia impresa na Heltec V3 e na base LoRa do nodo. Comproba na etiqueta ou na ficha do fabricante que cada radio e a súa antena admiten a banda escollida.

EU868 require unha Heltec HF e CN470 unha Heltec LF. Para AS923, comproba a variante rexional e a referencia da base. Se a referencia é ilexible ou a banda non coincide, detén o proceso ata identificar o equipo e a antena.

A confirmación só indica que a radio aceptou os parámetros: non identifica a antena nin demostra que a variante física sexa correcta. Unha perda de ligazón en servizo non demostra por si soa unha incompatibilidade.

O catálogo de Imager enumera Raspberry Pi 5, Pi 4, Pi 3 e Zero 2 W. A presenza no catálogo non acredita probas físicas de todos os modelos. O cableado e a alimentación ilustrados usan a Zero 2 W como exemplo. Noutro modelo, consulta os portos e a fonte antes de conectar a radio. Non deas por feito que precisa o adaptador OTG ou o porto PWR IN da Zero 2 W.

## 2. Escoller como instalar o Gateway

Se escolles Raspberry Pi, prepara a tarxeta no capítulo 3, conecta a radio sen alimentación como indica o capítulo 5 e continúa no 6. Se escolles contedor, segue o capítulo 4, que inclúe a conexión da radio, e continúa no 6. O capítulo 5 amplía os detalles da conexión física. Conecta sempre a antena antes de alimentar a radio.

A radio permanece conectada ao Gateway. O navegador pode funcionar noutro ordenador da mesma rede.

Escolle a imaxe se vas dedicar unha Raspberry Pi ao Gateway e podes borrar a microSD. Escolle Compose se xa dispós dun anfitrión Linux con Docker e prefires executar o Gateway en contedores. Para instalar os servizos directamente nun PC dedicado, segue os pasos deste capítulo.

### Instalar o Gateway nun PC con Linux

Precisas Debian ou Ubuntu de 64 bits (amd64 ou arm64), Python 3.11 ou posterior do sistema, systemd e permisos de administración. Reserva un enderezo IPv4 estable, comproba que o porto TCP 443 estea libre e que teñas acceso aos repositorios da distribución e a PyPI. Conecta o PC por Ethernet antes de comezar. O instalador engade NetworkManager. Para recuperar a conexión por Wi-Fi cómpre un adaptador que admita o modo de punto de acceso.

Usa este procedemento só para a primeira instalación. Para a Raspberry Pi, emprega a imaxe do capítulo 3. Se o PC xa ten un Gateway configurado, segue o procedemento de actualización para conservar os datos e a identidade do equipo.

1. Usa `gateway-linux.tar.gz` tanto para vincular un Servidor existente como para instalar un novo desde o asistente. O paquete xa inclúe o instalador asinado do Servidor.
2. Antes de extraelo, verifica a sinatura de `SHA256SUMS` e a entrada do paquete segundo o capítulo 1. O inventario interno só detecta cambios posteriores á extracción.
3. Co PC apagado, conecta primeiro a antena á Heltec e despois a radio ao PC cun cable USB de datos (capítulo 5, figura 06). Acende o PC. O asistente comprobará a Heltec cando desbloquees o Gateway.
4. Extrae o paquete nun directorio baleiro baixo o teu control. Abre un terminal privado nese directorio do PC e executa o instalador.

```bash
sudo bash ./install.sh
```

Se aparecen varios portos, identifica o da Heltec. Repite o comando con `--radio` seguido da ruta do porto. Se hai unha ligazón estable en `/dev/serial/by-id/`, úsaa. Se non aparece ningún porto, comproba o cable de datos e a conexión USB.

Unha vez comprobados os servizos, o terminal mostra `URL`, `TLS SHA-256` e `CODE`. O código caduca aos 15 minutos. Se precisas consultalo e non hai unha sesión de configuración activa, executa `sudo bash ./install.sh --setup-code` no mesmo directorio, sen redirixir a saída. Se xa tes unha sesión aberta, continúa nela.

Segue o capítulo 7 para verificar o certificado antes de introducir o código. No asistente, comproba a identidade do Gateway, prepara a Heltec, confirma a banda e vincula o Servidor. Cun nodo configurado, comproba que o Gateway recibe tramas e que as lecturas chegan ao Servidor.

Se se interrompe a instalación inicial, resolve o problema e repite o comando co mesmo paquete verificado. Se o contido cambiou, volve extraelo nun directorio baleiro. Conserva `/var/lib/modulinkr-native.pending`, as chaves e os datos. Se o Gateway xa ten unha identidade, o instalador non a substitúe.

## 3. Preparar a Raspberry Pi

Gravar a imaxe borra a microSD seleccionada. Garda antes os datos necesarios.

1. Insire a microSD no lector do ordenador. Abre Raspberry Pi Imager e selecciona o modelo que vas usar, por exemplo Raspberry Pi Zero 2 W.
2. Verifica `modulinkr-gateway.img.xz` e `imager.json` segundo o capítulo 1. En Imager escolle a imaxe local verificada ou selecciona **ModuLinkr Gateway** no catálogo verificado. Selecciona a microSD polo nome e a capacidade.
3. Antes de gravar, prepara unha conexión cunha IPv4 de administración dispoñible e estable, por exemplo cunha reserva DHCP. Escolle Wi-Fi de 2,4 GHz ou Ethernet.
   - Se Imager ofrece personalización Wi-Fi para esta imaxe, introduce o nome da rede, o contrasinal e o país. Se non a ofrece, consegue un catálogo que o permita ou prepara Ethernet antes da primeira arrincada.
   - Coa Zero 2 W apagada, para Ethernet conecta o cable de rede a un adaptador compatible e este ao concentrador USB OTG que compartirá coa radio. Se vas necesitar un teclado local, conéctao tamén ao concentrador antes da primeira arrincada.
4. Inicia a gravación, confirma o borrado e agarda pola verificación. Se falla, resolve o erro antes de usar a tarxeta.
5. Se Imager non a expulsou, expulsa a tarxeta de forma segura. Insírea na Raspberry Pi apagada coa orientación da rañura.

<!-- figure:02 | Inserción da microSD na Raspberry Pi apagada -->

Coa Raspberry Pi aínda apagada, continúa coa conexión física do capítulo 5 e despois co acendido do capítulo 6.

A gravación verificada prepara a tarxeta, pero aínda non inicia o Gateway. Despois de conectar a radio e acender a Pi, comproba que podes abrir o asistente segundo o capítulo 7. Se falla a gravación, comproba o modelo e o soporte antes de acender.

## 4. Despregar o Gateway nun contedor

Para instalar o paquete precisas un anfitrión Linux cun enderezo IPv4 estable, `sudo`, systemd, `python3-venv`, Docker e Docker Compose. Debe ter acceso aos repositorios de paquetes e a PyPI. Para compartir o anfitrión co Servidor cómpre Compose 2.24.4 ou posterior que admita `!override`.

**Compilación a partir do código fonte.** Sigue `docs/development/build.md` para preparar a árbore de fontes completa e usar `--build`. Os ficheiros YAML do paquete non abondan. Os pasos seguintes corresponden ás imaxes preparadas.

### Preparar o equipo e as variables

1. Co anfitrión e a radio sen alimentación, revisa a antena LoRa e conecta o cable USB de datos segundo o capítulo 5, figura 06.

2. Abre un terminal no directorio de descargas do anfitrión. Comproba a arquitectura e a instalación de Docker.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

Escolle un só paquete, `compose-amd64.tar.gz` para `x86_64` ou `compose-arm64.tar.gz` para `aarch64`. Verifica a sinatura e a suma de comprobación segundo o capítulo 1. O exemplo usa amd64. Para arm64, cambia o nome do ficheiro nos dous comandos `tar`.

```bash
tar -tvzf compose-amd64.tar.gz
ls -ld /opt
```

Revisa a lista antes da extracción. Detente se hai ligazóns, rutas absolutas ou compoñentes `..`. Comproba que `/opt` sexa un directorio de `root` sen ligazóns nin permisos de escritura para o grupo ou o resto de usuarios. Se `/opt/modulinkr-compose` xa existe, non o reutilices nin o sobrescribas. Detente se se produce algún erro.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf compose-amd64.tar.gz \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

O comando `find` non debe mostrar nada. Todos os ficheiros e directorios deben pertencer a `root`, sen ligazóns nin permisos de escritura para o grupo ou o resto de usuarios. Unha vez comprobado, dá acceso de lectura aos ficheiros de instalación do Servidor.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Conserva `server-image` a carón de `images.tar`. Antes de cargar as dúas imaxes, comproba se precisas conservar outras coas mesmas etiquetas locais. Se preparas outro anfitrión só para o Servidor, remata aquí tras cargar as imaxes.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

No anfitrión do Gateway, entra no directorio de Compose e crea `.env` só se aínda non existe. O ficheiro debe pertencer a `root` e ter permisos `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

3. No terminal do anfitrión Linux executa a seguinte consulta. Usa a ligazón estable da radio se existe.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

Se o directorio non existe ou non hai unha ligazón para a radio, executa esta segunda consulta no mesmo anfitrión Linux.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

En ambas as saídas, a primeira columna é a ruta e a segunda o número do grupo. Un porto serie pode pertencer a outro equipo. Identifica a radio con certeza e detén a configuración se non podes facelo. A ruta tty pode cambiar ao reconectala, polo que convén comprobala.

4. Usa `sudoedit .env` para completar a configuración. Non gardes contrasinais neste ficheiro. Define `MODULINKR_RADIO_DEVICE` coa ruta real da radio e `MODULINKR_RADIO_GROUP` co número obtido.

Engade a seguinte liña para que o Gateway localice o paquete do Servidor e verifique a súa sinatura.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

En `.env` escribe unha asignación por liña. Por exemplo, `MODULINKR_WEB_PORT=8443` fixa o porto externo 8443.

5. Define `MODULINKR_SETUP_ORIGIN` como unha única orixe HTTPS coa IPv4 estable do anfitrión, sen `/setup`. O porto externo predeterminado é 443. Se usas outro, indícao tamén en `MODULINKR_WEB_PORT` e engádeo á orixe. O servizo web usa 8443 dentro do contedor. Reserva a IPv4 na rede.

6. Conserva os volumes `gateway-data`, `gateway-web` e `gateway-connections`, que gardan datos, estado web e conexións. Non os elimines para reiniciar. O asistente instala despois o Servidor no seu propio proxecto. Se o Gateway e o Servidor usan Docker no mesmo anfitrión, indica a mesma IPv4 para o Servidor no asistente. Só se usas un nome adicional para ese anfitrión, declárao en `MODULINKR_COHOSTED_SERVER_HOST`.

### Arrincar e comprobar

Garda `.env` e valida a configuración no mesmo directorio. Se falla o primeiro comando, corrixe o erro antes de iniciar os servizos.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

Cos servizos en marcha, activa as actualizacións do Gateway no anfitrión. O instalador engade `compose.updates.yml` e reinicia o contedor do Gateway. Comproba que o servizo de actualizacións estea activo.

```bash
sudo python3 -I /opt/modulinkr-compose/deploy/install_compose_updates.py gateway \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.usb.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.installation.yml \
  --env-file /opt/modulinkr-compose/deploy/gateway/.env
```

```bash
sudo systemctl is-active modulinkr-compose-updates-gateway.service
```

Se o estado do servizo non é `active`, resolve o problema antes de continuar. Inclúe `-f compose.updates.yml` en todos os comandos posteriores de Compose.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Comproba que `communications` está en execución. O estado correcto do servizo web non demostra a comunicación por radio. Se `communications` non arrinca ou falta a radio, revisa o cable, a ruta do dispositivo e o grupo antes de repetir.

No mesmo terminal e directorio, coa mesma configuración, consulta o URL, a pegada e o código. Non compartas a saída.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

A saída mostra `URL` rematado en `/setup`, `TLS SHA-256` e `CODE`. Compara a pegada do certificado presentado ao navegador con `TLS SHA-256` antes de introducir o código. O código caduca aos 15 minutos. Se caduca ou se invalida sen unha sesión activa, executa o comando de novo para obter un vixente.

No exemplo de Vega Clara, o host Linux executa o Gateway e a radio permanece conectada a el. O resultado esperado é o asistente accesible no URL mostrado. Se non abre, revisa o estado de Compose, o dispositivo USB e a rede antes de tentalo de novo. Cando desbloquees o Gateway, o asistente comprobará a Heltec a través do porto USB asignado ao contedor.

## 5. Conectar a radio LoRa

Co equipo e a radio sen alimentación, revisa a antena LoRa da [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). Na revisión indicada, o pequeno conector IPEX/U.FL de LoRa está cara ao extremo oposto ao USB-C. Comproba as marcas da placa. O resorte metálico da placa é a antena de Wi-Fi e Bluetooth, non o conector LoRa.

Se a antena xa está montada, comproba que a conexión está ben encaixada. Se está solta, centra o conector do cable ou da antena sobre o conector da placa e preme perpendicularmente, sen forzalo. Non o enrosques na placa. Unha antena de pa pode usar un cable adaptador cunha rosca no outro extremo. A antena subministrada pode ser distinta. Comproba que sexa adecuada para a banda.

Coa Raspberry Pi Zero 2 W apagada, usa o adaptador OTG da figura 04. Se tamén vas conectar outros periféricos, usa no seu lugar un concentrador OTG. Insire o extremo micro-USB do adaptador ou do concentrador no porto de datos marcado USB. Conecta o extremo USB-A do cable de datos á toma USB-A femia do adaptador ou a un porto USB-A do concentrador e o extremo USB-C á Heltec. Reserva PWR IN para a fonte da Pi, que conectarás no capítulo 6.

Con Linux nativo, conecta a radio ao PC. Con Docker Compose, conéctaa ao anfitrión.

A figura 04 corresponde á montaxe coa Raspberry Pi e a figura 06 ao anfitrión físico do Gateway, tamén cando se executa en contedor. En cada unha, o número 1 mostra a antena e o 2 a conexión USB.

Nos dous casos usa un só cable de datos. O extremo da Heltec é USB-C. O do anfitrión pode ser USB-A ou USB-C segundo o porto, así que o cable será USB-A a USB-C ou USB-C a USB-C.

<!-- figure:03 | Vista ampliada da Heltec virada para mostrar a toma LoRa e a conexión da antena -->
<!-- figure:04 | Dúas vistas numeradas dentro de círculos. 1, detalle da figura 03 coa antena LoRa na Heltec virada. 2, adaptador OTG de micro-USB a USB-A femia no porto USB de datos da Raspberry Pi e cable USB-A a USB-C ata a Heltec -->
<!-- figure:06 | Dúas vistas numeradas dentro de círculos. 1, detalle común da figura 03 coa antena LoRa na Heltec virada. 2, un cable USB de datos ao anfitrión físico. Debuxo principal con USB-A no anfitrión e ampliación coas alternativas USB-A a USB-C e USB-C a USB-C -->

Con Linux nativo, acende o PC e volve ao paso 4 do capítulo 2. Na montaxe en contedor, unha vez conectada a radio ao anfitrión, acéndeo. Cando Linux arrinque, continúa no paso 2 do capítulo 4. Se usas Raspberry Pi, mantena apagada e segue o capítulo 6.

Para outra Raspberry Pi, consulta os portos e a alimentación dese modelo. Co equipo apagado, conecta a antena e despois a radio a un porto USB de datos adecuado. Prepara a fonte e a pantalla segundo a documentación do fabricante antes de acender.

## 6. Acender o Gateway por primeira vez

Se usas Raspberry Pi Zero 2 W, comproba que a microSD está inserida e que a Heltec está conectada ao porto de datos mediante OTG, segundo o capítulo 5. Se usas unha pantalla HDMI para consultar a consola, conéctaa ao mini HDMI antes de dar alimentación.

1. Conecta unha fonte adecuada ao porto micro-USB marcado PWR IN da Raspberry Pi Zero 2 W.
2. Enchufa a fonte á toma de corrente. A Raspberry Pi arrinca ao recibir alimentación.

Consulta o URL, `TLS SHA-256` e `CODE` na consola HDMI da Raspberry Pi aínda que a pantalla OLED estea en branco. A OLED pode amosar o enderezo IPv4 e o código vixente, pero non a pegada TLS. O asistente comproba a Heltec unha vez introducido o código.

<!-- figure:05 | A Heltec está conectada á Raspberry Pi mediante OTG. Conéctase a fonte a PWR IN e despois á toma de corrente. Unha pantalla HDMI é opcional se podes verificar a pegada TLS por outra canle independente e fiable -->

\* A pantalla HDMI é opcional. A OLED da Heltec pode mostrar o enderezo e o código de configuración.

Se usas Docker Compose, o anfitrión e os servizos xa se iniciaron no capítulo 4. Comproba alí o estado e usa o comando indicado para ver URL, pegada e código. Non os reinicies só para consultar estes datos.

Na Raspberry Pi, se o código caducou ou se invalidou e non hai unha sesión de configuración activa, necesitas acceso administrativo á Pi para renovalo. Usa un terminal con `sudo`, mediante unha sesión remota xa dispoñible ou unha pantalla HDMI e un teclado local nun porto adecuado. Na Zero 2 W, usa o concentrador OTG que comparte coa radio. Executa este comando. O resultado do servizo aparece na consola HDMI, non na sesión remota. A OLED pode volver mostrar o código se a radio está conectada.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

## 7. Abrir o asistente

Conecta o ordenador a unha rede desde a que poidas acceder ao Gateway. Na Raspberry Pi, se a OLED mostra o enderezo IPv4, escribe `https://` seguido dese enderezo e `/setup` no navegador. Se a OLED non mostra o enderezo, comproba a conexión de rede ou consulta a consola HDMI. Se usas a consola HDMI ou un Gateway en contedor, introduce o URL indicado na consola ou no terminal. Se instalaches o Gateway directamente no PC con Linux, abre o URL que mostra o instalador no terminal.

Antes de introducir un código ou credenciais, compara a pegada SHA-256 do certificado do Gateway ou da súa autoridade de confianza, segundo corresponda, con `TLS SHA-256` da consola ou cunha referencia independente e fiable do mesmo Gateway.

O valor `TLS SHA-256` pode corresponder a unha autoridade certificadora. Nese caso, comproba tamén que o certificado do Gateway forme unha cadea válida ata esa autoridade e cubra o enderezo de acceso.

Se non podes comprobar o anterior, non tes unha referencia fiable ou a pegada non coincide, detén o proceso. Se coinciden, continúa ata a selección de idioma.

<!-- screen:installation-open-setup | Pantalla inicial do asistente coa selección de idioma -->

## 8. Resolver problemas de instalación

Se a Raspberry Pi non arrinca, comproba a alimentación, que a imaxe gravada corresponda ao modelo de Raspberry Pi, a orientación da microSD e a verificación de Imager. Se o navegador non abre a páxina, comproba a rede de ambos os equipos e usa a IPv4 e o porto indicados polo Gateway. Se o navegador advirte sobre o certificado, contrasta a pegada. Non aceptes unha identidade distinta.

Se a radio non aparece, revisa a antena e o cable USB de datos. Na Raspberry Pi comproba que a radio está conectada ao porto USB de datos e, se usas un adaptador ou concentrador OTG, revisa a súa conexión. Se usas Docker Compose, comproba tamén a asignación do dispositivo, o grupo e o servizo de comunicacións. Se un servizo non arrinca, consulta o estado de Compose e corrixe o requisito indicado. Non borres volumes para resolver a arrincada.
