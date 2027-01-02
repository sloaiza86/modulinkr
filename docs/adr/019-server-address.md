# ADR-019. Dirección común de los servicios del Servidor

2 de enero de 2027 · Aceptada

## Contexto

El navegador abre el visor en el Gateway. Los clientes de MQTT, el túnel SSH a PostgreSQL y el servicio MCP se conectan al Servidor. Aunque ambos equipos compartan una máquina, pueden tener nombres y certificados distintos. Si cada integración toma el nombre de un archivo diferente, una migración puede dejar el inicio de sesión o el envío de datos en la dirección anterior.

## Alternativas y criterio

Usar el dominio observado en el navegador confundiría el acceso al visor con el destino de los servicios. Editar las direcciones una por una permitiría que se guardara solo una parte del cambio. También se necesita comprobar que el nuevo destino pertenece a la misma instalación antes de enviarle credenciales.

## Decisión

Se conserva la [dirección confirmada del visor](017-identity-registration.md) por separado. El Servidor proporciona la dirección común de sus servicios públicos. Cada servicio conserva su puerto y su ruta. El tráfico entre procesos del mismo equipo sigue usando los destinos internos.

El Gateway inicia el cambio a través de la conexión que ya tiene con el Servidor. Obtiene el certificado previsto y comprueba el nuevo nombre, el certificado y la identidad de la instalación antes de aplicar el cambio. Ambos equipos identifican la operación por la misma solicitud. El Servidor conserva la configuración anterior hasta que el Gateway confirma el resultado.

## Consecuencias

Si se pierde una respuesta, el Gateway consulta la operación en curso. Si falla la transición, se recupera la configuración anterior. Cambiar el nombre del Servidor puede exigir un nuevo inicio de sesión cuando cambia el emisor de identidad.

Los clientes externos y los nodos con conexión celular pueden conservar el destino anterior. El visor identifica los que pueden requerir cambios e indica si la información es incompleta. No se modifican los registros DNS ni se reprograman los nodos.

[Referencia HTTP](../api/http.rst) · [Índice de decisiones](README.md)
