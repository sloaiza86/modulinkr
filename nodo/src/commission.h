// ModuLinkr, comisionamiento por USB serial
//
// Protocolo de texto sobre la consola USB (Serial, 115200 baud) para
// identificar el nodo y cargarle un config.json sin recompilar. Es la vía
// de la fase 2 del comisionamiento: la web del gateway (o un script) habla
// este protocolo desde el Pi con el Atom conectado por USB.
//
// Comandos (una línea, terminada en \n):
//
//   CFG.HELLO
//     Identificación. Respuesta: CFG:HELLO {json} con proto, firmware,
//     estado (configurado o no), node_id, type y name si hay config, y el
//     error de validación si no lo hay.
//
//   CFG.GET
//     Config actual de la flash. Respuesta: CFG:DATA <base64> en una sola
//     línea (base64 para que los saltos de línea del JSON no rompan el
//     marco), o CFG:ERR si no hay config.
//
//   CFG.PUT <len> <sha256hex>
//     Carga de un config nuevo. El nodo responde CFG:READY y espera
//     exactamente len bytes crudos del JSON. Verifica el sha256, valida el
//     JSON con las reglas de cfg::load y, solo si todo pasa, lo graba en
//     flash, responde CFG:OK y se reinicia. Cualquier fallo responde
//     CFG:ERR <motivo> sin tocar la flash.
//
//   CFG.PUT <len> <sha256hex> <operation_id>
//     El identificador se expresa con 32 dígitos hexadecimales en minúscula.
//     CFG:READY devuelve el identificador antes de recibir los bytes.
//     CFG:OK <operation_id> saved acredita el guardado anterior al reinicio.
//     CFG:ERR <operation_id> <reason> identifica un rechazo de esa operación.
//
//   CFG.CONFIG.STATUS
//     Devuelve el último recibo USB con el UID físico, identificador, SHA-256,
//     origen numérico, estado y motivo. CFG.HELLO anuncia usb_config_status=1.
//   CFG.CONFIG.BACKUP.GET <operation_id> <sha256hex>
//     Devuelve el JSON del recibo confirmado como CFG:CONFIG.BACKUP.DATA <base64>.
//   CFG.CONFIG.BACKUP.ACK <operation_id> <sha256hex>
//     Confirma la custodia del mismo recibo y responde CFG:CONFIG.BACKUP.ACK.OK.
//
//   CFG.REMOTE.BACKUP.STATUS
//     Devuelve el recibo confirmado pendiente más antiguo del perfil actual.
//   CFG.REMOTE.BACKUP.GET <operation_id>
//     Entrega su JSON exacto como CFG:REMOTE.BACKUP.DATA <base64>.
//   CFG.REMOTE.BACKUP.ACK <operation_id>
//     Confirma que la copia de esa operación ya se guardó en el Servidor.
//   CFG.REMOTE.BACKUP.KEY <64 hex>
//     Guarda o rota la clave de la copia remota para este Atom y despliegue.
//
//   CFG.REPLACEMENT.PUT <len> <sha256hex> <operation_id>
//     Guarda el perfil retenido y reinicia. CFG:OK <operation_id> held.
//   CFG.REPLACEMENT.STATUS
//     Devuelve UID, arranque, número, operación, hash y estado de la retención.
//   CFG.REPLACEMENT.GET
//     Lee los bytes retenidos en CFG:REPLACEMENT.DATA <base64>.
//   CFG.REPLACEMENT.PERMIT <len> <sha256hex>
//     Recibe la clave pública y el permiso firmados para la prueba de red.
//   CFG.REPLACEMENT.MQTT.CSR
//     Devuelve el identificador de solicitud, la huella de catálogo y el CSR.
//   CFG.REPLACEMENT.MQTT.CATALOG
//     Devuelve el catálogo binario del perfil retenido en base64.
//   CFG.REPLACEMENT.MQTT.PROBE <len> <sha256hex>
//   CFG.REPLACEMENT.MQTT.PREPARE <len> <sha256hex>
//     Ejecutan la prueba provisional por MQTT. El recibo USB se emite tras PUBACK.
//   CFG.REPLACEMENT.MQTT.COMMIT <len> <sha256hex>
//     Verifica la autorización final y aplica el perfil preparado.
//
//   CFG.DEL
//     Borra el config de la flash, responde CFG:OK y se reinicia: el nodo
//     arranca sin configurar (LED rojo, a la espera de un CFG.PUT).
//
//   CFG.RAK.INFO
//     Consulta la radio. CFG:RAK informa versión real, aprobación y fase.
//     CFG.HELLO incluye rak_maintenance y el último estado comprobado.
//
//   CFG.RAK.BEGIN <len> <sha256hex>
//     Comprueba elegibilidad y reserva una imagen temporal en LittleFS.
//     Solo admite la identidad fijada por la política compilada.
//
//   CFG.RAK.DATA <offset> <len>
//     Responde CFG:READY y recibe de 1 a 1024 bytes. CFG:RAK confirma la
//     posición escrita. Una recepción abandonada se cancela a los 30 s.
//
//   CFG.RAK.INSTALL
//     Verifica la imagen completa, vuelve a consultar la versión y guarda
//     la identidad de recuperación antes de BOOT. La escritura YMODEM es
//     bloqueante; CFG:RAK anuncia progreso confirmado por el receptor.
//     Complete exige consultar la versión instalada. Un fallo conserva la
//     imagen y el marcador; el siguiente alta USB puede repetir el intento.
//
//   CFG.RAK.ABORT
//     Cancela la recepción temporal. No borra una recuperación pendiente.
//
// CFG.PUT exige una radio aprobada y sin mantenimiento activo. La radio
// también comprueba esa aprobación al arrancar, aunque no se use la GUI.
//
// Toda respuesta del protocolo empieza por "CFG:" y sale en una única
// escritura a Serial (una línea contigua): el cliente filtra por ese
// prefijo y los logs del firmware no la parten (la tarea NB-IoT del
// núcleo 0 también escribe en Serial).

#pragma once

#include "config.h"
#include "replacement_ticket.h"
#include "mqtt_replacement.h"

namespace commission {

// Identidad que anuncia CFG.HELLO. `config` solo se consulta si
// configured; `err` lleva el motivo cuando no lo está (config ausente o
// la regla violada).
struct Identity {
    const char*        fw_name    = nullptr;
    const char*        fw_version = nullptr;
    bool               configured = false;
    const cfg::Config* config     = nullptr;
    const char*        err        = nullptr;
    const char* (*replacement_permit)(const uint8_t*, const uint8_t*) = nullptr;
    bool (*replacement_evidence)(replacement::BootEvidence&) = nullptr;
    mqttreplacement::Transport replacement_mqtt;
    bool (*replacement_authority_installed)() = nullptr;
    bool (*install_replacement_authority)(const uint8_t*, const uint8_t*) = nullptr;
};

// El destino es el número solicitado en CFG.PUT, o cero en CFG.DEL.
void begin(const Identity& id, const char* (*prepare_samples)(uint8_t proposed_origin));

// Atiende los comandos pendientes. Llamar en cada vuelta del loop; la
// recepción del payload de CFG.PUT es bloqueante (dura lo que tarde la
// transferencia, con timeout de inactividad).
void poll();

}  // namespace commission
