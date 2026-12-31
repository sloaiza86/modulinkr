# ADR-009. Separación de compilación y publicación firmada

La decisión está documentada desde el 28 de noviembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Los paquetes se construyen para destinos distintos y el acceso al almacén de descargas no basta para decidir qué revisión puede instalar un equipo.

## Alternativas y criterio

Se separó la construcción automática de los candidatos de la autorización para distribuirlos. Se necesita poder descubrir una versión sin conceder al proceso que compila autoridad para publicarla.

## Decisión

Se identifica cada paquete mediante destino, versión, requisitos, tamaño y huella. La publicación autorizada firma el catálogo. El receptor comprueba la firma, secuencia y compatibilidad y verifica el material antes de aplicarlo. Se conservan las comprobaciones propias del firmware.

## Consecuencias

Las claves de firma se mantienen fuera del código y de las compilaciones de contribuciones. Un catálogo que no supera la validación no autoriza una instalación. Una compilación existente puede no haberse publicado.

## Vigencia

Vigente. El acceso público a los archivos cambia su transporte y conserva el modelo de verificación.

[Referencia técnica](../../shared/protocol/software-updates.md) · [Índice de decisiones](README.md)
