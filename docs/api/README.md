# Referencia técnica de ModuLinkr

La referencia reúne los contratos de Python, las cabeceras del firmware, los tipos del visor y las operaciones HTTP del Gateway y del Servidor. La entrada es [`index.rst`](index.rst). Los formatos que comparten varios equipos se mantienen en [`shared/protocol/`](../../shared/protocol/), en particular [las tramas](../../shared/protocol/frame-format.md), [las órdenes](../../shared/protocol/commands-format.md) y [la configuración de nodo](../../shared/protocol/node-config.md).

## Generación local y en integración continua

Se utiliza Python 3.12 con `venv`, Node.js 24 con npm 11 y Doxygen 1.19.0 en el `PATH`. Se ejecuta este bloque en Bash desde la raíz del repositorio en macOS o Linux. Las dependencias se instalan en una carpeta temporal privada. Para obtenerlas se necesita acceso a PyPI y al registro de npm.

```bash
set -eu
docs_work="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/modulinkr-docs.XXXXXXXX")"
python3.12 -m venv "$docs_work/venv"
"$docs_work/venv/bin/python" -m pip install -r docs/api/requirements.txt
mkdir "$docs_work/node"
cp docs/api/package.json docs/api/package-lock.json "$docs_work/node/"
npm ci --prefix "$docs_work/node" --ignore-scripts --no-audit --no-fund
"$docs_work/venv/bin/python" -IB tools/docs/build.py "$docs_work/html" \
  --node-modules "$docs_work/node/node_modules"
printf '%s\n' "$docs_work/html/index.html"
```

Se abre `html/index.html` y se conserva la carpeta `html` completa. Para recogerla desde otro paso de una Action se puede añadir al final del mismo bloque `printf 'reference=%s\n' "$docs_work/html" >> "$GITHUB_OUTPUT"`. El artefacto contiene los dos esquemas en `openapi/gateway.json` y `openapi/server.json`. El generador exige una salida vacía fuera del repositorio.

## Integración en el portal

Se añade `--portal` al comando de generación para preparar la referencia que se sirve en `/docs/reference/`. Si ya se ha generado la copia independiente, se puede reutilizar el entorno del bloque anterior con una salida distinta.

```bash
"$docs_work/venv/bin/python" -IB tools/docs/build.py "$docs_work/reference" \
  --node-modules "$docs_work/node/node_modules" --portal
```

Después de compilar el portal se copia la carpeta `reference` completa en `portal/dist/reference`. Se conserva la estructura de archivos y directorios para que funcionen la búsqueda, los enlaces anteriores y la descarga de los dos esquemas. La web sirve la hoja de estilos `/docs-shell/header.css`, el módulo `/docs-shell/header.js` y la imagen `/assets/contact-node.png`. La cabecera comparte las preferencias de idioma y tema con la web. El contenido de la referencia se mantiene en español.

Se ejecutan las pruebas del generador y se comprueba la copia desde la raíz del repositorio.

```bash
"$docs_work/venv/bin/python" -IB -m unittest discover -s tools/docs
"$docs_work/venv/bin/python" -IB tools/docs/portal.py portal/dist/reference
```

La comprobación recorre los enlaces locales y sus destinos, revisa la inclusión de la cabecera y contrasta los parámetros de ruta de ambos esquemas. Se comprueba por separado que la web sirva los recursos comunes y las entradas `http/`, `firmware/`, `python/` y `typescript/` bajo `/docs/reference/`.

## Mantenimiento

| Superficie | Fuente y criterio de inclusión |
| --- | --- |
| Python | [`python.rst`](python.rst) selecciona módulos, clases y funciones mediante Sphinx y autodoc. Se importan sin iniciar servicios. Se documentan los efectos y las excepciones junto a la firma. |
| C y C++ | [`Doxyfile`](Doxyfile) selecciona cabeceras del nodo, de la radio y de uso común. No se compilan imágenes ni se incluyen los fuentes completos en el HTML. |
| TypeScript | [`build.py`](../../tools/docs/build.py) incluye los módulos `*-api.ts` y los contratos indicados en `typescript`. Se utiliza la configuración del visor con tipos aislados. Al cambiar una importación externa se revisan las versiones del visor y el fichero de bloqueo de esta carpeta. |
| HTTP | [`openapi_schema.py`](../../tools/docs/openapi_schema.py) obtiene cada esquema de FastAPI en un proceso independiente, sin entrar en el ciclo de vida de la aplicación. La configuración y SQLite son temporales. [`http.rst`](http.rst) explica el alcance y la distinción de identificadores por método. |

Se comprueba que las rutas y los modelos añadidos aparezcan en la aplicación correspondiente. Cuando el cuerpo de una petición se valida manualmente, se explica la regla junto al recorrido que la utiliza. Antes de distribuir el artefacto se revisan los ejemplos, los nombres de equipos y los datos de acceso que puedan aparecer en comentarios o valores predeterminados.
