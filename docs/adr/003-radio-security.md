# ADR-003. Protección del intercambio por radio

La decisión está documentada desde el 11 de julio de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

La detección de errores de transmisión no acredita la procedencia de un mensaje ni impide leer el contenido.

## Alternativas y criterio

Se consideraron la autenticación sola, el cifrado solo y la combinación de ambas propiedades. La cabecera debe permitir el tratamiento del mensaje y la carga ha de caber en una trama.

## Decisión

El perfil de seguridad de LoRa utiliza AES-128-CCM cuando se activa. La cabecera y la carga reciben el tratamiento descrito en la especificación. La radio USB no custodia la clave de red.

## Consecuencias

Se reserva espacio para los campos de seguridad. La configuración de los participantes debe coincidir y se debe proteger el aprovisionamiento y la recuperación de la red. Una clave compartida no distingue por sí sola dos equipos con la misma dirección.

## Vigencia

Vigente en el perfil protegido. Los límites de trama corresponden a la revisión del protocolo que se utilice.

[Referencia técnica](../../shared/protocol/frame-format.md) · [Índice de decisiones](README.md)
