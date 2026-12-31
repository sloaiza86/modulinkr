# Avisos de terceros

[Original en inglés](../../../THIRD_PARTY_NOTICES.md) · [Idiomas](../README.md)

ModuLinkr utiliza bibliotecas, componentes adaptados, herramientas y servicios de otros proyectos. Sus autores conservan los derechos que correspondan. La [licencia de ModuLinkr](LICENSING.md) no sustituye las condiciones de esos materiales.

El registro abarca el árbol de código y los elementos declarados para compilar y desplegar. Puede incluir herramientas, dependencias condicionales o implementaciones de referencia. La revisión de distribución indica las versiones examinadas, los límites de las pruebas y las comprobaciones para una entrega real.

## Cómo localizar un aviso

Los índices son archivos de texto separados por tabuladores. Se localizan el paquete y su versión o la ruta del archivo y se busca cada identificador de `notice_ids` en el archivo de avisos correspondiente. Las fuentes preceden al texto y cada aviso idéntico aparece una sola vez por archivo. Se conservan el idioma y la atribución originales. La expresión de licencia de origen puede indicar alternativas, condiciones acumulativas o excepciones. Rigen el texto aplicable y las condiciones específicas del archivo.

| Componente | Inventario | Licencias y reconocimientos |
| --- | --- | --- |
| Nodo y radio del Gateway | [Bibliotecas de PlatformIO](../../firmware.tsv) | [Bibliotecas, tipografía de pantalla, framework, SDK y entorno de ejecución](../../firmware-notices.txt) |
| Fuentes de la pantalla OLED | [Inventario de fuentes](../../firmware-fonts.tsv) | [Avisos de las fuentes](../../firmware-notices.txt) |
| Aplicación web | [Versiones fijadas por npm](../../npm.tsv) · [Imágenes, audio y vídeo](../../frontend-media.tsv) | [Paquetes, interfaz adaptada, tipografías, iconos y paquetes del navegador](../../frontend-notices.txt) |
| Python | [Distribuciones por perfil](../../python.tsv) | [Paquetes de Python y material de terceros incluido](../../python-notices.txt) |
| Servidor de identidad | [Archivos de Keycloak y coordenadas Maven](../../keycloak.tsv) | [Avisos de Keycloak y archivos Java](../../keycloak-notices.txt) |
| Plataforma | [Elementos del despliegue](#sistemas-operativos-y-servicios) | [Avisos seleccionados de servicios, ejecución y compilación](../../platform-notices.txt) |

Los índices distinguen entre pruebas del archivo, del proyecto de origen y de los metadatos. `UNRESOLVED` señala pruebas insuficientes o contradictorias. Se conservan los avisos originales de licencia, derechos de autor, atribución, modificaciones y garantía aplicables, incluidos los que solo figuran en el código fuente o los paquetes binarios de origen.

## Nodo y radio del Gateway

El [nodo](../../../nodo/platformio.ini) y la [radio LoRa](../../../gateway/lora-radio/platformio.ini) utilizan PlatformIO Espressif 32 y Arduino-ESP32. El núcleo de Arduino se rige por la LGPL. La [guía de derechos de autor de ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) describe su licencia Apache y las excepciones por componente. Los avisos incluyen referencias a FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, la integración de LittleFS de Espressif y la GCC Runtime Library Exception. La licencia de la plataforma por sí sola no determina las condiciones de la imagen de firmware enlazada.

| Elemento | Uso y condiciones específicas |
| --- | --- |
| M5Atom y M5-LoRaWAN-RAK | Soporte del nodo. Se conservan los avisos MIT y los propios de la implementación FFT y de M5Timer (LGPL-2.1-or-later) dentro de M5Atom. |
| M5Stack TinyGSM, EspSoftwareSerial y ghostl | La configuración del nodo remite a la variante de TinyGSM de M5Stack (LGPLv3). EspSoftwareSerial y su dependencia ghostl usan LGPL-2.1-or-later. Se comprueban los objetos realmente enlazados. |
| PubSubClient y ArduinoJson | Bibliotecas MQTT y JSON bajo MIT. |
| FastLED | La biblioteca principal usa MIT. El archivo incluye controladores adicionales, ArduinoJson, cq_kernel, KISS FFT y otro código con avisos propios. El efecto opcional Animartrix usa [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). Su presencia en el archivo no acredita que el nodo lo utilice. |
| RadioLib y ThingPulse OLED | Bibliotecas de radio y pantalla bajo MIT. RadioLib contiene también firmware y parches con avisos de Semtech. |
| Misc Fixed 6×10 | La radio LoRa utiliza [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) para textos y contraseñas de la OLED. La cabecera del BDF declara la fuente de dominio público. Los glifos se convierten internamente a columnas con el espaciado ajustado. El [aviso de firmware](../../firmware-notices.txt) conserva la declaración original bajo `FW-9b1117cb52ce`. |
| Arimo | En esta distribución, la pantalla OLED de la radio del Gateway utiliza para cifras grandes y códigos mapas de bits derivados de [Arimo](https://github.com/googlefonts/Arimo). La fuente y las tablas convertidas conservan la [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) en distribuciones de código abierto y comerciales. |

Cada distribución con la fuente o sus tablas incluye los avisos de derechos de autor de Arimo y la OFL íntegra. Los [avisos de firmware](../../firmware-notices.txt) los reproducen bajo `FW-6fbe364a67f5`. La OFL se aplica a la tipografía. El firmware propio de ModuLinkr conserva su licencia de software.

La [política de RAK3172-E](../../../gateway/pi-service/rak_policy.json) identifica la imagen RUI3 de RAKwireless y su cargador por ubicación y huella. Los datos de descarga no conceden permiso de redistribución. Se sigue el mismo criterio para el firmware de fabricantes de módulos y los binarios de SDK propietarios.

## Aplicación web

El [manifiesto](../../../gateway/pi-web/frontend/package.json) y el [archivo de versiones fijadas](../../../gateway/pi-web/frontend/package-lock.json) describen las relaciones entre paquetes, incluidos React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts y zxcvbn-ts. Los avisos web reúnen textos de paquetes, atribuciones de diccionarios y datos y material incorporado al margen de npm. Algunos paquetes distinguen entre condiciones de código y datos, como los diccionarios de zxcvbn y los datos de Can I Use en `caniuse-lite`. Lightning CSS utiliza MPL 2.0.

El [parche de braces](../../../gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) y el [parche de Base UI](../../../gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) modifican dependencias instaladas. Se conservan los avisos originales y los archivos necesarios para aplicar los parches junto al código que permite reproducir la aplicación entregada.

### Componentes adaptados y recursos gráficos

Importa el origen de cada adaptación aunque el paquete no figure entre las versiones fijadas. Las [notas de componentes de identidad](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) distinguen el código copiado de las referencias de diseño. Los avisos web reúnen los avisos locales de mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet y Vibra UI, con referencias a shadcn/ui y Spectrum UI. Intent UI Settings 06 figura como referencia de composición.

El [aviso de Vibra UI](../../../gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) cubre cuatro controles adaptados. [Number Input](../../../gateway/pi-web/frontend/src/components/vibra/number-input.tsx) gestiona los valores numéricos. [Task Progress](../../../gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) y [Stage Progress](../../../gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) muestran el progreso de las actualizaciones de firmware. [Phone Input](../../../gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) utiliza [formato y normalización locales](../../../gateway/pi-web/frontend/src/components/identity/phone.ts). La [tabla de usuarios](../../../gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) sigue la distribución de columnas de Team Directory documentada en las [notas de diseño](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt).

Las [condiciones de Vibra UI](https://www.vibraui.com/legal/terms/) permiten el uso y la modificación en proyectos, incluidos los comerciales y para clientes, y restringen la republicación o reventa del conjunto como biblioteca, colección de plantillas o registro. No tratan expresamente la concesión a los destinatarios de una licencia AGPL sobre el código adaptado.

El [ejemplo de seguridad de contraseñas](https://ui.spectrumhq.in/docs/password-strength) de Spectrum UI inspiró los cuatro segmentos. El [registro de diseño](../../../gateway/pi-web/frontend/src/components/identity/NOTICE.txt) lo identifica como referencia visual. El [campo local](../../../gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) utiliza Base UI Meter, InputGroup y Lucide con un [estimador zxcvbn local](../../../gateway/pi-web/frontend/src/lib/password-estimator.ts). Se conserva como referencia la [licencia del repositorio público de Spectrum UI](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE). El inventario no identifica en ese campo ningún paquete de Spectrum UI ni plantilla Pro.

La aplicación utiliza Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter y Manrope mediante Fontsource. Con los archivos de cada fuente se conservan los avisos de derechos de autor y la SIL Open Font License 1.1. Antes de distribuir fuentes modificadas se comprueban los nombres reservados. El [aviso de Pictogrammers](../../../gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) distingue entre iconos, fuentes y código. Los nombres de productos, logotipos y capturas pueden estar sujetos a derechos adicionales.

### Descargas del navegador y mapas

El [script de descarga de terceros](../../../gateway/pi-web/get_vendor.sh) obtiene esptool-js para Web Serial y, salvo que se limite a recursos de ejecución, vis-network para la maqueta de topología. Los [avisos web](../../frontend-notices.txt) incluyen los avisos de los paquetes distribuidos y textos relacionados. El [registro de dependencias de esptool-js](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) identifica pako, tslib y atob-lite. El [registro de vis-network](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) también incluye vis-data, vis-util, entornos de ejecución de Babel, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject y uuid.

MapLibre GL JS y su proceso en segundo plano tienen avisos de software. El estilo, las teselas, los glifos y los datos del mapa tienen requisitos propios de atribución. Para OpenFreeMap Liberty se conservan la atribución del proveedor y los enlaces a [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) y [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Los datos de OpenStreetMap se ofrecen bajo la Open Database License. Antes de almacenarlos en caché, exportarlos o redistribuirlos se verifican la capa y el proveedor reales.

## Gateway, servidor y herramientas

El Gateway y el servidor usan entornos Python independientes. Los [requisitos del servidor](../../../server/api/requirements.txt), la [versión fijada para BACnet](../../../gateway/pi-service/bacnet-requirements.txt), las instrucciones de despliegue y los [requisitos de validación de identidad](../../../server/keycloak/embedded_validation/requirements.txt) definen entradas distintas. El índice de Python registra versión, nombre de distribución, huella, evidencia y perfil, incluidas las dependencias exclusivas de desarrollo o validación.

Paho MQTT ofrece EPL 2.0 o BSD de tres cláusulas. AsyncSSH ofrece EPL 2.0 o GPL versión 2 o posterior. Paramiko usa LGPL y Psycopg 2 usa LGPL con excepciones. La herramienta esptool de Python utiliza GPL versión 2 o posterior. El paquete JavaScript esptool-js tiene licencia Apache 2.0 propia. Las bibliotecas nativas y los datos de los paquetes wheel pueden tener condiciones adicionales.

El [servicio BACnet](../../../gateway/pi-service/bacnet_service.py) importa [BACpypes3 0.1.0 de Joel Bender](https://github.com/JoelBender/BACpypes3). Los [metadatos publicados](https://pypi.org/project/bacpypes3/0.1.0/) indican MIT en la expresión de licencia y BSD en un clasificador. El [debate con el responsable](https://github.com/JoelBender/BACpypes3/discussions/212) deja las condiciones sin resolver. El índice de Python conserva ambas declaraciones. Esta atribución no concede otra licencia sobre la biblioteca. La revisión de distribución identifica los paquetes afectados.

El [descriptor de versión de Keycloak](../../../server/keycloak/release.json) identifica el servidor de origen. Keycloak usa Apache 2.0. Incluye bibliotecas Java, productos de compilación de Quarkus y controladores de bases de datos con licencias propias. El proveedor específico del proyecto y el entorno de ejecución original tienen orígenes distintos. Se conservan los avisos originales y los metadatos de los archivos con cada entorno redistribuido.

El índice de Keycloak separa los avisos incluidos en los archivos (`notice_ids`) de las referencias complementarias (`reference_ids`). Se inspeccionan los JAR de controladores incluso si solo se conecta a PostgreSQL. La distribución examinada incluye también [H2](https://h2database.com/html/license.html) (MPL 2.0 o EPL 1.0), Microsoft JDBC (MIT), MariaDB Connector/J (LGPL-2.1-or-later) y MySQL Connector/J (GPLv2 con Universal FOSS Exception). Se incluyen las exenciones de responsabilidad pertinentes. El ejemplo de aviso de H2 se aplica a un JAR de H2 sin modificar.

## Sistemas operativos y servicios

El [contenedor del Gateway](../../../deploy/gateway/Dockerfile) compila con Node.js y ejecuta Python sobre Debian. La [imagen para Raspberry Pi](../../../deploy/raspberry-pi/build-image.sh) utiliza Raspberry Pi OS y el [contenedor del servidor](../../../deploy/server/Dockerfile) usa Ubuntu. Una imagen base incluye paquetes y firmware adicionales a los que indican las instrucciones de construcción.

| Área | Componentes que se tienen en cuenta al entregarlos |
| --- | --- |
| Base de datos del servidor | PostgreSQL 16 estándar con [PostgreSQL License](https://www.postgresql.org/about/licence/), tanto en instalaciones propias como en servicios gestionados. |
| Almacenamiento local y mensajería | [SQLite](https://www.sqlite.org/copyright.html) y Mosquitto. |
| Servidor e identidad | Nginx, OpenJDK, Keycloak, Smallstep CA y CLI, Certbot, OpenSSL, OpenSSH, paquetes de certificados, GnuPG y curl. |
| Gateway y equipo anfitrión | Linux, firmware y archivos de arranque de Raspberry Pi, Python, pip, interfaces serie y D-Bus, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, datos de zonas horarias y utilidades de archivo. |
| Compilación y automatización | PlatformIO, paquetes del compilador y SDK, Node.js, npm, Docker Compose y las acciones de GitHub checkout, setup-python, setup-node, upload-artifact y download-artifact. |

Con cada copia de PostgreSQL o su documentación se incluyen el aviso de derechos de autor completo, la autorización y las exenciones de responsabilidad. Los [avisos de plataforma](../../platform-notices.txt) contienen el texto de PostgreSQL 16 bajo `SYS-f8e9a00f1e2f`.

La colección de plataforma reúne textos de referencia seleccionados de los proyectos originales. Las revisiones exactas, los parches, las excepciones del entorno de ejecución y las obligaciones sobre el código fuente dependen de la imagen entregada. Se conservan los archivos de cada paquete, como `/usr/share/doc/<package>/copyright`, y los directorios de licencias de Java, Python y otros entornos.

El acceso a servicios externos, incluidos proveedores de mapas, autoridades de certificación, GitHub Releases y proveedores opcionales de modelos, se rige por las condiciones de cada servicio. La licencia de software no incluye cuentas, credenciales de acceso ni derechos sobre contenidos de terceros.
