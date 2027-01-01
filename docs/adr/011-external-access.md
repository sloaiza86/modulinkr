# ADR-011. Acceso externo limitado por aplicación y punto

13 de diciembre de 2026 · Aceptada

## Contexto

Una integración puede necesitar un único valor sin recibir acceso a toda la red. Una orden de escritura puede modificar un proceso físico.

## Alternativas y criterio

El acceso de consulta inicial de MCP limitaba los efectos de una integración. Para admitir control se necesitaba poder autorizar cada acción con independencia de las lecturas.

## Decisión

En MQTT externo y MCP se autorizan por separado las lecturas y escrituras de cada punto. En MCP se distingue también la autorización del histórico. PostgreSQL conserva su acceso de solo lectura por vistas. La comunicación entre equipos se configura aparte.

## Consecuencias

Revocar un cliente no debe retirar el acceso de los demás. Cuando se sustituye un equipo o cambia el catálogo puede ser necesario volver a autorizar los puntos.

Se puede seguir concediendo acceso exclusivamente de consulta.

[Referencia técnica](../../server/api/external_mcp.py) · [Índice de decisiones](README.md)
