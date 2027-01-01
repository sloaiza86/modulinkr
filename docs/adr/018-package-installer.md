# ADR-018. Instalador del paquete por equipo

1 de enero de 2027 · Aceptada

## Contexto

El actualizador instalado en la versión 1.1.0 solo conoce los archivos y servicios admitidos en aquella edición. Rechaza un paquete que incorpora un servicio nuevo. Además, la comprobación de todos los archivos de instalación puede obligar a intervenir en un equipo por un cambio que solo afecta al otro.

## Alternativas y criterio

Mantener una lista abierta de destinos permitiría instalar archivos ajenos al componente. Renovar las herramientas a mano antes de cada cambio interrumpiría el recorrido del visor y la programación de las actualizaciones.

## Decisión

Se conserva en el anfitrión el proceso que recibe la solicitud, verifica el catálogo y comprueba la copia privada del paquete. Cada paquete contiene los módulos de instalación de su equipo. La huella que se utiliza para elegirlos depende también del modo de instalación. El proceso conserva la solicitud y el bloqueo mientras se comprueba y ejecuta el instalador en un intérprete aislado.

## Consecuencias

Se pueden añadir servicios sin exigir otra acción en el visor. Se mantiene una copia del instalador anterior y se usa el código que inició cada operación para interpretar su diario. La recuperación de PostgreSQL mantiene sus controles propios. La [comprobación de actualización](../../tools/check_upgrade_path.sh) parte de la última edición publicada y rechaza pasos manuales nuevos.

El proceso que valida la firma y el formato de entrega debe poder leer el comienzo del paquete. Un cambio incompatible de ese contrato requiere una decisión previa y una transición comprobada. La [preparación de la 1.1.0](../../shared/protocol/software-updates.md#renovar-el-actualizador-del-anfitrión) se limita al paso inicial a la 1.2.0.
