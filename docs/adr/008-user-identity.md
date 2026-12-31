# ADR-008. Cuentas individuales y autorización por operación

31 de octubre de 2026 · Aceptada

## Contexto

Una cuenta compartida impedía atribuir una intervención a una persona, revocarle el acceso por separado y exigir un segundo factor según su perfil.

## Alternativas y criterio

Se evaluaron la cuenta local del visor, FastAPI Users, SuperTokens y Keycloak. Se necesitaban identidades individuales, recuperación de credenciales, segundo factor y administración centralizada.

## Decisión

Las cuentas individuales de Keycloak sustituyen a la cuenta común del visor. ModuLinkr aplica el catálogo de permisos de cada operación y la política de sesión. Los certificados de los equipos siguen un ciclo separado.

## Consecuencias

Se exige mantener una vía de recuperación administrativa y validar los permisos en cada servicio. La cuenta de una persona puede retirarse sin borrar las mediciones de campo.

Las aplicaciones externas se autorizan según la integración.

[Referencia técnica](../../server/api/user_policy.py) · [Índice de decisiones](README.md)
