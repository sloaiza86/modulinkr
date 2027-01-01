"""Firma de aplicaciones sintéticas con una clave efímera de prueba."""

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils


RELEASE_KEY = ec.generate_private_key(ec.SECP256R1())
PUBLIC_KEY = RELEASE_KEY.public_key().public_bytes(serialization.Encoding.PEM,
                                                   serialization.PublicFormat.SubjectPublicKeyInfo)


def sign_image(image):
    r, s = utils.decode_dss_signature(RELEASE_KEY.sign(image, ec.ECDSA(hashes.SHA256())))
    return image + bytes(4) + r.to_bytes(32, 'big') + s.to_bytes(32, 'big')
