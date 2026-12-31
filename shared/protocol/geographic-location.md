# Ubicación geográfica de nodos

La ubicación se declara en `node.location` desde la versión 3.7 del JSON. El bloque es opcional: su ausencia o `null` significa que el equipo no tiene ubicación configurada. No se asigna una posición por el número de nodo, por su nombre ni por las coordenadas del gateway.

## Configuración

La fuente fija conserva las coordenadas introducidas durante la configuración:

```json
"location": {
  "initial": {"latitude": 40.4168, "longitude": -3.7038},
  "source": "fixed"
}
```

La fuente Modbus conserva esas coordenadas como referencia inicial y asocia lecturas del dispositivo seleccionado:

```json
"location": {
  "initial": {"latitude": 40.4168, "longitude": -3.7038},
  "source": "modbus",
  "modbus": {
    "slave_id": 1,
    "latitude_read_id": "gps_lat",
    "longitude_read_id": "gps_lon",
    "fix_read_id": "gps_fix",
    "valid_fix_values": [1],
    "max_age_s": 60
  }
}
```

Las coordenadas se interpretan como latitud y longitud WGS84 en grados decimales, con signo. Los ejemplos son sintéticos. Antes de configurar un GPS se necesita su manual para establecer función Modbus, direcciones PDU, tipos, orden, escala, desplazamiento y significado del estado de posicionamiento. No se proporciona un mapa de registros ficticio como configuración de un equipo real. El alcance actual utiliza las conversiones escalares ya admitidas; formatos que separan hemisferio, grados y minutos o necesitan otras operaciones requieren evaluar su conversión antes de dar el equipo por soportado.

Latitud y longitud deben ser números finitos en los intervalos -90 a 90 y -180 a 180. Se admite `(0, 0)` porque es una posición real. El bloque compacto no puede superar 512 B. La fuente `fixed` rechaza un bloque `modbus` y las claves desconocidas se rechazan.

La fuente `modbus` exige un `slave_id` de 1 a 247, dos IDs diferentes de 2 a 8 caracteres ASCII minúsculos, dígitos o `_`, y `max_age_s` entero de 1 a 86400. Cada ID debe identificar una sola lectura en el catálogo completo y pertenecer al dispositivo elegido. Solo se admiten lecturas de registros 0x03 o 0x04, con escala finita no nula y desplazamiento finito. Los IDs no se deducen de etiquetas o unidades.

`fix_read_id` y `valid_fix_values` son opcionales como pareja. Cuando se declaran, la lectura es distinta de las coordenadas y la lista contiene de uno a ocho valores numéricos finitos diferentes. La comparación se hace con el valor de ingeniería que produce la lectura, después de escala y desplazamiento. Si el equipo no ofrece ese indicador o no se configura, solo puede comprobarse lectura, finitud y rango; eso no acredita por sí solo que el receptor tenga una solución GPS actual. Si el GPS mantiene coordenadas antiguas y sigue declarando un fix válido, la cadencia de muestras no permite detectar por sí sola esa congelación.

Las lecturas GPS cuentan dentro del límite actual de ocho medidas por nodo. La telemetría sigue transportando `float32`; no se promete precisión centimétrica. La resolución disponible depende de la magnitud de la coordenada, además de la precisión del receptor. El requisito de precisión debe comprobarse antes de seleccionar el GPS.

## Catálogo y transporte

El constructor añade al final del catálogo binario el JSON UTF-8 compacto de ubicación, su longitud `uint16` little-endian y el pie `0x4C 0x01`. Sin ubicación se serializa `null`, con cuatro bytes de contenido. La extensión forma parte de la huella SHA-256 del catálogo y del límite completo de 2048 B. El parser del gateway exige ese pie cuando el catálogo declara 3.7, valida longitud y JSON y contrasta las asociaciones con los descriptores de lectura.

El catálogo completo publicado por el gateway incorpora `location`. El recorrido celular fragmentado conserva el blob y su huella; el consumidor retira el pie antes de interpretar los descriptores Modbus. Las coordenadas dinámicas siguen en sus posiciones ordinarias de telemetría. No se repite la ubicación inicial ni el mapa de lecturas en cada muestra y no se cambia el protocolo de radio 4.0 por esta extensión.

La versión 3.7 incorpora la ubicación al JSON del nodo. Al importar archivos internos de las versiones 3.3 a 3.6, la normalización en memoria conserva el original y su copia de reversión sin asignar coordenadas. El [importador del Gateway](../../gateway/pi-web/frontend/src/lib/node-configuration.ts) conserva la ubicación cuando está presente. La versión exigida para una configuración nueva se especifica en [`node-config.md`](node-config.md).

## Resolución y persistencia

La posición se resuelve mediante el catálogo identificado por la huella de la propia muestra, nunca con las posiciones de lectura de un catálogo posterior. Latitud, longitud y fix deben proceder de una misma captura lógica. La adquisición Modbus puede realizar varias transacciones; esta asociación no demuestra una lectura atómica del estado interno del GPS. Esa coherencia debe comprobarse con el manual y el equipo real.

Se descartan para el marcador los valores ausentes, no finitos o fuera de rango, las lecturas con estado distinto de cero, los tamaños incompatibles y las capturas futuras respecto de la recepción. Una posición GPS válida se conserva por UID físico aunque se retire su muestra del buffer de reenvío. La fuente fija siempre presenta las coordenadas configuradas.

El orden se determina por la fecha de captura. En un mismo segundo y arranque se utiliza la secuencia circular de 16 bits, admitiendo diferencias de 1 a 32767. Una captura anterior o una repetición no sustituye la posición. Dos arranques diferentes con idéntica fecha de captura conservan la primera posición, porque no existe una secuencia compartida que permita ordenar ambas con certeza. No se mezcla la coordenada de una muestra con la de otra.

SQLite conserva `node_locations` separada del buffer acotado y utiliza los catálogos inmutables de `identity_catalogs`. Los datos celulares se procesan con las mismas reglas. Cuando un catálogo llega después de una muestra retenida por `catalog_missing`, se resuelve su posición a partir de la evidencia conservada sin fabricar ni reinsertar medidas en el histórico.

La migración `010_node_locations.sql` añade `node_location_configs` y `node_locations` a cada esquema de despliegue. Se mantiene la última configuración admitida de cada UID y no se reactiva una anterior por repetir un catálogo conocido. La misma huella con otra ubicación se registra como conflicto. El consumidor actualiza la posición dentro de la transacción de ingesta. La cuarentena conserva `read_statuses` para impedir que una materialización posterior convierta una lectura fallida en una posición válida. Se conservan las filas históricas y no se rellenan coordenadas sintéticas.

## API

La consulta local del visor es `GET /api/locations`, protegida por la sesión existente. Abre SQLite en modo de solo lectura y funciona sin acceso a la VM. La consulta remota del visor es `GET /api/datos/locations`; utiliza el cliente HTTPS y la identidad mTLS existentes para llamar a `GET /api/v1/locations` en la VM. No hay acceso SQL remoto ni retorno automático entre fuentes. Las rutas de lectura admitidas por el cliente incluyen expresamente `locations`.

La respuesta contiene `checked_at` y `nodes`. Cada nodo informa `node_id`, `device_uid`, `name`, `status`, `source`, `latitude`, `longitude`, `captured_at` y `age_s`. Una posición GPS añade la `catalog_tag` que la interpretó. El campo `identity_conflict` indica que más de un equipo reclama el número del nodo. Si la ubicación conserva una atribución verificable al UID vinculado, se devuelve junto con su estado habitual. Los tiempos son segundos Unix UTC; las coordenadas no disponibles y las fechas inexistentes son `null`.

| `status` | Significado |
| --- | --- |
| `unconfigured` | No existe una ubicación configurada. |
| `fixed` | Se utiliza la ubicación fija. |
| `initial` | Hay GPS configurado, pero todavía no existe una posición válida conocida. |
| `gps` | La última posición válida no supera `max_age_s`. |
| `last_known` | Se conserva la última posición válida con su fecha al vencer la vigencia o cuando el único respaldo es el catálogo original de esa captura. |
| `identity_conflict` | Hay una disputa o una discrepancia de UID y faltan coordenadas atribuibles. |

Durante una disputa se conserva la posición atribuible al UID previamente vinculado y se bloquean las órdenes. Las coordenadas fijas requieren un catálogo de ese mismo UID. Si el catálogo vigente falta o pertenece a otro equipo, se conserva únicamente un GPS previo cuya huella corresponda a un catálogo del UID y número observados. La antigüedad del GPS no se convierte en estado de comunicación del equipo. Las muestras y los catálogos entrantes rechazados conservan su incidencia y la última posición atribuida al equipo. La respuesta local representa lo observado por el gateway y la remota lo guardado en la VM. Una entrega celular puede llegar al servidor antes que al gateway. El fallo de SQLite o de la consulta remota produce un error de servicio, sin generar un punto `(0, 0)` ni una respuesta simulada.

## Instalación y validación

El tratamiento de la ubicación requiere que el nodo, el Gateway y el consumidor interpreten la extensión del catálogo introducida en la versión 3.7. La persistencia en el Servidor requiere la migración 010. [`node_locations.py`](../../gateway/pi-service/node_locations.py) resuelve las posiciones y [`locationapi.py`](../../gateway/pi-web/locationapi.py) expone las consultas del Gateway. El búfer no proporciona un historial completo de recorridos.

El [formulario de ubicación](../../gateway/pi-web/frontend/src/interface/controls/review/node-location-fields.jsx) permite configurar la fuente de las coordenadas. [`geography.ts`](../../gateway/pi-web/frontend/src/interface/geography.ts) asocia las posiciones con los equipos del mapa. El [manual de topología y mapa](../../docs/help/manual/es.md#3-consultar-la-topología-y-el-mapa) describe su consulta.

Las [pruebas de ubicación](../../gateway/pi-service/tests/test_node_locations.py) y las [pruebas de la API](../../gateway/pi-web/tests/test_locations_api.py) utilizan datos controlados. La precisión de las posiciones y la recepción de la señal se comprueban con el GPS instalado.
