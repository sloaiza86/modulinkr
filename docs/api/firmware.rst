Firmware de nodo y radio
========================

El `índice de Doxygen <cpp/index.html>`__ recoge las declaraciones públicas
de las cabeceras de nodo, los límites del enlace de radio y los contratos
compartidos. Se consulta por `archivo <cpp/files.html>`__ cuando un nombre
aparece en más de un equipo.

Los puntos de entrada de Arduino son ``setup()`` y ``loop()``. El entorno
``atom-lite`` utiliza ``nodo/src/main.cpp`` y el puente de mantenimiento
``rak-bridge`` utiliza ``nodo/src/rak_bridge.cpp``. La radio del Gateway
utiliza ``gateway/lora-radio/src/main.cpp`` en el entorno ``lora_radio_v3``.
Doxygen lee las cabeceras compartidas sin ejecutar la inicialización de
ninguna placa.

Enlace de radio y malla
-----------------------

En ``gateway/lora-radio/src/protocol.h`` se fija el intervalo de 13 a 242
bytes que admite el enlace USB de la radio. El Gateway valida el contenido
según el tipo de trama. En ``nodo/src/protocol.h`` se definen los tipos de
mensaje del nodo. El mismo espacio de nombres ``protocol`` se utiliza en
ambos equipos.

``Mesh::begin`` configura el identificador propio, el tiempo de espera de
las balizas, el umbral de señal y la política de retransmisión. El nodo
puede conservar un vecino en la tabla de diagnóstico aunque su RSSI quede
por debajo del mínimo para seleccionarlo como padre.

Bus Modbus
----------

En ``nodo/src/modbus.h``, ``ModbusRTU::begin`` recibe un puerto serie ya
inicializado y la velocidad con la que se abrió. El tiempo de espera
predeterminado es de 1000 ms. El resultado distingue la falta de respuesta
(``TIMEOUT``), el fallo de integridad (``CRC_ERROR``) y la excepción devuelta
por el dispositivo (``EXCEPTION``). Si vence el plazo de una escritura,
se comprueba el estado antes de considerar un nuevo envío.

``writecmd::decode`` valida el tamaño, el identificador y el formato de la
orden antes de utilizar ``Request``. Si devuelve ``false``, se descarta la
salida. El formato de la consola se comprueba con
``rawmodbus::validFrame``. Sus límites se corresponden con los de
:py:func:`modbus_raw.validate_request`.

Distribución de firmware
------------------------

``fwnet::decode`` recibe un bloque de bytes, su longitud y la función de
autenticación. Los campos de ``fwnet::Message`` con punteros se refieren al
bloque recibido, que debe permanecer disponible mientras se consultan.
Se utiliza el resultado solo si la función devuelve ``true``.
La validación del mensaje precede a la reserva o la instalación de la imagen.
El contrato del Gateway se consulta en :py:func:`firmware_network_wire.decode`.
