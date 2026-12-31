"""Integración con la CA local; la clave emisora permanece en step-ca."""
from __future__ import annotations

import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time

import httpx
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

from .configuration import protected_value
from .certificate_policy import CLIENT_VALIDITY_DAYS, CLIENT_VALIDITY_STEP, SECONDS_PER_DAY
from .errors import ApiError
from .identities import PERMISSIONS, valid_uid


def certificate_subject(device_uid, purpose):
    if not valid_uid(device_uid) or purpose not in PERMISSIONS:
        raise ApiError(400, 'certificate_identity_invalid')
    return purpose.replace('_', '-') + '-' + device_uid


def validate_request(pem, device_uid, purpose):
    try:
        if not isinstance(pem, str) or not 1 <= len(pem.encode()) <= 16384:
            raise ValueError()
        csr = x509.load_pem_x509_csr(pem.encode())
        if not csr.is_signature_valid:
            raise ValueError()
        expected = certificate_subject(device_uid, purpose)
        if csr.subject != x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, expected)]):
            raise ValueError()
        # La CA aplica el perfil del servicio; la CSR no solicita privilegios o nombres adicionales.
        if len(csr.extensions):
            raise ValueError()
        key = csr.public_key()
        if isinstance(key, rsa.RSAPublicKey):
            if key.key_size not in (2048, 3072, 4096):
                raise ValueError()
        elif not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError()
        return csr
    except (ValueError, TypeError, x509.DuplicateExtension):
        raise ApiError(400, 'certificate_request_invalid') from None


def validate_certificate(pem, csr, device_uid, purpose):
    try:
        cert = x509.load_pem_x509_certificate(pem.encode())
        if cert.subject != x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, certificate_subject(device_uid, purpose))]):
            raise ValueError()
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        if cert.public_key().public_bytes(encoding, form) != csr.public_key().public_bytes(encoding, form):
            raise ValueError()
        if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError()
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if set(usage) != {ExtendedKeyUsageOID.CLIENT_AUTH}:
            raise ValueError()
        now = time.time()
        if not cert.not_valid_before_utc.timestamp() <= now < cert.not_valid_after_utc.timestamp() <= now + CLIENT_VALIDITY_DAYS * SECONDS_PER_DAY + 60:
            raise ValueError()
        return cert
    except (ValueError, x509.ExtensionNotFound):
        raise ApiError(502, 'issuer_certificate_invalid') from None


class StepIssuer:
    def __init__(self, settings, client=None):
        self.settings, self.client = settings, client
        self.lock = threading.Lock()

    def issue(self, pem, device_uid, purpose):
        csr = validate_request(pem, device_uid, purpose)
        # Solo se escribe la CSR pública. Los tokens se mantienen en memoria y no pasan por argv.
        try:
            from .equipment_authority import PURPOSES, remote_certificate
            if purpose in PURPOSES:
                certificate = remote_certificate(self.settings, pem, device_uid, purpose, csr)
                if certificate is not None:
                    return certificate
            protected_value(self.settings.ca_password_file)
            with self.lock:
                if self.client is None:
                    context = ssl.create_default_context(cafile=self.settings.ca_root)
                    self.client = httpx.Client(verify=context, timeout=20, trust_env=False, follow_redirects=False)
            with tempfile.TemporaryDirectory(prefix='modulinkr-csr-') as directory:
                filename = Path(directory) / 'request.pem'
                filename.write_text(pem)
                result = subprocess.run([
                    'step', 'ca', 'token', certificate_subject(device_uid, purpose),
                    '--provisioner', 'modulinkr', '--password-file', self.settings.ca_password_file,
                    '--ca-url', self.settings.ca_url, '--root', self.settings.ca_root,
                    '--cnf-file', str(filename),
                ], env={**os.environ, 'STEPPATH': self.settings.ca_path},
                    capture_output=True, text=True, timeout=15, check=False)
                if result.returncode or not 1 <= len(result.stdout.strip()) <= 8192:
                    raise ApiError(503, 'issuer_authorization_unavailable')
                response = self.client.post(self.settings.ca_url + '/1.0/sign',
                    json={'csr': pem, 'ott': result.stdout.strip(), 'notAfter': CLIENT_VALIDITY_STEP})
            if response.status_code != 201:
                raise ApiError(503, 'issuer_signing_unavailable')
            result = response.json()
            certificate, intermediate = result['crt'], result['ca']
            if not isinstance(certificate, str) or not isinstance(intermediate, str) or len(certificate + intermediate) > 32768:
                raise ValueError()
            validate_certificate(certificate, csr, device_uid, purpose)
            return certificate.rstrip() + '\n' + intermediate.rstrip() + '\n'
        except ApiError:
            raise
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired, httpx.HTTPError):
            raise ApiError(503, 'issuer_unavailable') from None

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client = None

    def revoke(self, serial):
        if not isinstance(serial, str) or not serial.isdecimal() or len(serial) > 64:
            raise ApiError(400, 'certificate_serial_invalid')
        try:
            protected_value(self.settings.ca_password_file)
            result = subprocess.run(['step', 'ca', 'token', serial, '--revoke', '--provisioner', 'modulinkr',
                '--password-file', self.settings.ca_password_file, '--ca-url', self.settings.ca_url,
                '--root', self.settings.ca_root], env={**os.environ, 'STEPPATH': self.settings.ca_path},
                capture_output=True, text=True, timeout=15, check=False)
            if result.returncode or not 1 <= len(result.stdout.strip()) <= 8192:
                raise ValueError()
            context = ssl.create_default_context(cafile=self.settings.ca_root)
            with httpx.Client(verify=context, timeout=15, trust_env=False) as client:
                response = client.post(self.settings.ca_url + '/1.0/revoke',
                    json={'serial': serial, 'ott': result.stdout.strip(), 'reasonCode': 1, 'passive': True})
            if response.status_code != 200:
                raise ValueError()
        except (OSError, ValueError, httpx.HTTPError, subprocess.SubprocessError):
            raise ApiError(503, 'issuer_revocation_unavailable') from None
