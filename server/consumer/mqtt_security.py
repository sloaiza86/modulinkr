"""Validación local del certificado y del ámbito MQTT del consumidor."""
import re
import ssl
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def client_context(certificate, key, ca_file):
    private = Path(key)
    if private.is_symlink() or private.stat().st_mode & 0o037:
        raise ValueError('mqtt_consumer_key_permissions_invalid')
    leaf = x509.load_pem_x509_certificate(Path(certificate).read_bytes())
    subject = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    match = re.fullmatch(r'consumer-mqtt-([0-9a-f]{12})', subject[0].value) if len(subject) == 1 else None
    if (not match or len(leaf.subject) != 1 or
            leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or
            set(leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) != {ExtendedKeyUsageOID.CLIENT_AUTH} or
            not leaf.not_valid_before_utc <= datetime.now(timezone.utc) < leaf.not_valid_after_utc):
        raise ValueError('mqtt_consumer_certificate_invalid')
    context = ssl.create_default_context(cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certificate, key)
    return context, match.group(1)
