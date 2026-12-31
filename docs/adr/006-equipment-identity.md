# ADR-006. Separación de dirección e identidad física

La decisión está documentada desde el 14 de octubre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Dos dispositivos pueden compartir la configuración y aparecer con el mismo número. Impedir una alta duplicada en pantalla no cubre un equipo que se conecte más tarde.

## Alternativas y criterio

Usar el número como única clave simplifica el direccionamiento. Conservar además la identidad del equipo distingue una colisión de una sustitución prevista.

## Decisión

Se conserva la dirección para enrutar y se contrasta la identidad física con la asignación del despliegue. Los datos dudosos se aíslan hasta resolver el conflicto. La sustitución se trata como una operación autorizada.

## Consecuencias

La revisión de un conflicto debe preservar el histórico. Se necesita conservar las asignaciones al recuperar el Gateway y el Servidor.

## Vigencia

Vigente. La sustitución incorpora permisos específicos y se distingue del registro ordinario.

[Referencia técnica](../../shared/protocol/identity-safety.md) · [Índice de decisiones](README.md)
