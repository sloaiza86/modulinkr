# ADR-007. Consultas del Gateway a través del Servidor

La decisión está documentada desde el 31 de octubre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

El acceso SQL remoto desde el Gateway obligaba a exponer el motor y a distribuir permisos sobre el esquema de datos.

## Alternativas y criterio

Se valoraron la conexión directa, el aislamiento por VPN y una API HTTPS con autenticación mutua. La API permite restringir operaciones sin requerir una red privada adicional.

## Decisión

El Gateway se autentica con certificado de cliente ante la API HTTPS. El Servidor realiza localmente las consultas a PostgreSQL. Se mantiene separado el acceso de consulta de otras aplicaciones mediante túnel y vistas de solo lectura.

## Consecuencias

El Servidor controla el alcance de las consultas y la vigencia de las identidades. Una caída de la API debe hacerse visible al solicitar el histórico remoto.

## Vigencia

Sustituye el acceso SQL directo del Gateway. El túnel opcional de consulta externa no habilita la administración de la base.

[Referencia técnica](../../server/api/tests/test_query_access.py) · [Índice de decisiones](README.md)
