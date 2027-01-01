# ADR-016. Temas estables para MQTT externo

1 de enero de 2027 · Aceptada

## Contexto

Las aplicaciones que consumen medidas o envían órdenes necesitan reconocer los puntos sin interpretar las claves internas del catálogo. Dos nodos pueden tener el mismo nombre y un operador puede renombrar un equipo después de conectar la aplicación.

## Alternativas y criterio

Usar las claves internas distingue los puntos, pero obliga a consultar el catálogo para identificar cada tema. Generar el tema a partir del nombre actual en cada publicación dejaría sin datos a los clientes suscritos al nombre anterior.

## Decisión

El Servidor asigna y guarda los temas de cada acceso al crearlo. Para los accesos nuevos utiliza el identificador de cliente, la operación, el nombre normalizado del nodo y el ID del punto. Resuelve las coincidencias antes de guardar la asignación. El visor muestra los temas que devuelve el Servidor.

Se conserva un único formato por acceso. Los clientes existentes y las altas desde un visor que omite `expected_client_id` mantienen los temas anteriores. El visor que confirma el identificador previsto obtiene temas breves. Si el identificador deja de estar disponible, debe confirmarse el nuevo antes de crear el acceso.

## Consecuencias

Cambiar el nombre del nodo o el idioma del visor conserva las suscripciones. Un filtro con comodines solo da acceso a los puntos autorizados. Se siguen comprobando la identidad del equipo, el catálogo y el permiso para cada operación. La referencia interna del Gateway y los mensajes JSON se conservan.

[Diseño funcional](../functional-design/README.md#df-13-delegar-acceso-a-otras-aplicaciones) · [Acceso MQTT externo](../../server/external-mqtt.md) · [Índice de decisiones](README.md)
