# Puesta en marcha de ModuLinkr

## 1. Iniciar una instalación nueva

Con el Gateway instalado, inicia la configuración para instalar un Servidor o vincular uno existente.

### Antes de empezar

| Equipo | Requisito |
| --- | --- |
| Gateway | Gateway encendido y asistente abierto en el navegador. |
| Raspberry Pi | Pantalla de la radio LoRa o monitor HDMI para leer el código. Para comprobar la huella TLS, usa la consola HDMI u otra referencia independiente y fiable. |
| Servidor nuevo | Acceso a la consola del equipo de destino para comprobar la identidad del host SSH. |

[Instalar ModuLinkr en Raspberry Pi](../installation/es.md#chapter-3)

### Elegir el idioma y continuar

1. Selecciona el idioma y elige **Iniciar una instalación nueva**.
2. Lee la información de **Licencia de ModuLinkr** y pulsa **Continuar**.

<!-- screen:setup-entry | Selección de idioma e inicio de una instalación nueva o restauración -->

- [Comprobar la conexión del Gateway](#chapter-3)
- [Obtener el código de configuración y configurar LoRa](#chapter-4)
- [Elegir cómo instalar el Servidor](#chapter-5)

### Si ya tienes una copia

[Restaurar desde una copia de seguridad](#chapter-2)

## 2. Restaurar desde una copia de seguridad

> **Importante**
>
> La restauración reemplaza los datos del Gateway si eliges solo ese equipo, o los del Gateway y del Servidor si eliges ambos. Comprueba origen, fecha, versión y destino antes de confirmar. Si la copia está cifrada, prepara su contraseña. Para restaurar el Servidor necesitas también la huella de recuperación guardada aparte. Esta huella es distinta de la huella TLS del Gateway y de la huella de la clave SSH del Servidor. Si usas SFTP para el almacenamiento, su huella SSH identifica el destino de almacenamiento y se comprueba por separado.

Antes de restaurar o recuperar la conexión de los equipos, identifica la radio LoRa y la base de cada nodo. Comprueba que sus radios y antenas admiten la banda de la copia. Si no puedes identificarlas o la banda no coincide, detén la recuperación.

La huella de recuperación del Servidor identifica su clave pública de firma. Consta de 64 caracteres hexadecimales (SHA-256). Para cualquier copia, incluso automática, usa la huella que estaba vigente al crearla. Si no tienes una referencia fiable, no confirmes la restauración.

### Abrir el asistente de restauración

Selecciona el idioma y elige **Restaurar desde una copia de seguridad**. Lee la información de **Licencia de ModuLinkr** y pulsa **Continuar**.

### Comprobar las copias y restaurar

1. Tras completar los apartados [Comprobar la conexión del Gateway](#chapter-3) y [Obtener el código de configuración y configurar LoRa](#chapter-4), elige **Solo el Gateway** o **Gateway y Servidor**.
2. Prepara la copia del Gateway y, si restauras ambos equipos, también la del Servidor. Para cada copia, selecciona **Archivo** o **Almacenamiento de red**.
   - En almacenamiento de red, si el destino está guardado elige una copia de la lista. Si no está guardado, introduce sus datos, pulsa **Buscar copias** y elige la copia.
   - Pulsa **Comprobar copia**. Si pide contraseña, introdúcela y vuelve a pulsar **Comprobar copia**.
   - Comprueba la fecha mostrada y usa los datos conservados de la copia para identificar el equipo y la versión.
3. Cuando las copias estén comprobadas, pulsa **Continuar**. En **Tipo de instalación del Servidor** elige el tipo de instalación original y en **Nombre de host o dirección IP para SSH** indica el destino SSH. Configura el acceso según el apartado [Comprobar el acceso SSH](#chapter-7), tanto si restauras solo el Gateway como si restauras ambos.
4. En **Nombre de host o dirección IP del Servidor** indica la dirección del Servidor.
   - Para restaurarlo, usa la dirección que tenía al crear la copia e introduce en **Huella de la copia del Servidor** los 64 caracteres guardados por separado.
   - Si se sustituye el Gateway, conserva la dirección HTTPS anterior cuando el asistente lo exija.
   - Para restaurar el Servidor, comprueba que su versión coincide con la de la copia. Usa un instalador de esa misma versión.
5. Pulsa **Restaurar**, revisa el alcance y el efecto y confirma con **Restaurar** en el diálogo solo si son correctos. Al restaurar ambos, se restaura primero el Servidor y después el Gateway. Si se restaura solo el Gateway, se vincula al Servidor existente sin sustituir sus datos.

Si aparece la recuperación de equipos, pulsa **Verificar registro**. Si no puedes verificarlo, el asistente ofrece **Volver a acreditar equipos**. Esta opción emite credenciales nuevas y conserva las fichas y el historial. Revisa el efecto antes de confirmar. Las conexiones están suspendidas hasta completar esa fase. Si se pierde la conexión, comprueba el estado antes de repetir. Revisa las integraciones tras restaurar según el apartado [Crear y restaurar copias de seguridad](../manual/es.md#chapter-17) del manual de usuario.

<!-- screen:setup-recovery | Selección del alcance y del origen de la copia en el asistente de recuperación -->

## 3. Comprobar la conexión del Gateway

El asistente muestra la plataforma, la dirección y el estado de red. Si usas Docker Compose, comprueba la red y el acceso USB en el anfitrión.

En Raspberry Pi, si la pantalla de la radio LoRa muestra los datos del punto de acceso de recuperación, conecta el ordenador a esa red Wi-Fi con la clave indicada y abre la dirección que aparece en la pantalla. En **Recuperar conexión Wi-Fi** introduce los datos de la red de destino en **Nombre de la red Wi-Fi** y **Contraseña de la red**, y pulsa **Conectar a la red**. La conexión con el punto de acceso puede cortarse. Vuelve a conectar el ordenador a la red de destino, abre la dirección indicada por el Gateway y comprueba el estado.

<!-- screen:setup-gateway | Estado de red y dirección del Gateway en el asistente -->

[Obtener el código de configuración y configurar LoRa](#chapter-4)

## 4. Obtener el código de configuración y configurar LoRa

El código de configuración tiene ocho dígitos, dura 15 minutos y se invalida al utilizarse o tras seis intentos fallidos. No es el código de verificación en dos pasos ni la contraseña.

### Raspberry Pi

En la pantalla de la radio LoRa puedes consultar la IP y el código de configuración. También puedes leerlos en la consola HDMI de la Raspberry Pi, que muestra además la huella TLS. La radio es necesaria para la comunicación LoRa en ambos casos.

Busca la Raspberry Pi en la lista de clientes DHCP del router. Comprueba que la IPv4 coincida con la reserva o con la dirección que te ha facilitado el administrador de red. Desde un equipo de la misma red, abre por HTTPS esa dirección con la ruta `/setup`.

> La dirección IP permite localizar el Gateway. Antes de autorizar la instalación del firmware o introducir el código, comprueba la huella TLS con la consola HDMI u otra referencia independiente y fiable del mismo Gateway. Si no puedes comprobarla o no coincide, detente.

<!-- figure:07 | Dirección IP y código de configuración de ocho dígitos en la pantalla de la radio LoRa -->

### Docker Compose

Si usas Docker Compose, consulta el código y `TLS SHA-256` en la salida del comando del anfitrión.

### Linux

En el PC con Linux nativo, consulta el código y `TLS SHA-256` en el terminal donde ejecutaste el instalador.

### Verificar la identidad del Gateway

> **Importante**
>
> Antes de introducir credenciales, compara la huella SHA-256 del certificado del Gateway o de su autoridad de confianza, según corresponda, con una referencia fiable del mismo Gateway, obtenida de la consola HDMI de la Pi, de la salida del comando del contenedor o de otro canal independiente y fiable.

El valor `TLS SHA-256` puede corresponder a una autoridad certificadora. En ese caso, comprueba también que el certificado del Gateway forme una cadena válida hasta esa autoridad y cubra la dirección de acceso.

Si no puedes comprobar lo anterior, no tienes una referencia fiable o la huella no coincide, detén el proceso y no introduzcas el código ni otras credenciales.

### Raspberry Pi · Si la radio LoRa no muestra el código

Si ya ves el código, conserva el firmware instalado. Si la radio es nueva o tiene la pantalla en blanco, puedes prepararla antes de introducir el código. Esta opción solo está disponible durante la configuración inicial con la imagen de Raspberry Pi.

> La instalación del firmware sustituye el contenido de la placa. Si no puedes confirmar el modelo y el puerto, no continúes.

<!-- screen:setup-first-radio | Confirmación del modelo y del reemplazo del firmware antes de desbloquear el Gateway | Confirmo que es una Heltec WiFi LoRa 32 V3 y autorizo sustituir su firmware · Confirmar y continuar -->

1. En la pantalla del código, pulsa **Preparar la radio LoRa**. Comprueba que la placa lleva la referencia **Heltec WiFi LoRa 32 V3**.
2. Marca **Confirmo que es una Heltec WiFi LoRa 32 V3 y autorizo sustituir su firmware** y pulsa **Confirmar y continuar**. Deja la antena conectada.
3. Espera a que el asistente te lo indique. A partir de ese momento dispones de 90 segundos en total para desconectar la radio de la Raspberry Pi y volver a conectar la misma placa al mismo puerto USB.
4. Espera a que el Gateway compruebe el puerto y la compatibilidad. Durante la grabación, mantén conectados el cable USB y la alimentación. El Gateway usa el firmware incluido. Tras el reinicio, lee el código vigente en la pantalla de la radio.

Si hay varios dispositivos posibles, la placa ha cambiado o no se completa la confirmación, revisa la conexión antes de repetir la preparación. Puedes consultar el código por HDMI.

### Introducir el código

Escribe el código en **Código de configuración** y pulsa **Desbloquear Gateway**.

Después de verificar el código, el Gateway sigue el procedimiento habitual de preparación de la radio LoRa en Raspberry Pi, Linux y Docker Compose.

### Renovar el código si ha caducado

Sin una sesión de configuración activa, los siguientes procedimientos permiten obtener el código vigente o generar otro si ha caducado o se ha invalidado.

En el equipo con Linux nativo, ejecuta `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` en un terminal privado, desde cualquier directorio y sin redirigir la salida.

Si usas Docker Compose, ejecuta este comando en el anfitrión. El cuarto archivo mantiene la conexión con el servicio de actualizaciones.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

En Raspberry Pi necesitas acceso administrativo a la Pi. Usa un terminal con `sudo`, mediante una sesión remota ya disponible o una pantalla HDMI y un teclado local en un puerto adecuado. En Zero 2 W, usa el concentrador OTG que comparte con la radio. Ejecuta este comando. El resultado del servicio aparece en la consola HDMI, no en la sesión remota. La pantalla de la placa puede volver a mostrar el código si la radio está conectada. Sin acceso administrativo, este procedimiento no permite renovarlo. Si hay una instalación en curso, comprueba su estado antes de intervenir.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Preparar la radio LoRa

En «Preparar la radio LoRa», el Gateway comprueba la radio por USB. Si ya está lista, conserva el firmware instalado. Si no responde, revisa el cable de datos y el puerto y pulsa «Comprobar de nuevo». La falta de respuesta no identifica la placa.

<!-- screen:setup-heltec | Comprobación de la radio LoRa y puerto USB asignado | La radio no ha respondido · /dev/ttyUSB0 · Comprobar de nuevo -->

Si hace falta instalar o actualizar el firmware, comprueba la referencia impresa en la placa y el puerto USB que le corresponde. Confirma el modelo Heltec WiFi LoRa 32 V3 y el puerto solo si has identificado ambos. Pulsa «Instalar firmware» o «Actualizar firmware», según corresponda. El Gateway usa la imagen incluida. Mantén la alimentación y el cable USB conectados hasta que el Gateway confirme que la radio está lista tras reiniciarse.

<!-- screen:setup-heltec-confirm | Confirmación del modelo y del puerto antes de instalar el firmware | Confirma que la placa conectada a /dev/ttyUSB0 es una Heltec WiFi LoRa 32 V3. El Gateway sustituirá el firmware de esa placa por la versión 1.0.0 y la reiniciará. -->

Cuando el Gateway confirme que la radio LoRa está lista, pulsa «Continuar a Red LoRa». Antes de seleccionar, dar de alta o recuperar un equipo, lee la referencia impresa en la radio LoRa y en la base LoRa del nodo. Comprueba en la etiqueta o ficha del fabricante que cada radio y su antena admiten la banda elegida.

<!-- screen:setup-heltec-ready | Radio LoRa lista para configurar la red LoRa | Versión instalada 1.0.0 · Continuar a Red LoRa -->

### Configurar la red LoRa

> **Importante**
>
> EU868 requiere una radio LoRa HF y CN470 una radio LoRa LF. En AS923, comprueba la variante regional y la referencia de la base. Si la referencia es ilegible o la banda no coincide, detén el proceso hasta identificar el equipo y la antena. La comprobación por USB no identifica la antena ni la banda. La confirmación del perfil solo indica que la radio aceptó los parámetros. Una pérdida de enlace en servicio no demuestra por sí sola una incompatibilidad.

<!-- screen:setup-radio | Configuración de región y variante de radio LoRa del Gateway -->

### Iniciar una instalación nueva

A continuación aparece **Red LoRa**. En una instalación nueva, selecciona **Región** y **Variante de la radio LoRa** según la radio, la antena y el lugar de uso. Revisa frecuencia, ancho de banda, factor de dispersión y potencia conforme a los equipos y la normativa local. Marca **He comprobado que la antena corresponde a esta banda.** y pulsa **Continuar al Servidor**. El asistente aplica el perfil y espera la confirmación de la radio. Si falla, revisa la conexión USB, la banda y los parámetros antes de reintentar.

[Elegir cómo instalar el Servidor](#chapter-5)

### Restaurar desde una copia de seguridad

En una restauración, selecciona la variante de la radio de destino, marca **He comprobado que la antena es compatible con la radio instalada.** y pulsa **Continuar**. Se utilizará la configuración de red de la copia y la banda de la radio debe ser compatible.

[Restaurar desde una copia de seguridad](#chapter-2)

## 5. Elegir cómo instalar el Servidor

Para un Servidor ya instalado elige **Vincular uno existente** y sigue el apartado [Vincular un Servidor existente](#chapter-6). Para uno nuevo, elige **Instalar uno nuevo** y selecciona **Instalar en una máquina virtual** o **Instalar en contenedores**.

La instalación nativa ejecuta los servicios en la máquina virtual. Docker los ejecuta en contenedores y Docker Compose reúne su configuración y los inicia. El destino necesita Linux compatible, red, Python 3, una cuenta SSH con acceso a `sudo` y espacio para los datos. Los instaladores están orientados a Ubuntu o Debian con `apt` y `systemd`. Para contenedores deben estar disponibles también Docker y Docker Compose. Si Gateway y Servidor usan Docker, pueden compartir el anfitrión en proyectos separados. Para instalar uno nuevo, consulta el acceso SSH del apartado [Comprobar el acceso SSH](#chapter-7).

### Instalar el Servidor de forma nativa

Elige esta opción para ejecutar los servicios directamente en una máquina virtual Linux. Por ejemplo, la instalación ficticia Vega Clara puede usar una máquina virtual independiente del Gateway. Prepara una máquina compatible, red, espacio y una cuenta SSH con acceso a sudo. La instalación nativa del Servidor no utiliza las imágenes de Docker.

1. Elige **Instalar uno nuevo** y **Instalar en una máquina virtual**.
2. Indica el destino, autoriza la clave y verifica la identidad y el acceso SSH según el apartado [Comprobar el acceso SSH](#chapter-7).
3. Configura los certificados y la cuenta según los apartados [Configurar los certificados](#chapter-8) y [Crear la cuenta de administrador](#chapter-9). Pulsa **Crear cuenta e instalar**.

Al terminar, comprueba el estado del Servidor en el resumen. Si se rechaza SSH, revisa el usuario, la clave autorizada y la huella antes de repetir.

<!-- screen:setup-server | Selección de instalación del Servidor en una máquina virtual -->

### Instalar el Servidor en contenedores

Elige esta opción para ejecutar los servicios en Docker Compose. Necesitas un anfitrión Linux compatible con Docker, Compose, acceso SSH con sudo, red y espacio para los datos. En el ejemplo de Vega Clara puede usarse un anfitrión independiente. Si ambos usan Docker, Gateway y Servidor pueden compartir anfitrión en proyectos separados.

Si compartes el anfitrión con el Gateway, usa Compose 2.24.4 o posterior con `!override`. Para usar la imagen del Servidor en otro anfitrión, antes de iniciar el asistente repite allí la preparación de [Docker Compose](../installation/es.md#chapter-4) hasta cargar las imágenes. Verifica el paquete para la arquitectura de ese equipo. No arranques otro Gateway.

El asistente comprueba `/opt/modulinkr-compose/server-image` y la imagen cargada. Si falta el archivo, construye la imagen del Servidor desde el paquete firmado y necesita acceso a la red. Si el archivo existe y no coincide la versión, la arquitectura o el identificador de imagen, la instalación se detiene sin usar ni reconstruir la imagen. Revisa el paquete y la imagen cargada. No borres el archivo para forzar la compilación.

1. Elige **Instalar uno nuevo** y **Instalar en contenedores**.
2. Indica el destino y verifica identidad y acceso SSH según el apartado [Comprobar el acceso SSH](#chapter-7). Comprueba también Docker y Compose en el anfitrión.
3. Configura los certificados y la cuenta según los apartados [Configurar los certificados](#chapter-8) y [Crear la cuenta de administrador](#chapter-9). Pulsa **Crear cuenta e instalar**.

Comprueba el resultado del Servidor en el resumen. Si se pierde la conexión, consulta el estado de la instalación antes de iniciar otro intento. Al instalar el Servidor en contenedores, el asistente instala también su propio servicio de actualizaciones en el anfitrión (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Configuración del Servidor en contenedores -->

[Resolver problemas de puesta en marcha](#chapter-12)

## 6. Vincular un Servidor existente

El administrador debe haber preparado en el Gateway el perfil protegido específico para esta instalación y esa URL. No se carga ningún archivo en el asistente. Escribe la URL en **Dirección HTTPS del Servidor** y pulsa **Comprobar conexión**. La comprobación valida el perfil local, no las credenciales de administrador. Continúa con el certificado del Gateway en el apartado [Configurar los certificados](#chapter-8). El certificado del Servidor se conserva.

En Vega Clara, tras comprobar la conexión debe aparecer **Perfil de vinculación comprobado**. Si falta el perfil o no coincide, verifica la dirección y solicita al responsable de la instalación que prepare el perfil correcto en el Gateway.

<!-- screen:setup-link | Vinculación de un Servidor existente -->

## 7. Comprobar el acceso SSH

1. Para una instalación nueva usa **Nombre de host o dirección IP**. Para restauración, elige **Tipo de instalación del Servidor** y usa **Nombre de host o dirección IP para SSH** para el equipo de destino. Autoriza en la cuenta SSH del destino la **Clave pública SSH** que muestra el asistente. Obtén por separado la huella SHA-256 de la clave SSH del host en su consola o en el panel del proveedor.
2. Pulsa **Verificar identidad del host**. Si aparece el diálogo, compara la huella presentada con la obtenida por un canal independiente. Si aparece el botón **Verificar huella**, púlsalo. Introduce en **Huella SSH esperada** la huella independiente cuando se muestre el campo, y pulsa **Continuar** solo si coincide. Si el host ya es de confianza, el diálogo puede omitirse. Si la huella ha cambiado o no coincide, detén la operación hasta verificar la identidad.
3. Introduce **Nombre de usuario SSH** y pulsa **Comprobar acceso SSH**. Si se solicita **Contraseña de sudo**, introduce la contraseña de la cuenta Linux con la que se instala el Servidor. No la confundas con la contraseña de la copia o la del almacenamiento de red. Si instalas un Servidor nuevo, continúa con los certificados del apartado [Configurar los certificados](#chapter-8). Si restauras, vuelve al apartado [Restaurar desde una copia de seguridad](#chapter-2).

Tras completar la instalación o restauración, cuando ya no necesites reintentos, retira de la cuenta SSH del destino solo la clave pública temporal de instalación. Conserva las demás claves autorizadas.

<!-- screen:setup-ssh | Huella de la clave SSH del equipo en el diálogo de comprobación -->

## 8. Configurar los certificados

Para HTTPS del Gateway el asistente ofrece **Generar certificado local** o **Importar certificado**. Comprueba la dirección de acceso, que puede ser una IPv4 o un nombre DNS válido. Si importas un certificado, proporciona la cadena PEM, su clave privada y el certificado de la CA cuando corresponda. En una instalación nueva configura también el certificado del Servidor. Solo el Servidor ofrece **Emitir con Let’s Encrypt**, que requiere un dominio público y validación DNS preparada. Al vincular un Servidor existente se conserva su certificado y solo se configura el del Gateway.

Comprueba que cada certificado cubre la dirección utilizada y corresponde a su clave. Pulsa **Continuar a la cuenta**. El certificado de la CA del Gateway, si se ofrece para descarga, se obtiene al finalizar como indica el apartado [Completar la activación](#chapter-11).

<!-- screen:setup-certificates | Certificados del Gateway y del Servidor | HTTPS del Gateway · TLS del Servidor · Generar certificado local -->

[Crear la cuenta de administrador](#chapter-9)

## 9. Crear la cuenta de administrador

La cuenta que necesitas depende de cómo se haya preparado el Servidor.

### Iniciar una instalación nueva

Para una instalación nueva, en **Nombre de usuario** escribe un nombre de 1 a 64 caracteres. Empieza por una letra minúscula (`a-z`). Después solo se admiten `a-z`, `0-9`, punto, guion y guion bajo. Introduce y confirma una contraseña de 12 a 256 caracteres sin caracteres de control. Pulsa **Crear cuenta e instalar** y observa el progreso hasta que el resumen muestre el resultado de los servicios.

<!-- screen:setup-account | Creación de la cuenta de administrador | Nombre de usuario · Contraseña · Confirmar contraseña -->

### Vincular un Servidor existente

Para un Servidor existente usa su cuenta de administrador y pulsa **Vincular Servidor**. Espera al resultado de la vinculación. Si falla o queda incierto, consulta el estado antes de repetir.

[Configurar la verificación en dos pasos](#chapter-10)

## 10. Configurar la verificación en dos pasos

Ten a mano la aplicación de autenticación y un lugar seguro para guardar los códigos de recuperación.

### Iniciar una instalación nueva

En una instalación nueva, cuando los servicios estén listos, pulsa **Configurar verificación en dos pasos**. Añade la cuenta a una aplicación de autenticación con el QR o la clave manual. Introduce el código actual en **Código de verificación** y pulsa **Verificar código**. Si aparece la pantalla de recuperación, guarda los códigos de un solo uso, marca **He guardado mis códigos de recuperación** y pulsa **Continuar**.

### Vincular un Servidor existente

Al vincular un Servidor existente pulsa **Verificar acceso**. Introduce la cuenta y contraseña si se solicitan y completa el segundo factor o la recuperación que muestre la pantalla. Si se rechaza un código, comprueba la cuenta y la hora del dispositivo. Guarda el código de recuperación del Gateway aparte de los códigos personales. Marca **He guardado el código** y pulsa **Finalizar configuración**.

<!-- screen:setup-two-factor | Campo para introducir el código de verificación en dos pasos -->

[Completar la activación](#chapter-11)

## 11. Completar la activación

Cuando aparezca **ModuLinkr está listo**, revisa el resultado. Si aparece **Descargar certificado de la CA**, pulsa el botón e instala el certificado de la CA en el almacén de confianza del ordenador o dispositivo desde el que abrirás el Gateway. Comprueba que el certificado HTTPS presentado corresponde a la dirección del Gateway.

Pulsa **Ir al Gateway**. Aparece primero la bienvenida, que puedes cerrar con **Omitir**. Después inicia sesión con la cuenta y el segundo factor. Si un servicio sigue pendiente o falla, revisa su estado antes de considerar operativa la red.

<!-- screen:setup-ready | Resumen de activación y acceso al Gateway -->

[Obtener la primera lectura](../manual/es.md#chapter-1)

## 12. Resolver problemas de puesta en marcha

> **Importante**
>
> Comprueba el estado antes de repetir una instalación interrumpida.

### Conexión interrumpida

Si el navegador pierde la conexión, la instalación puede seguir en curso. Recupera el acceso al Gateway y pulsa **Comprobar estado** o **Volver a comprobar** antes de iniciar otro intento. Si el Servidor está disponible, utiliza **Reanudar instalación** cuando aparezca. Pulsa **Ver detalles** para consultar la etapa del fallo y, si está disponible, **Descargar diagnóstico**.

### Error de instalación

Según el error, comprueba la conexión USB de datos de la radio, que el paquete firmado esté completo y que la clave SSH y el acceso a `sudo` estén autorizados.

### Sesión caducada

Si se indica que la sesión de configuración ha caducado, obtén un código según el apartado [Obtener el código de configuración y configurar LoRa](#chapter-4) y desbloquea de nuevo. Comprueba el estado antes de repetir una operación. Si se muestra una clave SSH nueva, autorízala y comprueba el acceso como indica el apartado [Comprobar el acceso SSH](#chapter-7).
