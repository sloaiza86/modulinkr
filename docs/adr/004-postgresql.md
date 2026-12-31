# ADR-004. Almacenamiento central por punto de medida

12 de julio de 2026 · Aceptada

## Contexto

Cada dispositivo produce un conjunto distinto de medidas. Un cambio de configuración debe conservar el significado de las mediciones anteriores.

## Alternativas y criterio

Se estudiaron PostgreSQL, Azure SQL y MySQL o MariaDB. Un esquema con una columna por cada nueva medida obligaría a modificar la estructura al ampliar el catálogo.

## Decisión

Se utiliza PostgreSQL con un catálogo de canales y mediciones relacionadas. El consumidor procesa los mensajes y el Servidor conserva el histórico. La base de datos se despliega junto al servicio que la utiliza.

## Consecuencias

Hay que mantener la correspondencia con el catálogo de captura y aplicar migraciones del esquema. La consulta de varios puntos reconstruye la serie según el intervalo y el canal.

El esquema y las migraciones vigentes determinan los nombres y las restricciones de las tablas.

[Referencia técnica](../../shared/protocol/db-schema.md) · [Índice de decisiones](README.md)
