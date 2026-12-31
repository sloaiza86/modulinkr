# ADR-006. Separación de dirección e identidad física

14 de octubre de 2026 · Aceptada

## Contexto

Dos dispositivos pueden compartir la configuración y aparecer con el mismo número. Impedir un alta duplicada en pantalla no resuelve el conflicto si el otro equipo se conecta más tarde.

## Alternativas y criterio

Usar el número como única clave simplifica el direccionamiento. Conservar además la identidad del equipo distingue una colisión de una sustitución prevista.

## Decisión

Se conserva la dirección para enrutar y se contrasta la identidad física con la asignación del despliegue. Los datos dudosos se aíslan hasta resolver el conflicto. La sustitución se distingue del registro ordinario y requiere permisos específicos.

## Consecuencias

Al resolver un conflicto se debe preservar el histórico. Al recuperar el Gateway y el Servidor se deben conservar las asignaciones.

[Referencia técnica](../../shared/protocol/identity-safety.md) · [Índice de decisiones](README.md)
