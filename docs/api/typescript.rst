Contratos del visor
===================

El `índice de TypeDoc <typescript/index.html>`__ reúne los tipos y funciones
exportados desde ``gateway/pi-web/frontend/src/lib``. Cada módulo describe
la representación que utiliza el visor. El tipo de una respuesta HTTP se
contrasta con la operación del :doc:`Gateway <gateway>`.

Sesión y solicitudes
--------------------

En ``login-api``, ``accessSession`` recupera el paso actual y
``accessSubmit`` inicia o continúa la autenticación. La respuesta
``AccessState`` actualiza el valor CSRF en memoria. ``AccessView`` excluye
ese campo, pero puede contener información de recuperación. Se evita
registrar la respuesta completa.

En ``workspace-api``, ``gatewayRequest<T>`` envía las credenciales del
mismo origen y evita la caché. Si no se entrega una señal de cancelación,
el plazo es de 20 s para esta función y 60 s para ``gatewayPost``.
Una respuesta 401 inicia el retorno al acceso y lanza ``SessionExpired``.
Los demás errores HTTP producen ``GatewayRequestError``, que conserva el
estado y, cuando se conocen, el código y el campo afectado. El tipo
genérico no valida el JSON en tiempo de ejecución.

Configuración y operaciones
---------------------------

``node-configuration.configurationBytes`` estima la longitud en UTF-8 de
una copia. Reserva espacio para el identificador de despliegue y omite la
clave de radio al calcular el tamaño por malla. El Gateway comprueba el
documento con :py:func:`node_contract.validate`.

En ``settings-api``, ``pollJob`` comunica cada estado al llamante y vuelve a
consultar tras 1500 ms mientras siga pendiente. Si se cancela una lectura,
devuelve su estado. Para una escritura cancelada lanza una excepción.
Abortar la consulta desde el navegador interrumpe el seguimiento y deja
pendiente comprobar el resultado en el equipo.

En ``control-api``, ``ControlValue`` admite un número, un booleano o una
secuencia de booleanos. ``CatalogAction`` vincula la acción al dispositivo
y a la definición vigente. ``accepted`` indica aceptación. La comprobación
posterior puede distinguir ``verified``, ``different`` o ``unverified``.
Las tramas manuales se describen en ``modbus-raw``.

Histórico, copias y actualizaciones
-----------------------------------

``history-transport`` conserva las observaciones de LoRa y NB-IoT por
separado. Un valor ``null`` indica ausencia de dato. En ``write-history``
se continúa la consulta con ``next_cursor`` mientras tenga valor.

``backup-api`` distingue el fichero cargado, la copia comprobada y el
trabajo de restauración. Si ``RestoreJob.state`` es ``equipment_pending``,
queda pendiente la comprobación de los equipos. Ante ``uncertain`` se
consulta el trabajo existente antes de solicitar otra restauración.

En ``update-schedule``, ``scheduledMinute`` recibe fecha y hora locales y el
instante de comparación en milisegundos. Devuelve segundos desde el origen
Unix o ``null`` si la fecha es inválida, la hora local no existe o ya ha
pasado. ``schedulePending`` incluye ``accepted`` entre los estados pendientes.
En una campaña de nodos, ``firmware-campaign`` conserva la identidad física
y la versión observada para cada destino.
