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

El objeto ``app`` de ``gateway/pi-web/web_service.py`` agrupa autenticación,
puesta en servicio y operaciones del visor. Las rutas protegidas comprueban
la sesión y los permisos vigentes. Una respuesta 401 exige recuperar la
sesión. Una respuesta 403 puede indicar falta de permiso o un origen de
solicitud no admitido. Se consulta el campo ``detail`` y el contrato de la
operación. El equipo no ofrece una ruta pública para descargar el esquema.

Servidor
--------

``server/api/app.py`` registra los controladores de ``/api/v1``. El acceso
al esquema en el servicio requiere autenticación. La autorización del
equipo y la del usuario se comprueban por separado cuando la operación
requiere ambas. Los errores se identifican mediante ``error.code``.
La validación de parámetros puede devolver 422 con ``request_invalid``.
Un error interno sin tratamiento específico se comunica como 503 con
``service_unavailable``.

Alcance de la exportación
-------------------------

Se excluyen las rutas que la aplicación oculta del esquema. Para una ruta
con varios métodos que comparten ``operationId``, la copia documental
añade el método al identificador y conserva el valor emitido por FastAPI
en ``x-fastapi-operation-id``. Se mantiene el método y la ruta originales.
El esquema por sí solo no acredita que una cuenta pueda ejecutar la
operación ni que un equipo haya aplicado un cambio.
