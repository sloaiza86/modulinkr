# Servicio del gateway

El servicio Python conecta la Módulo de radio LoRa por USB, el buffer SQLite y el broker MQTT. Genera ACK y beacons, registra actividad de la Red ModuLinkr y coordina operaciones remotas.

## Flujo de datos

Una recepción válida dirigida al gateway se comprueba y se acepta en el buffer antes de emitir el ACK. La publicación MQTT se encola sin bloquear el bucle de radio. El PUBACK marca las muestras correspondientes como publicadas en SQLite; no confirma la escritura del consumidor en PostgreSQL.

La identidad de muestra es `(origin, device_uid, boot_id, ts, seq)`. Las entregas duplicadas y los conflictos se distinguen mediante esa identidad y el contenido. El buffer es finito; sus límites y la conservación de muestras se describen en [`batch-format.md`](../../shared/protocol/batch-format.md).

El servicio también observa publicaciones celulares para registrar salida, capturas y recorridos. Esa observación permite utilizar rutas celulares para configuración y escrituras aun cuando la radio USB del gateway no esté disponible.

## Módulos

| Fuente | Responsabilidad |
| --- | --- |
| [`gateway_service.py`](gateway_service.py) | Bucle de radio, ACK, beacon, salud y coordinación |
| [`protocol.py`](protocol.py) | Radio 4.0, cabecera física, CRC, AES-CCM y cálculo de aire |
| [`buffer.py`](buffer.py), [`identity.py`](identity.py) | SQLite, identidad, conflictos, catálogo y estado local |
| [`mqtt_publisher.py`](mqtt_publisher.py) | Publicación y observación MQTT en `modulinkr/v2` |
| [`node_commands.py`](node_commands.py) | Escrituras Modbus, reintentos y resultados |
| [`mesh_config.py`](mesh_config.py) | Transferencias de configuración por salida celular |
| [`node_maintenance.py`](node_maintenance.py) | Reinicio y contadores por LoRa |
| [`firmware_campaigns.py`](firmware_campaigns.py), [`firmware_schedule.py`](firmware_schedule.py) | Campañas persistentes, horario, límites y avisos |
| [`firmware_network.py`](firmware_network.py), [`firmware_network_wire.py`](firmware_network_wire.py) | Difusión compartida, distribuidores, NB-IoT y reserva autenticada de radio |
| [`rak_firmware.py`](rak_firmware.py), [`rak_policy.json`](rak_policy.json) | Política y verificación de firmware del RAK |

Las utilidades `set_*.sh` modifican listas cerradas de ajustes operativos. Los valores sensibles se reciben por entrada estándar y se guardan fuera del repositorio. El visor consume el estado y las operaciones del servicio, pero se ejecuta en otro proceso.

## Radio y rutas

El módulo de radio LoRa entrega líneas de recepción con bytes, RSSI y SNR. El Pi emite `TX <hex>`, configura la radio y actualiza la OLED. El contrato serie está en [`frame-format.md`](../../shared/protocol/frame-format.md).

Un uplink dirigido al gateway actualiza el siguiente salto de retorno. Una trama oída para otro destinatario puede aportar actividad, pero no sustituye esa ruta. Los recorridos transportados por las muestras se conservan por origen y vía; no equivalen a una tabla universal de todos los caminos posibles.

Las escrituras priorizan LoRa y pueden pasar al Respaldo NB-IoT conservando la operación. La configuración utiliza su propio protocolo de transferencia, reparación y prueba tras reinicio. Firmware, configuración y mantenimiento tienen condiciones distintas de alcance y ocupación. Se consultan [`commands-format.md`](../../shared/protocol/commands-format.md) y [`mesh-configuration.md`](../../shared/protocol/mesh-configuration.md).

La ampliación de firmware utiliza originales comunes de 160 B y mapas persistentes. Los relays pueden servir una imagen verificada desde la partición receptora o desde la imagen activa confirmada. NB-IoT transporta órdenes, originales y resultados por el broker existente, incluso sin radio USB en el gateway; el coordinador y el archivo continúan en ese gateway. La reserva exclusiva requiere confirmación de todos los emisores conocidos y se libera ante falta de capacidad, fallo de almacenamiento o caducidad. El contrato y los límites de validación se describen en [`firmware-network.md`](../../shared/protocol/firmware-network.md).

## Configuración

Systemd carga `/etc/modulinkr/gateway.env`. El instalador deriva usuario, entorno Python y ruta del buffer. Los valores por defecto del código no acreditan los parámetros de una instalación.

| Ajuste | Valor por defecto del código o función |
| --- | --- |
| `MODULINKR_PORT`, `MODULINKR_BAUD` | `/dev/ttyUSB0`, 115200 |
| `MODULINKR_NETWORK_ID`, `MODULINKR_MAX_TTL` | 1 y 4 |
| `MODULINKR_BEACON_S` | 30 s |
| `MODULINKR_BUFFER_MAX` | 1000 entradas |
| `MODULINKR_DB` | Ruta SQLite; el instalador la deriva del usuario operativo |
| `MODULINKR_LORA_FREQ_HZ`, `MODULINKR_SF`, `MODULINKR_BW_KHZ` | 869525000 Hz, SF7 y 125 kHz |
| `MODULINKR_ACK_WINDOW_S` | 1 s de supresión de ACK duplicados |
| `MODULINKR_DUTY_PCT` | Presupuesto del 8 %; no es un limitador universal ni una certificación normativa |
| `MODULINKR_SEC_ENABLED`, `MODULINKR_SEC_KEY` | Habilitación de AES-CCM y clave compartida de red |
| `MODULINKR_MQTT_HOST`, `MODULINKR_MQTT_PORT` | Broker; host vacío desactiva MQTT, puerto por defecto 8883 |
| `MODULINKR_MQTT_USER`, `MODULINKR_MQTT_PASS` | Credenciales operativas |
| `MODULINKR_MQTT_TLS`, `MODULINKR_MQTT_CAFILE` | TLS y CA; sin archivo se usan las CA del sistema |
| `MODULINKR_MQTT_DRAIN_S`, `MODULINKR_MQTT_DRAIN_MAX` | Drenado cada 2 s, hasta 50 muestras |

Los parámetros completos se leen en los constructores de `gateway_service.py` y `mqtt_publisher.py`. Los temporizadores de nodos se definen por separado en su configuración.

## Acceso de administración y pantalla del Gateway

El acceso al visor y al asistente de instalación utiliza HTTPS en el puerto 443. En la instalación nativa se identifica la IPv4 principal de cada interfaz física con enlace. Se excluyen las interfaces virtuales y el punto de acceso de recuperación. Si se quiere limitar la selección, se define la lista de IPv4 de administración en [la configuración del instalador](installer/README.md). La aplicación comprueba la autoridad HTTPS y el origen de cada operación. El certificado debe cubrir todas las direcciones autorizadas. Una dirección que aparezca después por DHCP queda fuera de esa lista hasta que se actualicen la configuración y el certificado.

La pantalla de la radio muestra primero la dirección Ethernet que sigue activa y utiliza la de Wi-Fi si pierde el enlace por cable. Si desaparecen ambas, se indica la falta de conexión. En contenedores se consulta el inventario del anfitrión que registra el servicio BACnet. Si el inventario aún no está disponible, se conserva la dirección de instalación.

El recuento utiliza la instantánea del visor. Cada identificador del 1 al 254 cuenta una sola vez, aunque figure en el estado de los nodos, el catálogo y las vinculaciones de identidad. Si falta una clasificación de entrega, se pierde la observación o transcurren más de 35 s desde la muestra, se omite el recuento. El valor cero se reserva para un recuento comprobado.

## Instalación y supervisión

El [instalador](installer/README.md) prepara dependencias, entorno, archivos protegidos y unidades systemd. El [visor](../pi-web/README.md) se instala como componente separado y comparte el buffer configurado.

En una terminal del gateway (SSH o Termius) se consulta el servicio y sus registros:

```bash
sudo systemctl status modulinkr-gateway.service --no-pager
sudo journalctl -u modulinkr-gateway.service -n 100 --no-pager
```

[`wifi-recovery.md`](wifi-recovery.md) describe el servicio independiente de recuperación Wi-Fi. Las pruebas de [`tests/`](tests/) utilizan protocolos, SQLite y transportes simulados; su resultado no certifica una instalación ni los permisos reales del broker.


## Programación USB de la radio

Durante el [alta de la radio LoRa](../pi-web/README.md#alta-de-la-radio-lora) el [servicio de comunicaciones](setup_radio.py) atiende una sola petición de la sesión local. Interrumpe la lectura normal del puerto para comprobar la placa o programarla. Tras una escritura espera que la radio responda con la versión incluida en el Gateway. Una interrupción exige repetir la comprobación. El servicio nunca reanuda una escritura por su cuenta.

### Mantenimiento de una instalación activa

La radio LoRa permanece conectada al USB del Gateway durante su actualización. El visor inicia la operación mediante la API; no utiliza Web Serial del cliente para esta radio. El control privilegiado de [`radio_service.py`](radio_service.py) pausa y restaura únicamente modulinkr-gateway.service y arma una restauración de respaldo antes de detenerlo. [`install_radio_firmware.sh`](install_radio_firmware.sh) instala ese helper con propiedad root, una regla sudo acotada y esptool en el entorno del visor. El [procedimiento del visor](../pi-web/README.md#actualización-de-la-radio-desde-el-gateway) conserva los pasos de operación y sus límites. No se modifica la seguridad ni el formato de tramas de LoRa.
