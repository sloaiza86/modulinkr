# ADR-003. Protección del intercambio por radio LoRa

11 de julio de 2026 · Aceptada

## Contexto

La detección de errores de transmisión no acredita la procedencia de un mensaje ni impide leer el contenido.

## Alternativas y criterio

Se consideraron la autenticación sola, el cifrado solo y la combinación de ambas propiedades. La cabecera debe permitir el tratamiento del mensaje y la carga ha de caber en una trama.

## Decisión

Al activar el perfil protegido de LoRa se utiliza AES-128-CCM. La especificación define el tratamiento de la cabecera y la carga. La radio LoRa conectada por USB no custodia la clave de red.

## Consecuencias

Se reserva espacio para los campos de seguridad. La configuración de los participantes debe coincidir y se debe proteger el aprovisionamiento y la recuperación de la red. Una clave compartida no distingue por sí sola dos equipos con la misma dirección.

Los límites de trama dependen de la revisión del protocolo utilizada.

[Referencia técnica](../../shared/protocol/frame-format.md) · [Índice de decisiones](README.md)
