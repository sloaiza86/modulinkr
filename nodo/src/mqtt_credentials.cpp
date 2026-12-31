// La CSR demuestra posesión de la clave; la instalación comprueba identidad, finalidad y cadena.
#include "mqtt_credentials.h"
#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include <mbedtls/oid.h>
#include <mbedtls/pk.h>
#include <mbedtls/platform_util.h>
#include <mbedtls/rsa.h>
#include <mbedtls/x509_crt.h>
#include <mbedtls/x509_csr.h>
#include <cstring>
#include <algorithm>
#include <memory>
#include <vector>

namespace mqttcredentials {
namespace {
struct Key {
    mbedtls_pk_context value;
    Key() { mbedtls_pk_init(&value); }
    ~Key() { mbedtls_pk_free(&value); }
};
struct Certificate {
    mbedtls_x509_crt value;
    Certificate() { mbedtls_x509_crt_init(&value); }
    ~Certificate() { mbedtls_x509_crt_free(&value); }
};
bool validUid(const std::string& uid) {
    if (uid.size() != 12 || uid == "000000000000") return false;
    for (char value : uid) if (!(value >= '0' && value <= '9') && !(value >= 'a' && value <= 'f')) return false;
    return true;
}
std::string pem(const char* label, const unsigned char* data, size_t length) {
    size_t written = 0;
    std::vector<unsigned char> encoded((length + 2) / 3 * 4 + 1);
    if (mbedtls_base64_encode(encoded.data(), encoded.size(), &written, data, length)) return {};
    std::string result = std::string("-----BEGIN ") + label + "-----\n";
    for (size_t offset = 0; offset < written; offset += 64) {
        result.append(reinterpret_cast<const char*>(encoded.data() + offset), std::min(size_t(64), written - offset));
        result += '\n';
    }
    result += std::string("-----END ") + label + "-----\n";
    mbedtls_platform_zeroize(encoded.data(), encoded.size());
    return result;
}
uint64_t epoch(const mbedtls_x509_time& value) {
    int year = value.year;
    const unsigned month = value.mon;
    year -= month <= 2;
    const int era = (year >= 0 ? year : year - 399) / 400;
    const unsigned year_of_era = unsigned(year - era * 400);
    const unsigned day_of_year = (153 * (month > 2 ? month - 3 : month + 9) + 2) / 5 + unsigned(value.day) - 1;
    const unsigned day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    const int64_t days = int64_t(era) * 146097 + day_of_era - 719468;
    return days < 0 ? 0 : uint64_t(days) * 86400 + value.hour * 3600 + value.min * 60 + value.sec;
}
int verifyTime(void* context, mbedtls_x509_crt* certificate, int, uint32_t* flags) {
    const uint64_t now = *static_cast<uint64_t*>(context);
    // La hora procede del alta autenticada. No se modifica el reloj usado por la red.
    *flags &= ~(MBEDTLS_X509_BADCERT_FUTURE | MBEDTLS_X509_BADCERT_EXPIRED);
    if (now < epoch(certificate->valid_from)) *flags |= MBEDTLS_X509_BADCERT_FUTURE;
    if (now >= epoch(certificate->valid_to)) *flags |= MBEDTLS_X509_BADCERT_EXPIRED;
    return 0;
}
bool parse(mbedtls_x509_crt& certificate, const std::string& value) {
    return mbedtls_x509_crt_parse(&certificate, reinterpret_cast<const unsigned char*>(value.c_str()), value.size() + 1) == 0;
}
std::string fingerprint(const mbedtls_x509_crt& certificate) {
    unsigned char digest[32];
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!sha || mbedtls_md(sha, certificate.raw.p, certificate.raw.len, digest)) return {};
    constexpr char hex[] = "0123456789abcdef";
    std::string result;
    for (const unsigned char value : digest) { result += hex[value >> 4]; result += hex[value & 15]; }
    return result;
}
bool validAt(const mbedtls_x509_crt& cert, uint64_t now) {
    return epoch(cert.valid_from) <= now && now < epoch(cert.valid_to);
}
bool directlyIssuedBy(const mbedtls_x509_crt& cert, mbedtls_x509_crt& issuer) {
    if (!issuer.ca_istrue || cert.issuer_raw.len != issuer.subject_raw.len ||
        std::memcmp(cert.issuer_raw.p, issuer.subject_raw.p, cert.issuer_raw.len)) return false;
    unsigned char digest[MBEDTLS_MD_MAX_SIZE];
    const auto* algorithm = mbedtls_md_info_from_type(cert.sig_md);
    return algorithm && !mbedtls_md(algorithm, cert.tbs.p, cert.tbs.len, digest) &&
        !mbedtls_pk_verify_ext(cert.sig_pk, cert.sig_opts, &issuer.pk, cert.sig_md, digest,
                              mbedtls_md_get_size(algorithm), cert.sig.p, cert.sig.len);
}
}

bool makeRequest(std::string& private_der, const std::string& uid, Random random, void* context, std::string& csr) {
    if (!validUid(uid) || !random) return false;
    auto key = std::unique_ptr<Key>(new Key);
    if (private_der.empty()) {
        if (mbedtls_pk_setup(&key->value, mbedtls_pk_info_from_type(MBEDTLS_PK_RSA)) ||
            mbedtls_rsa_gen_key(mbedtls_pk_rsa(key->value), random, context, 2048, 65537)) return false;
        unsigned char der[2048] = {};
        const int length = mbedtls_pk_write_key_der(&key->value, der, sizeof(der));
        if (length <= 0) { mbedtls_platform_zeroize(der, sizeof(der)); return false; }
        private_der.assign(reinterpret_cast<const char*>(der + sizeof(der) - length), length);
        mbedtls_platform_zeroize(der, sizeof(der));
    } else if (mbedtls_pk_parse_key(&key->value, reinterpret_cast<const unsigned char*>(private_der.data()), private_der.size(), nullptr, 0)) return false;
    if (mbedtls_pk_get_type(&key->value) != MBEDTLS_PK_RSA || mbedtls_pk_get_bitlen(&key->value) != 2048) return false;
    mbedtls_x509write_csr request;
    mbedtls_x509write_csr_init(&request);
    mbedtls_x509write_csr_set_key(&request, &key->value);
    mbedtls_x509write_csr_set_md_alg(&request, MBEDTLS_MD_SHA256);
    const std::string subject = "CN=supernode-mqtt-" + uid;
    const int subject_result = mbedtls_x509write_csr_set_subject_name(&request, subject.c_str());
    unsigned char der[2048] = {};
    const int length = subject_result ? -1 : mbedtls_x509write_csr_der(&request, der, sizeof(der), random, context);
    mbedtls_x509write_csr_free(&request);
    if (length <= 0) return false;
    csr = pem("CERTIFICATE REQUEST", der + sizeof(der) - length, length);
    return !csr.empty();
}

bool signProof(const std::string& private_der, const std::string& message, Random random,
               std::string& signature) {
    auto key = std::unique_ptr<Key>(new Key);
    const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    unsigned char digest[32], bytes[256];
    size_t length = 0;
    if (!random || !md || message.empty() ||
            mbedtls_pk_parse_key(&key->value, reinterpret_cast<const unsigned char*>(private_der.data()),
                                 private_der.size(), nullptr, 0) ||
            mbedtls_pk_get_type(&key->value) != MBEDTLS_PK_RSA || mbedtls_pk_get_bitlen(&key->value) != 2048 ||
            mbedtls_md(md, reinterpret_cast<const unsigned char*>(message.data()), message.size(), digest) ||
            mbedtls_pk_sign(&key->value, MBEDTLS_MD_SHA256, digest, sizeof(digest), bytes, &length, random, nullptr) ||
            length != sizeof(bytes)) return false;
    signature.assign(reinterpret_cast<const char*>(bytes), length);
    return true;
}

std::string privatePem(const std::string& private_der) {
    return pem("RSA PRIVATE KEY", reinterpret_cast<const unsigned char*>(private_der.data()), private_der.size());
}

bool verify(const std::string& chain, const std::string& issuer_root, const std::string& server_ca,
            const std::string& uid, const std::string& private_der, uint64_t server_time, CertificateInfo& info) {
    if (!validUid(uid) || chain.empty() || chain.size() > 10240 || issuer_root.empty() || issuer_root.size() > 4096 ||
        server_ca.empty() || server_ca.size() > 10240 || private_der.empty() || private_der.size() > 2048 || server_time < 1700000000) return false;
    auto certificates = std::unique_ptr<Certificate>(new Certificate);
    auto root = std::unique_ptr<Certificate>(new Certificate);
    auto server = std::unique_ptr<Certificate>(new Certificate);
    auto key = std::unique_ptr<Key>(new Key);
    if (!parse(certificates->value, chain) || !parse(root->value, issuer_root) || !parse(server->value, server_ca) ||
        mbedtls_pk_parse_key(&key->value, reinterpret_cast<const unsigned char*>(private_der.data()), private_der.size(), nullptr, 0)) return false;
    auto& leaf = certificates->value;
    const std::string common_name = "supernode-mqtt-" + uid;
    const auto& name = leaf.subject;
    if (name.next || MBEDTLS_OID_CMP(MBEDTLS_OID_AT_CN, &name.oid) || name.val.len != common_name.size() ||
        std::memcmp(name.val.p, common_name.data(), common_name.size()) || leaf.ca_istrue ||
        MBEDTLS_OID_CMP(MBEDTLS_OID_CLIENT_AUTH, &leaf.ext_key_usage.buf) || leaf.ext_key_usage.next ||
        mbedtls_pk_check_pair(&leaf.pk, &key->value)) return false;
    for (auto* ca = &server->value; ca; ca = ca->next) {
        if (!ca->ca_istrue || server_time < epoch(ca->valid_from) || server_time >= epoch(ca->valid_to)) return false;
    }
    uint32_t flags = 0;
    if (mbedtls_x509_crt_verify(&leaf, &root->value, nullptr, nullptr, &flags, verifyTime, &server_time) || flags) return false;
    const uint64_t not_before = epoch(leaf.valid_from), not_after = epoch(leaf.valid_to);
    if (not_after <= server_time || not_after - server_time > uint64_t(365) * 86400 + 60) return false;
    info.fingerprint = fingerprint(leaf);
    if (info.fingerprint.empty()) return false;
    info.not_before = not_before; info.not_after = not_after;
    return true;
}

bool verifyRootTransition(const std::string& old_root, const std::string& new_root, const std::string& active_chain,
                          const std::string& deployment, const RootTransition& transition, uint64_t now) {
    if (!validUid(deployment) || deployment != transition.deployment || now < 1700000000 ||
        transition.valid_until <= now || transition.valid_until - now > uint64_t(365) * 86400 ||
        old_root.empty() || old_root.size() > 4096 || new_root.empty() || new_root.size() > 4096 ||
        active_chain.empty() || active_chain.size() > 10240 || transition.signature.empty() ||
        transition.signature.size() > 128) return false;
    auto old = std::unique_ptr<Certificate>(new Certificate);
    auto next = std::unique_ptr<Certificate>(new Certificate);
    auto active = std::unique_ptr<Certificate>(new Certificate);
    if (!parse(old->value, old_root) || !parse(next->value, new_root) || !parse(active->value, active_chain) ||
        old->value.next || next->value.next || !active->value.next) return false;
    auto& issuer = *active->value.next;
    const auto previous_fingerprint = fingerprint(old->value), new_fingerprint = fingerprint(next->value);
    uint32_t flags = 0;
    if (previous_fingerprint.empty() || new_fingerprint.empty() || previous_fingerprint == new_fingerprint ||
        transition.previous != previous_fingerprint || transition.next != new_fingerprint ||
        !validAt(old->value, now) || !validAt(next->value, now) || !validAt(issuer, now) ||
        !validAt(active->value, now) || !directlyIssuedBy(issuer, old->value) ||
        !directlyIssuedBy(active->value, issuer) || !directlyIssuedBy(next->value, next->value) ||
        mbedtls_x509_crt_verify(&active->value, &old->value, nullptr, nullptr, &flags, verifyTime, &now) || flags ||
        !mbedtls_pk_can_do(&issuer.pk, MBEDTLS_PK_ECDSA) ||
        mbedtls_pk_ec(issuer.pk)->grp.id != MBEDTLS_ECP_DP_SECP256R1) return false;
    const auto content = "modulinkr-issuer-root-v1\n" + deployment + "\n" + previous_fingerprint + "\n" +
        new_fingerprint + "\n" + std::to_string(transition.valid_until) + "\n";
    unsigned char signature[96], digest[32];
    size_t signature_size = 0;
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return sha && !mbedtls_base64_decode(signature, sizeof(signature), &signature_size,
        reinterpret_cast<const unsigned char*>(transition.signature.data()), transition.signature.size()) &&
        !mbedtls_md(sha, reinterpret_cast<const unsigned char*>(content.data()), content.size(), digest) &&
        !mbedtls_pk_verify(&issuer.pk, MBEDTLS_MD_SHA256, digest, sizeof(digest), signature, signature_size);
}

std::string serverRootFingerprint(const std::string& pem, uint64_t now) {
    auto root = std::unique_ptr<Certificate>(new Certificate);
    if (pem.empty() || pem.size() > 10240 || pem.find('\0') != std::string::npos ||
        now < 1700000000 || !parse(root->value, pem) ||
        root->value.next || !validAt(root->value, now) || !directlyIssuedBy(root->value, root->value)) return {};
    return fingerprint(root->value);
}

std::string selectServerRoot(const std::string& bundle, const std::string& expected, uint64_t now) {
    auto roots = std::unique_ptr<Certificate>(new Certificate);
    if (bundle.empty() || bundle.size() > 10240 || bundle.find('\0') != std::string::npos ||
        expected.size() != 64 || now < 1700000000 || !parse(roots->value, bundle)) return {};
    for (auto* root = &roots->value; root; root = root->next) {
        if (fingerprint(*root) == expected && validAt(*root, now) && directlyIssuedBy(*root, *root))
            return pem("CERTIFICATE", root->raw.p, root->raw.len);
    }
    return {};
}

uint64_t renewalAt(uint64_t not_after) {
    constexpr uint64_t margin = uint64_t(90) * 86400;
    return not_after > margin ? not_after - margin : 0;
}
}
