"""Firma y validación separadas del certificado HTTPS del visor."""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
import os
from pathlib import Path
import re
import ssl
import subprocess
from tempfile import TemporaryDirectory
import time

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .configuration import protected_value
from .errors import ApiError

VIEWER_PROVISIONER = 'viewer_https'
VIEWER_PROVISIONER_PASSWORD = '/etc/modulinkr/pki/viewer-provisioner-password'
VIEWER_VALIDITY_DAYS = 365
VIEWER_VALIDITY_STEP = f'{VIEWER_VALIDITY_DAYS * 24}h'
MAX_CSR_BYTES = 16 * 1024
MAX_CHAIN_BYTES = 32 * 1024
MAX_VIEWER_NAMES = 16
DNS_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
CSR_PEM = re.compile(r'-----BEGIN (?:NEW )?CERTIFICATE REQUEST-----\s+[A-Za-z0-9+/=\s]+'
                     r'-----END (?:NEW )?CERTIFICATE REQUEST-----\s*')


@dataclass(frozen=True)
class ViewerCertificate:
    certificate: str
    issuer_root: str | None


def canonical_dns_name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 253:
        raise ValueError('viewer_certificate_dns_invalid')
    value = value.lower()
    if not value.isascii() or not all(DNS_LABEL.fullmatch(label) for label in value.split('.')):
        raise ValueError('viewer_certificate_dns_invalid')
    try:
        ip_address(value)
    except ValueError:
        return value
    raise ValueError('viewer_certificate_dns_invalid')


def canonical_ip_address(value):
    if not isinstance(value, str) or '%' in value:
        raise ValueError('viewer_certificate_ip_invalid')
    return str(ip_address(value))


def _names(document):
    values = tuple(document.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    if not 1 <= len(values) <= MAX_VIEWER_NAMES:
        raise ValueError('viewer_certificate_san_invalid')
    if any(type(value) not in (x509.DNSName, x509.IPAddress) for value in values):
        raise ValueError('viewer_certificate_san_invalid')
    dns = tuple(sorted(canonical_dns_name(value.value) for value in values if type(value) is x509.DNSName))
    ips = tuple(sorted(canonical_ip_address(str(value.value)) for value in values if type(value) is x509.IPAddress))
    if len(dns) != len(set(dns)) or len(ips) != len(set(ips)):
        raise ValueError('viewer_certificate_san_invalid')
    return dns, ips


def _subject_name(csr):
    names = tuple(csr.subject)
    if not names:
        san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        if (san.critical and len(san.value) == 1 and isinstance(san.value[0], x509.DNSName)
                and len(san.value[0].value) > 64):
            return canonical_dns_name(san.value[0].value)
    if len(names) != 1 or names[0].oid != NameOID.COMMON_NAME:
        raise ValueError('viewer_certificate_subject_invalid')
    try:
        return canonical_ip_address(names[0].value)
    except ValueError:
        return canonical_dns_name(names[0].value)


def validate_viewer_csr(pem, policy):
    try:
        if not isinstance(pem, str) or len(pem.encode()) > MAX_CSR_BYTES or not CSR_PEM.fullmatch(pem):
            raise ValueError()
        csr = x509.load_pem_x509_csr(pem.encode())
        if not csr.is_signature_valid or len(csr.extensions) != 1:
            raise ValueError()
        key = csr.public_key()
        if isinstance(key, rsa.RSAPublicKey):
            if key.key_size not in (2048, 3072, 4096):
                raise ValueError()
        elif not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError()
        dns, ips = _names(csr)
        if _subject_name(csr) not in (*dns, *ips):
            raise ValueError()
    except (ValueError, TypeError, UnsupportedAlgorithm, x509.ExtensionNotFound, x509.DuplicateExtension):
        raise ApiError(400, 'viewer_certificate_request_invalid') from None
    if not set(dns) <= set(policy.dns_names) or not set(ips) <= set(policy.ip_addresses):
        raise ApiError(403, 'viewer_certificate_san_not_authorized')
    return csr, dns, ips


def _certificates(pem):
    if not isinstance(pem, str) or not 1 <= len(pem.encode()) <= MAX_CHAIN_BYTES:
        raise ValueError('viewer_certificate_chain_invalid')
    result = x509.load_pem_x509_certificates(pem.encode())
    if not 1 <= len(result) <= 6:
        raise ValueError('viewer_certificate_chain_invalid')
    return result


def _pem(certificates):
    return b''.join(cert.public_bytes(serialization.Encoding.PEM) for cert in certificates).decode('ascii')


def _issued_chain(issued, mode, ca_root):
    chain = _certificates(issued.certificate)
    roots = _certificates(issued.issuer_root) if issued.issuer_root is not None else []
    if mode == 'modulinkr_private':
        if ca_root is None:
            raise ValueError('viewer_certificate_root_invalid')
        with Path(ca_root).open('r', encoding='ascii') as source:
            pinned = _certificates(source.read(MAX_CHAIN_BYTES + 1))
        if roots != pinned:
            raise ValueError('viewer_certificate_root_invalid')
    elif mode == 'public_acme' and roots:
        raise ValueError('viewer_certificate_root_invalid')
    if any(not root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca for root in roots):
        raise ValueError('viewer_certificate_root_invalid')
    while len(chain) > 1 and chain[-1].issuer == chain[-1].subject:
        try:
            chain[-1].verify_directly_issued_by(chain[-1])
        except InvalidSignature:
            break
        chain.pop()
    for child, parent in zip(chain, chain[1:]):
        child.verify_directly_issued_by(parent)
    return chain, roots


def _verify_chain(chain, roots):
    with TemporaryDirectory(prefix='modulinkr-viewer-certificate-') as temporary:
        directory = Path(temporary)
        leaf = directory / 'leaf.pem'
        leaf.write_text(_pem(chain[:1]))
        command = ['openssl', 'verify', '-purpose', 'sslserver']
        if roots:
            trusted = directory / 'trusted.pem'
            trusted.write_text(_pem(roots))
            command += ['-trusted', str(trusted)]
        if len(chain) > 1:
            intermediates = directory / 'intermediates.pem'
            intermediates.write_text(_pem(chain[1:]))
            command += ['-untrusted', str(intermediates)]
        result = subprocess.run([*command, str(leaf)], capture_output=True, check=False, timeout=10)
        if result.returncode:
            raise ValueError('viewer_certificate_chain_invalid')


def validate_viewer_certificate(issued, csr, policy, *, ca_root=None):
    try:
        chain, roots = _issued_chain(issued, policy.mode, ca_root)
        leaf = chain[0]
        encoding, form = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        if leaf.public_key().public_bytes(encoding, form) != csr.public_key().public_bytes(encoding, form):
            raise ValueError()
        if _names(leaf) != (policy.dns_names, policy.ip_addresses):
            raise ValueError()
        if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError()
        usage = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if set(usage) != {ExtendedKeyUsageOID.SERVER_AUTH}:
            raise ValueError()
        now = time.time()
        if not leaf.not_valid_before_utc.timestamp() <= now < leaf.not_valid_after_utc.timestamp():
            raise ValueError()
        if policy.mode == 'modulinkr_private' and leaf.not_valid_after_utc.timestamp() > now + VIEWER_VALIDITY_DAYS * 86400 + 60:
            raise ValueError()
        _verify_chain(chain, roots)
        return ViewerCertificate(_pem(chain), _pem(roots) if roots else None), leaf
    except (OSError, subprocess.TimeoutExpired):
        raise ApiError(503, 'viewer_certificate_verifier_unavailable') from None
    except (AttributeError, ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm,
            x509.ExtensionNotFound, x509.DuplicateExtension):
        raise ApiError(502, 'viewer_certificate_issued_invalid') from None


class ViewerStepIssuer:
    def __init__(self, settings, password_file=VIEWER_PROVISIONER_PASSWORD):
        self.settings = settings
        self.password_file = password_file

    def issue(self, request_id, csr_pem, policy):
        csr, dns, ips = validate_viewer_csr(csr_pem, policy)
        try:
            protected_value(self.password_file)
            with TemporaryDirectory(prefix='modulinkr-viewer-csr-') as directory:
                filename = Path(directory) / 'request.pem'
                filename.write_text(csr_pem)
                command = ['step', 'ca', 'token', _subject_name(csr), '--provisioner', VIEWER_PROVISIONER,
                           '--password-file', str(self.password_file), '--ca-url', self.settings.ca_url,
                           '--root', self.settings.ca_root, '--cnf-file', str(filename)]
                for name in (*dns, *ips):
                    command += ['--san', name]
                token = subprocess.run(command, env={**os.environ, 'STEPPATH': self.settings.ca_path},
                                       capture_output=True, text=True, timeout=15, check=False)
            if token.returncode or not 1 <= len(token.stdout.strip()) <= 8192:
                raise ValueError()
            context = ssl.create_default_context(cafile=self.settings.ca_root)
            with httpx.Client(verify=context, timeout=20, trust_env=False, follow_redirects=False) as client:
                response = client.post(self.settings.ca_url + '/1.0/sign',
                                       json={'csr': csr_pem, 'ott': token.stdout.strip(), 'notAfter': VIEWER_VALIDITY_STEP})
            if response.status_code != 201:
                raise ValueError()
            result = response.json()
            with Path(self.settings.ca_root).open('r', encoding='ascii') as source:
                root = source.read(MAX_CHAIN_BYTES + 1)
            return ViewerCertificate(result['crt'].rstrip() + '\n' + result['ca'].rstrip() + '\n', root)
        except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired, httpx.HTTPError):
            raise ApiError(503, 'viewer_certificate_issuer_unavailable') from None
