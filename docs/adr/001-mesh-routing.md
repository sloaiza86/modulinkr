# ADR-001. Rutas directas, repetidores y respaldo celular

La decisión está documentada los días 4 y 5 de julio de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Un nodo puede quedar fuera del alcance directo del Gateway o perder su ruta aunque conserve acceso a otro equipo.

## Alternativas y criterio

Se contrastaron la comunicación directa, el reenvío por un vecino y la entrega mediante un nodo con módem. Un enlace directo débil puede resultar menos fiable que dos saltos con señal útil.

## Decisión

Se selecciona un padre para la ruta LoRa con información de distancia, calidad y vigencia. Se permite que un supernodo ofrezca transporte por NB-IoT cuando falte la ruta habitual. El origen de la muestra se conserva al cambiar de vía.

## Consecuencias

El repetidor puede trabajar sin SIM. Se necesitan límites de reenvío, detección de bucles y una identidad de muestra independiente del camino recorrido.

## Vigencia

Sigue vigente el reparto de funciones. Los campos y tiempos de las primeras revisiones quedan sustituidos por el contrato de radio actual.

[Referencia técnica](../../shared/protocol/mesh-configuration.md) · [Índice de decisiones](README.md)
