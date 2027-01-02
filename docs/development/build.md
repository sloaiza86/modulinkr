# Compilar ModuLinkr desde una revisión del código

El [flujo de integración](../../.github/workflows/ci.yml) indica qué componentes se deben compilar y comprobar según los archivos modificados. Para probar una revisión completa se puede ejecutar **CI** desde **Actions** en una copia de confianza del proyecto. Las opciones de Docker y Raspberry Pi añaden las comprobaciones de esas plataformas. El resultado utiliza claves desechables.

Para instalar un equipo en servicio se sigue la [guía de instalación](../help/installation/es.md) con los paquetes de la versión publicada. Una compilación local sirve para desarrollar o validar un cambio. No se debe incorporar su clave de ensayo a un equipo en uso.

## Elegir qué comprobar

| Necesidad | Procedimiento |
|---|---|
| Modificar el visor o comprobar la ayuda integrada | [Compilar el visor](#compilar-el-visor) |
| Generar el firmware del nodo y la radio, el visor y los paquetes del Servidor y del Gateway | [Preparar una revisión completa](#preparar-una-revisión-completa) |
| Preparar la instalación de Linux o construir una imagen de Docker | [Preparar el instalador](#preparar-el-instalador) |
| Comprobar el portal, la referencia o los manuales | [Portal](#comprobar-el-portal), [referencia de código](../api/README.md) y [manuales](../../tools/wiki/README.md) |

## Compilar el visor

Se necesita Bash, curl, Node.js 24 y npm. La [configuración del visor](../../gateway/web/frontend/package.json) identifica la versión de npm utilizada. Desde la raíz de la copia de trabajo se descargan y comprueban los dos recursos externos antes de ejecutar las pruebas.

```bash
set -euo pipefail
bash gateway/web/get_vendor.sh
npm --prefix gateway/web/frontend ci
npm --prefix gateway/web/frontend test
npm --prefix gateway/web/frontend run build
```

La salida queda en `gateway/web/frontend/dist/`. Si falla la huella de un recurso, se detiene la preparación y se revisa el origen. Para una revisión completa se puede ir directamente al apartado siguiente. La compilación incluye este paso.

## Comprobar el portal

Se necesita Node.js 24. Desde la raíz de la revisión se genera el sitio y se comprueban los enlaces, la navegación y el índice de búsqueda de cada idioma.

```bash
npm --prefix portal ci --ignore-scripts --no-audit --no-fund
npm --prefix portal run build
npm --prefix portal test
```

Para comprobar también los destinos de la [referencia de código](../api/README.md), se genera con la opción `--portal` en la misma sesión de terminal. El directorio de salida de la referencia debe estar fuera del repositorio. Cuando termina la compilación, se reúne el resultado con el portal recién generado.

```bash
cp -R "$docs_work/reference" portal/dist/reference
npm --prefix portal run check:assembled
```

El [flujo de documentación](../../.github/workflows/documentation.yml) comprueba el conjunto y ensaya la publicación sin enviar archivos. El resultado que se conserva en GitHub Actions corresponde al commit comprobado. Los [manuales en PDF](../../tools/wiki/README.md#generar-los-pdf-a-petición) se generan por separado a petición del lector.

### Publicar la edición de una versión

La [publicación de la versión](../../.github/workflows/release.yml) usa la misma revisión para los instaladores y el portal. Si el sitio no supera las comprobaciones, se detiene la publicación. El [despliegue de la documentación](../../.github/workflows/publish-docs.yml) solo comienza después de publicar la versión estable en GitHub. Se comprueba que la etiqueta aprobada sigue siendo la última publicada y apunta al commit que generó los archivos.

El entorno protegido `documentation-publication` necesita la variable `CLOUDFLARE_ACCOUNT_ID` y el secreto `CLOUDFLARE_API_TOKEN` con los permisos de publicación del Worker y de su ruta. La variable de aprobación `MODULINKR_APPROVED_RELEASE` debe estar disponible en ese entorno. Las comprobaciones de una solicitud de incorporación no necesitan esas credenciales.

La [ruta del portal](../../.github/portal/cloudflare.config.ts) es `modulinkr.com/docs/*`. Los archivos se sirven desde el subdirectorio `docs` del paquete. La cabecera común se obtiene de la web principal en `/docs-shell/`. Se comprueba que esté disponible antes de activar los enlaces al portal en la web. El despliegue de la documentación deja intactos los instaladores y la ayuda de los equipos en servicio.

Si falla el despliegue después de publicar la versión, se corrige la causa y se reintenta solo el trabajo fallido mientras se conserve el paquete de esa ejecución. Si se necesita recuperar la edición anterior, se selecciona la versión previa del Worker de documentación y se comprueba la navegación desde la web principal.

## Preparar una revisión completa

Se utiliza una máquina Linux de desarrollo sin credenciales de publicación. La referencia de integración utiliza Ubuntu 24.04, Git, Bash, tar, dpkg-deb, curl, OpenSSL 3, Python 3.12 con venv, Node.js 24, npm y las herramientas de compilación de C y C++. Se necesita conexión para obtener las dependencias, los paquetes de PlatformIO y los recursos web. No se necesita conectar las placas.

Se ejecutan los bloques siguientes en orden, en una misma sesión desechable de Bash, desde la raíz de una copia de Git. Se toma únicamente el contenido de `HEAD`. Los cambios que aún no estén registrados se quedan fuera. Se cambia `HOME` solo en esa sesión. El directorio temporal contiene dos copias de la revisión, las claves de prueba y sus resultados. Se mantiene fuera del repositorio.

```bash
set -euo pipefail
umask 022
revision="$(git rev-parse --verify HEAD)"
work="$(mktemp -d)"
mkdir "$work/source" "$work/stage" "$work/material" "$work/home"
git archive "$revision" | tar -xf - -C "$work/source"
git archive "$revision" | tar -xf - -C "$work/stage"
export HOME="$work/home"
export PLATFORMIO_CORE_DIR="$HOME/.platformio"
export MODULINKR_NODE_SOURCE_REVISION="$revision"
export VITE_MODULINKR_SOURCE_REVISION="$revision"
export MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY="$work/material/firmware-release.pem"
python3.12 -m venv "$work/venv"
source "$work/venv/bin/activate"
cd "$work/source"
python -m pip install -r server/api/requirements.txt 'pyserial==3.5' 'esptool==5.6.0'
printf '%s\n' "$work" "$revision"
```

La aplicación del nodo incluye únicamente la clave pública de firma de firmware. Una segunda clave sirve para comprobar el material de instalación del Servidor. Se configura antes de empaquetar el Servidor para que el Gateway y el Servidor utilicen la misma raíz de confianza en la prueba. Las claves privadas se conservan fuera de ambos árboles.

```bash
(
  umask 077
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:prime256v1 -out "$work/node.pem"
  openssl genpkey -algorithm ED25519 -out "$work/catalog.pem"
)
openssl pkey -in "$work/node.pem" -pubout -out "$MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY"
openssl pkey -in "$work/catalog.pem" -pubout -out "$work/material/test-catalog.pub"
install -m 0644 "$work/material/test-catalog.pub" gateway/service/update-catalog.pub
bash tools/build_update_candidates.sh release "$work/material" nodes radio gateway server
bash tools/sign_node_update.sh "$work/material/atom-build" "$work/material" "$work/node.pem" "$revision"
python -IB tools/build_install_bundle.py build "$work/material/server-install.tar.gz" --version "$(cat VERSION)"
python -IB tools/build_install_bundle.py sign "$work/material/server-install.tar.gz" "$work/catalog.pem" "$work/material/server-install.sig"
python -IB tools/build_install_bundle.py verify "$work/material" "$work/material/test-catalog.pub"
printf '%s\n' "$revision" > "$work/material/source-commit.txt"
```

El [constructor](../../tools/build_update_candidates.sh) prepara PlatformIO en la cuenta temporal y utiliza los perfiles `atom-lite` y `lora_radio_v3`. La opción `release` conserva los archivos que necesita la firma local del nodo. El script no publica el resultado. La revisión de origen y las firmas permiten detectar mezclas entre compilaciones.

## Preparar el instalador

La segunda copia debe seguir limpia. El [preparador](../../tools/prepare_installer.py) comprueba la revisión, la firma del paquete del Servidor, la correspondencia del firmware con las fuentes y el contenido del visor. Si se interrumpe, se repite la preparación en otra copia limpia de la misma revisión.

```bash
cd "$work/stage"
install -m 0644 "$work/material/test-catalog.pub" gateway/service/update-catalog.pub
python -IB tools/prepare_installer.py "$work/material" --revision "$revision"
python -IB tools/radio_package.py verify
bash gateway/web/get_vendor.sh --runtime-only
python -IB tools/build_gateway_install.py "$work/packages" \
  --version "$(cat VERSION)" --nodes "$work/material/nodes.tar.gz" \
  --revision "$revision" --server-material "$work/material"
for arch in amd64 arm64; do
  file="$work/packages/modulinkr-gateway_$(cat VERSION)_$arch.deb"
  test "$(dpkg-deb -f "$file" Architecture)" = "$arch"
  dpkg-deb -x "$file" "$work/$arch"
  cmp VERSION "$work/$arch/usr/lib/modulinkr-gateway/VERSION"
done
```

Los paquetes `.deb` para amd64 y arm64 incluyen el firmware y el material firmado de instalación del Servidor. El archivo `gateway.tar.gz` de la carpeta de material se destina a la actualización de una instalación existente. El [flujo de instaladores](../../.github/workflows/installers.yml) utiliza los mismos archivos verificados para cada plataforma.

### Docker Compose

En un anfitrión de desarrollo con Docker y Compose, se puede construir el Gateway desde la copia preparada. El ejemplo utiliza un origen de prueba local y solo construye la imagen. Se necesita acceso al motor de Docker de ese entorno. Se usa una etiqueta de prueba para conservar la imagen de una instalación anterior.

```bash
cd "$work/stage"
export MODULINKR_SOURCE_REVISION="$revision"
export MODULINKR_SETUP_ORIGIN=https://127.0.0.1:8443
export MODULINKR_GATEWAY_IMAGE="modulinkr/gateway:test-$revision"
docker compose -f deploy/gateway/compose.yml build gateway
docker image inspect --format '{{.Os}} {{.Architecture}} {{.Id}}' "$MODULINKR_GATEWAY_IMAGE"
```

La opción `up --build` de Compose construye e inicia los servicios. Solo corresponde a las fuentes completas preparadas y a un anfitrión de ensayo configurado para ello. El [instalador del Gateway](../../deploy/gateway/bootstrap.sh) arranca las imágenes incluidas en el paquete verificado con `--no-build --pull never`. En **Actions**, al ejecutar **CI**, se puede solicitar la comprobación de las imágenes de ambas arquitecturas. Se ejecuta también al revisar un cambio del instalador de Compose. La prueba usa una firma temporal, una descarga HTTPS local y un dispositivo USB simulado. Se comprueban el asistente, el servicio de actualizaciones y la instalación del Servidor. Estas operaciones modifican el anfitrión y se reservan a los ejecutores Linux desechables.

### Raspberry Pi

La construcción de la imagen se ejecuta en Linux ARM64 con acceso a dispositivos de bucle. En **Actions**, al ejecutar **CI**, se selecciona la opción de preparar la imagen de Raspberry Pi. El [constructor](../../deploy/raspberry-pi/build-image.sh) comprueba la imagen base y las particiones, instala la versión y prepara el primer arranque. El flujo genera la imagen comprimida y el índice de Imager. La comprobación de la red, la radio y el primer arranque requiere el equipo correspondiente.

## Conservar el resultado

Se anotan la revisión, la versión, la plataforma y el resultado de las comprobaciones. Se descartan las claves y los archivos temporales al retirar el entorno de ensayo. No se incorporan al repositorio las claves de prueba, las dependencias descargadas, las imágenes ni las compilaciones. El paso a una [versión publicada](versioning.md) requiere una revisión y una firma independientes.
