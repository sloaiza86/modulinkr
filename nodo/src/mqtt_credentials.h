// Claves y validación X.509 del cliente MQTT, independientes del transporte LoRa.
#pragma once
#include <cstdint>
#include <string>

namespace mqttcredentials {
using Random = int (*)(void*, unsigned char*, size_t);
struct CertificateInfo {
    uint64_t not_before = 0, not_after = 0;
    std::string fingerprint;
};
struct RootTransition {
    std::string deployment, previous, next, signature;
    uint64_t valid_until = 0;
};
bool makeRequest(std::string& private_der, const std::string& uid, Random random, void* context, std::string& csr);
std::string privatePem(const std::string& private_der);
bool signProof(const std::string& private_der, const std::string& message, Random random,
               std::string& signature);
bool verify(const std::string& chain, const std::string& issuer_root, const std::string& server_ca,
            const std::string& uid, const std::string& private_der, uint64_t server_time, CertificateInfo& info);
bool verifyRootTransition(const std::string& old_root, const std::string& new_root, const std::string& active_chain,
                          const std::string& deployment, const RootTransition& transition, uint64_t now);
std::string serverRootFingerprint(const std::string& pem, uint64_t now);
std::string selectServerRoot(const std::string& bundle, const std::string& expected, uint64_t now);
uint64_t renewalAt(uint64_t not_after);
}
