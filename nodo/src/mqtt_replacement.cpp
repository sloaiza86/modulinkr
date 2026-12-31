#include "mqtt_replacement.h"

#include <ArduinoJson.h>
#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <esp_timer.h>
#include <memory>
#include <new>
#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include <mbedtls/platform_util.h>

#include "configstore.h"
#include "device_identity.h"
#include "mqtt_credentials.h"
#include "mqtt_identity.h"
#include "nbiot.h"
#include "replacement_candidate.h"
#include "replacement_ticket.h"

namespace mqttreplacement {
namespace {

constexpr size_t kCatalogBytes = 2048;
constexpr size_t kFragmentBytes = 384;
constexpr uint32_t kNetworkDeadlineMs = 180000;
constexpr uint32_t kMinUtc = 1700000000;
constexpr uint32_t kMaximumClockSkew = 2;
constexpr char kRequestDomain[] = "modulinkr-supernode-replacement-request-v1";
constexpr char kProbeDomain[] = "modulinkr-supernode-replacement-proof-v1";
constexpr char kCutoverDomain[] = "modulinkr-supernode-replacement-commit-ready-v1";
constexpr char kResumeDomain[] = "modulinkr-supernode-replacement-resume-v1";
constexpr size_t kTicketGatewayOffset = 8;
constexpr size_t kTicketIssuedOffset = 47;

using replacement::BootEvidence;
using replacement::ChallengePermit;
using replacement::Phase;
using replacement::Trust;
using replacement::VerifiedTicket;

struct Candidate {
    std::string operation, device, deployment, config_hash, request_id, catalog_tag;
    std::string catalog, apn, apn_user, apn_pass, broker;
    configstore::ReplacementReceipt receipt;
    uint16_t port = 0;
    uint8_t publisher = 0;
    uint32_t boot = 0;
};

struct Challenge {
    std::string raw, nonce, prepare_hash;
    uint32_t expires = 0;
};

struct Lease {
    std::string operation, request_id, fingerprint, certificate, issuer_root, ca;
    Trust trust;
    ChallengePermit permit;
    BootEvidence evidence;
    uint32_t issued_clock = 0;
    uint32_t clock_mark_ms = 0;
    uint32_t expires = 0;
};

struct Prepared {
    std::string hash;
    uint32_t issued = 0;
    uint32_t expires = 0;
};

struct ResumeLease {
    std::string operation, request_id, fingerprint, prepare_hash;
    Trust trust;
    replacement::AttemptIdentity scope;
    BootEvidence evidence;
    uint64_t started_ms = 0;
    uint32_t issued = 0;
    uint32_t expires = 0;
};

Lease accepted_probe;
Prepared accepted_prepare;
ResumeLease resume_lease;

bool hex(const std::string& value, size_t size) {
    return value.size() == size && value.find_first_not_of("0123456789abcdef") == std::string::npos;
}

template <size_t length>
std::string toHex(const std::array<uint8_t, length>& bytes) {
    char text[2 * length + 1];
    deviceid::text(bytes.data(), bytes.size(), text);
    return text;
}

bool digest(const std::string& input, std::array<uint8_t, 32>& output) {
    const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return md && !mbedtls_md(md, reinterpret_cast<const unsigned char*>(input.data()), input.size(), output.data());
}

std::string encode(const char* bytes, size_t size) {
    std::string value(4 * ((size + 2) / 3) + 1, '\0');
    size_t written = 0;
    if (mbedtls_base64_encode(reinterpret_cast<unsigned char*>(&value[0]), value.size(), &written,
                             reinterpret_cast<const unsigned char*>(bytes), size)) return {};
    value.resize(written);
    return value;
}

std::string decode(const char* encoded, size_t maximum) {
    const size_t size = std::strlen(encoded);
    if (!size || size > 4 * ((maximum + 2) / 3) || size % 4) return {};
    std::string decoded(maximum, '\0');
    size_t written = 0;
    if (mbedtls_base64_decode(reinterpret_cast<unsigned char*>(&decoded[0]), maximum, &written,
                             reinterpret_cast<const unsigned char*>(encoded), size) || !written) return {};
    decoded.resize(written);
    return encode(decoded.data(), decoded.size()) == encoded ? decoded : std::string{};
}

void clear(std::string& data) {
    if (!data.empty()) mbedtls_platform_zeroize(&data[0], data.size());
    data.clear();
}

int entropy(void*, unsigned char* bytes, size_t length) {
    return replacement::replacementRandom(bytes, length) ? 0 : -1;
}

const char* loadCandidate(const Transport& transport, Candidate& out) {
    if (!transport.uart || !transport.catalog || !deviceid::ready()) return "replacement_mqtt_unavailable";
    size_t size = 0;
    configstore::ReplacementReceipt receipt;
    std::unique_ptr<char, decltype(&free)> held(configstore::readHeldReplacement(size, receipt), free);
    auto config = std::unique_ptr<cfg::Config>(new (std::nothrow) cfg::Config());
    char reason[96];
    if (!held || !config || !cfg::load(held.get(), *config, reason, sizeof(reason)) ||
            !config->super_node || !config->tls || !config->port || !config->broker[0] ||
            config->node_id != receipt.origin) return "replacement_mqtt_profile_invalid";
    out.receipt = receipt;
    out.operation = receipt.operation_id;
    out.config_hash = receipt.config_hash;
    out.deployment = config->deployment_id;
    out.apn = config->apn;
    out.apn_user = config->apn_user;
    out.apn_pass = config->apn_pass;
    out.broker = config->broker;
    out.port = config->port;
    out.publisher = config->node_id;
    const auto stamp = deviceid::own();
    out.boot = stamp.boot;
    replacement::Uid device{};
    std::copy_n(stamp.uid, device.size(), device.begin());
    out.device = toHex(device);
    if (!out.boot || !hex(out.device, 12) || !hex(out.deployment, 12) ||
            !hex(out.operation, 32) || !hex(out.config_hash, 64)) return "replacement_mqtt_scope_invalid";
    out.catalog.resize(kCatalogBytes);
    const auto count = transport.catalog(reinterpret_cast<uint8_t*>(&out.catalog[0]), out.catalog.size(), *config);
    if (!count || count > out.catalog.size()) return "replacement_mqtt_catalog_invalid";
    out.catalog.resize(count);
    std::array<uint8_t, 32> hash{};
    if (!digest(out.catalog, hash)) return "replacement_mqtt_catalog_invalid";
    char tag[17];
    deviceid::text(hash.data(), 8, tag);
    out.catalog_tag = tag;
    if (!digest(std::string(kRequestDomain, sizeof(kRequestDomain)) + out.device + out.operation, hash))
        return "replacement_mqtt_scope_invalid";
    char identifier[33];
    deviceid::text(hash.data(), 16, identifier);
    out.request_id = identifier;
    return nullptr;
}

std::string topic(const Candidate& candidate) {
    return "modulinkr/v2/" + candidate.deployment + "/replacement-probe/" + candidate.request_id;
}

bool readChallenge(const char* encoded, const Candidate& candidate, const std::string& previous,
                   const std::string& fingerprint, bool cutover, Challenge& challenge) {
    challenge.raw = decode(encoded, 1024);
    JsonDocument document;
    if (challenge.raw.empty() || deserializeJson(document, challenge.raw.c_str(), challenge.raw.size())) return false;
    const auto json = document.as<JsonObjectConst>();
    if (json.size() != (cutover ? 13 : 12) ||
            json["operation_id"] != candidate.operation || json["request_id"] != candidate.request_id ||
            json["deployment_id"] != candidate.deployment || json["device_uid"] != candidate.device ||
            json["configuration_hash"] != candidate.config_hash || json["catalog_tag"] != candidate.catalog_tag ||
            json["previous_device_uid"] != previous || json["fingerprint"] != fingerprint ||
            !json["boot_id"].is<uint32_t>() || json["boot_id"].as<uint32_t>() != candidate.boot ||
            !json["publisher_id"].is<uint8_t>() || json["publisher_id"].as<uint8_t>() != candidate.publisher ||
            !json["expires_at"].is<uint32_t>()) return false;
    challenge.nonce = json["nonce"] | "";
    challenge.expires = json["expires_at"].as<uint32_t>();
    challenge.prepare_hash = json["prepare_hash"] | "";
    return hex(challenge.nonce, 64) && (!cutover || hex(challenge.prepare_hash, 64));
}

bool matchPermit(const ChallengePermit& permit, const Candidate& candidate) {
    const auto& claim = permit.claims();
    return toHex(claim.operationId) == candidate.operation && toHex(claim.configHash) == candidate.config_hash &&
        toHex(claim.candidateUid) == candidate.device && claim.origin == candidate.publisher;
}

const char* firstChallenge(JsonObjectConst request, const Candidate& candidate, Lease& lease,
                           Challenge& challenge) {
    const auto identity = request["identity"].as<JsonObjectConst>();
    const auto endpoint = identity["broker"].as<JsonObjectConst>();
    if (request.size() != 3 || identity["purpose"] != "supernode_mqtt" ||
            identity["replacement_state"] != "pending_probe" || identity["probe_policy_applied"] != true ||
            identity["operation_id"] != candidate.operation || identity["request_id"] != candidate.request_id ||
            identity["device_uid"] != candidate.device || identity["deployment_id"] != candidate.deployment ||
            identity["probe_topic"] != topic(candidate) || endpoint["host"] != candidate.broker ||
            !endpoint["port"].is<uint16_t>() || endpoint["port"].as<uint16_t>() != candidate.port ||
            !identity["server_time"].is<uint32_t>() || !identity["probe_expires_at"].is<uint32_t>())
        return "replacement_mqtt_offer_invalid";
    lease.issued_clock = identity["server_time"].as<uint32_t>();
    lease.clock_mark_ms = millis();
    lease.expires = identity["probe_expires_at"].as<uint32_t>();
    lease.fingerprint = identity["fingerprint"] | "";
    lease.certificate = identity["certificate"] | "";
    lease.issuer_root = identity["issuer_root"] | "";
    lease.ca = endpoint["server_ca"] | "";
    lease.operation = candidate.operation;
    lease.request_id = candidate.request_id;
    if (lease.issued_clock < kMinUtc || lease.expires <= lease.issued_clock || !hex(lease.fingerprint, 64) ||
            lease.certificate.empty() || lease.issuer_root.empty() || lease.ca.empty())
        return "replacement_mqtt_offer_invalid";
    replacement::Uid deployment{};
    replacement::AuthorityKey authority{};
    const std::string key = request["authority"] | "";
    const auto packet = decode(request["permit"] | "", replacement::kPermitBytes);
    if (!hex(key, 2 * authority.size()) ||
            !deviceid::parse(key.c_str(), authority.size(), authority.data()) ||
            !deviceid::parse(candidate.deployment.c_str(), deployment.size(), deployment.data()) ||
            replacement::verifyUsbChallengePermit(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(),
                deployment, authority, lease.trust, lease.permit) != replacement::VerifyResult::Valid ||
            !matchPermit(lease.permit, candidate)) return "replacement_mqtt_permit_invalid";
    const auto& permit = lease.permit.claims();
    if (lease.issued_clock < permit.issuedAt || lease.expires > permit.expiresAt ||
            !readChallenge(identity["probe_challenge"] | "", candidate, toHex(permit.previousUid),
                           lease.fingerprint, false, challenge) || challenge.expires != lease.expires)
        return "replacement_mqtt_challenge_invalid";
    lease.evidence.bootId = candidate.boot;
    if (!deviceid::parse(candidate.catalog_tag.c_str(), lease.evidence.catalogTag.size(), lease.evidence.catalogTag.data()) ||
            !deviceid::parse(challenge.nonce.substr(0, 32).c_str(), lease.evidence.nonce.size(), lease.evidence.nonce.data()) ||
            !replacement::pinReplacementAuthority(lease.trust)) return "replacement_mqtt_permit_invalid";
    return nullptr;
}

uint32_t leaseTime(const Lease& lease) {
    const uint32_t elapsed = uint32_t(millis() - lease.clock_mark_ms) / 1000;
    if (elapsed >= replacement::kMaxTtl || lease.issued_clock > UINT32_MAX - elapsed) return 0;
    return lease.issued_clock + elapsed;
}

bool sameEvidence(const BootEvidence& expected, const BootEvidence& received) {
    return expected.bootId == received.bootId && expected.catalogTag == received.catalogTag &&
        expected.nonce == received.nonce;
}

bool matchesResume(const ResumeLease& lease, const Candidate& candidate) {
    return lease.operation == candidate.operation && lease.request_id == candidate.request_id &&
        lease.evidence.bootId == candidate.boot && toHex(lease.evidence.catalogTag) == candidate.catalog_tag;
}

uint32_t resumeTime(const ResumeLease& lease) {
    const uint64_t elapsed = (uint64_t(esp_timer_get_time() / 1000) - lease.started_ms) / 1000;
    // El servidor firma después de recibir el nonce. Se consume desde su creación toda la ventana firmada.
    if (!lease.issued || lease.expires <= lease.issued || elapsed >= lease.expires - lease.issued - 1) return 0;
    return lease.issued + static_cast<uint32_t>(elapsed);
}

uint32_t ticketIssuedAt(const std::string& packet) {
    const auto* bytes = reinterpret_cast<const uint8_t*>(packet.data()) + kTicketIssuedOffset;
    return uint32_t(bytes[0]) | (uint32_t(bytes[1]) << 8) | (uint32_t(bytes[2]) << 16) | (uint32_t(bytes[3]) << 24);
}

bool resumeScope(const replacement::Claims& proof, const Candidate& candidate, const ResumeLease& lease) {
    return toHex(proof.candidateUid) == candidate.device && proof.origin == candidate.publisher &&
        toHex(proof.operationId) == candidate.operation && toHex(proof.configHash) == candidate.config_hash &&
        sameEvidence(lease.evidence, proof.evidence);
}

const char* secondChallenge(JsonObjectConst request, const Candidate& candidate, const Lease& lease,
                            Challenge& challenge, Prepared& preparation) {
    const uint32_t now = leaseTime(lease);
    if (request.size() != 2 || lease.operation != candidate.operation || lease.request_id != candidate.request_id ||
            lease.evidence.bootId != candidate.boot || toHex(lease.evidence.catalogTag) != candidate.catalog_tag ||
            !now || now >= lease.expires) return "replacement_mqtt_probe_required";
    const auto& permit = lease.permit.claims();
    if (!matchPermit(lease.permit, candidate) ||
            !readChallenge(request["cutover_challenge"] | "", candidate, toHex(permit.previousUid), lease.fingerprint,
                           true, challenge) || challenge.expires != lease.expires)
        return "replacement_mqtt_challenge_invalid";
    const auto packet = decode(request["ticket"] | "", replacement::kEvidenceTicketBytes);
    std::array<uint8_t, 32> hash{};
    VerifiedTicket result;
    if (packet.size() != replacement::kEvidenceTicketBytes || !digest(packet, hash) ||
            challenge.prepare_hash != toHex(hash) || now > UINT32_MAX - kMaximumClockSkew ||
            replacement::verifyTicket(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(),
                Phase::MqttPrepare, lease.trust, now + kMaximumClockSkew, result) != replacement::VerifyResult::Valid)
        return "replacement_mqtt_prepare_invalid";
    const auto& prepared = result.claims();
    if (!(static_cast<const replacement::AttemptIdentity&>(prepared) == permit) ||
            prepared.expiresAt > permit.expiresAt || prepared.issuedAt < permit.issuedAt ||
            !sameEvidence(lease.evidence, prepared.evidence))
        return "replacement_mqtt_prepare_invalid";
    preparation = {toHex(hash), prepared.issuedAt, prepared.expiresAt};
    return nullptr;
}

bool activateModem(Nbiot& modem, const Transport& transport, const Candidate& candidate, const Lease& lease,
                   const std::string& private_key) {
    if (!modem.begin(*transport.uart, transport.rx, transport.tx, transport.baudrate)) return false;
    modem.setVerbose(false);
    modem.mqttReset();
    if (!modem.ensureFullFunctionality() || !modem.isSimReady() ||
            !modem.configureAPN(candidate.apn.c_str(), candidate.apn_user.c_str(), candidate.apn_pass.c_str())) return false;
    while (modem.operationTimeLeft(30000) == 30000) {
        const auto status = modem.getCEREG();
        if (status == Nbiot::CeregStatus::REGISTRATION_DENIED) return false;
        if (status == Nbiot::CeregStatus::REGISTERED_HOME || status == Nbiot::CeregStatus::REGISTERED_ROAMING) {
            const uint32_t now = leaseTime(lease);
            if (!now || now >= lease.expires || !modem.setClock(now) ||
                    !modem.loadClientIdentity(lease.certificate.c_str(), private_key.c_str(), lease.ca.c_str(),
                        candidate.device.c_str(), 0, false, Nbiot::IdentityFiles::REPLACEMENT_PROBE)) return false;
            const auto client_id = "ml-probe-" + candidate.device;
            return modem.mqttBegin(client_id.c_str(), true, 0) &&
                   modem.mqttConnect(candidate.broker.c_str(), candidate.port, 60, true);
        }
        delay(700);
    }
    return false;
}

bool publishFragments(Nbiot& modem, const Candidate& candidate, const Lease& lease, bool cutover,
                      const std::string& signature) {
    const auto destination = topic(candidate);
    const size_t count = (candidate.catalog.size() + kFragmentBytes - 1) / kFragmentBytes;
    for (size_t index = 0; index < count; ++index) {
        const uint32_t now = leaseTime(lease);
        if (!now || now >= lease.expires || !modem.operationTimeLeft(1)) return false;
        const size_t offset = index * kFragmentBytes;
        JsonDocument body;
        body["phase"] = cutover ? "cutover" : "probe";
        body["signature"] = signature;
        body["catalog"] = encode(candidate.catalog.data() + offset,
            std::min(kFragmentBytes, candidate.catalog.size() - offset));
        body["part"] = index;
        body["parts"] = count;
        std::string encoded;
        if (!serializeJson(body, encoded) || encoded.size() > Nbiot::kMaxPublishPayloadBytes ||
                !modem.mqttPublish(destination.c_str(), encoded.c_str(), 1)) return false;
    }
    return true;
}

}  // namespace

const char* request(const Transport& transport, std::string& request_id, std::string& catalog_tag, std::string& csr) {
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    if (!mqttidentity::replacementRequest(csr)) return "replacement_mqtt_csr_failed";
    request_id = candidate.request_id;
    catalog_tag = candidate.catalog_tag;
    return nullptr;
}

const char* catalog(const Transport& transport, std::string& binary) {
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    binary = std::move(candidate.catalog);
    return nullptr;
}

const char* prove(const Transport& transport, bool cutover, const char* json, size_t size,
                  std::string& encoded_signature) {
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    JsonDocument document;
    if (!json || !size || deserializeJson(document, json, size, DeserializationOption::NestingLimit(12)))
        return "replacement_mqtt_offer_invalid";
    const auto request = document.as<JsonObjectConst>();
    Lease lease;
    Challenge challenge;
    Prepared preparation;
    if (cutover) {
        lease = accepted_probe;
        if (const char* failed = secondChallenge(request, candidate, lease, challenge, preparation)) return failed;
    } else if (const char* failed = firstChallenge(request, candidate, lease, challenge)) {
        return failed;
    }
    document.clear();
    std::string private_der, private_pem, signature;
    if (!mqttidentity::replacementKey(private_der)) return "replacement_mqtt_key_unavailable";
    mqttcredentials::CertificateInfo certificate;
    const uint32_t now = leaseTime(lease);
    const bool certificate_ok = now && now < lease.expires && mqttcredentials::verify(lease.certificate,
        lease.issuer_root, lease.ca, candidate.device, private_der, now, certificate) &&
        certificate.fingerprint == lease.fingerprint;
    if (certificate_ok) {
        const auto domain = cutover ? std::string(kCutoverDomain, sizeof(kCutoverDomain))
                                     : std::string(kProbeDomain, sizeof(kProbeDomain));
        if (mqttcredentials::signProof(private_der, domain + challenge.raw, entropy, signature)) {
            private_pem = mqttcredentials::privatePem(private_der);
        }
    }
    clear(private_der);
    if (private_pem.empty() || signature.empty()) return "replacement_mqtt_identity_invalid";
    const auto encoded = encode(signature.data(), signature.size());
    Nbiot modem;
    modem.setOperationWindow(std::min(kNetworkDeadlineMs, (lease.expires - now) * 1000));
    const bool connected = activateModem(modem, transport, candidate, lease, private_pem);
    clear(private_pem);
    const bool published = connected && !encoded.empty() && publishFragments(modem, candidate, lease, cutover, encoded);
    modem.setOperationWindow(80000);
    modem.mqttDisconnect();
    const uint32_t confirmed = leaseTime(lease);
    if (!published || !confirmed || confirmed >= lease.expires ||
            (cutover && confirmed >= preparation.expires)) return "replacement_mqtt_not_confirmed";
    if (cutover) {
        const mqttidentity::ReplacementCredentials credentials{candidate.request_id, candidate.deployment,
            candidate.broker, lease.certificate, lease.issuer_root, lease.ca, lease.fingerprint, candidate.port};
        if (!mqttidentity::stageReplacement(candidate.receipt, preparation.hash, credentials, confirmed))
            return "replacement_mqtt_stage_failed";
        accepted_prepare = std::move(preparation);
    } else {
        accepted_probe = std::move(lease);
        accepted_prepare = {};
    }
    encoded_signature = encoded;
    return nullptr;
}

const char* commit(const Transport& transport, const char* json, size_t size, bool& restart) {
    restart = false;
    JsonDocument document;
    if (!json || !size || deserializeJson(document, json, size, DeserializationOption::NestingLimit(2)) ||
            document.as<JsonObjectConst>().size() != 1) return "replacement_mqtt_commit_invalid";
    const auto packet = decode(document["ticket"] | "", replacement::kEvidenceTicketBytes);
    std::array<uint8_t, 32> hash{};
    if (packet.size() != replacement::kEvidenceTicketBytes || !digest(packet, hash))
        return "replacement_mqtt_commit_invalid";
    const auto fingerprint = toHex(hash);
    configstore::ReplacementReceipt finished;
    if (configstore::releasedReplacementReceipt(finished)) {
        return mqttidentity::replacementReleaseMatches(finished, fingerprint) ? nullptr : "replacement_mqtt_commit_invalid";
    }

    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    const auto& lease = accepted_probe;
    const auto& prepared = accepted_prepare;
    const uint32_t now = leaseTime(lease);
    if (prepared.hash.empty() || !now || now >= prepared.expires || now >= lease.expires ||
            lease.operation != candidate.operation || lease.request_id != candidate.request_id ||
            lease.evidence.bootId != candidate.boot || toHex(lease.evidence.catalogTag) != candidate.catalog_tag ||
            !matchPermit(lease.permit, candidate) || now > UINT32_MAX - kMaximumClockSkew)
        return "replacement_mqtt_prepare_required";
    VerifiedTicket result;
    if (replacement::verifyTicket(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(),
            Phase::Commit, lease.trust, now + kMaximumClockSkew, result) != replacement::VerifyResult::Valid)
        return "replacement_mqtt_commit_invalid";
    const auto& claims = result.claims();
    if (!(static_cast<const replacement::AttemptIdentity&>(claims) == lease.permit.claims()) ||
            claims.issuedAt < prepared.issued || claims.expiresAt > prepared.expires ||
            claims.expiresAt > lease.permit.claims().expiresAt || !sameEvidence(lease.evidence, claims.evidence))
        return "replacement_mqtt_commit_invalid";
    if (!mqttidentity::prepareReplacementRelease(candidate.receipt, prepared.hash, fingerprint))
        return "replacement_mqtt_release_storage_failed";

    const uint32_t apply_time = leaseTime(lease);
    if (!apply_time || apply_time >= claims.expiresAt || apply_time >= prepared.expires)
        return "replacement_mqtt_commit_expired";
    const auto* failed = configstore::releaseVerifiedReplacement(candidate.receipt);
    restart = !failed || configstore::replacementState() == configstore::ReplacementState::Blocked;
    return failed;
}

const char* resumeChallenge(const Transport& transport, std::string& request_id, std::string& catalog_tag,
                            std::string& nonce) {
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    const auto now_ms = static_cast<uint64_t>(esp_timer_get_time() / 1000);
    const bool waiting = !resume_lease.issued && now_ms - resume_lease.started_ms < replacement::kMaxTtl * 1000;
    if (!matchesResume(resume_lease, candidate) || (!waiting && !resumeTime(resume_lease))) {
        ResumeLease fresh;
        fresh.operation = candidate.operation;
        fresh.request_id = candidate.request_id;
        fresh.started_ms = now_ms;
        fresh.evidence.bootId = candidate.boot;
        auto& next_nonce = fresh.evidence.nonce;
        if (!deviceid::parse(candidate.catalog_tag.c_str(), fresh.evidence.catalogTag.size(), fresh.evidence.catalogTag.data()) ||
                !replacement::replacementRandom(next_nonce.data(), next_nonce.size()) ||
                std::all_of(next_nonce.begin(), next_nonce.end(), [](uint8_t value) { return value == 0; }) ||
                next_nonce == resume_lease.evidence.nonce) return "replacement_mqtt_challenge_invalid";
        resume_lease = std::move(fresh);
    }
    request_id = candidate.request_id;
    catalog_tag = candidate.catalog_tag;
    nonce = toHex(resume_lease.evidence.nonce);
    return nullptr;
}

const char* proveResume(const Transport& transport, const char* json, size_t size, std::string& signature) {
    JsonDocument document;
    if (!json || !size || deserializeJson(document, json, size, DeserializationOption::NestingLimit(2)) ||
            document.as<JsonObjectConst>().size() != 2) return "replacement_mqtt_challenge_invalid";
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    const auto packet = decode(document["ticket"] | "", replacement::kEvidenceTicketBytes);
    const std::string fingerprint = document["fingerprint"] | "";
    if (!matchesResume(resume_lease, candidate) || packet.size() != replacement::kEvidenceTicketBytes ||
            !mqttidentity::replacementResumeIdentity(candidate.receipt, candidate.request_id, candidate.deployment,
                                                     fingerprint)) return "replacement_mqtt_challenge_invalid";
    ResumeLease lease = resume_lease;
    if (!deviceid::parse(candidate.deployment.c_str(), lease.trust.deploymentUid.size(), lease.trust.deploymentUid.data()) ||
            !replacement::readReplacementAuthority(lease.trust.deploymentUid, lease.trust.authorityKey))
        return "replacement_mqtt_prepare_invalid";
    std::copy_n(reinterpret_cast<const uint8_t*>(packet.data()) + kTicketGatewayOffset,
                lease.trust.gatewayUid.size(), lease.trust.gatewayUid.begin());
    std::array<uint8_t, 32> hash{};
    VerifiedTicket result;
    const uint32_t issued = ticketIssuedAt(packet);
    if (issued < kMinUtc || !digest(packet, hash) ||
            replacement::verifyTicket(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(),
                Phase::MqttPrepare, lease.trust, issued, result) != replacement::VerifyResult::Valid ||
            !resumeScope(result.claims(), candidate, lease) ||
            (!lease.prepare_hash.empty() && (lease.prepare_hash != toHex(hash) || lease.fingerprint != fingerprint)))
        return "replacement_mqtt_prepare_invalid";
    lease.scope = result.claims();
    lease.issued = issued;
    lease.expires = result.claims().expiresAt;
    lease.fingerprint = fingerprint;
    lease.prepare_hash = toHex(hash);
    if (!resumeTime(lease)) return "replacement_mqtt_commit_expired";

    std::string key, proof;
    const bool signed_proof = mqttidentity::replacementKey(key) &&
        mqttcredentials::signProof(key, std::string(kResumeDomain, sizeof(kResumeDomain)) + packet, entropy, proof);
    clear(key);
    if (!signed_proof || !resumeTime(lease)) return "replacement_mqtt_identity_invalid";
    signature = encode(proof.data(), proof.size());
    if (signature.empty()) return "replacement_mqtt_identity_invalid";
    resume_lease = std::move(lease);
    return nullptr;
}

const char* commitResume(const Transport& transport, const char* json, size_t size, bool& restart) {
    restart = false;
    JsonDocument document;
    if (!json || !size || deserializeJson(document, json, size, DeserializationOption::NestingLimit(2)) ||
            document.as<JsonObjectConst>().size() != 1) return "replacement_mqtt_commit_invalid";
    const auto packet = decode(document["ticket"] | "", replacement::kEvidenceTicketBytes);
    std::array<uint8_t, 32> hash{};
    if (packet.size() != replacement::kEvidenceTicketBytes || !digest(packet, hash))
        return "replacement_mqtt_commit_invalid";
    const auto commit_hash = toHex(hash);
    configstore::ReplacementReceipt finished;
    if (configstore::releasedReplacementReceipt(finished)) {
        return mqttidentity::replacementReleaseMatches(finished, commit_hash) ? nullptr : "replacement_mqtt_commit_invalid";
    }
    Candidate candidate;
    if (const char* failed = loadCandidate(transport, candidate)) return failed;
    const uint32_t now = resumeTime(resume_lease);
    VerifiedTicket result;
    if (!now || !matchesResume(resume_lease, candidate) || resume_lease.prepare_hash.empty() ||
            replacement::verifyTicket(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(),
                Phase::Commit, resume_lease.trust, ticketIssuedAt(packet), result) != replacement::VerifyResult::Valid ||
            !resumeScope(result.claims(), candidate, resume_lease) ||
            !(static_cast<const replacement::AttemptIdentity&>(result.claims()) == resume_lease.scope) ||
            result.claims().issuedAt < resume_lease.issued || result.claims().expiresAt > resume_lease.expires ||
            now >= result.claims().expiresAt)
        return "replacement_mqtt_commit_invalid";
    if (!mqttidentity::prepareReplacementResume(candidate.receipt, resume_lease.fingerprint, commit_hash))
        return "replacement_mqtt_release_storage_failed";
    const uint32_t apply_time = resumeTime(resume_lease);
    if (!apply_time || apply_time >= result.claims().expiresAt) return "replacement_mqtt_commit_expired";
    const auto* failed = configstore::releaseVerifiedReplacement(candidate.receipt);
    restart = !failed || configstore::replacementState() == configstore::ReplacementState::Blocked;
    return failed;
}

}  // namespace mqttreplacement
