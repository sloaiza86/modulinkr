# ADR-013. Acceso de Lirki mediante la API configurada

La decisión está documentada desde el 30 de diciembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

La vinculación de una suscripción personal dependía de una dirección de retorno que podía no ser accesible desde el navegador utilizado para entrar en el Gateway.

## Alternativas y criterio

Se compararon la vinculación personal y el acceso por la API configurada para la instalación. El segundo evita registrar un retorno del navegador para cada origen de acceso.

## Decisión

Se retiran el inicio de sesión del proveedor y su selector de método. Se utiliza la API configurada en el Gateway. Se conservan el contexto por cuenta, los permisos de cada operación y la confirmación cuando corresponde.

## Consecuencias

El uso del proveedor puede tener coste e implica el envío de contenido. Se informa antes de transferir archivos. La lectura local de los manuales permanece disponible sin configurar la API.

## Vigencia

Sustituye la vinculación de la suscripción personal. No se ofrece ese flujo como alternativa.

[Referencia técnica](../../gateway/pi-web/ai_settings.py) · [Índice de decisiones](README.md)
