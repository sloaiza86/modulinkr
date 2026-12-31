# ADR-011. Acceso externo limitado por aplicación y punto

La decisión está documentada desde el 13 de diciembre de 2026. Se reconstruye el registro el 31 de diciembre de 2026.

## Problema

Una integración puede necesitar un único valor sin recibir acceso a toda la red. Una orden de escritura puede modificar un proceso físico.

## Alternativas y criterio

El acceso de consulta inicial de MCP limitaba los efectos de una integración. Para admitir control se necesitaba poder autorizar cada acción con independencia de las lecturas.

## Decisión

Se separan lecturas y escrituras por punto para MQTT externo y MCP. En MCP se distingue también la autorización del histórico. PostgreSQL conserva su acceso de solo lectura por vistas. La comunicación entre equipos se configura aparte.

## Consecuencias

Revocar un cliente no debe retirar el acceso de los demás. Cuando se sustituye un equipo o cambia el catálogo puede ser necesario volver a autorizar los puntos.

## Vigencia

Sustituye el alcance inicial de MCP limitado a lectura. Se conserva la posibilidad de dar acceso exclusivamente de consulta.

[Referencia técnica](../../server/api/external_mcp.py) · [Índice de decisiones](README.md)
