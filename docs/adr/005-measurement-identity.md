# ADR-005. Identificación de una misma captura por varias rutas

La decisión está documentada desde el 16 de julio de 2026, con contraste del 21 de diciembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Un reintento o un cambio de LoRa a NB-IoT puede entregar más de una vez la misma captura. Dos capturas distintas también pueden tener el mismo valor.

## Alternativas y criterio

Separar los registros por vía de entrega genera duplicados. Descartarlos por valor puede destruir mediciones reales. Se necesita una identidad estable al cambiar de transporte.

## Decisión

Dentro del despliegue se conserva la combinación de origen, identidad física, arranque, instante y secuencia. Se compara el contenido de las entregas coincidentes y se confirma el almacenamiento después de la transacción.

## Consecuencias

Se reconoce de nuevo una copia idéntica. Si difiere el contenido se conserva la primera muestra válida y se registra el conflicto. La vía de llegada se conserva como información de la entrega.

## Vigencia

La identidad física amplía la clave inicial. Se aplica el criterio actual del contrato de lotes.

[Referencia técnica](../../shared/protocol/batch-format.md) · [Índice de decisiones](README.md)
