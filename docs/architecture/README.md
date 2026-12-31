# Recorridos de datos y operaciones

## De la captura a la consulta

El nodo consulta los registros de los dispositivos Modbus según el catálogo configurado. A la captura se le asocian el origen, la identidad del equipo, el arranque, la fecha y la secuencia. Se conserva la distinción entre el valor obtenido y el estado de cada punto. Una consulta fallida no genera una lectura de valor cero.

Si la entrega se realiza por LoRa, puede pasar por un repetidor. La radio LoRa intercambia las tramas con el Gateway por USB. El servicio local contrasta la identidad y acepta la custodia cuando corresponde. El [anuncio y la confirmación de radio](../adr/002-gateway-custody.md) se separan de la recepción final en el Servidor. Si se utiliza la ruta celular, el supernodo publica sus datos o los que ha aceptado de otro nodo.

El publicador conserva las entregas pendientes. El intermediario de MQTT encamina los mensajes y el consumidor contrasta el contenido recibido con el [formato de lote](../../shared/protocol/batch-format.md). Para una muestra coincidente se evita crear otra fila. Si la identidad coincide y los datos difieren, se registra el conflicto y se mantiene la primera muestra válida. El recibo de almacenamiento se genera tras confirmar la transacción.

La pantalla de histórico solicita el conjunto de puntos y el intervalo elegidos. El Gateway consulta la API del Servidor con la identidad del equipo. La aplicación conserva la distinción entre captura, recepción y consulta. La respuesta se interpreta con el catálogo, las unidades y la zona horaria correspondientes.

## De la solicitud al resultado

Una persona inicia sesión y solicita una operación en el visor. El Gateway exige los permisos de la ruta. Si se trata de una escritura, se contrastan el destino y el valor con la configuración del punto. Según el control se solicita una confirmación antes de emitir la orden. En una integración se aplica el alcance propio del cliente y del punto.

Se conserva el identificador de la operación para asociar la respuesta con la solicitud. Una operación sin respuesta no permite deducir si cambió el equipo. Antes de repetir una acción con efecto físico se comprueban su estado, el resultado disponible y, si existe, la lectura de retorno.

## Límites de confianza

La autenticación humana se gestiona con Keycloak. La autorización se comprueba en los servicios, incluso si el navegador oculta acciones no disponibles. El certificado del Gateway acredita al equipo frente al Servidor. El acceso de consulta externo a PostgreSQL dispone de una ruta y unas vistas específicas.

Las comunicaciones internas por MQTT se separan de los permisos de aplicaciones externas. BACnet/IP se habilita en las interfaces de campo seleccionadas. La decisión de permitir escrituras y limitar direcciones de cliente se toma por separado. La [ayuda de operación](../help/manual/es.md) describe la configuración de cada integración.

La ayuda local se incluye en el paquete. El envío de una pregunta a Lirki con un proveedor configurado puede transferir la pregunta y su contexto. El análisis de un PDF requiere enviar el archivo. El acceso a los datos del sistema se limita según la cuenta.

## Si un componente deja de responder

| Incidencia | Estado que se conserva | Comprobación al recuperar |
|---|---|---|
| Pérdida temporal del Servidor | Entregas locales pendientes dentro de la capacidad de almacenamiento. | Contrastar capturas, recibos y huecos del histórico. |
| Identidad desconocida o incompatible | Asignación anterior y datos en revisión. | Confirmar el equipo autorizado antes de incorporar datos. |
| Fallo de una transacción local | Trabajo confirmado con anterioridad. Se aísla la transacción fallida. | Verificar integridad y capacidad de procesar la siguiente operación. |
| Interrupción de una actualización | Estado de instalación y material de recuperación aplicable. | Confirmar la versión que realmente arrancó y la compatibilidad con los datos. |
| Sustitución del anfitrión | Copia del componente afectado y huella de confianza correspondiente. | Verificar identidad, permisos, servicios y últimas muestras. |

Los [criterios de aceptación](../functional-design/README.md) incluyen los recorridos que deben contrastarse sobre instalaciones completas. La [guía de versiones](../development/versioning.md) distingue la numeración del producto de las revisiones de protocolo.
