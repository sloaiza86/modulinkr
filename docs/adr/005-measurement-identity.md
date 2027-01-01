# ADR-005. Identificación de una misma captura por varias rutas

16 de julio de 2026 · Aceptada

## Contexto

Un reintento o un cambio de LoRa a NB-IoT puede entregar más de una vez la misma captura. Dos capturas distintas también pueden tener el mismo valor.

## Alternativas y criterio

Separar los registros por vía de entrega genera duplicados. Descartarlos por valor puede destruir mediciones reales. Se necesita una identidad estable al cambiar de transporte.

## Decisión

Dentro del despliegue se conserva la combinación de origen, identidad física, arranque, instante y secuencia. Se compara el contenido de las entregas coincidentes y se confirma el almacenamiento después de la transacción.

## Consecuencias

Una copia idéntica se reconoce sin duplicar la medición. Si difiere el contenido, se conserva la primera muestra válida y se registra el conflicto. Se guarda la vía de la primera entrega almacenada.

La clave inicial se amplió con la identidad física del equipo, como recoge el contrato de lotes.

[Referencia técnica](../../shared/protocol/batch-format.md) · [Índice de decisiones](README.md)
