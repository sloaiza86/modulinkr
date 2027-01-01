# ADR-017. Registro de aplicaciones y cambios de dirección del visor

1 de enero de 2027 · Aceptada

## Contexto

Registrar una aplicación MCP y cambiar las direcciones de retorno del visor requieren modificar clientes en Keycloak. Las cuentas del visor tienen permisos limitados al despliegue. Una aplicación registrada necesita además una autorización para consultar los datos de cada punto.

## Alternativas y criterio

Exigir una operación manual en el Servidor impide completar la conexión desde el visor. Dar a la API permisos generales de administración de clientes ampliaría su acceso a aplicaciones ajenas al cambio solicitado.

## Decisión

Se utiliza un proceso local que recibe solicitudes por un socket Unix. Se comprueba la identidad de ambos extremos. La API valida la cuenta y sus permisos. El proceso comprueba el despliegue, el emisor y los datos de la operación antes de registrar una aplicación o cambiar el cliente del visor. Las credenciales de administración permanecen en el Servidor.

El alta de una aplicación MCP y la concesión sobre sus puntos son operaciones distintas. En el cambio de dirección, el navegador comprueba el destino por HTTPS sin enviar las credenciales de la sesión. Se mantienen los retornos anteriores hasta que el mismo administrador inicia sesión en el nuevo origen y confirma allí el cambio.

## Consecuencias

Se puede revocar una concesión sin eliminar las demás. Si falla la comprobación de la dirección, se conserva la dirección de acceso anterior. La activación de un dominio o un túnel se gestiona por separado. Para añadir el proceso a una instalación cuyo actualizador desconoce los archivos nuevos se renueva primero el actualizador del anfitrión.

[Acceso por aplicación y punto](011-external-access.md) · [Registro de aplicaciones](../../server/external-mcp.md#registro-en-keycloak) · [Referencia HTTP](../api/http.rst) · [Índice de decisiones](README.md)
