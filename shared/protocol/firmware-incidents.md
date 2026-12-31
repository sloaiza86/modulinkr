# Incidencias de actualizaciones de firmware

Se registra el diagnóstico de campañas por actualización, identidad física y fase. No se modifica el firmware del nodo, el de la radio, la seguridad LoRa ni el formato de los mensajes transmitidos.

## Evidencia y registro

`firmware_incidents.py` conserva cada episodio en `firmware_campaign_incidents`. La clave de exclusión de episodios abiertos combina `campaign_id`, `device_uid`, `code` y `phase`. Repetir una observación actualiza su última evidencia sin crear otra incidencia. La inserción y el índice evitan duplicados entre el observador del visor y el servicio de comunicaciones. Una evidencia anterior a la recuperación no reabre el episodio.

Se conserva `incident_id`, identidad, origen y nombre observado del equipo, motivo, fase, severidad, posibilidad de reintento, primera y última evidencia y resolución. Una incidencia del conjunto utiliza una identidad vacía y origen 255. La resolución distingue `recovered`, respaldada por progreso o confirmación, de `campaign_closed`, que no acredita una reparación. El cierre del plazo no elimina el diagnóstico anterior.

El servicio registra rechazos e informes de nodo al recibirlos. El observador revisa las campañas cada 5 s y permite detectar un coordinador detenido desde el visor. Utiliza una conexión de escritura propia; la proyección de notificaciones sigue admitiendo una conexión de solo lectura. `firmware_incident_cursor` permite incorporar el historial existente de `fw_event` por lotes de 200 entradas y sin volver a interpretar los eventos ya consumidos. También se contrasta el informe vigente con la transferencia, imagen y fecha de creación del trabajo correspondiente.

## Casos reconocidos

Los informes conservan las cuatro fases del receptor: recepción, verificación, instalación y arranque. Los códigos 0, 5 y 15 indican confirmación o progreso y no abren una incidencia. Los otros 16 valores de `fwota::Cause`, definidos en [`fwota.h`](../../nodo/src/fwota.h), se traducen a motivos internos en inglés y mensajes del catálogo español.

| Evidencia | Motivos registrados |
| --- | --- |
| Imagen o integridad | `image_missing`, `hash_mismatch`, `offer_rejected`, `hash_engine_failed` |
| Memoria del nodo | `flash_write_failed`, `flash_erase_failed`, `flash_read_failed`, `memory_exhausted`, `node_storage_failed` |
| Recepción o preparación del nodo | `receive_idle`, `radio_preparation_failed` |
| Instalación o arranque | `boot_selection_failed`, `rolled_back`, `boot_confirmation_failed`, `previous_image`, `trial_timeout` |

Las seis respuestas de rechazo del control se distinguen sin convertirlas en un fallo genérico. Una respuesta válida también permite cerrar la incidencia de falta de respuesta; una respuesta autenticada con contenido incompleto no acredita recuperación.

| Estado de control | Motivo |
| --- | --- |
| `INVALID` | `node_rejected` |
| `BUSY` | `node_busy` |
| `STORAGE_ERROR` | `node_storage_failed` |
| `NO_IMAGE` | `image_missing` |
| `CAPACITY` | `node_capacity_exhausted` |
| `EXPIRED` | `authorization_expired` |

La observación del Gateway reconoce `node_no_response`, `transfer_stalled`, `route_unavailable`, `airtime_limited`, `radio_unavailable`, `broker_unavailable`, `coordinator_unavailable`, `clock_unsynchronized`, `gateway_busy`, `reservation_lost`, `identity_blocked`, `image_unavailable`, `image_integrity_failed`, `deadline_reached` y `execution_failed`. El catálogo reúne 36 motivos en total, incluidos los compartidos con las respuestas de control y `unknown_failure`.

La falta de respuesta exige intentos realmente transmitidos o solicitudes retiradas sin respuesta, al menos 10 s desde el último envío y, en la observación periódica, 90 s de ventana activa o de creación de la campaña. Una orden todavía sin transmitir no se presenta como ignorada por el nodo. El presupuesto de radio, una conexión MQTT interrumpida o una radio ausente tienen sus propios motivos. Las operaciones de liberación, cancelación y acuse de informes se excluyen de esa inferencia.

La recepción sin avance se registra al detectar el cambio de vía por falta de progreso del ejecutor vigente o, sin esa evidencia, tras cinco minutos sin nuevos fragmentos y con respuesta del nodo. Contestar sin aportar progreso no recupera esa incidencia. La recepción de nuevos fragmentos o la verificación de la imagen sí la recupera. No se cambia la política de envío, el plazo de instalación ni los límites de radio para emitir un aviso.

Las inferencias periódicas no generan una falta de respuesta por estar fuera de horario o en pausa. Los rechazos e informes válidos recibidos conservan su evidencia aunque la campaña termine después. Un fallo sin informe utiliza `unknown_failure` y fase `unknown`, presentada como «Sin confirmar». No se atribuye una incompatibilidad de firmware únicamente por ausencia de respuesta. Los paquetes que no superan la validación del protocolo se descartan; no generan un aviso por paquete.

## API, interfaz y notificación

La consulta de una campaña incorpora `incidents`, `latest_incident` y `active_incident_count`. Cada destinatario incorpora su `latest_incident` y `last_cause`; este último conserva el código numérico del informe vigente. La incidencia abierta tiene prioridad sobre el antecedente recuperado. El historial no cambia el resultado de la transferencia ni equivale a una orden de reintento.

Se utiliza un solo catálogo, [`firmware-incidents.es.json`](../../gateway/pi-web/static/locales/firmware-incidents.es.json), para los motivos mostrados por el visor y los avisos del backend. Los códigos y campos del contrato permanecen en inglés. Las 38 claves de error de campaña de la API y el programador disponen de mensaje localizado en el catálogo del formulario. La validación de una solicitud muestra su error inmediato y conserva el borrador; no fabrica una campaña fallida cuando todavía no existe una operación.

Cada episodio crea un aviso persistente con acceso a su campaña. La recuperación actualiza ese mismo aviso, sin añadir otro por cada reintento o cambio de observador. Marcar como revisado conserva el episodio activo y es independiente de su resolución. El historial de incidencias permanece en SQLite aunque el centro de notificaciones aplique su retención existente de 30 días y 5000 eventos, protegiendo los episodios activos.

Si SQLite no puede escribirse o consultarse, se utiliza el aviso de acceso al registro local del centro de notificaciones. Ese aviso puede persistir en su archivo independiente si el almacenamiento lo permite. Si tampoco se puede escribir allí, se conserva el indicador de fallo de persistencia ya existente; no se promete un registro duradero cuando todo el almacenamiento está indisponible.

## Comprobaciones y límites

El registro de episodios se implementa en [`firmware_incidents.py`](../../gateway/pi-service/firmware_incidents.py). El [índice de campañas](../../gateway/pi-web/frontend/src/interface/controls/review/firmware-campaign-index.jsx) muestra el resumen de la última incidencia. El [manual de actualizaciones](../../docs/help/manual/es.md#16-actualizar-el-sistema-y-los-dispositivos) describe cómo consultar el estado de la actualización.

Las [pruebas de incidencias](../../gateway/pi-web/tests/test_firmware_incidents.py) comprueban los informes y rechazos del nodo, la ausencia de respuesta, la conservación del historial y la emisión de un solo aviso por episodio, incluso tras un reinicio. También comprueban que se reutiliza el cálculo de la huella de la imagen mientras el archivo no cambia. El rendimiento de la red y la recuperación ante fallos físicos requieren comprobaciones en los equipos.
