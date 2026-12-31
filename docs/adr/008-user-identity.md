# ADR-008. Cuentas individuales y autorización por operación

La decisión está documentada desde el 31 de octubre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Una cuenta compartida impedía atribuir una intervención a una persona, revocarle el acceso por separado y exigir un segundo factor según su perfil.

## Alternativas y criterio

Se evaluaron la cuenta local del visor, FastAPI Users, SuperTokens y Keycloak. Se necesitaban identidades individuales, recuperación de credenciales, segundo factor y administración centralizada.

## Decisión

Se utiliza Keycloak para la identidad de las personas. ModuLinkr aplica el catálogo de permisos de cada operación y la política de sesión. Los certificados de los equipos siguen un ciclo separado.

## Consecuencias

Se exige mantener una vía de recuperación administrativa y validar los permisos en cada servicio. La cuenta de una persona puede retirarse sin borrar las mediciones de campo.

## Vigencia

Sustituye la cuenta común del visor. Las aplicaciones externas se autorizan según la integración.

[Referencia técnica](../../server/api/user_policy.py) · [Índice de decisiones](README.md)
