# ADR-009. Separación de compilación y publicación firmada

28 de noviembre de 2026 · Aceptada

## Contexto

Los paquetes se construyen para destinos distintos y el acceso al almacén de descargas no basta para decidir qué revisión puede instalar un equipo.

## Alternativas y criterio

La compilación y la publicación pueden depender del mismo proceso o autorizarse por separado. Se necesita consultar las versiones disponibles sin dar permiso para publicar al proceso que compila.

## Decisión

Se separan la compilación automática y la autorización para publicar. Cada paquete se identifica por destino, versión, requisitos, tamaño y huella. Al publicar se firma el catálogo. El receptor comprueba la firma, la secuencia, la compatibilidad y el contenido antes de instalar. Se mantienen las comprobaciones propias del firmware.

En el esquema 2 se sustituye el límite fijo del paquete del Gateway por la comprobación del espacio disponible en cada volumen. El tamaño comprimido por sí solo no permite calcular cuánto ocuparán la extracción, la activación y el retorno. Por eso se firman también el tamaño extraído y el número de archivos. Se mantiene la reserva para las lecturas y se conservan los límites propios del Servidor y del firmware.

## Consecuencias

Las claves de firma se mantienen fuera del código y de las compilaciones de contribuciones. Un catálogo que no supera la validación no autoriza una instalación. Una compilación existente puede no haberse publicado.

El acceso público a los archivos cambia la forma de descargarlos y mantiene las mismas comprobaciones.

[Referencia técnica](../../shared/protocol/software-updates.md) · [Índice de decisiones](README.md)
