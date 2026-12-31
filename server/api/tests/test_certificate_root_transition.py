"""Comprueba la continuidad criptográfica del cambio de raíz de los equipos."""
from datetime import UTC, datetime, timedelta
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from certificate_root_transition import sign, verify


def certificate(name, key, issuer, signer, now, path_length):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer.subject if issuer else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=28))
            .add_extension(x509.BasicConstraints(ca=path_length is not None, path_length=path_length), critical=True)
            .sign(signer, hashes.SHA256()))


class CertificateRootTransitionTests(unittest.TestCase):
    def test_only_previous_issuer_can_authenticate_next_root_and_deployment(self):
        moment = datetime.now(UTC)
        keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(4)]
        old = certificate('Deployment CA', keys[0], None, keys[0], moment, 1)
        new = certificate('Company CA', keys[1], None, keys[1], moment, 1)
        issuer = certificate('Equipment issuer', keys[2], old, keys[0], moment, 0)
        active = certificate('gateway-api-17aaccbaa022', keys[3], issuer, keys[2], moment, None)
        def public(value):
            return value.public_bytes(serialization.Encoding.PEM)
        deployment = '17aaccbaa022'
        proof = sign(deployment, old, new, issuer, keys[2], now=moment.timestamp())
        chain = public(active) + public(issuer)
        verify(proof, deployment, public(old), public(new), chain, now=moment.timestamp())
        for tampered in (dict(proof, signature='AA=='), dict(proof, deployment_id='17aaccbaa023'),
                         dict(proof, valid_until=proof['valid_until'] + 1)):
            with self.assertRaisesRegex(ValueError, 'issuer_root_transition_invalid'):
                verify(tampered, deployment, public(old), public(new), chain, now=moment.timestamp())
        with self.assertRaisesRegex(ValueError, 'issuer_root_transition_invalid'):
            verify(proof, deployment, public(old), public(new), chain, now=proof['valid_until'])
        with self.assertRaisesRegex(ValueError, 'issuer_root_transition_invalid'):
            verify(proof, deployment, public(old), public(old), chain, now=moment.timestamp())
