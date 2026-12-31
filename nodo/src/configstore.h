// ModuLinkr, almacén del config.json en LittleFS
//
// Fase 2 del comisionamiento: el config vive como archivo /config.json en
// la partición de datos de la flash (la spiffs de la tabla por defecto del
// m5stack-atom, montada con LittleFS). Sobrevive a reinicios y a
// reflasheos de firmware; solo lo cambia el protocolo de comisionamiento
// por USB (commission.h) o un borrado de flash completo.
//
// La escritura es atómica a nivel de archivo: se escribe a /config.tmp y
// se renombra sobre /config.json, de modo que un corte de alimentación a
// mitad de escritura deja el config anterior intacto.

#pragma once

#include <array>
#include <cstddef>
#include <cstdint>   // uint32_t, la hora de la escritura aplazada

namespace configstore {

// Monta LittleFS (formatea la partición la primera vez). false si la
// partición no monta ni tras formatear: sin flash de datos utilizable.
bool begin();

// true si existe /config.json.
bool exists();

// Lee /config.json completo. Devuelve un buffer de heap NUL-terminado
// (liberar con free()) y deja la longitud en `len`. nullptr si no existe
// o la lectura falla.
char* read(size_t& len);

bool gatewayRecoveryWritable();
const char* applyGatewayRecoveryKey(const std::array<uint8_t, 16>& expected,
                                    const std::array<uint8_t, 16>& candidate);

enum class ReplacementState : uint8_t { None, Held, Blocked };
struct ReplacementReceipt {
    char operation_id[33] = {};
    char config_hash[65] = {};
    uint8_t origin = 0;
};

// Solo None permite arrancar con el archivo operativo.
ReplacementState replacementState();
// El llamante valida primero el JSON completo con cfg::load().
const char* saveHeldReplacement(const char* text, size_t len, const ReplacementReceipt& receipt);
// Lee los bytes originales. Se libera el buffer con free().
char* readHeldReplacement(size_t& len, ReplacementReceipt& receipt);
// Solo se llama después de verificar la firma y el alcance de la orden de aplicación.
const char* releaseVerifiedReplacement(const ReplacementReceipt& receipt);
bool releasedReplacementReceipt(ReplacementReceipt& receipt);

enum class UsbState : uint8_t { None, Preparing, Saved, Confirmed, Restoring, Reverted, Unconfirmed };
struct UsbReceipt {
    char operation_id[33] = {};
    char config_hash[65] = {};
    uint8_t origin = 0;
    UsbState state = UsbState::None;
    char reason[32] = {};
};

const UsbReceipt& usbReceipt();
bool receiptAvailable();
bool awaitingUsbConfirmation();
bool usbBackupPending();
bool usbBackupNeedsRecovery();
char* readUsbBackup(const char* operation_id, const char* sha256, size_t& len);
bool acknowledgeUsbBackup(const char* operation_id, const char* sha256);

enum class RemoteBackupState : uint8_t { Unknown, Pending, Confirmed, Reverted, Failed, Delivered };
struct RemoteBackupReceipt {
    uint8_t operation[16] = {};
    uint8_t digest[32] = {};
    uint8_t deployment[6] = {};
    uint8_t origin = 0;
    RemoteBackupState state = RemoteBackupState::Unknown;
    uint8_t radio = 0;
    uint32_t boot_id = 0;
};
constexpr size_t kMaxRemoteBackupBytes = 32 * 144 - (12 + 16 + 1 + 4 + 32);
const char* saveRemoteCandidate(const char* text, size_t len, const uint8_t* operation,
                                const uint8_t* deployment, uint8_t origin, bool radio, uint32_t apply_at, bool& guarded);
bool remotePending();
bool awaitingRemoteConfirmation();
bool hasConfirmedRemoteBackup();
const char* applyRemotePending(bool& guarded);
RemoteBackupReceipt remoteBackup(const uint8_t* operation, const uint8_t* deployment, uint8_t origin);
char* readRemoteBackup(const uint8_t* operation, size_t& len);
bool acknowledgeRemoteBackup(const uint8_t* operation, uint8_t origin);

// La ausencia de recibo corresponde a la escritura por red o al cliente USB sin seguimiento.
const char* saveCandidate(const char* text, size_t len, const UsbReceipt* receipt, bool& has_backup);
bool remove();
bool trialPending();
bool confirmTrial(uint32_t boot_id = 0);
bool revertTrial(const char* reason);
// Registra un primer aprovisionamiento ilegible cuando todavía no existe copia anterior.
void failUsbTrial(const char* reason);

// ----- Escritura aplazada (v3.9, frame-format.md §17.7) -----
//
// Un config que se guarda sin aplicar, con la hora a la que aplicarlo. Existe
// para poder cambiar los parámetros de red de toda la malla: repartir el
// config nuevo lleva minutos, y si cada nodo lo aplicara al recibirlo, los
// primeros saltarían a unos parámetros con los que el gateway todavía no
// habla, no conseguirían registrarse y su ventana de prueba los revertiría
// antes de que les llegara el turno a los últimos. Separando el reparto del
// salto, todos cambian a la vez.
//
// NO es un cuarto estado de la configuración. Al llegar la hora se ejecuta la
// misma secuencia de siempre (backup, marca de prueba, escritura, reinicio),
// sin una sola diferencia: esto es una escritura aplazada y nada más. Por eso
// el único añadido al protocolo es un campo con la hora, donde el cero
// significa "ahora" y reproduce el comportamiento anterior.

// Guarda el texto como pendiente y anota cuándo aplicarlo. Reemplaza a
// cualquier otro pendiente: el último manda.
bool writePending(const char* text, size_t len, uint32_t apply_at);

// Hora de aplicación del pendiente, o 0 si no hay ninguno.
uint32_t pendingAt();

// Lee el texto pendiente. Mismo contrato que read(): buffer de heap que
// libera quien llama, o nullptr.
char* readPending(size_t& len);

// Descarta el pendiente. Se llama al aplicarlo y al reemplazarlo.
void clearPending();

}  // namespace configstore
