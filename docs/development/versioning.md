# Versiones y publicación

El archivo [VERSION](../../VERSION) identifica la versión general del código. La primera referencia pública de esta serie es 1.0.0. Se aplica [versionado semántico](https://semver.org/lang/es/) sobre los contratos públicos del producto.

| Naturaleza del cambio | Ejemplo a partir de 1.0.0 |
|---|---|
| Corrección compatible | 1.0.1 |
| Función compatible con la versión anterior | 1.1.0 |
| Cambio incompatible que exige adaptar una instalación o un cliente | 2.0.0 |

Una edición puede reunir varias correcciones. Determina el incremento el cambio de mayor impacto para quien utiliza el producto. Mientras la edición no se haya publicado se conserva su número durante la preparación.

## Qué se identifica

La versión general identifica la entrega. El manifiesto de distribución identifica la revisión y las versiones de Gateway, Servidor, firmware de nodo y radio. En el punto de partida se alinean en 1.0.0. En las entregas siguientes un componente sin cambios conserva su versión. El visor y sus manuales se preparan para la edición con la que se instalan.

Cada trama, esquema, API, formato persistente y dependencia mantiene su numeración propia. Se modifica cuando cambia su contrato. Se registra la compatibilidad de las combinaciones que se ofrecen y se contrastan tanto la actualización como el retorno admitido por sus datos. La secuencia de un catálogo y la versión de un paquete son datos distintos.

## Preparar una entrega

1. Determinar los componentes afectados y revisar cambios, contratos y dependencias frente a la edición anterior.
2. Actualizar las versiones que correspondan, el [historial](../../CHANGELOG.md), los requisitos de instalación y la ayuda. Verificar que la identificación del material compilado coincide con sus fuentes.
3. [Compilar desde una revisión identificada](build.md) y preparar los paquetes por plataforma. Comprobar licencias, privacidad, firmas de prueba, integridad, compatibilidad y recuperación. Los candidatos y las claves de prueba se mantienen separados del material que se publicará.
4. Revisar los criterios de aceptación y los resultados de la validación completa de la distribución. Una prueba sobre una plataforma no acredita las demás.
5. Revisar la [selección de paquetes](../../.github/release-packages.json) y los [requisitos de firma y publicación](../../shared/protocol/software-updates.md#publicación). Tras autorizar la entrega, registrar la etiqueta aprobada en `MODULINKR_APPROVED_RELEASE`. Para la primera versión estable corresponde `v1.0.0`.
6. Crear la etiqueta anotada sobre la revisión aprobada de `main` con la evidencia de recuperación de SQLite. Al subirla a GitHub se inicia automáticamente [Release](../../.github/workflows/release.yml). Si se superan los controles y las aprobaciones de los entornos protegidos, se firman y publican los archivos de la entrega.
7. Descargar el material publicado, verificarlo de forma independiente y contrastar el catálogo y los enlaces de cada modalidad. Registrar el resultado antes de anunciar la disponibilidad.

Una versión publicada conserva sus archivos y su identificación. Si se necesita corregirla, se prepara otra versión. Si una actualización falla, se evalúa el estado de los datos antes de volver a una revisión anterior. Se utiliza únicamente una ruta de recuperación compatible y comprobada.
