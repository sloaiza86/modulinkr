# Third-party notices

ModuLinkr uses libraries, adapted components, tools and services from other projects. Their authors retain any applicable rights. The [ModuLinkr license](LICENSING.md) does not replace the terms for those materials.

This register covers the source tree and its declared build and deployment inputs. An entry can describe a tool, a conditional dependency or a reference implementation. The distribution review identifies the versions examined, the limits of the evidence and the checks for an actual delivery.

## Finding a notice

The indexes are tab-separated text. Look up a package and its version or archive path, then search the corresponding notice file for each identifier in `notice_ids`. Each record lists its sources before the text. Identical notices appear once per file. Original notices keep their language and attribution. An upstream license expression may describe alternatives, cumulative conditions or an exception. The applicable text and any file-specific terms control.

| Component | Inventory | License texts and acknowledgements |
| --- | --- | --- |
| Node and gateway radio | [PlatformIO libraries](licensing/firmware.tsv) | [Libraries, display font, framework, SDK and runtime](licensing/firmware-notices.txt) |
| OLED font sources | [Font inventory](licensing/firmware-fonts.tsv) | [Font notices](licensing/firmware-notices.txt) |
| Web application | [npm lockfile entries](licensing/npm.tsv) · [Images, audio and video](licensing/frontend-media.tsv) | [Packages, adapted UI, fonts, icons and browser bundles](licensing/frontend-notices.txt) |
| Python | [Distributions by profile](licensing/python.tsv) | [Python packages and included third-party material](licensing/python-notices.txt) |
| Identity server | [Keycloak archives and Maven coordinates](licensing/keycloak.tsv) | [Keycloak and Java archive notices](licensing/keycloak-notices.txt) |
| Platform | [Deployment inputs](#operating-systems-and-services) | [Selected service, runtime and build notices](licensing/platform-notices.txt) |

The indexes distinguish evidence from an archive, a parent project and metadata. `UNRESOLVED` identifies missing or conflicting evidence. Preserve the original license, copyright, attribution, modification and warranty notices that apply to the delivered files, including notices present only in upstream source or binary packages.

## Node and gateway radio

The [node](nodo/platformio.ini) and [LoRa radio](gateway/lora-radio/platformio.ini) use PlatformIO Espressif 32 and Arduino-ESP32. The Arduino core carries LGPL terms. The [ESP-IDF copyright guide](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/COPYRIGHT.html) describes its Apache license and component exceptions. The notice collection includes references for FreeRTOS, lwIP, Newlib, Mbed TLS, LittleFS, the Espressif LittleFS integration and the GCC Runtime Library Exception. A platform license alone cannot establish the terms of a linked firmware image.

| Input | Use and separate terms |
| --- | --- |
| M5Atom and M5-LoRaWAN-RAK | Node support. Preserve the MIT notices and the separate notices for the FFT implementation and LGPL-2.1-or-later M5Timer inside M5Atom. |
| M5Stack TinyGSM, EspSoftwareSerial and ghostl | The node configuration references the M5Stack fork of TinyGSM, which carries LGPLv3. EspSoftwareSerial and its ghostl dependency carry LGPL-2.1-or-later. Check the actual linked objects. |
| PubSubClient and ArduinoJson | MQTT and JSON libraries under MIT terms. |
| FastLED | The main library is MIT licensed. Its archive includes additional drivers, ArduinoJson, cq_kernel, KISS FFT and other code with separate notices. The optional Animartrix effect carries [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). Its presence in the archive does not establish use by the node. |
| RadioLib and ThingPulse OLED | Radio and display libraries under MIT terms. RadioLib also contains firmware and patches with Semtech notices. |
| Misc Fixed 6×10 | The LoRa radio uses [Misc Fixed 6×10](https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf) for OLED text and passwords. The BDF header states that the font is in the public domain. The glyphs are converted internally to column bitmaps with adjusted spacing. The [firmware notice](licensing/firmware-notices.txt) preserves the original statement under `FW-9b1117cb52ce`. |
| Arimo | The gateway radio in this distribution uses bitmap fonts derived from [Arimo](https://github.com/googlefonts/Arimo) for large numbers and codes on its OLED display. The font and its converted tables remain under the [SIL Open Font License 1.1](https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/OFL.txt) (OFL-1.1) in both open source and commercial distributions. |

Include the Arimo copyright notices and the complete OFL with every distribution containing the font or its bitmap tables. The [firmware notices](licensing/firmware-notices.txt) reproduce both under `FW-6fbe364a67f5`. The OFL applies to the font material. ModuLinkr’s own firmware remains subject to its applicable software license.

The [RAK3172-E policy](gateway/pi-service/rak_policy.json) identifies the RAKwireless RUI3 image and uploader by location and digest. Download information does not convey redistribution permission. The same distinction applies to firmware supplied by module manufacturers and to proprietary SDK binaries.

## Web application

The [manifest](gateway/pi-web/frontend/package.json) and [lockfile](gateway/pi-web/frontend/package-lock.json) identify the package graph, including React, Base UI, Tailwind CSS, Vite, MapLibre GL JS, Lucide, Recharts and zxcvbn-ts. The web notices include package texts, dictionary and data acknowledgements, and material that entered the application outside npm. Some packages have distinct terms for code and data, including the zxcvbn dictionaries and the Can I Use data in `caniuse-lite`. Lightning CSS uses MPL 2.0.

The [braces patch](gateway/pi-web/frontend/scripts/security/braces-3.0.3-patch.json) and the [Base UI patch](gateway/pi-web/frontend/scripts/accessibility/base-ui-1.9.0-dismiss-label.json) change installed dependencies. Keep the upstream notices and the patch inputs with the source needed to reproduce the delivered application.

### Adapted components and artwork

The origin of each adaptation matters even when its package is absent from the lockfile. The [identity component notes](gateway/pi-web/frontend/src/components/identity/NOTICE.txt) distinguish copied code from design references. The web notices collect the local notices for mapcn, EasyUI, ReUI, Dashboardblocks, Cnippet and Vibra UI, with references for shadcn/ui and Spectrum UI. Intent UI Settings 06 is identified as a composition reference.

The [Vibra UI notice](gateway/pi-web/frontend/src/components/vibra/NOTICE.txt) covers four adapted controls. [Number Input](gateway/pi-web/frontend/src/components/vibra/number-input.tsx) handles numeric controls. [Task Progress](gateway/pi-web/frontend/src/interface/controls/components/vibra/task-progress.jsx) and [Stage Progress](gateway/pi-web/frontend/src/components/vibra/stage-progress.tsx) show firmware update progress. [Phone Input](gateway/pi-web/frontend/src/interface/controls/components/identity/phone-input.jsx) uses [local formatting and normalization](gateway/pi-web/frontend/src/components/identity/phone.ts). The [users table](gateway/pi-web/frontend/src/interface/controls/review/users-settings.jsx) follows the column layout of Team Directory, as recorded in the [design notes](gateway/pi-web/frontend/src/components/identity/NOTICE.txt).

The [Vibra UI terms](https://www.vibraui.com/legal/terms/) allow project use and modification, including commercial and client work, and restrict republication or resale of the kit as a library, template collection or registry. They do not expressly address licensing the adapted source to downstream users under the AGPL.

The [password strength example](https://ui.spectrumhq.in/docs/password-strength) from Spectrum UI informed the four-segment layout. The [design record](gateway/pi-web/frontend/src/components/identity/NOTICE.txt) identifies it as a visual reference. The [local field](gateway/pi-web/frontend/src/interface/access/components/identity/account-password-input.jsx) uses Base UI Meter, InputGroup and Lucide with a [local zxcvbn estimator](gateway/pi-web/frontend/src/lib/password-estimator.ts). The [Spectrum UI public repository license](https://github.com/arihantcodes/spectrum-ui/blob/main/LICENSE) is retained as a reference. The inventory does not identify a Spectrum UI package or a Pro template in that field.

The application uses Atkinson Hyperlegible Next, DM Sans, Geist, IBM Plex Sans, Instrument Sans, Inter and Manrope through Fontsource. Preserve the respective copyright and SIL Open Font License 1.1 texts with the font files. Check reserved font names before distributing changed fonts. The [Pictogrammers notice](gateway/pi-web/frontend/src/assets/network/MDI-LICENSE.txt) distinguishes icon, font and code terms. Product names, logos and screenshots may also involve separate rights.

### Browser downloads and maps

[The vendor download script](gateway/pi-web/get_vendor.sh) obtains esptool-js for Web Serial and, unless restricted to runtime assets, vis-network for the topology mockup. The [web notices](licensing/frontend-notices.txt) include the bundle notices and related package texts. The [esptool-js dependency record](https://github.com/espressif/esptool-js/blob/1e721b05e59a251e9d160c6dab4c63021269a35d/package-lock.json) identifies pako, tslib and atob-lite. The [vis-network dependency record](https://github.com/visjs/vis-network/blob/ab248e5f6ce2a882a84e4664e1d3c26307e9fdf4/package-lock.json) also identifies vis-data, vis-util, Babel runtimes, core-js-pure, Hammer.js, component-emitter, keycharm, style-inject and uuid.

MapLibre GL JS and its worker have software notices. The map style, tiles, glyphs and data have their own attribution requirements. For the OpenFreeMap Liberty layer, preserve the provider attribution and links to [OpenFreeMap](https://openfreemap.org/quick_start/), [OpenMapTiles](https://openmaptiles.org/) and [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). OpenStreetMap data is available under the Open Database License. Check the actual layer and provider before caching, exporting or redistributing map data.

## Gateway, server and tools

The gateway and server use separate Python environments. The [server requirements](server/api/requirements.txt), [BACnet pin](gateway/pi-service/bacnet-requirements.txt), deployment recipes and [identity validation requirements](server/keycloak/embedded_validation/requirements.txt) define different inputs. The Python index preserves version, distribution name, digest, evidence and profile, including dependencies used only for development or validation.

Paho MQTT offers EPL 2.0 or BSD three-clause terms. AsyncSSH offers EPL 2.0 or GPL version 2 or later. Paramiko carries LGPL terms. Psycopg 2 has LGPL terms with exceptions. The Python esptool utility carries GPL version 2 or later. The JavaScript package esptool-js has its own Apache 2.0 license. Native libraries and data shipped in wheels may carry additional terms.

The [BACnet service](gateway/pi-service/bacnet_service.py) imports [BACpypes3 0.1.0 by Joel Bender](https://github.com/JoelBender/BACpypes3). Its [published metadata](https://pypi.org/project/bacpypes3/0.1.0/) specifies MIT in the license expression and BSD in a classifier. The [maintainer’s discussion](https://github.com/JoelBender/BACpypes3/discussions/212) leaves the applicable terms unsettled. The Python index preserves both declarations. This attribution supplies no separate license for the library. See the distribution review for the affected packages.

The [Keycloak release descriptor](server/keycloak/release.json) identifies the upstream server. Keycloak uses Apache 2.0. Its distribution includes Java libraries, Quarkus build output and database drivers with independent license records. The project-specific provider and the upstream runtime have distinct origins. Keep the upstream distribution notices and archive metadata with any redistributed runtime.

The Keycloak index separates in-archive notices (`notice_ids`) from supplementary references (`reference_ids`). For database drivers, inspect the actual JARs even when the deployment connects only to PostgreSQL. The inspected distribution also contains the [H2 engine](https://h2database.com/html/license.html) under MPL 2.0 or EPL 1.0, Microsoft JDBC under MIT, MariaDB Connector/J under LGPL-2.1-or-later and MySQL Connector/J under GPLv2 with the Universal FOSS Exception. Include the relevant disclaimers. The H2 notice example applies to an unmodified H2 JAR.

## Operating systems and services

The [gateway container](deploy/gateway/Dockerfile) uses a Node.js build stage and a Python runtime on Debian. The [Raspberry Pi image](deploy/raspberry-pi/build-image.sh) uses Raspberry Pi OS. The [server container](deploy/server/Dockerfile) uses Ubuntu. A base image includes packages and firmware beyond those named in the recipes.

| Area | Components to account for when supplied |
| --- | --- |
| Server database | Standard PostgreSQL 16 under the [PostgreSQL License](https://www.postgresql.org/about/licence/), for both self-hosted deployments and managed services. |
| Local storage and messaging | [SQLite](https://www.sqlite.org/copyright.html) and Mosquitto. |
| Server and identity | Nginx, OpenJDK, Keycloak, Smallstep CA and CLI, Certbot, OpenSSL, OpenSSH, certificate bundles, GnuPG and curl. |
| Gateway and host | Linux, Raspberry Pi firmware and boot files, Python, pip, serial and D-Bus bindings, NetworkManager, dnsmasq, nftables, iproute2, iw, Avahi, time zone data and archive utilities. |
| Build and automation | PlatformIO, compiler and SDK packages, Node.js, npm, Docker Compose and the checkout, setup-python, setup-node, upload-artifact and download-artifact GitHub Actions. |

Include the full PostgreSQL copyright notice, permission grant and disclaimers with every copy of PostgreSQL or its documentation. The [platform notices](licensing/platform-notices.txt) include the PostgreSQL 16 text under `SYS-f8e9a00f1e2f`.

The platform collection contains selected upstream texts for reference. Exact package revisions, patches, runtime exceptions and source obligations depend on the delivered image. Preserve package-specific files such as `/usr/share/doc/<package>/copyright` and the license directories supplied with Java, Python and other runtimes.

Access to external services, including map providers, certificate authorities, GitHub Releases and optional model providers, is governed separately by the relevant service terms. A software license does not include an account, access credentials or rights in third-party content.
