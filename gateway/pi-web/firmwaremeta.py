"""Identidad del firmware leída de la aplicación ESP32 distribuida."""
from pathlib import Path
import re
import struct


def content_version(path, data):
    """Obtiene la versión de los mismos bytes que se comprueban o distribuyen."""
    offset = 0x10000 if str(path).endswith(('nodo.bin', 'lora-radio.bin')) else 0
    app = data[offset:]
    if len(app) < 288 or app[0] != 0xE9:
        return None
    if struct.unpack_from('<I', app, 32)[0] != 0xABCD5432:
        return None
    versions = set(re.findall(rb'MLFW:([0-9][0-9A-Za-z.\-]{0,18})\x00', app))
    if len(versions) != 1 or not any(app[176:208]):
        return None
    return versions.pop().decode('ascii') + '+' + app[176:182].hex()


def image_version(path):
    try:
        return content_version(path, Path(path).read_bytes())
    except (OSError, ValueError, struct.error):
        return None


def release_number(value):
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.+-]+)?', value or '')
    return tuple(map(int, match.groups())) if match else None


def comparison(installed, available):
    old, new = release_number(installed), release_number(available)
    if new is None:
        return 'unavailable'
    if old is None:
        return 'unknown'
    if old == new:
        return 'current'
    return 'older' if old > new else 'different'


def release_notes(component, version):
    notes = {
        ('node', (0, 0, 93)): ['Dirección Modbus única por dispositivo en el contrato 3.6.',
                              'La dirección indica dónde comunicar y no reprograma el dispositivo.'],
        ('node', (0, 0, 92)): ['Servidor MQTT compartido separado del perfil celular en el contrato 3.5.',
                              'Configuración interna conservada y normalizada en memoria antes de cargarla.'],
        ('node', (0, 0, 91)): ['TTL máximo situado en los parámetros LoRa compartidos del contrato 3.4.',
                              'Unidades UTF-8 de hasta ocho bytes sin truncamiento.',
                              'Lectura conservadora de la configuración interna almacenada.'],
        ('node', (0, 0, 86)): ['Configuración por Red Mesh mediante NB-IoT y relés con recorrido de vuelta.',
                              'Confirmación celular antes de reiniciar al aplicar la configuración.'],
        ('node', (0, 0, 85)): ['Mantenimiento del RAK3172-E incluido en el firmware común.',
                              'Comprobación y preparación de la radio durante el alta por USB.',
                              'Versiones posteriores desconocidas bloqueadas sin downgrade automático.'],
        ('node', (0, 0, 83)): ['Configuración limitada al contrato 3.3 y modos de diagnóstico explícitos.',
                              'Protocolo de radio 4.0 comprobado antes de recibir operaciones.',
                              'Datos pendientes protegidos por equipo, sesión y catálogo.'],
        ('node', (0, 0, 82)): ['Identidad física y sesiones persistentes para detectar identificadores repetidos.',
                              'Confirmaciones vinculadas a equipo, sesión y momento de captura.',
                              'Catálogos de medidas conservados por versión y aislamiento del despliegue.'],
        ('node', (0, 0, 78)): ['Muestreo sin ráfagas al completar el registro o tras una espera.',
                              'Espera del ACK desde la confirmación de transmisión del módulo, también en reintentos.',
                              'Protección de la recepción del ACK y recuperación ante fallos de transmisión local.'],
        ('node', (0, 0, 77)): ['Recuperación del arranque LoRa aunque falle el primer sondeo AT.',
                              'Preparación del módulo LoRa antes del reinicio por instalación OTA.',
                              'Reconocimiento del banner de reinicio y comprobación posterior de disponibilidad.'],
        ('node', (0, 0, 76)): ['Versión de prueba OTA desde 0.0.75, sin cambios funcionales.'],
        ('node', (0, 0, 75)): ['Diagnóstico permanente de comandos y respuestas del arranque LoRa por serie.',
                              'Reintento de arranque y respaldo NB-IoT independiente de la disponibilidad de LoRa.'],
        ('node', (0, 0, 73)): ['Diagnóstico celular durante OTA y al cambiar el estado del módem.',
                              'Una descarga guardada sin actividad no bloquea las tareas del nodo.'],
        ('node', (0, 0, 74)): ['Versión de prueba OTA con las correcciones de 0.0.73.'],
        ('radio', (0, 4, 1)): ['La radio descarta las líneas serie demasiado largas y vuelve a leer desde la siguiente línea.'],
        ('radio', (0, 4, 0)): ['OLED preparada para mostrar el hotspot, su clave y la IP enviados por el gateway.',
                              'PRG solicita al gateway reintentar la conexión Wi-Fi guardada.'],
        ('radio', (0, 3, 4)): ['Recepciones pendientes atendidas antes de transmitir y entre órdenes USB.'],
        ('node', (0, 0, 68)): [
            'Reinicio remoto y puesta a cero de contadores de salud por LoRa con confirmación del nodo.',
            'Protección frente a órdenes repetidas y conservación del último fallo reportado.',
            'Los relays del recorrido también deben utilizar 0.0.68 o posterior.'
        ],
        ('node', (0, 0, 61)): ['Registros de diagnóstico con tiempo, nivel, componente y evento, legibles por USB y web.'],
        ('radio', (0, 3, 3)): ['Registros de diagnóstico uniformes. Se conservan las respuestas USB que interpreta el gateway.'],
        ('node', (0, 0, 60)): ['Versión de prueba para verificar la actualización USB y la confirmación del arranque. Sin cambios funcionales respecto a 0.0.59.'],
        ('radio', (0, 3, 2)): ['Versión de prueba para verificar la actualización de la radio. Sin cambios funcionales respecto a 0.3.1.'],
        ('node', (0, 0, 59)): [
            'Comprobación del estado de MQTT y NB-IoT mediante consultas al módem cada 60 segundos.',
            'Mensajes más claros al validar la configuración del nodo.',
            'Identificación del firmware y comprobación de la imagen antes de instalar por LoRa.'
        ],
        ('radio', (0, 3, 1)): [
            'Consulta de la versión instalada por USB sin reiniciar la radio.'
        ],
    }
    return notes.get((component, release_number(version)), [])


def distribution_version(binary, source, previous):
    version = image_version(binary)
    declared = re.search(r'^#define MODULINKR_FIRMWARE_VERSION "([^"\n]+)"', Path(source).read_text())
    if not version or not declared or version.split('+')[0] != declared[1]:
        raise ValueError('El binario no corresponde a la version del codigo. Compila el firmware en VS Code antes de empaquetarlo.')
    old = image_version(previous)
    if old and comparison(old, version) == 'current' and old != version:
        raise ValueError('Esta version ya tiene otro firmware empaquetado. Incrementa la version antes de distribuir cambios.')
    return version


if __name__ == '__main__':
    import sys
    try:
        version = distribution_version(*sys.argv[1:4]) if len(sys.argv) == 4 else image_version(sys.argv[1])
    except ValueError as error:
        raise SystemExit(str(error))
    if not version:
        raise SystemExit('No se pudo identificar la compilacion del binario. Compila el firmware en VS Code antes de empaquetarlo.')
    print(version)
