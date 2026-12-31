# ModuLinkr

ModuLinkr recoge mediciones de dispositivos Modbus y permite operar sus controles desde un visor web. Los nodos se comunican por LoRa y pueden utilizar NB-IoT como vía de respaldo. El Gateway recibe las tramas y conserva los datos pendientes de entrega. El Servidor reúne el histórico y gestiona las cuentas, las alarmas y las integraciones.

**Estado de la versión 1.0.0**

Este número identifica el código. Sigue pendiente la validación completa de la distribución. No hay una versión estable 1.0.0 publicada. Antes de instalar se deben comprobar el destino del paquete, la firma y los requisitos de la versión. Los archivos de código fuente y los resultados temporales de integración continua no son instaladores firmados.

## Empezar

En la [guía de instalación](docs/help/installation/es.md) se compara la imagen de Raspberry Pi con la instalación nativa en Linux y Docker Compose. La [puesta en marcha](docs/help/setup/es.md) explica cómo elegir un Servidor, comprobar su identidad y activar la primera cuenta. El [manual de usuario](docs/help/manual/es.md) sigue el recorrido desde el primer nodo hasta la consulta de datos, la operación y la recuperación.

Se puede consultar la [ayuda de esta revisión en siete idiomas](docs/help/README.md) o la [Wiki de GitHub](https://github.com/sloaiza86/modulinkr/wiki). La Wiki puede incorporar cambios aún pendientes de integración. Para un equipo en servicio se utiliza la ayuda incluida en su versión.

En [Descargas y versiones](https://github.com/sloaiza86/modulinkr/releases) se indican los paquetes disponibles. Si no aparece un paquete para el equipo y la arquitectura elegidos, su descarga aún no está disponible.

## Entender el sistema

| Necesidad | Documento de referencia |
|---|---|
| Consultar funciones, perfiles y criterios de aceptación | [Diseño funcional](docs/functional-design/README.md) |
| Seguir una medición o una orden entre equipos | [Arquitectura](ARCHITECTURE.md) |
| Conocer las decisiones y sus consecuencias | [Registros de decisión](docs/adr/README.md) |
| Interpretar tramas, mensajes, datos y compatibilidad | [Protocolos](shared/protocol/README.md) |
| Compilar y comprobar una revisión | [Compilación desde las fuentes](docs/development/build.md) |
| Generar la referencia HTTP y de código | [Referencia técnica](docs/api/README.md) |
| Preparar y probar un cambio | [Guía de contribución](CONTRIBUTING.md) |
| Interpretar una versión | [Versiones y publicación](docs/development/versioning.md) y [cambios](CHANGELOG.md) |
| Comunicar un problema de seguridad | [Comunicación privada](SECURITY.md) |

## Licencias

El software original se ofrece bajo [GNU AGPL versión 3 exclusivamente](LICENSE). Se detallan el [alcance de la licencia](LICENSING.md) y los [avisos de terceros](THIRD_PARTY_NOTICES.md).
