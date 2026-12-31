"""Comprueba el intercambio sellado entre el Gateway y el firmware del Atom."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_gateway_recovery_key import NVS, ROOT, SOURCE


ARDUINO = r'''
#pragma once
#include <cstddef>
#include <cstdint>
class HardwareSerial;
uint32_t millis();
'''

PREFERENCES = r'''
#pragma once
#include <cassert>
#include <cstring>
#include <string>
#include <vector>

struct Preferences {
    inline static unsigned authority_writes = 0;
    inline static bool allow_authority_write = true;
    bool begin(const char* name, bool) {
        authority = std::string(name) == "replace-auth";
        return authority || std::string(name) == "ml-cfg-backup";
    }
    bool isKey(const char* key) { return getBytesLength(key) != 0; }
    std::size_t getBytesLength(const char* key) {
        assert(!std::strcmp(key, authority ? "authority" : "key-v1"));
        return record().size();
    }
    std::size_t getBytes(const char* key, void* output, std::size_t length) {
        if (getBytesLength(key) != length) return 0;
        std::memcpy(output, record().data(), length);
        return length;
    }
    std::size_t putBytes(const char* key, const void* input, std::size_t length) {
        assert(!std::strcmp(key, authority ? "authority" : "key-v1"));
        if (authority && !allow_authority_write) return 0;
        const auto* bytes = static_cast<const std::uint8_t*>(input);
        record().assign(bytes, bytes + length);
        if (authority) ++authority_writes;
        return length;
    }
private:
    bool authority = false;
    std::vector<std::uint8_t>& record() const {
        static std::vector<std::uint8_t> authority_bytes, key_bytes;
        return authority ? authority_bytes : key_bytes;
    }
};
'''

DRIVER = r'''
#include "configstore.h"
#include "gateway_recovery_key.h"
#include "remote_config_backup.h"
#include "replacement_candidate.h"

#include <Preferences.h>
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>

#include <nvs.h>

namespace {
std::vector<std::uint8_t> stored;
unsigned writes = 0;

bool fixedScalar(std::uint8_t* output, std::size_t size) {
    std::fill_n(output, size, 0x28);
    return true;
}
}

int nvs_open(const char* name, unsigned mode, nvs_handle_t* handle) {
    assert(!std::strcmp(name, "ml-gw-recovery"));
    *handle = mode;
    return ESP_OK;
}
int nvs_get_blob(nvs_handle_t, const char* key, void* output, std::size_t* length) {
    assert(!std::strcmp(key, "device-key-v1"));
    if (stored.empty()) return ESP_ERR_NVS_NOT_FOUND;
    if (*length < stored.size()) return ESP_ERR_NVS_INVALID_LENGTH;
    *length = stored.size();
    std::memcpy(output, stored.data(), stored.size());
    return ESP_OK;
}
int nvs_set_blob(nvs_handle_t mode, const char* key, const void* input, std::size_t length) {
    assert(mode == NVS_READWRITE && !std::strcmp(key, "device-key-v1"));
    const auto* bytes = static_cast<const std::uint8_t*>(input);
    stored.assign(bytes, bytes + length);
    ++writes;
    return ESP_OK;
}
int nvs_commit(nvs_handle_t mode) { assert(mode == NVS_READWRITE); return ESP_OK; }
void nvs_close(nvs_handle_t) {}

void esp_fill_random(void* output, std::size_t length) {
    std::random_device random;
    auto* bytes = static_cast<std::uint8_t*>(output);
    for (std::size_t i = 0; i < length; ++i) bytes[i] = static_cast<std::uint8_t>(random());
}

namespace configstore {
UsbReceipt usb;
bool delivered = false;
const UsbReceipt& usbReceipt() { return usb; }
bool acknowledgeUsbBackup(const char* operation, const char* digest) {
    assert(!std::strcmp(operation, usb.operation_id) && !std::strcmp(digest, usb.config_hash));
    delivered = true;
    return true;
}
RemoteBackupReceipt remoteBackup(const uint8_t*, const uint8_t*, uint8_t) { std::abort(); }
char* readRemoteBackup(const uint8_t*, std::size_t&) { std::abort(); }
bool acknowledgeRemoteBackup(const uint8_t*, uint8_t) { std::abort(); }
}

int main() {
    using namespace remotebackup;
    const Device device{{1, 2, 3, 4, 5, 6}, {0x11, 0x22, 0x33, 0x44, 0x55, 0x66}, 7, 19};
    assert(replacement::seedReplacementRandom());
    Key backup_key{}, seal_key{};
    std::array<std::uint8_t, kRecoveryQueryBytes> wire{}, different_authority{};
    std::array<std::uint8_t, kQueryBytes> diagnostic_wire{};
    assert(std::fread(backup_key.data(), 1, backup_key.size(), stdin) == backup_key.size());
    assert(std::fread(wire.data(), 1, wire.size(), stdin) == wire.size());
    assert(std::fread(diagnostic_wire.data(), 1, diagnostic_wire.size(), stdin) == diagnostic_wire.size());
    assert(std::fread(different_authority.data(), 1, different_authority.size(), stdin) == different_authority.size());

    Query query;
    assert(!authenticateQuery(device, wire.data(), wire.size(), query, seal_key));
    assert(setKey(device, backup_key));
    auto other = device;
    ++other.uid[5];
    assert(!authenticateQuery(other, wire.data(), wire.size(), query, seal_key));
    auto tampered = wire;
    tampered[4] ^= 1;
    assert(!authenticateQuery(device, tampered.data(), tampered.size(), query, seal_key));
    tampered = wire;
    tampered[8 + kOperationBytes + kChallengeBytes] = static_cast<std::uint8_t>(Action::Ack);
    assert(!authenticateQuery(device, tampered.data(), tampered.size(), query, seal_key));
    tampered = wire;
    tampered[kQueryFieldsBytes + 1] ^= 1;
    assert(!authenticateQuery(device, tampered.data(), tampered.size(), query, seal_key));
    assert(authenticateQuery(device, wire.data(), wire.size(), query, seal_key));
    assert(query.action == Action::RecoveryIdentity && query.has_authority);

    const gateway_recovery_key::Uid uid{0x11, 0x22, 0x33, 0x44, 0x55, 0x66};
    gateway_recovery_key::PublicKey recognized{};
    const replacement::Uid deployment{1, 2, 3, 4, 5, 6};
    replacement::AuthorityKey authorized{};
    std::size_t length = 99;
    assert(!sealResponse(device, query, seal_key, length) && length == 0 && writes == 0);
    assert(Preferences::authority_writes == 0);
    assert(gateway_recovery_key::prepare(uid, fixedScalar, recognized) == gateway_recovery_key::Status::Ready);
    Query diagnostic;
    assert(authenticateQuery(device, diagnostic_wire.data(), diagnostic_wire.size(), diagnostic, seal_key));
    assert(!diagnostic.has_authority && !sameQuery(query, diagnostic));
    assert(!sealResponse(device, diagnostic, seal_key, length) && length == 0);
    assert(!replacement::readReplacementAuthority(deployment, authorized));

    Preferences::allow_authority_write = false;
    assert(!sealResponse(device, query, seal_key, length) && length == 0);
    assert(Preferences::authority_writes == 0);
    Preferences::allow_authority_write = true;
    auto* response = sealResponse(device, query, seal_key, length);
    assert(response && length == 130 && writes == 1);
    assert(Preferences::authority_writes == 1);
    assert(replacement::readReplacementAuthority(deployment, authorized) && authorized == query.authority);
    assert(std::fwrite(response, 1, length, stdout) == length);
    std::free(response);
    response = sealResponse(device, query, seal_key, length);
    assert(response && length == 130 && Preferences::authority_writes == 1);
    std::free(response);
    response = sealResponse(device, diagnostic, seal_key, length);
    assert(response && length == 130 && Preferences::authority_writes == 1);
    std::free(response);

    Query other_query;
    assert(authenticateQuery(device, different_authority.data(), different_authority.size(), other_query, seal_key));
    assert(!sameQuery(query, other_query));
    assert(!sealResponse(device, other_query, seal_key, length) && length == 0);
    assert(replacement::readReplacementAuthority(deployment, authorized) && authorized == query.authority);
    assert(Preferences::authority_writes == 1);

    std::array<std::uint8_t, kQueryBytes> ack{};
    assert(std::fread(ack.data(), 1, ack.size(), stdin) == ack.size());
    auto& usb = configstore::usb;
    usb.origin = device.origin;
    usb.state = configstore::UsbState::Confirmed;
    std::memset(usb.operation_id, 'a', 32);
    std::memset(usb.config_hash, 'b', 64);
    assert(!authenticateQuery(other, ack.data(), ack.size(), query, seal_key));
    usb.operation_id[0] = 'c';
    assert(!authenticateQuery(device, ack.data(), ack.size(), query, seal_key));
    usb.operation_id[0] = 'a';
    usb.config_hash[0] = 'c';
    assert(!authenticateQuery(device, ack.data(), ack.size(), query, seal_key));
    usb.config_hash[0] = 'b';
    assert(authenticateQuery(device, ack.data(), ack.size(), query, seal_key));
    usb.config_hash[0] = 'c';
    assert(!sealResponse(device, query, seal_key, length) && !configstore::delivered);
    usb.config_hash[0] = 'b';
    response = sealResponse(device, query, seal_key, length);
    assert(response && configstore::delivered && std::fwrite(response, 1, length, stdout) == length);
    std::free(response);
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'mbedTLS nativo de pruebas no configurado')
class GatewayRecoveryTransportTests(unittest.TestCase):
    def test_gateway_registers_public_key_from_the_real_atom_response(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        sys.path.insert(0, str(ROOT / 'gateway/pi-service'))
        import identity
        from node_remote_backup import (
            RECOVERY_IDENTITY, RECOVERY_TABLE, USB_ACK, WORK_TABLE, RemoteBackupError, RemoteNodeBackups, Target,
            _open_response, _query,
        )

        def encode_public(key):
            return key.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)

        target = Target('010203040506', '010203040507', 7, '112233445566')
        anchor, other_anchor = (encode_public(ec.generate_private_key(ec.SECP256R1())) for _ in range(2))
        dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        with TemporaryDirectory(prefix='modulinkr-recovery-transport-') as directory:
            path = Path(directory)
            database = path / 'buffer.sqlite'
            gateway = RemoteNodeBackups(database, clock=lambda: 100.0)
            with closing(sqlite3.connect(database)) as conn, conn:
                identity.init(conn)
                conn.execute('CREATE TABLE node_catalog(origin_id INTEGER PRIMARY KEY,t_updated REAL,catalog_json TEXT)')
                conn.executemany('INSERT INTO identity_bindings VALUES (?,?,?,?,?,0)', (
                    (255, target.gateway_uid, 10, 1, 1),
                    (target.node_id, target.device_uid, 19, 1, 1),
                ))
                key = gateway.usb_key(target, conn=conn)
            self.assertIsNone(gateway.start_recovery(target, 'lora'))
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute('BEGIN IMMEDIATE')
                self.assertTrue(gateway.confirm_usb_key(target, hashlib.sha256(key).hexdigest(), conn=conn))

            gateway.install_recovery_authority(target.deployment_id, target.gateway_uid, anchor)
            registered, operation, push = gateway.start_recovery(target, 'lora')
            self.assertEqual((registered, push), (target, None))
            request_id = 0x01020304
            query = gateway.build_recovery_get(target, operation, request_id)
            self.assertEqual(len(query), 138)
            self.assertEqual(query[41:106], anchor)
            scope = (key, target, operation, query[24:40], request_id)
            diagnostic = _query(*scope, 0, RECOVERY_IDENTITY)
            different = _query(*scope, 0, RECOVERY_IDENTITY, other_anchor)

            (path / 'Arduino.h').write_text(ARDUINO)
            (path / 'Preferences.h').write_text(PREFERENCES)
            (path / 'nvs.h').write_text(NVS)
            (path / 'bootloader_random.h').write_text(
                'inline void bootloader_random_enable() {}\ninline void bootloader_random_disable() {}\n')
            (path / 'esp_random.h').write_text('#include <cstddef>\nvoid esp_fill_random(void*, std::size_t);\n')
            driver = path / 'proof.cpp'
            driver.write_text(DRIVER)
            program = path / 'proof'
            files = ('remote_config_backup.cpp', 'gateway_recovery_key.cpp', 'replacement_ticket.cpp',
                     'gateway_recovery_envelope.cpp', 'replacement_candidate.cpp')
            discard_unused = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', directory,
                            '-I', str(SOURCE), '-I', str(dependency / 'include'), str(driver),
                            '-ffunction-sections', discard_unused,
                            *(str(SOURCE / file) for file in files),
                            str(dependency / 'library/libmbedcrypto.a'), '-o', str(program)], check=True)
            usb_scope = (key, target, 'a' * 32, query[24:40], request_id + 1)
            digest = bytes.fromhex('bb' * 32)
            ack = _query(*usb_scope, 0, USB_ACK, usb_digest=digest)
            sealed = subprocess.run([str(program)], input=key + query + diagnostic + different + ack,
                                    stdout=subprocess.PIPE, check=True).stdout
            self.assertEqual(len(sealed), 195)
            self.assertEqual(_open_response(*usb_scope, USB_ACK, sealed[130:]), (5, 19, digest, b''))
            sealed = sealed[:130]
            with self.assertRaises(RemoteBackupError) as error:
                _open_response(*scope, RECOVERY_IDENTITY, sealed, other_anchor)
            self.assertEqual(error.exception.code, 'node_remote_backup_response_invalid')

            with self.assertRaises(RemoteBackupError) as error:
                gateway.accept_recovery(target, operation, request_id, sealed[:-1] + bytes([sealed[-1] ^ 1]))
            self.assertEqual(error.exception.code, 'node_remote_backup_response_invalid')
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute('UPDATE identity_bindings SET boot=20 WHERE origin=?', (target.node_id,))
            with self.assertRaises(RemoteBackupError) as error:
                gateway.accept_recovery(target, operation, request_id, sealed)
            self.assertEqual(error.exception.code, 'node_remote_backup_response_invalid')
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute('UPDATE identity_bindings SET boot=19 WHERE origin=?', (target.node_id,))
            gateway.accept_recovery(target, operation, request_id, sealed)

            scalar = int.from_bytes(b'\x28' * 32, 'big')
            public = encode_public(ec.derive_private_key(scalar, ec.SECP256R1()))
            with closing(sqlite3.connect(database)) as conn:
                self.assertEqual(conn.execute(
                    f'SELECT public_key,boot_id,transport,request_id,challenge FROM {RECOVERY_TABLE}'
                ).fetchall(), [(public, 19, 'lora', None, None)])
                self.assertEqual(conn.execute(f'SELECT COUNT(*) FROM {WORK_TABLE}').fetchone(), (0,))


if __name__ == '__main__':
    unittest.main()
