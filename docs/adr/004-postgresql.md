# ADR-004. Almacenamiento central por punto de medida

La decisión está documentada desde el 12 de julio de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Los dispositivos producen conjuntos de medidas distintos y su configuración puede cambiar sin que se deba reinterpretar el pasado.

## Alternativas y criterio

Se estudiaron PostgreSQL, Azure SQL y MySQL o MariaDB. Un esquema con una columna por cada nueva medida obligaría a modificar la estructura al ampliar el catálogo.

## Decisión

Se utiliza PostgreSQL con un catálogo de canales y mediciones relacionadas. El consumidor procesa los mensajes y el Servidor conserva el histórico. La base de datos se despliega junto al servicio que la utiliza.

## Consecuencias

Hay que mantener la correspondencia con el catálogo de captura y aplicar migraciones del esquema. La consulta de varios puntos reconstruye la serie según el intervalo y el canal.

## Vigencia

Vigente. Las tablas iniciales evolucionaron. El esquema y las migraciones determinan los nombres y restricciones actuales.

[Referencia técnica](../../shared/protocol/db-schema.md) · [Índice de decisiones](README.md)
