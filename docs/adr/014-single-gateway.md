# ADR-014. Un solo Gateway por despliegue

La decisión se documentó el 1 de noviembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Se planteó repartir la carga de una red de campo entre dos Gateways que operasen en frecuencias distintas. El Gateway tiene la dirección 255 en la red y su identificador físico determina el ámbito de los datos en el Servidor.

## Alternativas y criterio

Compartir el despliegue exigiría decidir qué equipo confirma la recepción de cada muestra, cómo se reparten las órdenes y qué identificador comparten los temas MQTT, el catálogo y el histórico. El modelo con un solo Gateway mantiene una autoridad definida para esas operaciones.

## Decisión

Se conserva un Gateway y un Servidor dedicado por despliegue. El UID del Gateway identifica el despliegue en los mensajes y en la base de datos. Se excluyó la ampliación a varios Gateways en un mismo despliegue.

## Consecuencias

Para vincular un Servidor existente se utiliza el perfil de la misma instalación. La clave del cliente corresponde al Gateway para el que se emitió el certificado. La vinculación conserva la identidad del Servidor. Si se sustituye el equipo, se sigue el procedimiento de recuperación que corresponda.

## Vigencia

La decisión se aplica tanto a la instalación nativa como a la instalación en contenedores. El Servidor puede compartir el anfitrión con el Gateway sin que cambie el ámbito del despliegue.

[Identidad del despliegue](../../shared/protocol/identity-safety.md) · [Alta del Gateway](../../deploy/server/bootstrap.py) · [Comprobación de identidad](../../server/keycloak/management.py) · [Índice de decisiones](README.md)
