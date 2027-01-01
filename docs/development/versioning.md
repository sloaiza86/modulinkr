# Versiones y publicación

El archivo [VERSION](../../VERSION) identifica la versión general del código. El [historial de cambios](../../CHANGELOG.md) distingue la edición en preparación de las versiones publicadas.

## Consolidación inicial

La [1.0.0](https://github.com/sloaiza86/modulinkr/releases/tag/v1.0.0) es la primera versión publicada. Durante la consolidación se admiten cambios incompatibles en los mecanismos internos de instalación, actualización y mantenimiento mediante un incremento de la versión menor. Se mantienen los requisitos de firma, integridad, protección de datos y recuperación. **La publicación de la 1.1.0 cierra esta etapa.**

La 1.1.0 cambia los directorios del servicio y del visor del Gateway y el procedimiento de instalación en Linux. El visor de la 1.0.0 rechaza el [esquema 2 del catálogo](../../shared/protocol/software-updates.md#publicación) y no puede aplicar directamente la 1.1.0. Los [paquetes de instalación nativa en Linux](../../gateway/service/installer/README.md#instalación-nativa-en-pc) se destinan al alta inicial. No se utilizan para migrar un Gateway en servicio.

## Estabilidad

A partir de la publicación de la 1.1.0 se aplica estrictamente el [versionado semántico](https://semver.org/lang/es/) a los contratos públicos. El cambio de mayor impacto para quien utiliza el producto determina el incremento de versión.

| Cambio | Ejemplo a partir de 1.1.0 |
|---|---|
| Corrección compatible | 1.1.1 |
| Funcionalidad nueva compatible | 1.2.0 |
| Cambio incompatible que exige adaptar una instalación o un cliente | 2.0.0 |

## Qué se identifica

La versión general identifica la entrega. El manifiesto de distribución identifica la revisión y las versiones de Gateway, Servidor, firmware del nodo y firmware de la radio LoRa. Un componente sin cambios conserva su versión. Para reutilizar la imagen de la radio LoRa se comprueban las fuentes, la firma del catálogo de origen, el tamaño, la huella y la versión de la imagen. Se conserva la referencia a la publicación original. El visor, la ayuda instalada y la Wiki se preparan para la misma edición en los siete idiomas.

Cada trama, esquema, API, formato persistente y dependencia mantiene su numeración propia. Se modifica cuando cambia su contrato. Se registra la compatibilidad de las combinaciones que se ofrecen y se contrastan tanto la actualización como el retorno admitido por sus datos. La secuencia de un catálogo y la versión de un paquete son datos distintos.

## Preparar una entrega

Si cambia el proceso de actualización, se sigue el [criterio de aprobación previa](../../CONTRIBUTING.md#preparar-el-cambio). Antes de integrar se comprueba que la instalación anterior admite la candidata desde el visor, conserva los datos y permite recuperar el servicio. Si aparece un paso manual que no se había aprobado, se detiene la publicación y se corrige el recorrido.

1. Determinar los componentes afectados y revisar cambios, contratos y dependencias frente a la edición anterior.
2. Actualizar las versiones que correspondan, el [historial](../../CHANGELOG.md), los requisitos de instalación y la ayuda. Verificar que la identificación del material compilado coincide con sus fuentes.
3. [Compilar desde una revisión identificada](build.md) y preparar los paquetes por plataforma. Comprobar licencias, privacidad, firmas de prueba, integridad, compatibilidad y recuperación. Los candidatos y las claves de prueba se mantienen separados del material que se publicará.
4. Revisar los criterios de aceptación y los resultados de la validación completa de la distribución. Una prueba sobre una plataforma no acredita las demás.
5. Revisar la [selección de paquetes](../../.github/release-packages.json) y los [requisitos de firma y publicación](../../shared/protocol/software-updates.md#publicación). Tras autorizar la entrega, registrar la etiqueta aprobada en `MODULINKR_APPROVED_RELEASE`. El nombre de la etiqueta se forma con el prefijo `v` y el número de [VERSION](../../VERSION).
6. Crear la etiqueta anotada sobre la revisión aprobada de `main` con la evidencia de recuperación de SQLite. Al subirla a GitHub se inicia automáticamente [Release](../../.github/workflows/release.yml). Si se superan los controles y las aprobaciones de los entornos protegidos, se firman y publican los archivos de la entrega.
7. Antes de dar la aprobación final en GitHub se comprueban la etiqueta, la revisión de origen y los resultados de compilación, firma e integridad de GitHub Actions. Se aprovechan esos resultados sin descargar los instaladores.
8. Tras la publicación se descargan `SHA256SUMS`, su firma y los catálogos. Se verifican las firmas de la lista y del catálogo de actualizaciones con la [clave pública de confianza](../../gateway/service/update-catalog.pub). Se compara cada suma firmada con la huella SHA-256 que GitHub registra para el archivo publicado. Se comprueba que los enlaces de las guías corresponden a la versión y a la plataforma indicadas. Para comprobar el acceso a cada paquete basta con solicitar un byte y contrastar el tamaño total indicado en `Content-Range` con el del archivo publicado.
9. Solo se descarga un paquete completo si falta evidencia, hay una discrepancia o una prueba requiere su contenido. Se identifican el archivo y el motivo antes de descargarlo. Una firma inválida o una discrepancia sin resolver impiden dar por verificada la entrega. Se registra el resultado antes de anunciar la disponibilidad.

Una versión publicada conserva sus archivos y su identificación. Si se necesita corregirla, se prepara otra versión. Si una actualización falla, se evalúa el estado de los datos antes de volver a una revisión anterior. Se utiliza únicamente una ruta de recuperación compatible y comprobada.
