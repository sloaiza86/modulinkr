# ADR-002. Confirmación de custodia en el Gateway

La decisión está documentada desde el 6 de julio de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

La radio podía confirmar la recepción con el servicio del Gateway detenido. El nodo dejaba de reintentar aunque el dato aún no se hubiera guardado.

## Alternativas y criterio

Una confirmación emitida en la radio reduce el tiempo de respuesta. Esperar al Servidor depende de Internet incluso cuando el Gateway puede custodiar la muestra. Se necesita distinguir la recepción por radio del almacenamiento.

## Decisión

Para telemetría aceptada por el Gateway se encomienda al servicio del anfitrión la confirmación de custodia local. También se genera allí el anuncio de raíz. La Heltec se ocupa de la recepción y transmisión de bytes.

## Consecuencias

La pérdida de Internet permite conservar entregas pendientes localmente. La caída del servicio impide dar esa confirmación. El recibo del Servidor acredita una etapa posterior.

## Vigencia

Sustituye la confirmación autónoma de telemetría en la Heltec. Cada tipo de mensaje restante conserva sus reglas.

[Referencia técnica](../../shared/protocol/frame-format.md) · [Índice de decisiones](README.md)
