// Recuperación de la búsqueda celular con el último operador que entregó datos.
#pragma once
#include <cstdint>

class Nbiot;

class OperatorRecovery {
public:
    bool waitBeforeUart();
    bool resume(Nbiot& modem);
    bool onSearchTimeout(Nbiot& modem, const uint8_t deployment[6]);
    void finishTransportCheck(Nbiot& modem, bool connected);
    void confirmedDelivery(Nbiot& modem, const uint8_t deployment[6]);

private:
    enum class Phase : uint8_t { available, restoring, spent };
    struct Record {
        uint8_t sim[16]{};
        uint8_t deployment[6]{};
        char plmn[7]{};
        Phase phase = Phase::available;
    };
    Record record_{};
    bool loaded_ = false, startup_ = true, quiet_ = false;
    bool restore_tried_ = false, transport_allowed_ = false, learned_recently_ = false;
    bool read_failed_ = false;
    uint32_t quiet_start_ = 0, last_restore_ = 0, last_learn_ = 0, last_read_ = 0;
    uint8_t last_learn_deployment_[6]{};

    bool load();
    bool save(const Record& next);
    bool restore(Nbiot& modem, bool force);
};
