"""Comprueba nombre, SAN, clave y vigencia antes de publicar HTTPS con Python actual."""
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import sys
import tempfile
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from api.configure_proxy import proxy_configuration, server_identity


class ProxyConfigurationTests(unittest.TestCase):
    def test_external_access_methods_have_dedicated_mtls_locations(self):
        config = proxy_configuration('api.example.test', '/tls/server.pem', '/tls/server.key', 'a' * 64)
        self.assertIn("location = /api/v1/external-mqtt/settings {\n        limit_except PUT { deny all; }", config)
        self.assertIn("location ~ ^/api/v1/external-(mqtt|database)/clients/[A-Za-z0-9_-]+$ {\n"
                      "        limit_except DELETE { deny all; }", config)
        self.assertIn("location /api/v1/ {\n        limit_except GET POST { deny all; }", config)
        self.assertIn("location = /api/v1/updates/schedules {\n        limit_except GET POST { deny all; }", config)
        self.assertIn("location ~ ^/api/v1/node-configurations/[0-9]+/activation$ {\n"
                      "        limit_except GET PUT { deny all; }", config)
        self.assertIn("location = /api/v1/external-mcp/settings {\n        limit_except PUT { deny all; }", config)
        self.assertIn("location ~ ^/api/v1/external-mcp/clients/mcp_[0-9a-f]+$ {\n"
                      "        limit_except DELETE { deny all; }", config)
        self.assertNotIn("location /mcp", config)
        self.assertEqual(config.count("limit_except DELETE"), 2)
        self.assertEqual(config.count("limit_except PUT"), 2)

    def test_only_the_exact_series_location_enables_json_compression(self):
        config = proxy_configuration('api.example.test', '/tls/server.pem', '/tls/server.key', 'a' * 64)
        common, locations = config.split('    location = /api/v1/measurements/series {')
        series, locations = locations.split('    location /api/v1/ {')
        other_api, fallback = locations.split('    location / {')
        self.assertEqual([line.strip() for line in series.splitlines() if line.strip().startswith('gzip')],
                         ['gzip on;', 'gzip_min_length 2048;', 'gzip_types application/json;',
                          'gzip_vary on;', 'gzip_comp_level 1;'])
        self.assertNotIn('gzip', common + other_api + fallback)
        for section in (series, other_api):
            self.assertIn('limit_except GET POST { deny all; }', section)
            self.assertIn('proxy_pass http://modulinkr_api_backend;', section)
            self.assertNotIn('proxy_set_header', section)
        for directive in ('ssl_verify_client on;', 'limit_conn modulinkr_api_connections 16;',
                          'limit_req zone=modulinkr_api_rate burst=40 nodelay;', 'proxy_buffering off;',
                          'proxy_set_header X-Modulinkr-Proxy-Key "' + 'a' * 64 + '";',
                          'proxy_set_header X-Modulinkr-Client-Verify $ssl_client_verify;',
                          'proxy_set_header X-Modulinkr-Client-Cert $ssl_client_escaped_cert;'):
            self.assertIn(directive, common)
        self.assertIn('return 404;', fallback)


class ServerIdentityTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.key_file=self.root/'server.key'
        self.key_file.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        self.key_file.chmod(0o600)
        self.certificate=self.root/'server.pem'

    def sign(self,names=None,expired=False):
        now=datetime.now(timezone.utc)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'api.example.test')])
        builder=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(self.key.public_key())
                 .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=2))
                 .not_valid_after(now+timedelta(days=-1 if expired else 2)))
        if names is not None:builder=builder.add_extension(x509.SubjectAlternativeName(names),False)
        self.certificate.write_bytes(builder.sign(self.key,hashes.SHA256()).public_bytes(serialization.Encoding.PEM))

    def test_dns_san_matches_and_another_hostname_is_rejected(self):
        self.sign([x509.DNSName('api.example.test')])
        server_identity('api.example.test',self.certificate,self.key_file)
        with self.assertRaises(ValueError):server_identity('other.example.test',self.certificate,self.key_file)

    def test_wildcard_matches_one_label_and_partial_wildcards_are_rejected(self):
        self.sign([x509.DNSName('*.example.test')])
        server_identity('api.example.test',self.certificate,self.key_file)
        with self.assertRaises(ValueError):server_identity('nested.api.example.test',self.certificate,self.key_file)
        self.sign([x509.DNSName('api*.example.test')])
        with self.assertRaises(ValueError):server_identity('api.example.test',self.certificate,self.key_file)

    def test_ip_requires_its_own_ip_san(self):
        self.sign([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))])
        server_identity('127.0.0.1',self.certificate,self.key_file)
        with self.assertRaises(ValueError):server_identity('127.0.0.2',self.certificate,self.key_file)
        with self.assertRaises(ValueError):server_identity('api.example.test',self.certificate,self.key_file)

    def test_common_name_does_not_replace_a_missing_or_different_san(self):
        for names in (None,[x509.DNSName('other.example.test')]):
            self.sign(names)
            with self.assertRaises(ValueError):server_identity('api.example.test',self.certificate,self.key_file)

    def test_expired_certificate_or_another_private_key_is_rejected(self):
        self.sign([x509.DNSName('api.example.test')],expired=True)
        with self.assertRaises(ValueError):server_identity('api.example.test',self.certificate,self.key_file)
        self.sign([x509.DNSName('api.example.test')])
        other=ec.generate_private_key(ec.SECP256R1())
        self.key_file.write_bytes(other.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        with self.assertRaises(ValueError):server_identity('api.example.test',self.certificate,self.key_file)

    def test_dns_name_is_case_insensitive(self):
        self.sign([x509.DNSName('API.example.test')])
        server_identity('api.Example.test.',self.certificate,self.key_file)


if __name__=='__main__':unittest.main()
