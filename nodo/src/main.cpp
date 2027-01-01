#define MODULINKR_FIRMWARE_VERSION "1.1.0"
#include "mqtt_identity.h"
#include "catalog_transport.h"
#include "status_led.h"
#include "../../shared/diagnostic_log.h"
#include "../../shared/firmware_identity.h"
// ModuLinkr, firmware del nodo (V2)
// Modo H7: configuración por config.json (node-config.md schema 3.x).
//
//   - El config.json dicta la identidad del nodo, la red LoRa y mesh, el
//     bloque NB-IoT y el bus Modbus completo. Desde la fase 2 del
//     comisionamiento vive en la flash del nodo (/config.json en
//     LittleFS, configstore.h) y se carga por USB (commission.h): el
//     binario es único, sin build_flags de despliegue.
//   - El rol de supernodo ya no es de compilación: lo decide node.type en
//     runtime (un solo firmware, dos configs).
//   - El sensor cableado desaparece: el sampler recorre devices[]/reads[]
//     del config, convierte cada lectura (type, byte_order, scale, offset)
//     y arma el payload TELEMETRY en el orden del spec.
//   - Config inválido: el arranque se detiene con LED rojo y la regla
//     violada en el log (node-config.md §1).
//
// Conserva completas las fases anteriores: ACK extremo a extremo (H4),
// mesh en árbol (H5), respaldo NB-IoT distribuido (H6) y la capa MAC
// (CAD, backoff, mac.md).
//
// v2.1 (10-jul-2026), registro y timestamps (frame-format.md §13):
//   - Al adoptar padre, el nodo se registra en el gateway (NODE_REGISTER
//     con el catálogo de reads/writes del config) y no emite telemetría
//     LoRa hasta recibir el WELCOME (hora + estado).
//   - Reloj del sistema en nodeclock: WELCOME y epoch de cada beacon lo
//     sincronizan.
//   - TELEMETRY lleva el ts de captura (inmutable en reintentos, custodia
//     y batch: es la identidad (origin, ts, seq) extremo a extremo).
//   - El seq es efímero: nace en 1 en cada boot, nadie lo persiste.
//
// v3.0 (16-jul-2026), hora estricta y telemetría MQTT unificada:
//   - Sin hora sincronizada no se muestrea (frame-format.md §13.4): toda
//     muestra nace con ts válido y desaparecen boot_id y clock_synced.
//   - Obtención de hora activa: el supernodo pide NTP desde que el módem
//     está listo (ntpTick); el nodo huérfano emite SN_REQUEST también con
//     la cola vacía, solo para el epoch del SN_OFFER (ya estaba en v2.3).
//   - El batch pasa a ser el mensaje de telemetría unificado de
//     batch-format.md: {schema_version, samples[], debug?}. El sobre
//     debug (publisher, batch_id, trigger, fw_version) lo gobierna
//     nbiot.debug del config.
//   - TELEMETRY con ts=0 es inválida: el supernodo la rechaza en custodia
//     con ACK DECODE_ERROR (spec §10 regla 11), igual que el gateway.
//
// v3.3 (24-jul-2026), comisionamiento por USB (fase 2):
//   - El config deja de viajar embebido en el binario: vive en
//     /config.json (LittleFS) y se carga, reemplaza o borra por el
//     protocolo CFG.* de la consola USB (commission.h) sin recompilar.
//   - Sin config válido (ausente o inválido) el nodo no opera: LED rojo
//     parpadeando y el protocolo de comisionamiento a la espera; el log
//     distingue el motivo.
//
// Asignacion de UART (resolucion del conflicto, ver nodo/README.md):
//   Modbus  SoftwareSerial  GPIO 33 RX / GPIO 23 TX  (baud del config)
//   LoRa    Serial1         GPIO 19 RX / GPIO 22 TX  a 115200
//   NB-IoT  Serial2         GPIO 32 RX / GPIO 26 TX  a 115200
//   Consola Serial (UART0)  USB CDC via CP2104       a 115200

#include <Arduino.h>
#include <M5Atom.h>
#include <SoftwareSerial.h>
#include <ArduinoJson.h>
#include <algorithm>
#include <cmath>
#include <esp_random.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <cstring>
#include <cstdio>
#include <memory>
#include <new>
#include <optional>

#include "modbus.h"
#include "lora.h"
#include "route_trace.h"
#include "pending.h"
#include "protocol.h"
#include "mesh.h"
#include "outbox.h"
#include "nbiot_service.h"
#include "config.h"
#include "device_identity.h"
#include "gateway_recovery_key.h"
#include "gateway_recovery_radio.h"
#include "gateway_recovery_state.h"
#include "configstore.h"
#include "commission.h"
#include "rak_maintenance.h"
#include "replacement_candidate.h"
#include "replacement_relay.h"
#include "sampler.h"
#include "write_commands.h"
#include "raw_commands.h"
#include "nodeclock.h"
#include "health.h"
#include "cfgota.h"
#include "remote_config.h"
#include "remote_config_backup.h"
#include <mbedtls/platform_util.h>
#include "fwota.h"
#include "firmware_network.h"
#include "fwbcast.h"

// Aplaza la confirmación de una imagen recién instalada (v3.7, spec §18.6).
//
// El núcleo Arduino declara esta función como símbolo débil que devuelve false,
// y con ese valor confirma la imagen nueva nada más arrancar, antes de que el
// programa haya ejecutado una sola línea. Con la reversión del gestor de
// arranque activada eso desarma la red de seguridad justo cuando más falta
// hace: la imagen quedaría confirmada sin saber todavía si el nodo comunica.
//
// Definirla aquí anula la débil del núcleo y devuelve la decisión al firmware,
// que confirma en trialFwTick al registrarse en la malla. Va fuera del espacio
// de nombres anónimo y con enlace C porque el núcleo la busca por ese nombre
// exacto, sin decorar.
extern "C" bool verifyRollbackLater() { return true; }

const char* applyGatewayRecoveryConfiguration(const gateway_recovery_state::Local&,
                                              const gateway_recovery_state::LiveChallenge&, uint64_t);

const char* prepareConfigSamples(uint8_t proposed_origin);

namespace {

constexpr const char* kFirmwareName    = "ModuLinkr/nodo";
static_assert(cfg::kMaxCustodySamples == Outbox::kCapacity, "Custody quota must match outbox capacity");


// Pines fijos del hardware (no son configuración del despliegue).
constexpr int8_t kRs485RxPin = 33;   // Modbus (SoftwareSerial)
constexpr int8_t kRs485TxPin = 23;
constexpr int8_t kLoraRxPin  = 19;   // LoRa (Serial1)
constexpr int8_t kLoraTxPin  = 22;
constexpr int8_t kNbiotRxPin = 32;   // NB-IoT (Serial2)
constexpr int8_t kNbiotTxPin = 26;
constexpr uint32_t kNbiotBaud = 115200;

// Coding rate fijo 4/5 (el spec no lo parametriza).
constexpr uint8_t kLoraCrIndex = 0;

// Backoff de reintentos (MAC, mac.md §4.4). El tiempo de espera del ACK
// arranca en lora.ack_timeout_ms y se duplica por cada reintento, con
// techo, mas un jitter aleatorio que desincroniza nodos que reintentan a
// la vez. El primer envio usa el timeout pelado; el jitter solo entra en
// reintentos.
constexpr uint32_t kBackoffCapMs    = 12000;  // techo del intervalo base
constexpr uint32_t kBackoffJitterMs = 500;    // jitter maximo anadido

// Política del fallback NB-IoT (constantes del firmware, no del config).
constexpr uint32_t kSnBackoffMinMs   = 5000;
constexpr uint32_t kSnBackoffMaxMs   = 60000;
constexpr uint32_t kBatchCoalesceMs  = 2000;  // agrupado corto antes de publicar
constexpr size_t   kBatchMaxSamples  = 16;
// La espera del recibo de PostgreSQL empieza cuando termina el envío al módem.
constexpr uint32_t kBatchAckTimeoutMs = 30000;

// HEARTBEAT periódico (v3.1, frame-format.md §6): transporta el contador
// de aire tx_ms para el duty cycle medido en el transmisor. Sin ACK; la
// pérdida de un reporte la absorbe el esquema de deltas del receptor.
constexpr uint32_t kHeartbeatPeriodMs = 60000;

// Ventana de guarda tras enviar telemetría (razonamiento en lora.h,
// holdQueue). El ACK del gateway tarda unos 220 ms medidos en banco; medio
// segundo lo cubre con holgura y no retrasa de forma apreciable las tramas
// best-effort, que esperan al siguiente tick de 1 Hz.
constexpr uint32_t kAckGuardMs = protocol::kGatewayReplyMarginMs;

#if defined(MODEM_SIM7028)
constexpr const char* kModemLabel = "SIM7028";
#elif defined(MODEM_SIM7080G)
constexpr const char* kModemLabel = "SIM7080G";
#else
constexpr const char* kModemLabel = "?";
#endif

// Configuración del dispositivo, cargada de /config.json (LittleFS) en
// setup(). Todo parámetro de despliegue (identidad, red, mesh, NB-IoT,
// Modbus) sale de aquí (node-config.md schema 3.x).
cfg::Config g_cfg;

// Estado del comisionamiento (fase 2): sin config válido el nodo no opera
// y el loop queda en modo espera atendiendo el protocolo CFG.* por USB.
bool g_configured  = false;
bool g_cfg_missing = false;   // config ausente o inválido (solo para el log)
bool g_gateway_recovery_blocked = false;
char g_cfg_err[96] = {0};

// El UID físico evita que dos nodos con el mismo ID se expulsen del broker.
char g_client_id[24] = {0};

// Instancias globales.
EspSoftwareSerial::UART modbus_uart;
ModbusRTU               modbus;
LoraP2P                 lora;
PendingQueue            pending;
Mesh                    mesh;
Outbox                  outbox;
NbiotService            nbsvc;
Sampler                 sampler;

// Contadores (los de Modbus viven ahora en el sampler).
uint32_t g_lora_ok    = 0;   // tramas aceptadas por el módulo (TX)
uint32_t g_lora_err   = 0;   // fallos de TX
uint32_t g_lora_acked = 0;   // tramas confirmadas por el gateway
uint32_t g_lora_retx  = 0;   // retransmisiones emitidas
uint32_t g_lora_retained = 0;  // Muestras nuevas guardadas al agotar los reintentos.
uint32_t g_relay_up   = 0;   // tramas ajenas relevadas hacia el gateway
uint32_t g_relay_down = 0;   // ACKs ajenos relevados hacia abajo
uint32_t g_echoes     = 0;   // beacons re-emitidos
uint32_t g_custody_rx = 0;   // muestras ajenas aceptadas en custodia (supernodo)
uint32_t g_batches    = 0;   // batches encolados a NB-IoT
uint32_t g_batch_id   = 0;

uint16_t g_expected_receipt_mask = 0;
uint32_t g_receipt_wait_start_ms = 0;
uint16_t g_lora_seq   = 0;

bool g_lora_ready = false;

// El seq es EFÍMERO desde v2.1 (frame-format.md §2.6): nace en 1 en cada
// boot y nadie lo persiste. La identidad duradera del dato es
// (origin, ts, seq); las colisiones entre arranques que obligaban a
// vaciar la BBDD del Pi tras reflashear desaparecen.
uint16_t nextSeq() {
    if (g_lora_seq==65535) deviceid::renewSession();
    g_lora_seq++;
    return g_lora_seq;
}

// ----- Registro en el gateway (v2.1, frame-format.md §13) -----

constexpr uint32_t kRegBackoffMinMs = 5000;
constexpr uint32_t kRegBackoffMaxMs = 60000;
constexpr size_t   kCatalogMax      = 2048;  // lecturas y descriptores de hasta 16 escrituras
// Se reserva el sobre de seguridad también sin cifrado para mantener un tamaño común.
constexpr size_t   kRegFragMax      = protocol::kMaxPayloadSecure - 2;

// ----- Supervisión de la radio (fase 2 del watchdog) -----
//
// La escalera avanza al ritmo de las ventanas de los detectores del driver:
// tras ejecutar un nivel se limpian las faltas, y que vuelvan a dispararse es
// la prueba de que ese nivel no bastó. No hace falta temporizador de escalada.
// Una recuperación solo se da por buena cuando la radio aguanta MÁS que la
// ventana del detector más lento, que es el de silencio de recepción: antes
// de eso, la ausencia de faltas solo significa que se acaban de limpiar. Se
// deriva de esa ventana en lugar de fijarse aparte, porque son dos números
// que deben guardar una relación y confiarla a que nadie toque uno sin mirar
// el otro es pedirlo. El margen cubre que el detector tarde un ciclo más en
// volver a dispararse. Se calcula en setup(), con el config ya cargado.
constexpr uint32_t kRecoveryVerifyMarginMs = 60000;
uint32_t g_recovery_verify_ms = 240000;

constexpr uint32_t kExhaustedRetryMs   = 300000;    // reintento con la escalera agotada
constexpr uint32_t kRadioStartupRetryMs = 30000;
constexpr uint32_t kHealthRepeatMs     = 60000;
constexpr uint8_t  kHealthRepeats      = 3;

// ----- Ventana de prueba de una configuración nueva (configstore.h) -----
//
// Tras aceptar un config nuevo, el nodo dispone de esta ventana para
// registrarse en el gateway. Si no lo consigue, restaura el config anterior y
// reinicia.
//
// El valor sale de sumar el peor caso razonable de un arranque bueno, no de
// elegir un número redondo:
//
//   arranque del nodo hasta mesh operativa            ~4 s   (medido)
//   espera de un beacon, con dos perdidos             ~90 s  (3 x 30 s)
//   reintentos de registro con su backoff (5+10+20)   ~35 s
//                                                     -----
//                                                     ~130 s
//
// Anclajes del protocolo: el beacon del gateway va cada 30 s, y el propio
// `mesh.gateway_wait_ms` (90 s por defecto) es la decisión del protocolo
// sobre cuándo el nodo concluye que no está llegando al gateway. En banco,
// de arranque a WELCOME se midieron 24 y 31 s.
//
// 240 s son ocho periodos de beacon y 2,7 veces el gateway_wait_ms, y cubren
// además que la Raspberry se esté reiniciando justo en ese momento (menos de
// un minuto), dejando aún tres minutos para registrarse.
constexpr uint32_t kTrialWindowMs = 240000;   // 4 min
uint32_t g_registration_trial_ms = kTrialWindowMs;
uint32_t g_firmware_trial_ms = kTrialWindowMs;
uint8_t g_config_trial_parts = 0;
uint8_t g_config_trial_retry_parts = 0;
uint32_t g_config_trial_reply_ms = 0;
bool g_config_direct_retry_granted = false;

bool     g_trial_active   = false;
uint32_t g_trial_start_ms = 0;

// Prueba de la imagen recién instalada (v3.7, spec §18.6). Con la reversión
// del gestor de arranque activada, una imagen arrancada desde una partición
// OTA nace a prueba y vuelve a la anterior al siguiente reinicio si nadie la
// confirma. La confirmación se aplaza hasta el registro en la malla, que es la
// misma prueba de vida que usa la ventana de la configuración: exige oír los
// beacons, que el gateway entienda las tramas y que responda el WELCOME.
//
// La ventana es la misma que la de configuración por el mismo razonamiento, y
// se reutiliza la constante en vez de duplicar el número.
bool     g_fw_trial_active = false;
bool     g_fw_trial_probe_pending = false;
uint32_t g_fw_trial_start  = 0;

health::Record g_health;
uint32_t g_maintenance_restart_ms = 0;
uint8_t  g_recov_level     = 0;   // 0 sana, 1..3 último nivel ejecutado
uint32_t g_recov_step_ms   = 0;   // millis() de esa ejecución
uint8_t  g_health_tx_left  = 0;   // emisiones pendientes de NODE_HEALTH
uint32_t g_health_tx_ms    = 0;
bool g_health_sent = false;
uint32_t g_radio_observation_start_ms = 0;
bool g_radio_observation_start_known = false;

void startRadioLinkRecovery() {
    g_health.radio_observations.link_recovered_at = 0;
    g_health.radio_observations.link_recovery_pending = true;
    g_health_tx_left = kHealthRepeats;
}

void recordRadioLinkRecovery() {
    auto& observations = g_health.radio_observations;
    if (!observations.link_recovery_pending) return;
    const uint32_t now = nodeclock::epochNow();
    if (!now) return;
    observations.link_recovered_at = now;
    observations.link_recovery_pending = false;
    health::save(g_health);
    g_health_tx_left = kHealthRepeats;
    diag::log("INFO", "node.radio", "radio.link_recovered", "epoch=%lu", static_cast<unsigned long>(now));
}

void collectRadioBoots() {
    static uint32_t collected = 0;
    const uint32_t observed = lora.observedRadioBoots();
    if (observed == collected) return;
    const uint32_t count = observed - collected;
    collected = observed;
    auto& boots = g_health.radio_observations.boots;
    boots += count > UINT32_MAX - boots ? UINT32_MAX - boots : count;
    startRadioLinkRecovery();
    health::save(g_health);
}

void dateRadioBootObservations() {
    auto& since = g_health.radio_observations.boots_since;
    if (since || !g_radio_observation_start_known || !nodeclock::synced()) return;
    since = nodeclock::epochAt(g_radio_observation_start_ms);
    if (since) {
        health::save(g_health);
        g_health_tx_left = kHealthRepeats;
    }
}

bool     g_registered      = false;
uint8_t  g_reg_catalog[kCatalogMax];
size_t   g_reg_catalog_len = 0;
uint8_t  g_reg_frag_total  = 1;
uint8_t  g_reg_frag_next   = 0;
uint8_t  g_reg_parent      = 0;
bool     g_reg_tx_pending  = false;
bool     g_reg_recovery    = false;
uint32_t g_reg_next_ms     = 0;
uint32_t g_reg_backoff_ms  = kRegBackoffMinMs;
catalogtransport::Sender g_catalog_sender;
void catalogRelayTick(uint32_t now);
void catalogSenderTick(uint32_t now);
void handleCatalogRoute(const LoraP2P::RxFrame& f);

// v2.3: cerrojo de muestreo. El nodo no toma medidas Modbus hasta
// completar el registro en la red LoRa (primer WELCOME). Latch: una vez
// habilitado, el muestreo NO se detiene aunque más tarde caiga el padre
// (las muestras se retienen en la outbox y salen por NB-IoT o custodia).
bool     g_sampling_started = false;
bool     g_sample_after_write = false;
uint32_t g_write_reply_ms = 0;
struct PendingWrite {
    bool active=false;
    uint8_t body[writecmd::kMaxBody]={}, length=0, path[16]={}, path_count=0;
} g_write;
struct PendingRaw {
    bool active = false;
    uint8_t body[270] = {}, path[16] = {}, path_count = 0, outcome = 0;
    uint16_t length = 0;
} g_raw;
rawmodbus::Assembly g_raw_assembly;
uint8_t g_raw_assembly_path[16] = {}, g_raw_assembly_count = 0;
uint32_t g_raw_assembly_at = 0;
void rawTick();
void writeTick();


// Serializa el catálogo binario del NODE_REGISTER (spec §13.2):
// fw_version, node.name, reads (id/name/unit en el orden global de
// serialización de TELEMETRY) y writes (id/name/unit). Devuelve la
// longitud, o 0 si no cupo (config imposiblemente grande).
size_t buildCatalog(uint8_t* buf, size_t cap, const cfg::Config& config) {
    size_t p = 0;
    auto putStr = [&](const char* s, size_t max_len) -> bool {
        size_t n = strnlen(s, max_len);
        if (p + 1 + n > cap) return false;
        buf[p++] = static_cast<uint8_t>(n);
        memcpy(&buf[p], s, n);
        p += n;
        return true;
    };

    if (!putStr(firmwareIdentity(), 32)) return 0;
    if (!putStr(config.node_name, 32)) return 0;

    if (p + 1 > cap) return 0;
    buf[p++] = config.total_reads;
    for (uint8_t d = 0; d < config.n_devices; ++d) {
        for (uint8_t r = 0; r < config.devices[d].n_reads; ++r) {
            const cfg::ReadDef& rd = config.devices[d].reads[r];
            if (!putStr(rd.id, 8) || !putStr(rd.name, 32) ||
                !putStr(rd.unit, 8)) {
                return 0;
            }
        }
    }

    uint8_t total_writes = 0;
    for (uint8_t d = 0; d < config.n_devices; ++d) {
        total_writes += config.devices[d].n_writes;
    }
    if (p + 1 > cap) return 0;
    buf[p++] = total_writes;
    for (uint8_t d = 0; d < config.n_devices; ++d) {
        for (uint8_t w = 0; w < config.devices[d].n_writes; ++w) {
            const cfg::WriteDef& wd = config.devices[d].writes[w];
            if (!putStr(wd.id, 8) || !putStr(wd.name, 32) ||
                !putStr(wd.unit, 8)) {
                return 0;
            }
        }
    }

    // Schemas del config.json que este firmware sabe cargar (v3.7). Va al
    if (!putStr(cfg::kSupportedSchemas, 64)) return 0;

    // El catálogo declara la clase y el contrato de configuración.
    if (p + 1 > cap) return 0;
    buf[p++] = static_cast<uint8_t>(config.node_class);
    if(p+3>cap) return 0;
    buf[p++]=0x57; buf[p++]=1; buf[p++]=total_writes;
    for(uint8_t d=0;d<config.n_devices;++d) for(uint8_t w=0;w<config.devices[d].n_writes;++w) {
        const auto& device=config.devices[d]; const auto& action=device.writes[w];
        if(p+16>cap) return 0;
        buf[p++]=d; buf[p++]=action.function; buf[p++]=static_cast<uint8_t>(action.type); buf[p++]=action.count;
        const uint32_t signature=writecmd::signature(device,action);
        memcpy(buf+p,&signature,4); memcpy(buf+p+4,&action.scale,4); memcpy(buf+p+8,&action.offset,4); p+=12;
        if(!putStr(device.name,16)) return 0;
    }
    if (p + 3 > cap) return 0;
    buf[p++] = 0x55; buf[p++] = 1; buf[p++] = total_writes;
    uint8_t base = 0;
    for (uint8_t d = 0; d < config.n_devices; ++d) {
        const auto& dev = config.devices[d];
        for (uint8_t w = 0; w < dev.n_writes; ++w) {
            const auto& wr = dev.writes[w];
            const uint8_t n = wr.n_reads;
            const size_t bytes = strlen(wr.ui);
            if (p + 10 + n + bytes > cap) return 0;
            buf[p++] = uint8_t(wr.address); buf[p++] = uint8_t(wr.address >> 8);
            buf[p++] = static_cast<uint8_t>(wr.order); buf[p++] = n;
            uint32_t read_signature = 2166136261u;
            for (uint8_t i = 0; i < n; ++i) {
                buf[p++] = base + wr.read_indices[i];
                const auto& rd = dev.reads[wr.read_indices[i]];
                read_signature = writecmd::hash(rd.id, strlen(rd.id), read_signature);
                read_signature = writecmd::hash(rd.unit, strlen(rd.unit) + 1, read_signature);
                read_signature = writecmd::hash(&rd.function, 1, read_signature);
                read_signature = writecmd::hash(&rd.address, 2, read_signature);
                read_signature = writecmd::hash(&rd.count, 1, read_signature);
                read_signature = writecmd::hash(&rd.type, 1, read_signature);
                read_signature = writecmd::hash(&rd.order, 1, read_signature);
                read_signature = writecmd::hash(&rd.scale, 4, read_signature);
                read_signature = writecmd::hash(&rd.offset, 4, read_signature);
            }
            read_signature = n ? (read_signature ? read_signature : 1) : 0;
            memcpy(buf + p, &read_signature, 4); p += 4;
            buf[p++] = uint8_t(bytes); buf[p++] = uint8_t(bytes >> 8);
            memcpy(buf + p, wr.ui, bytes); p += bytes;
        }
        base += dev.n_reads;
    }
    if (p+5+16*config.total_reads>cap) return 0;
    buf[p++]=0x49; buf[p++]=config.node_id;
    buf[p++]=0x52; buf[p++]=1; buf[p++]=config.total_reads;
    for(uint8_t d=0;d<config.n_devices;++d) for(uint8_t r=0;r<config.devices[d].n_reads;++r) {
        const auto& dev=config.devices[d]; const auto& rd=dev.reads[r];
        buf[p++]=d; buf[p++]=dev.slave_id; buf[p++]=rd.function;
        memcpy(buf+p,&rd.address,2); p+=2;
        buf[p++]=rd.count; buf[p++]=static_cast<uint8_t>(rd.type); buf[p++]=static_cast<uint8_t>(rd.order);
        memcpy(buf+p,&rd.scale,4); memcpy(buf+p+4,&rd.offset,4); p+=8;
    }
    if (p + 7 > cap) return 0;
    buf[p++] = 0x58; buf[p++] = 1;
    const uint32_t raw_signature = rawmodbus::signature(g_cfg);
    memcpy(buf + p, &raw_signature, 4); p += 4; buf[p++] = config.n_devices;
    for (uint8_t d = 0; d < config.n_devices; ++d) {
        if (p + 1 > cap) return 0;
        buf[p++] = config.devices[d].slave_id;
        if (!putStr(config.devices[d].name, 16)) return 0;
    }
    const size_t location_bytes = strlen(config.location);
    if (p + location_bytes + 4 > cap) return 0;
    memcpy(buf + p, config.location, location_bytes); p += location_bytes;
    buf[p++] = uint8_t(location_bytes); buf[p++] = uint8_t(location_bytes >> 8);
    buf[p++] = 0x4C; buf[p++] = 1;
    return p;
}

// ----- ts de captura (frame-format.md §3.1) -----

// Fija el ts de una entrada de la outbox en su primera serialización
// (trama LoRa o batch). Con el gate de v3.0 (sin hora no se muestrea) el
// reloj está siempre sincronizado en la captura y el ts queda fijado ahí
// mismo; este cierre retroactivo se conserva como red de seguridad. Una
// vez fijado no se recalcula jamás: la identidad (origin, ts, seq) debe
// ser idéntica por todos los caminos de entrega.
uint32_t fixOutboxTs(Outbox::Entry& e) {
    if (!e.ts_fixed) {
        e.ts       = nodeclock::epochAt(e.capture_ms);
        e.ts_fixed = true;
    }
    return e.ts;
}

// Estado del cliente de fallback (nodo sin NB-IoT buscando supernodo).
enum class SnState : uint8_t { IDLE, WAIT_OFFERS, DELIVER };
SnState  g_sn_state          = SnState::IDLE;
uint64_t g_sn_window_end_ms  = 0;
std::optional<uint32_t> g_sn_next_req_ms;
uint32_t g_sn_backoff_ms     = kSnBackoffMinMs;
bool     g_sn_have_offer     = false;
uint8_t  g_sn_target         = 0;
uint8_t g_sn_path[routing::kMaxPath]={}, g_sn_path_len=0;
uint16_t g_sn_request_seq=0;
uint8_t g_offer_path[routing::kMaxPath]={}, g_offer_path_len=0;
uint16_t g_offer_request_seq=0;
uint8_t  g_sn_best_quality   = 0;
int16_t  g_sn_best_rssi      = -127;

// Una sola muestra de la outbox en vuelo a la vez (stop-and-wait).
bool g_outbox_inflight = false;

// Oferta pendiente de emitir (supernodo, con jitter anticolisión).
bool     g_offer_pending = false;
uint8_t  g_offer_dest    = 0;
uint32_t g_offer_due_ms  = 0;

void printBanner() {
    diag::log("INFO", "node.init", "init.firmware", "name=%s version=%s", kFirmwareName, firmwareIdentity());
    diag::log("INFO", "node.init", "init.identity", "region=%s modem=%s node_id=%u name=%s",
                   g_cfg.region, kModemLabel, g_cfg.node_id, g_cfg.node_name);
    diag::log("INFO", "node.init", "init.modbus_uart", "rx_gpio=%d tx_gpio=%d baud=%lu parity=%c stopbits=%u flush_us=%lu",
                   static_cast<int>(kRs485RxPin),
                   static_cast<int>(kRs485TxPin),
                   static_cast<unsigned long>(g_cfg.baudrate),
                   g_cfg.parity, g_cfg.stopbits,
                   static_cast<unsigned long>(modbus.purgeWindowUs()));
    diag::log("INFO", "node.init", "init.lora_uart", "rx_gpio=%d tx_gpio=%d baud=115200",
                   static_cast<int>(kLoraRxPin),
                   static_cast<int>(kLoraTxPin));
    diag::log("INFO", "node.init", "init.nbiot_uart", "rx_gpio=%d tx_gpio=%d baud=%lu",
                   static_cast<int>(kNbiotRxPin),
                   static_cast<int>(kNbiotTxPin),
                   kNbiotBaud);
    diag::log("INFO", "node.init", "init.lora_config", "freq_hz=%lu sf=%u bw_khz=%u power_dbm=%u period_ms=%lu",
                   static_cast<unsigned long>(g_cfg.freq_hz),
                   g_cfg.sf, g_cfg.bw_khz, g_cfg.tx_dbm,
                   static_cast<unsigned long>(g_cfg.send_interval_ms));
    diag::log("INFO", "node.init", "init.network_config", "network_id=%u ack_timeout_ms=%lu max_retries=%u ttl=%u",
                   g_cfg.network_id,
                   static_cast<unsigned long>(g_cfg.ack_timeout_ms),
                   g_cfg.max_retries, g_cfg.max_ttl);
    diag::log("INFO", "node.init", "init.mesh_config", "beacon_timeout_ms=%lu min_rssi_dbm=%d hysteresis_db=%u missed=%u relay=%s gateway_wait_ms=%lu",
                   static_cast<unsigned long>(g_cfg.beacon_timeout_ms),
                   static_cast<int>(g_cfg.parent_min_rssi),
                   g_cfg.parent_hysteresis_db, g_cfg.parent_missed_frames,
                   g_cfg.relay_enabled ? "on" : "off",
                   static_cast<unsigned long>(g_cfg.gateway_wait_ms));

    // Catálogo Modbus del config: dispositivos y lecturas.
    diag::log("INFO", "node.init", "init.modbus_config", "devices=%u reads=%u debug=%s",
                   g_cfg.n_devices, g_cfg.total_reads,
                   cfg::mbDebugName(g_cfg.modbus_debug));
    for (uint8_t d = 0; d < g_cfg.n_devices; ++d) {
        const cfg::DeviceDef& dev = g_cfg.devices[d];
        diag::log("INFO", "node.init", "init.modbus_device", "name=%s slave=0x%02X reads=%u writes=%u mode=%s gap_ms=%lu",
                      dev.name, dev.slave_id,
                      dev.n_reads, dev.n_writes,
                      dev.read_mode == cfg::ReadMode::INDIVIDUAL ? "individual" : "grouped",
                      static_cast<unsigned long>(dev.inter_read_ms));
        for (uint8_t r = 0; r < dev.n_reads; ++r) {
            const cfg::ReadDef& rd = dev.reads[r];
            diag::log("DEBUG", "node.init", "init.modbus_read", "id=%s fn=0x%02X addr=%u type=%s scale=%.3g offset=%+.3g",
                          rd.id, rd.function, rd.address,
                          cfg::valTypeName(rd.type), rd.scale, rd.offset);
        }
    }

    diag::log("INFO", "node.init", "init.node_class", "class=%c description=%s", g_cfg.node_class,
                  g_cfg.node_class == 'C'
                      ? "always listening: immediate downlink, broadcast capable"
                      : "listens after transmit: downlink follows sampling cadence");
    if (g_cfg.super_node) {
        diag::log("INFO", "node.init", "init.role", "type=supernode fallback=NB-IoT");
        diag::log("INFO", "node.init", "init.mqtt_config", "host=%s port=%u transport=%s auth=%s",
                       g_cfg.broker, g_cfg.port,
                       g_cfg.tls ? "TLS" : "TCP",
                       "client_certificate");
    } else {
        diag::log("INFO", "node.init", "init.role", "type=node fallback=supernode");
    }
}

statusled::Evidence g_led_lora, g_led_custody, g_led_cellular;
uint8_t g_led_modbus_failures = 0, g_led_search_failures = 0;
bool g_led_nb_started = false;
uint8_t g_led_parent = 0, g_led_custody_target = 0;

void setLed(uint32_t color) {
    M5.dis.drawpix(0, color);
}

void storeOwnSample(uint16_t seq, const float* values, const uint8_t* states,
                    uint8_t count, uint32_t captured_ms, uint32_t ts, const char* reason,
                    const deviceid::Stamp* identity = nullptr) {
    const bool stored = outbox.push(g_cfg.node_id, seq, values, states, count, captured_ms, ts, true,
                                    nullptr, 0, 0, identity);
    diag::log(stored ? "INFO" : "ERROR", "node.outbox", stored ? "outbox.retained" : "outbox.rejected",
              "reason=%s seq=%u size=%u storage=%s", reason, seq, static_cast<unsigned>(outbox.count()),
              stored ? "stored" : outbox.space() ? "save_failed" : "outbox_full");
}

// Toma una muestra y la emite. Devuelve si el turno debe darse por consumido:
// false solo cuando el cerrojo de muestreo estaba cerrado y no llegó a
// intentarse nada, para que el llamante reintente en la vuelta siguiente en
// vez de esperar otro intervalo entero (ver el porqué en el llamante).
bool fireLora() {
    // Durante la reserva no se inicia ningún ciclo ni se generan muestras de relleno.
    if (fwnet::firmwareOnly()) return false;
    if (g_maintenance_restart_ms) return false;
    // Cerrojo de muestreo (v2.3): al arrancar no se toma ninguna medida
    // Modbus hasta que el nodo completa su registro en la red LoRa (primer
    // WELCOME del gateway). Así el bus arranca sincronizado con el envío,
    // no antes. Una vez habilitado, el latch no se cierra: si más tarde
    // cae el padre, se sigue muestreando (las muestras van a la outbox y
    // salen por NB-IoT o custodia).
    if (!g_sampling_started) {
        // Gate de v3.0 (frame-format.md §13.4): sin hora sincronizada no se
        // muestrea, sin excepciones. Toda muestra nace con ts válido, con
        // lo que la identidad (origin, ts, seq) cubre todos los caminos y
        // desaparecen las muestras sin fecha. La hora llega por WELCOME,
        // beacon, SN_OFFER (huérfano) o NTP (supernodo, ntpTick).
        if (!nodeclock::synced()) {
            static uint32_t last_wait_log_ms = 0;
            const uint32_t now = millis();
            if (last_wait_log_ms == 0 || now - last_wait_log_ms > 10000) {
                last_wait_log_ms = now;
                diag::log("INFO", "node.sampler", "sampler.paused", "reason=clock_unsynchronized");
            }
            return false;
        }

        const bool timed_out = millis() >= g_cfg.gateway_wait_ms;
        if (g_registered) {
            g_sampling_started = true;
            diag::log("INFO", "node.sampler", "sampler.enabled", "reason=registration_complete");
        } else if (timed_out && g_cfg.super_node) {
            // Supernodo aislado: sin registro tras gateway_wait_ms se asume
            // que no hay gateway. Con hora (NTP) arranca igual: las muestras
            // no salen por LoRa (sin WELCOME quedan en la outbox) y las
            // publica su propio NB-IoT como failover. Si más tarde aparece
            // el gateway y se registra, la telemetría LoRa se reanuda.
            g_sampling_started = true;
            diag::log("INFO", "node.sampler", "sampler.enabled", "mode=autonomous reason=gateway_timeout path=NB-IoT");
        } else if (timed_out && !g_cfg.super_node) {
            // Nodo normal sin gateway: la hora llegó de un supernodo vía
            // SN_OFFER. Muestrea con ts real y entrega por custodia.
            g_sampling_started = true;
            diag::log("INFO", "node.sampler", "sampler.enabled", "clock_source=supernode custody=NB-IoT");
        } else {
            static uint32_t last_gw_log_ms = 0;
            const uint32_t now = millis();
            if (last_gw_log_ms == 0 || now - last_gw_log_ms > 10000) {
                last_gw_log_ms = now;
                diag::log("INFO", "node.sampler", "sampler.waiting", "reason=registration_or_gateway_timeout");
            }
            return false;
        }
    }

    // La siguiente lectura cede el turno RAW y las ventanas de radio del ciclo.
    const uint32_t sample_now = millis();
    if (g_lora_ready && (lora.rawReceiveTurn(sample_now) ||
        !lora.modbusSamplingWindow(sample_now, g_sample_after_write || sampler.cycleActive()))) return false;
    if (!sampler.pollStep()) return false;
    if (sampler.cycleFailed()) {
        if (g_led_modbus_failures < 3) ++g_led_modbus_failures;
    } else {
        g_led_modbus_failures = 0;
    }

    // Snapshot de todas las lecturas, en el orden global de reads[] (el
    // mismo del payload TELEMETRY, frame-format.md §3.1). v3.2: siempre
    // completa; una lectura fallida o rancia sale como NaN con su byte de
    // estado y la trama se emite igual. Antes el nodo callaba (el sensor
    // desconectado del supernodo del banco era indistinguible de un nodo
    // muerto); ahora el gateway ve la trama de NaN con su estado.
    float   values[cfg::kMaxReadsTotal];
    uint8_t sts[cfg::kMaxReadsTotal];
    uint8_t n_values = 0;
    if (!sampler.snapshot(values, sts, cfg::kMaxReadsTotal, n_values, millis())) {
        return true;  // sin reads en el config o no caben: nada que enviar
    }


    // Traza de los valores que van en la trama (equivale al log de
    // sensor del firmware previo, una vez por ciclo de envío).
    {
        char line[120];
        int  p = snprintf(line, sizeof(line), " ");
        for (uint8_t i = 0; i < n_values && p > 0 &&
                            p < static_cast<int>(sizeof(line)) - 12; ++i) {
            p += snprintf(line + p, sizeof(line) - p, "v%u=%.3f ", i, values[i]);
        }
        diag::log("DEBUG", "node.sensor", "sensor.sample", "%s ok=%lu err=%lu", line,
                      static_cast<unsigned long>(sampler.okCount()),
                      static_cast<unsigned long>(sampler.errCount()));
    }

    // ts de captura: se toma AHORA, en el instante de la muestra. Con el
    // gate de v3.0 el reloj está sincronizado, así que nunca es 0.
    const uint32_t capture_ms = millis();
    const uint32_t ts         = nodeclock::epochNow();
    if (!ts) return false;
    static uint32_t last_capture=0;
    if (last_capture && ts<last_capture) {
        if (!deviceid::renewSession()) return false;
        uint8_t alarm[9]={1}; memcpy(alarm+1,&last_capture,4); memcpy(alarm+5,&ts,4);
        if (g_lora_ready && mesh.hasParent()) { nextSeq(); lora.sendRoute(mesh.parentId(),255,g_lora_seq,protocol::kFrameAlarm,alarm,sizeof(alarm)); }
        diag::log("WARNING","node.clock","clock.rollback","previous=%lu current=%lu session=%lu",static_cast<unsigned long>(last_capture),static_cast<unsigned long>(ts),static_cast<unsigned long>(deviceid::own().boot));
    }
    last_capture=ts;



    if (!g_lora_ready || !mesh.hasParent()) {
        // Sin radio o ruta al gateway: la muestra va a la outbox con su seq
        // asignado. Saldrá por un supernodo (custodia) o por el padre
        // cuando la ruta vuelva.
        nextSeq();
        storeOwnSample(g_lora_seq, values, sts, n_values, capture_ms, ts,
                       g_lora_ready ? "no_parent" : "radio_unavailable");
        return true;
    }

    if (!g_registered) {
        // Con padre pero sin WELCOME: la telemetría LoRa espera al
        // registro (frame-format.md §13.1). La muestra no se pierde: se
        // retiene y el drenaje la saca en cuanto llegue el WELCOME.
        nextSeq();
        storeOwnSample(g_lora_seq, values, sts, n_values, capture_ms, ts, "not_registered");
        return true;
    }

    nextSeq();
    const auto sample_identity = deviceid::own();
    if (pending.count() == PendingQueue::kCapacity) {
        storeOwnSample(g_lora_seq, values, sts, n_values, capture_ms, ts, "ack_queue_full", &sample_identity);
        return true;
    }
    lora.setSampleIdentity(sample_identity);
    const auto st = lora.sendTelemetry(g_lora_seq, ts, values, sts, n_values,
                                       mesh.parentId());
    if (st == LoraP2P::Status::OK) {
        g_lora_ok++;
        pending.push(g_lora_seq, values, sts, n_values, millis(), protocol::kAddrGateway,
                     capture_ms, ts, 0, &sample_identity);
        // tx_ok indica aceptación por el driver, incluida su cola. DONE
        // inicia el plazo de ACK y confirma la transmisión local.
        diag::log("DEBUG", "node.lora", "lora.tx_ok", "seq=%u via=%u hop=%u  pend=%u  tx_ok=%lu tx_err=%lu cad_busy=%lu  psend=%lu done=%lu txq=%u\n", g_lora_seq, mesh.parentId(), mesh.ownHop(), static_cast<unsigned>(pending.count()), static_cast<unsigned long>(g_lora_ok), static_cast<unsigned long>(g_lora_err), static_cast<unsigned long>(lora.busyEvents()), static_cast<unsigned long>(lora.txPsend()), static_cast<unsigned long>(lora.txDone()), static_cast<unsigned>(lora.txQueued()));
    } else {
        g_lora_err++;
        storeOwnSample(g_lora_seq, values, sts, n_values, capture_ms, ts, "tx_rejected", &sample_identity);
        diag::log("ERROR", "node.lora", "lora.tx_failed", "reason=%s seq=%u  tx_ok=%lu tx_err=%lu\n", LoraP2P::statusToString(st), g_lora_seq, static_cast<unsigned long>(g_lora_ok), static_cast<unsigned long>(g_lora_err));
    }

    // MODBUS_DEBUG (v3.3, spec §15): el sampler dejó en su buffer las
    // transacciones del ciclo que el modo modbus.debug pide reportar
    // (node-config.md §5: off / errors_last / errors_each / all_last /
    // all_each). Se emite una trama por entrada, best-effort como el
    // HEARTBEAT (sin ACK, sin reintentos, sin cola), tras la TELEMETRY y
    // con ruta ya garantizada (los caminos sin padre o sin registro
    // salieron antes de este punto).
    for (uint8_t i = 0; i < sampler.debugCount(); ++i) {
        const Sampler::DebugTxn& d = sampler.debugAt(i);
        nextSeq();
        lora.sendModbusDebug(g_lora_seq, d.dev, d.status_byte,
                             d.req, d.req_len, d.resp, d.resp_len,
                             d.purged, d.purged_len,
                             d.purged_total, d.resync_total,
                             mesh.parentId());
        diag::log("DEBUG", "node.modbus", "modbus.debug_frame", "device=%u status=0x%02X request_bytes=%u response_bytes=%u flushed_bytes=%u\n", d.dev, d.status_byte, d.req_len, d.resp_len, d.purged_len);
    }
    return true;
}

// Los manejadores anteriores consultan si existe recepción activa de firmware.
bool firmwareDownloadActive();

// Reenvío de una trama descendente dirigida a OTRO nodo, por la ruta inversa
// aprendida del uplink (spec §2.4).
//
// Vivía dentro del manejador de ACK, así que solo los ACK bajaban por el
// árbol. Con el canal de configuración (§17) eso dejaría sin servicio a
// cualquier nodo que no sea vecino directo del gateway: sus fragmentos
// morirían en el relay intermedio. Sacarlo aquí lo hace válido para toda
// trama descendente, incluidas las que se añadan después.
void relayDownlink(const LoraP2P::RxFrame& f, const char* label) {
    if (!g_cfg.relay_enabled || f.ttl == 0) return;
    uint8_t via = 0;
    if (!mesh.routeFor(f.dest_id, via)) {
        // Ruta caducada o reinicio: el origen lo resolverá por timeout.
        return;
    }
    if (lora.forwardFrame(f, via) == LoraP2P::Status::OK) {
        g_relay_down++;
        diag::log("INFO", "node.relay", "relay.forwarded", "result=%s dest=%u via=%u  down=%lu\n", label, f.dest_id, via, static_cast<unsigned long>(g_relay_down));
    }
}

// ACK entrante: propio (reconciliación) o ajeno (relay hacia abajo).
void handleAck(const LoraP2P::RxFrame& f) {
    if (f.payload_length != 11) return;

    if (f.dest_id == g_cfg.node_id) {
        const uint16_t ack_seq = static_cast<uint16_t>(f.payload[0]) |
                                 (static_cast<uint16_t>(f.payload[1]) << 8);
        const uint8_t status = f.payload[2];
        uint32_t ack_boot=0,ack_ts=0; memcpy(&ack_boot,f.payload+3,4); memcpy(&ack_ts,f.payload+7,4);
        if (!ack_boot) return;
        if (ack_ts == 0) {
            if (status != protocol::kAckDecodeError || f.origin_id != protocol::kAddrGateway) return;
            auto* sample = pending.findEmittedZeroCapture(ack_seq, f.origin_id, ack_boot,
                                                         f.dest_uid, f.identity.uid);
            if (!sample) return;
            if (!outbox.discardRejectedZeroCapture(g_cfg.node_id, *sample)) {
                diag::log("WARNING", "node.lora", "lora.rejection_deferred",
                          "reason=outbox_save_failed seq=%u boot=%lu", ack_seq, static_cast<unsigned long>(ack_boot));
                return;
            }
            if (sample->from_outbox) g_outbox_inflight = false;
            pending.drop(*sample);
            diag::log("WARNING", "node.lora", "lora.sample_rejected",
                      "reason=timestamp_zero seq=%u boot=%lu", ack_seq, static_cast<unsigned long>(ack_boot));
            return;
        }
        uint8_t dest = protocol::kAddrGateway;
        if (status!=protocol::kAckOk && status!=protocol::kAckOkViaNbiot) return;
        if ((f.origin_id==protocol::kAddrGateway) != (status==protocol::kAckOk)) return;
        bool from_outbox = false;
        if (pending.ack(ack_seq, dest, f.origin_id, ack_boot, ack_ts, f.dest_uid, f.identity.uid, &from_outbox)) {
            const uint32_t remaining_ms = lora.releaseAckGuard(f, ack_seq, ack_boot, ack_ts);
            const unsigned other_hold = lora.otherQueueHeld();
            g_lora_acked++;
            if (status == protocol::kAckOkViaNbiot) {
                g_led_custody.ok(millis());
                g_led_custody_target = f.origin_id;
            } else {
                recordRadioLinkRecovery();
                g_led_lora.ok(millis());
                g_led_parent = mesh.hasParent() ? mesh.parentId() : 0;
            }
            g_led_search_failures = 0;

            // Si la muestra vivía en la outbox (drenaje o custodia),
            // queda entregada y sale de ahí.
            if (from_outbox) g_outbox_inflight = false;
            if (!outbox.remove(g_cfg.node_id, ack_seq, ack_boot, ack_ts, f.dest_uid) && !outbox.storageHealthy()) {
                diag::log("ERROR", "node.outbox", "outbox.removal_failed", "seq=%u boot=%lu", ack_seq, static_cast<unsigned long>(ack_boot));
            }

            if (dest == protocol::kAddrGateway) {
                // Entrega por la ruta normal: cuenta a favor del padre.
                mesh.onDeliveryOk();
            }

            if (status == protocol::kAckOkViaNbiot) {
                diag::log("DEBUG", "node.lora", "lora.ack_custody", "seq=%u supernode=%u rssi=%d outbox=%u remaining_ms=%lu other_hold=%u", ack_seq, f.origin_id, static_cast<int>(f.rssi), static_cast<unsigned>(outbox.count()), static_cast<unsigned long>(remaining_ms), other_hold);
            } else {
                diag::log(status == 0 ? "DEBUG" : "WARNING", "node.lora", "lora.ack", "seq=%u status=0x%02X rssi=%d acked=%lu pend=%u remaining_ms=%lu other_hold=%u", ack_seq, status, static_cast<int>(f.rssi), static_cast<unsigned long>(g_lora_acked), static_cast<unsigned>(pending.count()), static_cast<unsigned long>(remaining_ms), other_hold);
            }
        }
        // ACK de trama ya purgada: descarte silencioso (spec §5.2).
        return;
    }

    // ACK para otro nodo: bajar por la ruta inversa (spec §2.4).
    relayDownlink(f, "ack");
}

// Telemetría ajena con este nodo como DESTINO FINAL: entrega en custodia
// para el respaldo NB-IoT (spec seccion 8.3). Solo aplica al supernodo.
void acceptCustody(const LoraP2P::RxFrame& f, const uint8_t* path=nullptr, uint8_t path_len=0) {
    if (fwnet::firmwareOnly()) return;
    if (!g_cfg.super_node) return;
    if (!g_cfg.nb_relay_enabled) {
        diag::log("WARNING", "node.custody", "custody.rejected", "reason=relay_disabled origin=%u seq=%u", f.origin_id, f.seq);
        return;
    }
    // Payload v3.2: ts (4 B) + N float32 + N bytes de estado (spec §3.1).
    if (f.payload_length < 9 || ((f.payload_length - 4) % 5) != 0) return;
    const uint8_t n = (f.payload_length - 4) / 5;
    if (n > Outbox::kMaxValues) return;  // config ajeno mayor de lo soportado

    // El ts viaja tal como lo fijó el origen y es INMUTABLE: es la
    // identidad (origin, ts, seq) que el backend deduplica.
    uint32_t ts = 0;
    memcpy(&ts, f.payload, sizeof(ts));

    // v3.0 (spec §10 regla 11): ts=0 es inválido. Se responde DECODE_ERROR
    // sin confirmar custodia ni liberar la muestra en el origen.
    if (ts == 0) {
        nextSeq();
        lora.sendAck(f.origin_id, g_lora_seq, f.seq, protocol::kAckDecodeError);
        diag::log("WARNING", "node.custody", "custody.rejected", "reason=timestamp_zero origin=%u seq=%u status=DECODE_ERROR\n", f.origin_id, f.seq);
        return;
    }
    PendingQueue::Entry sample;
    sample.identity = f.identity;
    sample.seq = f.seq;
    sample.ts = ts;
    sample.capture_ms = millis();
    sample.n_values = n;
    memcpy(sample.values, f.payload + 4, 4u * n);
    memcpy(sample.st, f.payload + 4 + 4u * n, n);

    using Admission = Outbox::Admission;
    const size_t space = outbox.custodySpace(g_cfg.node_id, g_cfg.relay_queue_max);
    const auto result = outbox.accept(f.origin_id, sample, path, path_len, nodeclock::epochNow(), space);
    const bool dup = result == Admission::Duplicate;
    if (!dup && result != Admission::Stored) {
        const char* reason = result == Admission::Full ? (outbox.space() ? "custody_limit" : "outbox_full") :
                             result == Admission::Conflict ? "sample_conflict" : "save_failed";
        diag::log("WARNING", "node.custody", "custody.rejected", "reason=%s origin=%u seq=%u", reason, f.origin_id, f.seq);
        return;
    }
    if (!dup) g_custody_rx++;

    nextSeq();
    lora.sendAck(f.origin_id, g_lora_seq, f.seq, protocol::kAckOkViaNbiot, f.hop_src, f.identity.boot, ts);
    diag::log("INFO", "node.custody", "custody.received", "origin=%u seq=%u%s  outbox=%u rx=%lu\n", f.origin_id, f.seq, dup ? " retry=true" : " retry=false", static_cast<unsigned>(outbox.count()), static_cast<unsigned long>(g_custody_rx));
}

// Telemetría o heartbeat ajenos con este nodo como salto: relay arriba
// (spec §2.3). Se aprende la ruta inversa incluso sin padre, para poder
// bajar ACKs si la trama llegó al gateway por otro camino previo.
void handleUplinkRelay(const LoraP2P::RxFrame& f) {
    if (fwnet::firmwareOnly() && (f.frame_type==protocol::kFrameTelemetry ||
        f.frame_type==protocol::kFrameTelemetryRoute)) return;
    if (f.origin_id == g_cfg.node_id) return;  // eco imposible, por si acaso

    // Destino final este nodo: custodia, no relay.
    if (f.dest_id == g_cfg.node_id) {
        acceptCustody(f);
        return;
    }

    if (!g_cfg.relay_enabled) return;
    if (f.hop_dst != g_cfg.node_id || f.dest_id != protocol::kAddrGateway) return;

    mesh.learnRoute(f.origin_id, f.hop_src, millis());

    if (f.ttl == 0 || !mesh.hasParent()) {
        return;  // sin ttl o sin ruta: se descarta, el origen reintentará
    }
    if (lora.forwardFrame(f, mesh.parentId()) == LoraP2P::Status::OK) {
        g_relay_up++;
        diag::log("DEBUG", "node.relay", "relay.up", "origin=%u seq=%u parent=%u ttl=%u  up=%lu\n", f.origin_id, f.seq, mesh.parentId(), f.ttl - 1, static_cast<unsigned long>(g_relay_up));
    }
}

// Beacon del árbol: alimenta la tabla de vecinos, al padre (spec §7) y,
// desde v2.1, el reloj del sistema (epoch del gateway, spec §7.2).
void handleBeacon(const LoraP2P::RxFrame& f) {
    if (f.payload_length != 7 || f.origin_id != protocol::kAddrGateway ||
        f.dest_id != protocol::kAddrBroadcast) return;
    const uint8_t hop_count  = f.payload[0];
    const uint8_t adv_parent = f.payload[1];
    uint32_t epoch = 0;
    memcpy(&epoch, &f.payload[3], sizeof(epoch));
    const bool had_parent = mesh.hasParent();
    const uint8_t old_parent = mesh.parentId();

    diag::log("DEBUG", "node.mesh", "mesh.beacon", "source=%u hop=%u parent=%u rssi=%d ttl=%u\n", f.hop_src, hop_count, adv_parent, static_cast<int>(f.rssi), f.ttl);

    mesh.onBeacon(f.hop_src, hop_count, adv_parent, f.rssi, f.seq, f.ttl,
                  epoch, f.sec_ts, millis(), f.identity);

    const bool from_parent = mesh.hasParent() && f.hop_src == mesh.parentId();
    if (from_parent && f.origin_id == protocol::kAddrGateway && f.dest_id == protocol::kAddrBroadcast) {
        const uint32_t previous = nodeclock::epochNow();
        if (nodeclock::syncGateway(epoch, f.identity.boot, f.seq)) {
            if (!previous) {
                diag::log("INFO", "node.clock", "clock.synchronized", "source=beacon epoch=%lu", static_cast<unsigned long>(epoch));
            } else {
                const int64_t delta = int64_t(nodeclock::epochNow()) - previous;
                if (delta > protocol::kSecFreshnessWindowS || delta < -int64_t(protocol::kSecFreshnessWindowS)) {
                    diag::log("WARNING", "node.clock", "clock.time_jump", "source=beacon delta_s=%lld previous_epoch=%lu new_epoch=%lu resyncs=%lu",
                              static_cast<long long>(delta), static_cast<unsigned long>(previous), static_cast<unsigned long>(epoch), static_cast<unsigned long>(lora.rxResync()));
                }
            }
        }
    }

    if (!had_parent && mesh.hasParent()) {
        diag::log("INFO", "node.mesh", "mesh.parent_adopted", "id=%u own_hop=%u rssi=%d\n", mesh.parentId(), mesh.ownHop(), static_cast<int>(f.rssi));
    } else if (had_parent && mesh.hasParent() && mesh.parentId() != old_parent) {
        diag::log("INFO", "node.mesh", "mesh.parent_changed", "from=%u to=%u own_hop=%u\n", old_parent, mesh.parentId(), mesh.ownHop());
    }
}

// WELCOME entrante (v2.1, spec §13.3): respuesta del gateway al registro.
// Propio: sincroniza el reloj y desbloquea la telemetría. Ajeno: baja por
// la ruta inversa igual que un ACK.
void handleWelcome(const LoraP2P::RxFrame& f) {
    if (f.payload_length != 5) return;

    if (f.dest_id == g_cfg.node_id) {
        uint32_t epoch = 0;
        memcpy(&epoch, f.payload, sizeof(epoch));
        const uint8_t status = f.payload[4];

        const bool from_gateway = f.origin_id == protocol::kAddrGateway && f.hop_dst == g_cfg.node_id &&
            mesh.hasParent() && f.hop_src == mesh.parentId();
        if (from_gateway) {
            nodeclock::syncGateway(epoch, f.identity.boot, f.seq);
        }

        g_reg_tx_pending = false;
        lora.clearDirectRegisterBackoff();
        lora.registerParentProgress.clear();
        if (status == protocol::kAckOk) {
            if (!g_registered) {
                diag::log("INFO", "node.register", "register.welcome", "registered=true epoch=%lu%s\n", static_cast<unsigned long>(epoch), epoch == 0 ? " clock_source=unavailable" : "");
                // Primer registro de esta sesión: el gateway recibe el estado
                // de salud acumulado, incluida la causa de este arranque.
                g_health_tx_left = kHealthRepeats;
                if (from_gateway) recordRadioLinkRecovery();
            }
            g_registered     = true;
            g_reg_backoff_ms = kRegBackoffMinMs;
        } else {
            // SCHEMA_MISMATCH / DECODE_ERROR: se registra y se reintenta
            // con backoff largo (no tiene arreglo sin intervención).
            diag::log("WARNING", "node.register", "register.welcome", "status=0x%02X retry_ms=%lu\n", status, static_cast<unsigned long>(kRegBackoffMaxMs));
            g_reg_recovery = true;
            g_reg_frag_next = 0;
            g_reg_next_ms   = millis() + kRegBackoffMaxMs;
        }
        return;
    }

    // WELCOME para otro nodo: ruta inversa, como el ACK (spec §2.4).
    if (!g_cfg.relay_enabled || f.ttl == 0) return;
    uint8_t via = 0;
    if (!mesh.routeFor(f.dest_id, via)) return;
    if (lora.forwardFrame(f, via) == LoraP2P::Status::OK) {
        g_relay_down++;
        diag::log("DEBUG", "node.relay", "relay.welcome", "dest=%u via=%u  down=%lu\n", f.dest_id, via, static_cast<unsigned long>(g_relay_down));
    }
}

void updateRegisterParent(uint32_t now, uint8_t heard_parent = 0, uint16_t seq = 0) {
    const uint8_t parent = mesh.hasParent() ? mesh.parentId() : 0;
    auto& progress = lora.registerParentProgress;
    const uint32_t max_absence = min(kRegBackoffMaxMs, g_cfg.beacon_timeout_ms);
    progress.expire(now, max_absence);
    const bool fresh = heard_parent && parent == heard_parent && !g_registered &&
        lora.securityEnabled() &&
        lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload) > 1000;
    if (parent == g_reg_parent) {
        if (!parent || (parent == protocol::kAddrGateway && !fresh)) return;
        if (!progress.bound()) {
            if (fresh && !g_reg_frag_next && !g_reg_tx_pending) progress.bind(parent, seq);
            return;
        }
        if (progress.matches(parent)) {
            if (fresh) progress.observe(seq);
            return;
        }
        // Un cambio de identidad en directo invalida el cursor guardado. El planificador
        // continúa la ronda en curso con sus reglas de emisión y sus plazos habituales.
        if (parent == protocol::kAddrGateway) return;
    }
    // El vecino recuperado de la tabla requiere un anuncio nuevo del propio padre.
    const bool within_trial = (!g_trial_active || now - g_trial_start_ms < g_registration_trial_ms) &&
                              (!g_fw_trial_active || now - g_fw_trial_start < g_firmware_trial_ms);
    uint8_t next = 0;
    if (!parent && g_reg_parent &&
        !g_registered && g_reg_frag_next && within_trial && lora.securityEnabled() &&
        progress.canPark(g_reg_parent) &&
        (!g_reg_tx_pending || lora.cancelBusyRegister(g_reg_parent, g_reg_frag_next))) {
        progress.park(g_reg_frag_next, now);
        if (g_reg_tx_pending) diag::log("DEBUG", "node.register", "register.busy_fragment_parked",
                                       "fragment=%u parent=%u", g_reg_frag_next + 1, g_reg_parent);
    } else {
        if (!g_reg_parent && fresh && within_trial) {
            next = progress.recover(parent, seq, now, max_absence);
            if (next) diag::log("DEBUG", "node.register", "register.fragment_resumed",
                                "fragment=%u parent=%u", next + 1, parent);
        }
        progress.clear();
        if (fresh) progress.bind(parent, seq);
    }
    if (g_reg_parent) g_reg_recovery = true;
    lora.clearDirectRegisterBackoff();
    lora.relayRegisterWindow.reset(parent);
    g_reg_parent = parent;
    g_reg_tx_pending = false;
    g_reg_frag_next = next;
    g_reg_next_ms = now;
    g_reg_backoff_ms = kRegBackoffMinMs;
}

void registerTxResult(uint8_t fragment, uint8_t parent, uint32_t at_ms, bool sent) {
    updateRegisterParent(at_ms);
    uint32_t gap_ms = 1000;
    const uint32_t max_air_ms = lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload);
    const uint8_t hops = (mesh.hasParent() && mesh.parentId() == parent)
        ? min(mesh.ownHop(), static_cast<uint8_t>(routing::kMaxPath - 1)) : 1;
    uint32_t forward_ms = 0;
    if (sent && hops > 1 && max_air_ms > gap_ms) {
        // El relé recibe la parte completa antes de poder emitirla por el siguiente salto.
        const size_t offset = static_cast<size_t>(fragment) * kRegFragMax;
        if (offset < g_reg_catalog_len) {
            const size_t bytes = min(kRegFragMax, g_reg_catalog_len - offset) + 2 +
                                 (lora.securityEnabled() ? protocol::kSecOverhead : protocol::kOverhead);
            forward_ms = (hops - 1) * (lora.frameAirtimeMs(bytes) + protocol::kRegisterForwardMarginMs);
            gap_ms = forward_ms;
            lora.holdQueue(forward_ms);
        }
    }
    const bool expects_welcome = g_reg_recovery || fragment + 1 == g_reg_frag_total;
    if (sent && !g_registered && expects_welcome) {
        // En una ronda repetida cualquier índice puede completar el catálogo del gateway.
        const size_t welcome_size = 5 + (lora.securityEnabled() ? protocol::kSecOverhead : protocol::kOverhead);
        const uint32_t welcome_ms = forward_ms + (forward_ms ? hops : 1) *
                                    (kAckGuardMs + lora.frameAirtimeMs(welcome_size));
        lora.holdQueue(welcome_ms);
        if (welcome_ms > gap_ms) gap_ms = welcome_ms;
    }
    if (g_registered || !g_reg_tx_pending || g_reg_parent != parent || g_reg_frag_next != fragment) return;
    g_reg_tx_pending = false;
    diag::log(sent ? "INFO" : "WARNING", "node.register", "register.fragment_tx",
              "fragment=%u/%u via=%u sent=%u", fragment + 1, g_reg_frag_total, parent, unsigned(sent));
    g_reg_next_ms = at_ms + gap_ms;
    if (!sent) return;
    if ((g_trial_active || g_fw_trial_active) && max_air_ms > 1000) {
        const uint8_t parts = fragment + 1;
        const uint32_t air_budget = kTrialWindowMs + min(kTrialWindowMs, 2u * hops * parts * max_air_ms);
        const uint32_t previous = g_trial_active ? g_registration_trial_ms : g_firmware_trial_ms;
        if (g_fw_trial_active && air_budget > g_firmware_trial_ms) g_firmware_trial_ms = air_budget;
        const uint32_t age = at_ms - g_trial_start_ms;
        if (g_trial_active && age < g_registration_trial_ms) {
            const uint32_t opportunity = hops > 1 ? lora.relayRegisterWindow.configTrialOpportunityMs(parent, at_ms) : 0;
            const bool new_part = parts > g_config_trial_parts;
            // Con un padre presente se concede una segunda vuelta en orden. Un índice repetido
            // o un cambio de ruta no reinician el crédito de la configuración.
            const bool new_retry = opportunity && g_reg_recovery && g_config_trial_parts == g_reg_frag_total &&
                                   fragment == g_config_trial_retry_parts;
            if (new_part || new_retry) {
                if (new_part) g_config_trial_parts = parts;
                else ++g_config_trial_retry_parts;
                uint32_t budget = air_budget;
                if (opportunity) {
                    const uint32_t turns = g_config_trial_parts + g_config_trial_retry_parts;
                    budget = min(max(budget, kTrialWindowMs + turns * opportunity), age + kTrialWindowMs);
                }
                if (budget > g_registration_trial_ms) g_registration_trial_ms = budget;
            }
            // Solo un TX_DONE previo al vencimiento abre la escucha de la respuesta ya en vuelo.
            // El margen no habilita otra vuelta ni aplaza la reversión del firmware.
            if (forward_ms && expects_welcome) g_config_trial_reply_ms = age + gap_ms;
            if (parent == protocol::kAddrGateway && expects_welcome) {
                const uint32_t period = lora.directTrialPeriodMs();
                if (period) {
                    const uint32_t full_air = kTrialWindowMs + min(kTrialWindowMs, 2u * g_reg_frag_total * max_air_ms);
                    const uint32_t limit = full_air + kTrialWindowMs;
                    if (!g_config_direct_retry_granted && parts == g_reg_frag_total) {
                        // Una vuelta completa en la misma sesión reserva otra a través del periodo observado.
                        // El último WELCOME conserva su escucha dentro del mismo límite absoluto.
                        const uint32_t credit = min(kTrialWindowMs - min(gap_ms, kTrialWindowMs), parts * period);
                        g_registration_trial_ms = max(g_registration_trial_ms, full_air + credit);
                        g_config_direct_retry_granted = true;
                    }
                    g_config_trial_reply_ms = max(g_config_trial_reply_ms, min(limit, age + gap_ms));
                }
            }
        }
        const uint32_t current = g_trial_active ? g_registration_trial_ms : g_firmware_trial_ms;
        if (current > previous) {
            diag::log("INFO", "node.register", "register.trial_window",
                      "timeout_ms=%lu fragment=%u hops=%u", static_cast<unsigned long>(current), parts, hops);
        }
    }
    ++g_reg_frag_next;
    if (g_reg_frag_next < g_reg_frag_total) return;

    g_reg_frag_next = 0;
    g_reg_recovery = true;
    lora.noteRegisterRound(parent, at_ms);
    const uint32_t retry_ms = g_reg_backoff_ms + (esp_random() % 500);
    g_reg_next_ms = at_ms + (retry_ms > gap_ms ? retry_ms : gap_ms);
    g_reg_backoff_ms = min(g_reg_backoff_ms * 2, kRegBackoffMaxMs);
}

void registrationTick(uint32_t now) {
    updateRegisterParent(now);
    if (g_registered || !g_lora_ready || !g_reg_parent || !g_reg_catalog_len || g_reg_tx_pending ||
        static_cast<int32_t>(now - g_reg_next_ms) < 0) return;
    // Esperar el eco no mueve el plazo de backoff ni el del WELCOME ya pendiente.
    if (g_reg_parent != protocol::kAddrGateway &&
        lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload) > 1000 &&
        !lora.relayRegisterWindow.permits(g_reg_parent, now)) return;
    const size_t off = static_cast<size_t>(g_reg_frag_next) * kRegFragMax;
    const size_t len = min(kRegFragMax, g_reg_catalog_len - off);
    const auto status = lora.sendNodeRegister(g_reg_parent, g_reg_frag_next, g_reg_frag_total,
                                               &g_reg_catalog[off], static_cast<uint8_t>(len));
    if (status == LoraP2P::Status::OK) {
        g_reg_tx_pending = true;
        if (g_trial_active && !g_reg_frag_next && g_reg_parent == protocol::kAddrGateway &&
            lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload) > 1000) {
            lora.registerParentProgress.bindForTrial(g_reg_parent);
        }
    } else if (status != LoraP2P::Status::REGISTER_BACKOFF) {
        // En directo el mantenimiento ya vuelve a probar al segundo. Una referencia fresca
        // de la raíz puede encontrar la radio libre antes, sin mover los plazos del protocolo.
        if (g_reg_parent != protocol::kAddrGateway || !lora.directRegisterContention() ||
            status != LoraP2P::Status::TX_FAILED) g_reg_next_ms = now + 1000;
        diag::log("DEBUG", "node.register", "register.fragment_deferred",
                  "fragment=%u/%u via=%u result=%s", g_reg_frag_next + 1, g_reg_frag_total, g_reg_parent,
                  LoraP2P::statusToString(status));
    }
}

struct RegisterInvitation {
    uint8_t parent = 0;
    uint16_t seq = 0;
    uint32_t boot = 0;
    uint32_t received_ms = 0;
};

void useRegisterInvitation(const RegisterInvitation& turn) {
    if (!turn.parent || !mesh.hasParent() || mesh.parentId() != turn.parent || g_registered ||
        !g_reg_catalog_len || lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload) <= 1000) return;
    const uint32_t now = millis();
    if (now - turn.received_ms >= 1000 ||
        !lora.relayRegisterWindow.observe(turn.parent, turn.boot, turn.seq, turn.received_ms)) return;
    // Una escritura pendiente puede usar el nuevo turno para su reintento por CAD.
    if (g_reg_tx_pending) return;
    if (g_cfg.relay_enabled && lora.relayRegisterWindow.downstreamDue(mesh.hasDownstream(now))) {
        // Se ofrece este eco a los descendientes. Un TTL agotado o un envío fallido
        // no deja al propio nodo esperando permanentemente un eco que nunca saldrá.
        lora.relayRegisterWindow.reserveDownstream();
        return;
    }
    if (lora.canSendImmediately()) {
        registrationTick(now);
        if (g_reg_tx_pending) {
            mesh.consumeEcho(turn.seq);
            lora.relayRegisterWindow.ownTurn();
            lora.relayRegisterWindow.close();
            return;
        }
    }
    if (g_cfg.relay_enabled) lora.relayRegisterWindow.reserveDownstream();
    else lora.relayRegisterWindow.close();
}

// SN_REQUEST entrante: un vecino sin ruta busca salida celular. Solo
// responde un supernodo operativo con espacio, tras un jitter de 0-300 ms
// para no colisionar con otros supernodos (spec seccion 8.2).
void handleSnRequest(const LoraP2P::RxFrame& f) {
    if (!g_cfg.super_node || f.payload_length != 2) return;
    if (!g_cfg.nb_relay_enabled || !nbsvc.ready() || !outbox.storageHealthy() ||
        !outbox.custodySpace(g_cfg.node_id, g_cfg.relay_queue_max)) return;

    if (g_offer_pending) return;
    g_offer_path_len = 0;
    g_offer_pending = true;
    g_offer_dest    = f.origin_id;
    g_offer_due_ms  = millis() + random(0, 301);
    diag::log("DEBUG", "node.supernode", "supernode.request", "source=%u queued=%u offer_pending=true\n", f.origin_id, f.payload[0]);
}

// SN_OFFER entrante: candidato a salida celular durante la ventana de
// búsqueda. Se queda con la mejor calidad (desempate por RSSI).
void handleSnOffer(const LoraP2P::RxFrame& f) {
    // Las búsquedas actuales solo aceptan ofertas correlacionadas de §23.
    (void)f;
}

uint8_t g_config_path[16] = {}, g_config_path_count = 0;
uint32_t g_config_route_until = 0, g_config_route_token = 0, g_config_reply_ticket = 0;
bool g_config_cellular_dispatch = false;

bool configCellularActive() {
    return g_config_path_count && int32_t(g_config_route_until - millis()) > 0;
}

bool configCellularReply(uint8_t type, const uint8_t* body, size_t length) {
    if (!configCellularActive() || length + 2 + g_config_path_count > protocol::kMaxPayloadSecure) return false;
    if (g_config_path_count == 1) {
        JsonDocument doc;
        uint8_t deployment_uid[6]; if (!deviceid::deployment(deployment_uid)) return false;
        char deployment[13]; deviceid::text(deployment_uid,6,deployment);
        doc["schema_version"]="4.0"; doc["deployment_id"]=deployment;
        doc["kind"]="config"; doc["origin"]=g_cfg.node_id; doc["frame_type"]=type;
        char own_uid[13]; deviceid::text(deviceid::own().uid,6,own_uid);
        doc["device_uid"]=own_uid; doc["publisher_uid"]=own_uid;
        char hex[2*protocol::kMaxPayload+1];
        for (size_t i=0;i<length;++i) snprintf(hex+2*i,3,"%02x",body[i]);
        doc["body"]=hex;
        char json[640], topic[96]; serializeJson(doc,json,sizeof(json));
        snprintf(topic,sizeof(topic),"modulinkr/v2/%s/%u/cmd/response",deployment,g_cfg.node_id);
        return nbsvc.publishMessage(topic,json,&g_config_reply_ticket);
    }
    uint8_t payload[protocol::kMaxPayloadSecure]; payload[0]=g_config_path_count;
    for (uint8_t i=0;i<g_config_path_count;++i) payload[1+i]=g_config_path[g_config_path_count-1-i];
    payload[1+g_config_path_count]=type;
    memcpy(payload+2+g_config_path_count,body,length);
    nextSeq();
    return lora.sendRoute(payload[2],payload[g_config_path_count],g_lora_seq,
        protocol::kFrameConfigRouteResult,payload,length+2+g_config_path_count,g_config_path_count)==LoraP2P::Status::OK;
}

// ----- Canal de configuración remota (frame-format.md §17) -----

// Un fragmento del config nuevo. Se acumula y se confirma con el mapa de lo
// recibido, para que el emisor sepa de una sola trama qué le falta reenviar.
void handleConfigPush(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "cfg-push"); return; }
    if (f.payload_length < 9) return;
    if (!g_config_cellular_dispatch && configCellularActive()) return;

    uint32_t xfer;
    uint16_t offset;
    std::memcpy(&xfer, &f.payload[0], sizeof(xfer));
    const uint8_t idx   = f.payload[4];
    const uint8_t total = f.payload[5];
    std::memcpy(&offset, &f.payload[6], sizeof(offset));

    const uint8_t len = static_cast<uint8_t>(f.payload_length - 8);
    if (!cfgota::onPush(xfer, idx, total, offset, &f.payload[8], len)) {
        diag::log("WARNING", "node.config", "config.fragment_rejected", "fragment=%u/%u transfer_id=%08lX offset=%u length=%u\n", idx, total, static_cast<unsigned long>(xfer), offset, len);
        return;
    }

    diag::log("DEBUG", "node.config", "config.fragment_received", "fragment=%u/%u bytes=%u offset=%u bitmap=%08lX\n", idx, total, len, offset, static_cast<unsigned long>(cfgota::receivedMask()));

    if (configCellularActive()) {
        uint8_t reply[9]; memcpy(reply,&xfer,4); reply[4]=total;
        uint32_t mask=cfgota::receivedMask(); memcpy(reply+5,&mask,4);
        configCellularReply(protocol::kFrameConfigAck,reply,sizeof(reply));
    } else {
        nextSeq();
        lora.sendConfigAck(g_lora_seq, mesh.parentId(), xfer, total, cfgota::receivedMask());
    }
}

// Orden de aplicar lo reensamblado. Se verifica la integridad, se valida el
// JSON con las MISMAS reglas del arranque y se escribe con el respaldo y la
// ventana de prueba que ya protegen el camino por USB: un config que deje al
// nodo sin red se revierte solo, venga del cable o del aire.
// Aplica un config ya verificado y validado: copia de respaldo, marca de
// prueba, escritura y reinicio. Es la secuencia de siempre, extraída aquí
// porque ahora la ejecutan dos caminos, el inmediato y el aplazado, y tienen
// que ser exactamente la misma o el aplazamiento habría creado una segunda
// forma de aplicar configuraciones.
cfgota::Result applyConfig(const char* config_text, size_t config_length,
                             char* detail, size_t detail_size) {
    bool guarded = false;
    const char* reason = configstore::saveCandidate(config_text, config_length, nullptr, guarded);
    if (reason) {
        snprintf(detail, detail_size, "%s", reason);
        return cfgota::Result::WRITE_FAILED;
    }
    snprintf(detail, detail_size, "%s", guarded ? "trial until network confirmation" : "no previous backup");
    return cfgota::Result::APPLIED;
}

using RemoteConfigText = std::unique_ptr<char, decltype(&free)>;

cfgota::Result prepareRemoteConfig(const char* text, size_t length, bool confidential,
                                  RemoteConfigText& prepared, size_t& prepared_length,
                                  char* detail, size_t detail_size) {
    {
        JsonDocument candidate;
        if (deserializeJson(candidate, text, length)
                || !remoteconfig::restoreForWrite(candidate, confidential, g_cfg.security_enabled,
                    g_cfg.security_key, g_cfg.apn_user, g_cfg.apn_pass)) {
            snprintf(detail, detail_size, "invalid or unprotected configuration credentials");
            return cfgota::Result::INVALID;
        }
        prepared_length = measureJson(candidate);
        prepared.reset(static_cast<char*>(malloc(prepared_length + 1)));
        if (!prepared || serializeJson(candidate, prepared.get(), prepared_length + 1) != prepared_length) {
            snprintf(detail, detail_size, "configuration preparation failed");
            return cfgota::Result::WRITE_FAILED;
        }
    }

    // El analizador de arranque valida la configuración ya completada.
    auto parsed = std::unique_ptr<cfg::Config>(new (std::nothrow) cfg::Config());
    if (!parsed) {
        snprintf(detail, detail_size, "insufficient memory for validation");
        return cfgota::Result::WRITE_FAILED;
    }
    char error[96];
    if (!cfg::load(prepared.get(), *parsed, error, sizeof(error))) {
        snprintf(detail, detail_size, "%s", error);
        return cfgota::Result::INVALID;
    }
    uint8_t deployment_uid[6] = {};
    char deployment[13] = {};
    const bool known = deviceid::deployment(deployment_uid);
    if (known) deviceid::text(deployment_uid, sizeof(deployment_uid), deployment);
    if (parsed->node_id != g_cfg.node_id || !known || strcmp(parsed->deployment_id, deployment)) {
        snprintf(detail, detail_size, "physical identity changes require USB");
        return cfgota::Result::INVALID;
    }
    return cfgota::Result::APPLIED;
}

bool remoteBackupDevice(remotebackup::Device& scope) {
    if (!deviceid::ready() || !deviceid::parse(g_cfg.deployment_id, sizeof(scope.deployment), scope.deployment))
        return false;
    const auto identity = deviceid::own();
    memcpy(scope.uid, identity.uid, sizeof(scope.uid));
    scope.origin = g_cfg.node_id;
    scope.boot = identity.boot;
    return true;
}

void handleConfigCommit(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "cfg-commit"); return; }
    // La hora de aplicación es obligatoria; cero representa aplicar ahora.
    const bool tracked = f.payload_length != remotebackup::kLegacyCommitBytes;
    if (tracked && f.payload_length != remotebackup::kTrackedCommitBytes &&
            f.payload_length != remotebackup::kAuthenticatedCommitBytes) return;
    if (!g_config_cellular_dispatch && configCellularActive()) return;
    remotebackup::Device scope;
    if (tracked && (f.origin_id != protocol::kAddrGateway || !remoteBackupDevice(scope) ||
            !remotebackup::authorizeCommit(scope, f.payload, f.payload_length))) return;

    uint32_t xfer;
    uint16_t total_len;
    std::memcpy(&xfer, &f.payload[0], sizeof(xfer));
    std::memcpy(&total_len, &f.payload[4], sizeof(total_len));
    const uint8_t* sha = &f.payload[6];

    uint32_t apply_at = 0;
    std::memcpy(&apply_at, &f.payload[38], sizeof(apply_at));

    const char* config_text = nullptr;
    size_t      config_length = 0;
    cfgota::Result r = cfgota::verify(xfer, total_len, sha, config_text, config_length);

    char detail[64] = {0};
    RemoteConfigText restored_config(nullptr, &free);
    size_t restored_length = 0;
    if (r == cfgota::Result::APPLIED) {
        const bool confidential = g_cfg.security_enabled ||
                                  (g_config_cellular_dispatch && g_config_path_count == 1);
        r = prepareRemoteConfig(config_text, config_length, confidential, restored_config,
                                restored_length, detail, sizeof(detail));
    }

    if (r == cfgota::Result::APPLIED && !apply_at) {
        if (const auto* failure = prepareConfigSamples(g_cfg.node_id)) {
            r = cfgota::Result::WRITE_FAILED;
            snprintf(detail, sizeof(detail), "%s", failure);
        }
    }
    if (r == cfgota::Result::APPLIED) {
        if (tracked && (!apply_at || nodeclock::synced())) {
            bool guarded = false;
            const auto* failure = configstore::saveRemoteCandidate(restored_config.get(), restored_length,
                f.payload + remotebackup::kLegacyCommitBytes, scope.deployment, scope.origin,
                f.payload_length == remotebackup::kAuthenticatedCommitBytes, apply_at, guarded);
            if (failure) {
                r = cfgota::Result::WRITE_FAILED;
                snprintf(detail, sizeof(detail), "%s", failure);
            } else {
                snprintf(detail, sizeof(detail), "%s", apply_at ? "saved for deferred confirmation" : "trial until network confirmation");
            }
        } else if (apply_at == 0) {
            // Camino de siempre: se aplica y el nodo reinicia.
            r = applyConfig(restored_config.get(), restored_length, detail, sizeof(detail));
        } else if (!nodeclock::synced()) {
            // Sin reloj no se puede esperar a una hora. Se rechaza en vez de
            // aplicar en el acto, porque aplicar a destiempo un config de red
            // es justo lo que el aplazamiento existe para evitar.
            r = cfgota::Result::INVALID;
            snprintf(detail, sizeof(detail),
                     "aplazado a %lu pero el nodo no tiene hora",
                     static_cast<unsigned long>(apply_at));
        } else if (configstore::trialPending()) {
            // Encadenar un cambio sobre otro sin confirmar el primero es lo
            // que backup() ya se niega a hacer; aquí se aplica el mismo
            // criterio en vez de inventar otro.
            r = cfgota::Result::INVALID;
            snprintf(detail, sizeof(detail),
                     "unconfirmed trial configuration");
        } else if (!configstore::writePending(config_text, config_length, apply_at)) {
            r = cfgota::Result::WRITE_FAILED;
            snprintf(detail, sizeof(detail), "pending configuration save failed");
        } else {
            const int32_t seconds_until_apply =
                static_cast<int32_t>(apply_at - nodeclock::epochNow());
            snprintf(detail, sizeof(detail), "saved, applies in %ld s",
                     static_cast<long>(seconds_until_apply));
            diag::log("INFO", "node.config", "config.apply_deferred", "starts_in_s=%ld current_config_active=true\n", static_cast<long>(seconds_until_apply));
        }
    }

    diag::log("INFO", "node.config", "config.commit", "transfer_id=%08lX length=%u result=%u detail=%s\n", static_cast<unsigned long>(xfer), total_len, static_cast<unsigned>(r), detail);

    // El veredicto sale ANTES de reiniciar, y se le da tiempo al aire: si el
    // nodo se reiniciara de inmediato, el emisor no sabría nunca si lo aplicó.
    if (configCellularActive()) {
        uint8_t reply[69]; memcpy(reply,&xfer,4); reply[4]=static_cast<uint8_t>(r);
        size_t n=strnlen(detail,64); memcpy(reply+5,detail,n);
        configCellularReply(protocol::kFrameConfigResult,reply,5+n);
    } else {
        nextSeq();
        lora.sendConfigResult(g_lora_seq, mesh.parentId(), xfer, static_cast<uint8_t>(r), detail);
    }

    cfgota::reset();
    if (r != cfgota::Result::APPLIED) return;

    // Un config aplazado NO reinicia: se ha guardado y el nodo sigue operando
    // con el suyo hasta que llegue la hora. Ahí es donde el aplazamiento gana
    // lo que quiere ganar, porque el reparto a toda la malla puede tardar
    // minutos sin que nadie deje de medir mientras tanto.
    if (apply_at != 0) return;

    Serial.flush();
    if (configCellularActive() && g_config_path_count==1 && g_config_reply_ticket) {
        const uint32_t until=millis()+30000;
        while (nbsvc.lastMessagePublished()<g_config_reply_ticket && int32_t(until-millis())>0) delay(20);
    } else delay(1500);
    ESP.restart();
}

// Aplica el config pendiente cuando llega su hora (spec §17.7).
//
// Ejecuta la MISMA secuencia que el camino inmediato, sin una sola diferencia:
// aquí solo se decide cuándo, no cómo. Corre en el tick de un segundo, fuera
// del bloque que exige radio lista, porque el salto tiene que ocurrir a su
// hora aunque la radio esté en plena recuperación.
void pendingTick() {
    // Una vez por segundo, no en cada vuelta del bucle. La comprobación es
    // barata (una variable en RAM), pero el resto de la función abre archivos
    // y reinicia el nodo: conviene que corra al ritmo que dice su nombre.
    static uint32_t last_check_ms = 0;
    const uint32_t now_ms = millis();
    if (now_ms - last_check_ms < 1000) return;
    last_check_ms = now_ms;

    const uint32_t at = configstore::pendingAt();
    if (at == 0) return;
    if (configstore::awaitingUsbConfirmation() || (configstore::usbBackupPending() && !configstore::remotePending())) return;
    if (!nodeclock::synced()) return;         // sin hora no se decide nada
    if (nodeclock::epochNow() < at) return;   // todavía no

    // Una prueba sin confirmar manda sobre el salto: encadenar dos cambios
    // dejaría al nodo sin marcha atrás buena. Se descarta el pendiente y se
    // dice, en vez de guardarlo indefinidamente esperando una confirmación
    // que quizá no llegue.
    if (configstore::trialPending()) {
        diag::log("WARNING", "node.config", "config.pending_config_dropped", "reason=unconfirmed_trial_config");
        configstore::clearPending();
        return;
    }

    if (const auto* failure = prepareConfigSamples(g_cfg.node_id)) {
        diag::log("WARNING", "node.config", "config.pending_config_deferred", "reason=%s", failure);
        return;
    }
    if (configstore::remotePending()) {
        bool guarded = false;
        const auto* failure = configstore::applyRemotePending(guarded);
        configstore::clearPending();
        if (failure) {
            diag::log("WARNING", "node.config", "config.pending_config_dropped", "reason=%s", failure);
            return;
        }
        Serial.flush();
        delay(200);
        ESP.restart();
        return;
    }

    size_t len = 0;
    char* config_text = configstore::readPending(len);
    if (config_text == nullptr) {
        diag::log("WARNING", "node.config", "config.pending_config_dropped", "reason=unreadable");
        configstore::clearPending();
        return;
    }

    char detail[64] = {0};
    RemoteConfigText restored_config(nullptr, &free);
    size_t restored_length = 0;
    // Se completan las omisiones con las credenciales vigentes al vencimiento.
    cfgota::Result r = prepareRemoteConfig(config_text, len, true, restored_config,
                                          restored_length, detail, sizeof(detail));
    free(config_text);
    if (r == cfgota::Result::APPLIED)
        r = applyConfig(restored_config.get(), restored_length, detail, sizeof(detail));
    configstore::clearPending();

    diag::log("INFO", "node.config", "config.deferred_config_due", "detail=%s\n", detail);
    if (r != cfgota::Result::APPLIED) return;

    Serial.flush();
    delay(200);
    ESP.restart();
}

// ----- Lectura del config por LoRa (frame-format.md §17.6) -----
//
// El gateway pide el config con un mapa de los fragmentos que aún le faltan,
// y el nodo sube los que ese mapa no marca. Existe porque el catálogo del
// registro NO contiene la configuración: lleva el nombre de cada lectura y su
// unidad, pero ni la función Modbus, ni la dirección, ni el tipo, ni la
// escala, ni los tiempos, ni el bloque mesh, ni el de NB-IoT. Reconstruir un
// config con lo que el gateway sabe daría un JSON válido que el nodo
// aceptaría, con el que seguiría registrándose, y que por tanto la ventana de
// prueba CONFIRMARÍA: el nodo quedaría vivo y en línea midiendo nada.
constexpr uint32_t kCfgReadFragBytes = 176;   // igual que en la escritura

uint32_t g_cfgread_req    = 0;      // petición conservada para reenviar, 0 = ninguna
uint32_t g_cfgread_mask   = 0;      // fragmentos que el gateway aún pide
uint8_t  g_cfgread_total  = 0;
uint32_t g_cfgread_next_ms = 0;
char*    g_cfgread_buf    = nullptr;   // config leído de flash, en heap
size_t   g_cfgread_len    = 0;
size_t   g_cfgread_fragment_bytes = 0;
bool     g_cfgread_sealed = false;
remotebackup::Query g_cfgread_query;
uint32_t g_cfgread_key_revision = 0;

bool configReadSending() {
    return g_cfgread_req != 0 && g_cfgread_mask != 0;
}

void cfgReadRelease() {
    if (g_cfgread_buf != nullptr) { free(g_cfgread_buf); g_cfgread_buf = nullptr; }
    g_cfgread_len = 0;
    g_cfgread_req = 0;
    g_cfgread_mask = 0;
    g_cfgread_total = 0;
    g_cfgread_fragment_bytes = 0;
    g_cfgread_sealed = false;
    g_cfgread_query = {};
    g_cfgread_key_revision = 0;
}

void handleConfigGet(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "cfg-get"); return; }
    const bool sealed = remotebackup::isQueryLength(f.payload_length);
    if (!sealed && f.payload_length != 8) return;
    if (!g_config_cellular_dispatch && configCellularActive()) return;

    uint32_t req, received_mask;
    std::memcpy(&req,    &f.payload[0], sizeof(req));
    std::memcpy(&received_mask, &f.payload[4], sizeof(received_mask));

    const size_t fragment_bytes = configCellularActive() ? 144 : kCfgReadFragBytes;
    if (sealed) {
        remotebackup::Device scope;
        remotebackup::Query query;
        remotebackup::Key key{};
        if (f.origin_id != protocol::kAddrGateway || !remoteBackupDevice(scope) ||
                !remotebackup::authenticateQuery(scope, f.payload, f.payload_length, query, key)) return;
        const uint32_t key_revision = remotebackup::keyRevision();
        if (g_cfgread_sealed && g_cfgread_key_revision == key_revision && remotebackup::sameQuery(g_cfgread_query, query)) {
            mbedtls_platform_zeroize(key.data(), key.size());
            if (g_cfgread_fragment_bytes != fragment_bytes) return;
        } else {
            cfgReadRelease();
            g_cfgread_buf = remotebackup::sealResponse(scope, query, key, g_cfgread_len);
            mbedtls_platform_zeroize(key.data(), key.size());
            if (!g_cfgread_buf || !g_cfgread_len || g_cfgread_len > 32 * fragment_bytes) {
                cfgReadRelease();
                return;
            }
            g_cfgread_req = req;
            g_cfgread_query = query;
            g_cfgread_key_revision = key_revision;
            g_cfgread_sealed = true;
            g_cfgread_fragment_bytes = fragment_bytes;
            g_cfgread_total = static_cast<uint8_t>((g_cfgread_len + fragment_bytes - 1) / fragment_bytes);
        }
    } else if (req != g_cfgread_req || g_cfgread_sealed) {
        // Una petición nueva lee la proyección pública del archivo vigente.

        cfgReadRelease();
        size_t len = 0;
        char* config_text = configstore::read(len);
        JsonDocument public_config;
        const bool projected = config_text != nullptr && len != 0 &&
                               remoteconfig::readPublic(config_text, len, public_config);
        free(config_text);
        if (!projected) {
            diag::log("ERROR", "node.config", "config.config_get_failed", "reason=config_missing");
            return;
        }
        len = measureJson(public_config);
        if (len>32*fragment_bytes) {
            uint8_t reply[5]; memcpy(reply,&req,4); reply[4]=static_cast<uint8_t>(cfgota::Result::TOO_BIG);
            if(configCellularActive()) configCellularReply(protocol::kFrameConfigResult,reply,sizeof(reply));
            else { nextSeq(); lora.sendConfigResult(g_lora_seq,mesh.parentId(),req,reply[4],"configuration exceeds 32 fragments"); }
            g_config_path_count=0; return;
        }
        config_text = static_cast<char*>(malloc(len + 1));
        if (!config_text || serializeJson(public_config, config_text, len + 1) != len) {
            free(config_text);
            diag::log("ERROR", "node.config", "config.config_get_failed", "reason=projection_failed");
            return;
        }
        g_cfgread_buf   = config_text;
        g_cfgread_len   = len;
        g_cfgread_req   = req;
        g_cfgread_fragment_bytes = fragment_bytes;
        g_cfgread_total = static_cast<uint8_t>(
            (len + fragment_bytes - 1) / fragment_bytes);
        diag::log("INFO", "node.config", "config.config_get", "request_id=%08lX bytes=%u fragments=%u\n", static_cast<unsigned long>(req), static_cast<unsigned>(len), g_cfgread_total);
    }

    // El mapa que llega dice lo que el gateway YA tiene; se envía el resto.
    const uint32_t complete_mask = (g_cfgread_total >= 32)
                                  ? 0xFFFFFFFFUL
                                  : ((1UL << g_cfgread_total) - 1UL);
    g_cfgread_mask   = complete_mask & ~received_mask;
    g_cfgread_next_ms = 0;   // el primero sale en el tick siguiente
}

// Sube un fragmento por tick, espaciado según el aire que ocupa: el nodo
// también tiene límite de banda y ocho tramas seguidas se lo comerían.
void cfgReadTick(uint32_t now) {
    if (!configReadSending()) return;
    if (!configCellularActive() && (!g_lora_ready || !mesh.hasParent())) return;
    if (g_cfgread_next_ms != 0 &&
        static_cast<int32_t>(now - g_cfgread_next_ms) < 0) {
        return;
    }

    uint8_t idx = 0;
    while (idx < g_cfgread_total && !((g_cfgread_mask >> idx) & 1UL)) idx++;
    if (idx >= g_cfgread_total) { cfgReadRelease(); return; }

    const size_t fragment_bytes = g_cfgread_fragment_bytes;
    const size_t off = static_cast<size_t>(idx) * fragment_bytes;
    size_t len = g_cfgread_len - off;
    if (len > fragment_bytes) len = fragment_bytes;

    if (configCellularActive()) {
        uint8_t reply[8+kCfgReadFragBytes]; memcpy(reply,&g_cfgread_req,4);
        reply[4]=idx; reply[5]=g_cfgread_total; uint16_t offset=off; memcpy(reply+6,&offset,2);
        memcpy(reply+8,g_cfgread_buf+off,len);
        if (!configCellularReply(protocol::kFrameConfigData,reply,8+len)) return;
    } else {
        nextSeq();
        if (lora.sendConfigData(g_lora_seq, mesh.parentId(), g_cfgread_req,
                idx,g_cfgread_total,static_cast<uint16_t>(off),
                reinterpret_cast<const uint8_t*>(g_cfgread_buf+off),len) != LoraP2P::Status::OK) return;
    }

    g_cfgread_mask &= ~(1UL << idx);
    // Diez veces el aire de la trama deja la banda al 10 %, el mismo criterio
    // que usa el gateway para espaciar los suyos.
    g_cfgread_next_ms = now + (configCellularActive() && g_config_path_count==1 ? 1000 : 10 * lora.lastFrameAirtimeMs());
    diag::log("DEBUG", "node.config", "config.config_data", "fragment=%u/%u bytes=%u sent=true\n", idx, g_cfgread_total, static_cast<unsigned>(len));

    if (g_cfgread_mask == 0) {
        const bool cellular = configCellularActive();
        diag::log("INFO", "node.config", "config.config_upload_complete",
                  "request_id=%lu fragments=%u transport=%s", static_cast<unsigned long>(g_cfgread_req),
                  g_cfgread_total, cellular ? "nbiot" : "lora");
        if (cellular) {
            g_config_path_count = 0;
            if (!g_cfgread_sealed) cfgReadRelease();
        }
    }
}

// ----- Ventana de silencio (frame-format.md §19) -----
//
// El gateway puede reservarse el aire durante un rato, y los nodos retienen su
// cola de transmisión mientras dura. Hace falta para difundir algo a toda la
// red: cada nodo emite con su propio ciclo, sin coordinación, y no solo no oye
// mientras transmite sino que además tapa la emisión para sus vecinos. Medido
// en simulación con diez nodos, el peor recibía el 6 % de una difusión; con
// silencio, el 100 %.
//
// Las muestras no se pierden al callarse: la outbox las retiene y salen
// después. Lo que se retrasa es su entrega, no su captura.
uint32_t g_quiet_start_epoch = 0;      // epoch de inicio, 0 = sin ventana
uint16_t g_quiet_duration_s   = 0;      // segundos

// Tope de lo que se acepta callar de una vez. Una trama corrupta o un gateway
// confundido no puede dejar al nodo mudo un día entero; pasado el tope, la
// ventana se ignora y se dice por consola.
constexpr uint16_t kQuietMaxS = 900;   // 15 min

// Huecos que se dejan libres en la outbox antes de romper el silencio. Cuatro
// dan margen para que el drenado arranque y saque varias muestras antes de que
// entre la siguiente, en vez de ir justo al borde.
constexpr size_t kQuietOutboxReserve = 4;

void handleQuiet(const LoraP2P::RxFrame& f) {
    if (f.payload_length != 6) return;

    uint32_t start_epoch;
    uint16_t duration_s;
    std::memcpy(&start_epoch, &f.payload[0], sizeof(start_epoch));
    std::memcpy(&duration_s,   &f.payload[4], sizeof(duration_s));

    if (duration_s == 0 || duration_s > kQuietMaxS) {
        diag::log("INFO", "node.quiet", "quiet.window_ignored", "duration_s=%u max_duration_s=%u\n", duration_s, kQuietMaxS);
        return;
    }
    // Sin hora no hay forma de saber cuándo empieza. Un nodo sin reloj no
    // muestrea desde v3.0, así que ya está en un estado conocido; aquí se
    // limita a no participar.
    if (!nodeclock::synced()) {
        diag::log("INFO", "node.quiet", "quiet.window_ignored", "reason=clock_unsynchronized");
        return;
    }

    if (start_epoch != g_quiet_start_epoch || duration_s != g_quiet_duration_s) {
        g_quiet_start_epoch = start_epoch;
        g_quiet_duration_s   = duration_s;
        const uint32_t now_epoch = nodeclock::epochNow();
        diag::log("INFO", "node.quiet", "quiet.window", "duration_s=%u state=%s\n", duration_s, (start_epoch > now_epoch)
                          ? "scheduled"
                          : (now_epoch < start_epoch + duration_s ? "active" : "expired"));
    }
    // Se reenvía como el beacon, para que llegue a los nodos a más de un
    // salto. Sin esto, una difusión solo silenciaría el primer anillo.
    relayDownlink(f, "quiet");
}

// Mantiene la cola retenida mientras dura la ventana. Se refresca cada tick de
// un segundo en vez de retener de una vez toda la duración: si el nodo pierde
// la cuenta o la ventana se cancela, la retención expira sola en un segundo en
// lugar de dejarlo mudo hasta el final.
void quietTick(uint32_t now_ms) {
    if (fwnet::firmwareOnly()) return;
    if (g_quiet_start_epoch == 0) return;
    if (!nodeclock::synced()) return;

    const uint32_t now_epoch = nodeclock::epochNow();
    if (now_epoch < g_quiet_start_epoch) return;              // aún no empieza
    if (now_epoch >= g_quiet_start_epoch + g_quiet_duration_s) {     // ya terminó
        diag::log("INFO", "node.quiet", "quiet.window_completed", "queue_released=true");
        g_quiet_start_epoch = 0;
        g_quiet_duration_s   = 0;
        return;
    }
    // Las muestras propias y en custodia comparten la bandeja. Cuando se
    // llena se rechazan las nuevas, por lo que se reserva espacio para medir.
    if (outbox.space() <= kQuietOutboxReserve) {
        diag::log("WARNING", "node.quiet", "quiet.window_cancelled", "reason=outbox_near_capacity free_slots=%u\n", static_cast<unsigned>(outbox.space()));
        g_quiet_start_epoch = 0;
        g_quiet_duration_s   = 0;
        return;
    }

    lora.holdQueue(1500);   // algo más que el tick, para no dejar huecos
    static uint32_t last_log_ms = 0;
    if (now_ms - last_log_ms > 30000) {
        last_log_ms = now_ms;
        diag::log("INFO", "node.quiet", "quiet.active", "remaining_s=%lu outbox_free=%u capacity=%u\n", static_cast<unsigned long>(g_quiet_start_epoch + g_quiet_duration_s - now_epoch), static_cast<unsigned>(outbox.space()), static_cast<unsigned>(Outbox::capacity()));
    }
}

// ----- Actualización de firmware por LoRa (frame-format.md §18) -----

// Respuesta a la oferta dirigida, con el identificador recibido en ella.
void sendFwStatus(fwota::State state, uint32_t xfer_id) {
    if (!g_lora_ready || !mesh.hasParent()) return;
    nextSeq();
    lora.sendFwStatus(g_lora_seq, mesh.parentId(), xfer_id,
                      0, static_cast<uint8_t>(state));
}

// ----- Difusión de firmware (§20) -----

// FW_BCAST_OFFER: anuncio de imagen. A toda la red, o a este nodo en concreto.
//
// El transporte es el mismo en los dos casos (§20.12): escribir en cualquier
// orden, mapa de bits y reparación al final valen igual para uno que para
// veinte. Lo único que cambia es a quién va dirigida y si se contesta.
//
// A la difusión NO se contesta: veinte nodos respondiendo a la vez costarían
// más que el propio anuncio y se pisarían entre ellos. A la dirigida SÍ, una
// sola vez y antes de que empiecen a llegar datos, porque el emisor necesita
// saber si el nodo la acepta o la rechaza por tener ya esa versión. Durante la
// emisión el nodo sigue callado, que es de lo que se trata.
void handleFwBcastOffer(const LoraP2P::RxFrame& f) {
    if (fwnet::transferActive() || fwnet::serving()) return;
    const bool directed = (f.dest_id == g_cfg.node_id);
    if (!directed && f.dest_id != protocol::kAddrBroadcast) {
        relayDownlink(f, "fw-bcast-offer");
        return;
    }
    if (f.payload_length < 43) return;   // xfer+len+sha+K+R
    uint32_t xfer, total;
    uint16_t bk;
    std::memcpy(&xfer,  &f.payload[0], sizeof(xfer));
    std::memcpy(&total, &f.payload[4], sizeof(total));
    const uint8_t* sha = &f.payload[8];
    std::memcpy(&bk, &f.payload[40], sizeof(bk));
    const uint8_t br = f.payload[42];

    char version[33] = {0};
    const size_t vn = f.payload_length - 43;
    if (vn > 0) std::memcpy(version, &f.payload[43],
                            vn < sizeof(version) - 1 ? vn : sizeof(version) - 1);

    static uint32_t last_announced_transfer = 0;
    const fwbcast::Offer r = fwbcast::onOffer(xfer, total, sha, version, bk, br);

    // La respuesta usa el FW_STATUS de §18.3, que el emisor ya sabe leer, en
    // vez de inventar una trama nueva para decir lo mismo.
    if (directed) {
        // El identificador es el de ESTA transferencia, no el de fwota: en el
        // camino de §20 el estado vive en fwbcast, y el emisor descarta un
        // estado cuyo identificador no cuadre con el suyo.
        sendFwStatus(r == fwbcast::Offer::ACCEPTED ? fwota::State::ACCEPTED
                   : r == fwbcast::Offer::REJECTED ? fwota::State::REJECTED
                                                   : fwota::State::ERROR,
                     xfer);
    }
    // El anuncio se repite durante todo el margen previo (§20.6), así que el
    // log solo habla la primera vez de cada transferencia: si no, serían
    // decenas de líneas idénticas antes de recibir un solo byte.
    if (last_announced_transfer != xfer) {
        last_announced_transfer = xfer;
        diag::log("INFO", "node.firmware_broadcast", "firmware_broadcast.offer", "version=%s bytes=%lu result=%s\n", version[0] ? version : "?", static_cast<unsigned long>(total), r == fwbcast::Offer::ACCEPTED ? "accepted"
                    : r == fwbcast::Offer::REJECTED ? "rejected"
                                                    : "error");
    }
}

// FW_BCAST_DATA: un fragmento, original o mezcla.
//
// NO se reenvía, y es deliberado (§20.11). Repetir lo que se oye en una malla
// con lazos multiplica cada fragmento, y cada repetición es una transmisión, o
// sea un nodo que durante ese rato no escucha: sería romper la ventana de
// silencio con las propias tramas de la difusión. El precio es que un nodo a
// dos saltos necesita una transferencia dirigida con este mismo transporte.
void handleFwBcastData(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id && f.dest_id != protocol::kAddrBroadcast) {
        relayDownlink(f, "fw-bcast-data");
        return;
    }
    if (f.payload_length < 7) return;    // xfer(4) + index(2) + al menos 1
    uint32_t xfer;
    uint16_t index;
    std::memcpy(&xfer,  &f.payload[0], sizeof(xfer));
    std::memcpy(&index, &f.payload[4], sizeof(index));
    fwbcast::onData(xfer, index, &f.payload[6], f.payload_length - 6);

    // Traza cada 256 fragmentos: con 2698 por pasada, una línea por fragmento
    // llenaría el log y ralentizaría la propia recepción.
    static uint16_t fragments_since_log = 0;
    if (++fragments_since_log >= 256) {
        fragments_since_log = 0;
        diag::log("DEBUG", "node.firmware_broadcast", "firmware_broadcast.progress", "source_fragments_received=%u total=%u\n", static_cast<unsigned>(fwbcast::totalFrags() - fwbcast::missing()), static_cast<unsigned>(fwbcast::totalFrags()));
    }
}

// FW_BCAST_POLL: el gateway pregunta a ESTE nodo qué le falta. Se cierra el
// bloque abierto antes de contestar, porque sus mezclas todavía pueden rellenar
// huecos y pedir lo que se puede despejar solo sería gastar aire de más.
void handleFwBcastPoll(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "fw-bcast-poll"); return; }
    if (f.payload_length < 4) return;
    uint32_t xfer;
    std::memcpy(&xfer, &f.payload[0], sizeof(xfer));

    // Los dos motivos por los que esta respuesta puede no salir SE DICEN, y no
    // se descartan en silencio. El 1-ago-2026 el nodo tenía la imagen entera y
    // verificada, no contestó a esta pregunta, y el emisor dio por fallida una
    // entrega impecable. Se supo razonando sobre el código en vez de leyéndolo,
    // que es justo lo que un log evita.
    if (xfer != fwbcast::xfer()) {
        diag::log("INFO", "node.firmware_broadcast", "firmware_broadcast.poll_ignored", "requested_transfer_id=%08lX active_transfer_id=%08lX\n", static_cast<unsigned long>(xfer), static_cast<unsigned long>(fwbcast::xfer()));
        return;
    }
    if (!mesh.hasParent()) {
        diag::log("INFO", "node.firmware_broadcast", "firmware_broadcast.poll_unanswered", "reason=no_parent");
        return;
    }

    fwbcast::closeBlock();

    const uint8_t part_count = fwbcast::mapParts();
    uint8_t bits[160];
    for (uint8_t i = 0; i < part_count; ++i) {
        const size_t n = fwbcast::mapPart(i, bits, sizeof(bits));
        if (n == 0) break;
        nextSeq();
        lora.sendFwBcastMap(g_lora_seq, mesh.parentId(), xfer, i, part_count, bits, n);
        // Espaciado entre partes: salen seguidas del mismo nodo y sin este
        // hueco la segunda pisaría la confirmación de la primera en el aire.
        lora.holdQueue(600);
    }
    diag::log("DEBUG", "node.firmware_broadcast", "firmware_broadcast.map_sent", "missing=%u total=%u\n", static_cast<unsigned>(fwbcast::missing()), static_cast<unsigned>(fwbcast::totalFrags()));
}

uint32_t firmware_radio_buckets[60]={},firmware_radio_expiry[60]={},firmware_radio_previous=0;

void observeFirmwareRadioBudget() {
    const uint32_t now=millis(),current=lora.txAirtimeMs();
    const uint8_t slot=(now/60000)%60;
    for(uint8_t i=0;i<60;++i) if(int32_t(now-firmware_radio_expiry[i])>=0)firmware_radio_buckets[i]=0;
    firmware_radio_buckets[slot]+=current-firmware_radio_previous;
    firmware_radio_expiry[slot]=now+3600000;
    firmware_radio_previous=current;
}

bool emitFirmwareNetwork(const uint8_t* wire,size_t length) {
    fwnet::Message m;
    if(!fwnet::authenticate(wire,length,m) || !(m.op&0x80))return false;
    lora.setFirmwareOnly(fwnet::firmwareOnly());
    if(m.path[m.count-1]==g_cfg.node_id && g_cfg.super_node && nbsvc.ready()) {
        uint8_t deployment_uid[6];if(!deviceid::deployment(deployment_uid))return false;
        char deployment[13],body[2*fwnet::kMaxWire+1],json[768],topic[80];
        deviceid::text(deployment_uid,6,deployment);
        for(size_t i=0;i<length;++i)snprintf(body+2*i,3,"%02x",wire[i]);
        JsonDocument doc;doc["schema_version"]="4.0";doc["kind"]="firmware";
        doc["deployment_id"]=deployment;doc["origin"]=m.path[0];doc["body"]=body;
        if(measureJson(doc)>=sizeof(json))return false;
        serializeJson(doc,json,sizeof(json));
        snprintf(topic,sizeof(topic),"modulinkr/v2/%s/%u/cmd/response",deployment,g_cfg.node_id);
        return nbsvc.publishMessage(topic,json);
    }
    if(m.path[0]!=g_cfg.node_id || m.count<2 || !g_lora_ready || length>protocol::kMaxPayloadSecure)return false;
    nextSeq();
    return lora.sendRoute(m.path[1],m.path[m.count-1],g_lora_seq,
        protocol::kFrameFwNetworkResult,wire,length,m.count)==LoraP2P::Status::OK;
}

bool incomingCellularFirmware(JsonDocument& doc) {
    if(strcmp(doc["kind"]|"","firmware"))return false;
    uint8_t deployment_uid[6];if(!deviceid::deployment(deployment_uid))return true;
    char deployment[13];deviceid::text(deployment_uid,6,deployment);
    if(strcmp(doc["deployment_id"]|"",deployment) || !doc["origin"].is<unsigned>() ||
        doc["origin"].as<unsigned>()!=255)return true;
    const char* text=doc["body"]|"";const size_t chars=strlen(text);
    if(chars%2 || chars>2*fwnet::kMaxWire)return true;
    uint8_t wire[fwnet::kMaxWire];
    auto digit=[](char c)->int {return c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:-1;};
    for(size_t i=0;i<chars/2;++i) {
        int a=digit(text[2*i]),b=digit(text[2*i+1]);if(a<0||b<0)return true;
        wire[i]=uint8_t(16*a+b);
    }
    fwnet::Message m;
    if(!fwnet::authenticate(wire,chars/2,m) || m.op&0x80 || m.path[0]!=g_cfg.node_id ||
        !nodeclock::synced() || m.expires<=nodeclock::epochNow() ||
        m.expires-nodeclock::epochNow()>fwnet::kMaxLease)return true;
    if(m.count==1)fwnet::control(wire,chars/2,true);
    else if(g_cfg.relay_enabled && g_lora_ready && chars/2<=protocol::kMaxPayloadSecure) {
        nextSeq();lora.sendRoute(m.path[1],m.path[m.count-1],g_lora_seq,
            protocol::kFrameFwNetworkControl,wire,chars/2,m.count);
    }
    return true;
}

void handleFirmwareNetworkFrame(const LoraP2P::RxFrame& f) {
    fwnet::Message m;
    if(f.hop_dst!=g_cfg.node_id || !fwnet::authenticate(f.payload,f.payload_length,m) ||
        !nodeclock::synced() || m.expires<=nodeclock::epochNow() ||
        m.path[0]!=f.origin_id || m.path[m.count-1]!=f.dest_id)return;
    int position=-1;
    for(uint8_t i=0;i<m.count;++i)if(m.path[i]==g_cfg.node_id)position=i;
    if(position<=0 || m.path[position-1]!=f.hop_src)return;
    if(position<m.count-1) {
        if(g_cfg.relay_enabled && f.ttl)lora.forwardFrame(f,m.path[position+1]);
        return;
    }
    if(f.frame_type==protocol::kFrameFwNetworkControl && !(m.op&0x80))fwnet::control(f.payload,f.payload_length);
    else if(f.frame_type==protocol::kFrameFwNetworkResult && m.op&0x80 &&
        memcmp(m.uid,f.identity.uid,6)==0)emitFirmwareNetwork(f.payload,f.payload_length);
}

void handleFwInstall(const LoraP2P::RxFrame& f);

void initializeFirmwareNetwork() {
    uint8_t deployment_uid[6];if(!deviceid::deployment(deployment_uid))return;
    fwnet::Hooks hooks;
    hooks.epoch=[]()->uint32_t{return nodeclock::synced()?nodeclock::epochNow():0;};
    hooks.freeSlots=[]()->size_t{return outbox.space();};
    hooks.storageOk=[]()->bool{return outbox.storageHealthy();};
    hooks.busy=[]()->bool{return sampler.cycleActive() || g_maintenance_restart_ms || cfgota::active() || configReadSending() ||
        g_write.active || g_raw.active || g_trial_active || g_fw_trial_active || configstore::pendingAt();};
    hooks.emit=emitFirmwareNetwork;
    hooks.data=[](uint32_t xfer,uint16_t index,const uint8_t* data,size_t length,bool override_budget)->bool {
        if(!g_lora_ready || (override_budget ? !lora.canSendReservedFirmware() : lora.txQueued()!=0))return false;
        observeFirmwareRadioBudget();
        uint32_t used=0;for(auto bucket:firmware_radio_buckets)used+=bucket;
        const uint32_t toa=lora.frameAirtimeMs(protocol::kOverhead+protocol::kSecEnvelope+6+length);
        if(!override_budget && uint64_t(used)+toa>uint64_t(fwnet::airtimeLimit())*9/10)return false;
        uint8_t payload[166];fwnet::put32(payload,xfer);fwnet::put16(payload+4,index);memcpy(payload+6,data,length);
        nextSeq();return lora.sendRoute(0,0,g_lora_seq,protocol::kFrameFwNetworkData,payload,length+6,1)==LoraP2P::Status::OK;
    };
    hooks.install=[](uint32_t xfer,const uint8_t* sha) {
        LoraP2P::RxFrame frame{};frame.dest_id=g_cfg.node_id;frame.origin_id=255;frame.payload_length=36;
        memcpy(frame.payload,&xfer,4);memcpy(frame.payload+4,sha,32);handleFwInstall(frame);
    };
    const auto own=deviceid::own();
    fwnet::begin(g_cfg.security_enabled,g_cfg.security_key,deployment_uid,own.uid,g_cfg.node_id,hooks);
}

void dispatchCellularConfig(uint8_t type, const uint8_t* body, size_t length,
                            const uint8_t* path, uint8_t n) {
    if(fwnet::firmwareOnly() || fwnet::transferActive())return;
    if (!n || n>16 || length<4 || length>protocol::kMaxPayloadSecure ||
        (type!=protocol::kFrameConfigPush && type!=protocol::kFrameConfigCommit && type!=protocol::kFrameConfigGet)) return;
    uint32_t token; memcpy(&token,body,4);
    if (!token) return;
    const bool backup_query = type == protocol::kFrameConfigGet && remotebackup::isQueryLength(length);
    if (backup_query) {
        remotebackup::Device scope;
        remotebackup::Query query;
        remotebackup::Key key{};
        const bool authenticated = remoteBackupDevice(scope) && remotebackup::authenticateQuery(scope, body, length, query, key);
        mbedtls_platform_zeroize(key.data(), key.size());
        if (!authenticated) return;
    }
    if (configCellularActive()) {
        if (n != g_config_path_count || memcmp(path, g_config_path, n)) return;
        if (token != g_config_route_token && (!backup_query || cfgota::active() || g_cfgread_mask)) return;
    }
    if (!configCellularActive() && (firmwareDownloadActive() || cfgota::active() || g_cfgread_mask ||
        g_write.active || g_raw.active || g_maintenance_restart_ms || g_fw_trial_active ||
        (!backup_query && (g_trial_active || configstore::pendingAt())))) {
        diag::log("WARNING","node.config","config.request_rejected","reason=busy frame=%u",type);
        return;
    }
    memcpy(g_config_path,path,n); g_config_path_count=n;
    g_config_route_token=token; g_config_route_until=millis()+600000;
    LoraP2P::RxFrame inner{}; inner.dest_id=g_cfg.node_id;
    inner.origin_id=protocol::kAddrGateway; inner.payload_length=length;
    memcpy(inner.payload,body,length);
    g_config_cellular_dispatch=true;
    if(type==protocol::kFrameConfigPush) handleConfigPush(inner);
    else if(type==protocol::kFrameConfigCommit) handleConfigCommit(inner);
    else handleConfigGet(inner);
    g_config_cellular_dispatch=false;
}

void handleConfigRoute(const LoraP2P::RxFrame& f) {
    if(f.hop_dst!=g_cfg.node_id || f.payload_length<7) return;
    uint8_t n=f.payload[0]; const uint8_t* path=f.payload+1;
    if(n>16 || f.payload_length<=n+2 || !writecmd::pathValid(path,n) ||
       path[0]!=f.origin_id || path[n-1]!=f.dest_id) return;
    int pos=-1; for(uint8_t i=0;i<n;++i) if(path[i]==g_cfg.node_id) pos=i;
    if(pos<=0 || path[pos-1]!=f.hop_src) return;
    if(pos<n-1) { if(g_cfg.relay_enabled && f.ttl) lora.forwardFrame(f,path[pos+1]); return; }
    uint8_t type=path[n]; const uint8_t* body=path+n+1; size_t length=f.payload_length-n-2;
    diag::log("INFO","node.config","config.route_received","origin=%u frame=%u bytes=%u response=%s",
        f.origin_id,type,static_cast<unsigned>(length),f.frame_type==protocol::kFrameConfigRouteResult ? "true" : "false");
    if(f.frame_type==protocol::kFrameConfigRoute) dispatchCellularConfig(type,body,length,path,n);
    else if(g_cfg.super_node && nbsvc.ready() &&
        (type==protocol::kFrameConfigAck || type==protocol::kFrameConfigData || type==protocol::kFrameConfigResult)) {
        uint8_t deployment_uid[6]; if(!deviceid::deployment(deployment_uid)) return;
        char deployment[13]; deviceid::text(deployment_uid,6,deployment);
        JsonDocument doc; doc["schema_version"]="4.0"; doc["deployment_id"]=deployment;
        doc["kind"]="config"; doc["origin"]=f.origin_id; doc["frame_type"]=type;
        char target_uid[13],publisher_uid[13]; deviceid::text(f.identity.uid,6,target_uid);
        deviceid::text(deviceid::own().uid,6,publisher_uid);
        doc["device_uid"]=target_uid; doc["publisher_uid"]=publisher_uid;
        char hex[2*protocol::kMaxPayload+1]; for(size_t i=0;i<length;++i) snprintf(hex+2*i,3,"%02x",body[i]);
        doc["body"]=hex; char json[640],topic[96]; serializeJson(doc,json,sizeof(json));
        snprintf(topic,sizeof(topic),"modulinkr/v2/%s/%u/cmd/response",deployment,g_cfg.node_id);
        const bool queued=nbsvc.publishMessage(topic,json);
        diag::log(queued ? "INFO" : "WARNING","node.config",
            queued ? "config.response_queued" : "config.response_rejected",
            "origin=%u frame=%u bytes=%u",f.origin_id,type,static_cast<unsigned>(length));
    }
}

bool incomingCellularConfig(JsonDocument& doc) {
    if(strcmp(doc["kind"]|"","config")) return false;
    auto rejected=[](const char* reason) {
        diag::log("WARNING","node.config","config.command_rejected","reason=%s",reason);
        return true;
    };
    uint8_t deployment_uid[6],uid[6]; const auto own=deviceid::own();
    if(!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id) ||
       !deviceid::parse(doc["destination_uid"]|"",6,uid) || memcmp(uid,own.uid,6)) return rejected("destination_identity");
    char deployment[13]; deviceid::text(deployment_uid,6,deployment);
    if(strcmp(doc["deployment_id"]|"",deployment)) return rejected("deployment");
    if(!nodeclock::synced()) return rejected("clock_unsynchronized");
    uint32_t expires=doc["expires"]|0U;
    if(expires<nodeclock::epochNow() || expires-nodeclock::epochNow()>600) return rejected("expiry");
    JsonArrayConst route=doc["path"].as<JsonArrayConst>();
    if(!route.size() || route.size()>16) return rejected("path_length");
    uint8_t path[16],n=route.size();
    for(uint8_t i=0;i<n;++i) { if(!route[i].is<unsigned>() || route[i].as<unsigned>()>254) return rejected("path_address"); path[i]=route[i].as<uint8_t>(); }
    if(!writecmd::pathValid(path,n) || path[0]!=g_cfg.node_id) return rejected("path");
    deviceid::Stamp target=own;
    if(path[n-1]!=g_cfg.node_id && !deviceid::peer(path[n-1],target)) return rejected("target_unknown");
    if(!deviceid::parse(doc["target_uid"]|"",6,uid) || memcmp(uid,target.uid,6)) return rejected("target_identity");
    const char* hex=doc["body"]|""; size_t chars=strlen(hex);
    if(chars%2 || chars<8 || chars/2+2+n>protocol::kMaxPayloadSecure) return rejected("body_length");
    uint8_t payload[protocol::kMaxPayloadSecure]; payload[0]=n; memcpy(payload+1,path,n);
    if(!doc["frame_type"].is<unsigned>()) return rejected("frame_type");
    unsigned type=doc["frame_type"].as<unsigned>();
    if(type!=0x13 && type!=0x15 && type!=0x17) return rejected("frame_type");
    payload[n+1]=type;
    auto digit=[](char c)->int { if(c>='0'&&c<='9') return c-'0'; if(c>='a'&&c<='f') return c-'a'+10; return -1; };
    for(size_t i=0;i<chars/2;++i) { int a=digit(hex[2*i]),b=digit(hex[2*i+1]); if(a<0||b<0) return rejected("body_encoding"); payload[n+2+i]=16*a+b; }
    diag::log("INFO","node.config","config.command_received","target=%u frame=%u bytes=%u path_nodes=%u",
        path[n-1],type,static_cast<unsigned>(chars/2),n);
    if(n==1) dispatchCellularConfig(type,payload+n+2,chars/2,path,n);
    else if(g_lora_ready && g_cfg.relay_enabled) {
        nextSeq();
        const auto status=lora.sendRoute(path[1],path[n-1],g_lora_seq,protocol::kFrameConfigRoute,payload,n+2+chars/2,n);
        const bool queued=status==LoraP2P::Status::OK;
        diag::log(queued ? "INFO" : "WARNING","node.config",
            queued ? "config.route_queued" : "config.route_rejected",
            "target=%u next_hop=%u frame=%u status=%u",path[n-1],path[1],type,static_cast<unsigned>(status));
    } else return rejected(g_lora_ready ? "relay_disabled" : "radio_unavailable");
    return true;
}

void publishRawFragment(uint8_t origin, const uint8_t* fragment, size_t length) {
    uint8_t deployment_uid[6]; deviceid::Stamp target = deviceid::own();
    if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id) ||
        (origin != g_cfg.node_id && !deviceid::peer(origin, target))) return;
    char deployment[13], own_uid[13], target_uid[13], hex[281], topic[80], json[768];
    deviceid::text(deployment_uid, 6, deployment); deviceid::text(deviceid::own().uid, 6, own_uid);
    deviceid::text(target.uid, 6, target_uid);
    if (length > 140) return;
    for (size_t i = 0; i < length; ++i) snprintf(hex + 2 * i, 3, "%02x", fragment[i]);
    hex[2 * length] = 0;
    JsonDocument doc; doc["kind"] = "modbus_raw"; doc["schema_version"] = "4.0";
    doc["deployment_id"] = deployment; doc["device_uid"] = own_uid;
    doc["publisher_boot"] = deviceid::own().boot; doc["target_uid"] = target_uid;
    doc["origin"] = origin; doc["fragment"] = hex;
    if (serializeJson(doc, json, sizeof(json)) >= sizeof(json) - 1) return;
    snprintf(topic, sizeof(topic), "modulinkr/v2/%s/%u/cmd/response", deployment, g_cfg.node_id);
    if (!nbsvc.publishMessage(topic, json))
        diag::log("WARNING", "node.command", "raw.response_not_queued", "origin=%u", origin);
}
void replyRaw(const uint8_t* path, uint8_t n, const rawmodbus::Result& result,
              uint32_t received_hash = 0, uint8_t received_mask = 0) {
    if (!n || n > 16 || (n == 1 && !g_cfg.super_node)) return;
    uint8_t body[rawmodbus::kMaxTransfer]; const size_t length = rawmodbus::encodeResult(body, result);
    if (received_mask && received_hash != rawmodbus::hash(body, length)) received_mask = 0;
    for (size_t offset = 0; offset < length; offset += rawmodbus::kChunk) {
        if (received_mask & (1u << (offset / rawmodbus::kChunk))) continue;
        uint8_t payload[157]; const size_t bytes = rawmodbus::fragment(payload + 1 + n, result.id, body, length, offset);
        if (n == 1 && g_cfg.super_node) { publishRawFragment(g_cfg.node_id, payload + 1 + n, bytes); continue; }
        payload[0] = n; for (uint8_t i = 0; i < n; ++i) payload[1 + i] = path[n - 1 - i];
        nextSeq();
        const auto status = lora.sendRoute(path[n - 2], path[0], g_lora_seq, protocol::kFrameModbusRawResult, payload, 1 + n + bytes, n);
        if (status != LoraP2P::Status::OK)
            diag::log("WARNING", "node.command", "raw.response_not_queued", "id=%lu offset=%u", static_cast<unsigned long>(result.id), static_cast<unsigned>(offset));
        lora.holdQueue(600);
        if (status == LoraP2P::Status::OK)
            diag::log("INFO", "node.command", "raw.response_queued", "id=%lu seq=%u state=%u offset=%u",
                      static_cast<unsigned long>(result.id), g_lora_seq, result.state, static_cast<unsigned>(offset));
    }
}
bool rawResult(uint32_t id, uint32_t fingerprint, uint16_t total, rawmodbus::Result& result) {
    if (rawmodbus::lookup(id, fingerprint, result)) return true;
    if (!g_raw.length || rawmodbus::u32(g_raw.body) != id) return false;
    if (g_raw.length == total && rawmodbus::hash(g_raw.body, g_raw.length) == fingerprint)
        result.state = g_raw.outcome;
    else result.state = 4;
    return true;
}

void queueRaw(const uint8_t* fragment, size_t length, const uint8_t* path, uint8_t n) {
    if (length < 13 || length > 140 || !n || n > 16) return;
    const uint32_t id = rawmodbus::u32(fragment), checksum = rawmodbus::u32(fragment + 4);
    if (!id) return;
    const uint16_t offset = rawmodbus::u16(fragment + 10);
    const uint16_t total = rawmodbus::u16(fragment + 8);
    if (g_write.active || (g_raw.active && (rawmodbus::u32(g_raw.body) != id || rawmodbus::hash(g_raw.body, g_raw.length) != checksum))) {
        diag::log("INFO", "node.command", "raw.fragment_rx", "id=%lu offset=%u total=%u busy=1",
                  static_cast<unsigned long>(id), offset, total);
        rawmodbus::Result r; r.id = id; r.fingerprint = checksum; r.state = 6; replyRaw(path, n, r); return;
    }
    if (g_raw_assembly_count != n || memcmp(g_raw_assembly_path, path, n) || millis() - g_raw_assembly_at > 330000) {
        g_raw_assembly.mask = 0; g_raw_assembly.id = 0;
        g_raw_assembly_count = n; memcpy(g_raw_assembly_path, path, n);
    }
    g_raw_assembly_at = millis();
    const bool complete = g_raw_assembly.accept(fragment, length);
    diag::log("INFO", "node.command", "raw.fragment_rx", "id=%lu offset=%u total=%u mask=%u complete=%u",
              static_cast<unsigned long>(id), offset, total, g_raw_assembly.mask, static_cast<unsigned>(complete));
    if (!complete) return;
    rawmodbus::Request request;
    if (!rawmodbus::decode(g_raw_assembly.data, g_raw_assembly.length, request) || request.id != id) {
        g_raw_assembly.mask = 0;
        diag::log("WARNING", "node.command", "raw.request_decode_failed", "id=%lu", static_cast<unsigned long>(id));
        rawmodbus::Result rejected;
        rejected.id = id;
        rejected.fingerprint = checksum;
        replyRaw(path, n, rejected);
        return;
    }
    rawmodbus::Result result;
    if (rawResult(id, checksum, total, result)) {
        replyRaw(path, n, result);
        return;
    }
    g_raw.active = true; g_raw.length = g_raw_assembly.length; g_raw.outcome = 0;
    memcpy(g_raw.body, g_raw_assembly.data, g_raw.length); memcpy(g_raw.path, path, n); g_raw.path_count = n;
    result.state = 0;
    replyRaw(path, n, result);
}
bool rawOperationsBusy() {
    return g_write.active || g_maintenance_restart_ms || firmwareDownloadActive() || fwnet::transferActive() ||
           fwnet::firmwareOnly() || cfgota::active() || g_trial_active || g_fw_trial_active ||
           configReadSending() || configCellularActive() || configstore::pendingAt();
}

void handleRawQuery(const LoraP2P::RxFrame& f) {
    const uint8_t path[] = {protocol::kAddrGateway, g_cfg.node_id};
    if (g_cfg.sf != 7 || f.origin_id != path[0] || f.hop_src != path[0] ||
        f.hop_dst != path[1] || f.dest_id != path[1] || !nodeclock::synced() ||
        !lora.canSendRawReady() || rawOperationsBusy()) return;

    rawmodbus::Query query;
    if (!rawmodbus::decodeQuery(f.payload, f.payload_length, nodeclock::epochNow(), query)) return;

    rawmodbus::Result result;
    if (rawResult(query.id, query.fingerprint, query.total, result)) {
        replyRaw(path, sizeof(path), result, query.result_hash, query.result_mask);
        return;
    }
    if (g_raw.active) {
        result.state = 6;
        replyRaw(path, sizeof(path), result);
        return;
    }
    if (query.status_only) {
        result.state = 8;
        replyRaw(path, sizeof(path), result);
        return;
    }

    uint8_t mask = 0;
    if (g_raw_assembly_count == sizeof(path) && memcmp(g_raw_assembly_path, path, sizeof(path)) == 0 &&
        millis() - g_raw_assembly_at <= 330000 && g_raw_assembly.id == query.id) {
        if (g_raw_assembly.checksum != query.fingerprint || g_raw_assembly.length != query.total) {
            result.state = 4;
            replyRaw(path, sizeof(path), result);
            return;
        }
        mask = g_raw_assembly.mask;
    }
    uint8_t ready[12];
    rawmodbus::put32(ready, query.id);
    rawmodbus::put32(ready + 4, query.fingerprint);
    rawmodbus::put16(ready + 8, query.total);
    ready[10] = query.ticket;
    ready[11] = mask;
    nextSeq();
    const auto status = lora.sendRoute(path[0], path[0], g_lora_seq, protocol::kFrameModbusRawReady,
                                       ready, sizeof(ready), 1);
    if (status == LoraP2P::Status::OK)
        diag::log("INFO", "node.command", "raw.ready", "id=%lu ticket=%u mask=%u seq=%u",
                  static_cast<unsigned long>(query.id), query.ticket, mask, g_lora_seq);
}
void handleRawFrame(const LoraP2P::RxFrame& f) {
    if (f.hop_dst != g_cfg.node_id || f.payload_length < 16) return;
    const uint8_t n = f.payload[0]; const uint8_t* path = f.payload + 1;
    if (n < 2 || n > 16 || f.payload_length < 1 + n + 13 || !writecmd::pathValid(path, n) || path[0] != f.origin_id || path[n - 1] != f.dest_id) return;
    int position = -1; for (uint8_t i = 0; i < n; ++i) if (path[i] == g_cfg.node_id) position = i;
    if (position <= 0 || path[position - 1] != f.hop_src) return;
    if (position < n - 1) { if (g_cfg.relay_enabled && f.ttl) lora.forwardFrame(f, path[position + 1]); return; }
    const uint8_t* fragment = path + n; const size_t length = f.payload_length - 1 - n;
    if (f.frame_type == protocol::kFrameModbusRaw) queueRaw(fragment, length, path, n);
    else if (g_cfg.super_node && f.origin_id != protocol::kAddrGateway) publishRawFragment(f.origin_id, fragment, length);
}
bool incomingCellularRaw(JsonDocument& doc) {
    if (strcmp(doc["kind"] | "", "modbus_raw")) return false;
    uint8_t deployment_uid[6], destination[6], target_uid[6]; const auto own = deviceid::own();
    if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id) || !deviceid::parse(doc["destination_uid"] | "", 6, destination) || memcmp(destination, own.uid, 6)) return true;
    char deployment[13]; deviceid::text(deployment_uid, 6, deployment);
    if (strcmp(doc["deployment_id"] | "", deployment)) return true;
    JsonArrayConst route = doc["path"].as<JsonArrayConst>();
    uint8_t path[16]; const size_t n = route.size(); if (!n || n > 16) return true;
    for (size_t i = 0; i < n; ++i) { if (!route[i].is<unsigned>() || route[i].as<unsigned>() > 254) return true; path[i] = route[i].as<uint8_t>(); }
    if (!writecmd::pathValid(path, n) || path[0] != g_cfg.node_id) return true;
    deviceid::Stamp target = own;
    if ((path[n - 1] != g_cfg.node_id && !deviceid::peer(path[n - 1], target)) || !deviceid::parse(doc["target_uid"] | "", 6, target_uid) || memcmp(target_uid, target.uid, 6)) return true;
    const char* hex = doc["fragment"] | ""; const size_t chars = strlen(hex);
    if (chars < 26 || chars > 280 || chars % 2) return true;
    uint8_t fragment[140];
    auto digit = [](char c)->int { if (c >= '0' && c <= '9') return c - '0'; if (c >= 'a' && c <= 'f') return c - 'a' + 10; return -1; };
    for (size_t i = 0; i < chars / 2; ++i) { const int a = digit(hex[2 * i]), b = digit(hex[2 * i + 1]); if (a < 0 || b < 0) return true; fragment[i] = a * 16 + b; }
    if (n == 1) queueRaw(fragment, chars / 2, path, n);
    else if (g_lora_ready && g_cfg.relay_enabled) {
        uint8_t payload[157]; payload[0] = n; memcpy(payload + 1, path, n); memcpy(payload + 1 + n, fragment, chars / 2);
        nextSeq(); lora.sendRoute(path[1], path[n - 1], g_lora_seq, protocol::kFrameModbusRaw, payload, 1 + n + chars / 2, n);
    }
    return true;
}
void rawTick() {
    if (!g_raw.active) return;
    if (g_sample_after_write || sampler.cycleActive() || !modbus.readyForTransaction(millis())) return;
    if (g_lora_ready && (!lora.modbusWindow(millis()) || pending.count())) return;
    const auto result = rawmodbus::execute(g_raw.body, g_raw.length, g_cfg, modbus, nodeclock::synced() ? nodeclock::epochNow() : 0, rawOperationsBusy());
    g_raw.outcome = result.state;
    replyRaw(g_raw.path, g_raw.path_count, result); g_raw.active = false;
    uint32_t gap = 250;
    for (uint8_t i = 0; i < g_cfg.n_devices; ++i) if (g_cfg.devices[i].slave_id == g_raw.body[14]) gap = g_cfg.devices[i].inter_read_ms;
    modbus.deferTransaction(millis(), gap);
    diag::log("INFO", "node.command", "raw.result", "id=%lu state=%u modbus_status=%u duration_ms=%lu response_bytes=%u",
              static_cast<unsigned long>(result.id), result.state, result.bus, static_cast<unsigned long>(result.elapsed), result.length);
}

void publishWriteResult(uint8_t origin, const deviceid::Stamp& target, const writecmd::Result& result) {
    uint8_t deployment_uid[6];
    if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id)) return;
    const auto publisher = deviceid::own();
    char deployment[13], publisher_uid[13], target_uid[13];
    deviceid::text(deployment_uid, 6, deployment);
    deviceid::text(publisher.uid, 6, publisher_uid);
    deviceid::text(target.uid, 6, target_uid);
    JsonDocument doc;
    doc["schema_version"] = "4.0";
    doc["deployment_id"] = deployment;
    doc["device_uid"] = publisher_uid;
    doc["publisher_boot"] = publisher.boot;
    doc["target_uid"] = target_uid;
    doc["origin"] = origin;
    doc["id"] = result.id;
    doc["fingerprint"] = result.fingerprint;
    doc["status"] = result.state;
    doc["modbus_status"] = result.bus;
    doc["exception"] = result.exception;
    char json[256], topic[80];
    if (serializeJson(doc, json, sizeof(json)) >= sizeof(json) - 1) return;
    snprintf(topic, sizeof(topic), "modulinkr/v2/%s/%u/cmd/response", deployment, g_cfg.node_id);
    if(!nbsvc.publishMessage(topic,json))
        diag::log("WARNING","node.command","command.response_not_queued","id=%lu origin=%u",static_cast<unsigned long>(result.id),origin);
}
void replyWrite(const uint8_t* path,uint8_t n,const writecmd::Result& result) {
    if(n==1 && g_cfg.super_node) { publishWriteResult(g_cfg.node_id,deviceid::own(),result); return; }
    uint8_t payload[1+16+writecmd::kResultBytes]; payload[0]=n;
    for(uint8_t i=0;i<n;++i) payload[1+i]=path[n-1-i];
    writecmd::encodeResult(payload+1+n,result);
    nextSeq(); lora.sendRoute(path[n-2],path[0],g_lora_seq,protocol::kFrameModbusWriteResult,payload,1+n+writecmd::kResultBytes);
}
void queueWrite(const uint8_t* body,uint8_t len,const uint8_t* path,uint8_t n) {
    writecmd::Query query;
    if(writecmd::decodeQuery(body,len,query)) {
        writecmd::Result saved;
        if(nodeclock::synced() && writecmd::lookup(query,nodeclock::epochNow(),saved))
            replyWrite(path,n,saved);
        return;
    }
    writecmd::Request request; if(!writecmd::decode(body,len,request)) return;
    writecmd::Result result; result.id=request.id; result.fingerprint=writecmd::hash(body,len);
    if(g_raw.active || (g_write.active && (g_write.length!=len || memcmp(g_write.body,body,len)!=0))) {
        result.state=writecmd::BUSY; replyWrite(path,n,result); return;
    }
    g_write.active=true; g_write.length=len; memcpy(g_write.body,body,len);
    g_write.path_count=n; memcpy(g_write.path,path,n);
    result.state=writecmd::ACCEPTED; replyWrite(path,n,result);
}
void handleWriteFrame(const LoraP2P::RxFrame& f) {
    if(f.hop_dst!=g_cfg.node_id || f.payload_length<2) return;
    const uint8_t n=f.payload[0]; const uint8_t* path=f.payload+1;
    if(n>16 || f.payload_length<=1+n || !writecmd::pathValid(path,n) ||
       path[0]!=f.origin_id || path[n-1]!=f.dest_id) return;
    int pos=-1; for(uint8_t i=0;i<n;++i) if(path[i]==g_cfg.node_id) pos=i;
    if(pos<=0 || path[pos-1]!=f.hop_src) return;
    if(pos<n-1) {
        if(g_cfg.relay_enabled && f.ttl) lora.forwardFrame(f,path[pos+1]);
        return;
    }
    const uint8_t* body=path+n; const uint8_t len=f.payload_length-1-n;
    if(f.frame_type==protocol::kFrameModbusWrite) queueWrite(body,len,path,n);
    else if(g_cfg.super_node && f.origin_id!=protocol::kAddrGateway) {
        writecmd::Result result;
        if(writecmd::decodeResult(body,len,result)) publishWriteResult(f.origin_id,f.identity,result);
    }
}
void incomingCellularWrites() {
    if(!g_cfg.super_node) return;
    char json[768];
    if(!nbsvc.receiveCommand(json,sizeof(json))) return;
    JsonDocument doc;
    if(deserializeJson(doc,json)) {
        diag::log("WARNING","node.command","command.rejected","reason=invalid_json");
        return;
    }
    if(strcmp(doc["schema_version"]|"","4.0")!=0) {
        diag::log("WARNING","node.command","command.rejected","reason=schema_version");
        return;
    }
    if(incomingCellularFirmware(doc)) return;
    if(incomingCellularConfig(doc)) return;
    if(incomingCellularRaw(doc)) return;
    const char* hex=doc["body"]|""; const size_t size=strlen(hex);
    if(size%2 || size>2*writecmd::kMaxBody) return;
    uint8_t body[writecmd::kMaxBody];
    auto digit=[](char c)->int { if(c>='0'&&c<='9') return c-'0'; if(c>='a'&&c<='f') return c-'a'+10; return -1; };
    for(size_t i=0;i<size/2;++i) { int a=digit(hex[2*i]),b=digit(hex[2*i+1]); if(a<0||b<0) return; body[i]=uint8_t(a*16+b); }
    writecmd::Request request;
    writecmd::Query query;
    const bool status_only=writecmd::decodeQuery(body,size/2,query);
    if(!status_only && !writecmd::decode(body,size/2,request)) return;
    const uint32_t expires=status_only ? query.expires : request.expires;
    uint8_t destination[6],deployment_uid[6]; const auto own=deviceid::own();
    if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id) ||
        !deviceid::parse(doc["destination_uid"] | "",6,destination) || memcmp(destination,own.uid,6)) return;
    char deployment[13]; deviceid::text(deployment_uid,6,deployment);
    if (strcmp(doc["deployment_id"] | "",deployment)) return;
    JsonArrayConst route=doc["path"].as<JsonArrayConst>();
    uint8_t path[16],n=route.size(); if(!n||route.size()>16) return;
    for(uint8_t i=0;i<n;++i) { if(!route[i].is<unsigned>()||route[i].as<unsigned>()>254) return; path[i]=route[i].as<uint8_t>(); }
    if(!writecmd::pathValid(path,n)||path[0]!=g_cfg.node_id) return;
    uint8_t target[6]; deviceid::Stamp expected=own;
    if (path[n-1]!=g_cfg.node_id && !deviceid::peer(path[n-1],expected)) return;
    if (!deviceid::parse(doc["target_uid"] | "",6,target) || memcmp(target,expected.uid,6)) return;
    if(n==1) queueWrite(body,size/2,path,n);
    else if(g_cfg.relay_enabled && g_lora_ready && nodeclock::synced() && nodeclock::epochNow()<=expires) {
        uint8_t payload[1+16+writecmd::kMaxBody]; payload[0]=n;
        memcpy(payload+1,path,n); memcpy(payload+1+n,body,size/2);
        nextSeq(); lora.sendRoute(path[1],path[n-1],g_lora_seq,protocol::kFrameModbusWrite,payload,1+n+size/2);
    }
}
void writeTick() {
    incomingCellularWrites();
    if(!g_write.active) return;
    if (g_sample_after_write || sampler.cycleActive() || !modbus.readyForTransaction(millis())) return;
    writecmd::Request request; writecmd::decode(g_write.body,g_write.length,request);
    const bool expired=!nodeclock::synced()||nodeclock::epochNow()>request.expires;
    if(!expired && g_lora_ready && (!lora.modbusWindow(millis())||pending.count())) return;
    const bool busy=g_maintenance_restart_ms||firmwareDownloadActive()||fwnet::transferActive()||fwnet::firmwareOnly()||cfgota::active()||
        g_trial_active||g_fw_trial_active||configReadSending()||configstore::pendingAt();
    const auto result=writecmd::execute(g_write.body,g_write.length,g_cfg,modbus,
        nodeclock::synced() ? nodeclock::epochNow() : 0,busy,g_sample_after_write);
    replyWrite(g_write.path,g_write.path_count,result);
    if (g_sample_after_write) g_write_reply_ms = millis();
    g_write.active=false;
    diag::log("INFO","node.command","command.result","id=%lu state=%u modbus_status=%u exception=%u",
        static_cast<unsigned long>(result.id),result.state,result.bus,result.exception);
}

void sendMaintenanceResult(uint32_t id, uint8_t action, uint8_t state) {
    uint8_t payload[32] = {};
    std::memcpy(payload, &id, 4);
    payload[4] = action;
    payload[5] = state;
    std::memcpy(payload + 6, &g_health.counters_since, 4);
    payload[10] = g_health.last_fault;
    payload[11] = g_health.reset_reason;
    const uint32_t counters[] = {g_health.boots, g_health.probes, g_health.reinits,
                                 g_health.resets, g_health.reboots};
    std::memcpy(payload + 12, counters, sizeof(counters));
    nextSeq();
    lora.sendRoute(mesh.parentId(), protocol::kAddrGateway, g_lora_seq,
                   protocol::kFrameNodeMaintenanceResult, payload, sizeof(payload));
}

void handleNodeMaintenance(const LoraP2P::RxFrame& f) {
    if (f.origin_id != protocol::kAddrGateway || f.payload_length != 9) return;
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "maintenance"); return; }
    uint32_t id, expires;
    std::memcpy(&id, f.payload, 4);
    const uint8_t action = f.payload[4];
    std::memcpy(&expires, f.payload + 5, 4);
    if (!id || (action != 1 && action != 2)) return;
    if (id == g_health.maintenance_id && action == g_health.maintenance_action) {
        sendMaintenanceResult(id, action, g_health.maintenance_pending ? 0 : 1);
        return;
    }
    if (id <= g_health.maintenance_id || !nodeclock::synced() ||
        nodeclock::epochNow() > expires) {
        sendMaintenanceResult(id, action, 4);
        return;
    }
    if (g_maintenance_restart_ms || firmwareDownloadActive() || cfgota::active() ||
        g_trial_active || g_fw_trial_active || configReadSending() || configstore::pendingAt()) {
        sendMaintenanceResult(id, action, 2);
        return;
    }
    if (action == 1 && pending.count()) {
        sendMaintenanceResult(id, action, 5);
        return;
    }
    health::Record updated = g_health;
    updated.maintenance_id = id;
    updated.maintenance_action = action;
    updated.maintenance_pending = action == 1;
    if (action == 2) {
        updated.boots = updated.probes = updated.reinits = updated.resets = updated.reboots = 0;
        updated.counters_since = nodeclock::epochNow();
        updated.radio_observations.boots = 0;
        updated.radio_observations.boots_since = updated.counters_since;
    }
    if (!health::save(updated)) {
        sendMaintenanceResult(id, action, 3);
        return;
    }
    g_health = updated;
    sendMaintenanceResult(id, action, action == 1 ? 0 : 1);
    if (action == 1) g_maintenance_restart_ms = millis() + 3000;
    else g_health_tx_left = kHealthRepeats;
}

// El destinatario comunica su disponibilidad para el propósito solicitado.
// El relé reenvía los sondeos válidos sin emitir un veredicto propio.
void handleNodePing(const LoraP2P::RxFrame& f) {
    if (f.payload_length != 3) {
        diag::log("WARNING", "node.ping", "ping.request_dropped", "reason=invalid_length bytes=%u", f.payload_length);
        return;
    }
    const uint8_t purpose = f.payload[2];
    if (purpose != protocol::kProbeConfigWrite && purpose != protocol::kProbeConfigRead &&
        purpose != protocol::kProbeFirmware) {
        diag::log("WARNING", "node.ping", "ping.request_dropped", "reason=unknown_purpose purpose=%u", purpose);
        return;
    }
    if (f.dest_id != g_cfg.node_id) {
        relayDownlink(f, "node-ping");
        return;
    }

    uint16_t request_id;
    std::memcpy(&request_id, f.payload, sizeof(request_id));
    uint8_t verdict = protocol::kProbeReady;
    uint8_t reason = protocol::kBusyNone;

    if (firmwareDownloadActive()) {
        verdict = protocol::kProbeBusy;
        reason = protocol::kBusyFirmware;
    } else if (g_trial_active || g_fw_trial_active) {
        // Con algo a prueba, lo que toca es esperar el veredicto: aceptar un
        // cambio ahora enturbiaría cuál de los dos se está juzgando.
        verdict = protocol::kProbeBusy;
        reason = protocol::kBusyTrial;
    } else if (purpose == protocol::kProbeConfigWrite && cfgota::active()) {
        verdict = protocol::kProbeBusy;
        reason = protocol::kBusyConfigPending;
    } else if (purpose == protocol::kProbeFirmware && !nodeclock::synced()) {
        // Sin hora no se instala nada: la ventana de prueba de la imagen
        // nueva se mide con el reloj.
        verdict = protocol::kProbeBusy;
        reason = protocol::kBusyNoClock;
    }

    nextSeq();
    lora.sendNodePong(g_lora_seq, mesh.parentId(), request_id, verdict, reason);
    diag::log("INFO", "node.ping", "ping.response", "purpose=%u request_id=%u result=%s reason=%u\n", purpose, request_id, verdict == protocol::kProbeReady ? "ready" : "busy", reason);
}

// FW_INSTALL: orden de instalar. Separada del transporte a propósito, porque
// subir es inocuo y se puede hacer de noche sin vigilancia, mientras que
// instalar reinicia el nodo y se decide cuando alguien mira.
void handleFwInstall(const LoraP2P::RxFrame& f) {
    if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "fw-install"); return; }
    if (f.payload_length != 36) return;   // xfer(4) + sha256(32)

    uint32_t xfer;
    std::memcpy(&xfer, &f.payload[0], sizeof(xfer));
    if (const char* failure = outbox.preservePending(g_cfg.node_id, pending)) {
        diag::log("ERROR", "node.firmware", "firmware.install_deferred", "reason=%s", failure);
        fwota::record(xfer, &f.payload[4], fwota::Phase::INSTALL, fwota::Cause::STORAGE);
        nextSeq();
        lora.sendFwResult(g_lora_seq, mesh.parentId(), xfer,
                          static_cast<uint8_t>(fwota::Result::SET_FAILED), failure);
        return;
    }
    const fwota::Result r = fwota::install(xfer, &f.payload[4], []() {
        g_lora_ready = false;
        const bool ready = lora.prepareForRestart();
        diag::log(ready ? "INFO" : "ERROR", "node.radio", "radio.restart_prepared",
                  "reason=firmware_install result=%s", ready ? "ready" : "failed");
        return ready;
    });

    if (r != fwota::Result::INSTALLING) {
        if (!g_lora_ready) {
            g_lora_ready = lora.reinitRadio();
            diag::log(g_lora_ready ? "INFO" : "ERROR", "node.radio", "radio.install_cancelled",
                      "radio_available=%s image_preserved=true restarting=false", g_lora_ready ? "true" : "false");
        }
        diag::log("WARNING", "node.firmware", "firmware.install_rejected", "code=%u\n", static_cast<unsigned>(r));
        nextSeq();
        lora.sendFwResult(g_lora_seq, mesh.parentId(), xfer,
                          static_cast<uint8_t>(r), r == fwota::Result::RADIO_NOT_READY
                              ? "Radio sin respuesta; instalacion cancelada, imagen conservada" : nullptr);
        return;
    }

    // Se anota la instalación ANTES de reiniciar: si la imagen nueva no
    // arranca, el registro es lo único que quedará contándolo.
    setLed(statusled::violet);
    g_health.fw_installs++;
    health::save(g_health);
    // Y se suelta el mapa de la difusión, que a partir de este momento describe
    // una imagen ya consumida. Sin esto sobrevivía al reinicio: el nodo
    // arrancaba con la imagen nueva, reanudaba el mapa, intentaba adoptar la
    // imagen en la partición destino, que ahora es la otra y lleva el firmware
    // anterior, y anunciaba que el sha256 no cuadraba justo después de una
    // instalación correcta (medido el 1-ago-2026 al instalar la 0.0.50).
    fwbcast::reset();
    diag::log("INFO", "node.firmware", "firmware.installing", "installing=true restarting=true");
    Serial.flush();
    delay(300);
    ESP.restart();
}

// Ventana de prueba de la imagen recién instalada. Mismo criterio que la de la
// configuración, el registro en la malla, porque la pregunta es la misma: si
// el nodo sigue siendo alcanzable. La diferencia es quién revierte: aquí lo
// hace el gestor de arranque, que no necesita que el firmware coopere.
void fwTrialTick(uint32_t now) {
    if (!g_fw_trial_active && !g_fw_trial_probe_pending) return;
    static bool retry = false;
    static uint32_t last_attempt_ms = 0;
    if (retry && now - last_attempt_ms < 5000) return;
    retry = false;

    if (g_fw_trial_probe_pending) {
        bool available;
        const bool pending = fwota::pendingVerify(&available);
        if (!available) {
            last_attempt_ms = now;
            retry = true;
            return;
        }
        g_fw_trial_probe_pending = false;
        g_fw_trial_active = pending;
        if (!pending) return;
        diag::log("INFO", "node.firmware", "firmware.trial_started", "timeout_s=%lu success_condition=gateway_registration",
                  static_cast<unsigned long>(g_firmware_trial_ms / 1000));
    }

    const bool reachable=g_registered || fwnet::cellularContact();
    if (reachable) {
        if (!fwota::confirmRunning()) {
            const auto& r=fwota::report();
            fwota::record(r.xfer,r.sha,fwota::Phase::BOOT,fwota::Cause::CONFIRM_FAILED);
            if (now - g_fw_trial_start < g_firmware_trial_ms) {
                last_attempt_ms = now;
                retry = true;
                return;
            }
        } else {
            g_fw_trial_active = false;
            const auto& report=fwota::report();
            if (report.id && report.phase == fwota::Phase::BOOT)
                fwota::record(report.xfer,report.sha,fwota::Phase::BOOT,fwota::Cause::CONFIRMED);
            g_health.fw_confirms++;
            health::save(g_health);
            diag::log("INFO", "node.firmware", "firmware.image_confirmed", "network_reachable_s=%lu\n", static_cast<unsigned long>((now - g_fw_trial_start) / 1000));
            return;
        }
    }

    if (now - g_fw_trial_start < g_firmware_trial_ms) return;
    if (const char* failure = prepareConfigSamples(g_cfg.node_id)) {
        diag::log("WARNING", "node.firmware", "firmware.rollback_deferred", "reason=%s", failure);
        last_attempt_ms = now;
        retry = true;
        return;
    }
    diag::log("WARNING", "node.firmware", "firmware.rollback_requested", "reason=%s timeout_s=%lu",
              reachable ? "confirmation_failed" : "network_unreachable", static_cast<unsigned long>(g_firmware_trial_ms / 1000));
    Serial.flush();
    delay(200);
    const auto& report=fwota::report();
    if (report.id && report.phase == fwota::Phase::BOOT)
        fwota::record(report.xfer,report.sha,fwota::Phase::BOOT,
                      reachable ? fwota::Cause::CONFIRM_FAILED : fwota::Cause::TRIAL_TIMEOUT);
    // La reversión solo se contabiliza tras verificar la partición en el siguiente arranque.
    if (!fwota::rollbackRunning()) {
        last_attempt_ms = now;
        retry = true;
    }
}

// El informe persistente se repite hasta recibir el acuse del gateway.
void fwResultTick(uint32_t now) {
    static uint32_t reported_id = 0, last_report_ms = 0;
    const auto& report = fwota::report();
    if (report.pending && g_lora_ready && g_registered && mesh.hasParent() &&
        (report.id != reported_id || now - last_report_ms >= 60000)) {
        uint8_t p[46];
        memcpy(p,&report.id,4); memcpy(p+4,&report.xfer,4);
        p[8]=static_cast<uint8_t>(report.phase); p[9]=static_cast<uint8_t>(report.cause);
        memcpy(p+10,&report.missing,2); memcpy(p+12,&report.total,2);
        memcpy(p+14,report.sha,32);
        nextSeq();
        lora.sendRoute(mesh.parentId(),protocol::kAddrGateway,g_lora_seq,
                       protocol::kFrameFwReport,p,sizeof(p));
        reported_id=report.id;
        last_report_ms=now;
    }

}

// La traza recibida se valida antes de aprender rutas o aceptar custodia.
void handleRouteTelemetry(const LoraP2P::RxFrame& f) {
    if (fwnet::firmwareOnly()) return;
    if (f.hop_dst!=g_cfg.node_id) return;
    routing::Telemetry t;
    if (!routing::decode(f.payload,f.payload_length,f.origin_id,f.hop_src,f.dest_id,t) ||
        t.count>=routing::kMaxPath || routing::index(t.trace,t.count,g_cfg.node_id)>=0 ||
        (t.planned && t.plan[t.count]!=g_cfg.node_id)) return;
    uint8_t trace[routing::kMaxPath]; memcpy(trace,t.trace,t.count); trace[t.count]=g_cfg.node_id;
    mesh.learnRoute(f.origin_id,f.hop_src,millis());
    if (f.dest_id==g_cfg.node_id) {
        LoraP2P::RxFrame base=f;
        memcpy(base.payload,t.base,t.base_len); base.payload_length=t.base_len;
        base.frame_type=protocol::kFrameTelemetry;
        acceptCustody(base,trace,t.count+1);
        return;
    }
    if (!g_cfg.relay_enabled || !f.ttl || t.count+1>=routing::kMaxPath) return;
    const uint8_t next=t.planned ? t.plan[t.count+1] : mesh.hasParent() ? mesh.parentId() : 0;
    if (!next || routing::index(trace,t.count+1,next)>=0) return;
    LoraP2P::RxFrame forwarded=f;
    forwarded.payload_length=routing::pack(forwarded.payload,t.base,t.base_len,trace,t.count+1,t.plan,t.planned);
    lora.forwardFrame(forwarded,next);
}

struct RouteRequestPending {
    bool used=false;
    uint32_t due=0;
    LoraP2P::RxFrame frame;
};
RouteRequestPending route_requests[4];

void routeRequestTick(uint32_t now) {
    for (auto& item:route_requests) {
        if (!item.used || static_cast<int32_t>(now-item.due)<0) continue;
        item.used=false;
        if (g_cfg.relay_enabled && (!firmwareDownloadActive() || fwnet::transferActive())) lora.forwardFrame(item.frame,0);
    }
}

void handleRouteRequest(const LoraP2P::RxFrame& f) {
    if (f.payload_length<3 || f.dest_id || f.hop_dst || f.origin_id==g_cfg.node_id) return;
    const uint8_t n=f.payload[1]; const uint8_t* p=f.payload+2;
    if (f.payload_length!=2+n || !routing::valid(p,n) || n>=routing::kMaxPath ||
        p[0]!=f.origin_id || p[n-1]!=f.hop_src || routing::index(p,n,g_cfg.node_id)>=0) return;
    struct Seen { uint8_t origin=0; uint16_t seq=0; uint32_t at=0; };
    static Seen seen[16]; static uint8_t slot=0;
    for (const auto& e:seen)
        if (e.origin==f.origin_id && e.seq==f.seq && millis()-e.at<180000UL) return;
    seen[slot].origin=f.origin_id; seen[slot].seq=f.seq; seen[slot].at=millis(); slot=(slot+1)%16;
    if (g_cfg.super_node && g_cfg.nb_relay_enabled && nbsvc.ready() && !g_offer_pending &&
        outbox.storageHealthy() && outbox.custodySpace(g_cfg.node_id, g_cfg.relay_queue_max)) {
        memcpy(g_offer_path,p,n); g_offer_path[n]=g_cfg.node_id; g_offer_path_len=n+1;
        g_offer_request_seq=f.seq; g_offer_dest=f.origin_id;
        g_offer_pending=true; g_offer_due_ms=millis()+random(0,301);
    }
    if (g_cfg.relay_enabled && f.ttl && n+1<routing::kMaxPath) {
        LoraP2P::RxFrame forwarded=f;
        forwarded.payload[1]=n+1; forwarded.payload[2+n]=g_cfg.node_id;
        forwarded.payload_length=3+n;
        for (auto& item:route_requests) if (!item.used) {
            item.frame=forwarded; item.due=millis()+random(100,501); item.used=true;
            break;
        }
    }
}

void handleRouteOffer(const LoraP2P::RxFrame& f) {
    if (f.hop_dst!=g_cfg.node_id || f.payload_length<11) return;
    const uint8_t n=f.payload[8]; const uint8_t* p=f.payload+9;
    if (f.payload_length!=9+n || !routing::valid(p,n) || n<2 ||
        p[0]!=f.dest_id || p[n-1]!=f.origin_id) return;
    const int pos=routing::index(p,n,g_cfg.node_id);
    if (pos<0 || pos>=n-1 || p[pos+1]!=f.hop_src) return;
    if (pos>0) { if (g_cfg.relay_enabled && f.ttl) lora.forwardFrame(f,p[pos-1]); return; }
    uint16_t request=0; memcpy(&request,f.payload+6,2);
    if (g_sn_state!=SnState::WAIT_OFFERS || request!=g_sn_request_seq || !f.payload[1]) return;
    uint32_t epoch=0; memcpy(&epoch,f.payload+2,4);
    if (epoch && !nodeclock::synced()) nodeclock::sync(epoch);
    const uint8_t quality=f.payload[0]==255 ? 0 : f.payload[0];
    const uint8_t best=g_sn_best_quality==255 ? 0 : g_sn_best_quality;
    if (!g_sn_have_offer || n<g_sn_path_len || (n==g_sn_path_len &&
        (quality>best || (quality==best && f.rssi>g_sn_best_rssi)))) {
        g_sn_have_offer=true; g_sn_target=f.origin_id; g_sn_best_quality=f.payload[0];
        g_sn_best_rssi=f.rssi; g_sn_path_len=n; memcpy(g_sn_path,p,n);
    }
}

// Reparte las tramas LoRa entrantes por tipo.
void processLoraRx() {
    RegisterInvitation invitation;
    LoraP2P::RxFrame f;
    while (lora.readFrame(f)) {
        // Toda trama válida es prueba de vida de quien la emitió en el último
        // salto. Se anota antes de repartirla, para que valga igual el beacon
        // que un fragmento de firmware: un vecino del que están llegando
        // tramas no puede darse por perdido por no oír su beacon.
        mesh.notePeerAlive(f.hop_src, millis());

        switch (f.frame_type) {
            case protocol::kFrameFwNetworkControl:
            case protocol::kFrameFwNetworkResult: handleFirmwareNetworkFrame(f); break;
            case protocol::kFrameFwNetworkData:
                if (f.payload_length>6 && (f.dest_id==g_cfg.node_id || !f.dest_id))
                    fwnet::receive(f.identity.uid,fwnet::u32(f.payload),fwnet::u16(f.payload+4),f.payload+6,f.payload_length-6);
                break;
            case protocol::kFrameCatalogRoute:
            case protocol::kFrameCatalogRouteAck: handleCatalogRoute(f); break;
            case protocol::kFrameTelemetryRoute: handleRouteTelemetry(f); break;
            case protocol::kFrameSnRouteRequest: handleRouteRequest(f); break;
            case protocol::kFrameSnRouteOffer: handleRouteOffer(f); break;
            case protocol::kFrameAck:
                handleAck(f);
                break;
            case protocol::kFrameTelemetry:
            case protocol::kFrameHeartbeat:
            case protocol::kFrameNodeRegister:  // uplink ajeno: relay normal
                handleUplinkRelay(f);
                break;
            case protocol::kFrameWelcome:
                handleWelcome(f);
                break;
            case protocol::kFrameBeacon: {
                const uint32_t now = millis();
                const bool announcement = f.payload_length == 7 && f.origin_id == protocol::kAddrGateway &&
                    f.dest_id == protocol::kAddrBroadcast;
                const bool from_relay = announcement && f.hop_src != protocol::kAddrGateway &&
                    f.hop_dst == protocol::kAddrBroadcast;
                const bool from_root = announcement && f.hop_src == protocol::kAddrGateway &&
                    (f.hop_dst == protocol::kAddrBroadcast || f.hop_dst == g_cfg.node_id) &&
                    !f.payload[0] && !f.payload[1] && f.tx_boot && f.tx_boot == f.identity.boot &&
                    !memcmp(f.tx_uid, f.identity.uid, sizeof(f.tx_uid));
                const bool fresh = (from_relay || from_root) && lora.securityEnabled() &&
                    now - f.received_ms < 1000 &&
                    lora.registerParentProgress.verified(f.hop_src, f.tx_uid, f.tx_boot, f.identity.uid, f.identity.boot);
                // Una copia del último anuncio no acredita que el padre acaba de volver.
                if (fresh && lora.registerParentProgress.stale(f.hop_src, f.seq, now,
                        min(kRegBackoffMaxMs, g_cfg.beacon_timeout_ms))) break;
                handleBeacon(f);
                updateRegisterParent(now, fresh ? f.hop_src : 0, f.seq);
                if (from_relay && mesh.hasParent() && f.hop_src == mesh.parentId())
                    invitation = {f.hop_src, f.seq, f.identity.boot, f.received_ms};
                break;
            }
            case protocol::kFrameSnRequest:
                handleSnRequest(f);
                break;
            case protocol::kFrameSnOffer:
                handleSnOffer(f);
                break;
            case protocol::kFrameConfigPush:
                handleConfigPush(f);
                break;
            case protocol::kFrameConfigCommit:
                handleConfigCommit(f);
                break;
            case protocol::kFrameConfigGet:
                handleConfigGet(f);
                break;
            case protocol::kFrameFwReportAck:
                if (f.dest_id != g_cfg.node_id) { relayDownlink(f, "fw-report-ack"); break; }
                if (f.origin_id == protocol::kAddrGateway && f.payload_length == 8) {
                    uint32_t id, xfer;
                    memcpy(&id,f.payload,4); memcpy(&xfer,f.payload+4,4);
                    fwota::acknowledge(id,xfer);
                }
                break;
            case protocol::kFrameFwInstall:
                handleFwInstall(f);
                break;
            case protocol::kFrameQuiet:
                handleQuiet(f);
                break;
            case protocol::kFrameFwBcastOffer:
                handleFwBcastOffer(f);
                break;
            case protocol::kFrameFwBcastData:
                handleFwBcastData(f);
                break;
            case protocol::kFrameFwBcastPoll:
                handleFwBcastPoll(f);
                break;
            case protocol::kFrameConfigRoute:
            case protocol::kFrameConfigRouteResult:
                handleConfigRoute(f);
                break;
            case protocol::kFrameModbusWrite:
            case protocol::kFrameModbusWriteResult:
                handleWriteFrame(f);
                break;
            case protocol::kFrameModbusRaw:
            case protocol::kFrameModbusRawResult:
                handleRawFrame(f);
                break;
            case protocol::kFrameModbusRawQuery:
                handleRawQuery(f);
                break;
            case protocol::kFrameNodeMaintenance:
                handleNodeMaintenance(f);
                break;
            case protocol::kFrameNodePing:
                handleNodePing(f);
                break;
            case protocol::kFrameConfigAck:
            case protocol::kFrameConfigResult:
            case protocol::kFrameConfigData:
            case protocol::kFrameFwStatus:
            case protocol::kFrameFwReport:
            case protocol::kFrameFwResult:
            case protocol::kFrameFwBcastMap:
            case protocol::kFrameNodeHealth:
            case protocol::kFrameAlarm:
            case protocol::kFrameNodeMaintenanceResult:
            case protocol::kFrameNodePong:
                // Subida de otro nodo con este como salto: relay normal.
                handleUplinkRelay(f);
                break;
            default:
                break;
        }
    }
    useRegisterInvitation(invitation);
}

// La trama agotó sus oportunidades por la ruta actual: a la outbox
// (si no estaba ya, caso del drenaje) para salir por otra vía.
void retainInOutbox(PendingQueue::Entry& e, const char* reason) {
    using Admission = Outbox::Admission;
    const auto result = e.from_outbox ? Admission::Duplicate : outbox.accept(g_cfg.node_id, e);
    if (result != Admission::Stored && result != Admission::Duplicate) {
        e.retention_pending = true;
        pending.deferRetry(e, millis());
        e.timeout_ms = kBackoffCapMs;
        const char* blocked = result == Admission::Full ? "outbox_full" :
                              result == Admission::Conflict ? "sample_conflict" : "save_failed";
        diag::log("WARNING", "node.outbox", "outbox.retention_deferred", "seq=%u reason=%s", e.seq, blocked);
        return;
    }
    if (result == Admission::Stored) ++g_lora_retained;
    if (e.from_outbox) g_outbox_inflight = false;
    diag::log("INFO", "node.outbox", "outbox.retained", "seq=%u reason=%s size=%u duplicate=%u retained=%lu\n", e.seq, reason, static_cast<unsigned>(outbox.count()), unsigned(result == Admission::Duplicate), static_cast<unsigned long>(g_lora_retained));
    pending.drop(e);
}

// Timeout de espera del ACK para el proximo intento, segun cuantos
// reintentos se llevan (mac.md §4.4). retries=0 -> g_cfg.ack_timeout_ms (lo aplica
// firstExpired por defecto); retries>=1 -> base duplicada por reintento con
// techo kBackoffCapMs, mas jitter aleatorio 0..kBackoffJitterMs.
uint32_t backoffTimeoutMs(uint8_t retries) {
    uint32_t t = g_cfg.ack_timeout_ms;
    for (uint8_t i = 0; i < retries && t < kBackoffCapMs; ++i) t <<= 1;
    if (t > kBackoffCapMs) t = kBackoffCapMs;
    return t + (esp_random() % (kBackoffJitterMs + 1));
}

// La confirmación del módulo inicia la espera del ACK de la aplicación.
bool telemetryTxResult(uint16_t seq, uint8_t dest, uint32_t boot, uint32_t ts, const uint8_t* uid, const uint8_t* responder_uid, uint32_t at_ms, bool sent) {
    auto* e = pending.txResult(seq, dest, boot, ts, uid, responder_uid, at_ms, sent);
    if (!e) return false;
    if (sent && dest == protocol::kAddrGateway) {
        const uint32_t current = e->timeout_ms ? e->timeout_ms : g_cfg.ack_timeout_ms;
        e->timeout_ms = max(current, lora.currentAckWindowMs());
    }
    diag::log(sent ? "DEBUG" : "WARNING", "node.lora", "lora.tx_complete",
              "seq=%u destination=%u result=%s ack_wait_ms=%lu",
              seq, dest, sent ? "sent" : "failed",
              static_cast<unsigned long>(sent ? (e->timeout_ms ? e->timeout_ms : g_cfg.ack_timeout_ms) : 0));
    return true;
}

// Vencimiento de timeouts: retransmite o retiene (frame-format.md §5.3).
void processAckTimeouts() {
    if (fwnet::firmwareOnly()) return;
    const uint32_t now = millis();
    PendingQueue::Entry* e = pending.firstExpired(now, g_cfg.ack_timeout_ms);
    if (e == nullptr) return;
    if (e->retention_pending && !mesh.hasParent()) {
        retainInOutbox(*e, "retention_retry");
        return;
    }
    if (e->retention_pending) {
        e->retention_pending = false;
        e->retries = 0;
    }
    lora.setSampleIdentity(e->identity);

    // Entrega en custodia a un supernodo (dest != gateway).
    if (e->dest != protocol::kAddrGateway) {
        if (e->retries < g_cfg.max_retries) {
            const auto st = lora.sendTelemetryCustody(e->seq, e->ts, e->values, e->st,
                                      e->n_values, e->dest, g_sn_path, g_sn_path_len);
            if (st != LoraP2P::Status::OK) {
                pending.deferRetry(*e, now);
                diag::log("WARNING", "node.lora", "lora.retry_deferred",
                          "seq=%u reason=%s", e->seq, LoraP2P::statusToString(st));
                return;
            }
            pending.markRetry(*e, now);
            e->timeout_ms = max(backoffTimeoutMs(e->retries),
                g_cfg.ack_timeout_ms * uint32_t(g_sn_path_len>1 ? g_sn_path_len-1 : 1));
            g_lora_retx++;
            diag::log("INFO", "node.supernode", "supernode.custody_retry", "seq=%u attempt=%u/%u supernode=%u wait_ms=%lu\n", e->seq, e->retries, g_cfg.max_retries, e->dest, static_cast<unsigned long>(e->timeout_ms));
        } else {
            // El supernodo no responde: la muestra sigue en la outbox y
            // la búsqueda vuelve a empezar con backoff.
            diag::log("WARNING", "node.supernode", "supernode.supernode_unresponsive", "id=%u search_restarted=true\n", e->dest);
            g_outbox_inflight = false;
            g_led_custody.lost();
            g_sn_state        = SnState::IDLE;
            g_sn_next_req_ms  = now + g_sn_backoff_ms;
            g_sn_backoff_ms   = min(g_sn_backoff_ms * 2, kSnBackoffMaxMs);
            pending.drop(*e);
        }
        return;
    }

    // Ruta normal hacia el gateway.
    if (!mesh.hasParent()) {
        retainInOutbox(*e, "no_parent");
        return;
    }

    if (e->retries < g_cfg.max_retries) {
        // El reintento sale hacia el padre actual, que puede haber
        // cambiado desde el envío original. Mismo seq y MISMO ts.
        const auto st = lora.sendTelemetry(e->seq, e->ts, e->values, e->st,
                                           e->n_values, mesh.parentId());
        if (st != LoraP2P::Status::OK) {
            pending.deferRetry(*e, now);
            diag::log("WARNING", "node.lora", "lora.retry_deferred",
                      "seq=%u reason=%s", e->seq, LoraP2P::statusToString(st));
            return;
        }
        pending.markRetry(*e, now);
        e->timeout_ms = backoffTimeoutMs(e->retries);  // backoff mac.md §4.4
        g_lora_retx++;
        diag::log("INFO", "node.lora", "lora.retry", "seq=%u attempt=%u/%u via=%u wait_ms=%lu result=%s\n", e->seq, e->retries, g_cfg.max_retries, mesh.parentId(), static_cast<unsigned long>(e->timeout_ms), LoraP2P::statusToString(st));
    } else {
        // Cuenta contra el padre (spec §2.2) y la muestra se retiene.
        g_led_lora.lost();
        mesh.onDeliveryFail();
        retainInOutbox(*e, mesh.hasParent() ? "retries_exhausted"
                                            : "retries_exhausted_parent_invalidated");
    }
}

// ----- Ticks de fase 3 (se ejecutan a 1 Hz desde el loop) -----

// Cliente de fallback: nodo sin NB-IoT buscando supernodo (spec seccion 8).
void snClientTick(uint32_t now) {
    if (g_cfg.super_node) return;  // el supernodo no busca supernodos

    // Y tampoco se busca supernodo con una imagen bajando. La búsqueda es una
    // ráfaga de transmisiones propias, y cada una ensordece al nodo el tiempo
    // que dura, justo mientras le están llegando fragmentos: el 1-ago-2026
    // fueron trece en diez minutos, y las ventanas que las contienen recibieron
    // un tercio menos que las limpias.
    //
    // No se pierde nada por esperar. El supernodo sirve para entregar muestras
    // cuando no hay gateway, y las muestras aguantan en la outbox; la imagen,
    // en cambio, viene del gateway y se está recibiendo ahora. Al terminar la
    // transferencia la búsqueda arranca sola si sigue haciendo falta.
    if (firmwareDownloadActive() && !fwnet::transferActive()) return;

    // v2.3: un nodo huérfano busca supernodo tanto para ENTREGAR muestras
    // (outbox) como para OBTENER LA HORA cuando no hay gateway (tras
    // gateway_wait_ms sin sincronizar). Con la política estricta, no
    // muestrea hasta tener hora, así que la búsqueda por hora precede a la
    // de entrega.
    const uint64_t uptime_ms = static_cast<uint64_t>(esp_timer_get_time()) / 1000;
    const bool need_time = !nodeclock::synced() && uptime_ms >= g_cfg.gateway_wait_ms;

    switch (g_sn_state) {
        case SnState::IDLE:
            if (g_sn_next_req_ms && static_cast<int32_t>(now - *g_sn_next_req_ms) < 0) break;
            g_sn_next_req_ms.reset();
            if (!mesh.hasParent() && !g_outbox_inflight && (outbox.count() > 0 || need_time || fwnet::transferActive())) {
                nextSeq();
                const uint8_t queued = static_cast<uint8_t>(
                    outbox.count() > 255 ? 255 : outbox.count());
                const uint8_t request[]={queued,1,g_cfg.node_id};
                const auto status = lora.sendRoute(0, 0, g_lora_seq, protocol::kFrameSnRouteRequest,
                                                   request, sizeof(request), min(g_cfg.max_ttl, uint8_t(15)));
                if (status != LoraP2P::Status::OK) {
                    g_sn_next_req_ms = now + kSnBackoffMinMs;
                    diag::log("DEBUG", "node.supernode", "supernode.request_deferred",
                              "result=%s retry_ms=%lu", LoraP2P::statusToString(status),
                              static_cast<unsigned long>(kSnBackoffMinMs));
                    break;
                }
                g_sn_request_seq=g_lora_seq;
                g_sn_have_offer  = false;
                g_sn_state       = SnState::WAIT_OFFERS;
                const uint64_t window_ms = uint64_t(g_cfg.sn_offer_wait_ms) + 6000UL * min(uint16_t(g_cfg.max_ttl + 1), uint16_t(15));
                g_sn_window_end_ms = uptime_ms + window_ms;
                diag::log("INFO", "node.supernode", "supernode.request_sent", "queued=%u%s window_ms=%llu\n",
                          queued, need_time ? " purpose=time_sync" : "", static_cast<unsigned long long>(window_ms));
            }
            break;

        case SnState::WAIT_OFFERS:
            if (uptime_ms >= g_sn_window_end_ms) {
                if (g_sn_have_offer && !need_time) {
                    // Hay supernodo y ya tenemos hora (o teníamos muestras):
                    // a entregar por custodia.
                    g_sn_state      = SnState::DELIVER;
                    fwnet::replyRoute(g_sn_path,g_sn_path_len);
                    g_sn_backoff_ms = kSnBackoffMinMs;
                    diag::log("INFO", "node.supernode", "supernode.supernode_selected", "id=%u quality=%u\n", g_sn_target, g_sn_best_quality);
                } else if (g_sn_have_offer) {
                    // Supernodo presente pero aún sin hora (epoch=0):
                    // re-preguntar pronto (backoff al mínimo) hasta que su
                    // NTP sincronice.
                    g_sn_state       = SnState::IDLE;
                    g_sn_backoff_ms  = kSnBackoffMinMs;
                    g_sn_next_req_ms = now + g_sn_backoff_ms;
                    diag::log("WARNING", "node.supernode", "supernode.supernode_clock_unavailable", "id=%u retry_ms=%lu\n", g_sn_target, static_cast<unsigned long>(g_sn_backoff_ms));
                } else {
                    if (g_led_search_failures < 3) ++g_led_search_failures;
                    // Sin ofertas: backoff creciente.
                    g_sn_state       = SnState::IDLE;
                    g_sn_next_req_ms = now + g_sn_backoff_ms;
                    diag::log("WARNING", "node.supernode", "supernode.no_offers", "retry_ms=%lu\n", static_cast<unsigned long>(g_sn_backoff_ms));
                    g_sn_backoff_ms = min(g_sn_backoff_ms * 2, kSnBackoffMaxMs);
                }
            }
            break;

        case SnState::DELIVER:
            if (fwnet::firmwareOnly()) return;
            // La asociación con el supernodo se mantiene mientras el nodo
            // siga huérfano (spec seccion 8.3): las muestras nuevas se
            // entregan directo, sin repetir el ritual request/offer. Se
            // rompe al recuperar padre o si el supernodo deja de responder.
            if (mesh.hasParent()) {
                g_sn_state = SnState::IDLE;
                diag::log("INFO", "node.supernode", "supernode.gateway_route_recovered", "custody_cancelled=true");
                break;
            }
            catalogSenderTick(now);
            if (outbox.count() > 0 && !g_outbox_inflight && pending.count() < PendingQueue::kCapacity) {
                Outbox::Entry* e = outbox.oldest(g_cfg.node_id);
                if (e == nullptr) break;
                const uint32_t ts = fixOutboxTs(*e);  // primera serialización
                lora.setSampleIdentity(e->identity);
                const auto st = lora.sendTelemetryCustody(e->seq, ts, e->values, e->st,
                                          e->n_values, g_sn_target, g_sn_path, g_sn_path_len);
                if (st != LoraP2P::Status::OK) break;
                pending.push(e->seq, e->values, e->st, e->n_values, now,
                             g_sn_target, e->capture_ms, ts, g_cfg.ack_timeout_ms * (g_sn_path_len-1), &e->identity, true);
                g_outbox_inflight = true;
                diag::log("INFO", "node.supernode", "supernode.custody_delivery", "seq=%u supernode=%u outbox=%u\n", e->seq, g_sn_target, static_cast<unsigned>(outbox.count()));
            }
            break;
    }
}

// Drenaje de la outbox por la ruta normal cuando hay padre (una muestra
// en vuelo a la vez, para no saturar el aire).
void outboxDrainTick(uint32_t now) {
    if (fwnet::firmwareOnly()) return;
    if (g_cfg.super_node) return;  // el supernodo vacía su outbox por MQTT
    if (!g_registered) return;     // sin WELCOME no hay telemetría LoRa (§13.1)
    if (!mesh.hasParent() || outbox.count() == 0 || g_outbox_inflight || pending.count() == PendingQueue::kCapacity) return;

    Outbox::Entry* e = outbox.oldest(g_cfg.node_id);
    if (e == nullptr) return;

    const uint32_t ts = fixOutboxTs(*e);
    lora.setSampleIdentity(e->identity);
    const auto st = lora.sendTelemetry(e->seq, ts, e->values, e->st, e->n_values,
                       mesh.parentId());
    if (st != LoraP2P::Status::OK) return;
    pending.push(e->seq, e->values, e->st, e->n_values, now,
                 protocol::kAddrGateway, e->capture_ms, ts, 0, &e->identity, true);
    g_outbox_inflight = true;
    diag::log("INFO", "node.outbox", "outbox.draining", "seq=%u parent=%u size=%u\n", e->seq, mesh.parentId(), static_cast<unsigned>(outbox.count()));
}

// Emisión diferida del SN_OFFER (jitter anticolisión vencido).
void offerTick(uint32_t now) {
    if (!g_offer_pending || static_cast<int32_t>(now - g_offer_due_ms) < 0) return;
    g_offer_pending = false;
    if (!g_cfg.nb_relay_enabled || !nbsvc.ready() || !outbox.storageHealthy()) return;

    const size_t space = outbox.custodySpace(g_cfg.node_id, g_cfg.relay_queue_max);
    if (!space) return;
    nextSeq();
    // v2.3: la oferta lleva el epoch NTP del supernodo (0 si aún no lo tiene)
    // para que un nodo huérfano sincronice su reloj sin gateway.
    const uint32_t epoch = nodeclock::epochNow();
    if (g_offer_path_len) {
        uint8_t offer[9+routing::kMaxPath];
        offer[0]=nbsvc.csqRaw(); offer[1]=static_cast<uint8_t>(space);
        memcpy(offer+2,&epoch,4); memcpy(offer+6,&g_offer_request_seq,2);
        offer[8]=g_offer_path_len; memcpy(offer+9,g_offer_path,g_offer_path_len);
        lora.sendRoute(g_offer_path[g_offer_path_len-2],g_offer_dest,g_lora_seq,
                      protocol::kFrameSnRouteOffer,offer,9+g_offer_path_len,g_offer_path_len);
        return;
    }
    lora.sendSnOffer(g_offer_dest, g_lora_seq, nbsvc.csqRaw(),
                     static_cast<uint8_t>(space > 255 ? 255 : space), epoch);
    diag::log("DEBUG", "node.supernode", "supernode.offer_sent", "destination=%u csq=%u space=%u epoch=%lu\n", g_offer_dest, nbsvc.csqRaw(), static_cast<unsigned>(space > 255 ? 255 : space), static_cast<unsigned long>(epoch));
}

// Obtención ACTIVA de hora por NTP (v3.0, frame-format.md §13.4): desde
// que el módem está listo, si el reloj sigue sin sincronizar se pide un
// intento de NTP. El cooldown interno del servicio (kNtpCooldownMs) marca
// el ritmo de los reintentos. Sustituye al NTP perezoso que solo se pedía
// a punto de publicar un batch: sin él, un supernodo arrancado con el
// gateway caído jamás conseguía hora (y con el gate de muestreo de v3.0,
// jamás tendría nada que publicar: interbloqueo).
void ntpTick() {
    if (!g_cfg.super_node || nodeclock::synced() || !nbsvc.ready()) return;
    nbsvc.requestNtpSync();
}

// Una imagen guardada permite reanudar, pero no implica tráfico activo.
// Tras treinta segundos sin actividad se recuperan las tareas aplazadas.
bool firmwareDownloadActive() {
    return fwbcast::receiving(millis());
}

// HEARTBEAT periódico con el contador de aire (v3.1). Solo con registro y
// padre: sin ruta no llega y el contador sigue sumando; el primer delta
// tras recuperar ruta totaliza el periodo oscuro (reintentos incluidos).
void heartbeatTick(uint32_t now) {
    static uint32_t last_hb_ms = 0, last_attempt_ms = 0;
    static uint8_t last_flags = 0xFF;
    static bool sent = false;
    if (!g_lora_ready || !g_registered || !mesh.hasParent()) return;
    const uint8_t flags = g_cfg.super_node ? nbsvc.statusFlags() : 0;
    // El diagnóstico sigue disponible durante OTA. Los cambios del módem
    // adelantan el reporte, con un límite de un intento cada cinco segundos.
    const bool changed = g_cfg.super_node && flags != last_flags;
    if (sent && !changed && now - last_hb_ms < kHeartbeatPeriodMs) return;
    if (now - last_attempt_ms < 5000) return;
    last_attempt_ms = now;
    nextSeq();
    const uint32_t tx_ms = lora.txAirtimeMs();
    const auto result = lora.sendHeartbeat(g_lora_seq, tx_ms, mesh.parentId(),
                                          g_cfg.super_node, flags, nbsvc.csqRaw());
    if (result != LoraP2P::Status::OK) return;
    last_hb_ms = now;
    last_flags = flags;
    sent = true;
    diag::log("DEBUG", "node.duty", "duty.heartbeat", "seq=%u tx_ms=%lu tx_pct_since_boot=%.2f psend=%lu done=%lu busy=%lu err=%lu timeout=%lu drop=%lu micfail=%lu stale=%lu\n", g_lora_seq, static_cast<unsigned long>(tx_ms), now > 0 ? (100.0 * tx_ms / now) : 0.0, static_cast<unsigned long>(lora.txPsend()), static_cast<unsigned long>(lora.txDone()), static_cast<unsigned long>(lora.busyEvents()), static_cast<unsigned long>(lora.txErrors()), static_cast<unsigned long>(lora.txTimeouts()), static_cast<unsigned long>(lora.txDropped()), static_cast<unsigned long>(lora.rxMicFail()), static_cast<unsigned long>(lora.rxStale()));
}

// La recuperación comprueba UART y radio sin reiniciar el ESP32. Un fallo
// de inicialización pasa al reintento periódico y conserva la hora y la
// outbox; un reinicio del host no corta la alimentación del RAK3172.
void radioHealthTick(uint32_t now) {
    static bool awaiting_recovery = false;
    if (!g_lora_ready) return;
    if (!lora.radioFaulted()) {
        // Una recuperación solo se da por buena cuando la radio aguanta más
        // que la ventana del detector más lento: antes de eso, el silencio de
        // las faltas solo significa que se acaban de limpiar.
        if (g_recov_level > 0 &&
            (g_health.last_fault == static_cast<uint8_t>(health::Fault::RX_SILENT)
                ? lora.rxValid() > g_health.rx_valid : lora.txDone() > g_health.tx_done) &&
            static_cast<int32_t>(now - g_recov_step_ms) >=
                static_cast<int32_t>(g_recovery_verify_ms)) {
            diag::log("INFO", "node.radio", "radio.recovered", "level=%u psend=%lu done=%lu rx=%lu\n", g_recov_level, static_cast<unsigned long>(lora.txPsend()), static_cast<unsigned long>(lora.txDone()), static_cast<unsigned long>(lora.rxValid()));
            g_recov_level     = 0;
            g_health_tx_left  = kHealthRepeats;
            if (awaiting_recovery) {
                g_health.radio_recovery.verified_at = nodeclock::epochNow();
                health::save(g_health);
                awaiting_recovery = false;
            }
        }
        return;
    }

    // Arbitración con la prueba de configuración. Los dos mecanismos miran el
    // mismo síntoma, "no me llega nada", y sacan conclusiones distintas: este
    // culpa a la radio, la prueba culpa al config. Justo después de un cambio
    // de configuración la segunda es la explicación abrumadoramente probable,
    // y su remedio (volver al config anterior) es el correcto.
    //
    // Sin esta cesión los dos corrían a la vez y ganaba el equivocado: la
    // escalera llegaba a reiniciar el nodo antes de que venciera la ventana
    // de prueba, y como la marca sobrevive al reinicio, el reloj de la prueba
    // volvía a cero. Tres reinicios inútiles y unos cuarenta minutos para
    // hacer algo que debe costar uno y cuatro (medido el 29-jul-2026).
    if (g_trial_active) {
        static bool deferral_logged = false;
        if (!deferral_logged) {
            deferral_logged = true;
            diag::log("INFO", "node.radio", "radio.recovery_deferred", "reason=config_trial_active");
        }
        return;
    }

    // Falta activa: se anota el motivo y la foto de los contadores antes de
    // tocar nada, para que el registro diga qué se vio y no qué quedó.
    const health::Fault fault = lora.rxSilent() ? health::Fault::RX_SILENT
                                                : health::Fault::TX_MUTE;
    g_health.last_fault       = static_cast<uint8_t>(fault);
    g_health.last_event_epoch = nodeclock::epochNow();
    g_health.tx_psend         = lora.txPsend();
    g_health.tx_done          = lora.txDone();
    g_health.rx_valid         = lora.rxValid();

    const char* fault_reason = (fault == health::Fault::RX_SILENT)
                            ? "rx_silent"
                            : "tx_mute";

    // Con transmisor mudo, cuál de los dos criterios lo declaró y con qué
    // cuentas. El detector salta en falso con telemetría lenta y leyendo el
    // código no se ha podido reproducir: esta línea es lo que falta para
    // arreglarlo sobre lo que se vea y no sobre lo que se suponga.
    if (fault == health::Fault::TX_MUTE && lora.muteWhy()[0] != '\0') {
        diag::log("INFO", "node.radio", "radio.tx_mute", "reason=%s pending=%u oldest_wait_ms=%lu\n", lora.muteWhy(), static_cast<unsigned>(lora.mutePending()), static_cast<unsigned long>(lora.muteSinceDoneMs()));
    }

    // Por qué no llega nada, antes de tocar la radio. "Receptor mudo" es un
    // síntoma con varias causas muy distintas, y la escalera solo sabe curar
    // una de ellas: el aire vacío se ve con todos los contadores quietos, una
    // clave que no cuadra sube micfail, y un reloj desfasado sube stale. Los
    // dos últimos no se arreglan reiniciando la radio, y sin esta línea no
    // había forma de distinguirlos desde el log (costó una tarde el
    // 1-ago-2026: eran tramas descartadas por rancias, no un receptor roto).
    diag::log("DEBUG", "node.radio", "radio.rx", "valid=%lu dropped=%lu micfail=%lu "
                  "stale=%lu resyncs=%lu\n", static_cast<unsigned long>(lora.rxValid()), static_cast<unsigned long>(lora.rxDiscarded()), static_cast<unsigned long>(lora.rxMicFail()), static_cast<unsigned long>(lora.rxStale()), static_cast<unsigned long>(lora.rxResync()));

    // El silencio por sí solo conserva la espera larga. Si el controlador
    // suspendió los envíos, se usa el plazo de la radio no disponible.
    const uint32_t reconfigure_delay_ms = lora.transmissionSuspended() ? kRadioStartupRetryMs : kExhaustedRetryMs;
    if (g_recov_level >= 3) {
        if (static_cast<int32_t>(now - g_recov_step_ms) <
            static_cast<int32_t>(reconfigure_delay_ms)) {
            return;
        }
        g_recov_step_ms = now;
        g_health.reinits++;
        startRadioLinkRecovery();
        diag::log("ERROR", "node.radio", "radio.recovery_exhausted", "reason=%s action=reinitialize\n", fault_reason);
        g_lora_ready = lora.reinitRadio();
        health::save(g_health);
        return;
    }

    g_recov_level++;
    g_recov_step_ms = now;
    const auto probeResult = []() {
        if (!lora.lastProbeAttempted()) return "unknown";
        return lora.lastProbeOk() ? "responsive" : "unconfirmed";
    };

    switch (g_recov_level) {
        case 1: {
            g_health.reinits++;
            startRadioLinkRecovery();
            const bool ok = lora.reinitRadio();
            g_lora_ready = ok;
            if (lora.lastProbeAttempted() && !lora.lastProbeOk()) g_health.probes++;
            diag::log("INFO", "node.radio", "radio.recovery", "level=1 reason=%s at_probe=%s radio=%s\n", fault_reason, probeResult(), ok ? "ok" : "failed");
            if (ok) lora.setSecurity(g_cfg.security_enabled, g_cfg.security_key);
            break;
        }
        case 2: {
            g_health.resets++;
            startRadioLinkRecovery();
            g_health.radio_recovery = {g_health.last_event_epoch, 0,
                                       health::recoveryCause(fault, lora.muteWhy()),
                                       health::ResetOutcome::None};
            const bool ok = lora.resetModule();
            g_health.radio_recovery.reset = lora.lastResetOutcome();
            awaiting_recovery = true;
            g_lora_ready = ok;
            if (lora.lastProbeAttempted() && !lora.lastProbeOk()) g_health.probes++;
            diag::log("INFO", "node.radio", "radio.recovery", "level=2 reason=%s reset_outcome=%u at_probe=%s radio=%s",
                      fault_reason, static_cast<unsigned>(lora.lastResetOutcome()), probeResult(), ok ? "ok" : "failed");
            if (ok) lora.setSecurity(g_cfg.security_enabled, g_cfg.security_key);
            break;
        }
        case 3: {
            diag::log("ERROR", "node.radio", "radio.recovery_exhausted",
                      "level=3 reason=%s action=retry_radio restarting=false retry_ms=%lu",
                      fault_reason, static_cast<unsigned long>(reconfigure_delay_ms));
            break;
        }
        default:
            break;
    }

    health::save(g_health);
}

// Ventana de prueba de una configuración nueva (configstore.h). Solo corre
// cuando el arranque anterior aceptó un config con respaldo disponible.
//
// El criterio de éxito es el registro en el gateway, que es la prueba de que
// el nodo sigue siendo alcanzable: exige oír sus beacons (parámetros de radio
// correctos), que el gateway entienda sus tramas (network_id y clave
// correctos) y que responda el WELCOME. Cualquier campo del config que rompa
// el enlace se manifiesta como ausencia de registro.
void trialTick(uint32_t now) {
    if (!g_trial_active && !configstore::awaitingUsbConfirmation() && !configstore::awaitingRemoteConfirmation()) return;

    if (g_registered || (g_cfg.super_node && nbsvc.lastPublishedBatchId()>0) || g_led_custody.confirmed) {
        static uint32_t retry_at = 0;
        if (retry_at && int32_t(now - retry_at) < 0) return;
        if (!configstore::confirmTrial(deviceid::own().boot)) { retry_at = now + 5000; return; }
        retry_at = 0;
        g_trial_active = false;
        diag::log("INFO", "node.config", "config.trial_confirmed", "network_reachable_s=%lu\n", static_cast<unsigned long>((now - g_trial_start_ms) / 1000));
        return;
    }

    if (!g_trial_active) return;  // El primer alta carece de copia a la que volver.
    const uint32_t timeout_ms = max(g_registration_trial_ms, g_config_trial_reply_ms);
    if (now - g_trial_start_ms < timeout_ms) {
        return;
    }

    // Se conserva la configuración en prueba hasta poder reiniciar sin perder muestras.
    static bool waiting = false;
    static uint32_t last_attempt = 0;
    if (waiting && now - last_attempt < 5000) return;
    if (const char* failure = prepareConfigSamples(g_cfg.node_id)) {
        waiting = true;
        last_attempt = now;
        diag::log("WARNING", "node.config", "config.trial_rollback_deferred", "reason=%s", failure);
        return;
    }
    waiting = false;
    g_trial_active = false;
    const bool ok = configstore::revertTrial("network_timeout");
    if (ok) {
        ++g_health.cfg_rollbacks;
        health::save(g_health);
    }
    diag::log("WARNING", "node.config", "config.trial_rollback", "timeout_s=%lu restore_result=%s restarts=true rollbacks=%lu\n", static_cast<unsigned long>(timeout_ms / 1000), ok ? "restored" : "failed", static_cast<unsigned long>(g_health.cfg_rollbacks));
    Serial.flush();
    delay(200);
    ESP.restart();
}

// Emisión de la trama de salud (frame-format.md §16). Sale al completarse el
// registro y tras cada recuperación confirmada. Es best-effort, porque la
// cola de pendientes solo sabe reconstruir TELEMETRY para el reintento, así
// que se compensa repitiendo la emisión kHealthRepeats veces espaciadas: el
// dato interesa justo cuando el enlace está degradado.
void nodeHealthTick(uint32_t now) {
    if (g_health_tx_left == 0 || !health::available()) return;
    if (!g_lora_ready || !g_registered || !mesh.hasParent()) return;
    // Una actualización rearma los informes pendientes sin adelantar el
    // turno. La campaña de firmware conserva su prioridad.
    if (firmwareDownloadActive()) return;
    if (g_health_sent && now - g_health_tx_ms < kHealthRepeatMs) {
        return;
    }

    nextSeq();
    if (lora.sendNodeHealth(g_lora_seq, mesh.parentId(),
                            g_health.last_fault, g_health.reset_reason,
                            static_cast<uint16_t>(g_health.boots),
                            static_cast<uint16_t>(g_health.probes),
                            static_cast<uint16_t>(g_health.reinits),
                            static_cast<uint16_t>(g_health.resets),
                            static_cast<uint16_t>(g_health.reboots),
                            static_cast<uint8_t>(g_cfg.modbus_debug), g_health.counters_since,
                            g_health.radio_recovery, g_health.radio_observations)
        != LoraP2P::Status::OK) {
        return;   // cola llena o radio no lista: se reintenta en el próximo tick
    }

    g_health_tx_ms = now;
    g_health_sent = true;
    g_health_tx_left--;
    diag::log("DEBUG", "node.radio", "radio.node_health_sent", "seq=%u boots=%lu reinit=%lu atz=%lu reboot=%lu uart_silent=%lu reset_reason=%s repeats_left=%u\n", g_lora_seq, static_cast<unsigned long>(g_health.boots), static_cast<unsigned long>(g_health.reinits), static_cast<unsigned long>(g_health.resets), static_cast<unsigned long>(g_health.reboots), static_cast<unsigned long>(g_health.probes), health::resetReasonName(g_health.reset_reason), static_cast<unsigned>(g_health_tx_left));
}

// Construcción y publicación del mensaje de telemetría MQTT
// (batch-format.md 4.0, con despliegue y equipo en cada muestra).
// Cada bit del recibo identifica una posición en el lote enviado. Las muestras
// pendientes conservan su identidad si se pierde el envío o el recibo.
void batchTick(uint32_t now) {
    if (!g_cfg.super_node) return;

    if (g_expected_receipt_mask) {
        const uint16_t stored = nbsvc.storedBatchMask(g_batch_id);
        if (stored && (stored & g_expected_receipt_mask) == stored) {
            const size_t freed = outbox.finishBatch(stored);
            diag::log(freed ? "INFO" : "ERROR", "node.batch", freed ? "batch.confirmed" : "batch.removal_failed",
                      "id=%lu stored_mask=%u samples_released=%u outbox=%u\n",
                      static_cast<unsigned long>(g_batch_id), unsigned(stored), unsigned(freed), unsigned(outbox.count()));
        } else {
            if (!nbsvc.batchPublishFinished(g_batch_id)) {
                g_receipt_wait_start_ms = now;
                return;
            }
            if (now - g_receipt_wait_start_ms < kBatchAckTimeoutMs) return;
            outbox.finishBatch(0);
            diag::log("WARNING", "node.batch", "batch.confirmation_timeout", "id=%lu retry=true\n", static_cast<unsigned long>(g_batch_id));
        }
        g_expected_receipt_mask = 0;
    }

    if (!nbsvc.ready()) return;
    static uint8_t catalog_part=0;
    static uint32_t last_catalog_ms=0;
    static bool catalog_sent=false;
    const uint8_t catalog_parts=uint8_t((g_reg_catalog_len+159)/160);
    if (catalog_parts && (catalog_part || !catalog_sent || now-last_catalog_ms>=600000)) {
        uint8_t deployment_uid[6]; if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id)) return;
        char deployment[13],uid[13],tag[17],chunk[321],topic[96],json[768];
        const auto own=deviceid::own(); deviceid::text(deployment_uid,6,deployment); deviceid::text(own.uid,6,uid); deviceid::text(own.catalog,8,tag);
        const size_t offset=size_t(catalog_part)*160;
        const size_t bytes=min(size_t(160),g_reg_catalog_len-offset);
        deviceid::text(g_reg_catalog+offset,bytes,chunk);
        JsonDocument registration; registration["schema_version"]="4.0"; registration["deployment_id"]=deployment;
        registration["node_id"]=g_cfg.node_id; registration["device_uid"]=uid; registration["boot_id"]=own.boot;
        registration["catalog_tag"]=tag; registration["frag_idx"]=catalog_part; registration["frag_total"]=catalog_parts;
        registration["catalog_fragment"]=chunk;
        snprintf(topic,sizeof(topic),"modulinkr/v2/%s/%u/register/%s/%u",deployment,g_cfg.node_id,tag,catalog_part);
        if (serializeJson(registration,json,sizeof(json))>=sizeof(json)-1 || !nbsvc.publishMessage(topic,json)) return;
        if (++catalog_part>=catalog_parts) {
            catalog_part=0;
            last_catalog_ms=now;
            catalog_sent=true;
        }
        return;
    }
    // Agrupado corto: espera kBatchCoalesceMs desde la muestra más
    // antigua por si están llegando más en ráfaga.
    const Outbox::Entry* oldest = outbox.oldest();
    if (!oldest || now - oldest->capture_ms < kBatchCoalesceMs) return;

    // batch_id tentativo: solo se confirma (avanza g_batch_id) al encolar.
    const uint32_t batch_id = g_batch_id == UINT32_MAX ? 1 : g_batch_id + 1;

    JsonDocument doc;  // ArduinoJson 7
    doc["schema_version"] = "4.0";
    uint8_t deployment_uid[6]; if (!deviceid::deployment(deployment_uid) || deviceid::blocked(g_cfg.node_id)) return;
    char deployment[13],publisher_uid[13]; deviceid::text(deployment_uid,6,deployment); deviceid::text(deviceid::own().uid,6,publisher_uid);
    doc["deployment_id"]=deployment; doc["publisher_uid"]=publisher_uid; doc["publisher_boot"]=deviceid::own().boot;

    // Se cuenta el mensaje completo, incluido el sobre más largo posible.
    if (g_cfg.nbiot_debug) {
        JsonObject dbg = doc["debug"].to<JsonObject>();
        dbg["publisher"] = g_cfg.node_id;
        dbg["batch_id"] = batch_id;
        dbg["trigger"] = "failover";
        dbg["fw_version"] = firmwareIdentity();
    }
    JsonArray samples = doc["samples"].to<JsonArray>();
    Outbox::Entry* included[kBatchMaxSamples];
    size_t n_included = 0;
    bool   all_own = true;

    for (size_t i = 0; i < Outbox::capacity() && n_included < kBatchMaxSamples; ++i) {
        Outbox::Entry* e = outbox.at(i);
        if (e == nullptr || outbox.waitingForAck(*e)) continue;
        uint8_t identified=0; for(uint8_t value:e->identity.uid) identified|=value;
        if (!identified || !e->identity.boot) continue;

        // ts de captura, inmutable (misma regla que la trama LoRa). Con el
        // gate de v3.0 y el rechazo de custodia con ts=0, aquí es siempre
        // válido; un 0 residual delataría un bug y se salta con log.
        const uint32_t ts = fixOutboxTs(*e);
        if (ts == 0) {
            diag::log("ERROR", "node.batch", "batch.timestamp_missing", "error=missing_timestamp origin=%u seq=%u action=skip\n", e->origin, e->seq);
            continue;
        }

        JsonObject s = samples.add<JsonObject>();
        char uid[13],tag[17]; deviceid::text(e->identity.uid,6,uid); deviceid::text(e->identity.catalog,8,tag);
        s["device_uid"]=uid; s["boot_id"]=e->identity.boot; s["catalog_tag"]=tag;
        s["origin"] = e->origin;
        s["seq"]    = e->seq;
        s["ts"]     = ts;
        if (e->path_len) {
            JsonArray path=s["path"].to<JsonArray>();
            for (uint8_t j=0;j<e->path_len;++j) path.add(e->path[j]);
            s["path_at"]=e->path_at;
        } else if (e->origin==g_cfg.node_id) {
            s["path"].to<JsonArray>().add(g_cfg.node_id);
            s["path_at"]=nodeclock::epochNow();
        }
        JsonArray v = s["v"].to<JsonArray>();
        bool any_st = false;
        for (uint8_t k = 0; k < e->n_values; ++k) {
            if (std::isfinite(e->values[k])) {
                // Nueve cifras recuperan el mismo float32 que en la trama LoRa.
                char number[24];
                const int length = snprintf(number, sizeof(number), "%.9g", double(e->values[k]));
                if (length <= 0 || size_t(length) >= sizeof(number)) return;
                v.add(serialized(number, size_t(length)));
            } else {
                v.add(nullptr);
            }
            if (e->st[k] != 0) any_st = true;
        }
        // Array st solo cuando hay algo que contar (batch-format.md §4:
        // ausente equivale a todo ok).
        if (any_st) {
            JsonArray st_arr = s["st"].to<JsonArray>();
            for (uint8_t k = 0; k < e->n_values; ++k) st_arr.add(e->st[k]);
        }

        if (doc.overflowed()) {
            diag::log("ERROR", "node.batch", "batch.serialization_failed", "reason=out_of_memory");
            return;
        }
        if (measureJson(doc) > Nbiot::kMaxPublishPayloadBytes) {
            samples.remove(samples.size()-1);
            break;
        }
        if (e->origin != g_cfg.node_id) all_own = false;
        included[n_included++] = e;
    }
    if (n_included == 0) return;

    const char* trigger = all_own ? "failover" : "relay";
    if (g_cfg.nbiot_debug) doc["debug"]["trigger"] = trigger;

    char json[Nbiot::kMaxPublishPayloadBytes + 1];
    const size_t len = serializeJson(doc, json, sizeof(json));
    if (len == 0 || len >= sizeof(json)) {
        diag::log("ERROR", "node.batch", "batch.serialization_failed", "reason=buffer_too_small");
        return;
    }

    const uint16_t expected_mask = uint16_t((1u << n_included) - 1u);
    if (nbsvc.publish(json, batch_id, expected_mask)) {
        for (size_t i = 0; i < n_included; ++i) included[i]->receipt_bit = uint16_t(1u << i);
        g_expected_receipt_mask = expected_mask;
        g_batch_id = batch_id;
        g_receipt_wait_start_ms = now;
        g_batches++;
        diag::log("INFO", "node.batch", "batch.enqueued", "id=%lu trigger=%s samples=%u bytes=%u waiting_for_confirmation=true\n", static_cast<unsigned long>(batch_id), trigger, static_cast<unsigned>(n_included), static_cast<unsigned>(len));
    } else {
        // Sin admisión del lote, las capturas siguen disponibles para el siguiente intento.
        diag::log("ERROR", "node.batch", "batch.enqueue_failed", "reason=publish_not_queued retry_s=1");
    }
}

// Mapea parity/stopbits del config a la constante de EspSoftwareSerial.
EspSoftwareSerial::Config swserialConfig(char parity, uint8_t stopbits) {
    if (parity == 'E') return stopbits == 2 ? SWSERIAL_8E2 : SWSERIAL_8E1;
    if (parity == 'O') return stopbits == 2 ? SWSERIAL_8O2 : SWSERIAL_8O1;
    return stopbits == 2 ? SWSERIAL_8N2 : SWSERIAL_8N1;
}

}  // namespace

void statusLedTick(uint32_t now) {
    static uint32_t published = 0, errors = 0;
    static uint8_t nb_failures = 0;
    static bool was_backoff = false;
    const uint8_t next_parent = mesh.hasParent() ? mesh.parentId() : 0;
    if (g_led_parent != next_parent) { g_led_lora.lost(); g_led_parent = next_parent; }
    if (g_led_custody_target != g_sn_target) { g_led_custody.lost(); g_led_custody_target = g_sn_target; }
    const bool backoff = nbsvc.state() == NbiotService::State::BACKOFF;
    if (backoff && !was_backoff && nb_failures < 3) ++nb_failures;
    was_backoff = backoff;
    if (nbsvc.publishedErr() != errors) {
        errors = nbsvc.publishedErr();
        g_led_cellular.lost();
    }
    if (nbsvc.publishedOk() != published) {
        published = nbsvc.publishedOk();
        g_led_cellular.ok(now);
        nb_failures = 0;
    }
    if (!nbsvc.ready()) g_led_cellular.lost();
    statusled::Input state;
    state.configured = g_configured;
    state.fatal = !g_lora_ready && (!g_cfg.super_node || !g_led_nb_started);
    state.updating = fwbcast::receiving(now);
    state.synchronized = nodeclock::synced();
    state.modbusFault = g_led_modbus_failures >= 3;
    if (g_lora_ready && mesh.hasParent()) {
        state.path = statusled::Path::Lora;
        state.confirmed = g_led_lora.fresh(now, g_cfg.send_interval_ms);
    } else if (g_cfg.super_node && g_led_nb_started && nb_failures < 3) {
        state.path = statusled::Path::Cellular;
        state.confirmed = g_led_cellular.fresh(now, g_cfg.send_interval_ms);
    } else if (!g_cfg.super_node && g_sn_state == SnState::DELIVER) {
        state.path = statusled::Path::Custody;
        state.confirmed = g_led_custody.fresh(now, g_cfg.send_interval_ms);
    }
    state.exhausted = g_cfg.super_node ? (!g_led_nb_started || nb_failures >= 3) : g_led_search_failures >= 3;
    static uint32_t previous = 0xFFFFFFFF;
    const uint32_t current = statusled::color(state, now);
    if (current != previous) { setLed(current); previous = current; }
}

uint32_t g_lora_start_attempt_ms = 0;
replacement::CandidateRadio g_replacement_radio;
replacement::Uid g_replacement_gateway{};
bool g_replacement_entropy = false;
bool g_replacement_radio_ready = false;
bool g_replacement_relay_ready = false;
uint16_t g_replacement_relay_sequence{};
replacement::Uid g_replacement_deployment{};
replacement_relay::Relay g_replacement_relay(replacement::kMaxTtl * 1000, kRegBackoffMinMs);

uint64_t replacementMonotonicMs() { return static_cast<uint64_t>(esp_timer_get_time()) / 1000; }

const char* startReplacementNetwork(const uint8_t* authority, const uint8_t* signed_permit) {
    if (g_configured || !deviceid::ready() || !rak::approved()) return "replacement_radio_unavailable";
    configstore::ReplacementReceipt receipt;
    size_t length = 0;
    std::unique_ptr<char, decltype(&free)> held(configstore::readHeldReplacement(length, receipt), free);
    if (!held || !cfg::load(held.get(), g_cfg, g_cfg_err, sizeof(g_cfg_err)) || g_cfg.super_node)
        return "replacement_radio_configuration_invalid";

    replacement::Uid deployment, candidate;
    replacement::AuthorityKey key;
    replacement::OperationId operation;
    replacement::ConfigHash hash;
    const auto own = deviceid::own();
    std::copy_n(authority, key.size(), key.begin());
    std::copy_n(own.uid, candidate.size(), candidate.begin());
    if (!deviceid::parse(g_cfg.deployment_id, deployment.size(), deployment.data())
            || !deviceid::parse(receipt.operation_id, operation.size(), operation.data())
            || !deviceid::parse(receipt.config_hash, hash.size(), hash.data())) return "replacement_permit_scope_invalid";
    replacement::Trust trust;
    replacement::ChallengePermit permit;
    if (replacement::verifyUsbChallengePermit(signed_permit, replacement::kPermitBytes, deployment,
            key, trust, permit) != replacement::VerifyResult::Valid) return "replacement_permit_invalid";
    const auto& claims = permit.claims();
    if (claims.origin != receipt.origin || claims.origin != g_cfg.node_id || claims.candidateUid != candidate
            || claims.operationId != operation || claims.configHash != hash) return "replacement_permit_scope_invalid";
    if (!replacement::pinReplacementAuthority(trust)) return "replacement_authority_mismatch";
    if (g_replacement_radio.samePermit(signed_permit, replacementMonotonicMs())) return nullptr;
    if (g_replacement_radio_ready && g_replacement_gateway != trust.gatewayUid)
        return "replacement_gateway_changed";

    const auto catalog_size = buildCatalog(g_reg_catalog, sizeof(g_reg_catalog), g_cfg);
    if (!catalog_size) return "replacement_catalog_invalid";
    deviceid::setCatalog(g_reg_catalog, catalog_size);
    const auto stamped = deviceid::own();
    replacement::LocalBoot boot{stamped.boot, {}};
    std::copy_n(stamped.catalog, boot.catalogTag.size(), boot.catalogTag.begin());
    if (!g_replacement_radio_ready) {
        if (!lora.begin(Serial1, kLoraRxPin, kLoraTxPin, g_cfg.region, g_cfg.freq_hz, g_cfg.sf, g_cfg.bw_khz,
                kLoraCrIndex, g_cfg.tx_dbm, g_cfg.network_id, 0, g_cfg.max_ttl)) return "replacement_radio_unavailable";
        lora.setSecurity(g_cfg.security_enabled, g_cfg.security_key);
        if (!lora.isReady() || !lora.configureReplacementTransport(trust.gatewayUid.data(), true))
            return "replacement_radio_unavailable";
        g_replacement_gateway = trust.gatewayUid;
        g_replacement_radio_ready = true;
    }
    if (!g_replacement_radio.begin(signed_permit, trust, permit, candidate, boot, receipt,
            g_reg_catalog, catalog_size, replacementMonotonicMs())) return "replacement_permit_busy";
    return nullptr;
}

bool readReplacementEvidence(replacement::BootEvidence& evidence) {
    return g_replacement_radio.evidence(replacementMonotonicMs(), evidence);
}

bool replacementAuthorityInstalled() {
    replacement::Uid deployment;
    replacement::AuthorityKey key;
    return deviceid::parse(g_cfg.deployment_id, deployment.size(), deployment.data())
        && replacement::readReplacementAuthority(deployment, key);
}

void configureReplacementRelay();

bool installReplacementAuthority(const uint8_t* deployment, const uint8_t* authority) {
    replacement::Trust trust;
    if (!g_configured || !deviceid::parse(g_cfg.deployment_id, trust.deploymentUid.size(), trust.deploymentUid.data())
            || !std::equal(trust.deploymentUid.begin(), trust.deploymentUid.end(), deployment)) return false;
    std::copy_n(authority, trust.authorityKey.size(), trust.authorityKey.begin());
    if (!replacement::pinReplacementAuthority(trust)) return false;
    configureReplacementRelay();
    return true;
}

bool readRelayTrust(replacement::Trust& trust) {
    trust.deploymentUid = g_replacement_deployment;
    return deviceid::gateway(trust.gatewayUid.data())
        && replacement::readReplacementAuthority(trust.deploymentUid, trust.authorityKey);
}

void configureReplacementRelay() {
    if (g_replacement_relay_ready || !g_configured || !g_lora_ready || !lora.isReady()
            || !g_cfg.relay_enabled || !g_replacement_entropy || !deviceid::replacementBindingsAvailable()) return;
    replacement::Trust trust;
    g_replacement_relay_ready = readRelayTrust(trust) && lora.configureReplacementTransport(trust.gatewayUid.data(), false);
}

replacement_relay::Peer relayPeer(uint8_t address, const uint8_t* uid, uint32_t boot) {
    replacement_relay::Peer peer;
    peer.address = address;
    std::copy_n(uid, peer.uid.size(), peer.uid.begin());
    peer.bootId = boot;
    return peer;
}

bool liveRelayPeer(const replacement_relay::Peer& peer) {
    deviceid::Stamp stamp;
    return deviceid::peer(peer.address, stamp)
        && relayPeer(peer.address, stamp.uid, stamp.boot) == peer;
}

void processReplacementRelay() {
    if (!g_replacement_relay_ready) return;
    LoraP2P::RxFrame received;
    while (lora.readReplacementFrame(received)) {
        replacement_relay::Frame frame;
        frame.origin = relayPeer(received.origin_id, received.identity.uid, received.identity.boot);
        frame.transmitter = relayPeer(received.hop_src, received.tx_uid, received.tx_boot);
        frame.hopDestination = received.hop_dst;
        frame.destination = received.dest_id;
        std::copy_n(received.dest_uid, frame.destinationUid.size(), frame.destinationUid.begin());
        std::copy_n(received.identity.catalog, frame.catalogTag.size(), frame.catalogTag.begin());
        frame.payload = received.payload;
        frame.length = received.payload_length;
        frame.ttl = received.ttl;
        frame.type = received.frame_type;
        frame.networkId = received.network_id;
        frame.sequence = received.seq;
        frame.securityTimestamp = received.sec_ts;
        frame.transmissionCounter = received.tx_counter;

        replacement_relay::Port port;
        port.context = &received;
        port.trust = [](void*, replacement::Trust& trust) { return readRelayTrust(trust); };
        port.binding = [](void*, uint8_t origin, replacement::Binding& binding) {
            using State = deviceid::ReplacementBindingState;
            using Result = replacement_relay::BindingState;
            switch (deviceid::lookupReplacementBinding(origin, binding)) {
                case State::Existing: return Result::Existing;
                case State::Missing: return Result::Missing;
                case State::Unavailable: return Result::Unavailable;
            }
            return Result::Unavailable;
        };
        port.seed = [](void*, const replacement::Binding& binding) {
            deviceid::Stamp observed;
            const bool known = deviceid::peer(binding.origin, observed)
                && std::equal(binding.uid.begin(), binding.uid.end(), observed.uid);
            if (!deviceid::provisionReplacementBinding(binding)) return false;
            if (!known) mesh.forgetReplacementPeer(binding.origin, millis());
            return true;
        };
        port.local = [](void*, replacement_relay::LocalIdentity& local) {
            const auto stamp = deviceid::own();
            local.peer = relayPeer(deviceid::address(), stamp.uid, stamp.boot);
            std::copy_n(stamp.catalog, local.catalogTag.size(), local.catalogTag.begin());
            return deviceid::ready();
        };
        port.parent = [](void*, replacement_relay::Peer& parent) {
            if (!mesh.hasParent()) return false;
            const auto address = mesh.parentId();
            deviceid::Stamp stamp;
            if (!deviceid::peer(address, stamp) || !stamp.boot) return false;
            parent = relayPeer(address, stamp.uid, stamp.boot);
            return true;
        };
        port.random = replacement::replacementRandom;
        port.monotonic = [](void*) { return replacementMonotonicMs(); };
        port.sendChallenge = [](void*, const replacement_relay::Peer& parent, const uint8_t* payload, size_t length) {
            return liveRelayPeer(parent)
                && lora.sendReplacementFrame(parent.address, ++g_replacement_relay_sequence, payload, length)
                    == LoraP2P::Status::OK;
        };
        port.forward = [](void* context, const replacement_relay::Frame&, const replacement_relay::Peer& next) {
            return (!next.address || liveRelayPeer(next))
                && lora.forwardReplacementFrame(*static_cast<const LoraP2P::RxFrame*>(context), next.address)
                    == LoraP2P::Status::OK;
        };
        port.apply = [](void*, const replacement::Binding& expected, const replacement::Binding& next) {
            if (!deviceid::replaceBinding(expected, next)) return false;
            mesh.forgetReplacementPeer(next.origin, millis());
            return true;
        };
        g_replacement_relay.receive(frame, replacementMonotonicMs(), port);
    }
}

namespace {

namespace recovery_radio = gateway_recovery_radio;
namespace recovery_state = gateway_recovery_state;
namespace recovery_ticket = replacement::gateway_recovery;

struct GatewayRecoveryAttempt {
    recovery_ticket::LiveChallenge challenge{};
    std::array<uint8_t, recovery_ticket::kTicketBytes> ticket{};
    std::array<uint8_t, recovery_ticket::kEnvelopeBytes> envelope{};
    bool hasTicket = false;
    bool hasEnvelope = false;
};

GatewayRecoveryAttempt gatewayRecoveryAttempt;
uint32_t gatewayRecoveryPassiveDeadline = 0;

bool gatewayRecoveryContext(recovery_state::Local& local, recovery_state::State& state) {
    const auto own = deviceid::own();
    local.address = deviceid::address();
    local.boot = own.boot;
    std::copy_n(own.uid, local.identity.atom.size(), local.identity.atom.begin());
    if (!deviceid::ready() || !g_cfg.security_enabled || !deviceid::gateway(local.root.data())
            || !deviceid::parse(g_cfg.deployment_id, local.identity.deployment.size(), local.identity.deployment.data())) {
        return false;
    }
    const auto result = recovery_state::load(local.identity, state);
    if (result == recovery_state::Result::Missing) {
        state.active.root = local.root;
        return true;
    }
    return result == recovery_state::Result::Success && state.active.root == local.root;
}

void startGatewayRecoveryRelay() {
    if (!g_cfg.relay_enabled) return;
    recovery_state::Local local;
    recovery_state::State state;
    recovery_state::RadioKey previous{};
    if (!gatewayRecoveryContext(local, state)
            || recovery_state::readPreviousRadioKey(local.identity, state.active, previous)
                != recovery_state::Result::Success) return;
    const uint32_t now = millis();
    if (gatewayRecoveryPassiveDeadline == 0) gatewayRecoveryPassiveDeadline = now + recovery_radio::kLifetimeMs;
    if (int32_t(gatewayRecoveryPassiveDeadline - now) > 0) {
        lora.restoreGatewayRecoveryKey(previous.data(), state.active.operation, state.active.generation,
                                       gatewayRecoveryPassiveDeadline);
    }
    mbedtls_platform_zeroize(previous.data(), previous.size());
}

void sendGatewayRecoveryChallenge(const recovery_ticket::LiveChallenge& challenge) {
    uint8_t bytes[recovery_radio::kHeaderBytes + recovery_radio::kChallengeBytes];
    bytes[0] = recovery_radio::kVersion;
    bytes[1] = static_cast<uint8_t>(recovery_radio::Phase::Challenge);
    std::copy(challenge.operationId.begin(), challenge.operationId.end(), bytes + 2);
    auto* body = bytes + recovery_radio::kHeaderBytes;
    std::copy(challenge.previousUid.begin(), challenge.previousUid.end(), body);
    body += challenge.previousUid.size();
    for (uint8_t index = 0; index < 4; ++index) body[index] = uint8_t(challenge.previousGeneration >> (8 * index));
    std::copy(challenge.nonce.begin(), challenge.nonce.end(), body + 4);
    lora.sendGatewayRecoveryChallenge(nextSeq(), bytes, sizeof(bytes));
}

void handleGatewayRecoveryInvitation(const LoraP2P::RxFrame& frame, const recovery_state::Local& local,
                                     const recovery_state::State& state, uint64_t now) {
    recovery_radio::Invitation outer;
    if (!recovery_radio::decodeInvitation(frame.payload, frame.payload_length, outer)) return;
    const bool alreadyApplied = state.active.generation != 0 && outer.generation == state.active.generation
        && outer.replacement == state.active.root && outer.operation == state.active.operation;
    replacement::AuthorityKey authority;
    recovery_ticket::Invitation verified;
    const uint32_t utc = nodeclock::synced() ? nodeclock::epochNow() : 0;
    const uint32_t minimum = state.active.generation - (alreadyApplied ? 1u : 0u);
    if (!replacement::readReplacementAuthority(local.identity.deployment, authority)
            || recovery_ticket::verifyInvitation(frame.payload + recovery_radio::kHeaderBytes,
                 recovery_ticket::kInvitationBytes, authority, local.identity.deployment, minimum, utc, verified)
                != replacement::VerifyResult::Valid
            || (!alreadyApplied && (verified.previousUid != local.root || verified.replacementUid == local.root))) return;
    const uint32_t lease = 1000u * (verified.expiresAt - (utc ? utc : verified.issuedAt));
    if (alreadyApplied && frame.gateway_recovery_operational) {
        if (!g_cfg.relay_enabled || utc == 0) return;
        recovery_state::RadioKey previous{};
        const bool rearmed = recovery_state::readPreviousRadioKey(local.identity, state.active, previous)
                == recovery_state::Result::Success
            && lora.rearmGatewayRecoveryRelay(previous.data(), frame, millis() + lease);
        mbedtls_platform_zeroize(previous.data(), previous.size());
        if (rearmed) lora.forwardGatewayRecoveryFrame(frame, true);
        return;
    }
    if (!lora.approveGatewayRecoveryInvitation(frame, millis() + lease)) return;
    if (g_cfg.relay_enabled) lora.forwardGatewayRecoveryFrame(frame);
    if (alreadyApplied) return;
    auto& current = gatewayRecoveryAttempt.challenge;
    if (current.operationId != verified.operationId || current.boot != local.boot
            || now - current.startedAtMs >= recovery_ticket::kChallengeLifetimeMs) {
        recovery_ticket::LiveChallenge challenge;
        challenge.deploymentUid = local.identity.deployment;
        challenge.nodeId = local.address;
        challenge.nodeUid = local.identity.atom;
        challenge.previousUid = local.root;
        challenge.replacementUid = verified.replacementUid;
        challenge.operationId = verified.operationId;
        challenge.previousGeneration = state.active.generation;
        challenge.boot = local.boot;
        challenge.startedAtMs = now;
        if (!replacement::replacementRandom(challenge.nonce.data(), challenge.nonce.size())) return;
        gatewayRecoveryAttempt = {};
        gatewayRecoveryAttempt.challenge = challenge;
    }
    sendGatewayRecoveryChallenge(gatewayRecoveryAttempt.challenge);
}

void processGatewayRecoveryRadio() {
    LoraP2P::RxFrame frame;
    while (lora.readGatewayRecoveryFrame(frame)) {
        recovery_state::Local local;
        recovery_state::State state;
        if (!gatewayRecoveryContext(local, state)) return;
        const auto phase = recovery_radio::decodePayload(frame.payload, frame.payload_length);
        if (phase == recovery_radio::Phase::Invalid) continue;
        const uint64_t now = replacementMonotonicMs();
        if (phase == recovery_radio::Phase::Invitation) {
            handleGatewayRecoveryInvitation(frame, local, state, now);
            continue;
        }
        if (frame.dest_id != local.address) {
            if (g_cfg.relay_enabled) lora.forwardGatewayRecoveryFrame(frame);
            continue;
        }
        auto& current = gatewayRecoveryAttempt;
        if (current.challenge.boot != local.boot
                || now - current.challenge.startedAtMs >= recovery_ticket::kChallengeLifetimeMs
                || !std::equal(current.challenge.operationId.begin(), current.challenge.operationId.end(), frame.payload + 2)) {
            continue;
        }
        const auto* body = frame.payload + recovery_radio::kHeaderBytes;
        if (phase == recovery_radio::Phase::Ticket) {
            std::copy_n(body, current.ticket.size(), current.ticket.begin());
            current.hasTicket = true;
        } else if (phase == recovery_radio::Phase::Envelope) {
            std::copy_n(body, current.envelope.size(), current.envelope.begin());
            current.hasEnvelope = true;
        }
        if (!current.hasTicket || !current.hasEnvelope) continue;
        current.hasTicket = current.hasEnvelope = false;
        recovery_state::RadioKey operational{};
        std::copy_n(g_cfg.security_key, operational.size(), operational.begin());
        const auto prepared = recovery_state::prepare(local, current.challenge, current.ticket.data(),
            current.ticket.size(), current.envelope.data(), current.envelope.size(), operational,
            replacement::replacementRandom, now);
        mbedtls_platform_zeroize(operational.data(), operational.size());
        if (prepared == recovery_state::Result::Success) {
            const auto* reason = applyGatewayRecoveryConfiguration(local, current.challenge, now);
            if (reason) diag::log("WARNING", "node.recovery", "gateway_recovery.apply_deferred", "reason=%s\n", reason);
        }
    }
}

}  // namespace

bool startLora() {
    g_lora_ready = false;
    g_replacement_relay_ready = false;
    if (lora.begin(Serial1,
                   kLoraRxPin, kLoraTxPin,
                   g_cfg.region, g_cfg.freq_hz,
                   g_cfg.sf, g_cfg.bw_khz, kLoraCrIndex,
                   g_cfg.tx_dbm,
                   g_cfg.network_id, g_cfg.node_id, g_cfg.max_ttl)) {
        rak::observeVersion(lora.firmwareVersion());
        rak::confirmOperationalVersion();
        g_lora_ready = true;
        // Seguridad de la interfaz aire (v2.2, frame-format.md §14): del
        // bloque security del config. Ajuste de TODA la red; el Pi del
        // gateway debe llevar la misma clave.
        lora.setSecurity(g_cfg.security_enabled, g_cfg.security_key);
        startGatewayRecoveryRelay();
        configureReplacementRelay();
        lora.setRegisterTxCallback(registerTxResult);
        lora.setEchoCheck([](const uint8_t* uid, uint32_t boot, uint16_t seq, uint32_t now) {
            return mesh.currentEcho(uid, boot, seq, now);
        });
        lora.setGatewayHopsCallback([](uint8_t parent) -> uint8_t {
            return mesh.hasParent() && parent == mesh.parentId() ? mesh.ownHop() : 0;
        });
        lora.setTelemetryTxCallback(telemetryTxResult, g_cfg.ack_enabled ? kAckGuardMs : 0);

        // El detector de receptor mudo sigue al beacon_timeout del despliegue,
        // no a una constante que asuma el valor por defecto: debe saltar
        // DESPUÉS de que la capa mesh dé el padre por perdido, nunca antes.
        lora.setRxSilenceWindow(2 * g_cfg.beacon_timeout_ms);
        g_recovery_verify_ms = lora.rxSilenceWindow() + kRecoveryVerifyMarginMs;
        diag::log("INFO", "node.init", "init.lora_ready", "firmware=%s cad=%s security=%s",
                      lora.firmwareVersion(),
                      lora.cadEnabled() ? "on" : "off",
                      lora.securityEnabled() ? "AES-CCM" : "off");
        return true;
    }
    rak::observeVersion(lora.firmwareVersion());
    diag::log("ERROR", "node.init", "init.lora_failed", "available=false retry_ms=30000");
    return false;
}

bool prepareRakMaintenance() {
    if (g_maintenance_restart_ms || firmwareDownloadActive() || cfgota::active() ||
        g_trial_active || g_fw_trial_active || configReadSending() || configstore::pendingAt()
        || g_replacement_radio_ready) return false;
    if (g_configured) {
        if (const char* failure = prepareConfigSamples(g_cfg.node_id)) {
            diag::log("WARNING", "node.radio", "radio.maintenance_deferred", "reason=%s", failure);
            return false;
        }
    }
    if (!g_lora_ready) return true;
    const bool stopped = lora.prepareForRestart();
    g_lora_ready = false;
    return stopped;
}

void resumeRakMaintenance(bool updated) {
    if (updated && g_configured) {
        diag::log("INFO", "node.radio", "radio.maintenance_complete", "action=node_restart firmware=%s", rak::version());
        g_maintenance_restart_ms = millis() + 500;
        return;
    }
    if (g_configured) { startLora(); g_lora_start_attempt_ms = millis(); }
}

void radioStartupTick(uint32_t now) {
    if (g_lora_ready || g_maintenance_restart_ms || now - g_lora_start_attempt_ms < kRadioStartupRetryMs) return;
    diag::log("INFO", "node.radio", "radio.startup_retry", "retry_ms=%lu",
              static_cast<unsigned long>(kRadioStartupRetryMs));
    if (startLora()) {
        diag::log("INFO", "node.radio", "radio.startup_recovered", "available=true");
    }
    // El plazo empieza al terminar el intento, incluso si el módulo no responde.
    g_lora_start_attempt_ms = millis();
}

void independentTick(uint32_t now) {
    // La hora y la publicación celular no dependen del arranque de LoRa.
    static uint32_t last_tick_ms = 0;
    if (now - last_tick_ms < 1000) return;
    last_tick_ms = now;
    ntpTick();
    batchTick(now);
    radioStartupTick(now);
}

const char* prepareConfigSamples(uint8_t proposed_origin) {
    if (proposed_origin && (!g_configured || proposed_origin != g_cfg.node_id)) {
        if (pending.count()) return "renumbering_pending_samples";

        // Una captura propia conserva el número de origen con el que se tomó.
        const auto own = deviceid::own();
        for (size_t i = 0; i < Outbox::capacity(); ++i) {
            const auto* entry = outbox.at(i);
            if (entry && entry->origin != proposed_origin &&
                !memcmp(entry->identity.uid, own.uid, sizeof(own.uid))) {
                return "renumbering_pending_samples";
            }
        }
        if (g_configured && !outbox.storageHealthy()) return "pending_samples_save_failed";
    }
    if (!fwbcast::checkpointForRestart()) return "firmware_progress_save_failed";
    return outbox.preservePending(g_cfg.node_id, pending);
}

const char* applyGatewayRecoveryConfiguration(const gateway_recovery_state::Local& local,
                                               const gateway_recovery_state::LiveChallenge& challenge,
                                               uint64_t now_ms) {
    using namespace gateway_recovery_state;
    if (!g_configured || g_trial_active || g_fw_trial_active || firmwareDownloadActive()
            || fwnet::transferActive() || fwnet::firmwareOnly() || cfgota::active() || configReadSending()
            || g_write.active || g_raw.active || g_maintenance_restart_ms || rak::busy()
            || !configstore::gatewayRecoveryWritable()) return "gateway_recovery_configuration_busy";

    Local observed;
    State state;
    if (!gatewayRecoveryContext(observed, state) || observed.identity.deployment != local.identity.deployment
            || observed.identity.atom != local.identity.atom || observed.address != local.address
            || observed.boot != local.boot || observed.root != local.root ||
            state.candidate.generation == 0) return "gateway_recovery_configuration_mismatch";
    if (const char* blocked = prepareConfigSamples(g_cfg.node_id)) return blocked;
    if (confirm(observed, challenge, now_ms) != Result::Success)
        return "gateway_recovery_confirmation_failed";

    RadioKey previous{}, candidate{};
    const bool ready = readRadioKey(observed.identity, state.active, previous) == Result::Success
        && readRadioKey(observed.identity, state.candidate, candidate) == Result::Success
        && std::equal(previous.begin(), previous.end(), g_cfg.security_key);
    const auto* error = ready ? configstore::applyGatewayRecoveryKey(previous, candidate)
                              : "gateway_recovery_configuration_mismatch";
    mbedtls_platform_zeroize(previous.data(), previous.size());
    mbedtls_platform_zeroize(candidate.data(), candidate.size());
    if (error) return error;

    diag::log("INFO", "node.recovery", "gateway_recovery.configuration_written", "restarting=true");
    g_configured = false;
    ESP.restart();
    return nullptr;
}

bool configureGatewayRecoveryBoot() {
    using namespace gateway_recovery_state;
    Local local;
    const auto stamp = deviceid::own();
    std::copy_n(stamp.uid, local.identity.atom.size(), local.identity.atom.begin());
    local.address = g_cfg.node_id;
    local.boot = stamp.boot;
    Uid root{};
    if (deviceid::parse(g_cfg.deployment_id, local.identity.deployment.size(), local.identity.deployment.data())
            && local.identity.deployment != Uid{}) {
        State state;
        const auto loaded = load(local.identity, state);
        if (loaded != Result::Missing) {
            if (loaded != Result::Success || !g_cfg.security_enabled) return false;
            if (!deviceid::gateway(local.root.data())) local.root = state.active.root;
            RadioKey key{};
            std::copy_n(g_cfg.security_key, key.size(), key.begin());
            const bool may_activate = !g_trial_active && !g_fw_trial_active && !firmwareDownloadActive()
                && configstore::gatewayRecoveryWritable();
            const auto reconciled = reconcileBoot(local, key, may_activate, root);
            mbedtls_platform_zeroize(key.data(), key.size());
            if (reconciled != Result::Success) return false;
            if (state.phase == Phase::PendingActivation) {
                if (root == state.active.root)
                    diag::log("INFO", "node.recovery", "gateway_recovery.challenge_required", "previous_configuration=true");
                else
                    diag::log("INFO", "node.recovery", "gateway_recovery.profile_reconciled", "generation=%lu boot=%lu",
                              static_cast<unsigned long>(state.candidate.generation), static_cast<unsigned long>(local.boot));
            }
        }
    }
    deviceid::configure(g_cfg.node_id, g_cfg.deployment_id, root == Uid{} ? nullptr : root.data());
    return deviceid::ready();
}

void setup() {
    diag::epochClock = nodeclock::epochNow;
    g_replacement_entropy = replacement::seedReplacementRandom();
    // El buffer RX de Serial se amplía ANTES de begin: el payload de
    // CFG.PUT llega a ráfagas de 115200 baud y el buffer por defecto
    // (256 B) se desbordaría entre vueltas del loop.
    M5.begin(/*serial_enable=*/false, /*i2c_enable=*/false, /*led_enable=*/true);
    setLed(statusled::white);
    Serial.setRxBufferSize(4096);
    Serial.begin(115200);

    // ----- Config del dispositivo (/config.json en LittleFS) -----
    // Se carga ANTES que todo: el resto del arranque depende de él. Sin
    // config o con config inválido el nodo no opera: el loop queda en
    // modo comisionamiento esperando un CFG.PUT por USB.
    const bool identity_ready = deviceid::begin();
    const bool fs_ready = configstore::begin();
    const bool replacement_held = fs_ready && configstore::replacementState() != configstore::ReplacementState::None;
    if (fs_ready) mqttidentity::begin();
    if (!fs_ready) {
        snprintf(g_cfg_err, sizeof(g_cfg_err),
                 "LittleFS mount failed");
    } else if (replacement_held) {
        snprintf(g_cfg_err, sizeof(g_cfg_err), "replacement_configuration_held");
    } else {
        size_t cfg_len = 0;
        char* cfg_text = configstore::read(cfg_len);
        if (cfg_text == nullptr) {
            g_cfg_missing = true;
            snprintf(g_cfg_err, sizeof(g_cfg_err), "config.json missing from flash");
        } else {
            g_configured = cfg::load(cfg_text, g_cfg, g_cfg_err,
                                     sizeof(g_cfg_err));
            free(cfg_text);
        }
    }

    const uint8_t startup_delay_s = g_configured ? g_cfg.serial_startup_delay_s : serial_startup::kDefaultSeconds;
    if (startup_delay_s > 0) delay(startup_delay_s * 1000UL);

    if (!identity_ready) { g_configured=false; snprintf(g_cfg_err,sizeof(g_cfg_err),"identity session storage failed"); }
    // Registro de salud. Solo se actualizan los contadores cuando se ha
    // recuperado el registro anterior o se ha comprobado que todavía no existe.
    if (fs_ready) {
        if (!health::load(g_health)) {
            diag::log("ERROR", "node.health", "health.load_failed", "writes_enabled=false");
        } else {
            g_radio_observation_start_ms = millis();
            // Si ya hay observaciones sin fecha, el arranque actual no data su inicio.
            g_radio_observation_start_known = !g_health.radio_observations.boots;
            g_health.maintenance_pending = false;
            g_health.boots++;
            g_health.reset_reason = static_cast<uint8_t>(esp_reset_reason());
            if (!health::save(g_health)) diag::log("ERROR", "node.health", "health.save_failed", "event=boot");
            diag::log("INFO", "node.health", "health.boot", "boot=%lu reset_reason=%s reinit=%lu atz=%lu reboot=%lu uart_silent=%lu\n", static_cast<unsigned long>(g_health.boots), health::resetReasonName(g_health.reset_reason), static_cast<unsigned long>(g_health.reinits), static_cast<unsigned long>(g_health.resets), static_cast<unsigned long>(g_health.reboots), static_cast<unsigned long>(g_health.probes));
        }
    }

    // ----- Configuración a prueba (configstore.h) -----
    // El arranque anterior aceptó un config nuevo y dejó marca. Aquí se
    // decide qué hacer con ella.
    if (fs_ready && !replacement_held && !g_configured && !configstore::trialPending() && configstore::awaitingUsbConfirmation())
        configstore::failUsbTrial("invalid_configuration");
    if (fs_ready && !replacement_held && configstore::trialPending()) {
        if (!g_configured) {
            // El config nuevo ni siquiera carga: no hay nada que esperar, la
            // ventana solo serviría para tener el nodo inútil diez minutos.
            const bool ok = configstore::revertTrial("invalid_configuration");
            if (ok) {
                ++g_health.cfg_rollbacks;
                health::save(g_health);
            }
            diag::log("ERROR", "node.config", "config.trial_config_invalid", "error=%s restore_result=%s restarting=true\n", g_cfg_err, ok ? "restored" : "failed");
            Serial.flush();
            delay(200);
            ESP.restart();
        }
        g_trial_active   = true;
        g_trial_start_ms = millis();
        diag::log("INFO", "node.config", "config.trial_started", "timeout_s=%lu success_condition=gateway_registration\n", static_cast<unsigned long>(kTrialWindowMs / 1000));
    }

    // ----- Firmware a prueba (fwota.h, spec §18.6) -----
    //
    // Va después del bloque de la configuración y no antes porque el orden
    // importa: si el arranque anterior instaló una imagen Y aceptó un config,
    // el config se revierte solo con un reinicio, mientras que revertir la
    // imagen exige que esta llegue a ejecutarse. Atender primero lo que puede
    // reiniciar deja lo demás sin tocar.
    if (fs_ready) {
        // Las muestras que quedaron sin entregar, antes que nada: si algo de
        // lo que viene detrás reinicia el nodo, ya están recuperadas.
        outbox.begin(millis());
        if (!outbox.storageHealthy()) {
            diag::log("ERROR", "node.outbox", "outbox.storage_unavailable", "samples=%u", static_cast<unsigned>(outbox.count()));
        }
        if (outbox.count() > 0) {
            diag::log("INFO", "node.outbox", "outbox.recovered_after_boot", "samples=%u\n", static_cast<unsigned>(outbox.count()));
        }
        if (fwota::beginReport()) {
            ++g_health.fw_rollbacks;
            if (!health::save(g_health)) diag::log("ERROR", "node.health", "health.save_failed", "event=rollback");
            diag::log("WARNING", "node.firmware", "firmware.image_rollback", "rollbacks=%lu",
                      static_cast<unsigned long>(g_health.fw_rollbacks));
        }
        fwota::begin();
        fwbcast::begin(firmwareIdentity());
        g_fw_trial_start = millis();
        g_fw_trial_probe_pending = true;
        fwTrialTick(g_fw_trial_start);
    }

    if (g_configured && !configureGatewayRecoveryBoot()) {
        g_gateway_recovery_blocked = true;
        g_configured = false;
        snprintf(g_cfg_err, sizeof(g_cfg_err), "gateway_recovery_configuration_unverified");
    }

    // El comisionamiento atiende SIEMPRE, configurado o no: es la vía
    // para cargar el primer config y para reemplazarlo sin recompilar.
    {
        rak::begin(Serial1, kLoraRxPin, kLoraTxPin, prepareRakMaintenance, resumeRakMaintenance);
        commission::Identity ident;
        ident.fw_name    = kFirmwareName;
        ident.fw_version = firmwareIdentity();
        ident.configured = g_configured;
        ident.config     = &g_cfg;
        ident.err        = g_cfg_err;
        if (g_replacement_entropy) {
            ident.replacement_permit = startReplacementNetwork;
            ident.replacement_mqtt = {&Serial2, kNbiotRxPin, kNbiotTxPin, kNbiotBaud, buildCatalog};
            ident.replacement_evidence = readReplacementEvidence;
            ident.replacement_authority_installed = replacementAuthorityInstalled;
            ident.install_replacement_authority = installReplacementAuthority;
        }
        commission::begin(ident, prepareConfigSamples);
    }

    if (!g_configured) {
        rak::inspect();
        diag::log("ERROR", "node.config", "config.status", "state=%s error=%s waiting_for=CFG.PUT\n", g_cfg_missing ? "missing" : "invalid", g_cfg_err);
        setLed(0x200000);
        return;  // el resto del arranque requiere config
    }

    // ----- Reloj del sistema (v2.1; sin boot_id desde v3.0) -----
    nodeclock::begin();

    // ----- Catálogo del registro (v2.1, frame-format.md §13.2) -----
    if (deviceid::parse(g_cfg.deployment_id, g_replacement_deployment.size(), g_replacement_deployment.data())) {
        deviceid::loadReplacementBindings(g_replacement_deployment.data());
        if (deviceid::ready()) {
            const auto physical = deviceid::own();
            gateway_recovery_key::Uid uid{};
            std::copy_n(physical.uid, uid.size(), uid.begin());
            gateway_recovery_key::PublicKey public_key{};
            const auto status = gateway_recovery_key::prepare(uid, replacement::replacementRandom, public_key);
            const bool available = status == gateway_recovery_key::Status::Ready;
            diag::log(available ? "INFO" : "WARNING", "node.recovery", "gateway_recovery.node_key",
                      "available=%s status=%u\n", available ? "true" : "false", static_cast<unsigned>(status));
        }
    }
    if (fs_ready) initializeFirmwareNetwork();
    g_reg_catalog_len = buildCatalog(g_reg_catalog, sizeof(g_reg_catalog), g_cfg);
    if (g_reg_catalog_len) deviceid::setCatalog(g_reg_catalog,g_reg_catalog_len);
    if (g_reg_catalog_len > 0) {
        g_reg_frag_total = static_cast<uint8_t>(
            (g_reg_catalog_len + kRegFragMax - 1) / kRegFragMax);
    } else {
        diag::log("ERROR", "node.register", "register.catalog_build_failed", "registration=false");
    }

    // El driver Modbus se configura antes del banner: solo guarda la
    // referencia al puerto y calcula la ventana de purga a partir del
    // baudio, y el banner la reporta.
    modbus.begin(modbus_uart, g_cfg.baudrate);

    printBanner();
    diag::log("INFO", "node.register", "register.catalog", "catalog_bytes=%u fragments=%u",
                  static_cast<unsigned>(g_reg_catalog_len), g_reg_frag_total);
    setLed(statusled::white);

    // ----- Modbus sobre SoftwareSerial, parámetros del config -----
    modbus_uart.begin(g_cfg.baudrate,
                      swserialConfig(g_cfg.parity, g_cfg.stopbits),
                      kRs485RxPin, kRs485TxPin);
    delay(400);  // margen para que el ISR de SoftwareSerial se estabilice

    // ----- Sampler dirigido por el config -----
    writecmd::begin();
    rawmodbus::begin();
    sampler.begin(&modbus, &g_cfg);
    diag::log("INFO", "node.init", "init.modbus", "reads=%u transactions_per_cycle=%u\n", g_cfg.total_reads, sampler.groupCount());

    // ----- Capa mesh -----
    mesh.begin(g_cfg.node_id, g_cfg.beacon_timeout_ms, g_cfg.parent_min_rssi,
               g_cfg.parent_hysteresis_db, g_cfg.parent_missed_frames, g_cfg.relay_enabled);

    // ----- LoRa sobre Serial1 -----
    diag::log("INFO", "node.init", "init.lora_starting", "");
    startLora();
    g_lora_start_attempt_ms = millis();
    // ----- NB-IoT en segundo plano (tarea del nucleo 0) -----
    // El rol lo decide node.type del config en runtime: un mismo binario
    // sirve de nodo o de supernodo según el JSON embebido.
    if (g_cfg.super_node) {
        char identity_uid[13]; deviceid::text(deviceid::own().uid,6,identity_uid);
        snprintf(g_client_id, sizeof(g_client_id), "ml-node-%s",
                 identity_uid);
        NbiotService::Config nbcfg;
        nbcfg.uart        = &Serial2;
        nbcfg.rx_pin      = kNbiotRxPin;
        nbcfg.tx_pin      = kNbiotTxPin;
        nbcfg.baudrate    = kNbiotBaud;
        nbcfg.apn         = g_cfg.apn;
        nbcfg.user        = g_cfg.apn_user;
        nbcfg.pass        = g_cfg.apn_pass;
        nbcfg.broker      = g_cfg.broker;
        nbcfg.port        = g_cfg.port;
        nbcfg.tls         = g_cfg.tls;
        nbcfg.client_id   = g_client_id;
        nbcfg.topic_batch = nullptr;

        nbcfg.topic_commands = nullptr;
        g_led_nb_started = nbsvc.begin(nbcfg);
        if (g_led_nb_started) {
            diag::log("INFO", "node.init", "init.nb_iot_service_started", "core=0 blocking=false");
        } else {
            diag::log("ERROR", "node.init", "init.nb_iot_service_start_failed", "");
        }
    } else {
        diag::log("INFO", "node.init", "init.nb_iot_disabled", "node_type=node");
    }

    if (!rak::approved() || rak::busy()) {
        diag::log("ERROR", "node.init", "init.radio_requires_onboarding", "version=%s state=%s usb_required=true",
                  rak::version(), rak::stateName(rak::classify(rak::version())));
        setLed(0x200000);
        return;
    }

    if (g_lora_ready) {
        setLed(statusled::blue);
        diag::log("INFO", "node.init", "init.ready", "mesh_available=true");
    } else {
        setLed(0x200000);
        diag::log("ERROR", "node.init", "init.status", "ready=false active_channels=0");
    }
}

void loop() {
    // Comisionamiento por USB: se atiende siempre, opere el nodo o no.
    commission::poll();
    rak::tick();
    if (rak::busy()) { setLed(0x180018); delay(1); return; }
    if (g_maintenance_restart_ms && static_cast<int32_t>(millis() - g_maintenance_restart_ms) >= 0) {
        ESP.restart();
        return;
    }

    // Ventanas de prueba, las dos fuera del bloque que exige radio lista, a
    // propósito. Un config o una imagen que impidan inicializar la radio son
    // justamente los que hay que revertir, y ahí g_lora_ready es false.
    if (!g_gateway_recovery_blocked) {
        trialTick(millis());
        fwTrialTick(millis());
        pendingTick();
    }

    // Sin config válido: LED rojo fijo, recordatorio periódico en
    // el log (con el motivo: ausente o inválido) y nada más que hacer.
    if (!g_configured) {
        const uint32_t wait_now = millis();
        static uint32_t last_log_ms   = 0;
        if (g_replacement_radio_ready) {
            lora.poll();
            if (g_replacement_radio.tick(lora, replacementMonotonicMs(), g_cfg.parent_min_rssi)) ESP.restart();
        }

        if (wait_now - last_log_ms >= 5000) {
            last_log_ms = wait_now;
            diag::log("ERROR", "node.config", "config.status", "state=%s error=%s waiting_for=CFG.PUT\n", g_cfg_missing ? "missing" : "invalid", g_cfg_err);
        }
        setLed(statusled::red);
        delay(20);
        return;
    }

    if(configCellularActive()) cfgReadTick(millis());
    else if(g_config_path_count) { g_config_path_count=0; cfgReadRelease(); cfgota::reset(); }
    independentTick(millis());
    fwnet::tick(millis());
    lora.setFirmwareOnly(fwnet::firmwareOnly());
    lora.setRootBeaconRelay(g_registered && g_cfg.relay_enabled && mesh.hasParent() &&
                            mesh.parentId() == protocol::kAddrGateway && !fwnet::firmwareOnly());
    observeFirmwareRadioBudget();
    writeTick();
    rawTick();
    catalogRelayTick(millis());

    static uint32_t last_lora_ms = 0;
    static bool     first_loop   = true;
    const uint32_t now = millis();

    if (first_loop) {
        // El primer disparo LoRa es inmediato.
        last_lora_ms = now - g_cfg.send_interval_ms;
        first_loop   = false;
    }

    // La captura tiene precisión de segundos. Se separa de la respuesta sin retrasar el muestreo periódico.
    constexpr uint32_t kCaptureResolutionMs = 1000;
    const bool check_write = g_sample_after_write && now - g_write_reply_ms >= kCaptureResolutionMs;
    if ((check_write || now - last_lora_ms >= g_cfg.send_interval_ms) && fireLora()) {
        const uint32_t finished_ms = millis();
        if (finished_ms - g_write_reply_ms >= kCaptureResolutionMs) g_sample_after_write = false;
        // Si vence el intervalo durante la lectura, la misma muestra cubre ambos turnos.
        if (finished_ms - last_lora_ms >= g_cfg.send_interval_ms) last_lora_ms = finished_ms;
    }

    // Recepción, reconciliación y mantenimiento mesh en cada vuelta.
    if (g_lora_ready) lora.poll();
    collectRadioBoots();
    if (g_lora_ready) {
        processLoraRx();
        processGatewayRecoveryRadio();
        processReplacementRelay();
        processAckTimeouts();
        const uint32_t register_now = millis();
        const bool recovery_open = !g_registered && !g_reg_tx_pending && g_reg_recovery &&
            g_cfg.relay_enabled && g_reg_parent == protocol::kAddrGateway &&
            int32_t(register_now - g_reg_next_ms) >= 0 && lora.openDirectRecovery(register_now);
        if (!g_registered && !g_reg_tx_pending && (recovery_open || lora.directRegisterBackoffDue(register_now))) {
            registrationTick(register_now);
        }

        // Emisión diferida de la oferta de custodia (jitter fino).
        routeRequestTick(now);
        offerTick(now);

        // Mantenimiento a 1 Hz: caducidades, fallback y batches. La hora
        // se toma FRESCA aquí: los eventos procesados arriba (beacons,
        // ACKs) llevan sellos posteriores al now del inicio del loop y
        // compararlos contra una hora vieja producía caducidades falsas.
        static uint32_t last_tick_ms = 0;
        if (now - last_tick_ms >= 1000) {
            last_tick_ms = now;
            const uint32_t tnow = millis();
            const bool had_parent = mesh.hasParent();
            mesh.tick(tnow);
            if (had_parent && !mesh.hasParent()) {
                g_led_lora.lost();
                diag::log("WARNING", "node.mesh", "mesh.parent_lost", "reason=beacon_silence");
            }
            registrationTick(tnow);
            snClientTick(tnow);
            if (!g_maintenance_restart_ms) outboxDrainTick(tnow);
            heartbeatTick(tnow);
            radioHealthTick(tnow);
            collectRadioBoots();
            dateRadioBootObservations();
            nodeHealthTick(tnow);
            if (cfgota::expireIfIdle(tnow)) {
                diag::log("INFO", "node.config", "config.transfer_abandoned", "reason=inactivity");
            }
            if(!configCellularActive()) cfgReadTick(tnow);
            quietTick(tnow);
            fwbcast::expireIfIdle(tnow);
            fwResultTick(tnow);
        }

        // Re-emisión de beacon pendiente (jitter vencido). Solo con padre
        // válido: un huérfano no debe anunciarse (un eco con hop 255
        // podría ser adoptado y desquiciar las distancias del árbol).
        uint16_t echo_seq;
        uint8_t  echo_ttl;
        uint32_t echo_epoch;
        uint32_t echo_sec_ts;
        if (mesh.echoDue(now, echo_seq, echo_ttl, echo_epoch, echo_sec_ts)) {
            // En un enlace lento el primer catálogo tiene turno antes de invitar
            // a los hijos. En recuperación se ofrece la ruta aunque falte el WELCOME propio.
            const bool enrolling = !g_registered && !g_reg_recovery && g_reg_catalog_len &&
                lora.frameAirtimeMs(protocol::kOverhead + protocol::kMaxPayload) > 1000;
            if (mesh.hasParent() && (!enrolling || lora.relayRegisterWindow.downstreamTurn(echo_seq))) {
                auto result = lora.sendBeaconEcho(echo_seq, mesh.ownHop(), mesh.parentId(), echo_ttl, echo_epoch, echo_sec_ts,
                                                  mesh.echoOrigin());
                if (result == LoraP2P::Status::OK) {
                    g_echoes++;
                    diag::log("DEBUG", "node.mesh", "mesh.beacon_echo", "seq=%u own_hop=%u ttl=%u echoes=%lu\n", echo_seq, mesh.ownHop(), echo_ttl, static_cast<unsigned long>(g_echoes));
                } else {
                    diag::log("DEBUG", "node.mesh", "mesh.beacon_echo_rejected", "seq=%u result=%s", echo_seq, LoraP2P::statusToString(result));
                }
            }
        }
    }

    statusLedTick(millis());
    delay(20);
}

namespace {
#include "catalog_relay.h"
}
