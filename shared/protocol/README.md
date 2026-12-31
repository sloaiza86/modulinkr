# Contratos entre componentes

Para interpretar una trama se identifica primero la revisión que anuncia su emisor. El número de versión del producto no sustituye al del protocolo. Un cambio de representación debe explicarse en el contrato afectado y comprobarse tanto en el productor como en el receptor.

| Intercambio | Referencia |
|---|---|
| Mensajes LoRa y acceso al medio | [Tramas](frame-format.md), [acceso al medio](mac.md) y [configuración de la red](mesh-configuration.md) |
| Alta y configuración de equipos | [Configuración del nodo](node-config.md), [identidad](identity-safety.md) y [archivos de identidad](identity-files.md) |
| Operación de dispositivos | [Órdenes](commands-format.md) y [solicitudes Modbus](raw-modbus-format.md) |
| Entrega al Servidor | [Temas MQTT](mqtt-topics.md) y [lotes y recibos](batch-format.md) |
| Almacenamiento y localización | [Esquema de datos](db-schema.md) y [ubicación geográfica](geographic-location.md) |
| Mantenimiento | [Actualizaciones](software-updates.md), [distribución de firmware](firmware-network.md) y [recuperación por radio](radio-recovery.md) |

La [arquitectura](../../ARCHITECTURE.md) describe las responsabilidades de los componentes. Los contratos HTTP se generan con la [referencia técnica](../../docs/api/README.md).
