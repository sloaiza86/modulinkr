# Posta en marcha de ModuLinkr

## 1. Iniciar unha instalación nova

Co Gateway instalado, inicia a configuración para instalar un Servidor ou vincular un existente.

### Antes de comezar

| Equipo | Requisito |
| --- | --- |
| Gateway | Gateway acendido e asistente aberto no navegador. |
| Raspberry Pi | Pantalla da radio LoRa ou monitor HDMI para ler o código. Para comprobar a pegada TLS, usa a consola HDMI ou outra referencia independente e fiable. |
| Servidor novo | Acceso á consola do equipo de destino para comprobar a identidade do servidor SSH. |

[Instalar ModuLinkr na Raspberry Pi](../installation/gl.md#chapter-3)

### Escoller o idioma e continuar

1. Selecciona o idioma e escolle **Iniciar unha instalación nova**.
2. Le a información de **Licenza de ModuLinkr** e preme **Continuar**.

<!-- screen:setup-entry | Selección de idioma e opcións para iniciar ou restaurar unha instalación -->

- [Comprobar a conexión do Gateway](#chapter-3)
- [Obter o código de configuración e configurar LoRa](#chapter-4)
- [Escoller como instalar o Servidor](#chapter-5)

### Se xa tes unha copia

[Restaurar desde unha copia de seguranza](#chapter-2)

## 2. Restaurar desde unha copia de seguranza

> **Importante**
>
> A restauración substitúe os datos do Gateway se escolles só ese equipo, ou os do Gateway e do Servidor se escolles ambos. Comproba orixe, data, versión e destino antes de confirmar. Se a copia está cifrada, prepara o contrasinal. Para restaurar o Servidor tamén cómpre a pegada de recuperación gardada á parte. É distinta da pegada TLS do Gateway e da pegada da chave SSH do Servidor. Se usas SFTP para o almacenamento, a súa pegada SSH identifica o destino de almacenamento e compróbase por separado.

Antes de restaurar ou recuperar a conexión dos equipos, identifica a radio LoRa e a base de cada nodo. Comproba que as súas radios e antenas admiten a banda da copia. Se non podes identificalas ou a banda non coincide, detén a recuperación.

A pegada de recuperación do Servidor identifica a súa chave pública de sinatura. Consta de 64 caracteres hexadecimais (SHA-256). Para calquera copia, mesmo automática, usa a pegada que estaba vixente ao creala. Se non tes unha referencia fiable, non confirmes a restauración.

### Abrir o asistente de restauración

Selecciona o idioma e escolle **Restaurar desde unha copia de seguranza**. Le a información de **Licenza de ModuLinkr** e preme **Continuar**.

### Comprobar as copias e restaurar

1. Unha vez completados os apartados [Comprobar a conexión do Gateway](#chapter-3) e [Obter o código de configuración e configurar LoRa](#chapter-4), escolle **Só o Gateway** ou **Gateway e servidor**.
2. Prepara a copia do Gateway e, se restauras ambos os equipos, tamén a do Servidor. Para cada copia, selecciona **Ficheiro** ou **Almacenamento de rede**.
   - No almacenamento de rede, se o destino está gardado escolle unha copia da lista. Se non está gardado, introduce os seus datos, preme **Buscar copias** e escolle a copia.
   - Preme **Comprobar a copia**. Se pide o contrasinal, introdúceo e volve premer **Comprobar a copia**.
   - Comproba a data mostrada e usa os datos conservados da copia para identificar o equipo e a versión.
3. Cando as copias estean comprobadas, preme **Continuar**. En **Tipo de instalación do servidor** escolle o tipo de instalación orixinal e en **Nome do host ou enderezo IP para SSH** indica o destino SSH. Configura o acceso segundo o apartado [Comprobar o acceso SSH](#chapter-7), tanto se restauras só o Gateway como se restauras ambos.
4. En **Nome do servidor ou enderezo IP** indica o enderezo do Servidor.
   - Para restauralo, usa o enderezo que tiña ao crear a copia e introduce en **Pegada da copia do servidor** os 64 caracteres gardados á parte.
   - Se substitúes o Gateway, conserva o enderezo HTTPS anterior cando o asistente o esixa.
   - Para restaurar o Servidor, comproba que a súa versión coincide coa da copia. Usa un instalador desa mesma versión.
5. Preme **Restaurar**, revisa o alcance e o efecto e confirma con **Restaurar** no diálogo só se son correctos. Se restauras ambos, primeiro restáurase o Servidor e despois o Gateway. Se restauras só o Gateway, vincúlase co Servidor existente sen substituír os seus datos.

Se aparece a recuperación de equipos, preme **Verificar o rexistro**. Se non podes verificalo, o asistente ofrece **Acreditar de novo os equipos**. Esta opción emite credenciais novas e conserva as fichas e o historial. Revisa o efecto antes de confirmar. As conexións quedan suspendidas ata completar esa fase. Se se perde a conexión, comproba o estado antes de repetir. Revisa as integracións despois de restaurar segundo o apartado [Crear e restaurar copias de seguranza](../manual/gl.md#chapter-17) do manual de usuario.

<!-- screen:setup-recovery | Selección do alcance e da orixe da copia no asistente de recuperación -->

## 3. Comprobar a conexión do Gateway

O asistente mostra a plataforma, o enderezo e o estado de rede. Se usas Docker Compose, comproba a rede e o acceso USB no anfitrión.

Na Raspberry Pi, se a pantalla da radio LoRa amosa os datos do punto de acceso de recuperación, conecta o ordenador a esa rede Wi-Fi coa chave indicada e abre o enderezo que aparece na pantalla. En **Recuperar a conexión Wi-Fi** introduce os datos da rede de destino en **Nome da rede Wi-Fi** e **Contrasinal da rede**, e preme **Conectar coa rede**. A conexión co punto de acceso pode cortarse. Volve conectar o ordenador á rede de destino, abre o enderezo indicado polo Gateway e comproba o estado.

<!-- screen:setup-gateway | Enderezo e estado de rede do Gateway no asistente -->

[Obter o código de configuración e configurar LoRa](#chapter-4)

## 4. Obter o código de configuración e configurar LoRa

O código de configuración ten oito díxitos, dura 15 minutos e inválidase ao utilizalo ou despois de seis intentos fallidos. Non é o código de verificación en dous pasos nin o contrasinal.

### Raspberry Pi

Na pantalla da radio LoRa podes consultar o enderezo IP e o código de configuración. Tamén podes lelos na consola HDMI da Raspberry Pi, que amosa ademais a pegada TLS. En ambos os casos precisas a radio para a comunicación LoRa.

Busca a Raspberry Pi na lista de clientes DHCP do encamiñador. Comproba que o enderezo IPv4 coincide co da reserva ou co que che facilitou o administrador da rede. Desde un equipo da mesma rede, abre ese enderezo por HTTPS coa ruta `/setup`.

> O enderezo IP permite localizar o Gateway. Antes de autorizar a gravación do firmware ou de introducir o código, compara a pegada TLS coa da consola HDMI ou con outra referencia independente e fiable do mesmo Gateway. Se non a podes comprobar ou non coincide, detente.

<!-- figure:07 | Enderezo IP e código de configuración de oito díxitos na pantalla da radio LoRa -->

### Docker Compose

Se usas Docker Compose, consulta o código e `TLS SHA-256` na saída do comando do anfitrión.

### Linux

Con Linux nativo, consulta o código e `TLS SHA-256` no terminal onde executaches o instalador.

### Verificar a identidade do Gateway

> **Importante**
>
> Antes de introducir credenciais, compara a pegada SHA-256 do certificado do Gateway ou da súa autoridade de confianza, segundo corresponda, cunha referencia fiable do mesmo Gateway, obtida da consola HDMI da Pi, da saída do comando do contedor ou doutra canle independente e fiable.

O valor `TLS SHA-256` pode corresponder a unha autoridade certificadora. Nese caso, comproba tamén que o certificado do Gateway forme unha cadea válida ata esa autoridade e cubra o enderezo de acceso.

Se non podes comprobar o anterior, non tes unha referencia fiable ou a pegada non coincide, detén o proceso e non introduzas o código nin outras credenciais.

### Raspberry Pi · Se a radio LoRa non amosa o código

Se xa ves o código, conserva o firmware instalado. Se a radio é nova ou a pantalla está en branco, só podes preparala antes de introducir o código durante a configuración inicial coa imaxe de Raspberry Pi.

> A instalación do firmware substitúe o contido da placa. Se non podes identificar o modelo e o porto, detente.

<!-- screen:setup-first-radio | Confirmación do modelo e da substitución do firmware antes de desbloquear o Gateway | Confirmo que é unha Heltec WiFi LoRa 32 V3 e autorizo a substitución do firmware · Confirmar e continuar -->

1. Na pantalla do código, preme **Preparar a radio LoRa**. Comproba que a placa leva a referencia **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que é unha Heltec WiFi LoRa 32 V3 e autorizo a substitución do firmware** e preme **Confirmar e continuar**. Deixa a antena conectada.
3. Agarda a que cho indique o asistente. A partir dese momento tes 90 segundos en total para desconectar a radio da Raspberry Pi e volver conectar a mesma placa ao mesmo porto USB.
4. Agarda a que o Gateway comprobe o porto e a compatibilidade. Mantén conectados o cable USB e a alimentación mentres se instala o firmware incluído. Cando se reinicie a radio, le o código vixente na pantalla.

Se hai varios dispositivos posibles, a placa cambiou ou non se completou a confirmación, revisa a conexión antes de volver tentalo. Tamén podes consultar o código por HDMI.

### Introducir o código

Escribe o código en **Código de configuración** e preme **Desbloquear o Gateway**.

Tras verificar o código, o Gateway segue o procedemento habitual de preparación da radio LoRa en Raspberry Pi, Linux e Docker Compose.

### Renovar o código se caducou

Sen unha sesión de configuración activa, os seguintes procedementos permiten obter o código vixente ou xerar outro se caducou ou se invalidou.

No equipo con Linux nativo, executa `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` nun terminal privado, desde calquera directorio e sen redirixir a saída.

Se usas Docker Compose, executa esta orde no anfitrión. O cuarto ficheiro mantén a conexión co servizo de actualizacións.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

Na Raspberry Pi necesitas acceso administrativo á Pi. Usa un terminal con `sudo`, mediante unha sesión remota xa dispoñible ou unha pantalla HDMI e un teclado local nun porto adecuado. Na Zero 2 W, usa o concentrador OTG que comparte coa radio. Executa este comando. O resultado do servizo aparece na consola HDMI, non na sesión remota. A OLED pode volver mostrar o código se a radio está conectada. Sen acceso administrativo, este procedemento non permite renovalo. Se hai unha instalación en curso, comproba o estado antes de intervir.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Preparar a radio LoRa

En «Preparar a radio LoRa», o Gateway comproba a radio por USB. Se xa está lista, non escribe nada nela. Se non responde, revisa o cable USB de datos e o porto e preme «Comprobar de novo». A falta de resposta non permite identificar a placa.

<!-- screen:setup-heltec | Estado da radio LoRa e porto USB asignado | A radio non respondeu · /dev/ttyUSB0 · Comprobar de novo -->

Se cómpre instalar ou actualizar o firmware, comproba a referencia impresa na placa e o porto USB ao que está conectada. Confirma o modelo Heltec WiFi LoRa 32 V3 e o porto só se identificaches ambos. Preme «Instalar o firmware» ou «Actualizar o firmware», segundo corresponda. O Gateway usa a imaxe incluída. Mantén a alimentación e o cable USB conectados ata que o Gateway confirme que a radio está lista tras reiniciarse.

<!-- screen:setup-heltec-confirm | Confirmación do modelo e do porto antes de instalar o firmware | Confirma que a placa conectada a /dev/ttyUSB0 é unha Heltec WiFi LoRa 32 V3. O Gateway substituirá o firmware da placa pola versión 1.0.0 e reiniciaraa. -->

Cando o Gateway confirme que a radio LoRa está lista, preme «Continuar coa rede LoRa». Antes de seleccionar, dar de alta ou recuperar un equipo, le a referencia impresa na radio LoRa e na base LoRa do nodo. Comproba na etiqueta ou na ficha do fabricante que cada radio e a súa antena admiten a banda escollida.

<!-- screen:setup-heltec-ready | Radio LoRa lista para configurar a rede LoRa | Versión instalada 1.0.0 · Continuar coa rede LoRa -->

### Configurar a rede LoRa

> **Importante**
>
> EU868 require unha radio LoRa HF e CN470 unha radio LoRa LF. Para AS923, comproba a variante rexional e a referencia da base. Se a referencia é ilexible ou a banda non coincide, detén o proceso ata identificar o equipo e a antena. A comprobación por USB non identifica a antena nin a banda. A confirmación do perfil só indica que a radio aceptou os parámetros. A perda da ligazón por si soa non demostra unha incompatibilidade.

<!-- screen:setup-radio | Configuración da rexión e da variante de radio LoRa do Gateway -->

### Iniciar unha instalación nova

A continuación aparece **Rede LoRa**. Nunha instalación nova, selecciona **Rexión** e **Variante da radio LoRa** segundo a radio, a antena e o lugar de uso. Revisa a frecuencia, a largura de banda, o factor de dispersión e a potencia segundo os equipos e a normativa local. Marca **Comprobei que a antena corresponde a esta banda.** e preme **Continuar coa configuración do servidor**. O asistente aplica o perfil e agarda a confirmación da radio. Se falla, revisa a conexión USB, a banda e os parámetros antes de tentalo de novo.

[Escoller como instalar o Servidor](#chapter-5)

### Restaurar desde unha copia de seguranza

Nunha restauración, selecciona a variante da radio de destino, marca **Comprobei que a antena é compatible coa radio instalada.** e preme **Continuar**. Usarase a configuración de rede da copia e a banda da radio debe ser compatible.

[Restaurar desde unha copia de seguranza](#chapter-2)

## 5. Escoller como instalar o Servidor

Para un Servidor xa instalado escolle **Vincular un existente** e segue o apartado [Vincular un Servidor existente](#chapter-6). Para un novo, escolle **Instalar un novo** e selecciona **Instalar nunha máquina virtual** ou **Instalar en contedores**.

A instalación nativa executa os servizos na máquina virtual. Docker execútaos en contedores e Docker Compose reúne a súa configuración e iníciaos. O destino necesita Linux compatible, rede, Python 3, unha conta SSH con acceso a `sudo` e espazo para os datos. Os instaladores están orientados a Ubuntu ou Debian con `apt` e `systemd`. Para contedores tamén deben estar dispoñibles Docker e Docker Compose. Se Gateway e Servidor usan Docker, poden compartir o anfitrión en proxectos separados. Para instalar un Servidor novo, consulta o acceso SSH do apartado [Comprobar o acceso SSH](#chapter-7).

### Instalar o Servidor de forma nativa

Escolle esta opción para executar os servizos directamente nunha máquina virtual Linux. Por exemplo, a instalación ficticia Vega Clara pode usar unha máquina virtual independente do Gateway. Prepara unha máquina compatible, rede, espazo e unha conta SSH con acceso a sudo. A instalación nativa do Servidor non usa as imaxes de Docker.

1. Escolle **Instalar un novo** e **Instalar nunha máquina virtual**.
2. Indica o destino, autoriza a chave e verifica a identidade e o acceso SSH segundo o apartado [Comprobar o acceso SSH](#chapter-7).
3. Configura os certificados e a conta segundo os apartados [Configurar os certificados](#chapter-8) e [Crear a conta de administrador](#chapter-9). Preme **Crear conta e instalar**.

Ao rematar, comproba o estado do Servidor no resumo. Se se rexeita SSH, revisa o usuario, a chave autorizada e a pegada antes de repetir.

<!-- screen:setup-server | Selección da instalación do Servidor nunha máquina virtual -->

### Instalar o Servidor en contedores

Escolle esta opción para executar os servizos con Docker Compose. Necesitas un host Linux compatible con Docker, Compose, acceso SSH con sudo, rede e espazo. No exemplo de Vega Clara pode ser un host independente. Se ambos usan Docker, Gateway e Servidor poden compartir host en proxectos separados.

Se compartes o anfitrión co Gateway, usa Compose 2.24.4 ou posterior que admita `!override`. Para usar a imaxe do Servidor noutro anfitrión, antes de abrir o asistente repite alí a preparación de [Docker Compose](../installation/gl.md#chapter-4) ata cargar as imaxes. Verifica o paquete para a arquitectura dese equipo. Non inicies outro Gateway.

O asistente comproba `/opt/modulinkr-compose/server-image` e a imaxe cargada. Se falta o ficheiro, constrúe a imaxe do Servidor a partir do paquete asinado e precisa acceso á rede. Se o ficheiro existe pero non coincide a versión, a arquitectura ou o identificador da imaxe, a instalación detense sen usar nin reconstruír a imaxe. Revisa o paquete e a imaxe cargada. Non borres o ficheiro para forzar a compilación.

1. Escolle **Instalar un novo** e **Instalar en contedores**.
2. Indica o destino e verifica a identidade e o acceso SSH segundo o apartado [Comprobar o acceso SSH](#chapter-7). Comproba tamén Docker e Compose no host.
3. Configura os certificados e a conta segundo os apartados [Configurar os certificados](#chapter-8) e [Crear a conta de administrador](#chapter-9). Preme **Crear conta e instalar**.

Comproba o resultado do Servidor no resumo. Se se perde a conexión, consulta o estado da instalación antes de iniciar outro intento. Ao instalar o Servidor en contedores, o asistente instala tamén no anfitrión un servizo de actualizacións propio do Servidor (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Configuración do Servidor en contedores -->

[Resolver problemas de posta en marcha](#chapter-12)

## 6. Vincular un Servidor existente

A administración debe ter preparado no Gateway o perfil protexido específico para esta instalación e ese URL. Non se carga ningún ficheiro no asistente. Escribe o URL en **Enderezo HTTPS do Servidor** e preme **Comprobar a conexión**. A comprobación valida o perfil local, non as credenciais de administrador. Continúa co certificado do Gateway no apartado [Configurar os certificados](#chapter-8). Consérvase o certificado do Servidor.

En Vega Clara, despois de comprobar a conexión debe aparecer **Perfil de vinculación comprobado**. Se falta o perfil ou non coincide, verifica o enderezo e solicita á persoa responsable da instalación que prepare o perfil correcto no Gateway.

<!-- screen:setup-link | Vinculación dun Servidor existente -->

## 7. Comprobar o acceso SSH

1. Para unha instalación nova usa **Nome de host ou enderezo IP**. Para restaurar, escolle **Tipo de instalación do servidor** e usa **Nome do host ou enderezo IP para SSH** para o equipo de destino. Autoriza na conta SSH de destino a **Chave pública SSH** que mostra o asistente. Obtén por separado a pegada SHA-256 da chave SSH do anfitrión na súa consola ou no panel do provedor.
2. Preme **Verificar a identidade do equipo**. Se aparece o diálogo, compara a pegada mostrada coa obtida por unha canle independente. Se aparece **Verificar a pegada**, preme o botón. Introduce a pegada independente en **Pegada SSH esperada** cando se mostre o campo e preme **Continuar** só se coincide. Se o anfitrión xa é de confianza, o diálogo pode omitirse. Se a pegada cambiou ou non coincide, detén a operación ata verificar a identidade.
3. Introduce **Nome de usuario SSH** e preme **Comprobar o acceso SSH**. Se se solicita **Contrasinal de sudo**, introduce o contrasinal da conta Linux coa que se instala o Servidor. Non o confundas co contrasinal da copia ou co do almacenamento de rede. Se instalas un Servidor novo, continúa cos certificados do apartado [Configurar os certificados](#chapter-8). Se restauras, volve ao apartado [Restaurar desde unha copia de seguranza](#chapter-2).

Unha vez rematada a instalación ou restauración e cando xa non fagan falta reintentos, retira da conta SSH de destino só a chave pública temporal de instalación. Conserva as demais chaves autorizadas.

<!-- screen:setup-ssh | Pegada da chave SSH do equipo no diálogo de comprobación -->

## 8. Configurar os certificados

Para HTTPS do Gateway o asistente ofrece **Xerar certificado local** ou **Importar un certificado**. Comproba o enderezo de acceso, que pode ser unha IPv4 ou un nome DNS válido. Se importas un certificado, facilita a cadea PEM, a chave privada e o certificado da CA cando corresponda. Nunha instalación nova configura tamén o certificado do Servidor. Só o Servidor ofrece **Emitir con Let’s Encrypt**, que precisa un dominio público e validación DNS preparada. Ao vincular un Servidor existente consérvase o seu certificado e só se configura o do Gateway.

Comproba que cada certificado cobre o enderezo utilizado e corresponde á súa chave. Preme **Continuar coa conta**. Se se ofrece descargar o certificado da CA do Gateway, obtense ao final como indica o apartado [Completar a activación](#chapter-11).

<!-- screen:setup-certificates | Certificados do Gateway e do Servidor | HTTPS do Gateway · TLS do Servidor · Xerar certificado local -->

[Crear a conta de administrador](#chapter-9)

## 9. Crear a conta de administrador

A conta que precisas depende de como se preparou o Servidor.

### Iniciar unha instalación nova

Nunha instalación nova, no campo **Nome de usuario** escribe un nome de entre 1 e 64 caracteres. Comeza cunha letra minúscula (`a-z`). Despois só se admiten `a-z`, `0-9`, punto, trazo e guión baixo. Introduce e confirma un contrasinal de 12 a 256 caracteres sen caracteres de control. Preme **Crear conta e instalar** e segue o progreso ata que o resumo mostre o resultado dos servizos.

<!-- screen:setup-account | Creación da conta de administración | Nome de usuario · Contrasinal · Confirmar o contrasinal -->

### Vincular un Servidor existente

Para un Servidor existente usa a súa conta administradora e preme **Vincular o servidor**. Agarda polo resultado da vinculación. Se falla ou non está claro, consulta o estado antes de repetir.

[Configurar a verificación en dous pasos](#chapter-10)

## 10. Configurar a verificación en dous pasos

Ten á man a aplicación de autenticación e un lugar seguro para gardar os códigos de recuperación.

### Iniciar unha instalación nova

Nunha instalación nova, cando os servizos estean listos, preme **Configurar a verificación en dous pasos**. Engade a conta a unha aplicación de autenticación co QR ou a chave manual. Introduce o código actual en **Código de verificación** e preme **Verificar o código**. Se aparece a pantalla de recuperación, garda os códigos dun só uso, marca **Gardei os meus códigos de recuperación** e preme **Continuar**.

### Vincular un Servidor existente

Ao vincular un Servidor existente preme **Verificar o acceso**. Introduce a conta e o contrasinal se se solicitan e completa o segundo factor ou a recuperación que mostre a pantalla. Se se rexeita un código, comproba a conta e a hora do dispositivo. Garda o código de recuperación do Gateway separado dos códigos persoais. Marca **Gardei o código** e preme **Rematar a configuración**.

<!-- screen:setup-two-factor | Campo para introducir o código de verificación en dous pasos -->

[Completar a activación](#chapter-11)

## 11. Completar a activación

Cando apareza **ModuLinkr está listo**, revisa o resultado. Se aparece **Descargar o certificado da CA**, preme o botón e instala o certificado da CA no almacén de confianza do ordenador ou dispositivo desde o que abrirás o Gateway. Comproba que o certificado HTTPS presentado corresponde ao enderezo do Gateway.

Preme **Ir ao Gateway**. Primeiro aparece a benvida, que podes pechar con **Omitir**. Despois inicia sesión coa conta e o segundo factor. Se un servizo segue pendente ou falla, revisa o seu estado antes de considerar operativa a rede.

<!-- screen:setup-ready | Resumo de activación e acceso ao Gateway -->

[Obter a primeira lectura](../manual/gl.md#chapter-1)

## 12. Resolver problemas de posta en marcha

> **Importante**
>
> Comproba o estado antes de repetir unha instalación interrompida.

### Conexión interrompida

Se o navegador perde a conexión, a instalación pode continuar. Recupera o acceso ao Gateway e preme **Comprobar o estado** ou **Comprobar de novo** antes de iniciar outro intento. Se o Servidor está dispoñible, usa **Retomar a instalación** cando apareza. Preme **Ver detalles** para consultar a etapa do erro e, se está dispoñible, **Descargar diagnóstico**.

### Erro de instalación

Segundo o erro, comproba a conexión USB de datos da radio, que o paquete asinado estea completo e que a chave SSH e o acceso a `sudo` estean autorizados.

### Sesión caducada

Se se indica que a sesión de configuración caducou, obtén un código segundo o apartado [Obter o código de configuración e configurar LoRa](#chapter-4) e desbloquea de novo. Comproba o estado antes de repetir unha operación. Se se mostra unha chave SSH nova, autorízaa e comproba o acceso segundo o apartado [Comprobar o acceso SSH](#chapter-7).
