# ADR-007. Consultas del Gateway a través del Servidor

31 de octubre de 2026 · Aceptada

## Contexto

El acceso SQL remoto desde el Gateway obligaba a exponer el motor y a distribuir permisos sobre el esquema de datos.

## Alternativas y criterio

Se valoraron la conexión directa, el aislamiento por VPN y una API HTTPS con autenticación mutua. La API permite restringir operaciones sin requerir una red privada adicional.

## Decisión

El Gateway sustituye el acceso SQL directo por consultas a la API HTTPS con certificado de cliente. El Servidor consulta PostgreSQL localmente. Las demás aplicaciones disponen de una vía de consulta independiente mediante un túnel y vistas de solo lectura.

## Consecuencias

El Servidor controla el alcance de las consultas y la vigencia de las identidades. Una caída de la API debe hacerse visible al solicitar el histórico remoto.

El túnel opcional de consulta externa no permite administrar la base de datos.

[Referencia técnica](../../server/api/tests/test_query_access.py) · [Índice de decisiones](README.md)
