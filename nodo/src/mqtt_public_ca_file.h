#pragma once

#include <cstring>
#include <mbedtls/md.h>
#include <string>

namespace mqttcredentials {
inline bool isPublicCaFile(const std::string& filename) {
    return filename.size() == 30 && filename.compare(0, 6, "ml-ca-") == 0 &&
        filename.compare(26, 4, ".pem") == 0 &&
        filename.substr(6, 20).find_first_not_of("0123456789abcdef") == std::string::npos;
}

inline std::string publicCaFile(const char* pem) {
    if (!pem || !*pem || std::strlen(pem) > 10240) return {};
    unsigned char digest[32];
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!sha || mbedtls_md(sha, reinterpret_cast<const unsigned char*>(pem), std::strlen(pem), digest)) return {};
    constexpr char hex[] = "0123456789abcdef";
    std::string filename = "ml-ca-";
    for (unsigned index = 0; index < 10; ++index) {
        filename += hex[digest[index] >> 4];
        filename += hex[digest[index] & 15];
    }
    return filename + ".pem";
}
}
