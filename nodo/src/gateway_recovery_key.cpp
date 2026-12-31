#include "gateway_recovery_key.h"

#include <algorithm>
#include <mbedtls/ecp.h>
#include <mbedtls/platform_util.h>
#include <nvs.h>

namespace gateway_recovery_key {
namespace {

using replacement::gateway_recovery::RecoveryPrivateKey;

constexpr char kNamespace[] = "ml-gw-recovery";
constexpr char kKeyName[] = "device-key-v1";
constexpr std::uint8_t kRecordVersion = 1;
constexpr std::size_t kPrivateKeyBytes = RecoveryPrivateKey{}.size();
constexpr std::size_t kUidOffset = 1;
constexpr std::size_t kPrivateKeyOffset = kUidOffset + Uid{}.size();
constexpr std::size_t kPublicKeyOffset = kPrivateKeyOffset + kPrivateKeyBytes;

struct Record {
    std::array<std::uint8_t, kPublicKeyOffset + PublicKey{}.size()> bytes{};

    ~Record() { mbedtls_platform_zeroize(bytes.data(), bytes.size()); }
};

struct PrivateKey {
    RecoveryPrivateKey bytes{};

    ~PrivateKey() { mbedtls_platform_zeroize(bytes.data(), bytes.size()); }
};

bool validUid(const Uid& uid) {
    return std::any_of(uid.begin(), uid.end(), [](std::uint8_t byte) { return byte != 0; });
}

int fillRandom(void* source, unsigned char* output, std::size_t size) {
    const auto random = *static_cast<const RandomBytes*>(source);
    return random(output, size) ? 0 : MBEDTLS_ERR_ECP_RANDOM_FAILED;
}

Status derivePublic(Record& record, RandomBytes random, bool create, PublicKey& output) {
    if (!random) return Status::CryptoUnavailable;
    mbedtls_ecp_group group;
    mbedtls_mpi scalar;
    mbedtls_ecp_point point;
    mbedtls_ecp_group_init(&group);
    mbedtls_mpi_init(&scalar);
    mbedtls_ecp_point_init(&point);

    auto* private_bytes = record.bytes.data() + kPrivateKeyOffset;
    Status status = Status::CryptoUnavailable;
    int result = mbedtls_ecp_group_load(&group, MBEDTLS_ECP_DP_SECP256R1);
    if (result == 0 && create) {
        result = mbedtls_ecp_gen_keypair(&group, &scalar, &point, fillRandom, &random);
        if (result == 0) result = mbedtls_mpi_write_binary(&scalar, private_bytes, kPrivateKeyBytes);
    } else if (result == 0) {
        result = mbedtls_mpi_read_binary(&scalar, private_bytes, kPrivateKeyBytes);
        if (result == 0) {
            result = mbedtls_ecp_check_privkey(&group, &scalar);
            if (result == 0) {
                result = mbedtls_ecp_mul(&group, &point, &scalar, &group.G, fillRandom, &random);
            } else if (result == MBEDTLS_ERR_ECP_INVALID_KEY) {
                status = Status::Corrupt;
            }
        }
    }
    if (result == 0) {
        std::size_t length = 0;
        result = mbedtls_ecp_point_write_binary(&group, &point, MBEDTLS_ECP_PF_UNCOMPRESSED,
                                                &length, output.data(), output.size());
        if (result == 0 && length == output.size()) status = Status::Ready;
    }

    mbedtls_ecp_point_free(&point);
    mbedtls_mpi_free(&scalar);
    mbedtls_ecp_group_free(&group);
    return status;
}

Status readRecord(nvs_handle_t handle, const Uid& uid, Record& record, bool& found) {
    std::size_t length = record.bytes.size();
    const auto read = nvs_get_blob(handle, kKeyName, record.bytes.data(), &length);
    found = read != ESP_ERR_NVS_NOT_FOUND;
    if (!found) return Status::Ready;
    if (read == ESP_ERR_NVS_INVALID_LENGTH || read == ESP_ERR_NVS_TYPE_MISMATCH) {
        return Status::Corrupt;
    } else if (read != ESP_OK) {
        return Status::StorageUnavailable;
    } else if (length != record.bytes.size() || record.bytes[0] != kRecordVersion ||
               !std::equal(uid.begin(), uid.end(), record.bytes.begin() + kUidOffset)) {
        return Status::Corrupt;
    }
    return Status::Ready;
}

Status validateRecordKey(Record& record, RandomBytes random, PublicKey& public_key) {
    const auto status = derivePublic(record, random, false, public_key);
    if (status != Status::Ready) return status;
    return std::equal(public_key.begin(), public_key.end(), record.bytes.begin() + kPublicKeyOffset)
        ? Status::Ready : Status::Corrupt;
}

Status loadStoredKey(const Uid& uid, RandomBytes random, Record& record, PublicKey& public_key) {
    nvs_handle_t handle;
    if (nvs_open(kNamespace, NVS_READONLY, &handle) != ESP_OK) return Status::StorageUnavailable;
    bool found;
    const auto status = readRecord(handle, uid, record, found);
    nvs_close(handle);
    if (status != Status::Ready) return status;
    if (!found) return Status::StorageUnavailable;
    return validateRecordKey(record, random, public_key);
}

Status prepareStoredKey(nvs_handle_t handle, const Uid& uid, RandomBytes random, PublicKey& public_key) {
    Record record;
    bool found;
    const auto read = readRecord(handle, uid, record, found);
    if (read != Status::Ready) return read;

    PublicKey candidate{};
    const auto status = found ? validateRecordKey(record, random, candidate)
                              : derivePublic(record, random, true, candidate);
    if (status != Status::Ready) return status;
    if (!found) {
        record.bytes[0] = kRecordVersion;
        std::copy(uid.begin(), uid.end(), record.bytes.begin() + kUidOffset);
        std::copy(candidate.begin(), candidate.end(), record.bytes.begin() + kPublicKeyOffset);
        if (nvs_set_blob(handle, kKeyName, record.bytes.data(), record.bytes.size()) != ESP_OK ||
                nvs_commit(handle) != ESP_OK) return Status::StorageUnavailable;
        Record persisted;
        std::size_t written = persisted.bytes.size();
        if (nvs_get_blob(handle, kKeyName, persisted.bytes.data(), &written) != ESP_OK ||
                written != persisted.bytes.size() || persisted.bytes != record.bytes) return Status::StorageUnavailable;
    }

    public_key = candidate;
    return Status::Ready;
}

}  // namespace

Status prepare(const Uid& uid, RandomBytes random, PublicKey& public_key) {
    public_key.fill(0);
    if (!validUid(uid)) return Status::InvalidIdentity;
    nvs_handle_t handle;
    if (nvs_open(kNamespace, NVS_READWRITE, &handle) != ESP_OK) return Status::StorageUnavailable;
    const auto result = prepareStoredKey(handle, uid, random, public_key);
    nvs_close(handle);
    return result;
}

Status readPublic(const Uid& uid, RandomBytes random, PublicKey& public_key) {
    public_key.fill(0);
    if (!validUid(uid)) return Status::InvalidIdentity;
    Record record;
    PublicKey candidate{};
    const auto status = loadStoredKey(uid, random, record, candidate);
    if (status == Status::Ready) public_key = candidate;
    return status;
}

bool open(const Uid& local_uid, const std::uint8_t* ticket, std::size_t ticket_length,
          const std::uint8_t* envelope, std::size_t envelope_length,
          const replacement::AuthorityKey& authority,
          const replacement::gateway_recovery::LiveChallenge& challenge,
          RandomBytes random, std::uint64_t now_ms, replacement::gateway_recovery::RadioKey& radio_key,
          std::uint32_t& next_generation) {
    radio_key.fill(0);
    next_generation = 0;
    if (!validUid(local_uid) || local_uid != challenge.nodeUid) return false;

    Record record;
    PublicKey public_key{};
    if (loadStoredKey(local_uid, random, record, public_key) != Status::Ready) return false;
    PrivateKey recipient;
    std::copy_n(record.bytes.begin() + kPrivateKeyOffset, recipient.bytes.size(), recipient.bytes.begin());
    return replacement::gateway_recovery::open(ticket, ticket_length, envelope, envelope_length,
        authority, challenge, recipient.bytes, random, now_ms, radio_key, next_generation);
}

}  // namespace gateway_recovery_key
