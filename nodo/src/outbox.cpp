// ModuLinkr, bandeja de muestras no entregadas (implementación)

#include "outbox.h"

#include <LittleFS.h>
#include <cmath>
#include <cstring>
#include <cstdio>
#if defined(ARDUINO_ARCH_ESP32)
#include <cerrno>
#include <sys/stat.h>
#endif

namespace {

constexpr const char* kPath    = "/outbox.bin";
constexpr const char* kTmpPath = "/outbox.tmp";
// MOB3 conserva equipo, sesión y catálogo. Los formatos anteriores se archivan.
constexpr uint8_t kMagic[4] = {'M', 'O', 'B', '3'};

bool snapshotMissing() {
#if defined(ARDUINO_ARCH_ESP32)
    struct stat info;
    return stat("/littlefs/outbox.bin", &info) != 0 && errno == ENOENT;
#else
    return !LittleFS.exists(kPath);
#endif
}

bool sameSample(const Outbox::Entry& entry, uint8_t origin, const PendingQueue::Entry& sample) {
    return entry.origin == origin && entry.seq == sample.seq && entry.ts == sample.ts &&
           entry.identity.boot == sample.identity.boot && !memcmp(entry.identity.uid, sample.identity.uid, 6);
}

bool sameContents(const Outbox::Entry& entry, const PendingQueue::Entry& sample) {
    if (entry.n_values != sample.n_values ||
        memcmp(entry.identity.catalog, sample.identity.catalog, sizeof(sample.identity.catalog)) ||
        memcmp(entry.st, sample.st, sample.n_values)) return false;
    for (uint8_t i = 0; i < sample.n_values; ++i) {
        const float stored = entry.values[i], received = sample.values[i];
        if (stored != received && (std::isfinite(stored) || std::isfinite(received))) return false;
    }
    return true;
}

}  // namespace

bool Outbox::push(uint8_t origin, uint16_t seq, const float* values,
                  const uint8_t* st, uint8_t n_values, uint32_t capture_ms,
                  uint32_t ts, bool ts_fixed, const uint8_t* path, uint8_t path_len, uint32_t path_at, const deviceid::Stamp* identity) {
    if (n_values > kMaxValues) n_values = kMaxValues;

    Entry* slot = nullptr;
    for (auto& e : entries_) {
        if (!e.in_use) {
            slot = &e;
            break;
        }
    }
    if (!slot) return false;
    count_++;

    slot->in_use     = true;
    slot->receipt_bit = 0;
    slot->origin     = origin;
    slot->identity = identity ? *identity : origin==deviceid::address() ? deviceid::own() : deviceid::Stamp{};
    slot->seq        = seq;
    slot->capture_ms = capture_ms;
    slot->ts         = ts;
    slot->ts_fixed   = ts_fixed;
    slot->n_values   = n_values;
    slot->path_len = routing::valid(path,path_len) ? path_len : 0;
    if (slot->path_len) memcpy(slot->path,path,slot->path_len);
    slot->path_at = slot->path_len ? path_at : 0;
    for (uint8_t i = 0; i < n_values; ++i) {
        slot->values[i] = values[i];
        slot->st[i]     = (st != nullptr) ? st[i] : 0;
    }
    if (restoring_) return true;
    save();
    if (storage_ok_) return true;
    slot->in_use = false;
    --count_;
    return false;
}

size_t Outbox::custodySpace(uint8_t own_origin, size_t limit) const {
    if (!space() || !limit) return 0;
    for (const auto& entry : entries_) {
        if (entry.in_use && entry.origin != own_origin && --limit == 0) return 0;
    }
    return limit < space() ? limit : space();
}

Outbox::Admission Outbox::accept(uint8_t origin, const PendingQueue::Entry& sample,
                                 const uint8_t* path, uint8_t path_len, uint32_t path_at,
                                 size_t admission_space) {
    for (const auto& entry : entries_) {
        if (!entry.in_use || !sameSample(entry, origin, sample)) continue;
        if (!sameContents(entry, sample)) return Admission::Conflict;
        if (!storage_ok_) save();
        return storage_ok_ ? Admission::Duplicate : Admission::StorageError;
    }
    if (!admission_space || !space()) return Admission::Full;
    const bool stored = push(origin, sample.seq, sample.values, sample.st, sample.n_values,
                             sample.capture_ms, sample.ts, true, path, path_len, path_at, &sample.identity);
    return stored ? Admission::Stored : Admission::StorageError;
}

bool Outbox::remove(uint8_t origin, uint16_t seq, uint32_t boot, uint32_t ts, const uint8_t* uid) {
    for (auto& e : entries_) {
        if (e.in_use && e.origin == origin && e.seq == seq && e.identity.boot == boot && e.ts == ts &&
            (!uid || !memcmp(e.identity.uid, uid, sizeof(e.identity.uid)))) {
            e.in_use = false;
            count_--;
            save();
            if (storage_ok_) return true;
            e.in_use = true;
            ++count_;
            return false;
        }
    }
    return false;
}

bool Outbox::discardRejectedZeroCapture(uint8_t origin, const PendingQueue::Entry& sample) {
    Entry* removed[kCapacity];
    size_t matches = 0;
    for (auto& entry : entries_) {
        if (entry.in_use && entry.ts_fixed && entry.ts == 0 && entry.capture_ms == sample.capture_ms &&
            sameSample(entry, origin, sample) && sameContents(entry, sample)) {
            removed[matches++] = &entry;
            entry.in_use = false;
        }
    }
    if (!matches && storage_ok_) return true;
    count_ -= matches;
    save();
    if (storage_ok_) return true;
    for (size_t i = 0; i < matches; ++i) removed[i]->in_use = true;
    count_ += matches;
    return false;
}

const char* Outbox::preservePending(uint8_t origin, const PendingQueue& pending) {
    if (!pending.count() && (!count_ || storage_ok_)) return nullptr;
    Entry* added[kCapacity];
    size_t additions = 0;
    const char* error = nullptr;
    for (size_t i = 0; i < PendingQueue::kCapacity; ++i) {
        const auto* sample = pending.at(i);
        if (!sample) continue;
        Entry* available = nullptr;
        const Entry* existing = nullptr;
        for (auto& entry : entries_) {
            if (!entry.in_use && !available) available = &entry;
            if (entry.in_use && sameSample(entry, origin, *sample)) {
                existing = &entry;
                break;
            }
        }
        if (existing) {
            if (!sameContents(*existing, *sample)) {
                error = "pending_sample_conflict";
                break;
            }
            continue;
        }
        if (!available) {
            error = "pending_samples_exceed_outbox_capacity";
            break;
        }
        *available = Entry{};
        available->in_use = true;
        available->origin = origin;
        available->seq = sample->seq;
        available->identity = sample->identity;
        available->ts = sample->ts;
        available->ts_fixed = true;
        available->capture_ms = sample->capture_ms;
        available->n_values = sample->n_values;
        memcpy(available->values, sample->values, sample->n_values * sizeof(float));
        memcpy(available->st, sample->st, sample->n_values);
        added[additions++] = available;
        ++count_;
    }
    if (!error) {
        save();
        if (!storage_ok_) error = "pending_samples_save_failed";
    }
    if (error) {
        for (size_t i = 0; i < additions; ++i) added[i]->in_use = false;
        count_ -= additions;
        return error;
    }
    // Si la configuración falla después, LoRa conserva los reintentos en curso.
    preserved_pending_ = &pending;
    preserved_origin_ = origin;
    return nullptr;
}

bool Outbox::waitingForAck(const Entry& entry) const {
    if (!preserved_pending_ || !preserved_pending_->count() || entry.origin != preserved_origin_) return false;
    for (size_t i = 0; i < PendingQueue::kCapacity; ++i) {
        const auto* sample = preserved_pending_->at(i);
        if (sample && sameSample(entry, preserved_origin_, *sample)) return true;
    }
    return false;
}

Outbox::Entry* Outbox::oldest(uint8_t origin) {
    if (!count_) return nullptr;
    if (preserved_pending_ && !preserved_pending_->count()) preserved_pending_ = nullptr;
    Entry* best = nullptr;
    for (auto& e : entries_) {
        if (!e.in_use) continue;
        if ((origin != 0 && e.origin != origin) || waitingForAck(e)) continue;
        if (best == nullptr || e.capture_ms < best->capture_ms) best = &e;
    }
    return best;
}

size_t Outbox::finishBatch(uint16_t stored_mask) {
    // El recibo tiene como máximo un bit por muestra. Se conservan las
    // posiciones hasta confirmar el reemplazo del archivo.
    Entry* removed[kCapacity];
    size_t released = 0;
    for (auto& entry : entries_) {
        if (entry.in_use && (entry.receipt_bit & stored_mask)) {
            entry.in_use = false;
            removed[released++] = &entry;
        }
        entry.receipt_bit = 0;
    }
    count_ -= released;
    if (!released) return 0;
    save();
    if (storage_ok_) return released;
    for (size_t i = 0; i < released; ++i) removed[i]->in_use = true;
    count_ += released;
    return 0;
}

// ----- Persistencia -----
//
// La bandeja vivía solo en RAM, así que un reinicio se llevaba por delante las
// muestras que estuvieran esperando entrega. No es un caso raro: el 2-ago-2026
// se vio una muestra retenida tres minutos y seis ciclos de reintentos, y ese
// es justo el rato en el que un nodo alimentado por batería o por un panel
// puede quedarse sin tensión. Lo que se pierde ahí no se recupera de ninguna
// otra forma, porque la muestra no llegó a existir en ningún otro sitio.
//
// Se escribe entera y a cada cambio. Suena caro y no lo es: la bandeja solo
// cambia cuando una entrega falla o cuando una muestra sale por fin, que en
// funcionamiento normal es casi nunca. Escribir entera, en vez de por partes,
// evita tener que reconciliar un archivo a medias con la memoria.

template <typename Transfer> bool Outbox::transferSnapshot(Transfer transfer) const {
    const uint8_t n = static_cast<uint8_t>(count_);
    if (!transfer(kMagic, sizeof(kMagic)) || !transfer(&n, 1)) return false;
    for (const auto& e : entries_) {
        if (!e.in_use) continue;
        const uint8_t timestamp_fixed = e.ts_fixed ? 1 : 0;
        if (!transfer(&e.origin, 1) || !transfer(&e.seq, sizeof(e.seq)) || !transfer(&e.ts, sizeof(e.ts)) ||
            !transfer(&timestamp_fixed, 1) || !transfer(&e.n_values, 1) ||
            !transfer(e.values, sizeof(float) * e.n_values) || !transfer(e.st, e.n_values) ||
            !transfer(&e.path_len, 1) || !transfer(e.path, e.path_len) || !transfer(&e.path_at, sizeof(e.path_at)) ||
            !transfer(e.identity.uid, sizeof(e.identity.uid)) || !transfer(&e.identity.boot, sizeof(e.identity.boot)) ||
            !transfer(e.identity.catalog, sizeof(e.identity.catalog))) return false;
    }
    return true;
}

void Outbox::save() {
    storage_ok_ = false;
    if (!snapshot_loaded_) return;
    File f = LittleFS.open(kTmpPath, "w");
    if (!f) return;
    const bool written = transferSnapshot([&f](const void* data, size_t length) {
        return !length || f.write(static_cast<const uint8_t*>(data), length) == length;
    });
    f.close();
    if (!written) return;

    // El cierre de Arduino no devuelve su resultado. Se comprueba el contenido antes del reemplazo atómico.
    File stored = LittleFS.open(kTmpPath, "r");
    const bool complete = stored && transferSnapshot([&stored](const void* data, size_t length) {
        uint8_t check[sizeof(Entry)];
        return !length || (static_cast<size_t>(stored.read(check, length)) == length && !memcmp(check, data, length));
    });
    uint8_t extra;
    const bool exact = complete && stored.read(&extra, 1) == 0;
    stored.close();
    storage_ok_ = exact && LittleFS.rename(kTmpPath, kPath);
}

void Outbox::begin(uint32_t now_ms) {
    snapshot_loaded_ = false;
    storage_ok_ = false;
    File f = LittleFS.open(kPath, "r");
    if (!f) {
        if (snapshotMissing()) {
            snapshot_loaded_ = true;
            save();
        }
        return;
    }
    restoring_ = true;

    uint8_t header[5] = {0};
    if (f.read(header, sizeof(header)) != sizeof(header) ||
        (memcmp(header, kMagic, 3) != 0 || (header[3] != '1' && header[3] != '2' && header[3] != '3'))) {
        f.close();
        restoring_ = false;
        return;
    }
    if (header[3]!='3') {
        f.close();
        char archive[48]; snprintf(archive,sizeof(archive),"/outbox-legacy-%lu.bin",static_cast<unsigned long>(deviceid::own().boot));
        if (LittleFS.exists(archive) || !LittleFS.rename(kPath,archive)) { restoring_=false; return; }
        restoring_=false;
        snapshot_loaded_ = true;
        save();
        return;
    }
    const uint8_t n = header[4];
    bool invalid_identity=false;
    uint8_t read = 0;
    for (; read < n && read < kCapacity; ++read) {
        uint8_t origin = 0, timestamp_fixed = 0, n_values = 0;
        uint16_t seq = 0;
        uint32_t ts = 0;
        if (f.read(&origin, 1) != 1) break;
        if (f.read(reinterpret_cast<uint8_t*>(&seq), sizeof(seq)) != sizeof(seq)) break;
        if (f.read(reinterpret_cast<uint8_t*>(&ts), sizeof(ts)) != sizeof(ts)) break;
        if (f.read(&timestamp_fixed, 1) != 1) break;
        if (f.read(&n_values, 1) != 1) break;
        if (n_values > kMaxValues) break;
        float values[kMaxValues] = {};
        uint8_t st[kMaxValues] = {};
        const size_t bytes = sizeof(float) * n_values;
        if (static_cast<size_t>(f.read(reinterpret_cast<uint8_t*>(values), bytes)) != bytes) break;
        if (static_cast<size_t>(f.read(st, n_values)) != n_values) break;
        // El millis() de captura no sobrevive al reinicio y no tiene sentido
        // que lo haga: se reparte por índice para conservar el ORDEN, que es
        // lo único que ese campo decide. La hora real de la muestra va en ts,
        // que sí es la que importa y sí se guarda.
        uint8_t path_len=0, path[routing::kMaxPath]={};
        uint32_t path_at=0;
        {
            if (f.read(&path_len,1)!=1 || path_len>routing::kMaxPath) break;
            if (f.read(path,path_len)!=path_len) break;
            if (f.read(reinterpret_cast<uint8_t*>(&path_at),4)!=4) break;
        }
        deviceid::Stamp stamp;
        if (f.read(stamp.uid,6)!=6 ||
            f.read(reinterpret_cast<uint8_t*>(&stamp.boot),4)!=4 || f.read(stamp.catalog,8)!=8) break;
        uint8_t uid_present=0;
        for (const uint8_t byte : stamp.uid) uid_present |= byte;
        if (!stamp.boot || !uid_present) { invalid_identity=true; continue; }
        push(origin, seq, values, st, n_values, now_ms + read, ts, timestamp_fixed != 0,
             path,path_len,path_at,&stamp);
    }
    uint8_t extra;
    const bool complete = read == n && !f.read(&extra, 1);
    f.close();
    restoring_ = false;
    if (!complete) return;
    if (invalid_identity) {
        char archive[48]; snprintf(archive,sizeof(archive),"/outbox-legacy-%lu.bin",static_cast<unsigned long>(deviceid::own().boot));
        if (LittleFS.exists(archive) || !LittleFS.rename(kPath,archive)) return;
        snapshot_loaded_ = true;
        save();
        return;
    }
    snapshot_loaded_ = true;
    storage_ok_ = true;
}
