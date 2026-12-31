Referencia técnica de ModuLinkr
===============================

.. include:: versions.inc

**Edición** |edition|

El nodo recoge medidas y ejecuta órdenes Modbus. El Gateway valida las tramas,
conserva los datos locales y atiende al visor. El Servidor recibe datos por
MQTT y controla el acceso a los recursos del despliegue.

.. toctree::
   :maxdepth: 1

   python
   firmware
   typescript
   http

Seguimiento de una escritura Modbus
-----------------------------------

1. El visor obtiene las acciones con ``GET /api/comandos/nodos/{origin}``.
   Cada `CatalogAction <typescript/types/control-api.CatalogAction.html>`__
   identifica la acción declarada para un dispositivo.
2. En la `operación POST del Gateway <gateway.html#comandos>`__ se envían
   ``device``, ``action`` y ``value``. El controlador requiere la cabecera
   ``X-Modulinkr-Command`` con valor ``1``. Si la identidad del equipo o la
   definición de la acción han cambiado, se devuelve 409 y se revisa el
   catálogo. El resultado ``queued`` con un identificador confirma el
   registro de la petición en la cola local.
3. :py:func:`modbus_command.encode_request` codifica la orden. El nodo
   la interpreta como `writecmd::Request <cpp/structwritecmd_1_1_request.html>`__.
   La aceptación por el nodo, la respuesta del bus y la lectura posterior
   son observaciones distintas.
4. Si el envío se interrumpe, ``controlFetch`` distingue un resultado
   ambiguo de una consulta fallida. Antes de repetir una escritura se
   comprueba el historial de operaciones del equipo.

Índices generados
-----------------

* :ref:`py-modindex` y :ref:`genindex`
* `Clases, estructuras y cabeceras de firmware <cpp/index.html>`__
* `Tipos y funciones del visor <typescript/index.html>`__
* :doc:`gateway` y :doc:`server` por método y ruta HTTP
