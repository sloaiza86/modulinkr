# ADR-010. Copias independientes del Gateway y del Servidor

La decisión está documentada desde el 30 de noviembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Recuperar un equipo a una fecha anterior puede descartar trabajo válido del que sigue funcionando. Una captura también puede contener material de recuperación reservado.

## Alternativas y criterio

Se puede recuperar el despliegue como conjunto o mantener copias por componente. Para averías de un solo anfitrión interesa conservar el estado actual del otro.

## Decisión

Se preparan copias independientes con manifiesto y comprobación de integridad. Se mantiene la coherencia de SQLite al capturar el Gateway y se preparan los datos de PostgreSQL y Keycloak para recuperar el Servidor. El contenido reservado se condiciona al cifrado antes de firmar.

## Consecuencias

Se debe conservar la huella de recuperación del Servidor por separado y comprobar la identidad de cada extremo al volver a vincularlos. El tipo de copia determina qué material queda disponible.

## Vigencia

Vigente con la restricción posterior para los datos de recuperación que exigen cifrado.

[Referencia técnica](../../gateway/pi-web/tests/test_setup_backup_restore.py) · [Índice de decisiones](README.md)
