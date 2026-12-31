"""Ejecuta la generación y validación del firmware con mbedTLS nativo de la misma versión."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'gateway/pi-web/tests'))
sys.path.insert(0, str(ROOT / 'gateway/pi-service'))
from test_cloud_client import TestAuthority
from certificate_root_transition import sign as sign_transition

DRIVER = r'''
#include "mqtt_credentials.h"
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <fstream>
#include <iterator>
#include <iostream>
#include <sys/stat.h>
std::string read(const char* path) { std::ifstream input(path,std::ios::binary); return {std::istreambuf_iterator<char>(input),{}}; }
int main(int argc,char** argv) {
 if(argc<5) return 2;
 if(std::string(argv[1])=="select-root" && argc==5) {
  const auto chosen=mqttcredentials::selectServerRoot(read(argv[2]),argv[3],std::stoull(argv[4]));
  if(chosen.empty()) return 1;
  std::cout<<chosen;
  return 0;
 }
 if(std::string(argv[1])=="transition" && argc==8) {
  std::ifstream proof(argv[6]);
  mqttcredentials::RootTransition transition;
  std::string expires;
  std::getline(proof,transition.deployment); std::getline(proof,transition.previous);
  std::getline(proof,transition.next); std::getline(proof,transition.signature); std::getline(proof,expires);
  transition.valid_until=std::stoull(expires);
  return mqttcredentials::verifyRootTransition(read(argv[3]),read(argv[4]),read(argv[5]),
                                                 argv[2],transition,std::stoull(argv[7])) ? 0 : 1;
 }
 std::string key=read(argv[3]);
 if(std::string(argv[1])=="create") {
  mbedtls_entropy_context entropy; mbedtls_entropy_init(&entropy);
  mbedtls_ctr_drbg_context random; mbedtls_ctr_drbg_init(&random);
  if(mbedtls_ctr_drbg_seed(&random,mbedtls_entropy_func,&entropy,nullptr,0)) return 3;
  std::string csr;
  const bool valid=mqttcredentials::makeRequest(key,argv[2],mbedtls_ctr_drbg_random,&random,csr);
  mbedtls_ctr_drbg_free(&random); mbedtls_entropy_free(&entropy);
  if(!valid) return 1;
  std::ofstream output(argv[3],std::ios::binary); chmod(argv[3],0600); output.write(key.data(),key.size()); output.close();
  std::ofstream request(argv[4]); request<<csr;
  return 0;
 }
 if(argc!=8) return 2;
 mqttcredentials::CertificateInfo info;
 const bool valid=mqttcredentials::verify(read(argv[4]),read(argv[5]),read(argv[6]),argv[2],key,std::stoull(argv[7]),info);
 if(!valid) return 1;
 std::cout<<info.not_after<<" "<<mqttcredentials::renewalAt(info.not_after)<<" "<<info.fingerprint<<"\n";
 return 0;
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'mbedTLS nativo de pruebas no configurado')
class MqttCredentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='modulinkr-native-mqtt-')
        cls.addClassCleanup(cls.directory.cleanup)
        root = Path(cls.directory.name)
        source = root / 'driver.cpp'
        source.write_text(DRIVER)
        cls.binary = root / 'credentials'
        dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O2',
            '-I', str(ROOT / 'nodo/src'), '-I', str(dependency / 'include'), str(source),
            str(ROOT / 'nodo/src/mqtt_credentials.cpp'), '-L', str(dependency / 'library'),
            '-lmbedx509', '-lmbedcrypto', '-o', str(cls.binary)], check=True, capture_output=True)

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='modulinkr-native-certificate-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.uid = '112233445566'
        self.private, self.csr = self.root / 'private.der', self.root / 'request.pem'
        subprocess.run([str(self.binary), 'create', self.uid, str(self.private), str(self.csr)], check=True, capture_output=True)
        self.authority = TestAuthority(self.root)
        self.request = x509.load_pem_x509_csr(self.csr.read_bytes())
        self.now = datetime.now(timezone.utc)

    def sign(self, *, uid=None, usage=ExtendedKeyUsageOID.CLIENT_AUTH, expired=False, ca=False, key=None, days=365):
        return (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'supernode-mqtt-' + (uid or self.uid))]))
            .issuer_name(self.authority.name).public_key(key or self.request.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(self.now - timedelta(days=2)).not_valid_after(self.now + timedelta(days=-1 if expired else days))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([usage]), False)
            .sign(self.authority.key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))

    def verify(self, certificate, uid=None, root=None, server_ca=None):
        path = self.root / 'leaf.pem'
        path.write_bytes(certificate)
        return subprocess.run([str(self.binary), 'verify', uid or self.uid, str(self.private), str(path),
            str(root or self.authority.root), str(server_ca or self.authority.root), str(int(self.now.timestamp()))], capture_output=True, text=True)

    def test_csr_is_a_real_signed_rsa_request_and_fits_the_sim7028_packet(self):
        self.assertTrue(self.request.is_signature_valid)
        self.assertEqual(self.request.public_key().key_size, 2048)
        self.assertEqual(self.request.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value, 'supernode-mqtt-' + self.uid)
        self.assertEqual(len(self.request.extensions), 0)
        key = self.private.read_bytes()
        self.assertEqual(self.private.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('PRIVATE KEY', self.csr.read_text())
        subprocess.run([str(self.binary), 'create', self.uid, str(self.private), str(self.csr)], check=True, capture_output=True)
        self.assertEqual(self.private.read_bytes(), key)
        import base64
        for key in ('previous_fingerprint', 'expected_fingerprint'):
            packet = json.dumps({'request_id': 'a' * 32, key: 'b' * 64,
                'csr_der': base64.b64encode(self.request.public_bytes(serialization.Encoding.DER)).decode()},
                separators=(',', ':'))
            self.assertLessEqual(len(packet), 1024)

    def test_valid_chain_key_and_profile_return_expiry_and_ninety_day_margin(self):
        response = self.verify(self.sign())
        self.assertEqual(response.returncode, 0, response.stderr)
        expiry, renewal, fingerprint = response.stdout.split()
        self.assertEqual(int(expiry) - int(renewal), 90 * 86400)
        self.assertEqual(len(fingerprint), 64)
        self.assertLessEqual(int(expiry) - int(self.now.timestamp()), 365 * 86400)

    def test_wrong_identity_key_ca_purpose_expiry_and_oversized_validity_are_rejected(self):
        for options in ({'uid': 'aabbccddeeff'}, {'usage': ExtendedKeyUsageOID.SERVER_AUTH}, {'expired': True},
                        {'ca': True}, {'key': self.authority.key.public_key()}, {'days': 366}):
            self.assertNotEqual(self.verify(self.sign(**options)).returncode, 0, options)
        foreign_directory = self.root / 'foreign'; foreign_directory.mkdir()
        foreign = TestAuthority(foreign_directory)
        self.assertNotEqual(self.verify(self.sign(), root=foreign.root).returncode, 0)
        leaf_as_ca = self.root / 'invalid-ca.pem'; leaf_as_ca.write_bytes(self.sign())
        self.assertNotEqual(self.verify(self.sign(), server_ca=leaf_as_ca).returncode, 0)

    def test_root_transition_requires_the_old_issuing_chain_and_exact_deployment_and_root(self):
        window = dict(begin=self.now - timedelta(minutes=1), end=self.now + timedelta(days=6))
        def certificate(subject, signer, key, signing_key, ca, depth=None):
            return (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
                .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, signer)]))
                .public_key(key).serial_number(x509.random_serial_number())
                .not_valid_before(window['begin']).not_valid_after(window['end'])
                .add_extension(x509.BasicConstraints(ca=ca, path_length=depth), True)
                .sign(signing_key, hashes.SHA256()))
        old, new, issuer = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
        previous = certificate('old-root', 'old-root', old.public_key(), old, True, 1)
        upcoming = certificate('new-root', 'new-root', new.public_key(), new, True, 1)
        issuing = certificate('issuer', 'old-root', issuer.public_key(), old, True, 0)
        wrong_issuer = certificate('issuer', 'new-root', issuer.public_key(), new, True, 0)
        leaf = certificate('supernode-mqtt-' + self.uid, 'issuer', self.request.public_key(), issuer, False)
        encoding = serialization.Encoding.PEM
        old_path, new_path, chain, proof_path = (self.root / name for name in ('old.pem', 'new.pem', 'chain.pem', 'proof'))
        old_path.write_bytes(previous.public_bytes(encoding))
        new_path.write_bytes(upcoming.public_bytes(encoding))
        chain.write_bytes(leaf.public_bytes(encoding) + issuing.public_bytes(encoding))
        now = int(self.now.timestamp())
        proof = sign_transition(self.uid, previous, upcoming, issuing, issuer, now=now)

        def check(values, at=now):
            proof_path.write_text('\n'.join(str(values[key]) for key in
                ('deployment_id', 'previous_root', 'next_root', 'signature', 'valid_until')))
            return subprocess.run([str(self.binary), 'transition', self.uid, str(old_path), str(new_path),
                                   str(chain), str(proof_path), str(at)], capture_output=True).returncode

        self.assertEqual(check(proof), 0)
        self.assertNotEqual(check(proof, proof['valid_until']), 0)
        for replacement in ({'deployment_id': '01' * 6}, {'next_root': '01' * 32},
                            {'signature': 'YQ=='}, {'valid_until': now + 100}):
            self.assertNotEqual(check({**proof, **replacement}), 0)
        chain.write_bytes(leaf.public_bytes(encoding) + wrong_issuer.public_bytes(encoding))
        self.assertNotEqual(check(proof), 0)
        chain.write_bytes(leaf.public_bytes(encoding))
        self.assertNotEqual(check(proof), 0)

    def test_public_probe_selects_one_root_by_exact_der_fingerprint(self):
        other_directory = self.root / 'other-root'
        other_directory.mkdir()
        other = TestAuthority(other_directory)
        certificate_bundle = self.root / 'public-roots.pem'
        certificate_bundle.write_bytes(self.authority.root.read_bytes() + other.root.read_bytes())
        arguments = [str(self.binary), 'select-root', str(certificate_bundle)]
        deadline = str(int(self.now.timestamp()))
        fingerprint = other.cert.fingerprint(hashes.SHA256()).hex()
        result = subprocess.run([*arguments, fingerprint, deadline], check=True, capture_output=True)
        self.assertEqual(x509.load_pem_x509_certificates(result.stdout), [other.cert])
        self.assertNotEqual(subprocess.run([*arguments, '0'*64, deadline], capture_output=True).returncode, 0)


if __name__ == '__main__': unittest.main()
