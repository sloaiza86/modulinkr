# Decisiones de arquitectura

Cada registro recoge el contexto, las alternativas, la decisión y sus consecuencias. La fecha corresponde al antecedente documentado.

| Registro | Decisión | Fecha | Estado |
|---|---|---|---|
| ADR-001 | [Rutas directas, repetidores y respaldo celular](001-mesh-routing.md) | 4 y 5 de julio de 2026 | Aceptada |
| ADR-002 | [Confirmación de custodia en el Gateway](002-gateway-custody.md) | 6 de julio de 2026 | Aceptada |
| ADR-003 | [Protección del intercambio por radio LoRa](003-radio-security.md) | 11 de julio de 2026 | Aceptada |
| ADR-004 | [Almacenamiento central por punto de medida](004-postgresql.md) | 12 de julio de 2026 | Aceptada |
| ADR-005 | [Identificación de una misma captura por varias rutas](005-measurement-identity.md) | 16 de julio de 2026 | Aceptada |
| ADR-006 | [Separación de dirección e identidad física](006-equipment-identity.md) | 14 de octubre de 2026 | Aceptada |
| ADR-007 | [Consultas del Gateway a través del Servidor](007-server-boundary.md) | 31 de octubre de 2026 | Aceptada |
| ADR-008 | [Cuentas individuales y autorización por operación](008-user-identity.md) | 31 de octubre de 2026 | Aceptada |
| ADR-009 | [Separación de compilación y publicación firmada](009-signed-updates.md) | 28 de noviembre de 2026 | Aceptada |
| ADR-010 | [Copias independientes del Gateway y del Servidor](010-backup-scope.md) | 30 de noviembre de 2026 | Aceptada |
| ADR-011 | [Acceso externo limitado por aplicación y punto](011-external-access.md) | 13 de diciembre de 2026 | Aceptada |
| ADR-012 | [Recuperación de transacciones locales](012-sqlite-recovery.md) | 27 de diciembre de 2026 | Aceptada |
| ADR-013 | [Acceso de Lirki mediante la API configurada](013-ai-provider.md) | 30 de diciembre de 2026 | Aceptada |
| ADR-014 | [Un solo Gateway por despliegue](014-single-gateway.md) | 1 de noviembre de 2026 | Aceptada |
| ADR-015 | [Alta de la radio LoRa desde el Gateway](015-heltec-setup.md) | 31 de diciembre de 2026 | Aceptada |
| ADR-016 | [Temas estables para MQTT externo](016-mqtt-topics.md) | 1 de enero de 2027 | Aceptada |
| ADR-017 | [Registro de aplicaciones y cambios de dirección del visor](017-identity-registration.md) | 1 de enero de 2027 | Aceptada |
| ADR-018 | [Instalador del paquete por equipo](018-package-installer.md) | 1 de enero de 2027 | Aceptada |
| ADR-019 | [Dirección común de los servicios del Servidor](019-server-address.md) | 2 de enero de 2027 | Aceptada |

El criterio de identificación de capturas del ADR-005 se contrastó el 21 de diciembre de 2026.

Cuando una decisión se sustituye, se enlaza el nuevo registro y se conserva la explicación anterior. El [diseño funcional](../functional-design/README.md) describe lo que se espera del sistema. Los contratos y la implementación enlazados en cada registro determinan el detalle de la revisión actual.
