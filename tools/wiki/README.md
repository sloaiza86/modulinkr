# Manuales de ModuLinkr en GitHub Wiki

La Wiki contiene los manuales de instalación, puesta en marcha y uso en español, inglés, catalán, valenciano, euskera, gallego y aranés. La ayuda del Gateway y los PDF se preparan con la [copia aprobada de los manuales](../../docs/help/README.md). Cada Gateway conserva esa edición hasta que se actualiza.

Antes de redactar o reorganizar la ayuda se aplica la [guía editorial](../../docs/development/documentation.md). Allí se definen la navegación por tareas, los ejemplos de formato y redacción, las convenciones por idioma y los criterios de aceptación. Este documento describe cómo conservar y verificar una edición.

En cada solicitud de incorporación, el [control de integración](../../.github/workflows/ci.yml) comprueba que la guía existe y que se enlaza desde las normas de contribución. Si cambia la ayuda, el lector, la guía, el generador, la versión o un flujo de trabajo, también se ejecutan las pruebas de los manuales y se exporta la edición. Un fallo impide que se supere el control obligatorio `verified`. El [flujo de documentación](../../.github/workflows/documentation.yml) conserva el manifiesto para revisar la propuesta. La comprobación de la redacción y del recorrido corresponde a quien revisa el cambio.

## Editar una tarea

Al guardar un cambio en la Wiki, el texto queda publicado de inmediato. Se comprueba que las capturas correspondan al entorno ficticio y se excluyen datos de instalaciones reales.

En la [portada](https://github.com/sloaiza86/modulinkr/wiki) se elige el idioma. El índice muestra las tareas por tema. El menú lateral conserva el acceso a instalación, puesta en marcha y manual de usuario. Para cambiar de idioma sin perder la tarea se despliega el selector bajo el título. El pie permite continuar por el recorrido o volver a la tarea anterior.

Para corregir un artículo se abre su página y se pulsa **Edit**. Se mantiene el nombre de la página porque forma parte de la dirección. GitHub muestra el título. Las claves de los temas y el orden de los apartados permiten al lector abrir la ayuda de cada pantalla y a Lirki localizar el texto. No se escriben números de capítulo en el artículo, el menú ni las referencias.

Se puede corregir el texto de un párrafo o de un paso en su línea original. Se conservan el orden y la numeración de los pasos, las líneas en blanco, los títulos, los controles destacados, los enlaces, los bloques de código, las imágenes y sus pies. Por ejemplo, al corregir una frase junto a **Asistente de IA**, se mantiene el rótulo. El lector recupera el enlace a la pantalla a partir de la edición incorporada. La Wiki no conoce la dirección del Gateway de cada instalación.

Una modificación de estructura, una imagen nueva, un cambio de nombre o una baja requiere revisión conjunta del artículo, sus traducciones y la navegación. La importación se detiene en estos casos. No se aplica una eliminación por ausencia de un archivo.

## Revisar la propuesta en GitHub

Al guardar una guía, el [flujo de la Wiki](../../.github/workflows/wiki-sync.yml) compara la edición completa con los manuales de la rama principal. Si hay cambios de texto admisibles, abre una solicitud de incorporación. En ella se indican los capítulos, las traducciones y las imágenes que se deben revisar. Se mantiene una sola vía de edición. Un cambio directo en `docs/help/` alteraría la referencia de la próxima comparación.

La edición de la Wiki se limita a colaboradores. En la [configuración de Actions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#setting-the-permissions-of-the-github_token-for-your-repository) se conserva la lectura como permiso predeterminado y se habilita **Allow GitHub Actions to create and approve pull requests**. El flujo usa ese permiso para abrir la propuesta. La revisión y la integración corresponden a una persona.

Si aparece **Approve workflows to run**, una persona con permiso de escritura revisa la diferencia y autoriza las [comprobaciones de la solicitud](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs). Esa autorización permite ejecutar las pruebas. Para integrar el cambio, se comprueba además que el artículo sigue vigente, que los pasos son correctos y que se han revisado las traducciones y las figuras afectadas.

Al integrar la propuesta, el [flujo de documentación](../../.github/workflows/documentation.yml) conserva el manifiesto de la Wiki. Los PDF se [generan a petición](#generar-los-pdf-a-petición). La siguiente distribución incorpora la ayuda revisada. Si se rechaza la propuesta, se corrige también el contenido visible en la Wiki.

## Preparar el entorno

Se utiliza Python 3.12 en Linux o macOS. Los ejemplos se ejecutan en Bash desde la raíz de la revisión de confianza del código. En GitHub Actions se usa la rama principal para ejecutar las herramientas. La versión se toma de la portada aprobada en formato `x.y.z`. La portada identifica la edición y enlaza el índice de cada idioma. Se conserva la versión en las instrucciones que la requieren. La exportación y la comparación utilizan solo la biblioteca estándar.

```bash
set -euo pipefail
VERSION="$(python3 -B -c 'from pathlib import Path; print(Path("docs/help/README.md").read_text(encoding="utf-8").splitlines()[0].split()[-1])')"
WORK="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/manuals.XXXXXXXX")"
WORK="$(cd "$WORK" && pwd -P)"
python3 -B -m unittest discover -s tools/wiki -v
```

Cada salida debe ser nueva, estar fuera de los árboles de entrada y tener una ruta directa sin enlaces simbólicos. Se conservan los originales. Las herramientas no ejecutan Git ni publican archivos.

## Exportar una edición

```bash
python3 -B tools/wiki/manuals.py export --version "$VERSION" --source docs/help --out "$WORK/export"
```

Se prepara únicamente el contenido de `$WORK/export/wiki/` para el repositorio de la Wiki. Se generan la portada, un índice por idioma, un índice por guía y un artículo por tarea e idioma. Los índices de guía conservan las direcciones anteriores y sus anclas. GitHub utiliza `_Sidebar.md` para el menú lateral. En `$WORK/export/manifest.json` quedan la versión, la huella de edición y las huellas SHA-256 de los originales y de la Wiki. Se conserva ese manifiesto con la revisión aprobada, fuera de la Wiki. Las siguientes ediciones parten de la Wiki. Una exportación automática sobre ella podría borrar cambios en revisión.

A partir de la edición 1.1.0, la portada de la Wiki identifica la versión. Los artículos y las guías enlazan al índice de su idioma sin repetir la versión en la cabecera. Los requisitos, las instrucciones y las descargas conservan la versión que les corresponde. En los originales de distribución, la tercera línea de cada archivo de `docs/help/index/` identifica la versión que se comprueba al validar los paquetes de distribución.

Al pasar de la edición 1.0.0 a la 1.1.0 cambian las direcciones de los siete índices de la Wiki. Se deben actualizar los marcadores externos a esos índices. Las direcciones de los artículos y de las guías se conservan. Para reproducir la edición 1.0.0 se usan sus originales y su versión. El generador recupera los rótulos, las direcciones y las cabeceras de esa edición.

Los originales de cada libro conservan identificadores internos en sus encabezados. Una referencia de la forma `#chapter-4` apunta al cuarto tema del libro y `../setup/es.md#chapter-1` al inicio de la puesta en marcha en español. El generador resuelve las referencias en cada idioma y comprueba los enlaces, la firma y la versión indicadas en las instrucciones de descarga. La disponibilidad de los archivos y la validez de la firma se comprueban aparte contra la publicación de GitHub Releases. Las pruebas se ejecutan sin consultar la red.

Desde la edición 1.2.0, la instalación de Linux presenta primero las dos líneas que descargan y ejecutan `install.sh` desde GitHub Releases. El enlace se mantiene en los siete idiomas y el script instala la última versión que ofrece paquetes de Linux. El apartado de instalación manual permite elegir el paquete de la edición documentada. En la Wiki, el rótulo `linuxManual` de cada idioma identifica el inicio del desplegable. El siguiente subtítulo lo cierra antes de las comprobaciones comunes. Los PDF y los originales conservan el apartado completo. La importación protege ambos bloques y los límites del desplegable. La edición 1.1.0 conserva su único bloque manual y la 1.0.0, el archivo comprimido.

## Comparar una revisión

El flujo de sincronización identifica dos revisiones completas de la Wiki. `WIKI_BASE` apunta al directorio de la última revisión incorporada o a su manifiesto de confianza. `WIKI_HEAD` apunta a un directorio diferente con la revisión entrante. `WIKI_SHA` es el identificador completo de esa revisión. El flujo debe comprobar la correspondencia del directorio con el identificador y conservar los árboles inmóviles durante la lectura. El identificador se registra como referencia, sin consultar Git. Nunca se obtiene la base de la propia propuesta.

```bash
python3 -B tools/wiki/manuals.py review --version "$VERSION" --source docs/help \
  --base "${WIKI_BASE:?}" --wiki "${WIKI_HEAD:?}" --revision "${WIKI_SHA:?}" \
  --kind procedure --out "$WORK/review"
```

Se comparan todos los archivos con la última edición aceptada. Se utiliza la copia aprobada para recuperar las rutas locales, el formato y los identificadores de los recursos. Se genera una copia candidata y se vuelve a exportar en memoria. Cada página y cada imagen debe coincidir con la revisión entrante. Una discrepancia de la base, una ruta imprevista, una baja o un cambio protegido bloquean todo el lote.

| Resultado | Tratamiento |
| --- | --- |
| Código 0 y `unchanged` | La revisión ya está incorporada. No se abre otra solicitud. |
| Código 0 y `pending-review` | Se presenta la diferencia de `docs/help/` y se adjunta el informe a la revisión. |
| Código 2 o cualquier otro error | Se detiene la sincronización. Se revisa el conflicto sin reemplazar los originales. |

La carpeta de revisión incluye `report.json`, `changes.diff`, `docs/help/` y el nuevo `manifest.json`. Las rutas de `report.json.files` son relativas a `docs/help/`. Para la solicitud de incorporación se toman solo esas rutas de la copia candidata. Los informes y las diferencias se tratan como datos. Se evita interpretarlos como instrucciones de shell o del ejecutor de Actions. Si cambia la base durante la revisión, se repite la comparación antes de integrar.

El modo predeterminado `procedure` señala para cada tarea las otras seis traducciones, los artículos relacionados y los recursos de escritorio y móvil. Se comprueban los requisitos, el orden de los pasos, el resultado y la solución de problemas en las versiones afectadas. Una corrección exclusivamente lingüística puede usar `--kind language` tras revisarla. Se limita a un idioma y se bloquean los cambios de cifras. La equivalencia técnica de la redacción y la ausencia de información sensible requieren revisión humana en ambos casos.

Tras la integración se contrasta la edición aprobada con la propuesta y se conserva la correspondencia entre la revisión de la Wiki, la del código y el manifiesto. Así se puede detectar una revisión repetida y comprobar las bajas aunque no se haya recibido un aviso de edición.

## Generar los PDF a petición

Para obtener los manuales imprimibles se usan los originales de la revisión elegida. Desde la raíz del repositorio se prepara una carpeta nueva. La instalación de las dependencias en un entorno temporal necesita conexión. La impresión usa Chromium sin red, sin JavaScript de página y con las imágenes locales. En un ejecutor Linux de Actions se instalan también las dependencias del navegador.

```bash
set -eu
VERSION="$(cat VERSION)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/manuals.XXXXXXXX")"
python3 -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install -r tools/wiki/requirements.txt
"$WORK/venv/bin/python" -m playwright install --with-deps chromium
"$WORK/venv/bin/python" -B tools/wiki/manuals.py pdf --version "$VERSION" --source docs/help --out "$WORK/pdf"
printf '%s\n' "$WORK/pdf"
```

Con un Chromium de confianza ya instalado se puede indicar la ruta del ejecutable mediante `--chromium`. Se generan 21 PDF, uno por idioma y libro, y un manifiesto con la edición de origen, los tamaños, las huellas, las páginas y los recuentos de ilustraciones. Los PDF incluyen índice, referencias entre capítulos y los pies de las imágenes. Para comparar ediciones se utiliza la huella de los originales. La fecha de impresión, las fuentes y la versión de Chromium pueden variar entre ejecuciones.
