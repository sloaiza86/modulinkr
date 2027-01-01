Contratos de Python
===================

Las firmas proceden de los módulos del Gateway y del Servidor. Cada apartado
identifica el punto de entrada, el resultado y los efectos que se deben
tener en cuenta al llamar al módulo.

.. contents:: Por operación
   :local:
   :depth: 1

Recepción y envío de tramas
---------------------------

En ``gateway/service/protocol.py``, ``parse_frame`` recibe los bytes de una
trama de radio. Antes de usar las medidas se comprueba la ausencia de
``error``. El campo ``error_code`` permite distinguir un esquema incompatible,
una identidad inválida y una carga que no se pudo interpretar. Puede haber
una identidad verificada junto con una carga inválida.

Las funciones ``build_*`` preparan el mensaje. Para la transmisión,
``identity_frame`` consulta los bloqueos del equipo, obtiene un contador del
contexto y añade la identidad física. Si se indica un destinatario y la
identidad ha cambiado, se lanza ``ValueError`` con
``command_destination_uid_mismatch``. Ninguna de estas llamadas transmite
por el puerto serie.

.. automodule:: protocol
   :members:
   :undoc-members:
   :exclude-members: FrameValidationError

Configuración del nodo
----------------------

En ``gateway/web/node_contract.py`` se comprueba el documento original.
Para el esquema 3.8 se admiten identificadores de nodo del 1 al 254.
Se reserva espacio para el identificador de despliegue al calcular el tamaño
en UTF-8. El máximo es de 16 384 bytes por USB y 4096 por malla. La ubicación
admite hasta 512 bytes y el catálogo, hasta 2048.

Si el documento es válido, ``validate`` termina sin devolver datos. Ante un
campo ausente, un tipo incorrecto o un límite excedido se lanza
``ValueError`` con ``node_configuration_invalid``. La validación precede a la
reserva del identificador y al envío.

.. automodule:: node_contract
   :members: compact, size, catalog_bytes, validate
   :undoc-members:

En ``gateway/service/node_locations.py`` se distingue la ubicación
inicial de la obtenida por Modbus. La latitud se limita a ±90 grados y
la longitud a ±180. Si hay lecturas de posición, ``max_age_s`` admite de
1 a 86 400 segundos. Al superar esa antigüedad se devuelve
``last_known``. Ante coordenadas inválidas se lanza ``ValueError`` con
``location_coordinates_invalid``.

.. automodule:: node_locations
   :members: validate_location, sample_position, present_location, present_verified_location
   :undoc-members:

Sincronización de configuraciones
---------------------------------

En ``gateway/service/node_config_outbox.py``, ``enqueue`` conserva en
SQLite la configuración cifrada que espera su envío al Servidor. Devuelve
el identificador de operación. Repetir el mismo identificador en el mismo
ámbito con otros datos provoca ``node_configuration_operation_conflict``.

``deliver_one`` utiliza la función de envío del llamante y comprueba el recibo.
Si la revisión de partida difiere de la del Servidor, la operación pasa a
``conflict``. Si falla la comunicación o el recibo no corresponde a la
configuración, queda en ``retrying``. El estado de esta cola indica el
resultado de la sincronización con el Servidor.

.. automodule:: node_config_outbox
   :members: NodeConfigOutbox, OutboxError, OutboxDeliveryError
   :undoc-members:

Órdenes y resultados Modbus
---------------------------

En ``gateway/service/modbus_command.py`` se valida el valor contra la
acción del catálogo. Las funciones 5 y 15 escriben bobinas. Las funciones
6 y 16 escriben registros. Un número no finito o un valor que no se puede
representar en el formato solicitado provoca ``ValueError``. El resultado
ocupa 11 bytes. Se compara el identificador y la huella con la petición
antes de atribuir el resultado a una orden.

.. automodule:: modbus_command
   :members:
   :undoc-members:

La consola utiliza ``gateway/service/modbus_raw.py``. Una petición RTU
ocupa de 4 a 256 bytes e incluye el CRC. Para una petición válida,
``validate_request`` devuelve ``False`` para las funciones de lectura 1 a 4 y
``True`` para las demás. Ese booleano clasifica la operación. Un CRC
incorrecto provoca ``ValueError`` con ``invalid_crc``.

La transferencia admite 272 bytes, en fragmentos con hasta 128 bytes de
datos. ``Assembly.accept`` devuelve ``None`` mientras falten fragmentos y los
bytes completos al terminar. Un fragmento repetido con contenido distinto
produce ``conflicting_fragment``.

.. automodule:: modbus_raw
   :members:
   :undoc-members:

Distribución de firmware
------------------------

En ``gateway/service/firmware_network_wire.py`` se codifica y verifica el
mensaje de control compartido con ``shared/firmware_network_wire.h``. La ruta
admite de 1 a 16 direcciones distintas. El Gateway, con dirección 255, solo
puede aparecer en los extremos. La longitud máxima del mensaje es de
224 bytes. ``decode`` devuelve un ``Message`` o lanza ``ValueError`` por
longitud, cabecera o autenticación. El receptor debe comprobar la vigencia
de la operación a partir de ``expires``.

.. automodule:: firmware_network_wire
   :members: Message, valid_path, encode, decode
   :undoc-members:

En ``gateway/service/firmware_campaigns.py``, ``normalize_request``
valida entre 1 y 254 destinos físicos sin repeticiones, una imagen de
hasta 1280 KiB y una zona horaria reconocida. ``FragmentLayout`` calcula
intervalos de 160 bytes salvo el último, que puede ser menor. El extremo
superior de cada intervalo queda excluido.

En las opciones de la campaña, ``fast_mode_available`` indica si el
entorno permite solicitar la transmisión rápida. Para aceptar
``allow_duty_override`` se exigen ``firmware_only``, ``pause_sampling``
y la habilitación local del banco aislado. En otro caso se devuelve
``campaign_fast_mode_unavailable``. Al transmitir se comprueban además
el horario y la confirmación de la reserva por todos los emisores.

``CampaignStore.prepare`` conserva la imagen y registra el borrador en
SQLite. Devuelve la campaña y un indicador de creación. Si se repite
la petición, devuelve la campaña existente y ``False``. Reutilizar el
identificador con contenido distinto produce el error
``campaign_request_id_conflict`` con estado 409.

.. automodule:: firmware_campaigns
   :members: normalize_request, FragmentLayout, CampaignStore, CampaignError
   :undoc-members:

Cola de recepción del Servidor
------------------------------

En ``server/consumer/durable_queue.py``, ``Inbox`` abre la base SQLite de
pendientes. Un fichero accesible por el grupo u otros usuarios provoca
``PermissionError``. Cada cola limita tanto el número de entradas como su
tamaño total. Si se supera un límite, ``append`` devuelve ``False`` y conserva
las entradas anteriores.

``batch`` lee por identificador creciente. ``confirm`` elimina las filas del
flujo cuyo identificador y contenido coinciden. Una discrepancia provoca
``RuntimeError`` con ``inbox_ack_mismatch`` y revierte la transacción.
Al recorrer ``drain``, la confirmación tiene lugar cuando se reanuda el
generador tras entregar cada elemento. Una interrupción puede dar lugar
a una nueva entrega.

.. automodule:: durable_queue
   :members: Inbox, PendingQueue
   :undoc-members:

Identidad y permisos
--------------------

El Servidor vincula el certificado a una identidad de equipo, un despliegue
y un uso. ``Principal.require`` rechaza con HTTP 403 las operaciones ajenas
a ese uso. La creación del registro abre SQLite. La referencia de métodos
se obtiene de las clases, sin registrar equipos ni revocar certificados.

.. automodule:: api.identities
   :members: Principal, IdentityRegistry
   :undoc-members:

En ``server/api/user_policy.py`` se calculan los permisos efectivos del
perfil y sus excepciones. El perfil administrador recibe el catálogo
completo. ``LOCKED`` agrupa las cinco funciones de administración exclusiva
y las autorizaciones de escritura externa. Se excluyen de los demás
perfiles y de las excepciones individuales. ``effective_permissions``
devuelve los permisos en orden alfabético. Aplica la dependencia de
consulta para exportar datos, gestionar alarmas, ejecutar diagnósticos
avanzados y operar en cada integración.

Al actualizar el catálogo se conservan los permisos efectivos anteriores.
Si ya se podía instalar de inmediato una actualización del Gateway,
``UserManagement.grants`` conserva ese alcance mediante ``updates.gateway``.
Este permiso de transición no permite programar la instalación ni
actualizar el Servidor. No se puede asignar a otra cuenta.

.. automodule:: api.user_policy
   :members:
   :undoc-members:

En ``gateway/web/user_permissions.py`` se consulta el método y la ruta.
Una tupla vacía indica que la operación no exige permisos adicionales.
Si devuelve ``None`` o falta un permiso exigido, ``authorize`` rechaza la
operación ordinaria con HTTP 403 y ``user_operation_forbidden``. La sesión
y las comprobaciones específicas de cada ruta se verifican por separado.

.. automodule:: user_permissions
   :members:
   :undoc-members:

En ``server/api/user_management.py``, ``access`` verifica la cuenta y la
sesión. Para una tarea sin sesión humana, ``report_access`` comprueba la
vinculación del Gateway al despliegue y resuelve el titular por las huellas
del emisor y del usuario. Devuelve un booleano para el permiso de lectura.
Un Gateway sin autorización recibe ``permission_denied``.

.. autoclass:: api.user_management.UserManagement
   :members: access, report_access
   :undoc-members:

Informes programados
--------------------

En ``gateway/web/lirki_reports.py`` la programación pertenece al titular
identificado por emisor y usuario. Se admiten hasta 32 tareas por titular.
La misma combinación de punto, frecuencia, zona y hora no se duplica.

Al vencer la tarea, ``generate_one`` reserva el periodo y consulta
``POST /api/v1/identity/report-access`` antes de leer y antes de guardar.
Si se deniega el acceso, se avanza al siguiente vencimiento sin guardar el
periodo. Una respuesta mal formada provoca ``CloudError`` y se conserva la
reserva hasta su caducidad. Se mantienen los cinco últimos resultados por
tarea. Un resultado sin fila de datos puede indicar que falló la consulta.

.. automodule:: lirki_reports
   :members: due_at, scheduled_at, schedule, remove, summaries, report_allowed, generate_one
   :undoc-members:
