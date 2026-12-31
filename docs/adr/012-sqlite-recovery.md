# ADR-012. Recuperación de transacciones locales

La decisión está documentada desde el 27 de diciembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Tras un fallo de escritura se puede conservar una conexión con trabajo pendiente o un resultado incierto. Repetir una confirmación indiscriminadamente puede duplicar el efecto.

## Alternativas y criterio

Reabrir siempre la conexión descarta el contexto de la operación. Reutilizarla sin comprobar su estado puede confirmar cambios ajenos. El criterio es identificar quién abrió la transacción y si se pudo aislar el fallo.

## Decisión

Se distingue el trabajo propio de la transacción del llamador. Se recupera el estado local tras un fallo y se impide volver a utilizar una conexión si no se puede aislar su trabajo. Un resultado de confirmación incierto no se reintenta a ciegas.

## Consecuencias

Se necesitan pruebas de fallo y de la operación siguiente. La recuperación de la conexión es independiente de la verificación del resultado de la operación interrumpida.

## Vigencia

Vigente. Amplía la recuperación inicial al fallo de la propia reversión.

[Referencia técnica](../../gateway/pi-service/tests/test_storage_recovery.py) · [Índice de decisiones](README.md)
