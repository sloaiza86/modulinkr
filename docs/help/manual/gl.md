# Manual de usuario de ModuLinkr

## 1. Comezar a usar ModuLinkr

Este manual parte dun Gateway e un Servidor activados. As accións dependen da conta e dos seus permisos.

[Completar a activación](../setup/gl.md#chapter-11)

Abre o enderezo HTTPS do Gateway e inicia sesión coa conta e o segundo factor cando se solicite. Se non recoñeces o certificado, comproba o enderezo e a autoridade antes de introducir credenciais. Se esqueces o contrasinal, usa a ligazón de recuperación se está dispoñible ou pide axuda ao administrador. Se perdes o segundo factor, usa os códigos persoais dun só uso gardados.

<!-- screen:manual-login | Pantalla de inicio de sesión do Gateway -->

<!-- screen:manual-overview | Resumo da rede con equipos, comunicacións e última lectura -->

Abre **Lirki** para consultar o manual ou os datos aos que tes acceso. Para cambiar o enderezo IP ou a rede Wi-Fi, abre a configuración do Gateway. O cambio pode interromper a conexión.

### Obter a primeira lectura

1. Para obter a primeira lectura, prepara o nodo con todas as fontes desconectadas, incluído o USB.
2. Monta o equipo do apartado [Engadir e configurar nodos](#chapter-6), o módem do apartado [Configurar LoRa e NB-IoT](#chapter-7) se usas un supernodo e cablea o bus e a alimentación do apartado [Engadir dispositivos Modbus](#chapter-8) sen dar tensión.
3. Despois conecta o Atom por USB, configura o nodo e o catálogo, garda os cambios e confirma o envío segundo o apartado [Engadir e configurar nodos](#chapter-6).
4. Comproba a lectura no detalle do nodo segundo o apartado [Consultar lecturas e facer escrituras](#chapter-9).

### Vega Clara

Os exemplos describen unha instalación de rega ficticia chamada Vega Clara. O nodo 3, Sector A, ten un dispositivo Modbus co enderezo 1. As lecturas de exemplo son 21,5 °C de temperatura, un 32 % de humidade do solo e 2,4 bar de presión. A temperatura procede do valor bruto 215 cunha escala de 0,1.

<!-- screen:manual-reading | Lecturas do nodo 3 no sector A de Vega Clara | Sector A · Nodo 3 · Temperatura · 21,5 °C -->

O nodo 8, Estación meteorolóxica, mide un vento de 6,4 m/s. O histórico de exemplo abrangue do 14 ao 20 de decembro de 2026 e remata o día 20 ás 10:30 CET. A alarma por riba de 6 m/s ilustra o procedemento e non é unha recomendación de limiar.

[Usar Lirki](#chapter-21)

## 2. Supervisar a rede

En [**Resumo da rede**](/?screen=overview) consulta o estado do Gateway, dos nodos e das comunicacións. Para revisar un equipo preme **Ver detalles** na súa tarxeta. A do [**Gateway**](/?screen=settings&section=system&equipment=gateway) ou do [**Servidor**](/?screen=settings&section=system&equipment=server) abre **Estado do sistema**. A do nodo abre o detalle con **Resumo**, **Actividade** e **Diagnóstico**. Os contadores son informativos.

Na tarxeta do Gateway ou do Servidor, selecciona o indicador que queres consultar. Toca a liña ou sitúa o punteiro sobre ela para consultar a hora, o valor e a unidade. Se faltan mostras, a liña interrómpese. Un punto illado representa unha soa lectura. Para examinar un pico, amplía a gráfica e escolle o período.

Unha comunicación recente non demostra que todas as lecturas sexan válidas. Revisa o seu estado no detalle do nodo segundo o apartado [Consultar lecturas e facer escrituras](#chapter-9) e a data de captura en [**Datos históricos**](/?screen=visualization), [Consultar datos históricos](#chapter-10). Para engadir o primeiro nodo, segue os pasos do apartado [Engadir e configurar nodos](#chapter-6).

### Localizar un nodo

Para localizar Sector A, escribe o seu nome en **Buscar nodo**. Comproba o intervalo de nodos mostrado e usa a paxinación se hai máis. Para comparar a evolución, escolle o período do gráfico da tarxeta. Se faltan nodos, borra a busca e selecciona **Tipo de escritura** para quitar o filtro de escritura. Para abrir o detalle de Sector A, preme a frecha da súa tarxeta.

- [Consultar a topoloxía e o mapa](#chapter-3)
- [Consultar o diagnóstico e as operacións](#chapter-18)

## 3. Consultar a topoloxía e o mapa

Abre [**Topoloxía**](/?screen=topology) para ver os equipos e as rutas de entrega observadas. Seleccionar un equipo centra o gráfico nel. A actividade consúltase no detalle do nodo, segundo o apartado [Consultar lecturas e facer escrituras](#chapter-9).

No móbil, cada tarxeta amosa o nome do equipo e, debaixo, o tipo e o número. Se o nome aparece cortado, toca a tarxeta para ver o nome completo e a ruta. Se o equipo non ten nome propio, só aparecen o tipo e o número.

<!-- screen:manual-topology | Ligazóns de radio entre o Gateway e os nodos de Vega Clara | 2 · Nodos con entrega dispoñible · 2 · Vía Gateway · 0 · Vía NB-IoT -->

### Localizar os nodos no mapa

Abre [**Mapa de nodos**](/?screen=locations) e usa **Buscar nodo** para localizar un nodo polo nome ou ID. Só se poden localizar os nodos con posición dispoñible. Unha localización fixa ou última coñecida non equivale necesariamente a unha posición GPS recente. Cando se mostre a data de captura, compróbaa antes de interpretar a posición.

- [Supervisar a rede](#chapter-2)

## 4. Configurar o Gateway

> **Importante**
>
> Antes de cambiar un enderezo, anota o actual, revisa o certificado e a orixe de acceso rexistrados e prepara outra vía de recuperación. Se usas Docker Compose, o anfitrión administra a interface de rede.

Con permisos de configuración, abre [**Configuración**](/?screen=settings&section=home). En [**Wi-Fi**](/?screen=settings&section=wifi) selecciona unha rede e preme **Conectar**. Para a IP ou o DNS de Wi-Fi ou [**Ethernet**](/?screen=settings&section=ethernet) abre **Configuración da rede**, axusta os datos e preme **Aplicar a configuración**. Se Ethernet está desconectada, preme **Gardar a configuración**. O perfil consérvase.

<!-- screen:manual-ethernet | Estado da interface Ethernet | eth0 · Conectada · Enderezo IPv4 · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Rede Wi-Fi actual e redes dispoñibles | Conectada · Vega Clara · wlan0 · WPA2 · Enderezo IPv4 · 192.0.2.42/24 -->

Cando se solicite, abre de novo o Gateway no enderezo indicado e preme **Conservar a conexión** antes de 120 segundos. Se non se confirma a tempo, agarda pola reversión automática e proba o enderezo anterior. Comproba o inicio de sesión, a radio e a conexión co Servidor.

### Configurar o proxy

O [**Proxy**](/?screen=settings&section=proxy) configúrase por separado. Escolle **Modo de conexión**, usa **Probar a conexión** e despois **Gardar**.

- [Configurar a seguridade e os certificados](#chapter-14)

## 5. Administrar o Servidor

En [**Configuración**](/?screen=settings&section=home), abre [**Servidor**](/?screen=settings&section=server). Comproba o destino e o estado de cada conexión. O Gateway envía as lecturas por MQTT interno e consulta o histórico mediante a API. Unha lectura visible no Gateway pode estar pendente de gardarse no Servidor.

### Probar a conexión MQTT

Abre [**MQTT interno**](/?screen=settings&section=mqtt). Comproba o nome do equipo en **Servidor** e o valor de **Porto**. Usa os datos do servizo interno da instalación. Os accesos a MQTT externo serven para conectar outros clientes.

Preme **Probar a conexión**. O botón indica que a proba está en curso. Agarda polo resultado. A proba non garda os cambios. Se funciona e queres conservar o novo destino, preme **Gardar a conexión**. Se falla, revisa o enderezo e o certificado antes de repetir a proba.

### Comprobar o acceso ao histórico

Abre [**API do historial**](/?screen=settings&section=database). En **URL da API**, comproba o enderezo HTTPS do Servidor. Podes incluír a ruta `/api/v1`. Non introduzas aquí un enderezo de PostgreSQL.

Preme **Probar a conexión**. O botón indica que a proba está en curso. Agarda polo resultado. A proba non garda os cambios. Se funciona e queres conservar o novo destino, preme **Gardar a conexión**. Se falla, revisa o enderezo e o certificado antes de repetir a proba.

### Estado do sistema

En [**Resumo da rede**](/?screen=overview), preme **Ver detalles** na tarxeta do [**Gateway**](/?screen=settings&section=system&equipment=gateway) ou do [**Servidor**](/?screen=settings&section=system&equipment=server) para abrir **Estado do sistema**.

<!-- screen:manual-system | Uso de recursos do Gateway e estado dos servizos | Gateway · Recursos · CPU · 24,5 % · Memoria · 29 % -->

O reconto distingue fallos, servizos principais desactivados e servizos sen datos. Omite os servizos opcionais desactivados. BACnet/IP móstrase no Gateway. MQTT externo, PostgreSQL de só lectura e MCP móstranse no Servidor cando os seus estados están dispoñibles. Se faltan datos actuais, revisa a data, a rede e o certificado.

**Cambiar o enderezo do visor**

Na ficha do Gateway, **Enderezo de acceso** indica o enderezo co que abriches o visor. **Enderezo configurado** amosa o que se usa para iniciar sesión. Só un administrador pode cambialo. O cambio non modifica o IP local nin o nome do Gateway.

> Comproba primeiro que o novo nome xa leva ao mesmo Gateway e que o certificado é válido para ese nome. O cambio de enderezo non configura o DNS, o túnel nin o certificado.

1. Preme **Cambiar o enderezo** e escribe o novo enderezo HTTPS, sen rutas nin parámetros.
2. Preme **Comprobar o enderezo**. Agarda a que ModuLinkr confirme que o enderezo corresponde a este Gateway.
3. Preme **Abrir o novo enderezo** e inicia sesión coa mesma conta de administrador coa que solicitaches o cambio. Comproba que ves o mesmo Gateway e os mesmos nodos.
4. Na nova sesión, preme **Confirmar o cambio**. O enderezo anterior consérvase ata que confirmes o cambio.

Se pechas o visor, volve á ficha do Gateway e preme **Revisar o cambio**. Podes completar a operación desde o novo enderezo ou premer **Cancelar o cambio** para conservar o anterior.

Se o certificado non é válido, se abres outro Gateway ou se non podes iniciar sesión, detente. Conserva o acceso anterior e revisa o destino e o certificado antes de volver tentalo.

- [Consultar o diagnóstico e as operacións](#chapter-18)
- [Crear e restaurar copias de seguranza](#chapter-17)

## 6. Engadir e configurar nodos

O nodo usa Atom Lite e unha base Atom DTU LoRaWAN. Escolle a referencia rexional e unha antena para a banda do lugar de uso. A radio do Gateway, a base e as súas antenas deben admitir a mesma frecuencia segundo a normativa local. M5Stack ofrece referencias rexionais como A152-EU868, A152-US915 e A152-CN470. O supernodo engade NB-IoT 2 Unit, SIM, antena móbil e cable Grove. Comproba modelos e revisión física antes da montaxe.

> **Importante**
>
> Antes de seleccionar, dar de alta ou recuperar un equipo, le a referencia impresa na radio LoRa e na base LoRa do nodo. Comproba na etiqueta ou na ficha do fabricante que cada radio e a súa antena admiten a banda escollida.

EU868 require unha radio LoRa HF e CN470 unha radio LoRa LF. Para AS923, comproba a variante rexional e a referencia da base. Se a referencia é ilexible ou a banda non coincide, detén o proceso ata identificar o equipo e a antena.

A confirmación só indica que a radio aceptou os parámetros: non identifica a antena nin demostra que a variante física sexa correcta. Unha perda de ligazón en servizo non demostra por si soa unha incompatibilidade.

O [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) incorpora ESP32-PICO-D4. A [Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) é a base A152-EU868, con RS-485 e banda de 863 a 870 MHz. ModuLinkr require unha revisión con radio RAK3172-E baseada en STM32WLE5. Confirma a referencia antes de adquirila. A base anterior LoRaWAN868 con ASR6501 non é equivalente. Usa unha antena adecuada para a banda. A [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) do supernodo incorpora o módem SIM7028. O Atom e o RAK teñen firmware independente. Durante a alta compróbase a radio e pódese preparar a versión admitida.

As ilustracións e os pasos de montaxe, cableado e preparación da radio usan a A152-EU868 como exemplo. Noutra variante, comproba o esquema, os bornes, a alimentación, a polaridade e a compatibilidade co firmware antes de usala ou actualizar a radio. Escoller unha rexión non acredita esa compatibilidade.

<!-- figure:08 | Atom Lite, base e antena do nodo; módem, SIM e antena móbil adicionais do supernodo -->

Co conxunto sen alimentación, aliña os conectores do Atom Lite cos da base DTU e acóplaos segundo a forma dos conectores, sen forzalos. Conecta a antena LoRa adecuada á base antes de alimentala.

<!-- figure:09 | Acoplamento do Atom Lite á base DTU cos conectores orientados correctamente -->
<!-- figure:10 | Antena LoRa fixada á base do nodo -->

Se é un supernodo, prepara agora o módem do apartado [Configurar LoRa e NB-IoT](#chapter-7). Despois cablea o bus e a alimentación segundo a parte física do apartado [Engadir dispositivos Modbus](#chapter-8), con todas as fontes desconectadas. Volve a esta sección para dar de alta o nodo por USB. Aínda non alimentes o conxunto.

### Dar de alta por USB

1. Abre o Gateway con Chrome ou Edge no ordenador. O USB alimenta o Atom e a súa base. Desconecta a fonte de alimentación externa da base antes de conectar o USB e mantena desconectada mentres o uses. Conecta o Atom ao ordenador cun cable USB de datos. Deixa a radio LoRa conectada ao Gateway.

<!-- figure:14 | USB de datos do Atom conectado ao ordenador que executa o navegador -->

2. En [**Configuración**](/?screen=settings&section=home) abre [**Nodos**](/?screen=settings&section=nodes), selecciona **Engadir un nodo** e preme **Escoller o nodo por USB**.
3. Selecciona e autoriza o porto do Atom no navegador. Se xa ten configuración, o asistente ofrece **Editar a configuración** ou **Configurar como novo**. Conserva a existente se queres editala. Un Atom novo sen identidade pódese seleccionar para a primeira preparación.

<!-- screen:manual-node-usb | Pantalla de alta de nodo coa opción de selección por USB -->

4. Revisa **Identidade**, asigna un número dispoñible e configura **Comunicacións**. En **Modbus** engade o dispositivo e a lectura segundo o apartado [Engadir dispositivos Modbus](#chapter-8). Garda o dispositivo no borrador.
5. En **Revisar e gardar** escolle **Gardar a configuración**. Na confirmación, revisa o destino e o aviso sobre a preparación do Atom ou a actualización do RAK. Confirma con **Gardar a configuración**. Mantén o USB de datos conectado ata que se confirme o gardado.

Se se perde a conexión ou o envío queda pendente de confirmación, volve conectar o mesmo nodo por USB e preme **Ler a configuración**. Compara a configuración do nodo coa que querías gardar. Repite o envío só se comprobas que non se aplicaron os cambios.

Se o nodo aplicou os cambios e só falta confirmar a copia, non os volvas enviar. O Gateway volve tentar confirmala. Co firmware 1.1.0 do nodo e unha clave de recuperación activa, pode confirmar a distancia a recepción dunha copia que xa ten rexistrada. Se segue pendente, volve conectar o mesmo nodo por USB e preme **Ler a configuración**. Nas versións anteriores pode ser necesario este paso.

Se o nodo rexeita outro envío por falta de espazo para protexer a copia pendente, resolve primeiro a incidencia por USB. Para comparar todo o contido, incluídas as credenciais, tamén cómpre ler a configuración por USB. A confirmación a distancia só acredita a recepción da copia.

Unha vez confirmado o gardado, desconecta o cable USB de datos do ordenador. Alimenta o nodo só pola vía escollida no apartado [Engadir dispositivos Modbus](#chapter-8). Na A152-EU868, se usas o porto USB-C do Atom Lite, conecta unha fonte de 5 V e non conectes outra fonte á entrada de alimentación da base. Se usas a entrada da base, deixa desconectado o USB do Atom. Alimenta por separado o dispositivo Modbus coa tensión e polaridade indicadas polo fabricante. Abre o detalle do nodo e comproba a lectura segundo o apartado [Consultar lecturas e facer escrituras](#chapter-9).

Para editar un nodo existente, abre [**Configuración**](/?screen=settings&section=home), [**Nodos**](/?screen=settings&section=nodes) e [**Editar o nodo**](/?screen=settings&section=nodes&tab=edit), selecciona **Por USB** e preme **Ler a configuración** antes de modificalo.

### Ler e enviar a configuración pola rede

En **Vía de conexión**, escolle **Pola rede (LoRa ou NB-IoT)**, selecciona o nodo e preme **Ler a configuración**. Mentres se amosa **Establecendo comunicación co nodo**, o Gateway escolle a vía automaticamente. O cadro de progreso indica a tecnoloxía empregada en canto se coñece.

Preme **Pechar** para saír do editor e seguir traballando. A lectura continúa no Gateway. Só podes premer **Cancelar** se a lectura por LoRa segue na cola e admite a cancelación. Preme **Ver progreso** na ficha do nodo ou no editor para retomar o seguimento.

Cando chegue o aviso, abre a campá e preme **Ver o nodo** e despois **Abrir a configuración lida**. Tamén podes recuperar o resultado desde **Escoller o nodo**, mesmo despois de volver iniciar sesión. A consulta non inicia outra lectura. Se hai cambios sen gardar, consérvase o borrador. Gárdao ou descártao antes de abrir o resultado. A lectura pola rede omite as credenciais.

Tras o envío, comproba na ficha do nodo a data, a hora, a vía e o identificador da operación. **Pendente** indica que o Gateway agarda polo nodo e **Enviando**, que a transferencia está en curso. Só **Configuración aplicada** confirma que o nodo aplicou os cambios. Se os rexeita, consulta o motivo e segue a indicación que se amosa.

Se aparece **Sen confirmar**, consulta a operación orixinal na ficha ou no aviso da campá. A consulta non repite a orde. Se segues sen resposta, le a configuración e compara os valores antes de decidir se debes volver enviala.

Cando remate a lectura, abre **Comunicacións**. Se o cifrado está activado, o campo **Chave de rede** amosa **Sen cambios**. Para cambiar a chave, abre [**Rede LoRa**](/?screen=settings&section=mesh) e escolle **Programar un cambio coordinado**.

En **NB-IoT do supernodo**, deixa en branco os campos **Usuario APN** e **Contrasinal APN** para conservar os valores actuais. O nodo gárdaos, pero non os devolve nas lecturas pola rede. É normal que os campos aparezan baleiros. Para enviar novos valores precisas unha conexión protexida. Para borralos, conecta o nodo por USB.

Unha configuración gardada no borrador aínda non está aplicada ao nodo. Comproba o resultado e a sincronización co Servidor. Revisa o destino antes de substituír a identidade.

### Interpretar o LED do Atom Lite

Observa o LED do Atom Lite no nodo ou no supernodo. En verde, amarelo ou ciano, a luz fixa indica que se recibiu unha confirmación recente. Se alterna un segundo acesa e outro apagada, falta esa confirmación.

<!-- figure:24 | Localización do LED de estado do Atom Lite no nodo e no supernodo -->

- **Branco.** O equipo está a arrancar.
- **Azul intermitente.** A hora aínda non se sincronizou ou non se atopou unha vía de envío. Se continúa, comproba a ligazón LoRa e, nun supernodo, o rexistro NB-IoT.
- **Verde.** A vía é LoRa. A luz fixa indica que o Gateway confirmou a recepción.
- **Amarelo.** A vía pasa por un supernodo. A luz fixa indica que este se fai cargo da mostra para reenviala. Isto non confirma que chegase ao Servidor.
- **Ciano.** Nun supernodo, a luz fixa indica que o broker MQTT confirmou a publicación por NB-IoT.
- **Vermello fixo.** Falta a configuración, non é válida ou hai un fallo que impide iniciar a comunicación. Comproba a configuración e a radio.
- **Vermello con intermitencia lenta.** Non hai unha vía de envío despois de esgotar os intentos. Comproba a cobertura e a ligazón LoRa ou o rexistro NB-IoT, segundo o equipo.
- **Dous escintileos vermellos rápidos cada 6 segundos.** Aparecen sobre a indicación normal e sinalan polo menos tres ciclos Modbus consecutivos con fallos. Revisa o bus e o dispositivo.
- **Violeta intermitente rápido.** O equipo está a recibir firmware. Mantén a alimentación.
- **Violeta fixo.** O equipo pode estar a preparar a radio RAK ou a instalar firmware antes de reiniciarse. Mantén a alimentación.

Se a incidencia persiste, consulta o diagnóstico por USB do apartado [Consultar o diagnóstico e as operacións](#chapter-18).

- [Configurar LoRa e NB-IoT](#chapter-7)
- [Engadir dispositivos Modbus](#chapter-8)

## 7. Configurar LoRa e NB-IoT

O nome comercial da base inclúe LoRaWAN. ModuLinkr usa LoRa P2P e non precisa infraestrutura LoRaWAN. **Actuar como repetidor** retransmite por LoRa e non precisa módem. **Ofrecer unha conexión móbil a nodos veciños** usa a conexión NB-IoT dun supernodo para os nodos veciños. Os parámetros compartidos xestiónanse en [**Rede LoRa**](/?screen=settings&section=mesh). Estes axustes escóllense en **Comunicacións** durante a alta do nodo, despois de montar o equipo.

En **Rede LoRa**, escolle **Rexión** e axusta **Frecuencia (Hz)** segundo o lugar de uso e a normativa local. A frecuencia debe ser a mesma no Gateway e nos nodos e estar dentro da banda das súas radios e antenas. O selector ofrece EU868, US915, CN470 e AS923. Escoller unha opción non verifica a compatibilidade física.

**Preparar o módem NB-IoT**

Precísase unha nano-SIM da operadora con NB-IoT activo que estea lista ao acender o equipo, sen solicitar o PIN. O firmware non o introduce, polo que a conexión NB-IoT non chega a configurar o APN nin a rexistrarse se a tarxeta o solicita. Consulta coa operadora como preparar a tarxeta antes da montaxe.

A [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B incorpora o SIM7028. Antes de abrila, desconecta a alimentación e o cable Grove.

1. Na cara traseira identificada pola etiqueta, retira os tres parafusos coa chave Allen subministrada e levanta a tapa con coidado.
2. Ao abrir vese o reverso da placa. Sácaa con coidado e dálle a volta para acceder ao lector interior. Mantén conectado o cable fino da antena, sen tirar del nin tensalo.
3. Desliza a presilla metálica na dirección marcada OPEN e levántaa.
4. Apoia a nano-SIM cos seus contactos cara aos do lector facendo coincidir a esquina recortada coa forma do aloxamento.
5. Baixa a presilla e deslízaa cara a LOCK. Se a túa revisión é diferente, comproba as súas marcas.
6. Volve xirar a placa e colócaa na posición orixinal sen beliscar o cable. Coloca a tapa e fixa os tres parafusos.

<!-- figure:11 | Tapa traseira da U111-B con tres parafusos, xiro da placa, lector interior, presilla OPEN/LOCK e nano-SIM -->

7. Unha vez pechado o módem, conecta a antena móbil exterior ao conector SMA da U111-B.

<!-- figure:12 | Antena móbil exterior conectada ao conector SMA da U111-B pechada -->

8. Conecta o cable Grove entre o módem e o porto Grove do Atom Lite. O porto Grove da base DTU ten outros sinais e non é intercambiable. Se hai dúbidas, contrasta as marcas e a revisión física.

Nos modelos indicados, o porto Grove do Atom Lite expón GPIO 26 e 32. O da base DTU expón GPIO 25 e 21. O Atom recibe datos do módem por GPIO 32 e envíallos por GPIO 26. Comproba os sinais e a revisión antes de conectar.

<!-- figure:13 | Cable Grove entre NB-IoT 2 Unit e o porto do Atom Lite, distinto do porto da base -->

Co módem pechado e todas as fontes desconectadas, segue o cableado do apartado [Engadir dispositivos Modbus](#chapter-8) sen alimentar o conxunto.

### Configurar a rede LoRa

[Obter o código de configuración](../setup/gl.md#chapter-4)

Antes de dar de alta o nodo, comproba que a rexión e a frecuencia coinciden coas do Gateway.

En [**Rede LoRa**](/?screen=settings&section=mesh), baixo **Parámetros compartidos**, comproba a rexión, a frecuencia en MHz e o número de nodos. Introduce a frecuencia en Hz. Mentres editas os campos, **En uso** segue a amosar os valores aplicados.

Le o aviso antes de escoller **Gardar só no Gateway** ou **Programar un cambio coordinado**. Se só cambias a configuración do Gateway, os nodos poden perder a conexión. O cambio coordinado só se pode facer dentro da mesma rexión.

### Configurar o supernodo

Durante a alta por USB do apartado [Engadir e configurar nodos](#chapter-6), en **Identidade** escolle **Tipo** e despois **Nodo** ou **Supernodo (con NB-IoT)**. Configura as canles en **Comunicacións**.

En **Comunicacións**, dentro de **NB-IoT do supernodo**, introduce en **APN** o valor proporcionado pola operadora, cun máximo de 32 bytes. Se a operadora require autenticación, comproba con ela que xa está configurada na SIM ou no módem. **Usuario APN** e **Contrasinal APN** non desbloquean a SIM nin substitúen no módem a autenticación configurada pola operadora. Despois de gardar no apartado [Engadir e configurar nodos](#chapter-6), comproba o rexistro móbil e a conexión MQTT e confirma que unha mostra nova chegou ao Servidor. A cobertura soa non acredita a entrega. Non compartas credenciais.

- [Engadir e configurar nodos](#chapter-6)
- [Engadir dispositivos Modbus](#chapter-8)

## 8. Engadir dispositivos Modbus

Identifica o modelo e a revisión da base e do dispositivo de campo. Desconecta todas as fontes, incluído o USB, e verifica a ausencia de tensión. Consulta as marcas e a documentación de cada equipo. Na A152-EU868, as marcas son `485B`, `485A`, `9-24V` e `GND`. Non deduzas a función dos bornes pola súa posición nas figuras nin pola cor dos cables.

As figuras e o cableado deste artigo corresponden á A152-EU868. Para outra revisión, consulta o seu esquema e as especificacións antes de conectar ou alimentar.

Co Atom Lite arriba e as entradas dos cables cara a ti, os parafusos quedan debaixo. Mantén esa orientación da regreta de conexión solta ao comparala coas marcas da base. Se xiras a peza para ter os parafusos arriba ao mirar as entradas, a orde aparente invértese.

> **Importante**
>
> Comproba por separado a tensión e a polaridade admitidas por cada equipo. Nunca apliques tensión de campo a A, B, USB nin Grove.

<!-- figure:15 | Entradas da regreta laranxa de catro polos segundo as marcas da base -->

### Conectar o bus

1. Comproba nos esquemas dos dous equipos que bornes corresponden ao par de datos. As denominacións A e B poden variar segundo o fabricante. Ademais do par, o bus Modbus de dous fíos precisa un terceiro condutor para o común de sinal. Na A152-EU868 corresponde a `GND`.
2. Coa regreta solta e sen tensión, introduce cada condutor do par de datos no seu borne e aperta os parafusos sen deixar fíos de cobre soltos.

<!-- figure:16 | Preparación do par A/B e aperta vista desde abaixo, sen xirar a regreta -->

Identifica o común no esquema da sonda antes de conectala. Se a ficha só indica A e B e non aclara a referencia, detente e consulta o fabricante.

- Se hai un condutor `COM` independente, úsao como común do bus. Se o porto RS-485 está illado, mantén o illamento entre ese común e a alimentación.
- Nunha sonda de catro fíos, usa o retorno de alimentación como común só se o especifica o fabricante. Se xa hai un percorrido común previsto entre os equipos, compróbao e non o dupliques.

Conecta o par e o común á sonda segundo o seu esquema. As figuras amosan o bus xa conectado. Polo de agora, deixa libre o extremo do común que vai ao nodo.

<!-- figure:20 | Exemplo de sonda de temperatura con alimentación propia e común de sinal separado -->
<!-- figure:20B | Sonda de temperatura de catro fíos. Esta conexión só se aplica se o fabricante indica que o negativo de alimentación da sonda tamén serve como común do bus. -->

3. Con todo sen tensión, escolle só unha das seguintes opcións e prepara as conexións sen conectar aínda ningunha fonte.

   - Se vas alimentar o Atom Lite con 5 V por USB-C, conecta o común do bus ao borne `GND` da base e deixa libre `9-24V`. Non conectes unha fonte á entrada da base.
   - Se vas alimentar o nodo pola base, deixa desconectado o USB do Atom e conecta o condutor positivo da fonte do nodo, sen tensión, ao borne `9-24V`. O común do bus e o retorno da fonte do nodo comparten `GND`. Usa un conector de derivación externo con tres entradas unidas electricamente, axeitado para os condutores e a corrente. Conecta por separado ás súas entradas un condutor curto desde `GND`, o negativo da fonte do nodo e o común do bus. Usa un condutor por borne e por entrada.

   Prepara por separado a alimentación do dispositivo Modbus coa tensión e a polaridade que indique o fabricante. Nos exemplos con `COM` independente, o negativo da fonte da sonda queda fóra da derivación do nodo. Mantén todas as fontes desconectadas.

<!-- figure:18 | Conexión do común a GND segundo a alimentación do nodo, sen mostrar A/B -->

A guía Modbus serie esixe conectar o común directamente á terra de protección (`PE`), preferiblemente nun único punto do bus. Require cable apantallado e conectar a pantalla a `PE` nun extremo de cada cable. A pantalla non substitúe o común. Comproba estas conexións no esquema da instalación. Non improvises pontes no nodo.

4. Para varios dispositivos, conecta o bus en cadea e asigna un enderezo Modbus distinto a cada un. Evita derivacións longas.
5. Comproba se hai terminación integrada ou activada nos dous extremos. Se fai falta, coloca entre A e B unha resistencia adecuada para o cable e os equipos no extremo correspondente. Non dupliques terminacións nin as coloques en equipos intermedios.

<!-- figure:17 | Terminación entre A e B só onde se precisa -->
<!-- figure:21 | Cadea Modbus con común de sinal e terminacións nos extremos -->

6. Insire a regreta na base sen tensión, cos parafusos cara abaixo. Comproba a suxeición e a alimentación prevista para cada equipo. Non conectes aínda as fontes.

<!-- figure:19 | Inserción da regreta sen tensión, con A/B e o común conectados (opción USB-C) -->
<!-- figure:22 | Nodo con radio LoRa, alimentación por USB-C e sonda de temperatura -->
<!-- figure:22B | Nodo alimentado pola base. A ampliación mostra o negativo da fonte do nodo unido ao común do bus. O negativo da fonte da sonda queda separado. -->
<!-- figure:23 | Supernodo con módem, alimentación por USB-C e sonda de temperatura -->

Co cableado rematado e o conxunto aínda sen alimentación, volve ao apartado de alta por USB do apartado [Engadir e configurar nodos](#chapter-6). O catálogo seguinte configúrase durante esa alta.

### Definir e comprobar o catálogo

Durante a alta do apartado [Engadir e configurar nodos](#chapter-6) abre **Modbus**. Axusta velocidade, paridade e os demais parámetros do porto segundo o dispositivo. Selecciona **Engadir un dispositivo** e introduce o seu enderezo Modbus.

<!-- screen:manual-modbus-port | Parámetros do porto Modbus do nodo | Velocidade de transmisión · 9600 · Paridade · Ningunha (N) · Bits de parada · 1 · Engadir un dispositivo -->

<!-- screen:manual-modbus-device | Identificación e enderezo do dispositivo Modbus | Modbus 1 · Enderezo Modbus 1 · Lecturas · Escrituras -->

Abre **Lecturas**, preme **Engadir unha lectura** e define a lectura cos datos do fabricante. Neste exemplo, para o sensor de enderezo Modbus 1 do nodo 3, selecciona **Rexistros de retención** para a función 0x03. Usa o rexistro 0 en base cero, tipo `int16`, escala 0,1 e unidade °C. O valor bruto 215 representa 21,5 °C. Comproba antes o manual e os parámetros do dispositivo. Preme **Gardar os cambios**. A lectura queda no borrador.

<!-- screen:manual-modbus-read | Rexistro, tipo e escala da lectura de temperatura | Rexistros de retención · 0x03 · Enderezo do rexistro · 0 · int16 · Escala · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Lectura de temperatura no borrador do dispositivo | Modbus 1 · Temperatura · Rexistros de retención · Gardar o dispositivo -->

Se o fabricante admite unha escritura concreta, abre **Escrituras** e preme **Engadir unha escritura**. Define a operación, o enderezo e os valores admitidos. Configura a confirmación e a lectura asociada cando corresponda. Preme **Gardar os cambios**. A escritura queda no borrador.

<!-- screen:manual-modbus-write | Opción para engadir unha escritura admitida polo dispositivo | 0 escrituras · Engadir unha escritura -->

Preme **Gardar o dispositivo**. O dispositivo queda no borrador. Despois segue o gardado e a confirmación do apartado [Engadir e configurar nodos](#chapter-6) para aplicar a configuración ao nodo.

En [**Consola Modbus**](/?screen=modbus) escolle o modo **Guiado** ou [**RAW manual**](/?screen=modbus&tab=manual) e despois o nodo e o dispositivo. Comproba que o enderezo do rexistro está en base cero. Revisa o destino e a orde antes de premer **Enviar a orde** e consulta a resposta. Unha operación que modifica o equipo require confirmación adicional. Non executes unha escritura como proba. Se o resultado non se confirma, comproba o estado físico antes de repetir.

<!-- screen:manual-modbus | Consola Modbus coa selección do destino e unha consulta preparada | 0x03 · Ler rexistros de retención · Enderezo inicial (base 0) · 0 · Número de rexistros · 1 · 01 03 00 00 00 01 84 0A -->

### Configurar con Lirki

> **Importante**
>
> Antes de usar **Configurar con Lirki**, comproba que o provedor, o modelo e a chave API estean configurados en [**Asistente de IA**](/?screen=settings&section=ai).

1. Co dispositivo Modbus aberto, preme **Configurar con Lirki** antes de **Gardar o dispositivo**. Se xa o gardaches, volve abrilo con **Editar**.
   - Introduce o **Modelo do dispositivo** ou achega o **Manual en PDF**.
   - Ao premer **Analizar**, ModuLinkr envía ao provedor configurado o modelo do dispositivo, se o indicas, e o ficheiro, se anexas un PDF. A análise pode xerar custos.
   - Preme **Analizar**. As propostas solicítanse no idioma actual do visor.

<!-- screen:manual-modbus-lirki | Datos do dispositivo que se lle poden enviar a Lirki para a análise | Escribe o modelo do dispositivo ou achega o manual. · Outro (compatíbel con OpenAI) recibirá o modelo do equipo para buscar a súa documentación. A consulta pode xerar custos. -->

2. En **Lecturas** e **Escrituras**, marca **Incluír** nas propostas que queiras. Se aparece **Pendentes**, revisa ese apartado. Contrasta as referencias, funcións, enderezos e formatos co manual do fabricante. Revisa a escala e o desprazamento, tamén nas lecturas dixitais cando estean documentados.

3. Se se propoñen o modo de lectura agrupada ou individual e a pausa entre transaccións do dispositivo, comproba que consten na documentación e escolle os que queiras incorporar. A pausa entre transaccións non é o período de mostraxe.

4. Para revisar, por exemplo, a pausa entre transaccións, preme **Pedir a revisión**, escribe a túa indicación, preme **Enviar a Lirki** e comproba a proposta antes de engadila ao borrador.

5. Abre **Axustar o control**. Para escribir nun rexistro, escolle **Entrada numérica**, **Lista de opcións** ou **Botón de acción**. Para as bobinas, usa **Interruptor**. Revisa os valores admitidos polo rexistro, a localización, a confirmación e a lectura asociada opcional. A vista previa non envía ordes. Preme **Gardar os cambios** para volver á táboa.

6. Despois de marcar a escritura, se aparece **Engadir lecturas de comprobación**, úsao para incluír as que falten. Para unha escritura existente, selecciona **Actualizar só a presentación** se a queres modificar. Consérvanse o seu identificador e o rexistro.

7. Preme **Revisar as modificacións** e comproba o destino e os cambios. Se hai actualizacións ou cambios no modo ou na pausa, preme **Aplicar ao borrador**. Se só hai operacións novas, preme **Engadir ao borrador**. Isto non executa escrituras nin envía a configuración ao nodo.

Preme **Gardar o dispositivo**. O dispositivo queda no borrador. Despois segue o gardado e a confirmación do apartado [Engadir e configurar nodos](#chapter-6) para aplicar a configuración ao nodo.

- [Consultar lecturas e facer escrituras](#chapter-9)
- [Usar Lirki](#chapter-21)

## 9. Consultar lecturas e facer escrituras

En [**Resumo da rede**](/?screen=overview), preme a frecha da tarxeta do nodo Sector A. No exemplo, o seu dispositivo Modbus ten o enderezo 1. Busca en **Lecturas** da lapela **Resumo** o nome configurado para a súa temperatura. Coa escala 0,1, o valor bruto 215 equivale a 21,5 °C. Compara **Última lectura** con **Última actividade**. O nodo pode transmitir despois de capturar a mostra.

Para comprobar o estado das lecturas, consulta o indicador Modbus ao pé do detalle. Sitúa o punteiro encima ou tócao nunha pantalla táctil. Se falla a seguinte consulta, 21,5 °C segue sendo o último valor válido, non unha medición nova. A fila pode indicar **Sen datos**. Para comprobar cando se rexistrou a temperatura, consulta [**Datos históricos**](/?screen=visualization), [Consultar datos históricos](#chapter-10).

### Comprobar o destino dunha escritura

Se o nodo dispón de controis, a sección **Escrituras** aparece debaixo de **Lecturas** na lapela **Resumo**. Como exemplo independente, revisa unha consigna configurada noutro dispositivo e observa o destino e os límites sen tocar o control nin cambiar valores.

> **Importante**
>
> Antes dunha orde real comproba o nodo, o dispositivo, o valor e o posible efecto físico.

Un interruptor pode enviar a orde ao cambiar de estado. Para valores ou opcións usa **Aplicar** e para accións **Executar**. Só aparece unha confirmación adicional se está configurada para esa escritura. Consulta o resultado e a lectura asociada se existe. A aceptación non demostra por si soa o cambio físico. Se queda sen confirmar, inspecciona o equipo antes de repetir.

En **Actividade** revisa a data e o resultado da orde, incluído o valor verificado cando exista. En **Diagnóstico** comproba a ruta dos datos, o sinal LoRa e o último fallo rexistrado se está dispoñible.

- [Resolver problemas](#chapter-19)

## 10. Consultar datos históricos

Abre [**Datos históricos**](/?screen=visualization). Selecciona as medidas ou escrituras que queiras consultar. No móbil, abre **Datos**; o número indica as seleccións actuais. Escolle os datos e preme **Listo**. Podes usar **Buscar por nome** e agrupar **Por nodo**.

Para o exemplo de Vega Clara, selecciona o vento da Estación meteorolóxica. En **Escoller datas e horas**, indica do 14 de decembro de 2026 ás 00:00 ao 20 de decembro ás 10:30 CET e preme **Mostrar o período**. Comproba o intervalo mostrado e a unidade m/s. A última mostra do exemplo é 6,4 m/s.

Para exportar datos necesitas permiso tanto para consultar as lecturas como para exportalas.

As medidas aparecen no gráfico e as escrituras nunha táboa. Só con medidas, usa **Descargar CSV**. Se seleccionas medidas e escrituras aparecen **CSV de medidas** e **CSV de escrituras**. A descarga de escrituras require rexistros na táboa.

Para conservar a selección e o período neste navegador, abre **Vistas gardadas**, preme **Gardar a vista actual**, escribe o nome e confirma con **Gardar a vista**. Podes volver escoller a vista desde ese menú.

**Se faltan mostras**

Se o gráfico indica **Non hai mostras neste período**, conserva a selección e proba outro período. Comproba a data de captura e a conexión co Servidor. Un intervalo sen mostras non é un valor cero.

Podes pedirlle a **Lirki** os intentos de lectura dun punto, a tendencia ou un ficheiro CSV. Para programar un informe privado, escolle o punto, a frecuencia diaria ou semanal e a hora local. Comproba o fuso horario. O Gateway conserva os cinco últimos informes de cada programación. Pídelle a Lirki que che amose os teus informes.

<!-- screen:manual-history | Histórico do vento da Estación meteorolóxica do 14 ao 20 de decembro de 2026 -->

- [Resolver problemas](#chapter-19)

## 11. Configurar alarmas e notificacións

Para xestionar regras e destinatarios necesitas permiso para consultar as alarmas e xestionar as regras. Só o administrador pode configurar SMTP.

Para rexistrar alarmas non fai falta configurar o correo, pero cada regra require polo menos un destinatario con enderezo verificado. Para recibir avisos por correo, introduce os datos do servidor en [**Configuración SMTP**](/?screen=settings&section=smtp), preme **Gardar a configuración**, indica o destinatario de proba e usa **Enviar correo de proba**. Comproba que a mensaxe chega á caixa de entrada. Se necesitas verificar un enderezo, gárdao en [**A miña conta**](/?screen=settings&section=account). Se está pendente de verificar e o envío de correo está dispoñible, preme **Enviar a ligazón de verificación** e usa a ligazón da mensaxe antes de escollelo como destinatario.

<!-- screen:manual-profile | Enderezo de correo e estado de verificación da conta | Datos persoais · Irene Alba · Contacto · Correo electrónico -->

En [**Xestión de alarmas**](/?screen=settings&section=alarms) abre **Regras**, preme **Crear unha regra** e escolle a orixe, condición, limiar cando corresponda e polo menos un destinatario con enderezo verificado. Para que a alarma se active cando o vento supere os 6 m/s, escolle a lectura da velocidade do vento, selecciona **Lectura por riba do limiar** e introduce 6 se a unidade é m/s. Marca **Activar a regra** e preme **Gardar a regra**.

Cunha condición de proba segura, comproba a apertura en **Activas** e a recuperación en **Historial**. Se configuraches o correo, revisa o resultado do envío. A aceptación polo servidor de correo non garante por si soa a entrega á caixa de entrada. Consulta [**Notificacións**](/?screen=overview&panel=notifications) e a súa data.

A notificación de recuperación é opcional. Se está activada e configuraches o correo, comproba tamén o envío cando a condición volva á normalidade.

**Eliminar unha regra**

> **Importante**
>
> Ao eliminar unha regra pecharanse as súas alarmas abertas e cancelaranse os avisos pendentes. Conservarase o historial.

Para eliminar unha regra, preme **Editar** e despois **Eliminar regra**.

**Crear unha regra con Lirki**

Para crear unha regra no chat, pídelle a **Lirki** que te avise cando a velocidade do vento supere os 6 m/s. Comproba o sensor, a unidade e os destinatarios. Unha lectura de 6 m/s exactos non activa esta regra. Se falta configurar o SMTP, podes facelo e retomar a regra ou continuar sen correo. Confirma cada cambio por separado e comproba a regra en [**Xestión de alarmas**](/?screen=settings&section=alarms).

No exemplo de Vega Clara, 6,4 m/s supera o limiar de 6 m/s. Esa comparación non confirma por si soa o envío dun aviso.

<!-- screen:manual-alarm | Alarma de vento activa en Vega Clara -->

- [Resolver problemas](#chapter-19)

## 12. Conectar outras ferramentas

Cada integración ten os seus permisos. Para que unha conta poida activar e desactivar MQTT externo sen crear clientes nin modificar BACnet/IP, concédelle só os permisos de consulta do estado e de activación de MQTT externo.

Para escoller puntos ao crear un acceso a MQTT externo ou MCP necesitas permiso para configurar o servizo e xestionar os seus accesos e credenciais. Só o administrador pode autorizar escrituras externas ou reactivar un servizo que as conserve. O permiso para escribir desde o visor é independente.

PostgreSQL externo é só de lectura. Actívase ao crear o primeiro cliente. Necesitas permiso para xestionar os accesos e as credenciais dese servizo.

Unha escritura pode modificar fisicamente un dispositivo. Cada acceso MQTT externo ou MCP pode incluír ata 256 lecturas e 256 escrituras. É necesario polo menos un punto en total. Os cambios de identidade ou catálogo poden requirir autorizar os puntos de novo. Ao revogar un acceso MQTT, PostgreSQL ou MCP, o cliente perderá o permiso para usalo. Para revogar un acceso MQTT, PostgreSQL ou MCP, abre o seu detalle, preme **Revogar acceso** e confirma.

### BACnet/IP

En [**Configuración**](/?screen=settings&section=home), abre [**BACnet/IP**](/?screen=settings&section=bacnet) e a lapela [**Servizo**](/?screen=settings&section=bacnet). Marca **Activar BACnet/IP**, selecciona as interfaces LAN con IPv4 e introduce **Nome do dispositivo**, unha **Instancia do dispositivo** única e o **Porto UDP**.

<!-- screen:manual-bacnet | Configuración do dispositivo BACnet/IP e das interfaces | Servizo · Desactivado · Instancia do dispositivo · 1001 · Porto UDP · 47808 -->

Co servizo habilitado, se seleccionas algunha escritura e marcas **Permitir escrituras só desde os enderezos IP autorizados**, indica polo menos un enderezo IPv4 dun cliente autorizado en **Enderezos IPv4 autorizados para escribir**. A lista admite ata 16 enderezos IPv4 válidos, separados por comas. Para só lectura non se require esta lista. Sen a restrición, calquera equipo con acceso a BACnet/IP pode escribir nos puntos habilitados.

Se tes cambios sen gardar, selecciona **Puntos** na mesma pantalla para conservalos. Na lapela **Puntos**, para cada punto escollido, marca **Publicar** nas lecturas ou **Permitir** nas escrituras. Preme **Gardar os cambios**. Comproba o estado do servizo e descobre os obxectos desde o cliente BACnet.

Para retirar permisos, desmarca os puntos de lectura ou escritura que xa non se deban publicar e garda. Tamén podes deshabilitar o servizo. Comproba desde o cliente que o acceso retirado xa non funciona.

### MQTT externo

Se usas un Servidor existente, confirma co administrador do Servidor que MQTT externo está preparado e que TCP 8885 está permitido.

1. En [**Configuración**](/?screen=settings&section=home), dentro do grupo **Integracións**, abre [**MQTT externo**](/?screen=settings&section=external-mqtt). Se está preparado e aínda non está activo, preme **Activar MQTT externo**. Despois preme **Crear un acceso**.
2. Introduce **Nome do acceso** e escolle por nodo e dispositivo as **Lecturas** e **Escrituras** necesarias. **Seleccionar todas** afecta á súa lista. Cun filtro, marcar ou desmarcar **Seleccionar resultados** cambia as coincidencias e conserva a selección fóra do filtro. Antes de crear o acceso, comproba o identificador proposto. A **SCADA** pódelle corresponder `scada` ou, se xa está ocupado, `scada_2`.
3. Preme **Crear un acceso**. Garda o contrasinal que só se mostra unha vez e despois preme **Gardei o contrasinal**. Se o perdes, revoga o acceso e crea outro.

<!-- screen:manual-external-mqtt | Conexión MQTT e accesos externos autorizados | En servizo · Servidor MQTT con TLS · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Crear un acceso -->

En **Accesos autorizados**, abre **SCADA** para consultar os datos de conexión e copiar os temas. Podes volver á ficha cando o precises. O contrasinal só se amosa ao crear o acceso.

En **Datos de conexión**, copia o nome do Servidor, o porto TCP `8885`, o usuario e o ID de cliente. Descarga o certificado da autoridade de confianza. Configura o cliente con MQTT 5 e TLS, valida o certificado do Servidor con esa autoridade e introduce o contrasinal gardado. No exemplo, tanto o usuario como o ID de cliente son `scada`.

En **Recibir medicións**, desprega o nodo e copia o tema da variable. Para o nodo **Invernadero**, subscríbete a un dos seguintes filtros. Os comodíns só inclúen as lecturas autorizadas.

| Subscrición | Filtro ou tema |
| --- | --- |
| Todas as lecturas | `scada/data/#` |
| Só Invernadero | `scada/data/invernadero/#` |
| Temperatura de todos os nodos | `scada/data/+/temp` |
| Temperatura de Invernadero | `scada/data/invernadero/temp` |
| Humidade de Invernadero | `scada/data/invernadero/hum` |
| Presión de Invernadero | `scada/data/invernadero/pres` |

Comproba que chega unha mostra nova. Se `quality` non é `good`, `value` será `null`. Se non recibes mostras, revisa a conexión TLS, os permisos e o tema.

Os temas asígnanse ao crear o acceso. **Depósito Norte** pasa a ser `deposito-norte`. Un nodo sen nome pode aparecer como `nodo4` e outro Invernadero como `invernadero-5`. O último segmento identifica a lectura, por exemplo `temp1` ou `temp2`.

Se dous dispositivos do nodo comparten o ID de escritura `valvula`, os temas de envío e de resultado distinguen `valvula-d1` de `valvula-d2`. Copia os dous temas da mesma acción.

Se cambias o nome ou o idioma, consérvanse os temas. Se substitúes o equipo ou cambias o catálogo, volve autorizar os puntos afectados.

**Enviar ordes** só aparece se hai escrituras autorizadas. Para a bomba, subscríbete primeiro a `scada/result/invernadero/bomba` ou a `scada/result/#` para recibir todos os resultados.

> Comproba que sexa seguro accionar a saída.

Usa QoS 1 sen retención e JSON UTF-8 con `request_id`, `expires_at` en segundos Unix UTC e `value`. O vencemento debe ser futuro e como máximo 300 s despois de recibir a solicitude.

Este exemplo corresponde a unha saída booleana. Cambia o vencemento e o identificador da solicitude antes de enviala.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Despois publica en `scada/set/invernadero/bomba`.

Busca o mesmo `request_id` no resultado e comproba `state`. Por exemplo, se o resultado contén `"request_id":"riego_27"` e `"state":"confirmed"`, o dispositivo confirmou a escritura no bus. Con `queued`, a orde segue na cola. Só `verified` indica que unha lectura vinculada comprobou o valor.

O acuse do broker só confirma a recepción, non a execución. Consulta a mensaxe de resultado para saber se o dispositivo confirmou ou verificou a acción. Reutiliza `request_id` só para a mesma solicitude. Se o resultado é incerto, comproba o estado físico antes de repetir. Proba só os permisos concedidos.

**Accesos anteriores.** Se a ficha amosa o prefixo `modulinkr/v1/`, conserva as credenciais e as mensaxes actuais. Cada acceso usa un único formato. Para ler, subscríbete a `modulinkr/v1/{client_id}/measurements/{point_key}`. Para escribir, usa a chave de escritura e subscríbete a `modulinkr/v1/{client_id}/results/{point_key}` antes de publicar en `modulinkr/v1/{client_id}/commands/{point_key}`.

Substitúe `{client_id}` e `{point_key}` polo ID do cliente e a chave do punto que figuran na ficha. As chaves de lectura e de escritura son distintas.

Desactivar o servizo conserva os permisos. Revogar o acceso impide novas solicitudes con esas credenciais. Unha orde xa entregada ao Gateway pode terminar.

### PostgreSQL de só lectura

**Consultar as últimas medicións con DBeaver**

Usa o ordenador no que vas consultar os datos con DBeaver. En [**Configuración**](/?screen=settings&section=home), dentro do grupo **Integracións**, abre [**Acceso externo á base de datos**](/?screen=settings&section=external-database).

> A chave privada debe quedar nese ordenador. Non a pegues no visor nin lla envíes a ninguén. O ficheiro `.pem` gárdase sen contrasinal. Limita o acceso ao ficheiro á túa conta.

1. Preme **Crear un acceso** e escribe **DBeaver** en **Nome da ferramenta**.
2. Preme **Gardar a chave**. O navegador xera o par de chaves. Comproba que se descargou o ficheiro `.pem` e marca **Gardei a chave privada**. A ModuLinkr só se lle envía a chave pública. Se xa tes un par de chaves, escolle **Usar unha chave existente** e pega a chave pública en **Chave pública SSH**. Usa unha chave pública en formato OpenSSH, Ed25519 ou RSA de 3072 a 8192 bits.
3. Preme **Crear un acceso**. Garda o contrasinal de PostgreSQL, que só se amosa unha vez. Se o perdes, revoga o acceso e crea outro.

Se volves abrir a ficha de DBeaver, usa o contrasinal que gardaches ao crear o acceso.

<!-- screen:manual-external-database | Acceso de só lectura a PostgreSQL e datos do túnel SSH | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Configurar a conexión en DBeaver**

1. Crea unha conexión de tipo **PostgreSQL** e escolle a conexión por servidor. Escribe exactamente `127.0.0.1` no campo do servidor e `5432` no do porto. Copia a base de datos, o usuario e o contrasinal do bloque **PostgreSQL**.
2. Preme **+** e escolle **SSH**. Copia do bloque **SSH** o servidor, o porto e o usuario. Escolle a autenticación con chave pública e selecciona o ficheiro da chave privada que gardaches no ordenador.

> Antes de aceptar a primeira conexión, compara a pegada SHA-256 que amosa DBeaver coa do servidor SSH que indica ModuLinkr. Se non coinciden, cancela a conexión e consulta co administrador do Servidor.

3. Proba a conexión con **Test Connection**. Se a proba sae ben, garda a conexión. Se falla, revisa o usuario de cada bloque e comproba que a chave privada se corresponda coa pública do acceso.
4. En ModuLinkr, copia a consulta de **Últimas medicións**. Abre un editor SQL nesta conexión, pega a consulta e execútaa. Comproba as datas e os valores. Se non obtés filas, comproba que o Servidor recibise medicións. Cando gardes o contrasinal, preme **Gardei o contrasinal**.

O acceso é de só lectura ás catro vistas `measurements`, `catalog`, `events` e `alarms`. SSH cifra a conexión e PostgreSQL usa SCRAM dentro do túnel. Mantén o porto 5432 pechado a Internet. Para retirar o permiso, abre o acceso de DBeaver, preme **Revogar acceso** e confirma a operación. Pecharanse as sesións SQL dese acceso.

### MCP para asistentes externos

**Consultar a temperatura desde un asistente**

En [**Configuración**](/?screen=settings&section=home), dentro do grupo **Integracións**, abre [**MCP**](/?screen=settings&section=external-mcp). Se está preparado e aínda non está activo, preme **Activar MCP**. O estado **Activado** indica que o servizo está activo. Para consultar unha lectura, conecta o asistente e autorízao a acceder a ela.

Se non tes permiso para autorizar a conexión, pídelle a un administrador que a configure para a túa conta.

<!-- screen:manual-external-mcp | Estado do servizo MCP e accesos autorizados | Activado · Autenticación · OAuth 2.1 · Engadir aplicación -->

1. Copia **URL do servidor MCP** e pega o enderezo na configuración de servidores MCP do asistente. Para seguir estes pasos, o asistente debe admitir servidores MCP remotos e o inicio de sesión con OAuth.
2. Inicia a conexión desde o asistente. Cando se abra ModuLinkr, inicia sesión coa conta que vas usar. Comproba o nome da aplicación e o enderezo de retorno. Se non recoñeces o destino, cancela a solicitude.
3. En **Lecturas**, busca **Sensor Ambiental** e marca só **Temperatura**. Deixa sen marcar as consultas do histórico e as escrituras. Revisa a conta e os permisos antes de premer **Autorizar**.
4. Volve ao asistente e pregunta «Cal é a última temperatura de Sensor Ambiental e cando se mediu?». Compara o valor, a unidade e a hora coa última lectura do nodo en ModuLinkr.

En **Accesos autorizados**, abre a aplicación. Comproba a conta, os puntos autorizados e a última actividade, se consta. Para retirar só este permiso, preme **Revogar acceso** e confirma a operación.

**Se falla a conexión ou a consulta**

- **O asistente pide un ID de cliente.** En MCP, preme **Engadir aplicación** e indica o nome do asistente. En **URL de retorno**, pega o enderezo tal como aparece no asistente. Comproba a conta en **Conta de usuario**. Selecciona a lectura e preme **Autorizar**. Copia o ID de cliente e os datos de OAuth que solicite o asistente. Conecta de novo e inicia sesión con esa conta. O rexistro da aplicación por si só non dá acceso aos datos.
- **Non aparece a aplicación.** Borra o filtro. Se a lista está baleira, pídelle a quen xestione os accesos MCP que rexistre a aplicación. Se non se carga a lista, comproba a conexión co Servidor e volve tentalo.
- **Non se abre a páxina de autorización.** Comproba o enderezo completo do servizo e se o asistente admite OAuth. Se a solicitude caducou, inicia outra desde o asistente.
- **Non recibes a temperatura.** Comproba que a conta da sesión ten acceso a **Temperatura** e que o nodo ten unha lectura recente. Se cambiou o equipo ou o catálogo, revisa o permiso do punto.

**Conectar unha automatización**

Preme **Conectar automatización**, escribe o nome do programa, escolle os puntos que precisa e preme **Autorizar**. Usa credenciais de servizo propias do programa. Copia o ID de cliente e garda o segredo no xestor de credenciais da automatización antes de saír. Só se amosa unha vez. Non compartas unha conta persoal.

**Administración e permisos**

O administrador do Servidor debe preparar o servizo, a conexión con PostgreSQL e o acceso HTTPS a `/mcp` e `/.well-known/oauth-protected-resource/mcp`. O documento de descubrimento debe identificar o recurso e o emisor correctos.

Se a aplicación xa figura en **Usar aplicación rexistrada**, selecciónaa, dálle un nome ao acceso e escolle a conta e os puntos. Se podes conceder acceso en nome doutra conta, comproba cal seleccionaches antes de autorizar o acceso.

Selecciona **Lecturas** e **Escrituras** por separado. **Seleccionar todas** afecta a cada lista. Cun filtro activo, **Seleccionar resultados** marca ou desmarca as coincidencias desa lista e conserva a selección fóra do filtro. Unha aplicación de só lectura non ofrece puntos de escritura. Se a aplicación necesita consultar o histórico, selecciona polo menos unha lectura e marca **Permitir consultas do histórico e das estatísticas**. Ao quitar a última lectura, a caixa desmárcase e queda deshabilitada.

Configura OAuth no cliente. Cunha conta de usuario, inicia sesión mediante un enderezo de retorno rexistrado e PKCE. Un axente usa a conta de servizo con `client_credentials`. O cliente obtén e presenta o token. Solicita o alcance básico `modulinkr.mcp.read`. Para escribir tamén fai falta unha aplicación con escritura habilitada, solicitar `modulinkr.mcp.write` e autorizar cada punto de escritura.

Para comprobar sen actuar sobre un dispositivo, se hai lectura usa `list_points` e `get_latest_reading`. Se o acceso é só de escritura, usa `list_write_points`. Desactivar MCP conserva as concesións e bloquea solicitudes pendentes. Unha orde xa recollida polo Gateway pode terminar.

Cada lectura autorizada permite consultar o estado do nodo con `get_network_status` e a última recepción directa por LoRa con `get_lora_signal`. Nos totais só se inclúen os nodos con lecturas autorizadas. Comproba a antigüidade do sinal. Se falta o RSSI ou a SNR, o valor figura como descoñecido.

- [Administrar usuarios e permisos](#chapter-13)

## 13. Administrar usuarios e permisos

Cunha conta de administrador, abre [**Usuarios e acceso**](/?screen=settings&section=users) en [**Configuración**](/?screen=settings&section=home) e selecciona **Crear un usuario**. Introduce os datos requiridos, o perfil e as excepcións de **Permisos**. Escolle **Ligazón por correo** se está dispoñible ou **Contrasinal temporal**. Revisa os datos e preme **Crear un usuario**.

Ao rematar, ábrese a ficha da conta aínda que o nome de usuario apareza en minúsculas. Se escolliches **Contrasinal temporal**, comproba que apareza **Creouse o usuario correctamente.** Comunica o contrasinal por unha canle segura. O usuario terá que cambialo ao iniciar sesión.

Se escolliches **Ligazón por correo**, comproba o resultado do envío. Se aparece «Creouse o usuario. Enviouse a ligazón de activación», pídelle ao usuario que abra a ligazón, verifique o enderezo e cree o contrasinal.

Se aparece «Creouse o usuario. Non se puido enviar a ligazón de activación», a conta xa existe. Comproba o enderezo e a configuración de SMTP. Na ficha da conta, abre **Seguranza** e preme **Reenviar a ligazón de activación**. Só se volve enviar o correo.

Se a alta queda pendente de confirmación, preme **Consultar o estado** para ver o resultado sen volver enviar a solicitude. Se aparece «Non se puido crear o usuario», revisa o motivo e corrixe os datos antes de volver tentalo.

### Comparar perfís e axustar permisos

Preme **Comparar os perfís**. No móbil, preme **Perfís** e despraza a táboa en horizontal. Desprega cada integración para consultar os seus permisos.

As contas novas de **Consulta** poden consultar lecturas e históricos, exportar datos e ver as alarmas, os diagnósticos e o estado de cada integración. As de **Operación** tamén poden enviar escrituras, reiniciar nodos e confirmar avisos.

As contas existentes manteñen os permisos anteriores mediante excepcións cando cómpre. Na ficha, abre **Permisos** e compara os permisos efectivos cos do perfil. Para cada acción delegable escolle **Segundo o perfil**, **Permitir** ou **Denegar**. Non podes ampliar os teus propios permisos.

O cadeado identifica as accións reservadas ao administrador, como restaurar copias, configurar SMTP, xestionar contas, perfís e políticas de seguridade, restablecer o sistema e autorizar escrituras externas.

### Recuperar ou modificar o acceso

Para recuperar o acceso pódese solicitar unha ligazón desde o inicio de sesión ou pedir á administración que restableza o contrasinal.

Para modificar unha conta, selecciónaa, edita os datos ou permisos e preme **Gardar os cambios**.

Para desactivala, garda ou descarta os cambios pendentes e preme **Desactivar a conta**. A conta perderá o acceso e pecharanse as súas sesións. Revisa o aviso antes de confirmar. Para recuperar o acceso, usa **Activar a conta**. Conserva unha vía de recuperación administrativa. Se a xestión non está dispoñible ou é só de consulta, comproba permisos e dispoñibilidade do servizo de identidade. Unha lista antiga non confirma o estado actual.

### Eliminar unha conta

> **Importante**
>
> A eliminación é irreversible e afecta todos os Gateways deste Servidor. Péchanse as sesións e elimínanse os datos persoais e as conversas de Lirki. Consérvanse as medidas e o rexistro de actividade.

Para eliminar unha conta necesitas permisos de administración. Selecciónaa, garda ou descarta os cambios pendentes e preme **Eliminar o usuario**. Revisa as consecuencias, escribe o nome de usuario exacto e confirma con **Eliminar o usuario**. Non se poden eliminar a conta propia, a do administrador inicial nin a do último administrador activo. Se un Gateway está desconectado, a eliminación dos seus datos persoais queda pendente ata que se volva conectar. Preme **Actualizar o estado** para comprobalo.

<!-- screen:manual-users | Lista de usuarios e acceso da instalación -->

- [Configurar a seguridade e os certificados](#chapter-14)

## 14. Configurar a seguridade e os certificados

En [**Certificados**](/?screen=settings&section=certificates), identifica o certificado do Gateway, Servidor ou equipo e revisa o emisor, a vixencia e os enderezos cubertos. Un certificado compartido pode afectar á API, ao MQTT externo e ao inicio de sesión. Antes de cambialo comproba a chave e a confianza dos clientes.

<!-- screen:manual-certificates | Certificados e datas de validez | Visor do Gateway · Vencemento · 2027-12-20 10:30 · Vixente -->

### Renovar un certificado

Para un certificado existente usa **Renovar agora**. Se o visor aínda non ten certificado e se ofrece a opción, usa **Preparar o certificado**. Para a autoridade de certificación usa **Preparar o cambio**. Cando se habiliten, usa **Validar o certificado** e despois **Instalar o certificado**. Comproba as conexións afectadas. Non aceptes unha pegada inesperada sen verificar a súa orixe. O percorrido dun supernodo pode ser diferente.

- [Configurar o Gateway](#chapter-4)

## 15. Personalizar ModuLinkr

Con permiso de configuración, abre [**Configuración**](/?screen=settings&section=home), [**Aparencia**](/?screen=settings&section=appearance) e **Idioma**. Ao escoller o idioma gárdase para o Gateway e a súa pantalla e recárgase o visor. En [**Aparencia**](/?screen=settings&section=appearance) tamén podes cambiar o modo de cor. En [**A miña conta**](/?screen=settings&section=account) consulta os datos persoais e a seguridade.

<!-- screen:manual-appearance | Vista previa do tema e das cores | Modo de cor · Idioma · Galego · Paleta · Tipo de letra -->

### Revisar o fuso horario

En [**Fuso horario**](/?screen=settings&section=timezone) revisa o fuso e usa **Gardar o fuso horario** se o cambias. Afecta ás novas actualizacións programadas de nodos. En [**Sobre ModuLinkr**](/?screen=settings&section=about) consulta a versión, a licenza e os avisos de terceiros.

- [Consultar datos históricos](#chapter-10)

## 16. Actualizar o sistema e os dispositivos

> **Importante**
>
> O visor da versión 1.0.0 non pode instalar directamente a 1.1.0. Non uses o instalador de altas novas para actualizar un Gateway en uso.

**Actualizar desde a versión 1.1.0**

A versión 1.2.0 cambia o actualizador do sistema anfitrión. Antes de continuar no visor, pídelle ao administrador de cada equipo que siga o procedemento da sección «Renovar el actualizador del anfitrión» de `shared/protocol/software-updates.md`.

> Antes de extraer `update-tools.tar.gz` da versión 1.2.0, verifica a sinatura de `SHA256SUMS` cunha chave pública de confianza obtida por unha canle independente. Compara a suma de comprobación do paquete coa do ficheiro asinado. Se falla algunha comprobación, detén a actualización.

1. Renova primeiro o actualizador do Servidor. A operación é `refresh native server` nunha instalación nativa ou `refresh compose server` con Docker Compose.
2. Instala o paquete do Servidor desde o visor. Antes de continuar, comproba que o Servidor recibe lecturas.
3. Só entón renova o actualizador do Gateway con `refresh native gateway` ou `refresh compose gateway`, segundo o tipo de instalación. A imaxe de Raspberry Pi usa o modo nativo.
4. Instala o paquete do Gateway desde o visor. Comproba a versión instalada e a comunicación entre o Gateway e o Servidor.

As instalacións novas xa inclúen o actualizador necesario.

Na ficha da conta podes comprobar se conservas o permiso para instalar actualizacións do Gateway de inmediato. Para programalas ou actualizar o Servidor necesitas o permiso de actualización correspondente.

En [**Configuración**](/?screen=settings&section=home), abre **Operación** e [**Actualizacións**](/?screen=settings&section=updates). Revisa primeiro as operacións en curso e as programadas. Compara as versións instaladas e dispoñibles do Servidor, do Gateway, da radio LoRa e dos nodos.

Preme **Buscar actualizacións** ou activa **Buscar actualizacións a diario**. Comproba o compoñente, a versión, os requisitos e as notas da versión. Fai unha copia de seguranza e planifica a interrupción do servizo. Ao premer **Descargar**, prepárase o paquete e compróbase a súa integridade. Para actualizar o Gateway ou o Servidor, preme **Instalar** e confirma a instalación por separado. O Gateway pode reiniciar visor e comunicacións. O Servidor pode deter temporalmente os servizos.

Antes de descargar o paquete e antes de deter os servizos, o Gateway comproba o espazo en cada volume. Ten en conta os ficheiros temporais, a recuperación e a reserva para as lecturas. Con Docker Compose tamén conta a nova imaxe. Se falta espazo, libera a cantidade indicada no volume afectado sen borrar lecturas pendentes e volve tentalo.

O Gateway comproba a sinatura, o tamaño da descarga e do contido extraído e a pegada SHA-256. Se falla a verificación, detén a instalación e comproba a orixe e a versión do paquete.

> **Non se puido verificar o firmware dos nodos.** Pode que o ficheiro estea danado ou asinado cunha clave distinta. Bloqueouse a instalación por seguridade.

<!-- screen:manual-updates | Estado de actualización dos compoñentes | Gateway · Instalada · 1.2.0 · Dispoñible · 1.2.0 -->

Na fila **Nodos**, preme **Ver nodos** para abrir **Actualizar nodos**. No móbil, toca a frecha da fila. Se podes instalar firmware pero non tes permiso de lectura da rede, usa a lapela **Por USB**.

### Actualizar nodos por USB

> **Importante**
>
> Se a base ten unha fonte de alimentación externa, desconéctaa antes de conectar o USB.

O USB alimenta o Atom e a base. As sondas poden ter alimentación propia. En [**Por USB**](/?screen=settings&section=updates&tab=usb), conecta o Atom ao ordenador cun cable USB de datos. Preme **Seleccionar nodo por USB** e autoriza o acceso ao porto. Para escoller outro equipo, preme **Cambiar de nodo**. Se o navegador non admite Web Serial, usa Chrome ou Edge nun ordenador. Tamén podes actualizar pola rede se tes permiso.

> **Importante**
>
> Mantén o cable USB conectado e esta lapela aberta ata que remate a actualización.

Comproba a identidade do nodo e as versións. Se a base é incompatible, como a ASR6501, detente e revisa a referencia. Nunha radio RAK compatible, preme **Actualizar RAK** só se cómpre e a opción está activada. Cando se admita a radio e haxa unha versión distinta para o nodo, preme **Iniciar a actualización** e comproba o resultado.

### Actualizar pola rede

> **Importante**
>
> Antes de programar unha actualización por rede, revisa os seus efectos. A reserva afecta a toda a rede LoRa, incluídos os nodos que non se actualizan. Durante a reserva pausaranse as lecturas. O historial quedará sen datos dese período. Conservaranse as mostras pendentes.

En [**Por rede**](/?screen=settings&section=updates&tab=mesh), selecciona os nodos. O Gateway escolle a vía de envío, por LoRa directo, a través dun repetidor ou por NB-IoT. Se falta a imaxe, comproba o estado do paquete no resumo.

Se non reservas a radio, os nodos seguen tomando lecturas e mantense o límite habitual de transmisión. Marca **Reservar a radio para firmware durante o horario** para interromper as lecturas durante a actualización. A reserva por si soa mantén o límite.

Só podes activar **Permitir o envío sen o límite habitual do ciclo de traballo** nun banco de probas illado e habilitado expresamente. Reserva primeiro a radio. O envío acelérase dentro do horario programado cando todos os equipos que poden transmitir confirman a reserva. Se se perde algunha confirmación, o envío deixa de acelerarse.

Ao retirar a reserva, a opción de envío rápido desmárcase e queda desactivada. A instalación automática elíxese á parte. Ao poñer en pausa, cancelar ou rematar a actualización, ou ao rematar o horario, libérase a radio e retómanse as lecturas.

Preme **Definir horario**, escolle a franxa horaria e preme **Revisar a actualización**. Comproba a reserva antes de premer **Programar**. Se prefires decidilo máis adiante, preme **Gardar o borrador**.

Abre **Ver progreso**. Só se contan como actualizados os nodos que confirmaron o arranque. O estado **Agardando pola conexión** indica que aínda non hai unha vía de comunicación. Se aparece **Sen confirmar**, preme **Comprobar versión** para consultar a última versión que consta no Gateway antes de repetir o envío.

### Radio USB do Gateway

A radio LoRa do Gateway é distinta da radio RAK do nodo. A actualización interrompe a rede LoRa. Deixa a radio conectada por USB ao Gateway. Na fila **Radio LoRa**, preme [**Ver detalles**](/?screen=settings&section=updates&tab=radio). Comproba as versións e preme **Actualizar a radio**. Se a radio non responde, usa **Recuperar mediante software** para reinstalar o firmware. En **Rede ModuLinkr**, abre [**Radio LoRa do Gateway**](/?screen=settings&section=radio) para comprobar o porto USB e a conexión. Se o resultado é incerto, identifica o equipo e a versión antes de tentalo de novo.

<!-- screen:manual-radio | Versión instalada na radio LoRa do Gateway | Firmware da radio · Instalado · 1.0.0 -->

### Consultar o historial

Preme **Todas as actualizacións** para volver ao resumo. En **Historial**, preme **Ver todo** e abre [**Historial de actualizacións · Por rede**](/?screen=settings&section=updates&tab=history). En **Arquivadas** tamén podes consultar as campañas arquivadas.

O catálogo conserva o último resultado de cada compoñente e a programación vixente. Os intentos recentes por USB proceden do rexistro do Gateway. O servizo da radio garda na memoria ata oito operacións. Se o servizo se reinicia, pódese perder ese historial.

- [Consultar o diagnóstico e as operacións](#chapter-18)

## 17. Crear e restaurar copias de seguranza

Escolle o equipo que queres protexer. Para recuperar un Servidor, comproba primeiro se podes iniciar sesión. Para restaurar o Gateway, abre o asistente de posta en marcha.

[Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2)

### Crear e programar copias

En [**Configuración**](/?screen=settings&section=home), abre [**Copias e recuperación**](/?screen=settings&section=backups) e a lapela [**Copias**](/?screen=settings&section=backups). Escolle o Gateway ou o Servidor. Se se solicita autorización SSH para o Servidor, comproba o acceso. Para incluír os cambios de nodos pendentes de sincronización, marca **Cifrar a copia de seguranza** na copia do Gateway antes de creala. Se cifras a copia, introduce e confirma o contrasinal e gárdao á parte. Preme **Crear unha copia de seguranza**.

Ao crear unha copia manual do Servidor, a pantalla mostra **Pegada de recuperación da copia**. Copia nese momento os 64 caracteres hexadecimais e consérvaos á parte xunto coa identificación do Servidor e a data. A lista de copias gardadas non mostra a pegada. É a pegada SHA-256 da chave pública de sinatura do Servidor, non o hash do ficheiro nin unha pegada SSH ou TLS.

Antes de programar copias do Servidor, recoméndase crear unha manual e gardar así a pegada. Serve para as copias automáticas cando se usa a mesma chave de sinatura. Se cambia a chave, verifica o cambio coa persoa responsable por un medio independente, crea unha nova copia manual para rexistrar a nova pegada e conserva tamén a anterior para identificar as copias antigas.

Co permiso para crear copias podes descargar as que creaches nesta sesión. O administrador pode consultar todas as copias gardadas. Só o administrador pode restauralas.

En **Copias gardadas**, comproba o equipo e a data e preme **Descargar**.

Para copias automáticas, configura [**Almacenamento de rede**](/?screen=settings&section=backups&tab=schedule) para cada equipo e garda os datos. En [**Programación**](/?screen=settings&section=backups&tab=schedule), selecciona o equipo e marca **Activar as copias automáticas**. Escolle frecuencia, hora, zona horaria e número de copias que se conservarán. Para incluír os cambios pendentes de nodos na copia automática do Gateway, marca **Cifrar as copias de seguranza** na programación, introduce e confirma o contrasinal se se solicita e gárdao á parte. Preme **Gardar os cambios**. Comproba **Última copia creada** e **Última copia enviada ao destino**, e verifica que podes acceder ás copias.

<!-- screen:manual-schedule | Programación das copias de seguranza | Inactiva · Almacenamento de rede · Sen destino · Horario -->

<!-- screen:manual-backup | Páxina de copias e recuperación na configuración -->

### Comprobar a copia dun nodo

> **Importante**
>
> O USB alimenta o Atom e a súa base. Desconecta a fonte de alimentación externa da base antes de conectar o USB e mantena desconectada mentres o uses.

Conecta o Atom por USB ao ordenador onde usas o navegador. En [**Configuración**](/?screen=settings&section=home), [**Nodos**](/?screen=settings&section=nodes) e [**Editar o nodo**](/?screen=settings&section=nodes&tab=edit), selecciona **Por USB** e preme **Ler a configuración**. A lectura por rede omite credenciais. Se hai diferenzas ou falta a copia, comproba a identidade do nodo e que versión queres conservar. Cando aparezan as opcións, **Gardar a configuración do nodo** envía a configuración actual do nodo ao Servidor e pode quedar pendente de sincronización. **Aplicar a copia do servidor** sobrescribe por USB a configuración do nodo coa copia completa do Servidor. Mantén o USB conectado ata comprobar o resultado e a sincronización.

### Restaurar o Servidor desde unha sesión

En [**Copias e recuperación**](/?screen=settings&section=backups), abre [**Restaurar o servidor**](/?screen=settings&section=backups&tab=restore). Esta operación substitúe os datos do Servidor, non os do Gateway. Ao restaurar desactívase MCP e elimínanse os seus accesos. Revisa as integracións e volve autorizar só as necesarias despois da recuperación.

<!-- screen:manual-restore-server | Restauración do Servidor desde unha sesión aberta | Orixe da copia · Ficheiro · Almacenamento de rede · Comprobar a copia -->

### Recuperar o Servidor desde a pantalla de inicio de sesión

Antes de necesitar a recuperación, inicia sesión cunha conta administradora e abre **Copias e recuperación** e **Restaurar o servidor**. Preme **Xerar código** e gárdao fóra do Gateway: só se amosa unha vez. Se xa hai un código, **Substituír código** pide confirmación, invalida o anterior e pecha calquera sesión de recuperación aberta. Se non se confirma a xeración, comproba o estado antes de tentalo de novo.

Se o provedor de identidade non responde e na pantalla de inicio de sesión se ofrece [**Recuperar o servidor**](/recover-server), abre esa opción. Se non aparece a opción ou non tes o código de recuperación, consulta a persoa responsable da instalación para recuperar o acceso. Este percorrido non se pode desbloquear co código inicial, códigos persoais de segundo factor nin a pegada da copia. Se dispós do código, introdúceo en **Código de recuperación do Gateway**, preme **Continuar**.

<!-- screen:manual-recovery | Campo do código de recuperación do Gateway para restaurar o Servidor -->

### Comprobar a copia e restaurar o Servidor

> **Importante**
>
> Antes de restaurar ou recuperar a conexión dos equipos, identifica a radio LoRa e a base de cada nodo. Comproba que as súas radios e antenas admiten a banda da copia. Se non podes identificalas ou a banda non coincide, detén a recuperación.

> **Importante**
>
> A restauración substitúe os datos do Servidor, desactiva MCP e elimina os seus accesos. Antes de confirmar, comproba o destino e conserva unha copia dos datos que precises.

1. Escolle **Ficheiro** ou **Almacenamento de rede** como orixe. Se escolles **Ficheiro**, preme **Escoller un ficheiro** e selecciona a copia. Para unha copia de rede, escolle unha da lista se o destino está gardado. Se non o está, introduce os seus datos, preme **Buscar copias** e escolle a copia.
2. Preme **Comprobar a copia**. Se está cifrada, introduce o contrasinal e volve premer **Comprobar a copia**. No resumo comproba o equipo e a data e que a versión mostrada coincida coa do Servidor. Se fai falta, usa un instalador desa mesma versión.
3. Comproba que a pegada gardada corresponde á chave de sinatura que se usou para esa copia. Se non tes unha referencia fiable, non confirmes a restauración. Introduce os seus 64 caracteres hexadecimais en **Pegada de recuperación da copia**.
4. Escolle o tipo de instalación orixinal en **Tipo de instalación do servidor**. Indica o destino en **Nome do host ou enderezo IP para SSH** e verifica o acceso SSH segundo o apartado [Comprobar o acceso SSH](../setup/gl.md#chapter-7) de posta en marcha.
5. En **Nome do servidor ou enderezo IP**, usa o enderezo que tiña o Servidor ao crear a copia.
6. Preme **Revisar a restauración**. Revisa o destino e o alcance e só entón confirma **Restaurar o servidor**.
7. Se aparece a recuperación de equipos, segue as indicacións e agarda o resultado final. As conexións poden quedar suspendidas ata completar esa fase.

Despois de restaurar o Servidor, revisa servizos, equipos e integracións. As autorizacións de MQTT externo e PostgreSQL exclúense da copia exportada do Servidor e hai que crealas de novo. Para MQTT comproba o certificado e a CA do broker. Para PostgreSQL compara a pegada SSH do anfitrión do túnel. Para restaurar o Gateway segue o apartado [Restaurar desde unha copia de seguranza](../setup/gl.md#chapter-2) de posta en marcha.

- [Consultar o diagnóstico e as operacións](#chapter-18)

## 18. Consultar o diagnóstico e as operacións

Para executar diagnósticos avanzados necesitas permiso para consultar os diagnósticos e para executar as comprobacións avanzadas.

Se [**Resumo da rede**](/?screen=overview) sinala unha incidencia, preme **Ver detalles** na tarxeta do [**Gateway**](/?screen=settings&section=system&equipment=gateway) ou do [**Servidor**](/?screen=settings&section=system&equipment=server). En **Estado do sistema** localiza o servizo afectado. Para un nodo consulta o apartado [Consultar lecturas e facer escrituras](#chapter-9). A conta distingue fallos e estados descoñecidos, omite os servizos opcionais desactivados e conta os principais desactivados.

En [**Configuración**](/?screen=settings&section=home), abre [**Rexistros**](/?screen=settings&section=logs). En [**Eventos da rede**](/?screen=settings&section=logs), busca pola hora na cronoloxía e cotexa o equipo, a operación e o resultado. Se a data queda fóra do visible, preme **Mostrar os anteriores**.

Abre [**Diagnóstico do Gateway**](/?screen=settings&section=logs&tab=diagnostic). Nas pantallas pequenas, a lapela chámase **Diagnóstico**. Ao abrila cárganse os rexistros actuais. A caixa **Desprazamento automático**, debaixo da lista, está desmarcada. Así podes ler sen que se mova a lista.

Escribe o nome do servizo ou parte da mensaxe en **Buscar no diagnóstico**. Cada vez que cambias a busca actualízanse as coincidencias. Compara a data, a orixe e a mensaxe.

Marca **Desprazamento automático** para seguir o rexistro. As entradas novas aparecen ao principio da lista. Desmarca a caixa para conservar as liñas e a posición de lectura. O Gateway segue a rexistrar a actividade.

Se tes permiso para exportar datos, preme **Descargar os rexistros visibles** para gardar as liñas da lista actual.

Para ver os eventos do Gateway en directo, abre [Diagnóstico](/?screen=settings&section=diagnostic), selecciona o Gateway e inicia o seguimento. Filtra por compoñente ou nivel e detén o seguimento ao rematar.

<!-- screen:manual-diagnostic | Filtros do seguimento en tempo real do Gateway | Gateway · Nodo USB · Modbus · Seguimento detido · Iniciar o seguimento -->

### Diagnosticar un nodo por USB

> **Importante**
>
> O USB alimenta o Atom e a súa base. Desconecta a fonte de alimentación externa da base antes de conectar o USB e mantena desconectada mentres o uses.

Para seguir un nodo en tempo real, conecta o Atom por USB ao ordenador onde usas o navegador. En [**Configuración**](/?screen=settings&section=home), abre [**Diagnóstico**](/?screen=settings&section=diagnostic), selecciona [**Nodo USB**](/?screen=settings&section=diagnostic&tab=usb), preme **Engadir un nodo por USB** e autoriza o porto. Se outra aplicación ocupa o porto, péchaa. Ao rematar usa **Deter o seguimento**.

En [**Configuración**](/?screen=settings&section=home), abre [**Corentena**](/?screen=settings&section=quarantine) e consulta as mostras retidas, a data de captura e o motivo. Unha mostra retida non é unha mostra incorporada ao histórico. Comproba o seu estado antes de dala por conservada.

- [Resolver problemas](#chapter-19)

## 19. Resolver problemas

Identifica o síntoma e anota a hora e o equipo afectado. Se o problema continúa, consulta o diagnóstico do equipo e o estado da última operación.

### Non abre o Gateway

Comproba alimentación, rede, enderezo HTTPS e certificado. Abre de novo o enderezo verificado.

### Falta o histórico

Revisa a conexión co Servidor e a [**API do historial**](/?screen=settings&section=database). Volve consultar o intervalo.

### Non aparece un nodo

Comproba alimentación, radio, identidade e última comunicación. Volve consultar o resumo.

### Falla unha lectura Modbus

Verifica a alimentación do dispositivo, o par A/B, o común de sinal, as terminacións, o enderezo e os parámetros serie. Contrasta función e rexistro co manual antes de consultar de novo.

### O navegador non detecta o Atom por USB

Usa Chrome ou Edge nun ordenador, comproba o cable de datos e libera o porto antes de seleccionalo de novo.

### Escritura sen confirmar

Inspecciona o dispositivo e comproba o estado físico antes de repetir a orde.

### Non chega unha alerta

Revisa SMTP, o destinatario verificado e o estado de envío. Envía unha mensaxe de proba se procede.

- [Consultar o diagnóstico e as operacións](#chapter-18)

## 20. Consultar a referencia e o glosario

- **Servidor.** Equipo ou despregamento que garda o histórico, xestiona a identidade e aloxa os servizos centrais e as integracións habilitadas.
- **Gateway.** Equipo que conecta a rede LoRa co visor e o Servidor.
- **Nodo.** Equipo de campo que le dispositivos Modbus e comunica os datos.
- **Supernodo.** Nodo con NB-IoT que tamén pode reenviar datos recibidos.
- **Dispositivo Modbus.** Equipo de campo que responde a lecturas ou escrituras no bus.
- **Bus RS-485.** Ligazón compartida dos dispositivos. O par A/B transmite os datos e o común proporciona a referencia de sinal.
- **Terminación.** Adaptación nos extremos do bus para reducir as reflexións do sinal.
- **Enderezo Modbus.** Número do dispositivo no bus. Pertence a un ámbito distinto do número de nodo, aínda que poden ter o mesmo valor.
- **Rexistro.** Dato enderezable definido polo fabricante.
- **Catálogo.** Definición vixente de dispositivos, lecturas e escrituras.
- **Lectura.** Consulta dun dato.
- **Escritura.** Orde que pode modificar o equipo.
- **Captura.** Instante en que o nodo toma a mostra. O Servidor tamén rexistra cando a recibe.
- **Calidade.** Estado asociado á mostra que indica se a lectura é válida, ten un erro ou non se puido determinar o seu estado.
- **Último valor válido.** Lectura válida máis recente, que pode ser anterior ao último intento.
- **Histórico.** Mostras conservadas no Servidor.
- **Certificado.** Identifica un servizo ou equipo.
- **Autoridade de certificación.** Asina certificados. O cliente comproba a sinatura e se confía na autoridade.
- **Pegada.** Valor calculado a partir dunha chave, un certificado ou un ficheiro. Compárase cunha referencia obtida por unha canle independente. Para restaurar o Servidor úsase a pegada SHA-256 da súa chave pública de sinatura. O hash do ficheiro non serve para este paso.

A consola admite enderezos Modbus de 1 a 247 e tramas RAW de ata 256 bytes co CRC incluído. MQTT externo e MCP permiten ata 256 puntos por lista e acceso. Os límites concretos aparecen ao configurar a operación. As unidades e escalas dependen do dispositivo e do catálogo.

- [Engadir dispositivos Modbus](#chapter-8)

## 21. Lirki · Consultar datos ou solicitar un cambio

Abre **Lirki** para consultar o manual ou os datos aos que tes acceso.

Lirki aplica os mesmos permisos que o visor en cada consulta e acción.

> **Importante**
>
> ModuLinkr envía a túa consulta e o contexto pertinente ao provedor configurado. Este contexto pode incluír o nome da pantalla e do campo, nomes do catálogo e fragmentos do manual. O uso da API pode xerar custos.

### Configurar o fornecedor de IA

Se tes permisos para configurar a IA, abre [**Asistente de IA**](/?screen=settings&section=ai), escolle **Fornecedor**, indica o **Modelo de IA** e introduce a **Chave API**. Se escolles **Outro (compatíbel con OpenAI)**, indica tamén o **URL do provedor**. Preme **Comprobar e gardar**.

Sen ese permiso, a pantalla é só de lectura. Usa os campos correspondentes para as chaves e os contrasinais. Nunca os escribas no chat.

### Consultar datos ou solicitar un cambio

Se preguntas como facer un cambio, Lirki explícache os pasos. Se lle pides que o faga, completa os datos que falten e revisa o destino e o efecto do cambio antes de confirmalo no chat. Revisa cada suxestión e decide se queres aceptala. Para cambiar o enderezo IP ou a rede Wi‑Fi, abre [**Configuración**](/?screen=settings&section=home). Estes cambios poden interromper a conexión co Gateway.

<!-- screen:manual-lirki | Lirki con consultas suxeridas e aviso do provedor -->

En Vega Clara, pregunta pola última temperatura do Sector A. Compara o valor e a hora co detalle do nodo. Se falta a mostra, comproba cando se recibiu a última lectura válida.

- [Consultar lecturas e facer escrituras](#chapter-9)
- [Engadir dispositivos Modbus](#chapter-8)
- [Configurar alarmas e notificacións](#chapter-11)
