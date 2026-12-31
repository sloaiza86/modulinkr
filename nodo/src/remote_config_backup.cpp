#include "remote_config_backup.h"

#include <Preferences.h>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mbedtls/gcm.h>
#include <mbedtls/md.h>
#include <mbedtls/platform_util.h>

#include "configstore.h"
#include "gateway_recovery_key.h"
#include "replacement_candidate.h"

namespace remotebackup {
namespace {

constexpr char kNamespace[] = "ml-cfg-backup";
constexpr char kKeyName[] = "key-v1";
constexpr char kAuthDomain[] = "modulinkr-config-backup-auth-v1";
constexpr char kSealDomain[] = "modulinkr-config-backup-seal-v1";
constexpr char kQueryDomain[] = "modulinkr-config-backup-query-v1";
constexpr char kCommitDomain[] = "modulinkr-config-backup-commit-v1";
constexpr char kResponseDomain[] = "modulinkr-config-backup-response-v1";
constexpr size_t kDeviceBytes = 6 + 6 + 1;
constexpr size_t kScopeBytes = kDeviceBytes + kOperationBytes + kChallengeBytes + 4;
constexpr size_t kNonceBytes = 12;
constexpr size_t kTagBytes = 16;
constexpr size_t kPlainHeader = 1 + 4 + 32;
constexpr uint8_t kRecoveryIdentityCode = 6;
uint32_t key_revision = 0;

struct TemporaryKey : Key {
    ~TemporaryKey() { mbedtls_platform_zeroize(data(), size()); }
};

enum class KeyStatus { Unavailable, Missing, Ready };

struct KeyRecord {
    uint8_t deployment[6];
    uint8_t uid[6];
    uint8_t origin;
    TemporaryKey key;
};

bool nonzero(const uint8_t* bytes, size_t size) {
    uint8_t combined = 0;
    for (size_t i = 0; i < size; ++i) combined |= bytes[i];
    return combined != 0;
}

KeyStatus loadKey(const Device& device, Key& key) {
    Preferences storage;
    // La apertura con escritura distingue un espacio nuevo de un error de NVS.
    if (!storage.begin(kNamespace, false)) return KeyStatus::Unavailable;
    if (!storage.isKey(kKeyName)) return KeyStatus::Missing;
    KeyRecord saved{};
    if (storage.getBytesLength(kKeyName) != sizeof(saved) || storage.getBytes(kKeyName, &saved, sizeof(saved)) != sizeof(saved) ||
            memcmp(saved.deployment, device.deployment, sizeof(saved.deployment)) ||
            memcmp(saved.uid, device.uid, sizeof(saved.uid)) || saved.origin != device.origin ||
            !nonzero(saved.key.data(), saved.key.size())) return KeyStatus::Unavailable;
    key = saved.key;
    return KeyStatus::Ready;
}

bool validDevice(const Device& device) {
    return device.origin && device.origin < 255 && device.boot &&
        nonzero(device.deployment, sizeof(device.deployment)) && nonzero(device.uid, sizeof(device.uid));
}

uint8_t* putBytes(uint8_t* output, const void* input, size_t size) {
    memcpy(output, input, size);
    return output + size;
}

uint8_t* putDevice(uint8_t* output, const Device& device) {
    auto* cursor = putBytes(output, device.deployment, sizeof(device.deployment));
    cursor = putBytes(cursor, device.uid, sizeof(device.uid));
    *cursor++ = device.origin;
    return cursor;
}

uint8_t* putScope(uint8_t* output, const Device& device, const Query& query) {
    auto* cursor = putDevice(output, device);
    cursor = putBytes(cursor, query.operation, sizeof(query.operation));
    cursor = putBytes(cursor, query.challenge, sizeof(query.challenge));
    return putBytes(cursor, query.request, sizeof(query.request));
}

bool hmac(const Key& key, const void* value, size_t size, Key& digest) {
    const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return md && mbedtls_md_hmac(md, key.data(), key.size(), static_cast<const uint8_t*>(value), size, digest.data()) == 0;
}

bool sameMac(const Key& expected, const uint8_t* actual) {
    volatile uint8_t difference = 0;
    for (size_t i = 0; i < expected.size(); ++i) difference = difference | (expected[i] ^ actual[i]);
    return difference == 0;
}

void putBoot(uint8_t* bytes, uint32_t boot) {
    for (size_t i = 0; i < 4; ++i) bytes[i] = static_cast<uint8_t>(boot >> (8 * i));
}

}  // namespace

bool setKey(const Device& device, const Key& key) {
    if (!validDevice(device) || !nonzero(key.data(), key.size())) return false;
    Preferences storage;
    if (!storage.begin(kNamespace, false)) return false;
    KeyRecord saved{};
    memcpy(saved.deployment, device.deployment, sizeof(saved.deployment));
    memcpy(saved.uid, device.uid, sizeof(saved.uid));
    saved.origin = device.origin;
    static_cast<Key&>(saved.key) = key;
    if (storage.putBytes(kKeyName, &saved, sizeof(saved)) != sizeof(saved)) return false;
    ++key_revision;
    return true;
}

uint32_t keyRevision() { return key_revision; }

bool authorizeCommit(const Device& device, const uint8_t* payload, size_t size) {
    if (!validDevice(device) || (size != kTrackedCommitBytes && size != kAuthenticatedCommitBytes) ||
            !nonzero(payload + kLegacyCommitBytes, kOperationBytes)) return false;
    if (size == kTrackedCommitBytes) return true;
    TemporaryKey device_key;
    const auto status = loadKey(device, device_key);
    if (status != KeyStatus::Ready) return false;
    uint8_t message[sizeof(kCommitDomain) - 1 + kDeviceBytes + kTrackedCommitBytes];
    auto* cursor = putBytes(message, kCommitDomain, sizeof(kCommitDomain) - 1);
    cursor = putDevice(cursor, device);
    putBytes(cursor, payload, kTrackedCommitBytes);
    TemporaryKey auth_key;
    Key mac;
    return hmac(device_key, kAuthDomain, sizeof(kAuthDomain) - 1, auth_key) &&
        hmac(auth_key, message, sizeof(message), mac) && sameMac(mac, payload + kTrackedCommitBytes);
}

bool usbReceiptDigest(const Device& device, const Query& query, Key& digest) {
    const auto& receipt = configstore::usbReceipt();
    if (receipt.state != configstore::UsbState::Confirmed || receipt.origin != device.origin) return false;
    constexpr char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < sizeof(query.operation); ++i) {
        if (receipt.operation_id[2*i] != hex[query.operation[i] >> 4] ||
            receipt.operation_id[2*i+1] != hex[query.operation[i] & 15]) return false;
    }
    for (size_t i = 0; i < digest.size(); ++i) {
        const auto* hi = strchr(hex, receipt.config_hash[2*i]);
        const auto* lo = strchr(hex, receipt.config_hash[2*i+1]);
        if (!hi || !lo || !*hi || !*lo) return false;
        digest[i] = ((hi - hex) << 4) | (lo - hex);
    }
    return true;
}

bool authenticateQuery(const Device& device, const uint8_t* payload, size_t size, Query& query, Key& seal_key) {
    if (!payload || !isQueryLength(size) || !validDevice(device)) return false;
    Query input;
    memcpy(input.request, payload, sizeof(input.request));
    memcpy(input.operation, payload + 8, sizeof(input.operation));
    memcpy(input.challenge, payload + 8 + sizeof(input.operation), sizeof(input.challenge));
    input.action = static_cast<Action>(payload[8 + kOperationBytes + kChallengeBytes]);
    input.has_authority = size == kRecoveryQueryBytes;
    if (!nonzero(input.request, sizeof(input.request)) || !nonzero(input.operation, sizeof(input.operation)) ||
            !nonzero(input.challenge, sizeof(input.challenge)) ||
            (input.has_authority && input.action != Action::RecoveryIdentity) ||
            (input.action != Action::Fetch && input.action != Action::Ack &&
             input.action != Action::RecoveryIdentity && input.action != Action::UsbAck)) return false;
    if (input.has_authority) memcpy(input.authority.data(), payload + kQueryFieldsBytes, input.authority.size());
    TemporaryKey device_key;
    TemporaryKey auth_key;
    if (loadKey(device, device_key) != KeyStatus::Ready || !hmac(device_key, kAuthDomain, sizeof(kAuthDomain) - 1, auth_key))
        return false;
    uint8_t message[sizeof(kQueryDomain) - 1 + kScopeBytes + 4 + 1 + replacement::AuthorityKey{}.size()];
    auto* cursor = putBytes(message, kQueryDomain, sizeof(kQueryDomain) - 1);
    cursor = putScope(cursor, device, input);
    cursor = putBytes(cursor, payload + 4, 4);
    *cursor++ = static_cast<uint8_t>(input.action);
    if (input.has_authority) cursor = putBytes(cursor, input.authority.data(), input.authority.size());
    // Se autentica la huella local completa sin transmitirla ni alargar la trama.
    if (input.action == Action::UsbAck) {
        if (!usbReceiptDigest(device, input, input.usb_digest)) return false;
        cursor = putBytes(cursor, input.usb_digest.data(), input.usb_digest.size());
    }
    Key mac;
    if (!hmac(auth_key, message, static_cast<size_t>(cursor - message), mac) ||
            !sameMac(mac, payload + size - mac.size()) ||
            !hmac(device_key, kSealDomain, sizeof(kSealDomain) - 1, seal_key)) return false;
    query = input;
    return true;
}

bool sameQuery(const Query& left, const Query& right) {
    return left.action == right.action && left.has_authority == right.has_authority &&
        left.authority == right.authority && !memcmp(left.request, right.request, sizeof(left.request)) &&
        !memcmp(left.operation, right.operation, sizeof(left.operation)) &&
        !memcmp(left.challenge, right.challenge, sizeof(left.challenge));
}

char* sealResponse(const Device& device, const Query& query, const Key& seal_key, size_t& output_length) {
    using configstore::RemoteBackupState;
    output_length = 0;
    uint8_t code = 0;
    uint32_t boot = device.boot;
    Key digest{};
    const void* body = nullptr;
    size_t body_length = 0;
    gateway_recovery_key::PublicKey recovery_key{};
    std::unique_ptr<char, decltype(&free)> json(nullptr, &free);
    if (query.action == Action::RecoveryIdentity) {
        if (!validDevice(device)) return nullptr;
        gateway_recovery_key::Uid uid{};
        memcpy(uid.data(), device.uid, uid.size());
        if (gateway_recovery_key::readPublic(uid, replacement::replacementRandom, recovery_key) !=
                gateway_recovery_key::Status::Ready) return nullptr;
        const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
        if (!md || mbedtls_md(md, recovery_key.data(), recovery_key.size(), digest.data()) != 0) return nullptr;
        replacement::Trust trust{};
        memcpy(trust.deploymentUid.data(), device.deployment, trust.deploymentUid.size());
        if (query.has_authority) {
            trust.authorityKey = query.authority;
            if (!replacement::pinReplacementAuthority(trust)) return nullptr;
        } else if (!replacement::readReplacementAuthority(trust.deploymentUid, trust.authorityKey) ||
                   !replacement::validAuthorityKey(trust.authorityKey)) {
            return nullptr;
        }
        code = kRecoveryIdentityCode;
        body = recovery_key.data();
        body_length = recovery_key.size();
    } else if (query.action == Action::UsbAck) {
        if (!usbReceiptDigest(device, query, digest) || digest != query.usb_digest) return nullptr;
        const auto& usb = configstore::usbReceipt();
        if (!configstore::acknowledgeUsbBackup(usb.operation_id, usb.config_hash)) return nullptr;
        code = static_cast<uint8_t>(RemoteBackupState::Delivered);
    } else {
        auto receipt = configstore::remoteBackup(query.operation, device.deployment, device.origin);
        if (!receipt.radio) receipt = {};
        if (query.action == Action::Ack && receipt.state == RemoteBackupState::Confirmed) {
            if (!configstore::acknowledgeRemoteBackup(query.operation, device.origin)) return nullptr;
            receipt.state = RemoteBackupState::Delivered;
        } else if (query.action == Action::Fetch && receipt.state == RemoteBackupState::Confirmed) {
            json.reset(configstore::readRemoteBackup(query.operation, body_length));
            if (!json) {
                receipt.state = RemoteBackupState::Pending;
                body_length = 0;
            }
            body = json.get();
        }
        code = static_cast<uint8_t>(receipt.state);
        if (receipt.boot_id) boot = receipt.boot_id;
        memcpy(digest.data(), receipt.digest, digest.size());
    }
    const size_t plain_length = kPlainHeader + body_length;
    const size_t length = kNonceBytes + plain_length + kTagBytes;
    std::unique_ptr<uint8_t, decltype(&free)> plain(static_cast<uint8_t*>(malloc(plain_length)), &free);
    std::unique_ptr<uint8_t, decltype(&free)> output(static_cast<uint8_t*>(malloc(length)), &free);
    if (!plain || !output || !replacement::replacementRandom(output.get(), kNonceBytes)) return nullptr;
    plain.get()[0] = code;
    putBoot(plain.get() + 1, boot);
    auto* data = putBytes(plain.get() + 5, digest.data(), digest.size());
    if (body_length) putBytes(data, body, body_length);
    if (json) mbedtls_platform_zeroize(json.get(), body_length);
    uint8_t aad[sizeof(kResponseDomain) - 1 + kScopeBytes + 1 + replacement::AuthorityKey{}.size()];
    auto* cursor = putBytes(aad, kResponseDomain, sizeof(kResponseDomain) - 1);
    cursor = putScope(cursor, device, query);
    *cursor++ = static_cast<uint8_t>(query.action);
    if (query.has_authority) cursor = putBytes(cursor, query.authority.data(), query.authority.size());
    mbedtls_gcm_context gcm;
    mbedtls_gcm_init(&gcm);
    const bool success = mbedtls_gcm_setkey(&gcm, MBEDTLS_CIPHER_ID_AES, seal_key.data(), 256) == 0 &&
        mbedtls_gcm_crypt_and_tag(&gcm, MBEDTLS_GCM_ENCRYPT, plain_length, output.get(), kNonceBytes,
            aad, static_cast<size_t>(cursor - aad), plain.get(), output.get() + kNonceBytes, kTagBytes,
            output.get() + kNonceBytes + plain_length) == 0;
    mbedtls_gcm_free(&gcm);
    mbedtls_platform_zeroize(plain.get(), plain_length);
    if (!success) return nullptr;
    output_length = length;
    return reinterpret_cast<char*>(output.release());
}

}  // namespace remotebackup
