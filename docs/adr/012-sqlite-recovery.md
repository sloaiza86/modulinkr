# ADR-012. Recuperación de transacciones locales

27 de diciembre de 2026 · Aceptada

## Contexto

Tras un fallo de escritura se puede conservar una conexión con trabajo pendiente o un resultado incierto. Repetir una confirmación indiscriminadamente puede duplicar el efecto.

## Alternativas y criterio

Reabrir siempre la conexión descarta el contexto de la operación. Reutilizarla sin comprobar su estado puede confirmar cambios ajenos. El criterio es identificar quién abrió la transacción y si se pudo aislar el fallo.

## Decisión

Se distingue el trabajo propio del que pertenece a la transacción de quien llama. Tras un fallo se recupera el estado local. Si no se puede aislar el trabajo pendiente, se impide reutilizar la conexión. Si se desconoce el resultado de una confirmación, se comprueba antes de repetirla.

## Consecuencias

Se necesitan pruebas de fallo y de la operación siguiente. La recuperación de la conexión es independiente de la verificación del resultado de la operación interrumpida.

La recuperación también cubre los fallos de la propia reversión.

[Referencia técnica](../../gateway/pi-service/tests/test_storage_recovery.py) · [Índice de decisiones](README.md)
