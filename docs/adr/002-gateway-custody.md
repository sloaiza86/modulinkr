# ADR-002. Confirmación de custodia en el Gateway

6 de julio de 2026 · Aceptada

## Contexto

La radio LoRa podía confirmar la recepción con el servicio del Gateway detenido. El nodo dejaba de reintentar aunque la muestra aún no se hubiera guardado.

## Alternativas y criterio

Confirmar en la radio LoRa acorta la espera, pero solo acredita la recepción. Esperar al Servidor exige conexión a Internet incluso cuando el Gateway puede guardar la muestra.

## Decisión

El servicio del Gateway confirma la custodia local de la telemetría aceptada y genera el anuncio de raíz. La radio LoRa se encarga de recibir y transmitir los bytes.

## Consecuencias

Sin conexión a Internet, el Gateway conserva las entregas pendientes. Si el servicio se detiene, se interrumpe la confirmación de custodia. El recibo del Servidor acredita una etapa posterior.

La radio LoRa deja de confirmar por sí sola la telemetría. Los demás tipos de mensaje conservan sus propias reglas.

[Referencia técnica](../../shared/protocol/frame-format.md) · [Índice de decisiones](README.md)
