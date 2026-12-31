# Arquitectura de ModuLinkr

Cada despliegue cuenta con una red de campo, [un único Gateway](docs/adr/014-single-gateway.md) y un Servidor dedicado a ese despliegue. En campo se interroga a cada dispositivo Modbus. El Gateway gestiona la radio, proporciona el visor y almacena trabajo pendiente. El Servidor recibe datos del despliegue y publica operaciones autorizadas a través de su API.

| Componente | Responsabilidad | Código |
|---|---|---|
| Nodo Atom | Adquirir, conservar y transmitir muestras. Ejecutar las órdenes dirigidas a sus dispositivos. | [Firmware del nodo](nodo/) |
| Radio LoRa | Recibir y transmitir tramas e intercambiarlas con el Gateway por USB. | [Firmware de radio](gateway/lora-radio/) |
| Servicio del Gateway | Interpretar tramas, gestionar la red y conservar entregas pendientes. | [Servicio](gateway/pi-service/) |
| Visor | Presentar la información y validar las operaciones solicitadas por cada cuenta. | [Aplicación y API del Gateway](gateway/pi-web/) |
| Consumidor del Servidor | Incorporar las muestras y los eventos al histórico. | [Consumidor](server/consumer/) |
| API del Servidor | Resolver consultas, permisos y operaciones centrales. | [API](server/api/) |

Se distingue la ruta física del mensaje de su identidad lógica. Una muestra puede llegar por dos caminos y una instrucción puede quedar pendiente después de que se acepte su solicitud.

La [descripción de los recorridos](docs/architecture/README.md) explica los puntos de confirmación y los límites de confianza. Los [contratos](shared/protocol/README.md) definen los campos de los mensajes. Los [registros de decisión](docs/adr/README.md) recogen las alternativas y sus consecuencias. Para consultar las firmas de funciones y operaciones HTTP se genera la [referencia de código](docs/api/README.md).
