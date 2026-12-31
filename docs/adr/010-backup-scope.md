# ADR-010. Copias independientes del Gateway y del Servidor

30 de noviembre de 2026 · Aceptada

## Contexto

Al recuperar todo el despliegue a una fecha anterior se puede perder trabajo válido del equipo que sigue funcionando. La copia también puede contener datos de recuperación reservados.

## Alternativas y criterio

Se puede recuperar el despliegue como conjunto o mantener copias por componente. Para averías de un solo anfitrión interesa conservar el estado actual del otro.

## Decisión

Se preparan copias independientes con manifiesto y comprobación de integridad. Se mantiene la coherencia de SQLite al capturar el Gateway y se preparan los datos de PostgreSQL y Keycloak para recuperar el Servidor. Una restricción posterior exige cifrar los datos de recuperación reservados antes de firmar la copia.

## Consecuencias

Se debe conservar la huella de recuperación del Servidor por separado y comprobar la identidad de cada extremo al volver a vincularlos. El tipo de copia determina qué material queda disponible.

[Referencia técnica](../../gateway/pi-web/tests/test_setup_backup_restore.py) · [Índice de decisiones](README.md)
