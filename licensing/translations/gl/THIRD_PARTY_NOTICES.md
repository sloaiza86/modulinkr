# Avisos de terceiros

[Orixinal en inglés](../../../THIRD_PARTY_NOTICES.md) · [Idiomas](../README.md)

ModuLinkr emprega bibliotecas, compoñentes adaptados, ferramentas e servizos doutros proxectos. Os autores conservan os dereitos que lles correspondan. A [licenza de ModuLinkr](LICENSING.md) non substitúe as condicións deses materiais.

O rexistro abrangue a árbore do código e os elementos declarados para compilar e despregar. Pode incluír ferramentas, dependencias condicionais ou implementacións de referencia. A revisión da distribución indica as versións examinadas, os límites das probas e as comprobacións para unha entrega real.

## Como localizar un aviso

Os índices son ficheiros de texto separados por tabuladores. Localízanse o paquete e a versión ou a ruta do ficheiro e búscase cada identificador de `notice_ids` no ficheiro de avisos correspondente. As fontes preceden o texto e cada aviso idéntico aparece unha soa vez por ficheiro. Consérvanse a lingua e a atribución orixinais. A expresión da licenza de orixe pode indicar alternativas, condicións acumulativas ou excepcións. Rexen o texto aplicable e as condicións específicas do ficheiro.

| Compoñente | Inventario | Licenzas e recoñecementos |
| --- | --- | --- |
| Nodo e radio do Gateway | [Bibliotecas de PlatformIO](../../firmware.tsv) | [Bibliotecas, tipo de letra da pantalla, contorno de traballo, SDK e contorno de execución](../../firmware-notices.txt) |
| Tipos de letra da pantalla OLED | [Inventario de tipos](../../firmware-fonts.tsv) | [Avisos tipográficos](../../firmware-notices.txt) |
| Aplicación web | [Versións fixadas por npm](../../npm.tsv) · [Imaxes, audio e vídeo](../../frontend-media.tsv) | [Paquetes, interface adaptada, tipos de letra, iconas e paquetes do navegador](../../frontend-notices.txt) |
| Python | [Distribucións por perfil](../../python.tsv) | [Paquetes de Python e material de terceiros incluído](../../python-notices.txt) |
| Servidor de identidade | [Ficheiros de Keycloak e coordenadas Maven](../../keycloak.tsv) | [Avisos de Keycloak e ficheiros Java](../../keycloak-notices.txt) |
| Plataforma | [Elementos do despregamento](#sistemas-operativos-e-servizos) | [Avisos seleccionados de servizos, execución e compilación](../../platform-notices.txt) |

Os índices distinguen as probas do ficheiro, do proxecto de orixe e dos metadatos. `UNRESOLVED` indica probas insuficientes ou contraditorias. Consérvanse os avisos orixinais de licenza, dereitos de autor, atribución, modificacións e garantía aplicables, incluídos os que só figuran no código fonte ou nos paquetes binarios de orixe.

## Nodo e radio do Gateway

O [nodo](../../../nodo/platformio.ini) e a [radio LoRa](../../../gateway/lora-radio/platformio.ini) empregan PlatformIO Espressif 32 e Arduino-ESP32. O núcleo de Arduino réxese pola LGPL. A [guía de dereitos de autor de ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) describe a súa licenza Apache e as excepcións por compoñente. Os avisos inclúen referencias a FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, a integración de LittleFS de Espressif e a GCC Runtime Library Exception. A licenza da plataforma por si soa non determina as condicións da imaxe de firmware ligada.

| Elemento | Uso e condicións específicas |
| --- | --- |
| M5Atom e M5-LoRaWAN-RAK | Soporte do nodo. Consérvanse os avisos MIT e os propios da implementación FFT e de M5Timer (LGPL-2.1-or-later) dentro de M5Atom. |
| M5Stack TinyGSM, EspSoftwareSerial e ghostl | A configuración do nodo remite á variante de TinyGSM de M5Stack (LGPLv3). EspSoftwareSerial e a súa dependencia ghostl usan LGPL-2.1-or-later. Compróbanse os obxectos realmente ligados. |
| PubSubClient e ArduinoJson | Bibliotecas MQTT e JSON baixo MIT. |
| FastLED | A biblioteca principal usa MIT. O ficheiro inclúe controladores adicionais, ArduinoJson, cq_kernel, KISS FFT e outro código con avisos propios. O efecto opcional Animartrix usa [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). A súa presenza no ficheiro non acredita que o nodo o empregue. |
| RadioLib e ThingPulse OLED | Bibliotecas de radio e pantalla baixo MIT. RadioLib tamén contén firmware e parches con avisos de Semtech. |
| Misc Fixed 6×10 | A radio LoRa emprega [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) para os textos e os contrasinais da OLED. A cabeceira do BDF declara o tipo de dominio público. Os glifos convértense internamente en columnas co espazamento axustado. O [aviso de firmware](../../firmware-notices.txt) conserva a declaración orixinal baixo `FW-9b1117cb52ce`. |
| Arimo | Nesta distribución a pantalla OLED da radio do Gateway emprega para cifras grandes e códigos mapas de bits derivados de [Arimo](https://github.com/googlefonts/Arimo). O tipo de letra e as táboas convertidas conservan a [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) nas distribucións de código aberto e comerciais. |

Cada distribución co tipo de letra ou as súas táboas inclúe os avisos de dereitos de autor de Arimo e a OFL íntegra. Os [avisos de firmware](../../firmware-notices.txt) reprodúcenos baixo `FW-6fbe364a67f5`. A OFL aplícase ao material tipográfico. O firmware propio de ModuLinkr conserva a súa licenza de software.

A [política de RAK3172-E](../../../gateway/pi-service/rak_policy.json) identifica a imaxe RUI3 de RAKwireless e o seu cargador por localización e pegada. Os datos de descarga non conceden permiso de redistribución. Aplícase o mesmo criterio ao firmware de fabricantes de módulos e aos binarios de SDK privativos.

## Aplicación web

O [manifesto](../../../gateway/pi-web/frontend/package.json) e o [ficheiro de versións fixadas](../../../gateway/pi-web/frontend/package-lock.json) describen as relacións entre paquetes, incluídos React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts e zxcvbn-ts. Os avisos web reúnen textos dos paquetes, atribucións de dicionarios e datos e material incorporado á marxe de npm. Algúns paquetes distinguen entre condicións do código e dos datos, como os dicionarios de zxcvbn e os datos de Can I Use en `caniuse-lite`. Lightning CSS emprega MPL 2.0.

O [parche de braces](../../../gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) e o [parche de Base UI](../../../gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) modifican dependencias instaladas. Consérvanse os avisos orixinais e os ficheiros necesarios para aplicar os parches co código que permite reproducir a aplicación entregada.

### Compoñentes adaptados e recursos gráficos

Importa a orixe de cada adaptación aínda que o paquete non figure entre as versións fixadas. As [notas dos compoñentes de identidade](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) distinguen o código copiado das referencias de deseño. Os avisos web reúnen os avisos locais de mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet e Vibra UI, con referencias a shadcn/ui e Spectrum UI. Intent UI Settings 06 figura como referencia de composición.

O [aviso de Vibra UI](../../../gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) abrangue catro controis adaptados. [Number Input](../../../gateway/pi-web/frontend/src/components/vibra/number-input.tsx) xestiona os valores numéricos. [Task Progress](../../../gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) e [Stage Progress](../../../gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) mostran o progreso das actualizacións de firmware. [Phone Input](../../../gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) emprega [formato e normalización locais](../../../gateway/pi-web/frontend/src/components/identity/phone.ts). A [táboa de usuarios](../../../gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) segue a distribución de columnas de Team Directory documentada nas [notas de deseño](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt).

As [condicións de Vibra UI](https://www.vibraui.com/legal/terms/) permiten o uso e a modificación en proxectos, incluídos os comerciais e para clientes, e restrinxen a republicación ou revenda do conxunto como biblioteca, colección de modelos ou rexistro. Non tratan expresamente a concesión aos destinatarios dunha licenza AGPL sobre o código adaptado.

O [exemplo de seguridade dos contrasinais](https://ui.spectrumhq.in/docs/password-strength) de Spectrum UI inspirou os catro segmentos. O [rexistro de deseño](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) identifícao como referencia visual. O [campo local](../../../gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) emprega Base UI Meter, InputGroup e Lucide cun [estimador zxcvbn local](../../../gateway/pi-web/frontend/src/lib/password-estimator.ts). Consérvase como referencia a [licenza do repositorio público de Spectrum UI](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE). O inventario non identifica nese campo ningún paquete de Spectrum UI nin modelo Pro.

A aplicación emprega Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter e Manrope mediante Fontsource. Cos ficheiros de cada tipo de letra consérvanse os avisos de dereitos de autor e a SIL Open Font License 1.1. Antes de distribuír tipos modificados compróbanse os nomes reservados. O [aviso de Pictogrammers](../../../gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) distingue entre iconas, tipos de letra e código. Os nomes de produtos, logotipos e capturas poden estar suxeitos a outros dereitos.

### Descargas do navegador e mapas

O [script de descarga de terceiros](../../../gateway/pi-web/get_vendor.sh) obtén esptool-js para Web Serial e, agás que se limite a recursos de execución, vis-network para a maqueta de topoloxía. Os [avisos web](../../frontend-notices.txt) inclúen os avisos dos paquetes distribuídos e textos relacionados. O [rexistro de dependencias de esptool-js](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) identifica pako, tslib e atob-lite. O [rexistro de vis-network](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) tamén inclúe vis-data, vis-util, contornos de execución de Babel, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject e uuid.

MapLibre GL JS e o seu proceso en segundo plano teñen avisos de software. O estilo, as teselas, os glifos e os datos do mapa teñen requisitos propios de atribución. Para OpenFreeMap Liberty consérvanse a atribución do provedor e as ligazóns a [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) e [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Os datos de OpenStreetMap ofrécense baixo a Open Database License. Antes de gardalos na caché, exportalos ou redistribuílos verifícanse a capa e o provedor reais.

## Gateway, servidor e ferramentas

O Gateway e o servidor usan contornos Python independentes. Os [requisitos do servidor](../../../server/api/requirements.txt), a [versión fixada para BACnet](../../../gateway/pi-service/bacnet-requirements.txt), as instrucións de despregamento e os [requisitos de validación de identidade](../../../server/keycloak/embedded_validation/requirements.txt) definen entradas distintas. O índice de Python rexistra versión, nome de distribución, pegada, probas e perfil, incluídas as dependencias exclusivas de desenvolvemento ou validación.

Paho MQTT ofrece EPL 2.0 ou BSD de tres cláusulas. AsyncSSH ofrece EPL 2.0 ou GPL versión 2 ou posterior. Paramiko usa LGPL e Psycopg 2 usa LGPL con excepcións. A ferramenta esptool de Python usa GPL versión 2 ou posterior. O paquete JavaScript esptool-js ten licenza Apache 2.0 propia. As bibliotecas nativas e os datos dos paquetes wheel poden ter condicións adicionais.

O [servizo BACnet](../../../gateway/pi-service/bacnet_service.py) importa [BACpypes3 0.1.0 de Joel Bender](https://github.com/JoelBender/BACpypes3). Os [metadatos publicados](https://pypi.org/project/bacpypes3/0.1.0/) indican MIT na expresión de licenza e BSD nun clasificador. O [debate co responsable](https://github.com/JoelBender/BACpypes3/discussions/212) deixa as condicións sen resolver. O índice de Python conserva ambas as declaracións. Esta atribución non concede outra licenza sobre a biblioteca. A revisión da distribución identifica os paquetes afectados.

O [descritor de versión de Keycloak](../../../server/keycloak/release.json) identifica o servidor de orixe. Keycloak usa Apache 2.0. Inclúe bibliotecas Java, produtos da compilación de Quarkus e controladores de bases de datos con licenzas propias. O provedor específico do proxecto e o contorno de execución orixinal teñen orixes distintas. Consérvanse os avisos orixinais e os metadatos dos ficheiros con cada contorno redistribuído.

O índice de Keycloak separa os avisos dos ficheiros (`notice_ids`) das referencias complementarias (`reference_ids`). Revísanse os JAR dos controladores mesmo se só hai conexión a PostgreSQL. A distribución examinada tamén inclúe [H2](https://h2database.com/html/license.html) (MPL 2.0 ou EPL 1.0), Microsoft JDBC (MIT), MariaDB Connector/J (LGPL-2.1-or-later) e MySQL Connector/J (GPLv2 con Universal FOSS Exception). Inclúense as exencións de responsabilidade pertinentes. O exemplo de aviso de H2 aplícase a un JAR de H2 sen modificar.

## Sistemas operativos e servizos

O [contedor do Gateway](../../../deploy/gateway/Dockerfile) compila con Node.js e executa Python sobre Debian. A [imaxe para Raspberry Pi](../../../deploy/raspberry-pi/build-image.sh) usa Raspberry Pi OS e o [contedor do servidor](../../../deploy/server/Dockerfile) usa Ubuntu. Unha imaxe base inclúe paquetes e firmware adicionais aos que indican as instrucións de construción.

| Área | Compoñentes que se teñen en conta ao entregalos |
| --- | --- |
| Base de datos do servidor | PostgreSQL 16 estándar con [PostgreSQL License](https://www.postgresql.org/about/licence/), tanto en instalacións propias como en servizos xestionados. |
| Almacenamento local e mensaxaría | [SQLite](https://www.sqlite.org/copyright.html) e Mosquitto. |
| Servidor e identidade | Nginx, OpenJDK, Keycloak, Smallstep CA e CLI, Certbot, OpenSSL, OpenSSH, paquetes de certificados, GnuPG e curl. |
| Gateway e equipo anfitrión | Linux, firmware e ficheiros de arranque de Raspberry Pi, Python, pip, interfaces serie e D-Bus, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, datos de zonas horarias e utilidades de arquivo. |
| Compilación e automatización | PlatformIO, paquetes do compilador e SDK, Node.js, npm, Docker Compose e as accións de GitHub checkout, setup-python, setup-node, upload-artifact e download-artifact. |

Con cada copia de PostgreSQL ou da súa documentación inclúense o aviso de dereitos de autor completo, a autorización e as exencións de responsabilidade. Os [avisos de plataforma](../../platform-notices.txt) conteñen o texto de PostgreSQL 16 baixo `SYS-f8e9a00f1e2f`.

A colección da plataforma reúne textos de referencia seleccionados dos proxectos orixinais. As revisións exactas, os parches, as excepcións do contorno de execución e as obrigas sobre o código fonte dependen da imaxe entregada. Consérvanse os ficheiros de cada paquete, como `/usr/share/doc/<package>/copyright`, e os directorios de licenzas de Java, Python e outros contornos.

O acceso a servizos externos, incluídos provedores de mapas, autoridades de certificación, GitHub Releases e provedores opcionais de modelos, réxese polas condicións de cada servizo. A licenza de software non inclúe contas, credenciais de acceso nin dereitos sobre contidos de terceiros.
