# Validación del acceso integrado

Se comprueba el adaptador de Keycloak en un entorno temporal, sin iniciar los servicios de la instalación. La versión de referencia se indica en [release.json](../release.json). Se instala un JDK 21 y se prepara un entorno Python aislado con las dependencias de [requirements.txt](requirements.txt).

Desde la raíz del código se indican en el entorno las rutas locales del JDK y de la distribución de Keycloak. La carpeta de compilación debe ser nueva. La prueba nativa que utiliza estos recursos se ejecuta en Bash de la forma siguiente.

```bash
set -eu
: "${JAVA_HOME:?Se necesita la ruta del JDK}" "${KEYCLOAK_HOME:?Se necesita la ruta de Keycloak}"
work="$(mktemp -d)"
python3 -m venv "$work/venv"
"$work/venv/bin/python" -m pip install -r server/keycloak/embedded_validation/requirements.txt
"$work/venv/bin/python" -B server/keycloak/embedded_validation/run_validation.py \
    --java-home "$JAVA_HOME" --keycloak-home "$KEYCLOAK_HOME" --build-output "$work/build"
```

Se comprueba la asignación del sujeto y de los roles, la renovación de sesión y el rechazo de la renovación tras cerrar la sesión o desactivar la cuenta. Las pruebas del adaptador figuran en [test_adapter.py](tests/test_adapter.py).
