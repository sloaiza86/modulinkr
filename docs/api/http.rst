Contratos HTTP
==============

.. include:: versions.inc

**Edición de ModuLinkr** |edition|

Cada aplicación declara la versión de su contrato HTTP en ``info.version``.
El campo ``openapi`` indica la versión de la especificación que describe ese contrato.

.. list-table::
   :header-rows: 1

   * - Aplicación
     - Contrato HTTP
     - OpenAPI
   * - :doc:`gateway`
     - |gateway-api|
     - |gateway-openapi|
   * - :doc:`server`
     - |server-api|
     - |server-openapi|

Descarga el esquema OpenAPI del `Gateway <openapi/gateway.json>`__ o del
`Servidor <openapi/server.json>`__ para consultar los modelos de cada operación.

El Gateway utiliza el valor predeterminado de FastAPI para ``info.version``.
El Servidor fija ese valor al crear la aplicación.

.. toctree::
   :hidden:
   :maxdepth: 1

   gateway
   server

Se genera un esquema OpenAPI por aplicación. El índice muestra los métodos
y rutas que FastAPI incluye en el esquema. Cada página permite descargar
el JSON con los parámetros, cuerpos y respuestas declarados. Cuando una
operación lee la solicitud directamente, el esquema puede omitir campos
que el controlador valida al recibirla.

Gateway
-------

El objeto ``app`` de ``gateway/web/web_service.py`` agrupa autenticación,
puesta en servicio y operaciones del visor. Las rutas protegidas comprueban
la sesión y los permisos vigentes. Una respuesta 401 exige recuperar la
sesión. Una respuesta 403 puede indicar falta de permiso o un origen de
solicitud no admitido. Se consulta el campo ``detail`` y el contrato de la
operación. El equipo no ofrece una ruta pública para descargar el esquema.

Alta y confirmación de cuentas
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Se exige una sesión de administración y la protección CSRF del visor.
La ruta ``POST /api/identity/operations/create`` recibe ``revision``, ``requestId``
y ``data``. Se genera un UUID por solicitud de alta. En ``data.delivery``
se indica ``manual`` para la contraseña temporal o ``email`` para el enlace.
La respuesta identifica la cuenta mediante ``createdAccountId``. Se busca ese
valor en ``accounts[].id``. El campo ``initialDelivery`` de la cuenta indica
``manual``, ``sent`` o ``failed``. El último valor indica que la cuenta existe y
que falló el envío.

Si falta la respuesta o la cuenta todavía no aparece en el directorio,
se llama a ``POST /api/identity/operations/create_status`` con la misma
revisión, el mismo identificador de solicitud y un objeto ``data`` vacío.
Se comprueban el emisor, la instalación y la cuenta que solicitó el alta.
El valor ``creationPending`` igual a ``true`` indica que todavía no se dispone
del resultado. Si se devuelve el identificador de cuenta sin la ficha,
se vuelve a consultar el estado. La consulta no repite el alta ni el envío.

Para reenviar el enlace se llama a ``POST /api/identity/operations/invitation``
con la revisión vigente, el identificador de la cuenta en ``subject`` y
un objeto ``data`` vacío.

Servidor
--------

``server/api/app.py`` registra los controladores de ``/api/v1``. El acceso
al esquema en el servicio requiere autenticación. La autorización del
equipo y la del usuario se comprueban por separado cuando la operación
requiere ambas. Los errores se identifican mediante ``error.code``.
La validación de parámetros puede devolver 422 con ``request_invalid``.
Un error interno sin tratamiento específico se comunica como 503 con
``service_unavailable``.

Dirección de acceso al visor
----------------------------

En el Gateway, ``GET /api/viewer-address`` devuelve la dirección de la
sesión (``current_origin``), la configurada (``configured_origin``) y las
acciones permitidas (``can_change`` y ``can_confirm``). Solo un administrador
puede consultar la dirección pendiente (``pending_origin``) o modificarla.
Las peticiones POST se envían desde el mismo origen, con sesión y token CSRF.

* ``POST /api/viewer-address/prepare`` recibe ``origin``, una dirección HTTPS
  sin ruta, credenciales, consulta ni fragmento. Devuelve el origen normalizado.
  Se admite el origen de la sesión si difiere del configurado. La cabecera
  ``Host`` por sí sola no autoriza un origen ni cambia la configuración.
* El navegador consulta ``GET /api/viewer-address/check`` en esa dirección
  sin enviar credenciales ni seguir redirecciones. Si la dirección coincide
  con el origen de la sesión, se usa el modo ``same-origin`` y la cabecera
  ``X-Modulinkr-Viewer-Check: 1``. Solo en este caso se admite la ausencia
  de ``Origin``. Entre orígenes distintos se exige que ``Origin`` identifique
  la dirección desde la que se preparó el cambio. La prueba caduca a los
  cinco minutos. Se entrega como ``proof`` a ``POST /api/viewer-address/verify``
  en la dirección inicial. Las dos direcciones admiten el inicio de sesión.
* Tras la verificación, el mismo administrador inicia una sesión nueva
  en la dirección propuesta, aunque ya estuviera en ella, y envía
  ``POST /api/viewer-address/confirm`` con un objeto vacío. El cambio incluye
  el inicio y cierre de sesión y el regreso tras recuperar la contraseña.
  ``POST /api/viewer-address/cancel`` conserva la dirección anterior y se
  puede enviar desde cualquiera de las dos direcciones. Las IP de gestión
  autorizadas para la red local y la VPN mantienen el acceso.

El Gateway llama a ``POST /api/v1/identity/viewer-address`` con ``action``
(``verify``, ``confirm`` o ``cancel``), ``previous`` y ``candidate``.
El Servidor comprueba el despliegue y la cuenta administradora. Devuelve
el origen configurado en ``origin``. Se rechaza una dirección no válida
con 400 y un cambio incompatible con la configuración vigente con 409.
La operación no modifica el DNS, los certificados ni el túnel de acceso.

Dirección del Servidor
----------------------

El Gateway devuelve en ``GET /api/server-address`` el nombre en uso
(``host``), el permiso para cambiarlo (``can_change``) y la operación
pendiente de la cuenta (``pending``). El valor de ``host`` identifica el
equipo sin incluir el protocolo, el puerto ni la ruta de cada servicio.
La dirección de acceso al visor se gestiona por separado.

* ``POST /api/server-address/prepare`` recibe ``host``. Tras comprobar el
  destino, ``pending`` contiene el identificador de la solicitud
  (``request_id``), el nombre propuesto y las listas ``nodes`` y ``clients``.
  Si ``incomplete`` es verdadero, puede haber otros nodos o clientes que
  necesiten cambiar de dirección.
* ``POST /api/server-address/confirm`` y ``POST /api/server-address/cancel``
  reciben ``request_id``. Se comprueba que la solicitud pertenece a la
  misma cuenta. Si se pierde la respuesta, se consulta el estado de la
  operación antes de volver a intentarlo.

El Gateway usa ``POST /api/v1/server-address`` con autenticación TLS mutua.
Genera un ``request_id`` de 32 dígitos hexadecimales en minúsculas.
Las acciones ``prepare`` y ``apply`` requieren además la autorización de la
misma cuenta administradora por la conexión de confianza. La primera
incluye el nombre anterior en ``previous`` y el propuesto en ``host``.
El Gateway contrasta el certificado anunciado por el Servidor con el del
nuevo destino antes de usar allí su certificado de cliente.

Las acciones ``status``, ``confirm`` y ``cancel`` permiten al mismo Gateway
consultar y terminar esa operación aunque haya cambiado el emisor de
identidad. El estado ``applied`` indica que el Servidor espera la
confirmación del Gateway. El cambio termina con ``confirmed``. Si la
recuperación no se completa, se conserva la solicitud para reanudarla.

Accesos de MQTT externo
-----------------------

El visor consulta ``POST /api/integrations/mqtt/preview`` con un objeto JSON
que solo contiene ``name``, de 1 a 64 caracteres. El Gateway verifica la
sesión, el origen, el token CSRF y los permisos de consulta, configuración
y gestión de credenciales. El Servidor recibe la petición en
``POST /api/v1/external-mqtt/preview`` y devuelve ``client_id`` sin reservarlo.

Al crear el acceso, ``POST /api/integrations/mqtt/clients`` admite ``name``,
``read_points``, ``write_points`` y el campo opcional ``expected_client_id``.
Cada lista admite hasta 256 claves de 32 dígitos hexadecimales en minúsculas.
Se exige al menos un punto y se rechazan las repeticiones. Solo un administrador
puede autorizar escrituras. Al omitir ``expected_client_id``, como hace el visor 1.1.0,
se conservan el identificador y los temas del formato anterior. Al confirmar
el ID previsto se asignan los temas breves. Si el identificador ya está ocupado,
``POST /api/v1/external-mqtt/clients`` responde con 409 y el código
``external_mqtt_client_id_changed``. Se vuelve a consultar el identificador.
La contraseña se devuelve una sola vez al crear el acceso.

En ``GET /api/integrations/mqtt`` y ``GET /api/v1/external-mqtt/status``,
cada cliente visible incluye ``topics`` por clave de punto y ``filters``
para las suscripciones generales. Cada lectura dispone de ``data`` y cada
escritura de ``set`` y ``result``. Las lecturas con temas breves añaden
``node_filter`` y ``variable_filter``. Se usan las rutas devueltas por el Servidor,
también en los accesos anteriores. El nombre visible del nodo puede cambiar.

Conexión de asistentes por MCP
------------------------------

En ``GET /api/integrations/mcp``, ``resource`` identifica el servicio MCP.
El campo opcional ``viewer_origin`` indica el origen HTTPS del visor que
el Servidor tiene registrado para la autorización. Si es ``null``, no hay
un destino confirmado. Las versiones anteriores pueden omitir el campo.
El visor compara el valor disponible con ``configured_origin`` al abrir
la integración y después de confirmar un cambio de dirección.

Con el permiso de gestión de accesos, el visor consulta una solicitud
mediante ``POST /api/integrations/mcp/preview``. El cuerpo contiene solo
``request_id``. La solicitud no otorga permisos. Caduca a los diez minutos.
La autorización usa ``POST /api/integrations/mcp/connect`` con los puntos
de lectura y escritura y el permiso de histórico. El campo ``mode``
distingue tres recorridos.

* ``direct`` consume la solicitud de la cuenta actual y devuelve
  ``authorization_url`` para continuar en el emisor configurado.
* ``manual`` recibe ``name``, ``redirect_uri`` y, si se delega el acceso,
  ``subject``. Devuelve el identificador de la aplicación.
* ``agent`` recibe ``name`` y entrega una sola vez ``client_secret``.

La API privada usa esas mismas operaciones bajo ``/api/v1/external-mcp``.
``client_id`` identifica la concesión y ``oauth_client_id`` la aplicación.
Se conserva ``/clients`` para autorizar una aplicación ya registrada.
``last_used_at`` se actualiza al atender una operación. La baja de una
concesión no revoca las de otras cuentas.

Alcance de la exportación
-------------------------

Se excluyen las rutas que la aplicación oculta del esquema. Para una ruta
con varios métodos que comparten ``operationId``, la copia documental
añade el método al identificador y conserva el valor emitido por FastAPI
en ``x-fastapi-operation-id``. Se mantiene el método y la ruta originales.
En las rutas del Gateway ``/realms/modulinkr/{tail}`` y ``/resources/{tail}``,
el controlador lee la ruta completa. La copia documental declara
``tail`` como parámetro de ruta. Puede abarcar varios segmentos.

El esquema por sí solo no acredita que una cuenta pueda ejecutar la
operación ni que un equipo haya aplicado un cambio.
