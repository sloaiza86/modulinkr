"""Prueba acotada de cambio de raíz firmada por la emisora anterior."""
import base64
from datetime import UTC, datetime
import re
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec


FIELDS = frozenset(('deployment_id', 'previous_root', 'next_root', 'valid_until', 'signature'))
MAX_VALIDITY = 365 * 86400


def fingerprint(certificate):
    return certificate.fingerprint(hashes.SHA256()).hex()


def data(deployment_id, previous_root, next_root, valid_until):
    if (not isinstance(deployment_id, str) or not re.fullmatch('[a-f0-9]{12}', deployment_id)
            or not all(isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)
                       for value in (previous_root, next_root))
            or previous_root == next_root or type(valid_until) is not int or not 0 < valid_until < 2 ** 63):
        raise ValueError('issuer_root_transition_invalid')
    return f'modulinkr-issuer-root-v1\n{deployment_id}\n{previous_root}\n{next_root}\n{valid_until}\n'.encode()


def sign(deployment_id, previous_root, next_root, issuer, key, *, now=None):
    now = int(time.time()) if now is None else int(now)
    old, new = fingerprint(previous_root), fingerprint(next_root)
    valid_until = min(now + MAX_VALIDITY, int(issuer.not_valid_after_utc.timestamp()),
                      int(previous_root.not_valid_after_utc.timestamp()))
    if (not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1)
            or key.public_key() != issuer.public_key() or valid_until <= now):
        raise ValueError('issuer_root_transition_signing_unavailable')
    issuer.verify_directly_issued_by(previous_root)
    signature = key.sign(data(deployment_id, old, new, valid_until), ec.ECDSA(hashes.SHA256()))
    return dict(deployment_id=deployment_id, previous_root=old, next_root=new, valid_until=valid_until,
                signature=base64.b64encode(signature).decode())


def verify(proof, deployment_id, old_root, new_root, active_chain, *, now=None):
    now = int(time.time()) if now is None else int(now)
    try:
        if not isinstance(proof, dict) or proof.keys() != FIELDS or not isinstance(proof['signature'], str):
            raise ValueError()
        previous, upcoming = (x509.load_pem_x509_certificate(value) for value in (old_root, new_root))
        leaf, issuer, *_ = x509.load_pem_x509_certificates(active_chain)
        old, new = fingerprint(previous), fingerprint(upcoming)
        deadline = proof['valid_until']
        if ((proof['deployment_id'], proof['previous_root'], proof['next_root']) != (deployment_id, old, new)
                or type(deadline) is not int or not now < deadline <= now + MAX_VALIDITY
                or len(proof['signature']) > 128):
            raise ValueError()
        issuer.verify_directly_issued_by(previous)
        leaf.verify_directly_issued_by(issuer)
        upcoming.verify_directly_issued_by(upcoming)
        instant = datetime.fromtimestamp(now, UTC)
        if not (leaf.not_valid_before_utc <= instant < leaf.not_valid_after_utc
                and issuer.not_valid_before_utc <= instant < issuer.not_valid_after_utc
                and upcoming.not_valid_before_utc <= instant < upcoming.not_valid_after_utc
                and upcoming.extensions.get_extension_for_class(x509.BasicConstraints).value.ca):
            raise ValueError()
        key = issuer.public_key()
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError()
        key.verify(base64.b64decode(proof['signature'], validate=True), data(deployment_id, old, new, deadline),
                   ec.ECDSA(hashes.SHA256()))
    except (IndexError, InvalidSignature, OverflowError, TypeError, ValueError, x509.ExtensionNotFound) as error:
        raise ValueError('issuer_root_transition_invalid') from error
