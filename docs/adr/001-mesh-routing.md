# ADR-001. Rutas directas, repetidores y respaldo celular

4 y 5 de julio de 2026 · Aceptada

## Contexto

Un nodo puede quedar fuera del alcance directo del Gateway o perder su ruta aunque conserve acceso a otro equipo.

## Alternativas y criterio

Se contrastaron la comunicación directa, el reenvío por un vecino y la entrega mediante un nodo con módem. Un enlace directo débil puede resultar menos fiable que dos saltos con señal útil.

## Decisión

Cada nodo elige un padre para la ruta LoRa según la distancia, la calidad del enlace y la vigencia de los anuncios. Cuando falta la ruta habitual, un supernodo puede ofrecer transporte por NB-IoT. Al cambiar de vía se conserva el origen de la muestra.

## Consecuencias

El repetidor puede trabajar sin SIM. Se necesitan límites de reenvío, detección de bucles y una identidad de muestra independiente del camino recorrido.

El protocolo vigente fija los campos y tiempos que sustituyen a los de las primeras revisiones.

[Selección de la ruta](../../shared/protocol/frame-format.md#42-elección-y-pérdida-del-padre) · [Referencia técnica](../../shared/protocol/mesh-configuration.md) · [Índice de decisiones](README.md)
