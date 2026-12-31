// ModuLinkr, almacén del config.json en LittleFS (implementación)

#include "configstore.h"
#include "stored_config_upgrade.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_partition.h>
#include <mbedtls/md.h>
#include <nvs.h>
#include <cstring>

#include <cstdlib>
#include <memory>

namespace configstore {

namespace {
constexpr const char* kPath      = "/config.json";
constexpr const char* kTmpPath   = "/config.tmp";
constexpr const char* kRecoveryTmp = "/config.recovery.tmp";
constexpr const char* kPrevPath  = "/config.prev.json";
constexpr const char* kTrialPath = "/config.trial";
constexpr const char* kReplacementPath = "/config.replacement";
constexpr const char* kReplacementTmp = "/config.replacement.tmp";
constexpr const char* kReplacementReleaseTmp = "/config.release.tmp";
constexpr char kReplacementMagic[] = "MLRPL001";
constexpr size_t kMaxReplacementBytes = 16384;
constexpr char kReplacementNamespace[] = "ml-cfg-hold";
constexpr char kReplacementLatchKey[] = "held-v1";
constexpr uint8_t kReplacementLatchValue = 1;
constexpr char kReplacementReleaseKey[] = "release-v1";
constexpr char kReleasePendingMagic[] = "MLRLS001";
constexpr char kReleaseAppliedMagic[] = "MLRLS002";
// Escritura aplazada (v3.9): el texto y, en un archivo aparte, la hora a la
// que aplicarlo. Separados a propósito: la hora se lee una vez al arrancar y
// se guarda en RAM, así que preguntar si hay algo pendiente no cuesta ni un
// acceso a flash, y eso se pregunta en cada tick de un segundo.
constexpr const char* kPendPath  = "/config.next.json";
constexpr const char* kPendTmp   = "/config.next.tmp";
constexpr const char* kPendAtPath = "/config.next.at";

// Hora del pendiente, en RAM. Se carga en begin() y solo cambia cuando lo
// cambia este mismo archivo, así que consultarla no necesita tocar la flash.
uint32_t g_pending_at = 0;

// Copia byte a byte de un archivo a otro, con renombrado atómico sobre el
// destino. Devuelve false si el origen no existe o la copia queda corta.
bool copyFile(const char* from, const char* to) {
    File src = LittleFS.open(from, "r");
    if (!src) return false;
    const size_t n = src.size();
    if (n == 0) { src.close(); return false; }

    File dst = LittleFS.open(kTmpPath, "w");
    if (!dst) { src.close(); return false; }

    uint8_t chunk[256];
    size_t written = 0;
    while (written < n) {
        const size_t got = src.read(chunk, sizeof(chunk));
        if (got == 0) break;
        written += dst.write(chunk, got);
    }
    src.close();
    dst.close();

    if (written != n) {
        LittleFS.remove(kTmpPath);
        return false;
    }
    return LittleFS.rename(kTmpPath, to);
}

constexpr const char* kRemoteSnapshots[] = {
    "/config.remote.0", "/config.remote.1", "/config.remote.2", "/config.remote.3",
};
constexpr int kRemoteSlots = sizeof(kRemoteSnapshots) / sizeof(kRemoteSnapshots[0]);
constexpr size_t kRemoteDelivered = 16;
constexpr const char* kRemoteTmp = "/config.remote.tmp";

enum class RemotePhase : uint8_t { Empty, Scheduling, Scheduled, Preparing, Pending, Restoring,
                                  Confirmed, Reverted, Failed, Delivered };
struct RemoteSlot {
    RemoteBackupReceipt receipt;
    RemotePhase phase = RemotePhase::Empty;
    uint32_t sequence = 0;
};
struct LegacyTrialRecord {
    uint8_t pending = 0;
    UsbReceipt receipt;
};
struct RemoteTrialRecord : LegacyTrialRecord {
    RemoteSlot remote[kRemoteSlots];
    RemoteBackupReceipt delivered[kRemoteDelivered];
};
struct TrialRecord : RemoteTrialRecord {
    uint8_t usb_backup_ack = 0;
    UsbReceipt usb_backup_before_repair;
};
static_assert(sizeof(TrialRecord) > sizeof(RemoteTrialRecord), "The USB acknowledgement has its own record version");
constexpr char kTrialTmp[] = "/config.trial.tmp";
TrialRecord current;
bool record_ready = false;
bool mounted = false;

bool nonzeroOperation(const uint8_t* operation) {
    if (!operation) return false;
    uint8_t combined = 0;
    for (size_t i = 0; i < sizeof(RemoteBackupReceipt::operation); ++i) combined |= operation[i];
    return combined != 0;
}

int remoteIndex(const uint8_t* operation) {
    if (!nonzeroOperation(operation)) return -1;
    for (int i = 0; i < kRemoteSlots; ++i) {
        if (current.remote[i].phase != RemotePhase::Empty &&
                !memcmp(current.remote[i].receipt.operation, operation, sizeof(RemoteBackupReceipt::operation))) return i;
    }
    return -1;
}

const RemoteBackupReceipt* deliveredReceipt(const uint8_t* operation) {
    if (!nonzeroOperation(operation)) return nullptr;
    for (const auto& receipt : current.delivered) {
        if (receipt.state == RemoteBackupState::Delivered &&
                !memcmp(receipt.operation, operation, sizeof(receipt.operation))) return &receipt;
    }
    return nullptr;
}

int oldestConfirmed(const uint8_t* deployment, uint8_t origin) {
    int result = -1;
    for (int i = 0; i < kRemoteSlots; ++i) {
        const auto& slot = current.remote[i];
        if (slot.phase == RemotePhase::Confirmed && slot.receipt.origin == origin &&
                !memcmp(slot.receipt.deployment, deployment, sizeof(slot.receipt.deployment)) &&
                (result < 0 || slot.sequence < current.remote[result].sequence)) result = i;
    }
    return result;
}

int remoteWorking() {
    for (int i = 0; i < kRemoteSlots; ++i) {
        const auto phase = current.remote[i].phase;
        if (phase >= RemotePhase::Scheduling && phase <= RemotePhase::Restoring) return i;
    }
    return -1;
}

RemoteBackupState backupState(RemotePhase phase) {
    switch (phase) {
        case RemotePhase::Empty: return RemoteBackupState::Unknown;
        case RemotePhase::Confirmed: return RemoteBackupState::Confirmed;
        case RemotePhase::Reverted: return RemoteBackupState::Reverted;
        case RemotePhase::Failed: return RemoteBackupState::Failed;
        case RemotePhase::Delivered: return RemoteBackupState::Delivered;
        default: return RemoteBackupState::Pending;
    }
}

enum class ReplacementLatch { Clear, Held, Unknown };
ReplacementLatch replacement_latch = ReplacementLatch::Unknown;
enum class ReplacementRelease { None, Pending, Applied, Unknown };
ReplacementRelease replacement_release = ReplacementRelease::Unknown;
ReplacementReceipt release_receipt;

ReplacementLatch readReplacementLatch() {
    nvs_handle_t handle;
    esp_err_t result = nvs_open(kReplacementNamespace, NVS_READONLY, &handle);
    uint8_t value = 0;
    if (result == ESP_OK) {
        result = nvs_get_u8(handle, kReplacementLatchKey, &value);
        nvs_close(handle);
    }
    if (result == ESP_ERR_NVS_NOT_FOUND) return ReplacementLatch::Clear;
    return result == ESP_OK && value == kReplacementLatchValue ? ReplacementLatch::Held : ReplacementLatch::Unknown;
}

bool armReplacementLatch() {
    replacement_latch = ReplacementLatch::Unknown;
    g_pending_at = 0;
    nvs_handle_t handle;
    if (nvs_open(kReplacementNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    // Se retira el recibo anterior antes de que pueda existir un pestillo de otra operación.
    const bool previous_retired = replacement_release == ReplacementRelease::None ||
        (replacement_release == ReplacementRelease::Applied &&
         nvs_erase_key(handle, kReplacementReleaseKey) == ESP_OK && nvs_commit(handle) == ESP_OK);
    const bool saved = previous_retired &&
        nvs_set_u8(handle, kReplacementLatchKey, kReplacementLatchValue) == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (saved) {
        replacement_latch = ReplacementLatch::Held;
        replacement_release = ReplacementRelease::None;
        release_receipt = {};
    }
    return saved;
}

bool replacementFilesExist() {
    return LittleFS.exists(kReplacementPath) || LittleFS.exists(kReplacementTmp) ||
        LittleFS.exists(kReplacementReleaseTmp);
}

bool replacementBlocksActive() {
    return !mounted || replacement_latch != ReplacementLatch::Clear ||
        replacement_release == ReplacementRelease::Pending || replacement_release == ReplacementRelease::Unknown ||
        replacementFilesExist();
}

bool storeRecord(const TrialRecord& next) {
    File f = LittleFS.open(kTrialTmp, "w");
    if (!f) return false;
    const bool complete = f.write(reinterpret_cast<const uint8_t*>(&next), sizeof(next)) == sizeof(next);
    f.close();
    if (!complete || !LittleFS.rename(kTrialTmp, kTrialPath)) {
        LittleFS.remove(kTrialTmp);
        return false;
    }
    current = next;
    record_ready = true;
    return true;
}

bool validReceipt(const UsbReceipt& receipt) {
    if (receipt.state > UsbState::Unconfirmed || receipt.operation_id[32] || receipt.config_hash[64]
            || receipt.reason[sizeof(receipt.reason) - 1]) return false;
    if (receipt.state == UsbState::None)
        return !receipt.origin && !receipt.operation_id[0] && !receipt.config_hash[0] && !receipt.reason[0];
    const char hex[] = "0123456789abcdef";
    const char reason_chars[] = "abcdefghijklmnopqrstuvwxyz_";
    return receipt.origin > 0 && receipt.origin < 255 && strspn(receipt.operation_id, hex) == 32
        && strspn(receipt.config_hash, hex) == 64 && strspn(receipt.reason, reason_chars) == strlen(receipt.reason);
}

bool readRecord() {
    current = TrialRecord{};
    if (!LittleFS.exists(kTrialPath)) return storeRecord(current);
    File f = LittleFS.open(kTrialPath, "r");
    if (!f) return false;
    if (f.size() == 1) {
        const int flag = f.read();
        current.pending = flag == '1';
        return flag == '1' || flag == '0';
    }
    TrialRecord stored;
    const auto length = f.size();
    if (length == sizeof(LegacyTrialRecord)) {
        auto& legacy = static_cast<LegacyTrialRecord&>(stored);
        if (f.read(reinterpret_cast<uint8_t*>(&legacy), sizeof(legacy)) != sizeof(legacy)) return false;
    } else if (length == sizeof(RemoteTrialRecord)) {
        auto& remote = static_cast<RemoteTrialRecord&>(stored);
        if (f.read(reinterpret_cast<uint8_t*>(&remote), sizeof(remote)) != sizeof(remote)) return false;
    } else if (length != sizeof(stored) || f.read(reinterpret_cast<uint8_t*>(&stored), sizeof(stored)) != sizeof(stored)) {
        return false;
    }
    if (stored.pending > 1 || stored.usb_backup_ack > 1 || !validReceipt(stored.receipt) ||
            !validReceipt(stored.usb_backup_before_repair)) return false;
    if (stored.usb_backup_before_repair.state != UsbState::None &&
            (stored.usb_backup_before_repair.state != UsbState::Confirmed || stored.receipt.state != UsbState::Preparing))
        return false;
    unsigned working = 0;
    for (const auto& entry : stored.remote) {
        if (entry.phase > RemotePhase::Delivered || entry.receipt.state != RemoteBackupState::Unknown || entry.receipt.radio > 1 ||
            (entry.phase != RemotePhase::Empty && (!entry.sequence || !nonzeroOperation(entry.receipt.operation) ||
                  !entry.receipt.origin || entry.receipt.origin == 255))) return false;
        if (entry.phase >= RemotePhase::Scheduling && entry.phase <= RemotePhase::Restoring) ++working;
    }
    if (working > 1) return false;
    for (const auto& delivered : stored.delivered) {
        if (delivered.state != RemoteBackupState::Unknown && (delivered.state != RemoteBackupState::Delivered ||
                delivered.radio > 1 || !delivered.origin || delivered.origin == 255 ||
                !delivered.boot_id || !nonzeroOperation(delivered.operation))) return false;
    }
    current = stored;
    return true;
}

void setOutcome(UsbReceipt& receipt, UsbState state, const char* reason) {
    receipt.state = state;
    snprintf(receipt.reason, sizeof(receipt.reason), "%s", reason);
}

bool digestMatches(const char* expected, const uint8_t digest[32]) {
    const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < 32; ++i)
        if (expected[2*i] != hex[digest[i] >> 4] || expected[2*i+1] != hex[digest[i] & 15]) return false;
    return true;
}

bool sha256(const void* bytes, size_t len, uint8_t digest[32]) {
    const auto* alg = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return alg && mbedtls_md(alg, static_cast<const uint8_t*>(bytes), len, digest) == 0;
}

bool fileDigest(File& f, size_t remaining, uint8_t (&digest)[32], char* output = nullptr) {
    uint8_t chunk[256];
    mbedtls_md_context_t md;
    mbedtls_md_init(&md);
    const auto* alg = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    bool ok = remaining && alg && mbedtls_md_setup(&md, alg, 0) == 0 && mbedtls_md_starts(&md) == 0;
    while (ok && remaining) {
        const size_t count = f.read(chunk, remaining < sizeof(chunk) ? remaining : sizeof(chunk));
        ok = count && count <= remaining && mbedtls_md_update(&md, chunk, count) == 0;
        if (!ok) break;
        if (output) {
            memcpy(output, chunk, count);
            output += count;
        }
        remaining -= count;
    }
    ok = ok && mbedtls_md_finish(&md, digest) == 0;
    mbedtls_md_free(&md);
    return ok;
}

bool matchesContents(File& f, size_t remaining, const char* expected, char* output = nullptr) {
    uint8_t digest[32];
    return fileDigest(f, remaining, digest, output) && digestMatches(expected, digest);
}

bool matchesFile(const char* path, const char* expected) {
    File f = LittleFS.open(path, "r");
    return f && matchesContents(f, f.size(), expected);
}

constexpr const char* kUsbSnapshot = "/config.usb.json";

struct UsbBackupFile {
    const char* path = nullptr;
    bool checked = true;
};

UsbBackupFile usbBackupFile() {
    const auto* expected = current.receipt.config_hash;
    UsbBackupFile result;
    const auto check = [&](const char* path) {
        if (!LittleFS.exists(path)) return false;
        File file = LittleFS.open(path, "r");
        uint8_t digest[32];
        if (!file || (file.size() && !fileDigest(file, file.size(), digest))) {
            result.checked = false;
            return false;
        }
        if (!file.size() || !digestMatches(expected, digest)) return false;
        result.path = path;
        return true;
    };
    if (check(kUsbSnapshot) || check(kPath) || check(kPrevPath)) return result;
    for (const auto* snapshot : kRemoteSnapshots) {
        if (check(snapshot)) return result;
    }
    return result;
}

// La reversión y los turnos de entrega remota pueden reutilizar sus archivos.
bool preserveUsbBackup() {
    if (!usbBackupPending()) return true;
    const auto* source = usbBackupFile().path;
    if (!source) return false;
    if (source == kUsbSnapshot) return true;
    return copyFile(source, kUsbSnapshot) && matchesFile(kUsbSnapshot, current.receipt.config_hash);
}

bool usbBackupReceiptMatches(const char* operation_id, const char* sha256) {
    return record_ready && !replacementBlocksActive() && current.receipt.state == UsbState::Confirmed &&
        operation_id && sha256 && !strcmp(current.receipt.operation_id, operation_id) &&
        !strcmp(current.receipt.config_hash, sha256);
}

void removeRemoteSnapshot(int index) {
    const auto* path = kRemoteSnapshots[index];
    if (!LittleFS.exists(path)) return;
    if (usbBackupPending()) {
        const auto backup = usbBackupFile();
        if (!backup.checked || backup.path == path) return;
    }
    LittleFS.remove(path);
}

void remoteDigestHex(const RemoteBackupReceipt& receipt, char (&hex)[65]) {
    constexpr char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < sizeof(receipt.digest); ++i) {
        hex[2 * i] = digits[receipt.digest[i] >> 4];
        hex[2 * i + 1] = digits[receipt.digest[i] & 15];
    }
    hex[64] = '\0';
}

bool remoteMatches(const char* path, const RemoteBackupReceipt& receipt) {
    char digest[65];
    remoteDigestHex(receipt, digest);
    return matchesFile(path, digest);
}

char* readRemoteSnapshot(int index, size_t& len) {
    len = 0;
    File file = LittleFS.open(kRemoteSnapshots[index], "r");
    if (!file || !file.size() || file.size() > kMaxRemoteBackupBytes) return nullptr;
    const size_t size = file.size();
    auto* buffer = static_cast<char*>(malloc(size + 1));
    if (!buffer) return nullptr;
    char digest[65];
    remoteDigestHex(current.remote[index].receipt, digest);
    if (!matchesContents(file, size, digest, buffer)) {
        free(buffer);
        return nullptr;
    }
    buffer[size] = '\0';
    len = size;
    return buffer;
}

bool finishRemoteSlot(int index, RemotePhase phase) {
    TrialRecord next = current;
    next.remote[index].phase = phase;
    if (!storeRecord(next)) return false;
    if (phase == RemotePhase::Delivered || phase == RemotePhase::Failed || phase == RemotePhase::Reverted)
        removeRemoteSnapshot(index);
    return true;
}

struct ReplacementHeader {
    char magic[8], operation_id[32], config_hash[64];
    uint8_t origin, digest[32];
};
static_assert(sizeof(ReplacementHeader) == 137, "Unexpected replacement record format");

bool validReplacementReceipt(const ReplacementReceipt& receipt) {
    constexpr char hex[] = "0123456789abcdef";
    return receipt.origin > 0 && receipt.origin < 255 &&
        receipt.operation_id[32] == '\0' && receipt.config_hash[64] == '\0' &&
        strspn(receipt.operation_id, hex) == 32 && strspn(receipt.config_hash, hex) == 64;
}

bool sameReplacementReceipt(const ReplacementReceipt& left, const ReplacementReceipt& right) {
    return left.origin == right.origin && !strcmp(left.operation_id, right.operation_id) &&
        !strcmp(left.config_hash, right.config_hash);
}

bool encodeReplacementRecord(const char* magic, const ReplacementReceipt& receipt, ReplacementHeader& header) {
    memcpy(header.magic, magic, sizeof(header.magic));
    memcpy(header.operation_id, receipt.operation_id, sizeof(header.operation_id));
    memcpy(header.config_hash, receipt.config_hash, sizeof(header.config_hash));
    header.origin = receipt.origin;
    return sha256(&header, offsetof(ReplacementHeader, digest), header.digest);
}

bool decodeReplacementRecord(const ReplacementHeader& header, const char* magic, ReplacementReceipt& receipt) {
    uint8_t expected[32];
    if (memcmp(header.magic, magic, sizeof(header.magic)) ||
            !sha256(&header, offsetof(ReplacementHeader, digest), expected) ||
            memcmp(header.digest, expected, sizeof(expected))) return false;
    ReplacementReceipt stored;
    memcpy(stored.operation_id, header.operation_id, sizeof(header.operation_id));
    memcpy(stored.config_hash, header.config_hash, sizeof(header.config_hash));
    stored.origin = header.origin;
    if (!validReplacementReceipt(stored)) return false;
    receipt = stored;
    return true;
}

bool loadReplacementRecord(const char* path, ReplacementReceipt& receipt, size_t& len, char** payload = nullptr) {
    File f = LittleFS.open(path, "r");
    if (!f || f.size() <= sizeof(ReplacementHeader) ||
            f.size() - sizeof(ReplacementHeader) > kMaxReplacementBytes) return false;
    const size_t size = f.size() - sizeof(ReplacementHeader);
    ReplacementHeader header;
    ReplacementReceipt stored;
    if (f.read(reinterpret_cast<uint8_t*>(&header), sizeof(header)) != sizeof(header) ||
            !decodeReplacementRecord(header, kReplacementMagic, stored)) return false;
    char* bytes = payload ? static_cast<char*>(malloc(size + 1)) : nullptr;
    if ((payload && !bytes) || !matchesContents(f, size, stored.config_hash, bytes)) {
        free(bytes);
        return false;
    }
    if (payload) {
        bytes[size] = '\0';
        *payload = bytes;
    }
    len = size;
    receipt = stored;
    return true;
}

// Escribe y lee la hora del pendiente en flash. Declaradas aquí por lo mismo:
// begin() crea el archivo si falta y carga la copia en RAM.
bool     writePendingAt(uint32_t at);
uint32_t readPendingAt();

ReplacementRelease readReplacementRelease() {
    release_receipt = {};
    nvs_handle_t handle;
    esp_err_t result = nvs_open(kReplacementNamespace, NVS_READONLY, &handle);
    ReplacementHeader header;
    size_t size = sizeof(header);
    if (result == ESP_OK) {
        result = nvs_get_blob(handle, kReplacementReleaseKey, &header, &size);
        nvs_close(handle);
    }
    if (result == ESP_ERR_NVS_NOT_FOUND) return ReplacementRelease::None;
    if (result != ESP_OK || size != sizeof(header)) return ReplacementRelease::Unknown;
    if (decodeReplacementRecord(header, kReleasePendingMagic, release_receipt)) return ReplacementRelease::Pending;
    if (decodeReplacementRecord(header, kReleaseAppliedMagic, release_receipt)) return ReplacementRelease::Applied;
    return ReplacementRelease::Unknown;
}

bool storeReplacementRelease(ReplacementRelease phase, const ReplacementReceipt& receipt) {
    ReplacementHeader header;
    const char* magic = phase == ReplacementRelease::Pending ? kReleasePendingMagic : kReleaseAppliedMagic;
    if (!encodeReplacementRecord(magic, receipt, header)) return false;
    replacement_release = ReplacementRelease::Unknown;
    nvs_handle_t handle;
    if (nvs_open(kReplacementNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    const bool saved = nvs_set_blob(handle, kReplacementReleaseKey, &header, sizeof(header)) == ESP_OK &&
        nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (saved) {
        replacement_release = phase;
        release_receipt = receipt;
    }
    return saved;
}

bool clearReleasedLatch() {
    replacement_latch = ReplacementLatch::Unknown;
    nvs_handle_t handle;
    if (nvs_open(kReplacementNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    const bool cleared = nvs_erase_key(handle, kReplacementLatchKey) == ESP_OK && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (cleared) replacement_latch = ReplacementLatch::Clear;
    return cleared;
}

bool installReplacementBytes(const ReplacementReceipt& receipt) {
    const bool active_matches = LittleFS.exists(kPath) && matchesFile(kPath, receipt.config_hash);
    if (!LittleFS.exists(kReplacementPath)) return active_matches;
    char* bytes = nullptr;
    ReplacementReceipt held;
    size_t len;
    if (!loadReplacementRecord(kReplacementPath, held, len, active_matches ? nullptr : &bytes)) return false;
    const bool same = sameReplacementReceipt(held, receipt);
    if (!same || active_matches) {
        free(bytes);
        return same;
    }
    File f = LittleFS.open(kReplacementReleaseTmp, "w");
    if (!f) {
        free(bytes);
        return false;
    }
    const bool complete = f.write(reinterpret_cast<const uint8_t*>(bytes), len) == len;
    free(bytes);
    f.close();
    return complete && matchesFile(kReplacementReleaseTmp, receipt.config_hash) &&
        LittleFS.rename(kReplacementReleaseTmp, kPath) && matchesFile(kPath, receipt.config_hash);
}

bool removeReplacementFile(const char* path) {
    return !LittleFS.exists(path) || LittleFS.remove(path);
}

bool deferredWriteDisabled() {
    File f = LittleFS.open(kPendAtPath, "r");
    uint32_t time;
    return f && f.size() == sizeof(time) && f.read(reinterpret_cast<uint8_t*>(&time), sizeof(time)) == sizeof(time) && !time;
}

bool finishReplacementRelease() {
    if (replacement_latch != ReplacementLatch::Held ||
            (replacement_release != ReplacementRelease::Pending && replacement_release != ReplacementRelease::Applied)) return false;
    const ReplacementReceipt receipt = release_receipt;
    if (replacement_release == ReplacementRelease::Pending) {
        if (!installReplacementBytes(receipt)) return false;
        TrialRecord next;
        memcpy(next.receipt.operation_id, receipt.operation_id, sizeof(receipt.operation_id));
        memcpy(next.receipt.config_hash, receipt.config_hash, sizeof(receipt.config_hash));
        next.receipt.origin = receipt.origin;
        setOutcome(next.receipt, UsbState::Saved, "");
        next.usb_backup_ack = 1;
        // Queda sin efecto la aplicación aplazada que pertenecía al perfil anterior.
        if (!storeRecord(next) || !writePendingAt(0) || !deferredWriteDisabled() ||
                !removeReplacementFile(kReplacementTmp) || !removeReplacementFile(kReplacementReleaseTmp) ||
                !removeReplacementFile(kReplacementPath) ||
                !storeReplacementRelease(ReplacementRelease::Applied, receipt)) return false;
    }
    if (replacementFilesExist() || !matchesFile(kPath, receipt.config_hash) ||
            !LittleFS.exists(kTrialPath) || !readRecord() || current.pending || !deferredWriteDisabled()) return false;
    const auto& usb = current.receipt;
    return usb.state == UsbState::Saved && usb.origin == receipt.origin &&
        !strcmp(usb.operation_id, receipt.operation_id) && !strcmp(usb.config_hash, receipt.config_hash) &&
        clearReleasedLatch();
}

bool storageIsBlank() {
    const auto* partition = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS, "spiffs");
    if (!partition || !partition->size) return false;
    uint8_t block[256];
    for (size_t offset = 0; offset < partition->size; offset += sizeof(block)) {
        const size_t remaining = partition->size - offset;
        const size_t length = remaining < sizeof(block) ? remaining : sizeof(block);
        if (esp_partition_read(partition, offset, block, length) != ESP_OK) return false;
        for (size_t i = 0; i < length; ++i) {
            if (block[i] != 0xFF) return false;
        }
    }
    return true;
}
}  // namespace

bool begin() {
    // Una partición usada puede contener la única copia durable de muestras aceptadas.
    current = {};
    record_ready = false;
    g_pending_at = 0;
    replacement_latch = readReplacementLatch();
    replacement_release = readReplacementRelease();
    mounted = LittleFS.begin(false);
    if (!mounted && replacement_latch == ReplacementLatch::Clear &&
            replacement_release == ReplacementRelease::None && storageIsBlank()) mounted = LittleFS.begin(true);
    if (!mounted) return false;
    if (replacement_latch == ReplacementLatch::Held &&
            (replacement_release == ReplacementRelease::Pending || replacement_release == ReplacementRelease::Applied))
        finishReplacementRelease();
    if (replacementBlocksActive()) return true;

    record_ready = readRecord();
    // Un marcador dañado no impide arrancar con la configuración legible ni repararla por USB.
    if (current.receipt.state == UsbState::Preparing) {
        if (current.usb_backup_before_repair.state == UsbState::Confirmed) {
            TrialRecord next = current;
            if (matchesFile(kPath, next.receipt.config_hash)) setOutcome(next.receipt, UsbState::Saved, "");
            else {
                next.receipt = next.usb_backup_before_repair;
                next.pending = 0;
            }
            next.usb_backup_before_repair = {};
            if (!storeRecord(next)) record_ready = false;
        } else failUsbTrial("save_interrupted");
    }
    else if (current.receipt.state == UsbState::Restoring)
        revertTrial(current.receipt.reason);
    else if (current.pending && !LittleFS.exists(kPrevPath) && current.receipt.state == UsbState::Saved) {
        TrialRecord next = current;
        next.pending = 0;
        setOutcome(next.receipt, UsbState::Unconfirmed, "restore_unconfirmed");
        if (!storeRecord(next)) {
            current = next;
            record_ready = false;
        }
    } else if (current.receipt.state == UsbState::Saved && !matchesFile(kPath, current.receipt.config_hash))
        failUsbTrial("stored_hash_mismatch");

    ReplacementReceipt released;
    if (record_ready && !current.usb_backup_ack && releasedReplacementReceipt(released) &&
            current.receipt.origin == released.origin &&
            !strcmp(current.receipt.operation_id, released.operation_id) &&
            !strcmp(current.receipt.config_hash, released.config_hash)) {
        // El relevo verificado acredita la custodia del mismo perfil antes de liberarlo.
        TrialRecord next = current;
        next.usb_backup_ack = 1;
        storeRecord(next);
    }

    // La hora del pendiente, igual: el archivo existe siempre a partir del
    // primer arranque, con cero cuando no hay nada pendiente. Se lee una vez
    // aquí y a partir de ahí se responde desde RAM.
    if (!LittleFS.exists(kPendAtPath)) writePendingAt(0);
    g_pending_at = readPendingAt();
    const int remote = remoteWorking();
    if (remote >= 0) {
        const auto& slot = current.remote[remote];
        switch (slot.phase) {
            case RemotePhase::Preparing:
                if (remoteMatches(kPath, slot.receipt)) finishRemoteSlot(remote, RemotePhase::Pending);
                else {
                    current.pending = 0;
                    finishRemoteSlot(remote, RemotePhase::Failed);
                }
                break;
            case RemotePhase::Scheduling:
            case RemotePhase::Scheduled:
                if (!g_pending_at || !remoteMatches(kRemoteSnapshots[remote], slot.receipt)) clearPending();
                else if (slot.phase == RemotePhase::Scheduling) finishRemoteSlot(remote, RemotePhase::Scheduled);
                break;
            case RemotePhase::Pending:
                if (!remoteMatches(kPath, slot.receipt) || (current.pending && !LittleFS.exists(kPrevPath))) {
                    current.pending = 0;
                    finishRemoteSlot(remote, RemotePhase::Failed);
                }
                break;
            case RemotePhase::Restoring:
                revertTrial("network_timeout");
                break;
            default: break;
        }
    }
    for (int i = 0; i < kRemoteSlots; ++i) {
        const auto phase = current.remote[i].phase;
        if (phase == RemotePhase::Delivered || phase == RemotePhase::Failed || phase == RemotePhase::Reverted)
            removeRemoteSnapshot(i);
    }
    if (LittleFS.exists(kRemoteTmp)) LittleFS.remove(kRemoteTmp);
    return true;
}

bool exists() {
    return LittleFS.exists(kPath);
}

static char* readStoredConfig(const char* path, size_t& len) {
    len = 0;
    if (replacementBlocksActive()) return nullptr;
    File f = LittleFS.open(path, "r");
    if (!f) return nullptr;
    const size_t n = f.size();
    if (n == 0) { f.close(); return nullptr; }
    char* buf = static_cast<char*>(malloc(n + 1));
    if (buf == nullptr) { f.close(); return nullptr; }
    const size_t got = f.read(reinterpret_cast<uint8_t*>(buf), n);
    f.close();
    if (got != n) { free(buf); return nullptr; }
    buf[n] = '\0';
    len = n;
    return buf;
}

static char* readNormalizedConfig(const char* path, size_t& len) {
    char* bytes = readStoredConfig(path, len);
    if (bytes) storedconfig::normalize(bytes, len);
    return bytes;
}

char* read(size_t& len) {
    return readNormalizedConfig(kPath, len);
}

bool gatewayRecoveryWritable() {
    return mounted && record_ready && !replacementBlocksActive() && !current.pending
        && !awaitingUsbConfirmation() && !usbBackupPending() && remoteWorking() < 0 && !g_pending_at
        && current.usb_backup_before_repair.state != UsbState::Confirmed;
}

const char* applyGatewayRecoveryKey(const std::array<uint8_t, 16>& expected,
                                    const std::array<uint8_t, 16>& candidate) {
    if (!gatewayRecoveryWritable()) return "gateway_recovery_configuration_busy";
    size_t input_length = 0;
    std::unique_ptr<char, decltype(&free)> original(readStoredConfig(kPath, input_length), free);
    JsonDocument doc;
    if (!original || deserializeJson(doc, original.get(), input_length))
        return "gateway_recovery_configuration_unavailable";
    JsonObject security = doc["transport"]["lora"]["security"];
    const char* configured = security["key"] | static_cast<const char*>(nullptr);
    if (!(security["enabled"] | false) || !configured || strlen(configured) != 32 || expected == candidate)
        return "gateway_recovery_configuration_mismatch";
    constexpr char hex[] = "0123456789abcdef";
    char updated[33]{};
    for (size_t digit = 0; digit < 32; ++digit) {
        const unsigned shift = (digit % 2 == 0) ? 4 : 0;
        const char current_hex = hex[(expected[digit / 2] >> shift) & 0x0F];
        const char value = configured[digit];
        const char lowercase = value >= 'A' && value <= 'F' ? static_cast<char>(value + ('a' - 'A')) : value;
        if (lowercase != current_hex) return "gateway_recovery_configuration_mismatch";
        updated[digit] = hex[(candidate[digit / 2] >> shift) & 0x0F];
    }
    if (!security["key"].set(updated)) return "gateway_recovery_configuration_write_failed";

    const auto length = measureJson(doc);
    std::unique_ptr<char, decltype(&free)> bytes(static_cast<char*>(malloc(length + 1)), free);
    uint8_t digest[32];
    if (!bytes || serializeJson(doc, bytes.get(), length + 1) != length || !sha256(bytes.get(), length, digest))
        return "gateway_recovery_configuration_write_failed";
    File file = LittleFS.open(kRecoveryTmp, "w");
    if (!file) return "gateway_recovery_configuration_write_failed";
    const bool complete = file.write(reinterpret_cast<const uint8_t*>(bytes.get()), length) == length;
    file.close();
    File verify = LittleFS.open(kRecoveryTmp, "r");
    uint8_t written[32];
    const bool valid = complete && verify && verify.size() == length && fileDigest(verify, length, written)
        && !memcmp(digest, written, sizeof(digest));
    verify.close();
    if (!valid || !LittleFS.rename(kRecoveryTmp, kPath)) {
        LittleFS.remove(kRecoveryTmp);
        return "gateway_recovery_configuration_write_failed";
    }
    return nullptr;
}

ReplacementState replacementState() {
    if (!replacementBlocksActive()) return ReplacementState::None;
    if (mounted && replacement_latch == ReplacementLatch::Held && replacement_release == ReplacementRelease::None &&
            LittleFS.exists(kReplacementPath)) {
        ReplacementReceipt receipt;
        size_t len;
        return loadReplacementRecord(kReplacementPath, receipt, len) ? ReplacementState::Held : ReplacementState::Blocked;
    }
    return ReplacementState::Blocked;
}

const char* saveHeldReplacement(const char* text, size_t len, const ReplacementReceipt& receipt) {
    if (usbBackupPending()) return "usb_config_backup_pending";
    if (remoteWorking() >= 0) return "remote_backup_operation_pending";
    if (hasConfirmedRemoteBackup()) return "remote_backup_delivery_pending";
    if (!mounted) return "status_unavailable";
    if (!text || !len || len > kMaxReplacementBytes || memchr(text, '\0', len) || !validReplacementReceipt(receipt))
        return "invalid_replacement_record";
    uint8_t digest[32];
    if (!sha256(text, len, digest) || !digestMatches(receipt.config_hash, digest)) return "hash_mismatch";
    if (replacementBlocksActive()) {
        if (replacement_latch != ReplacementLatch::Held || replacement_release != ReplacementRelease::None)
            return "replacement_guard_unavailable";
        const bool committed = LittleFS.exists(kReplacementPath);
        const char* saved = committed ? kReplacementPath : kReplacementTmp;
        ReplacementReceipt previous;
        size_t previous_len;
        if (!loadReplacementRecord(saved, previous, previous_len)) return "replacement_record_unavailable";
        if (previous_len != len || !sameReplacementReceipt(previous, receipt)) return "replacement_record_conflict";
        return committed || LittleFS.rename(kReplacementTmp, kReplacementPath) ? nullptr : "replacement_save_interrupted";
    }
    if (replacement_release == ReplacementRelease::Applied && !strcmp(release_receipt.operation_id, receipt.operation_id))
        return sameReplacementReceipt(release_receipt, receipt) ? "replacement_already_released" : "replacement_record_conflict";
    ReplacementHeader header;
    if (!encodeReplacementRecord(kReplacementMagic, receipt, header)) return "replacement_save_interrupted";
    // La retención queda guardada aunque todavía no exista ninguna entrada en LittleFS.
    if (!armReplacementLatch()) return "replacement_guard_unavailable";
    File f = LittleFS.open(kReplacementTmp, "w");
    if (!f) return "replacement_save_interrupted";
    const bool complete = f.write(reinterpret_cast<const uint8_t*>(&header), sizeof(header)) == sizeof(header) &&
        f.write(reinterpret_cast<const uint8_t*>(text), len) == len;
    f.close();
    ReplacementReceipt checked;
    size_t checked_len;
    // Un temporal incompleto conserva la retención tras reiniciar.
    if (!complete || !loadReplacementRecord(kReplacementTmp, checked, checked_len) || checked_len != len ||
            !sameReplacementReceipt(checked, receipt) ||
            !LittleFS.rename(kReplacementTmp, kReplacementPath)) return "replacement_save_interrupted";
    return nullptr;
}

char* readHeldReplacement(size_t& len, ReplacementReceipt& receipt) {
    receipt = {};
    len = 0;
    char* bytes = nullptr;
    if (!mounted || replacement_latch != ReplacementLatch::Held || replacement_release != ReplacementRelease::None ||
            !loadReplacementRecord(kReplacementPath, receipt, len, &bytes)) return nullptr;
    return bytes;
}

const char* releaseVerifiedReplacement(const ReplacementReceipt& receipt) {
    if (!mounted) return "status_unavailable";
    if (!validReplacementReceipt(receipt)) return "invalid_replacement_record";
    if (replacement_release == ReplacementRelease::Applied && replacement_latch == ReplacementLatch::Clear) {
        ReplacementReceipt applied;
        return releasedReplacementReceipt(applied) && sameReplacementReceipt(applied, receipt)
            ? nullptr : "replacement_release_conflict";
    }
    if (replacement_latch != ReplacementLatch::Held || replacement_release == ReplacementRelease::Unknown)
        return "replacement_guard_unavailable";
    if (replacement_release == ReplacementRelease::None) {
        ReplacementReceipt held;
        size_t len;
        if (!loadReplacementRecord(kReplacementPath, held, len)) return "replacement_record_unavailable";
        if (!sameReplacementReceipt(held, receipt)) return "replacement_record_conflict";
        if (!storeReplacementRelease(ReplacementRelease::Pending, receipt)) return "replacement_release_interrupted";
    }
    if (!sameReplacementReceipt(release_receipt, receipt)) return "replacement_release_conflict";
    return finishReplacementRelease() ? nullptr : "replacement_release_interrupted";
}

bool releasedReplacementReceipt(ReplacementReceipt& receipt) {
    receipt = {};
    if (replacementBlocksActive() || replacement_release != ReplacementRelease::Applied ||
            !matchesFile(kPath, release_receipt.config_hash)) return false;
    receipt = release_receipt;
    return true;
}

const UsbReceipt& usbReceipt() { return current.receipt; }
bool receiptAvailable() { return record_ready; }
bool trialPending() { return current.pending; }
bool awaitingUsbConfirmation() { return current.receipt.state == UsbState::Saved; }
bool usbBackupPending() {
    return record_ready && !replacementBlocksActive() &&
        current.receipt.state == UsbState::Confirmed && !current.usb_backup_ack;
}

bool usbBackupNeedsRecovery() {
    if (!usbBackupPending()) return false;
    const auto backup = usbBackupFile();
    return backup.checked && !backup.path;
}

char* readUsbBackup(const char* operation_id, const char* sha256, size_t& len) {
    len = 0;
    if (!usbBackupReceiptMatches(operation_id, sha256) || !usbBackupPending()) return nullptr;
    const auto* path = usbBackupFile().path;
    if (!path) return nullptr;
    File file = LittleFS.open(path, "r");
    if (!file || !file.size()) return nullptr;
    const size_t size = file.size();
    auto* bytes = static_cast<char*>(malloc(size + 1));
    if (!bytes) return nullptr;
    if (!matchesContents(file, size, sha256, bytes)) {
        free(bytes);
        return nullptr;
    }
    bytes[size] = '\0';
    len = size;
    return bytes;
}

bool acknowledgeUsbBackup(const char* operation_id, const char* sha256) {
    if (!usbBackupReceiptMatches(operation_id, sha256)) return false;
    if (current.usb_backup_ack) return true;
    if (!usbBackupFile().path) return false;
    TrialRecord next = current;
    next.usb_backup_ack = 1;
    if (!storeRecord(next)) return false;
    LittleFS.remove(kUsbSnapshot);
    for (int i = 0; i < kRemoteSlots; ++i) {
        const auto phase = current.remote[i].phase;
        if (phase == RemotePhase::Delivered || phase == RemotePhase::Failed || phase == RemotePhase::Reverted)
            removeRemoteSnapshot(i);
    }
    return true;
}

void failUsbTrial(const char* reason) {
    if (replacementBlocksActive()) return;
    TrialRecord next = current;
    setOutcome(next.receipt, UsbState::Unconfirmed, reason);
    if (!storeRecord(next)) record_ready = false;
}

static const char* saveCandidateInternal(const char* text, size_t len, const UsbReceipt* receipt,
                                         bool& has_backup, int remote) {
    if (!mounted) return "status_unavailable";
    if (replacementBlocksActive()) return "replacement_configuration_held";
    if (!record_ready && !receipt) return "status_unavailable";
    if (current.usb_backup_before_repair.state == UsbState::Confirmed) return "usb_config_backup_recovery_interrupted";
    if (receipt && !strcmp(current.receipt.operation_id, receipt->operation_id)) return "operation_id_used";
    const bool repairing_backup = remote < 0 && receipt && usbBackupNeedsRecovery();
    if (usbBackupPending() && !repairing_backup && (remote < 0 || !preserveUsbBackup())) return "usb_config_backup_pending";
    if (remote < 0 && remoteWorking() >= 0 && (!repairing_backup || !remotePending()))
        return "remote_backup_operation_pending";
    if (remote < 0 && hasConfirmedRemoteBackup()) return "remote_backup_delivery_pending";
    has_backup = exists();
    if (has_backup) {
        if (!record_ready && LittleFS.exists(kPrevPath)) {
            // Si se perdió el marcador, se conserva la copia anterior durante la reparación por USB.
            has_backup = true;
        } else if (current.pending) {
            if (!LittleFS.exists(kPrevPath)) return "backup_failed";
        } else if (awaitingUsbConfirmation()) {
            // En el primer alta todavía no existe una copia confirmada.
            has_backup = false;
        } else if (!copyFile(kPath, kPrevPath)) return "backup_failed";
    }

    File f = LittleFS.open(kTmpPath, "w");
    if (!f) return "flash_write_failed";
    const bool complete = f.write(reinterpret_cast<const uint8_t*>(text), len) == len;
    f.close();
    if (!complete || (receipt && !matchesFile(kTmpPath, receipt->config_hash))) {
        LittleFS.remove(kTmpPath);
        return "flash_write_failed";
    }

    const bool previous_valid = record_ready;
    const LegacyTrialRecord previous = current;
    const uint8_t previous_ack = current.usb_backup_ack;
    TrialRecord next = current;
    next.pending = has_backup;
    if (receipt) {
        if (repairing_backup) next.usb_backup_before_repair = current.receipt;
        next.receipt = *receipt;
        next.usb_backup_ack = 0;
        setOutcome(next.receipt, UsbState::Preparing, "");
    } else if (awaitingUsbConfirmation()) {
        setOutcome(next.receipt, UsbState::Unconfirmed, "config_replaced");
    }
    if (!storeRecord(next)) return "status_write_failed";
    if (!LittleFS.rename(kTmpPath, kPath)) {
        if (previous_valid) {
            static_cast<LegacyTrialRecord&>(next) = previous;
            next.usb_backup_ack = previous_ack;
            next.usb_backup_before_repair = {};
            if (!storeRecord(next)) record_ready = false;
        } else {
            failUsbTrial("flash_write_failed");
        }
        return "flash_write_failed";
    }
    if (remote >= 0) {
        next.remote[remote].phase = RemotePhase::Pending;
        if (!storeRecord(next)) return "remote_backup_save_interrupted";
    }
    if (receipt) {
        setOutcome(next.receipt, UsbState::Saved, "");
        next.usb_backup_before_repair = {};
        if (!storeRecord(next)) {
            // El perfil ya está en flash. La consulta tras reiniciar podrá informar de la interrupción.
            return "save_interrupted";
        }
    }
    return nullptr;
}

const char* saveCandidate(const char* text, size_t len, const UsbReceipt* receipt, bool& guarded) {
    return saveCandidateInternal(text, len, receipt, guarded, -1);
}

namespace {
const char* applyRemoteSnapshot(int index, const char* text, size_t len, bool& guarded) {
    if (current.remote[index].phase != RemotePhase::Preparing &&
            !finishRemoteSlot(index, RemotePhase::Preparing)) return "remote_backup_storage_failed";
    const auto* error = saveCandidateInternal(text, len, nullptr, guarded, index);
    if (error && !strcmp(error, "remote_backup_save_interrupted")) return nullptr;
    if (error) finishRemoteSlot(index, RemotePhase::Failed);
    return error;
}
}  // namespace

const char* saveRemoteCandidate(const char* text, size_t len, const uint8_t* operation,
                                const uint8_t* deployment, uint8_t origin, bool radio, uint32_t apply_at, bool& guarded) {
    if (!record_ready || replacementBlocksActive()) return "remote_backup_storage_unavailable";
    if (!preserveUsbBackup()) return "usb_config_backup_pending";
    if (!text || !len || len > kMaxRemoteBackupBytes || !nonzeroOperation(operation) || !deployment ||
            !origin || origin == 255)
        return "remote_backup_configuration_invalid";
    if (remoteIndex(operation) >= 0 || deliveredReceipt(operation)) return "remote_backup_operation_exists";
    if (remoteWorking() >= 0 || current.pending || awaitingUsbConfirmation() || g_pending_at)
        return "remote_backup_operation_pending";

    int slot = -1;
    uint32_t highest = 0;
    for (int i = 0; i < kRemoteSlots; ++i) {
        const auto& entry = current.remote[i];
        if (entry.sequence > highest) highest = entry.sequence;
        if (entry.phase != RemotePhase::Confirmed &&
                (slot < 0 || entry.sequence < current.remote[slot].sequence)) slot = i;
    }
    if (slot < 0) return "remote_backup_queue_full";
    if (highest == UINT32_MAX) return "remote_backup_storage_unavailable";
    RemoteSlot next;
    next.sequence = highest + 1;
    next.phase = apply_at ? RemotePhase::Scheduling : RemotePhase::Preparing;
    next.receipt.origin = origin;
    next.receipt.radio = radio;
    memcpy(next.receipt.operation, operation, sizeof(next.receipt.operation));
    memcpy(next.receipt.deployment, deployment, sizeof(next.receipt.deployment));
    if (!sha256(text, len, next.receipt.digest)) return "remote_backup_hash_failed";
    File file = LittleFS.open(kRemoteTmp, "w");
    if (!file) return "remote_backup_storage_failed";
    const bool complete = file.write(reinterpret_cast<const uint8_t*>(text), len) == len;
    file.close();
    if (!complete || !remoteMatches(kRemoteTmp, next.receipt) || !LittleFS.rename(kRemoteTmp, kRemoteSnapshots[slot])) {
        LittleFS.remove(kRemoteTmp);
        return "remote_backup_storage_failed";
    }
    TrialRecord record = current;
    const auto& previous = record.remote[slot];
    if (previous.phase == RemotePhase::Delivered) {
        auto& preserved = record.delivered[previous.sequence % kRemoteDelivered];
        preserved = previous.receipt;
        preserved.state = RemoteBackupState::Delivered;
    }
    record.remote[slot] = next;
    if (!storeRecord(record)) return "remote_backup_storage_failed";
    if (!apply_at) return applyRemoteSnapshot(slot, text, len, guarded);
    if (!writePendingAt(apply_at)) {
        writePendingAt(0);
        finishRemoteSlot(slot, RemotePhase::Failed);
        return "remote_backup_storage_failed";
    }
    g_pending_at = apply_at;
    finishRemoteSlot(slot, RemotePhase::Scheduled);
    return nullptr;
}

bool remotePending() {
    const int index = remoteWorking();
    return index >= 0 && (current.remote[index].phase == RemotePhase::Scheduling ||
                          current.remote[index].phase == RemotePhase::Scheduled);
}

bool awaitingRemoteConfirmation() {
    const int index = remoteWorking();
    return index >= 0 && current.remote[index].phase == RemotePhase::Pending;
}

bool hasConfirmedRemoteBackup() {
    for (const auto& slot : current.remote) {
        if (slot.phase == RemotePhase::Confirmed) return true;
    }
    return false;
}

const char* applyRemotePending(bool& guarded) {
    const int index = remoteWorking();
    if (!remotePending() || !g_pending_at || replacementBlocksActive()) return "remote_backup_operation_missing";
    size_t len = 0;
    char* bytes = readRemoteSnapshot(index, len);
    if (!bytes) return "remote_backup_snapshot_unavailable";
    const char* result = applyRemoteSnapshot(index, bytes, len, guarded);
    free(bytes);
    return result;
}

RemoteBackupReceipt remoteBackup(const uint8_t* operation, const uint8_t* deployment, uint8_t origin) {
    if (!record_ready || replacementBlocksActive() || !deployment) return {};
    int index = remoteIndex(operation);
    const int first = oldestConfirmed(deployment, origin);
    if (!operation) {
        index = first;
        if (index < 0) for (int i = 0; i < kRemoteSlots; ++i) {
            const auto& row = current.remote[i];
            if (row.phase == RemotePhase::Empty || row.receipt.origin != origin ||
                    memcmp(row.receipt.deployment, deployment, sizeof(row.receipt.deployment))) continue;
            if (index < 0 || row.sequence > current.remote[index].sequence) index = i;
        }
    }
    if (index < 0) {
        const auto* retired = deliveredReceipt(operation);
        return retired && retired->origin == origin && !memcmp(retired->deployment, deployment, sizeof(retired->deployment))
            ? *retired : RemoteBackupReceipt{};
    }
    if (current.remote[index].receipt.origin != origin ||
            memcmp(current.remote[index].receipt.deployment, deployment, sizeof(current.remote[index].receipt.deployment))) return {};
    auto result = current.remote[index].receipt;
    result.state = backupState(current.remote[index].phase);
    if (result.state == RemoteBackupState::Confirmed && index != first) result.state = RemoteBackupState::Pending;
    return result;
}

char* readRemoteBackup(const uint8_t* operation, size_t& len) {
    len = 0;
    if (!record_ready || replacementBlocksActive()) return nullptr;
    const int index = remoteIndex(operation);
    if (index < 0 || current.remote[index].phase != RemotePhase::Confirmed) return nullptr;
    const auto& receipt = current.remote[index].receipt;
    if (index != oldestConfirmed(receipt.deployment, receipt.origin)) return nullptr;
    return readRemoteSnapshot(index, len);
}

bool acknowledgeRemoteBackup(const uint8_t* operation, uint8_t origin) {
    if (!record_ready || replacementBlocksActive()) return false;
    const int index = remoteIndex(operation);
    if (index < 0) {
        const auto* retired = deliveredReceipt(operation);
        return retired && retired->origin == origin;
    }
    if (current.remote[index].receipt.origin != origin) return false;
    if (current.remote[index].phase == RemotePhase::Delivered) return true;
    if (current.remote[index].phase != RemotePhase::Confirmed ||
            index != oldestConfirmed(current.remote[index].receipt.deployment, origin)) return false;
    return finishRemoteSlot(index, RemotePhase::Delivered);
}

bool remove() {
    if (replacementBlocksActive() || remoteWorking() >= 0 || hasConfirmedRemoteBackup() || usbBackupPending()) return false;
    TrialRecord next = current;
    next.pending = 0;
    if (awaitingUsbConfirmation()) setOutcome(next.receipt, UsbState::Unconfirmed, "config_replaced");
    if ((!record_ready || current.pending || awaitingUsbConfirmation()) && !storeRecord(next)) return false;
    return !LittleFS.exists(kPath) || LittleFS.remove(kPath);
}

bool confirmTrial(uint32_t boot_id) {
    if (replacementBlocksActive() || !record_ready) return false;
    TrialRecord next = current;
    next.pending = 0;
    if (awaitingUsbConfirmation()) setOutcome(next.receipt, UsbState::Confirmed, "");
    const int remote = remoteWorking();
    if (remote >= 0 && next.remote[remote].phase == RemotePhase::Pending) {
        auto& receipt = next.remote[remote].receipt;
        if (!boot_id || !remoteMatches(kPath, receipt) || !remoteMatches(kRemoteSnapshots[remote], receipt)) return false;
        receipt.boot_id = boot_id;
        next.remote[remote].phase = RemotePhase::Confirmed;
    }
    return storeRecord(next);
}

bool revertTrial(const char* reason) {
    if (replacementBlocksActive()) return false;
    TrialRecord next = current;
    const bool tracked = next.receipt.state == UsbState::Saved || next.receipt.state == UsbState::Restoring;
    const int remote = remoteWorking();
    if (remote >= 0 && next.remote[remote].phase == RemotePhase::Pending) {
        if (!finishRemoteSlot(remote, RemotePhase::Restoring)) return false;
        next = current;
    }
    bool intent_saved = true;
    if (tracked && next.receipt.state != UsbState::Restoring) {
        setOutcome(next.receipt, UsbState::Restoring, reason);
        intent_saved = storeRecord(next);
    }
    // Si falla el registro, el renombrado conserva la configuración buena sin necesitar más espacio.
    // La ausencia de la copia permite reconocer esta salida al arrancar aunque coincidan los dos perfiles.
    const bool restored = intent_saved ? copyFile(kPrevPath, kPath) : LittleFS.rename(kPrevPath, kPath);
    next.pending = 0;
    if (tracked) setOutcome(next.receipt, restored ? UsbState::Reverted : UsbState::Unconfirmed,
                            restored ? reason : "restore_failed");
    if (remote >= 0 && next.remote[remote].phase == RemotePhase::Restoring)
        next.remote[remote].phase = restored ? RemotePhase::Reverted : RemotePhase::Failed;
    if (!storeRecord(next)) record_ready = false;
    else if (remote >= 0 && (next.remote[remote].phase == RemotePhase::Reverted ||
                             next.remote[remote].phase == RemotePhase::Failed))
        removeRemoteSnapshot(remote);
    return restored;
}

// ----- Escritura aplazada (v3.9, spec §17.7) -----

namespace {
bool writePendingAt(uint32_t at) {
    File h = LittleFS.open(kPendAtPath, "w");
    if (!h) return false;
    const size_t n = h.write(reinterpret_cast<const uint8_t*>(&at), sizeof(at));
    h.close();
    return n == sizeof(at);
}

// Lee la hora de la flash. Solo la llama begin(); el resto de las consultas
// van contra la copia en RAM. Sin el texto no hay pendiente que valga, así
// que una hora huérfana (corte entre las dos escrituras) se lee como cero.
uint32_t readPendingAt() {
    File h = LittleFS.open(kPendAtPath, "r");
    if (!h) return 0;
    uint32_t at = 0;
    const size_t n = h.read(reinterpret_cast<uint8_t*>(&at), sizeof(at));
    h.close();
    if (n != sizeof(at) || at == 0) return 0;
    return remotePending() || LittleFS.exists(kPendPath) ? at : 0;
}
}  // namespace

bool writePending(const char* text, size_t len, uint32_t apply_at) {
    if (replacementBlocksActive() || remoteWorking() >= 0 || usbBackupPending()) return false;
    // Mismo temporal y renombrado que el config vigente: un corte a mitad no
    // puede dejar un pendiente truncado que luego se aplique a medias.
    File f = LittleFS.open(kPendTmp, "w");
    if (!f) return false;
    const size_t written = f.write(reinterpret_cast<const uint8_t*>(text), len);
    f.close();
    if (written != len) {
        LittleFS.remove(kPendTmp);
        return false;
    }
    if (!LittleFS.rename(kPendTmp, kPendPath)) return false;

    // La hora se escribe DESPUÉS del texto. Si un corte cae entre las dos, la
    // hora sigue en cero y el texto se ignora al arrancar. Al revés dejaría
    // una hora apuntando a un texto que no está.
    if (!writePendingAt(apply_at)) {
        writePendingAt(0);
        LittleFS.remove(kPendPath);
        g_pending_at = 0;
        return false;
    }
    g_pending_at = apply_at;
    return true;
}

uint32_t pendingAt() {
    // Se responde desde RAM y no se toca el sistema de archivos.
    //
    // La primera versión leía el archivo en cada llamada, y como esa llamada
    // corre en el bucle principal, el VFS del core registraba un error de
    // nivel E por cada comprobación cuando no había nada pendiente, que es lo
    // normal: decenas de líneas por segundo en el log de todos los nodos.
    //
    // Es el mismo error que ya se cometió con la marca de prueba y que está
    // explicado arriba: usar la ausencia de un archivo como estado sale caro
    // y ruidoso. Allí se resolvió metiendo el estado dentro del archivo; aquí
    // basta con recordarlo, porque solo cambia cuando lo cambiamos nosotros.
    return g_pending_at;
}

char* readPending(size_t& len) {
    return readNormalizedConfig(kPendPath, len);
}

void clearPending() {
    if (replacementBlocksActive()) return;
    if (remotePending()) finishRemoteSlot(remoteWorking(), RemotePhase::Failed);
    g_pending_at = 0;
    // La hora primero: mientras valga cero, el texto no se aplica, así que un
    // corte entre las dos deja un archivo huérfano y nada más. El archivo de
    // la hora no se borra nunca, solo se pone a cero (ver begin()).
    writePendingAt(0);
    if (LittleFS.exists(kPendPath)) LittleFS.remove(kPendPath);
}

}  // namespace configstore
