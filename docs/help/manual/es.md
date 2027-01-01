# Manual de usuario de ModuLinkr

## 1. Empezar a usar ModuLinkr

Este manual parte de un Gateway y un Servidor ya activados. Las acciones disponibles dependen de la cuenta y de sus permisos.

[Completar la activación](../setup/es.md#chapter-11)

Abre la dirección HTTPS del Gateway e inicia sesión con tu cuenta y el segundo factor cuando se solicite. Si no reconoces el certificado, comprueba la dirección y su autoridad antes de introducir credenciales. Si olvidas la contraseña, usa el enlace de recuperación cuando esté disponible o pide ayuda al administrador. Si pierdes el segundo factor, usa los códigos personales de un solo uso guardados.

<!-- screen:manual-login | Pantalla de inicio de sesión del Gateway -->

<!-- screen:manual-overview | Resumen de red con equipos, comunicaciones y última lectura -->

Abre **Lirki** para consultar el manual o los datos a los que tienes acceso. Para cambiar la dirección IP o la red Wi-Fi, abre la configuración del Gateway. El cambio puede interrumpir la conexión.

### Obtener la primera lectura

1. Para obtener la primera lectura, prepara el nodo con todas las fuentes desconectadas, incluido el USB.
2. Monta el equipo del apartado [Añadir y configurar nodos](#chapter-6), el módem del apartado [Configurar LoRa y NB-IoT](#chapter-7) si usas un supernodo y cablea el bus y la alimentación del apartado [Añadir dispositivos Modbus](#chapter-8) sin dar tensión.
3. Después conecta el Atom por USB, configura el nodo y el catálogo, guarda los cambios y confirma el envío como indica el apartado [Añadir y configurar nodos](#chapter-6).
4. Comprueba la lectura en el detalle del nodo según el apartado [Consultar lecturas y realizar escrituras](#chapter-9).

### Vega Clara

Los ejemplos describen una instalación de riego ficticia llamada Vega Clara. El nodo 3, Sector A, tiene un dispositivo Modbus con dirección 1. Sus lecturas de ejemplo son temperatura de 21,5 °C, humedad del suelo del 32 % y presión de 2,4 bar. La temperatura procede del valor bruto 215 con escala 0,1.

<!-- screen:manual-reading | Lecturas del nodo 3 en el sector A de Vega Clara | Sector A · Nodo 3 · Temperatura · 21,5 °C -->

El nodo 8, Estación meteorológica, mide un viento de 6,4 m/s. El histórico de ejemplo abarca del 14 al 20 de diciembre de 2026 y termina el día 20 a las 10:30 CET. La alarma por encima de 6 m/s ilustra el procedimiento y no es una recomendación de umbral.

[Usar Lirki](#chapter-21)

## 2. Supervisar la red

En [**Resumen de red**](/?screen=overview) consulta el estado de Gateway, nodos y comunicaciones. Para revisar un equipo pulsa **Ver detalle** en su tarjeta. La tarjeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server) abre **Estado del sistema**. La del nodo abre el detalle con **Resumen**, **Actividad** y **Diagnóstico**. Los contadores son informativos.

En la tarjeta del Gateway o del Servidor, selecciona el indicador que quieras consultar. Toca la línea o sitúa el puntero sobre ella para consultar la hora y el valor con su unidad. Una interrupción indica que faltan muestras. Un punto aislado representa una única lectura. Para examinar un pico, amplía la gráfica y elige el periodo.

Una comunicación reciente no demuestra que todas las lecturas sean válidas. Para revisar su estado consulta el detalle del nodo según el apartado [Consultar lecturas y realizar escrituras](#chapter-9) y, para conocer la fecha de captura, [**Datos históricos**](/?screen=visualization) en el apartado [Consultar datos históricos](#chapter-10). Si todavía no hay nodos, añade uno como indica el apartado [Añadir y configurar nodos](#chapter-6).

### Localizar un nodo

Para localizar Sector A, escribe su nombre en **Buscar nodo**. Comprueba el intervalo de nodos mostrado y usa la paginación si hay más. Para comparar la evolución, elige el periodo del gráfico de la tarjeta. Si faltan nodos, borra la búsqueda y selecciona **Tipo de escritura** para quitar el filtro de escritura. Para abrir el detalle de Sector A, pulsa la flecha de su tarjeta.

- [Consultar la topología y el mapa](#chapter-3)
- [Consultar el diagnóstico y las operaciones](#chapter-18)

## 3. Consultar la topología y el mapa

Abre [**Topología**](/?screen=topology) para ver los equipos y las rutas de entrega observadas. Seleccionar un equipo centra el gráfico en él. La actividad se consulta en el detalle del nodo, como indica el apartado [Consultar lecturas y realizar escrituras](#chapter-9).

En el móvil, cada tarjeta muestra el nombre del equipo y, debajo, el tipo y el número. Si el nombre aparece cortado, toca la tarjeta para ver el nombre completo y la ruta. Si el equipo no tiene nombre propio, solo aparece el tipo con su número.

<!-- screen:manual-topology | Enlaces de radio entre el Gateway y los nodos de Vega Clara | 2 · Nodos con entrega disponible · 2 · Vía Gateway · 0 · Vía NB-IoT -->

### Localizar los nodos en el mapa

Abre [**Mapa de nodos**](/?screen=locations) para localizar nodos por nombre o ID mediante **Buscar nodo**. Solo aparecen los que tienen posición disponible. Una ubicación fija o última conocida no equivale a una posición GPS reciente. Cuando se muestre la fecha de captura, compruébala antes de interpretar la posición.

- [Supervisar la red](#chapter-2)

## 4. Configurar el Gateway

> **Importante**
>
> Antes de cambiar una dirección, anota la actual, revisa el certificado y el origen de acceso registrados y prepara una vía alternativa de recuperación. Si usas Docker Compose, la interfaz de red se administra en el anfitrión.

Con permisos de configuración, abre [**Configuración**](/?screen=settings&section=home). En [**Wi-Fi**](/?screen=settings&section=wifi) selecciona una red y pulsa **Conectar**. Para IP o DNS de Wi-Fi o [**Ethernet**](/?screen=settings&section=ethernet) abre **Parámetros de red**, ajusta los datos y pulsa **Aplicar configuración**. Si Ethernet está desconectada, pulsa **Guardar configuración**. El perfil se conserva.

<!-- screen:manual-ethernet | Estado de la interfaz Ethernet | eth0 · Conectada · Dirección IPv4 · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Red Wi-Fi actual y redes disponibles | Conectada · Vega Clara · wlan0 · WPA2 · Dirección IPv4 · 192.0.2.42/24 -->

Cuando se solicite, vuelve a abrir el Gateway en la dirección indicada y pulsa **Conservar conexión** antes de 120 segundos. Si no se confirma a tiempo, espera la reversión automática e intenta la dirección anterior. Comprueba el inicio de sesión, la radio y la conexión al Servidor.

### Configurar el proxy

El [**Proxy**](/?screen=settings&section=proxy) se configura por separado. Elige **Modo de conexión**, usa **Probar conexión** y después **Guardar**.

- [Configurar la seguridad y los certificados](#chapter-14)

## 5. Administrar el Servidor

En [**Configuración**](/?screen=settings&section=home), abre [**Servidor**](/?screen=settings&section=server). Comprueba el destino y el estado de cada conexión. El Gateway envía las lecturas por MQTT interno y consulta los datos históricos mediante la API. Una lectura visible en el Gateway puede estar pendiente de guardarse en el Servidor.

### Comprobar la conexión MQTT

Abre [**MQTT interno**](/?screen=settings&section=mqtt). Comprueba el nombre del equipo en **Servidor** y el valor de **Puerto**. Usa los datos del servicio interno de tu instalación. Los accesos de MQTT externo sirven para conectar a otros clientes.

Pulsa **Probar conexión**. El botón indica que la prueba está en curso. Espera el resultado. La prueba no guarda los cambios. Si funciona y quieres conservar el nuevo destino, pulsa **Guardar conexión**. Si falla, revisa la dirección y el certificado antes de repetir la prueba.

### Comprobar el acceso al histórico

Abre [**API del histórico**](/?screen=settings&section=database). En **URL de la API**, comprueba la dirección HTTPS del Servidor. Puedes incluir la ruta `/api/v1`. No introduzcas aquí una dirección de PostgreSQL.

Pulsa **Probar conexión**. El botón indica que la prueba está en curso. Espera el resultado. La prueba no guarda los cambios. Si funciona y quieres conservar el nuevo destino, pulsa **Guardar conexión**. Si falla, revisa la dirección y el certificado antes de repetir la prueba.

### Estado del sistema

En [**Resumen de red**](/?screen=overview) pulsa **Ver detalle** en la tarjeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server) para abrir **Estado del sistema**.

<!-- screen:manual-system | Recursos del Gateway y estado de sus servicios | Gateway · Recursos · CPU · 24,5 % · Memoria · 29 % -->

El recuento distingue fallos, servicios principales desactivados y servicios sin datos. Omite los servicios opcionales desactivados. BACnet/IP se muestra en el Gateway. MQTT externo, PostgreSQL de solo lectura y MCP se muestran en el Servidor cuando sus estados están disponibles. Si faltan datos actuales, revisa la fecha, la red y el certificado.

**Cambiar la dirección del visor**

En la ficha del Gateway, **Dirección de acceso** indica la dirección con la que abriste el visor. **Dirección configurada** muestra la que se usa para iniciar sesión. Solo un administrador puede cambiarla. El cambio no modifica la IP local ni el nombre del Gateway.

> Antes de empezar, comprueba que el nombre nuevo ya dirige al mismo Gateway y que el certificado es válido para ese nombre. ModuLinkr no configura el DNS, el túnel ni el certificado.

1. Pulsa **Cambiar dirección** y escribe la dirección HTTPS nueva, sin rutas ni parámetros.
2. Pulsa **Comprobar dirección**. Espera a que ModuLinkr confirme que la dirección corresponde a este Gateway.
3. Pulsa **Abrir nueva dirección** e inicia sesión con la misma cuenta de administrador que usaste para solicitar el cambio. Comprueba que ves el mismo Gateway y los mismos nodos.
4. En la sesión nueva, pulsa **Confirmar cambio**. La dirección anterior se conserva hasta que confirmes.

Si cierras el visor, vuelve a la ficha del Gateway y pulsa **Revisar cambio**. Puedes completar la operación desde la dirección nueva o pulsar **Cancelar cambio** para conservar la anterior.

Si el certificado no es válido, aparece otro Gateway o no puedes iniciar sesión, detente. Conserva el acceso anterior y revisa el destino y el certificado antes de repetir la comprobación.

- [Consultar el diagnóstico y las operaciones](#chapter-18)
- [Crear y restaurar copias de seguridad](#chapter-17)

## 6. Añadir y configurar nodos

El nodo utiliza Atom Lite y una base Atom DTU LoRaWAN. Elige la referencia regional y una antena para la banda del lugar de uso. La radio del Gateway, la base y sus antenas deben admitir la misma frecuencia según la normativa local. M5Stack ofrece referencias regionales como A152-EU868, A152-US915 y A152-CN470. El supernodo añade NB-IoT 2 Unit, SIM, antena celular y cable Grove. Comprueba los modelos y la revisión física antes del montaje.

> **Importante**
>
> Antes de seleccionar, dar de alta o recuperar un equipo, lee la referencia impresa en la radio LoRa y en la base LoRa del nodo. Comprueba en la etiqueta o ficha del fabricante que cada radio y su antena admiten la banda elegida.

EU868 requiere una radio LoRa HF y CN470 una radio LoRa LF. En AS923, comprueba la variante regional y la referencia de la base. Si la referencia es ilegible o la banda no coincide, detén el proceso hasta identificar el equipo y la antena.

La confirmación solo indica que la radio aceptó los parámetros: no identifica la antena ni demuestra que la variante física sea correcta. Una pérdida de enlace en servicio no demuestra por sí sola una incompatibilidad.

El [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) incorpora ESP32-PICO-D4. La [Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) es la base A152-EU868, con RS-485 y banda de 863 a 870 MHz. La implementación de ModuLinkr requiere una revisión con radio RAK3172-E basada en STM32WLE5. Confirma la referencia antes de adquirirla. La base anterior LoRaWAN868 con ASR6501 no es equivalente. Usa una antena adecuada para la banda. La [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) del supernodo incorpora el módem SIM7028. El Atom y el RAK tienen firmwares independientes. Durante el alta se comprueba la radio y puede prepararse la versión admitida.

Las ilustraciones y los pasos de montaje, cableado y preparación de la radio usan A152-EU868 como ejemplo. En otra variante, comprueba su esquema, bornes, alimentación, polaridad y compatibilidad con el firmware antes de usarla o actualizar la radio. Elegir una región no acredita esa compatibilidad.

<!-- figure:08 | Atom Lite, base y antena del nodo; módem, SIM y antena celular adicionales del supernodo -->

Con el conjunto sin alimentación, alinea los conectores del Atom Lite con los de la base DTU y acóplalos siguiendo la forma de los conectores, sin forzarlos. Conecta la antena LoRa adecuada a la base antes de alimentarla.

<!-- figure:09 | Acoplamiento del Atom Lite a la base DTU según la orientación de sus conectores -->
<!-- figure:10 | Antena LoRa fijada a la base del nodo -->

Si es un supernodo, prepara ahora el módem del apartado [Configurar LoRa y NB-IoT](#chapter-7). Después cablea el bus y la alimentación según la parte física del apartado [Añadir dispositivos Modbus](#chapter-8), con todas las fuentes desconectadas. Vuelve a esta sección para dar de alta el nodo por USB. No alimentes todavía el conjunto.

### Dar de alta por USB

1. Abre el Gateway en Chrome o Edge en el ordenador. El USB alimenta el Atom y su base. Desconecta la fuente externa de la base antes de conectar el USB y mantenla desconectada mientras lo uses. Conecta el Atom al ordenador con un cable USB de datos. Deja la radio LoRa conectada al Gateway.

<!-- figure:14 | USB de datos del Atom conectado al ordenador que ejecuta el navegador -->

2. En [**Configuración**](/?screen=settings&section=home) abre [**Nodos**](/?screen=settings&section=nodes), selecciona **Añadir nodo** y pulsa **Seleccionar nodo por USB**.
3. En el navegador selecciona y autoriza el puerto del Atom. Si ya tiene configuración, el asistente ofrece **Editar configuración** o **Configurar como nuevo**. Conserva la existente si quieres editarla. Un Atom nuevo sin identidad puede seleccionarse para su primera preparación.

<!-- screen:manual-node-usb | Pantalla de alta de nodo con la opción de selección por USB -->

4. Revisa **Identidad**, asigna un número disponible y configura **Comunicaciones**. En **Modbus** añade el dispositivo y la lectura según el apartado [Añadir dispositivos Modbus](#chapter-8). Guarda el dispositivo en el borrador.
5. En **Revisar y guardar** elige **Guardar configuración**. En la confirmación, revisa el destino y el aviso sobre la preparación del Atom o la actualización del RAK. Confirma con **Guardar configuración**. Mantén el USB de datos conectado hasta que se confirme el guardado.

Si se pierde la conexión o el envío queda pendiente de confirmación, vuelve a conectar el mismo nodo por USB y pulsa **Leer configuración**. Compara los ajustes del nodo con los que querías guardar. Repite el envío solo si compruebas que los cambios no se aplicaron.

Si el nodo aplicó los cambios y solo falta confirmar la copia, no vuelvas a enviarlos. El Gateway reintenta la confirmación. Con el firmware de nodo 1.1.0 y una clave de recuperación activa, puede confirmar a distancia la recepción de una copia ya registrada. Si sigue pendiente, vuelve a conectar el mismo nodo por USB y pulsa **Leer configuración**. En versiones anteriores puede ser necesario este paso.

Si el nodo rechaza un nuevo envío porque no tiene espacio para proteger la copia pendiente, resuelve primero esa copia por USB. Para comparar todo el contenido, incluidas las credenciales, también necesitas una lectura por USB. La confirmación remota solo acredita la recepción de la copia.

Cuando se confirme el guardado, desconecta el cable USB de datos del ordenador. Alimenta el nodo solo por la vía elegida en el apartado [Añadir dispositivos Modbus](#chapter-8). En la A152-EU868, si usas el puerto USB-C del Atom Lite, conecta una fuente de 5 V y no conectes otra fuente a la entrada de alimentación de la base. Si usas la entrada de la base, deja desconectado el USB del Atom. Alimenta por separado el dispositivo Modbus con la tensión y polaridad indicadas por su fabricante. Abre el detalle del nodo y comprueba la lectura según el apartado [Consultar lecturas y realizar escrituras](#chapter-9).

Para editar un nodo existente, abre [**Configuración**](/?screen=settings&section=home), [**Nodos**](/?screen=settings&section=nodes) y [**Editar nodo**](/?screen=settings&section=nodes&tab=edit), selecciona **Por USB** y pulsa **Leer configuración** antes de modificarlo.

### Leer y enviar la configuración por red

En **Vía de conexión**, elige **Por red (LoRa o NB-IoT)**, selecciona el nodo y pulsa **Leer configuración**. Mientras aparece **Estableciendo comunicación con el nodo**, el Gateway selecciona la vía. El avance indica la tecnología utilizada en cuanto se conoce.

Pulsa **Cerrar** para salir del editor y seguir trabajando. La lectura continúa en el Gateway. Solo puedes usar **Cancelar** si la lectura por LoRa sigue en cola y admite cancelación. Para retomar el seguimiento, pulsa **Ver avance** en la ficha del nodo o en el editor.

Cuando llegue el aviso, abre la campana y pulsa **Ver nodo** y luego **Abrir configuración leída**. También puedes recuperar el resultado desde **Seleccionar nodo**, incluso después de volver a iniciar sesión. No se inicia otra lectura. Si hay cambios sin guardar, se conserva el borrador. Guárdalo o descártalo antes de abrir el resultado. La lectura por red omite las credenciales.

Tras el envío, comprueba en la ficha del nodo la fecha, la hora, la vía y el identificador de la operación. **Pendiente** indica que el Gateway espera al nodo y **Enviando**, que la transferencia está en curso. Solo **Configuración aplicada** confirma que el nodo aplicó los cambios. Si hay un rechazo, revisa el motivo y la acción indicada.

Si aparece **Sin confirmar**, consulta la operación original en la ficha o desde el aviso de la campana. La consulta no repite la orden. Si sigues sin respuesta, lee la configuración y compara los valores antes de decidir si debes volver a enviarla.

Tras la lectura, abre **Comunicaciones**. Si el cifrado está activo, **Clave de red** muestra **Sin cambios**. Para cambiar la clave, abre [**Red LoRa**](/?screen=settings&section=mesh) y elige **Programar cambio coordinado**.

En **NB-IoT del supernodo**, deja **Usuario APN** y **Contraseña APN** en blanco para conservar sus valores. El nodo almacena ambos datos, pero los omite al responder por red. Ver los campos vacíos es normal. Para enviar valores nuevos necesitas una conexión protegida. Para borrarlos, conecta el nodo por USB.

Una configuración local guardada en el borrador aún no está aplicada al nodo. Comprueba el resultado y la sincronización con el Servidor. No sustituyas su identidad sin revisar el destino.

### Interpretar el LED del Atom Lite

Observa el LED del Atom Lite en el nodo o el supernodo. Si se mantiene encendido en verde, amarillo o cian, hay una confirmación reciente. Si alterna un segundo encendido y otro apagado en uno de esos colores, falta esa confirmación.

<!-- figure:24 | Ubicación del LED de estado del Atom Lite en el nodo y el supernodo -->

- **Blanco.** El equipo está arrancando.
- **Azul intermitente.** El equipo espera a que se sincronice la hora o busca una vía de envío. Si sigue parpadeando, comprueba el enlace LoRa y, en un supernodo, el registro en la red NB-IoT.
- **Verde.** El equipo envía por LoRa. Con la luz fija, el Gateway ha confirmado la recepción.
- **Amarillo.** El nodo envía a través de un supernodo. La luz fija indica que el supernodo ha aceptado la muestra para reenviarla. Esta señal no confirma que la muestra haya llegado al Servidor.
- **Cian.** En un supernodo, la luz fija indica que el broker MQTT ha confirmado la publicación por NB-IoT.
- **Rojo fijo.** El equipo carece de una configuración válida o un fallo impide iniciar la comunicación. Comprueba la configuración y la radio.
- **Rojo con parpadeo lento.** El equipo ha agotado los intentos de conexión y sigue sin una vía de envío. Comprueba la cobertura y el enlace LoRa o el registro NB-IoT, según el equipo.
- **Dos destellos rojos rápidos cada 6 segundos.** Aparecen sobre la indicación normal y señalan al menos tres ciclos Modbus consecutivos con fallos. Revisa el bus y el dispositivo.
- **Violeta con parpadeo rápido.** El equipo está recibiendo firmware. Mantén la alimentación.
- **Violeta fijo.** El equipo puede estar preparando la radio RAK o instalando el firmware antes de reiniciarse. Mantén la alimentación.

Si la incidencia persiste, consulta el diagnóstico por USB del apartado [Consultar el diagnóstico y las operaciones](#chapter-18).

- [Configurar LoRa y NB-IoT](#chapter-7)
- [Añadir dispositivos Modbus](#chapter-8)

## 7. Configurar LoRa y NB-IoT

El nombre comercial de la base incluye LoRaWAN. ModuLinkr usa LoRa P2P y no requiere infraestructura LoRaWAN. **Actuar como repetidor** retransmite por LoRa y no requiere módem. **Ofrecer conexión móvil a nodos vecinos** usa la conexión NB-IoT de un supernodo para nodos vecinos. Los parámetros compartidos se gestionan en [**Red LoRa**](/?screen=settings&section=mesh). Estos ajustes se eligen en **Comunicaciones** durante el alta del nodo, después de montar el equipo.

En **Red LoRa**, elige **Región** y ajusta **Frecuencia (Hz)** según el lugar de uso y la normativa local. La frecuencia debe ser la misma en el Gateway y los nodos y estar dentro de la banda de sus radios y antenas. El selector ofrece EU868, US915, CN470 y AS923. Elegir una opción no verifica la compatibilidad física.

**Preparar el módem NB-IoT**

Se necesita una nano-SIM del operador con NB-IoT activo que esté lista al encender el equipo, sin solicitar el PIN. El firmware no lo introduce, por lo que la conexión NB-IoT no llega a configurar el APN ni a registrarse si la tarjeta lo solicita. Consulta con el operador cómo preparar la tarjeta antes del montaje.

El [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B incorpora el SIM7028. Antes de abrirlo, desconecta la alimentación y el cable Grove.

1. En la cara trasera identificada por la etiqueta, retira los tres tornillos con la llave Allen suministrada y levanta la tapa con cuidado.
2. Al abrir se ve el reverso de la placa. Sácala con cuidado y dale la vuelta para acceder al lector interior. Mantén conectado el cable fino de antena, sin tirar de él ni tensarlo.
3. Desliza la presilla metálica en la dirección marcada OPEN y levántala.
4. Apoya la nano-SIM con sus contactos hacia los del lector, haciendo coincidir la esquina recortada con la forma del alojamiento.
5. Baja la presilla y deslízala hacia LOCK. Si tu revisión es diferente, comprueba sus marcas.
6. Vuelve a girar la placa y colócala en su posición original sin pinzar el cable. Coloca la tapa y fija los tres tornillos.

<!-- figure:11 | Tapa trasera del U111-B con tres tornillos, giro de la placa, lector interior, presilla OPEN/LOCK y nano-SIM -->

7. Una vez cerrado el módem, conecta la antena celular exterior al conector SMA del U111-B.

<!-- figure:12 | Antena celular exterior conectada al conector SMA del U111-B cerrado -->

8. Conecta el cable Grove entre el módem y el puerto Grove del Atom Lite. El puerto Grove de la base DTU tiene otras señales y no es intercambiable. Si hay dudas, contrasta las marcas y la revisión física.

En los modelos indicados, el puerto Grove del Atom Lite expone GPIO 26 y 32. El de la base DTU expone GPIO 25 y 21. El Atom recibe datos del módem por GPIO 32 y envía al módem por GPIO 26. Comprueba las señales y la revisión antes de conectar.

<!-- figure:13 | Cable Grove entre NB-IoT 2 Unit y el puerto del Atom Lite, diferenciado del puerto de la base -->

Con el módem cerrado y todas las fuentes desconectadas, sigue el cableado del apartado [Añadir dispositivos Modbus](#chapter-8) sin alimentar el conjunto.

### Configurar la red LoRa

[Obtener el código de configuración](../setup/es.md#chapter-4)

Antes de dar de alta el nodo, comprueba que la región y la frecuencia coinciden con las del Gateway.

En [**Red LoRa**](/?screen=settings&section=mesh), bajo **Parámetros compartidos**, comprueba la región, la frecuencia en MHz y el número de nodos. La frecuencia se edita en Hz. Mientras editas, **En uso** sigue mostrando los valores aplicados.

Revisa el aviso antes de elegir **Guardar solo en el Gateway** o **Programar cambio coordinado**. Si cambias solo el Gateway, los nodos pueden perder la conexión. El cambio coordinado solo está disponible dentro de la misma región.

### Configurar el supernodo

Durante el alta por USB del apartado [Añadir y configurar nodos](#chapter-6), en **Identidad** elige **Tipo**, después **Nodo** o **Supernodo (con NB-IoT)**. Configura los canales en **Comunicaciones**.

En **Comunicaciones**, dentro de **NB-IoT del supernodo**, introduce en **APN** el valor proporcionado por el operador, con un máximo de 32 bytes. Si el operador exige autenticación, comprueba con él que ya esté configurada en la SIM o el módem. **Usuario APN** y **Contraseña APN** no desbloquean la SIM ni sustituyen en el módem la autenticación configurada por el operador. Después del guardado del apartado [Añadir y configurar nodos](#chapter-6), comprueba el registro celular y la conexión MQTT y confirma que una muestra nueva llegó al Servidor. La cobertura por sí sola no acredita la entrega. No compartas credenciales.

- [Añadir y configurar nodos](#chapter-6)
- [Añadir dispositivos Modbus](#chapter-8)

## 8. Añadir dispositivos Modbus

Identifica el modelo y la revisión de la base y del dispositivo de campo. Desconecta todas las fuentes, incluido el USB, y comprueba que no haya tensión. Consulta las marcas de cada equipo y su documentación. En la base A152-EU868 verás `485B`, `485A`, `9-24V` y `GND`. No identifiques los bornes solo por la posición en el dibujo o el color de los cables.

Las figuras y el cableado de este artículo corresponden a la A152-EU868. Para otra revisión, consulta su esquema y especificaciones antes de conectar o alimentar.

Con el Atom Lite arriba y las entradas de cable hacia ti, los tornillos quedan debajo. Mantén la bornera suelta en esa posición al comparar los bornes con las marcas de la base. Si la giras para dejar los tornillos arriba, el orden se ve invertido.

> **Importante**
>
> Comprueba por separado la tensión y polaridad admitidas por cada equipo. Nunca apliques tensión de campo a A, B, USB ni Grove.

<!-- figure:15 | Entradas de la bornera naranja de cuatro polos, identificadas por las marcas de la base -->

### Conectar el bus

1. Comprueba en los esquemas de ambos equipos qué bornes corresponden al par de datos. Las denominaciones A y B pueden variar según el fabricante. Además del par, el bus Modbus de dos hilos necesita un tercer conductor para el común de señal. En la A152-EU868 corresponde a `GND`.
2. Con la bornera suelta y sin tensión, introduce cada conductor del par de datos en su borne y aprieta los tornillos sin dejar hilos de cobre sueltos.

<!-- figure:16 | Preparación del par A/B y apriete visto desde abajo, sin girar la bornera -->

Identifica el común en el esquema de la sonda antes de conectarla. Si la ficha solo indica A y B y no aclara la referencia, detente y consulta al fabricante.

- Si hay un conductor `COM` independiente, úsalo como común del bus. Si el puerto RS-485 está aislado, conserva el aislamiento entre ese común y la alimentación.
- En una sonda de cuatro hilos, utiliza el retorno de alimentación como común solo si lo especifica el fabricante. Si el esquema ya prevé una conexión común entre los equipos, comprueba su recorrido y no la dupliques.

Conecta el par y el común a la sonda según su esquema. Las figuras muestran el bus ya conectado. Por ahora, deja libre el extremo del común que va al nodo.

<!-- figure:20 | Ejemplo de sonda de temperatura con alimentación propia y común de señal separado -->
<!-- figure:20B | Sonda de temperatura de cuatro hilos. Esta conexión solo se aplica si el fabricante indica que el negativo de alimentación de la sonda también sirve como común del bus. -->

3. Con todo sin tensión, elige solo una de las siguientes opciones y prepara sus conexiones sin conectar todavía ninguna fuente.

   - Si vas a alimentar el Atom Lite con 5 V por USB-C, lleva el común del bus a `GND` y deja libre `9-24V`. No conectes una fuente a la entrada de la base.
   - Si vas a alimentar el nodo por la base, deja el USB desconectado. Lleva el conductor positivo de la fuente del nodo a `9-24V`. El negativo de esa fuente y el común del bus comparten `GND`. Usa un conector de derivación externo con tres entradas unidas eléctricamente, adecuado para los conductores y la corriente prevista. Conecta un cable corto desde `GND` a una entrada, el negativo de la fuente del nodo a otra y el común del bus a la tercera. Coloca un solo conductor por borne y por entrada.

   Prepara por separado la alimentación del dispositivo Modbus con la tensión y la polaridad que indique su fabricante. En los ejemplos con `COM` independiente, el negativo de la fuente de la sonda queda fuera de la derivación del nodo. Mantén todas las fuentes desconectadas.

<!-- figure:18 | Conexión del común a GND según la alimentación del nodo, sin mostrar A/B -->

La guía de Modbus serie exige conectar el común directamente a tierra de protección (`PE`), preferiblemente en un solo punto del bus. También exige cable apantallado con la pantalla conectada a `PE` en un extremo de cada cable. La pantalla no sustituye al común. Comprueba estas conexiones en el esquema de la instalación. No improvises puentes en el nodo.

4. Para varios dispositivos, conecta el bus en cadena y asigna una dirección Modbus distinta a cada uno. Evita derivaciones largas.
5. Comprueba si hay terminación integrada o activada en ambos extremos. Si hace falta, coloca entre A y B una resistencia adecuada para el cable y los equipos en el extremo correspondiente. No dupliques terminaciones ni las coloques en equipos intermedios.

<!-- figure:17 | Terminación entre A y B en el extremo que la necesita -->
<!-- figure:21 | Bus en cadena con común de señal y terminación en ambos extremos -->

6. Con el equipo sin tensión, alinea las guías de la bornera e insértala en la base con los tornillos hacia abajo. Comprueba la sujeción y la alimentación prevista para cada equipo. No conectes todavía las fuentes.

<!-- figure:19 | Inserción de la bornera sin tensión, con A/B y el común conectados (opción USB-C) -->
<!-- figure:22 | Nodo con radio LoRa, alimentación por USB-C y sonda de temperatura -->
<!-- figure:22B | Nodo alimentado por la base. La ampliación muestra el negativo de la fuente del nodo unido al común del bus. El negativo de la fuente de la sonda queda separado. -->
<!-- figure:23 | Supernodo con módem, alimentación por USB-C y sonda de temperatura -->

Con el cableado terminado y todavía sin alimentar el conjunto, vuelve al apartado de alta por USB del apartado [Añadir y configurar nodos](#chapter-6). El catálogo siguiente se configura durante esa alta.

### Definir y comprobar el catálogo

Durante el alta del apartado [Añadir y configurar nodos](#chapter-6) abre **Modbus**. Ajusta velocidad, paridad y los demás parámetros del puerto según el dispositivo. Selecciona **Añadir dispositivo** e introduce su dirección Modbus.

<!-- screen:manual-modbus-port | Parámetros del puerto Modbus del nodo | Velocidad de transmisión · 9600 · Paridad · Ninguna (N) · Bits de parada · 1 · Añadir dispositivo -->

<!-- screen:manual-modbus-device | Identificación y dirección del dispositivo Modbus | Modbus 1 · Dirección Modbus 1 · Lecturas · Escrituras -->

Abre **Lecturas**, pulsa **Añadir lectura** y define la lectura con los datos del fabricante. En este ejemplo, para el sensor de dirección Modbus 1 del nodo 3, selecciona **Registros de retención** para la función 0x03. Usa el registro 0 en base cero, tipo `int16`, escala 0,1 y unidad °C. El valor bruto 215 representa 21,5 °C. Comprueba antes el manual y los parámetros del dispositivo. Pulsa **Guardar cambios**. La lectura queda en el borrador.

<!-- screen:manual-modbus-read | Registro, tipo y escala de la lectura de temperatura | Registros de retención · 0x03 · Dirección del registro · 0 · int16 · Escala · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Lectura de temperatura en el borrador del dispositivo | Modbus 1 · Temperatura · Registros de retención · Guardar dispositivo -->

Si el fabricante admite una escritura concreta, abre **Escrituras** y pulsa **Añadir escritura**. Define la operación, la dirección y los valores admitidos. Configura la confirmación y la lectura asociada cuando correspondan. Pulsa **Guardar cambios**. La escritura queda en el borrador.

<!-- screen:manual-modbus-write | Acceso para añadir una escritura admitida por el dispositivo | 0 escrituras · Añadir escritura -->

Pulsa **Guardar dispositivo**. El dispositivo queda en el borrador. Después sigue el guardado y la confirmación del apartado [Añadir y configurar nodos](#chapter-6) para aplicar la configuración al nodo.

En [**Consola Modbus**](/?screen=modbus) elige el modo **Guiado** o [**RAW manual**](/?screen=modbus&tab=manual) y después el nodo y el dispositivo. Comprueba que la dirección del registro está en base cero. Revisa el destino y el comando antes de pulsar **Enviar comando** y consulta la respuesta. Una operación que modifica el equipo pide confirmación adicional. No ejecutes una escritura como prueba. Si el resultado queda sin confirmar, comprueba el estado físico antes de repetir.

<!-- screen:manual-modbus | Consola Modbus con la selección del destino y una consulta preparada | 0x03 · Leer registros de retención · Dirección inicial (base 0) · 0 · Cantidad de registros · 1 · 01 03 00 00 00 01 84 0A -->

### Configurar con Lirki

> **Importante**
>
> Antes de usar **Configurar con Lirki**, comprueba que el proveedor, el modelo y la clave API están configurados en [**Asistente de IA**](/?screen=settings&section=ai).

1. Con el dispositivo Modbus abierto, pulsa **Configurar con Lirki** antes de **Guardar dispositivo**. Si ya lo guardaste, vuelve a abrirlo con **Editar**.
   - Introduce el **Modelo del equipo** o adjunta el **Manual en PDF**.
   - Al pulsar **Analizar**, ModuLinkr envía al proveedor configurado el modelo del dispositivo si lo indicas y el archivo si adjuntas un PDF. El análisis puede generar costes.
   - Pulsa **Analizar**. Las propuestas se solicitan en el idioma actual del visor.

<!-- screen:manual-modbus-lirki | Datos del dispositivo que se pueden enviar a Lirki para el análisis | Escribe el modelo del equipo o adjunta su manual. · Otro (compatible con OpenAI) recibirá el modelo del equipo para buscar su documentación. La consulta puede generar costes. -->

2. En **Lecturas** y **Escrituras**, marca **Incluir** para las propuestas que quieras. Si aparece **Pendientes**, revisa ese apartado. Contrasta las referencias, funciones, direcciones y formatos con el manual del fabricante. Revisa la escala y el desplazamiento, también en las lecturas digitales cuando estén documentados.

3. Si se proponen el modo de lectura agrupada o individual y la pausa entre transacciones del dispositivo, comprueba que figuren en la documentación y elige los que quieras incorporar. Una pausa entre transacciones no es el periodo de muestreo.

4. Si necesitas que Lirki compruebe un dato, como la pausa entre transacciones, pulsa **Solicitar revisión**. Escribe qué quieres comprobar y pulsa **Enviar a Lirki**. Revisa la propuesta antes de incluirla en el borrador.

5. Abre **Ajustar control**. Para escribir en un registro, elige **Entrada numérica**, **Lista de opciones** o **Botón de acción**. Para las bobinas, usa **Interruptor**. Revisa los valores admitidos, la ubicación del control, la confirmación y la lectura asociada, si la hay. La vista previa no envía órdenes. Pulsa **Guardar cambios** para volver a la tabla.

6. Con la escritura marcada, pulsa **Añadir lecturas de comprobación** si aparece esa opción y quieres incluir las lecturas que faltan. En una escritura existente, **Actualizar solo la presentación** conserva el identificador y el registro.

7. Pulsa **Revisar cambios** y comprueba el destino y los cambios. Si hay actualizaciones o cambios en el modo o la pausa, pulsa **Aplicar al borrador**. Si solo hay operaciones nuevas, pulsa **Añadir al borrador**. Esto no ejecuta escrituras ni envía la configuración al nodo.

Pulsa **Guardar dispositivo**. El dispositivo queda en el borrador. Después sigue el guardado y la confirmación del apartado [Añadir y configurar nodos](#chapter-6) para aplicar la configuración al nodo.

- [Consultar lecturas y realizar escrituras](#chapter-9)
- [Usar Lirki](#chapter-21)

## 9. Consultar lecturas y realizar escrituras

En [**Resumen de red**](/?screen=overview), pulsa la flecha de la tarjeta del nodo Sector A. En el ejemplo, su dispositivo Modbus tiene dirección 1. Busca en **Lecturas** de la pestaña **Resumen** el nombre configurado para su temperatura. Con la escala 0,1, el valor bruto 215 equivale a 21,5 °C. Compara **Última lectura** con **Última actividad**. El nodo puede haber transmitido después de capturar la muestra.

Para comprobar el estado de las lecturas, consulta el indicador Modbus al pie del detalle. Sitúa el puntero encima o tócalo en una pantalla táctil. Si la siguiente consulta falla, 21,5 °C sigue siendo el último valor válido, no una nueva medición. La fila puede indicar **Sin datos**. Para comprobar cuándo se registró la temperatura, consulta [**Datos históricos**](/?screen=visualization), [Consultar datos históricos](#chapter-10).

### Comprobar el destino de una escritura

Si el nodo dispone de controles, la sección **Escrituras** aparece debajo de **Lecturas** en la pestaña **Resumen**. Como ejemplo independiente, revisa una consigna configurada en otro dispositivo y observa su destino y límites sin tocar el control ni cambiar valores.

> **Importante**
>
> Para una orden real comprueba antes el nodo, el dispositivo, el valor y el posible efecto físico.

Un interruptor puede enviar la orden al cambiar de estado. Para valores u opciones usa **Aplicar** y para acciones **Ejecutar**. Solo aparece una confirmación adicional si la escritura la tiene configurada. Consulta el resultado y la lectura asociada si existe. La aceptación no demuestra por sí sola el cambio físico. Si queda sin confirmar, inspecciona el equipo antes de repetir.

En **Actividad** revisa la fecha y el resultado de la orden, incluido el valor verificado cuando exista. En **Diagnóstico** comprueba la ruta de los datos, la señal LoRa y el último fallo registrado si está disponible.

- [Solucionar problemas](#chapter-19)

## 10. Consultar datos históricos

Abre [**Datos históricos**](/?screen=visualization). Selecciona las medidas o escrituras que quieras consultar. En móvil, abre **Datos**; el número indica las selecciones actuales. Elige los datos y pulsa **Listo**. Puedes usar **Buscar por nombre** y elegir **Por nodo** para agrupar los datos.

Para el ejemplo de Vega Clara, selecciona el viento de la Estación meteorológica. En **Elegir fechas y horas**, indica del 14 de diciembre de 2026 a las 00:00 al 20 de diciembre a las 10:30 CET y pulsa **Mostrar periodo**. Comprueba el intervalo mostrado y la unidad m/s. La última muestra del ejemplo es 6,4 m/s.

Para exportar datos necesitas permiso tanto para consultar las lecturas como para exportarlas.

Las medidas aparecen en el gráfico y las escrituras en una tabla. Con solo medidas, usa **Descargar CSV**. Si seleccionas medidas y escrituras aparecen **CSV de medidas** y **CSV de escrituras**. La descarga de escrituras requiere registros en la tabla.

Para conservar la selección y el periodo en este navegador, abre **Vistas guardadas**, pulsa **Guardar vista actual**, escribe el nombre y confirma con **Guardar vista**. Puedes volver a elegir la vista desde ese menú.

**Si faltan muestras**

Si el gráfico indica **No hay muestras en este periodo**, conserva la selección y prueba otro periodo. Comprueba la fecha de captura y la conexión al Servidor. Un intervalo sin muestras no es un valor cero.

Puedes pedir a **Lirki** los intentos de lectura de un punto, su tendencia o un archivo CSV. Para programar un informe privado, elige el punto, la frecuencia diaria o semanal y la hora local. Comprueba la zona horaria. El Gateway conserva los cinco últimos informes de cada programación. Pide a Lirki que te muestre tus informes.

<!-- screen:manual-history | Histórico del viento de la Estación meteorológica del 14 al 20 de diciembre de 2026 -->

- [Solucionar problemas](#chapter-19)

## 11. Configurar alarmas y notificaciones

Para gestionar reglas y destinatarios necesitas permiso para consultar las alarmas y para gestionar sus reglas. Solo el administrador puede configurar SMTP.

Para registrar alarmas no hace falta configurar correo, pero cada regla exige al menos un destinatario con dirección verificada. Si quieres avisos por correo, introduce los datos del servidor en [**Configuración SMTP**](/?screen=settings&section=smtp), pulsa **Guardar configuración**, indica el destinatario de prueba y usa **Enviar correo de prueba**. Comprueba que el mensaje llega al buzón. Si necesitas verificar una dirección, guárdala en [**Mi cuenta**](/?screen=settings&section=account). Si está pendiente de verificar y el envío de correo está disponible, pulsa **Enviar enlace de verificación** y usa el enlace del mensaje antes de elegirla como destinatario.

<!-- screen:manual-profile | Dirección de correo y estado de verificación de la cuenta | Datos personales · Irene Alba · Contacto · Correo electrónico -->

En [**Gestión de alarmas**](/?screen=settings&section=alarms), abre la pestaña **Reglas** y pulsa **Crear regla**. Selecciona el origen, la condición, el umbral cuando corresponda y al menos un destinatario con dirección verificada. Para que la alarma se active cuando el viento supere 6 m/s, elige la lectura de velocidad del viento, selecciona **Lectura por encima del umbral** e introduce 6 si la unidad es m/s. Marca **Activar regla** y pulsa **Guardar regla**.

Con una condición de prueba segura, comprueba la apertura en **Activas** y la recuperación en **Historial**. Si configuraste el correo, revisa el resultado del envío. La aceptación por el servidor de correo no garantiza por sí sola la entrega al buzón. En [**Notificaciones**](/?screen=overview&panel=notifications) consulta los avisos y su fecha.

La notificación de recuperación es opcional. Si está activada y configuraste el correo, comprueba también su envío cuando la condición vuelva a la normalidad.

**Eliminar una regla**

> **Importante**
>
> Al eliminar una regla se cerrarán sus alarmas abiertas y se cancelarán los avisos pendientes. Se conservará el histórico.

Para eliminar una regla, ábrela con **Editar** y pulsa **Eliminar regla**.

**Crear una regla con Lirki**

Para crear una regla desde el chat, pide a **Lirki** que te avise cuando el viento supere 6 m/s. Comprueba el sensor, la unidad y los destinatarios. Una lectura de 6 m/s exactos no activa esta regla. Si falta SMTP, puedes configurarlo y retomar la regla o continuar sin correo. Confirma cada cambio por separado y comprueba la regla en [**Gestión de alarmas**](/?screen=settings&section=alarms).

En el ejemplo de Vega Clara, 6,4 m/s supera el umbral de 6 m/s. Esa comparación no confirma por sí sola el envío de un aviso.

<!-- screen:manual-alarm | Alarma de viento activa en Vega Clara -->

- [Solucionar problemas](#chapter-19)

## 12. Conectar otras herramientas

Los permisos se asignan por separado para cada integración. Para que una cuenta pueda activar y desactivar MQTT externo sin crear clientes ni modificar BACnet/IP, concédele solo la consulta del estado y la activación de MQTT externo.

Para elegir puntos al crear un acceso de MQTT externo o MCP necesitas permisos para configurar ese servicio y gestionar sus accesos y credenciales. Solo el administrador puede autorizar escrituras externas o reactivar un servicio que las conserve. El permiso para escribir desde el visor es independiente.

PostgreSQL externo solo admite consultas. Se activa al crear el primer cliente. Necesitas permiso para gestionar sus accesos y credenciales.

Una escritura puede cambiar físicamente un dispositivo. En cada acceso de MQTT externo o MCP se pueden seleccionar hasta 256 lecturas y hasta 256 escrituras. Debe haber al menos un punto en total. Cambios de identidad o catálogo pueden exigir volver a autorizar los puntos. Al revocar un acceso MQTT, PostgreSQL o MCP, el cliente perderá el permiso para usarlo. Para revocar un acceso MQTT, PostgreSQL o MCP, abre su detalle, pulsa **Revocar acceso** y confirma.

### BACnet/IP

En [**Configuración**](/?screen=settings&section=home), abre [**BACnet/IP**](/?screen=settings&section=bacnet) y la pestaña [**Servicio**](/?screen=settings&section=bacnet). Marca **Activar BACnet/IP**, selecciona las interfaces LAN con IPv4 e introduce **Nombre del dispositivo**, una **Instancia del dispositivo** única y el **Puerto UDP**.

<!-- screen:manual-bacnet | Configuración del dispositivo BACnet/IP y sus interfaces | Servicio · Desactivado · Instancia del dispositivo · 1001 · Puerto UDP · 47808 -->

Con el servicio habilitado, si seleccionas alguna escritura y marcas **Limitar las escrituras a las direcciones IP autorizadas**, indica al menos una dirección IPv4 de cliente autorizado en **Direcciones IPv4 autorizadas para escribir**. La lista admite hasta 16 direcciones IPv4 válidas, separadas por comas. Para solo lectura no se requiere esta lista. Sin la restricción, cualquier equipo con acceso a BACnet/IP puede escribir en los puntos habilitados.

Si tienes cambios sin guardar, selecciona **Puntos** en la misma pantalla para conservarlos. En la pestaña **Puntos**, para cada punto elegido, marca **Publicar** en las lecturas o **Permitir** en las escrituras. Pulsa **Guardar cambios**. Comprueba el estado del servicio y descubre los objetos desde el cliente BACnet.

Para retirar permisos, desmarca los puntos de escritura o lectura que ya no deban publicarse y guarda. También puedes deshabilitar el servicio. Comprueba desde el cliente que el acceso retirado ya no funciona.

### MQTT externo

Si usas un Servidor existente, confirma con el administrador del Servidor que MQTT externo está preparado y que TCP 8885 está permitido.

1. En [**Configuración**](/?screen=settings&section=home), dentro del grupo **Integraciones**, abre [**MQTT externo**](/?screen=settings&section=external-mqtt). Si está preparado y aún no está activo, pulsa **Activar MQTT externo**. Después pulsa **Crear acceso**.
2. Introduce **Nombre del acceso** y elige por nodo y dispositivo las **Lecturas** y **Escrituras** necesarias. **Seleccionar todas** actúa sobre su lista. Con un filtro, marcar o desmarcar **Seleccionar resultados** cambia las coincidencias y conserva la selección fuera del filtro. Antes de crear el acceso, comprueba el identificador propuesto. Para **SCADA** puede ser `scada` o, si ya está ocupado, `scada_2`.
3. Pulsa **Crear acceso**. Guarda la contraseña que se muestra una sola vez y después pulsa **He guardado la contraseña**. Si la pierdes, revoca el acceso y crea otro.

<!-- screen:manual-external-mqtt | Conexión MQTT y accesos externos autorizados | En servicio · Servidor MQTT con TLS · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Crear acceso -->

En **Accesos autorizados**, abre **SCADA** para consultar la conexión y copiar los temas. Puedes volver a esta ficha en cualquier momento. La contraseña solo se muestra al crear el acceso.

En **Datos de conexión**, copia el nombre del Servidor, el puerto TCP `8885`, el usuario y el ID de cliente. Descarga el certificado de la autoridad de confianza. Configura el cliente con MQTT 5 y TLS, valida el certificado del Servidor con esa autoridad e introduce la contraseña guardada. En este ejemplo, el usuario y el ID de cliente son `scada`.

En **Recibir mediciones**, despliega el nodo y copia el tema de la variable. Para el nodo **Invernadero**, suscríbete a uno de estos filtros. Los comodines solo incluyen lecturas autorizadas.

| Suscripción | Filtro o tema |
| --- | --- |
| Todas las lecturas | `scada/data/#` |
| Solo Invernadero | `scada/data/invernadero/#` |
| Temperatura de todos los nodos | `scada/data/+/temp` |
| Temperatura del Invernadero | `scada/data/invernadero/temp` |
| Humedad del Invernadero | `scada/data/invernadero/hum` |
| Presión del Invernadero | `scada/data/invernadero/pres` |

Comprueba que llega una muestra nueva. Si `quality` no es `good`, `value` será `null`. Si no recibes muestras, revisa la conexión TLS, los permisos y el tema.

Los temas se fijan al crear el acceso. **Depósito Norte** pasa a `deposito-norte`. Un nodo sin nombre puede aparecer como `nodo4` y otro Invernadero como `invernadero-5`. El último segmento identifica la lectura, por ejemplo `temp1` o `temp2`.

Si dos dispositivos del nodo comparten el ID de escritura `valvula`, los temas de envío y de resultado distinguen `valvula-d1` de `valvula-d2`. Copia ambos temas de la misma acción.

Cambiar el nombre o el idioma conserva los temas. Si sustituyes el equipo o cambias el catálogo, vuelve a autorizar los puntos afectados.

**Enviar órdenes** solo aparece si hay escrituras autorizadas. Para la bomba, suscríbete primero a `scada/result/invernadero/bomba` o a `scada/result/#` para todos los resultados.

> Comprueba que sea seguro accionar la salida.

Usa QoS 1 sin retención y JSON UTF-8 con `request_id`, `expires_at` en segundos Unix UTC y `value`. El vencimiento debe ser futuro y como máximo 300 s después de recibir la solicitud.

Para una salida booleana, el mensaje tendría esta forma. Sustituye el vencimiento y el identificador antes de enviarlo.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Después publica en `scada/set/invernadero/bomba`.

Busca el mismo `request_id` en el resultado y comprueba `state`. Por ejemplo, si el resultado contiene `"request_id":"riego_27"` y `"state":"confirmed"`, el dispositivo ha confirmado la escritura en el bus. Con `queued` la orden sigue en cola. Solo `verified` indica que una lectura vinculada ha comprobado el valor.

El acuse del broker solo confirma la recepción, no la ejecución. Consulta el mensaje de resultado para saber si el dispositivo confirmó o verificó la acción. Reutiliza `request_id` solo para la solicitud idéntica. Si el resultado es incierto, comprueba el estado físico antes de repetir. Prueba solo los permisos concedidos.

**Accesos anteriores.** Si la ficha muestra el prefijo `modulinkr/v1/`, conserva las credenciales y los mensajes actuales. Cada acceso utiliza un solo formato. Para leer, suscríbete a `modulinkr/v1/{client_id}/measurements/{point_key}`. Para escribir, usa la clave de escritura. Suscríbete a `modulinkr/v1/{client_id}/results/{point_key}` antes de publicar en `modulinkr/v1/{client_id}/commands/{point_key}`.

En estos temas, sustituye `{client_id}` y `{point_key}` por el ID del cliente y la clave del punto que aparecen en la ficha. Las claves de lectura y escritura son distintas.

Desactivar el servicio conserva los permisos. Al revocar el acceso se impiden nuevas solicitudes con esas credenciales. Una orden ya entregada al Gateway puede terminar.

### PostgreSQL de solo lectura

**Consultar las últimas mediciones con DBeaver**

Abre ModuLinkr en el ordenador donde usarás DBeaver. En [**Configuración**](/?screen=settings&section=home), ve a **Integraciones** y abre [**Acceso externo a la base de datos**](/?screen=settings&section=external-database).

> La clave privada debe permanecer en ese ordenador. No la pegues en el visor ni la envíes a nadie. El archivo `.pem` se guarda sin contraseña. Limita el acceso al archivo a tu cuenta.

1. Pulsa **Crear acceso** y escribe **DBeaver** en **Nombre de la herramienta**.
2. Pulsa **Guardar clave**. El navegador genera el par de claves. Comprueba que se haya descargado el archivo `.pem` y marca **He guardado la clave privada**. Solo se envía la clave pública a ModuLinkr. Si ya tienes un par de claves, elige **Usar una clave existente** y pega la parte pública en **Clave pública SSH**. Utiliza una clave pública en formato OpenSSH, Ed25519 o RSA de 3072 a 8192 bits.
3. Pulsa **Crear acceso**. Guarda la contraseña de PostgreSQL, que solo se muestra una vez. Si la pierdes, revoca el acceso y crea otro.

Si vuelves a abrir la ficha de DBeaver, usa la contraseña que guardaste al crear el acceso.

<!-- screen:manual-external-database | Acceso de solo lectura a PostgreSQL y datos del túnel SSH | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Configurar la conexión en DBeaver**

1. Crea una conexión de tipo **PostgreSQL** y elige la conexión por host. Escribe exactamente `127.0.0.1` en el campo del servidor y `5432` en el del puerto. Copia la base de datos, el usuario y la contraseña del bloque **PostgreSQL**.
2. Pulsa **+** y elige **SSH**. Copia del bloque **SSH** el servidor, el puerto y el usuario. Elige la autenticación por clave pública y selecciona el archivo de clave privada guardado en este ordenador.

> Antes de aceptar la primera conexión, compara la huella SHA-256 que presenta DBeaver con la del servidor SSH que muestra ModuLinkr. Si no coinciden, cancela y consulta al administrador del Servidor.

3. Pulsa **Probar conexión**. Si la prueba se completa correctamente, guarda la conexión. Si falla, revisa qué usuario corresponde a cada bloque y si la clave privada coincide con la pública del acceso.
4. En ModuLinkr, copia la consulta de **Últimas mediciones**. Abre un editor SQL en esa conexión, pega la consulta y ejecútala. Comprueba las fechas y los valores. Si no hay filas, comprueba que el Servidor haya recibido mediciones. Cuando hayas guardado la contraseña, pulsa **He guardado la contraseña**.

El acceso permite consultar las cuatro vistas `measurements`, `catalog`, `events` y `alarms`. SSH cifra la conexión y PostgreSQL usa SCRAM dentro del túnel. Mantén el puerto 5432 cerrado a Internet. Para retirar el permiso, abre el acceso de DBeaver y confirma **Revocar acceso**. Se cerrarán sus sesiones SQL.

### MCP para asistentes externos

**Consultar la temperatura desde un asistente**

En [**Configuración**](/?screen=settings&section=home), dentro del grupo **Integraciones**, abre [**MCP**](/?screen=settings&section=external-mcp). Si está preparado y aún no está activo, pulsa **Activar MCP**. Cuando veas **Activado**, ya puedes conectar el asistente. Para que pueda consultar la temperatura, debes autorizar esa lectura.

Si no puedes autorizar la conexión, pide a un administrador que la configure para tu cuenta.

<!-- screen:manual-external-mcp | Estado del servicio MCP y accesos autorizados | Activado · Autenticación · OAuth 2.1 · Añadir aplicación -->

1. Copia la dirección que figura en **URL del servidor MCP** y pégala en la configuración de servidores MCP de tu asistente. El asistente debe admitir servidores MCP remotos y el inicio de sesión con OAuth.
2. Inicia la conexión desde el asistente. Cuando se abra ModuLinkr, inicia sesión con la cuenta que vas a usar. Comprueba el nombre de la aplicación y la dirección de retorno. Si no reconoces el destino, cancela la solicitud.
3. En **Lecturas**, busca **Sensor Ambiental** y marca solo **Temperatura**. Deja sin marcar las consultas del histórico y las escrituras. Revisa la cuenta y los permisos antes de pulsar **Autorizar**.
4. Vuelve al asistente y pregunta «¿Cuál es la última temperatura de Sensor Ambiental y cuándo se midió?». Compara el valor, la unidad y la hora con la última lectura del nodo en ModuLinkr.

En **Accesos autorizados**, abre la aplicación. Comprueba la cuenta, los puntos autorizados y la última actividad, si consta. Para retirar solo este permiso, pulsa **Revocar acceso** y confirma.

**Si la conexión o la consulta falla**

- **El asistente pide un ID de cliente.** En MCP, pulsa **Añadir aplicación** e indica el nombre del asistente. En **URL de retorno**, pega la dirección que indica el asistente sin modificarla. En **Cuenta de usuario**, comprueba la cuenta. Selecciona la lectura y pulsa **Autorizar**. Copia el ID de cliente y los datos de OAuth que pida el asistente. Vuelve a conectar e inicia sesión con esa cuenta. El registro de la aplicación por sí solo no da acceso a los datos.
- **No aparece la aplicación.** Borra el filtro. Si la lista está vacía, pide a quien gestione los accesos MCP que registre la aplicación. Si la lista no se carga, comprueba la conexión al Servidor y vuelve a intentarlo.
- **No se abre la autorización.** Comprueba la dirección completa del servicio y la compatibilidad del asistente con OAuth. Si la solicitud ha caducado, inicia otra desde el asistente.
- **No recibes una temperatura.** Comprueba que el acceso corresponde a la cuenta conectada, que incluye **Temperatura** y que el nodo tiene una lectura reciente. Si cambió el equipo o el catálogo, revisa la autorización del punto.

**Conectar una automatización**

Pulsa **Conectar automatización**, escribe el nombre del programa, elige los puntos que necesita y pulsa **Autorizar**. Usa credenciales de servicio propias del programa. Copia el ID de cliente y guarda el secreto en el almacén de credenciales de la automatización antes de salir. Solo se muestra una vez. No compartas una cuenta personal.

**Administración y permisos**

Si la aplicación ya figura en **Usar aplicación registrada**, selecciónala, asigna un nombre al acceso y elige la cuenta y los puntos. Si tienes permiso para actuar en nombre de otra cuenta, comprueba cuál has seleccionado antes de autorizar.

Selecciona **Lecturas** y **Escrituras** por separado. **Seleccionar todas** afecta a cada lista. Con un filtro activo, **Seleccionar resultados** marca o desmarca las coincidencias de esa lista y conserva la selección fuera del filtro. Una aplicación de solo lectura no ofrece puntos de escritura. Si la aplicación necesita consultar el histórico, selecciona al menos una lectura y marca **Permitir consultas del histórico y estadísticas**. Al quitar la última lectura, la casilla se desmarca y queda deshabilitada.

El administrador del Servidor debe preparar el servicio, su conexión con PostgreSQL y el acceso HTTPS a `/mcp` y `/.well-known/oauth-protected-resource/mcp`. El documento de descubrimiento debe identificar el recurso y el emisor correctos.

Configura OAuth en el cliente. Con una cuenta de usuario, inicia sesión mediante una dirección de retorno registrada y PKCE. Un agente usa la cuenta de servicio mediante `client_credentials`. El cliente obtiene y presenta el token. Se solicita el alcance básico `modulinkr.mcp.read`. Para escribir también se necesita una aplicación con escritura habilitada, solicitar `modulinkr.mcp.write` y autorizar cada punto de escritura.

Para comprobar sin actuar sobre un dispositivo, si hay lectura usa `list_points` y `get_latest_reading`. Si el acceso es solo de escritura, usa `list_write_points`. Desactivar MCP conserva las concesiones y bloquea solicitudes pendientes. Una orden ya recogida por el Gateway puede terminar.

Cada lectura autorizada permite consultar el estado de su nodo con `get_network_status` y la última recepción directa por LoRa con `get_lora_signal`. Los totales solo incluyen nodos con lecturas autorizadas. Comprueba la antigüedad de la señal. Si faltan el RSSI o la SNR, el valor se muestra como desconocido.

- [Administrar usuarios y permisos](#chapter-13)

## 13. Administrar usuarios y permisos

Con una cuenta de administrador, abre [**Usuarios y acceso**](/?screen=settings&section=users) en [**Configuración**](/?screen=settings&section=home) y selecciona **Crear usuario**. Introduce los datos requeridos, el perfil y las excepciones de **Permisos**. Elige **Enlace por correo** si está disponible o **Contraseña temporal**. Revisa los datos y pulsa **Crear usuario**.

Al terminar se abre la ficha de la cuenta, aunque el nombre de usuario aparezca en minúsculas. Con **Contraseña temporal**, comprueba el mensaje **Usuario creado correctamente.** Entrega la contraseña por un canal seguro. El usuario deberá cambiarla al iniciar sesión.

Si elegiste **Enlace por correo**, comprueba el resultado del envío. Si aparece «Usuario creado. Se ha enviado el enlace de activación», pide al usuario que abra el enlace, verifique su dirección y cree la contraseña.

Si aparece «Usuario creado. No se pudo enviar el enlace de activación», la cuenta ya existe. Comprueba la dirección y la configuración SMTP. En la ficha de la cuenta, abre **Seguridad** y pulsa **Reenviar el enlace de activación**. Solo se repite el envío del correo.

Si el alta queda pendiente, pulsa **Consultar estado** para ver el resultado sin volver a enviar la solicitud. Si aparece «No se pudo crear el usuario», comprueba el motivo y corrige los datos antes de volver a intentarlo.

### Comparar perfiles y ajustar permisos

Pulsa **Comparar perfiles**. En móvil, pulsa **Perfiles** y desplaza la tabla en horizontal. Despliega cada integración para ver sus permisos.

Las cuentas nuevas de **Consulta** pueden consultar lecturas e históricos, exportar datos y ver alarmas, diagnósticos y el estado de cada integración. **Operación** añade el envío de escrituras, el reinicio de nodos y la confirmación de avisos.

Las cuentas existentes conservan sus permisos anteriores mediante excepciones cuando hace falta. En la ficha, abre **Permisos** y compara el acceso efectivo con el perfil. Para cada acción delegable elige **Según el perfil**, **Permitir** o **Denegar**. No puedes ampliar tus propios permisos.

El candado identifica acciones reservadas al administrador, como restaurar copias, configurar SMTP, gestionar cuentas, perfiles y políticas de seguridad, restablecer el sistema y autorizar escrituras externas.

### Recuperar o modificar el acceso

Para recuperar acceso se puede solicitar un enlace desde el inicio de sesión o pedir al administrador que restablezca la contraseña.

Para modificar una cuenta, selecciónala, edita los datos o permisos y pulsa **Guardar cambios**.

Para desactivarla, guarda o descarta los cambios pendientes y pulsa **Desactivar cuenta**. La cuenta perderá el acceso y sus sesiones se cerrarán. Revisa el aviso antes de confirmar. Para recuperar el acceso, usa **Activar cuenta**. Conserva una vía administrativa de recuperación. Si la gestión aparece como no disponible o de solo consulta, comprueba permisos y disponibilidad del servicio de identidad. No interpretes una lista antigua como estado actual.

### Eliminar una cuenta

> **Importante**
>
> La eliminación es irreversible y afecta a todos los Gateways de este Servidor. Se cierran las sesiones y se eliminan los datos personales y las conversaciones de Lirki. Las mediciones y el registro de actividad se conservan.

Para eliminar una cuenta necesitas permisos de administración. Selecciónala, guarda o descarta los cambios pendientes y pulsa **Eliminar usuario**. Revisa las consecuencias, escribe exactamente el nombre de usuario y confirma con **Eliminar usuario**. No se pueden eliminar la cuenta propia, la del administrador inicial ni la del último administrador activo. Si un Gateway está desconectado, la eliminación de sus datos personales queda pendiente hasta que vuelva a conectarse. Usa **Actualizar estado** para comprobarla.

<!-- screen:manual-users | Lista de usuarios y acceso de la instalación -->

- [Configurar la seguridad y los certificados](#chapter-14)

## 14. Configurar la seguridad y los certificados

En [**Certificados**](/?screen=settings&section=certificates), identifica el certificado del Gateway, Servidor o equipo y revisa emisor, vigencia y direcciones cubiertas. Un certificado compartido puede afectar la API, MQTT externo y el inicio de sesión. Antes de cambiarlo comprueba la clave y la confianza de los clientes.

<!-- screen:manual-certificates | Certificados y fechas de validez | Visor del Gateway · Vencimiento · 20 dic 2027, 10:30 · Vigente -->

### Renovar un certificado

Para un certificado existente usa **Renovar ahora**. Si el visor aún no tiene certificado y se ofrece la opción, usa **Preparar certificado**. Para la autoridad de certificación usa **Preparar cambio**. Cuando se habiliten, usa **Validar certificado** y después **Instalar certificado**. Comprueba las conexiones afectadas. No aceptes una huella inesperada sin verificar su origen. El recorrido de un supernodo puede ser diferente.

- [Configurar el Gateway](#chapter-4)

## 15. Personalizar ModuLinkr

Con permiso de configuración, abre [**Configuración**](/?screen=settings&section=home), [**Apariencia**](/?screen=settings&section=appearance) e **Idioma**. Al elegir el idioma se guarda para el Gateway y su pantalla y el visor se recarga. En [**Apariencia**](/?screen=settings&section=appearance) también puedes cambiar el modo de color. En [**Mi cuenta**](/?screen=settings&section=account) consulta tus datos personales y seguridad.

<!-- screen:manual-appearance | Vista previa del tema y de los colores | Modo de color · Idioma · Español · Paleta · Fuente -->

### Revisar la zona horaria

En [**Zona horaria**](/?screen=settings&section=timezone) revisa la zona y usa **Guardar zona horaria** si la cambias. Afecta a las nuevas actualizaciones programadas de nodos. En [**Acerca de ModuLinkr**](/?screen=settings&section=about) consulta la versión, la licencia y los avisos de terceros.

- [Consultar datos históricos](#chapter-10)

## 16. Actualizar el sistema y los dispositivos

> **Importante**
>
> El visor de la versión 1.0.0 no puede instalar directamente la 1.1.0. No uses el instalador de altas nuevas para actualizar un Gateway en uso.

**Actualizar desde la versión 1.1.0**

La versión 1.2.0 cambia el actualizador del anfitrión. Antes de continuar en el visor, pide al administrador de cada equipo que siga el apartado «Renovar el actualizador del anfitrión» de `shared/protocol/software-updates.md`.

> Antes de extraer `update-tools.tar.gz` de la versión 1.2.0, verifica la firma de `SHA256SUMS` con una clave pública de confianza obtenida por un canal independiente y compara la huella del paquete con la del archivo firmado. Si falla alguna comprobación, detén la actualización.

1. Renueva primero el actualizador del Servidor. La operación es `refresh native server` en una instalación nativa o `refresh compose server` con Docker Compose.
2. Desde el visor, instala el paquete del Servidor. Comprueba que el Servidor recibe lecturas antes de continuar.
3. Solo entonces renueva el actualizador del Gateway con `refresh native gateway` o `refresh compose gateway`, según su instalación. La imagen de Raspberry Pi usa el modo nativo.
4. Desde el visor, instala el paquete del Gateway. Comprueba la versión instalada y la comunicación entre el Gateway y el Servidor.

Las instalaciones nuevas ya incluyen el actualizador necesario.

Si tu cuenta conserva el permiso para instalar de inmediato una actualización del Gateway, puedes comprobarlo en su ficha. Para programarla o actualizar el Servidor necesitas el permiso de actualización correspondiente.

En [**Configuración**](/?screen=settings&section=home), abre **Operación** y [**Actualizaciones**](/?screen=settings&section=updates). Revisa primero las operaciones en curso y las programadas. En la lista, compara la versión instalada y la disponible para el Servidor, el Gateway, la radio LoRa y los nodos.

Pulsa **Buscar actualizaciones** o activa **Buscar actualizaciones a diario**. Revisa la versión, el componente, los requisitos y las notas. Antes de instalar, guarda una copia de seguridad y planifica la interrupción. **Descargar** prepara el paquete y comprueba su integridad. Para actualizar el Gateway o el Servidor, pulsa **Instalar** y confirma la instalación por separado. El Gateway puede reiniciar el visor y las comunicaciones. El Servidor puede detener temporalmente sus servicios.

Antes de descargar y antes de detener los servicios, el Gateway comprueba el espacio de cada volumen. Cuenta los archivos temporales, la recuperación y la reserva para lecturas. Con Docker Compose también cuenta la nueva imagen. Si falta espacio, libera la cantidad indicada en el volumen señalado sin borrar lecturas pendientes y vuelve a intentarlo.

El Gateway verifica la firma, los tamaños de descarga y extracción y la huella SHA-256. Si falla la verificación, detén la instalación y comprueba el origen y la versión del paquete.

> **No se pudo verificar el firmware de los nodos.** El archivo puede estar dañado o firmado con una clave diferente. La instalación se ha bloqueado por seguridad.

<!-- screen:manual-updates | Estado de actualización de los componentes | Gateway · Instalada · 1.2.0 · Disponible · 1.2.0 -->

En la fila **Nodos**, pulsa **Ver nodos** para abrir **Actualizar nodos**. En el móvil, toca la flecha de la fila. Si te falta el permiso de lectura de la red, pero puedes instalar firmware, utiliza la pestaña **Por USB**.

### Actualizar nodos por USB

> **Importante**
>
> Si la base tiene una fuente de alimentación externa, desconéctala antes de conectar el USB.

El USB alimenta el Atom y su base. Las sondas pueden tener su propia alimentación. En [**Por USB**](/?screen=settings&section=updates&tab=usb), conecta el Atom al ordenador con un cable USB de datos. Pulsa **Seleccionar nodo por USB** y autoriza el acceso al puerto. Para elegir otro equipo, pulsa **Cambiar nodo**. Si el navegador no admite Web Serial, usa Chrome o Edge en un ordenador. También puedes actualizar por red si tienes permiso.

> **Importante**
>
> Mantén el cable USB conectado y esta pestaña abierta hasta que termine la actualización.

Comprueba la identidad del nodo y las versiones. Si la base es incompatible, como la ASR6501, detente y revisa su referencia. En una radio RAK compatible, pulsa **Actualizar RAK** solo si es necesario y la opción está habilitada. Cuando se admita la radio y haya una versión de nodo distinta, pulsa **Iniciar actualización** y comprueba el resultado.

### Actualizar por red

> **Importante**
>
> Antes de programar una actualización por red, revisa sus efectos. La reserva afecta a toda la red LoRa, incluidos los nodos que no se actualizan. Durante la reserva se pausará la toma de lecturas. El histórico quedará sin datos de ese periodo. Se conservarán las muestras pendientes.

En [**Por red**](/?screen=settings&section=updates&tab=mesh), selecciona los nodos. El Gateway elige la vía de envío, por LoRa directo, a través de un repetidor o por NB-IoT. Si falta la imagen, comprueba el estado del paquete en el resumen.

Si no reservas la radio, los nodos siguen tomando lecturas y se mantiene el límite habitual de transmisión. Para pausar las lecturas durante la actualización, marca **Reservar radio para firmware durante el horario**. La reserva por sí sola mantiene ese límite.

Solo puedes activar **Permitir transmitir por encima del límite de duty cycle** en un banco de pruebas aislado y habilitado expresamente. Marca primero la reserva. El envío se acelera dentro del horario cuando todos los equipos que pueden transmitir han confirmado la reserva. Si se pierde una confirmación, cesa la aceleración.

Al quitar la reserva, la opción de envío rápido se desmarca y queda deshabilitada. La instalación automática se elige por separado. Al poner en pausa, cancelar o terminar la actualización, o cuando vence el horario, se libera la radio y se reanudan las lecturas.

Pulsa **Definir horario**, elige la franja horaria y pulsa **Revisar actualización**. Comprueba la reserva antes de pulsar **Programar**. Si prefieres decidirlo más tarde, elige **Guardar borrador**.

Abre **Ver progreso**. Solo cuentan como actualizados los nodos que han confirmado el arranque. **Esperando conexión** indica que falta una vía de comunicación. Si aparece **Sin confirmar**, pulsa **Comprobar versión** para consultar el último dato del Gateway antes de repetir el envío.

### Radio USB del Gateway

La radio LoRa del Gateway es distinta de la radio RAK del nodo. La actualización interrumpe la red LoRa. Deja la radio conectada por USB al Gateway. En la fila **Radio LoRa**, abre [**Ver detalles**](/?screen=settings&section=updates&tab=radio). Comprueba las versiones y pulsa **Actualizar radio**. Si la radio no responde, **Recuperar por software** permite reinstalar el firmware. Consulta el puerto USB y comprueba la conexión en **Red ModuLinkr**, [**Radio LoRa del Gateway**](/?screen=settings&section=radio). Si el resultado es incierto, identifica el equipo y su versión antes de reintentar.

<!-- screen:manual-radio | Versión instalada en la radio LoRa del Gateway | Firmware de la radio · Instalado · 1.0.0 -->

### Consultar el historial

Pulsa **Todas las actualizaciones** para volver al resumen. En **Historial**, pulsa **Ver todo** y abre [**Historial de actualizaciones · Por red**](/?screen=settings&section=updates&tab=history). En **Archivadas** puedes consultar también las campañas archivadas.

El catálogo conserva el último resultado de cada componente y la programación vigente. Los intentos recientes por USB proceden del registro del Gateway. El servicio de la radio guarda en memoria hasta ocho operaciones. Si se reinicia, puede perderse ese historial.

- [Consultar el diagnóstico y las operaciones](#chapter-18)

## 17. Crear y restaurar copias de seguridad

Elige el equipo que quieres proteger. Para recuperar un Servidor, comprueba primero si puedes iniciar sesión. Si necesitas restaurar el Gateway, abre el asistente de puesta en marcha.

[Restaurar desde una copia de seguridad](../setup/es.md#chapter-2)

### Crear y programar copias

En [**Configuración**](/?screen=settings&section=home), abre [**Copias y recuperación**](/?screen=settings&section=backups) y la pestaña [**Copias**](/?screen=settings&section=backups). Elige el Gateway o el Servidor. Si para el Servidor se solicita autorización SSH, comprueba el acceso. Para incluir cambios de nodos pendientes de sincronización, marca **Cifrar la copia de seguridad** en la copia del Gateway antes de crearla. Si cifras la copia, introduce y confirma la contraseña y guárdala por separado. Pulsa **Crear copia de seguridad**.

Al crear una copia manual del Servidor, la pantalla muestra **Huella de recuperación de la copia**. Copia en ese momento sus 64 caracteres hexadecimales y consérvalos por separado junto con la identificación del Servidor y la fecha. La lista de copias guardadas no muestra la huella. Es la huella SHA-256 de la clave pública de firma del Servidor, no el hash del archivo ni una huella SSH o TLS.

Antes de programar copias del Servidor, se recomienda crear una manual y guardar así la huella. Sirve para las copias automáticas cuando se usa la misma clave de firma. Si cambia la clave, verifica el cambio con el responsable por un medio independiente, crea una nueva copia manual para registrar la nueva huella y conserva también la anterior para identificar las copias antiguas.

Con permiso para crear copias puedes descargar las que hayas creado en esta sesión. El administrador puede consultar todas las copias guardadas. Solo el administrador puede restaurarlas.

En **Copias guardadas**, comprueba el equipo y la fecha y pulsa **Descargar**.

Para copias automáticas, configura [**Almacenamiento de red**](/?screen=settings&section=backups&tab=schedule) para cada equipo y guarda los datos. En [**Programación**](/?screen=settings&section=backups&tab=schedule), selecciona el equipo y marca **Activar copias automáticas**. Elige frecuencia, hora, zona horaria y cantidad de copias que se conservarán. Para incluir cambios pendientes de nodos en la copia automática del Gateway, marca **Cifrar las copias de seguridad** en la programación, introduce y confirma la contraseña si se solicita y guárdala por separado. Pulsa **Guardar cambios**. Comprueba **Última copia creada** y **Última copia enviada al destino** y verifica que puedes acceder a las copias.

<!-- screen:manual-schedule | Programación de las copias de seguridad | Inactiva · Almacenamiento de red · Sin destino · Horario -->

<!-- screen:manual-backup | Página de copias y recuperación en la configuración -->

### Comprobar la copia de un nodo

> **Importante**
>
> El USB alimenta el Atom y su base. Desconecta la fuente externa de la base antes de conectar el USB y mantenla desconectada mientras lo uses.

Conecta el Atom por USB al ordenador donde usas el navegador. En [**Configuración**](/?screen=settings&section=home), [**Nodos**](/?screen=settings&section=nodes) y [**Editar nodo**](/?screen=settings&section=nodes&tab=edit), selecciona **Por USB** y pulsa **Leer configuración**. La lectura por red omite credenciales. Si hay diferencias o falta la copia, comprueba la identidad del nodo y qué versión quieres conservar. Cuando aparezcan las opciones, **Guardar configuración del nodo** envía la configuración actual del nodo al Servidor y puede quedar pendiente de sincronización. **Aplicar copia del Servidor** sobrescribe por USB la configuración del nodo con la copia completa del Servidor. Mantén el USB conectado hasta comprobar el resultado y la sincronización.

### Restaurar el Servidor desde una sesión

En [**Copias y recuperación**](/?screen=settings&section=backups), abre [**Restaurar Servidor**](/?screen=settings&section=backups&tab=restore). Esta operación sustituye los datos del Servidor, no los del Gateway. Al restaurar se desactiva MCP y se eliminan sus accesos. Revisa las integraciones y vuelve a autorizar solo las necesarias después de la recuperación.

<!-- screen:manual-restore-server | Restauración del Servidor desde una sesión abierta | Origen de la copia · Archivo · Almacenamiento de red · Comprobar copia -->

### Recuperar el Servidor desde la pantalla de inicio de sesión

Antes de necesitar la recuperación, inicia sesión con una cuenta de administrador y abre **Copias y recuperación** y **Restaurar Servidor**. Pulsa **Generar código** y guárdalo fuera del Gateway: solo se muestra una vez. Si ya hay un código, **Sustituir código** pide confirmación, invalida el anterior y cierra cualquier sesión de recuperación abierta. Si no se confirma la generación, comprueba el estado antes de reintentar.

Si el proveedor de identidad no responde y en la pantalla de inicio de sesión se ofrece [**Recuperar Servidor**](/recover-server), abre esa opción. Si no aparece la opción o no tienes el código de recuperación, consulta al responsable de la instalación para recuperar el acceso. Este recorrido no se puede desbloquear con el código inicial, códigos personales de segundo factor ni la huella de la copia. Si dispones del código, introdúcelo en **Código de recuperación del Gateway**, pulsa **Continuar**.

<!-- screen:manual-recovery | Campo del código de recuperación del Gateway para restaurar el Servidor -->

### Comprobar la copia y restaurar el Servidor

> **Importante**
>
> Antes de restaurar o recuperar la conexión de los equipos, identifica la radio LoRa y la base de cada nodo. Comprueba que sus radios y antenas admiten la banda de la copia. Si no puedes identificarlas o la banda no coincide, detén la recuperación.

> **Importante**
>
> La restauración sustituye los datos del Servidor, desactiva MCP y elimina sus accesos. Antes de confirmar, comprueba el destino y conserva una copia de los datos que necesites.

1. Elige **Archivo** o **Almacenamiento de red** como origen. Si eliges **Archivo**, pulsa **Seleccionar archivo** y selecciona la copia. Para una copia en red, elige una de la lista si el destino está guardado. Si no está guardado, introduce sus datos, pulsa **Buscar copias** y elige la copia.
2. Pulsa **Comprobar copia**. Si está cifrada, introduce la contraseña y vuelve a pulsar **Comprobar copia**. En el resumen comprueba el equipo y la fecha y que la versión mostrada coincida con la del Servidor. Si hace falta, usa un instalador de esa misma versión.
3. Comprueba que la huella guardada corresponde a la clave de firma que se usó para esa copia. Si no tienes una referencia fiable, no confirmes la restauración. Introduce sus 64 caracteres hexadecimales en **Huella de recuperación de la copia**.
4. Elige el tipo de instalación original en **Tipo de instalación del Servidor**. Indica el destino en **Nombre de host o dirección IP para SSH** y verifica el acceso SSH según el apartado [Comprobar el acceso SSH](../setup/es.md#chapter-7) de puesta en marcha.
5. En **Nombre de host o dirección IP del Servidor**, usa la dirección que tenía el Servidor al crear la copia.
6. Pulsa **Revisar restauración**. Revisa el destino y el alcance y solo entonces confirma **Restaurar Servidor**.
7. Si aparece la recuperación de equipos, sigue sus indicaciones y espera al resultado final. Las conexiones pueden permanecer suspendidas hasta completar esa fase.

Tras restaurar el Servidor, revisa servicios, equipos e integraciones. Las autorizaciones de MQTT externo y PostgreSQL se excluyen de la copia exportada del Servidor y deben volver a crearse. Para MQTT comprueba el certificado y la CA del broker. Para PostgreSQL compara la huella SSH del anfitrión del túnel. Para restaurar el Gateway sigue el apartado [Restaurar desde una copia de seguridad](../setup/es.md#chapter-2) de puesta en marcha.

- [Consultar el diagnóstico y las operaciones](#chapter-18)

## 18. Consultar el diagnóstico y las operaciones

Para ejecutar diagnósticos avanzados necesitas permiso para consultar los diagnósticos y para ejecutar las comprobaciones avanzadas.

Si [**Resumen de red**](/?screen=overview) señala una incidencia, pulsa **Ver detalle** en la tarjeta del [**Gateway**](/?screen=settings&section=system&equipment=gateway) o del [**Servidor**](/?screen=settings&section=system&equipment=server). En **Estado del sistema** localiza el servicio afectado. Para un nodo consulta el apartado [Consultar lecturas y realizar escrituras](#chapter-9). El recuento distingue fallos y estados desconocidos, omite los servicios opcionales desactivados y cuenta los principales desactivados.

En [**Configuración**](/?screen=settings&section=home), abre [**Registros**](/?screen=settings&section=logs). En [**Eventos de la red**](/?screen=settings&section=logs), busca por la hora en la cronología y coteja el equipo, la operación y el resultado. Si la fecha queda fuera de lo visible, pulsa **Mostrar anteriores**.

Abre [**Diagnóstico del Gateway**](/?screen=settings&section=logs&tab=diagnostic). En pantallas pequeñas, la pestaña se llama **Diagnóstico**. Al abrirla se cargan los registros actuales. La casilla **Desplazamiento automático**, debajo de la lista, está desmarcada. Así puedes leer sin que se mueva la lista.

En **Buscar en el diagnóstico**, escribe el nombre del servicio o parte del mensaje. Cada vez que cambias la búsqueda se actualizan las coincidencias. Compara la fecha, el origen y el mensaje.

Marca **Desplazamiento automático** para seguir el registro. Las entradas nuevas aparecen al principio de la lista. Desmarca la casilla para conservar las líneas y la posición de lectura. El Gateway sigue registrando la actividad.

Si tienes permiso para exportar datos, pulsa **Descargar registros mostrados** para guardar las líneas de la lista actual.

Para seguir los eventos del Gateway en directo, abre [Diagnóstico](/?screen=settings&section=diagnostic), selecciona el Gateway e inicia el seguimiento. Filtra por componente o por nivel y detén el seguimiento al terminar.

<!-- screen:manual-diagnostic | Filtros del seguimiento en tiempo real del Gateway | Gateway · Nodo USB · Modbus · Seguimiento detenido · Iniciar seguimiento -->

### Diagnosticar un nodo por USB

> **Importante**
>
> El USB alimenta el Atom y su base. Desconecta la fuente externa de la base antes de conectar el USB y mantenla desconectada mientras lo uses.

Para seguir un nodo en tiempo real, conecta el Atom por USB al ordenador donde usas el navegador. En [**Configuración**](/?screen=settings&section=home), abre [**Diagnóstico**](/?screen=settings&section=diagnostic), selecciona [**Nodo USB**](/?screen=settings&section=diagnostic&tab=usb), pulsa **Añadir nodo USB** y autoriza el puerto. Si otra aplicación ocupa el puerto, ciérrala. Al terminar usa **Detener seguimiento**.

En [**Configuración**](/?screen=settings&section=home), abre [**Cuarentena**](/?screen=settings&section=quarantine) y consulta las muestras retenidas, su fecha de captura y el motivo. Una muestra retenida no es una muestra incorporada al histórico. Comprueba su estado antes de darla por conservada.

- [Solucionar problemas](#chapter-19)

## 19. Solucionar problemas

Localiza el síntoma y anota la hora y el equipo afectado. Si la incidencia continúa, consulta el diagnóstico de ese equipo y el estado de la última operación.

### No se abre el Gateway

Comprueba alimentación, red, dirección HTTPS y certificado. Vuelve a abrir la dirección verificada.

### Falta el histórico

Revisa la conexión al Servidor y la [**API del histórico**](/?screen=settings&section=database). Vuelve a consultar el intervalo.

### No aparece un nodo

Comprueba alimentación, radio, identidad y última comunicación. Vuelve a consultar el resumen.

### Falla una lectura Modbus

Comprueba la alimentación del dispositivo, el par A/B, el común de señal, las terminaciones, la dirección y los parámetros del puerto serie. Contrasta función y registro con su manual antes de volver a consultar.

### El navegador no detecta el Atom por USB

Usa Chrome o Edge en un ordenador, comprueba el cable de datos y libera el puerto ocupado antes de volver a seleccionarlo.

### Escritura sin confirmar

Inspecciona el dispositivo y comprueba su estado físico antes de repetir la orden.

### No llega una alerta

Revisa SMTP, el destinatario verificado y el estado de envío. Envía un mensaje de prueba si procede.

- [Consultar el diagnóstico y las operaciones](#chapter-18)

## 20. Consultar la referencia y el glosario

- **Servidor.** Equipo o despliegue que guarda el histórico, gestiona la identidad y aloja los servicios centrales y las integraciones habilitadas.
- **Gateway.** Equipo que conecta la red LoRa con el visor y el Servidor.
- **Nodo.** Equipo de campo que lee dispositivos Modbus y comunica sus datos.
- **Supernodo.** Nodo que añade comunicación NB-IoT y puede reenviar datos recibidos.
- **Dispositivo Modbus.** Equipo de campo que responde a lecturas o escrituras en el bus.
- **Bus RS-485.** Enlace compartido de los dispositivos. El par A/B transmite los datos y el común proporciona la referencia de señal.
- **Terminación.** Adaptación en los extremos del bus para reducir las reflexiones de la señal.
- **Dirección Modbus.** Número del dispositivo en el bus. Pertenece a un ámbito distinto del número de nodo, aunque ambos pueden tener el mismo valor.
- **Registro.** Dato direccionable definido por el fabricante.
- **Catálogo.** Definición vigente de dispositivos, lecturas y escrituras.
- **Lectura.** Consulta de un dato.
- **Escritura.** Orden que puede modificar el equipo.
- **Captura.** Instante en que el nodo tomó la muestra. El Servidor también registra cuándo la recibió.
- **Calidad.** Estado asociado a la muestra que indica si la lectura es válida, tiene error o no se pudo determinar su estado.
- **Último valor válido.** Lectura válida más reciente, que puede preceder al último intento.
- **Histórico.** Muestras conservadas en el Servidor.
- **Certificado.** Identifica un servicio o equipo.
- **Autoridad de certificación.** Firma certificados. El cliente comprueba la firma y si confía en la autoridad.
- **Huella.** Valor calculado a partir de una clave, un certificado o un archivo. Se compara con una referencia obtenida por un canal independiente. Para restaurar el Servidor se usa la huella SHA-256 de su clave pública de firma. El hash del archivo no sirve para este paso.

La consola admite direcciones Modbus de 1 a 247 y una trama RAW de hasta 256 bytes, incluido el CRC. MQTT externo y MCP permiten hasta 256 puntos por lista y acceso. Los límites de una operación concreta se muestran al configurarla. Las unidades y escalas dependen del dispositivo y su catálogo.

- [Añadir dispositivos Modbus](#chapter-8)

## 21. Lirki · Consultar datos o solicitar un cambio

Abre **Lirki** para consultar el manual o los datos a los que tienes acceso.

Lirki aplica los mismos permisos que el visor a cada consulta y acción.

> **Importante**
>
> ModuLinkr envía tu consulta y el contexto pertinente al proveedor configurado. Este contexto puede incluir el nombre de la pantalla y del campo, nombres del catálogo y fragmentos del manual. El uso de la API puede generar costes.

### Configurar el proveedor de IA

Si tienes permisos para configurar la IA, abre [**Asistente de IA**](/?screen=settings&section=ai), elige **Proveedor**, indica el **Modelo de IA** e introduce la **Clave API**. Si eliges **Otro (compatible con OpenAI)**, indica también la **URL del proveedor**. Pulsa **Comprobar y guardar**.

Sin ese permiso, la pantalla está en modo de solo lectura. Usa los campos correspondientes para las claves y contraseñas. Nunca las escribas en el chat.

### Consultar datos o solicitar un cambio

Si preguntas cómo hacer un cambio, Lirki te explica los pasos. Si le pides que lo haga, completa los datos que falten y revisa el destino y el efecto antes de confirmar en el chat. Revisa cada sugerencia y decide si quieres aceptarla. Para cambiar la dirección IP o la red Wi‑Fi, abre [**Configuración**](/?screen=settings&section=home). Esos cambios pueden interrumpir la conexión con el Gateway.

<!-- screen:manual-lirki | Lirki con consultas sugeridas y aviso del proveedor -->

En Vega Clara, pregunta por la última temperatura del Sector A. Compara el valor y la hora con el detalle del nodo. Si falta la muestra, comprueba cuándo se recibió la última lectura válida.

- [Consultar lecturas y realizar escrituras](#chapter-9)
- [Añadir dispositivos Modbus](#chapter-8)
- [Configurar alarmas y notificaciones](#chapter-11)
