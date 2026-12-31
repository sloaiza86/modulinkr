from dataclasses import replace
from hashlib import sha256
import unittest

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from server.api import gateway_recovery_ticket as recovery
from server.api import node_replacement_ticket as replacement


class GatewayRecoveryTicketTests(unittest.TestCase):
    def setUp(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.challenge = recovery.RecoveryChallenge(
            b'deploy', 42, b'device', b'before', b'after!', b'o' * 16, 2, 19, b'n' * 16,
        )
        self.digest = b'd' * 32

    def test_signed_invitation_is_the_exact_radio_wire_with_a_separate_signature_domain(self):
        values = dict(deployment_uid=b'deploy', previous_uid=b'before', replacement_uid=b'after!',
                      operation_id=b'o' * 16, generation=2, issued_at=1_800_000_000, expires_at=1_800_000_600)
        invitation = recovery.sign_invitation(self.key, **values)
        self.assertEqual(len(invitation), 111)
        unsigned, signature = invitation[:-64], invitation[-64:]
        self.assertEqual(recovery.INVITATION_SCOPE.unpack(unsigned), (1, *values.values()))
        first = int.from_bytes(signature[:32], 'big')
        second = int.from_bytes(signature[32:], 'big')
        self.assertLessEqual(second, replacement.P256_ORDER // 2)
        der = utils.encode_dss_signature(first, second)
        public = self.key.public_key()
        public.verify(der, b'ModuLinkr gateway recovery invitation v1\0' + unsigned, ec.ECDSA(hashes.SHA256()))
        with self.assertRaises(InvalidSignature):
            public.verify(der, recovery.DOMAIN + unsigned, ec.ECDSA(hashes.SHA256()))

        for invalid in ({'generation': 0}, {'generation': True}, {'previous_uid': b'after!'}, {'operation_id': bytes(16)},
                        {'issued_at': 0}, {'expires_at': 1_800_000_000}, {'expires_at': 1_800_000_601}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'gateway_recovery_invitation_invalid'):
                recovery.sign_invitation(self.key, **{**values, **invalid})

    def test_signed_wire_format_binds_replacement_to_the_node_and_envelope(self):
        ticket = recovery.sign(self.key, self.challenge, 5, self.digest)
        self.assertEqual(len(ticket), 166)
        body, signature = ticket[:-64], ticket[-64:]
        first = int.from_bytes(signature[:32], 'big')
        second = int.from_bytes(signature[32:], 'big')
        self.assertLessEqual(second, replacement.P256_ORDER // 2)
        der = utils.encode_dss_signature(first, second)
        self.assertEqual(recovery.SCOPE.unpack(body[:-32]), (
            1, b'deploy', 42, b'device', b'before', b'after!', b'o' * 16, 2, 5, 19, b'n' * 16,
        ))
        self.assertEqual(body[-32:], self.digest)
        public = self.key.public_key()
        public.verify(der, recovery.DOMAIN + body, ec.ECDSA(hashes.SHA256()))
        with self.assertRaises(InvalidSignature):
            public.verify(der, replacement.DOMAIN + body, ec.ECDSA(hashes.SHA256()))

    def test_invalid_identity_generation_challenge_or_envelope_cannot_be_signed(self):
        for changes in ({'node_id': 255}, {'replacement_uid': b'before'}, {'previous_uid': b'device'},
                        {'boot': 0}, {'nonce': bytes(16)}, {'operation_id': b''},
                        {'deployment_uid': bytes(6)}, {'previous_generation': -1}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'ticket_invalid'):
                recovery.sign(self.key, replace(self.challenge, **changes), 5, self.digest)
        for generation in (True, 1, 2, 2**32):
            with self.subTest(generation=generation), self.assertRaisesRegex(ValueError, 'ticket_invalid'):
                recovery.sign(self.key, self.challenge, generation, self.digest)
        with self.assertRaisesRegex(ValueError, 'ticket_invalid'):
            recovery.sign(self.key, self.challenge, 5, bytes(32))
        with self.assertRaisesRegex(ValueError, 'authority_invalid'):
            recovery.sign(ec.generate_private_key(ec.SECP384R1()), self.challenge, 5, self.digest)

    def test_radio_key_can_only_be_opened_with_the_recipient_key_and_ticket_scope(self):
        recipient = ec.generate_private_key(ec.SECP256R1())
        public = recipient.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint)
        ticket, envelope = recovery.seal(self.key, public, self.challenge, 5, b'k' * 16)
        self.assertEqual(len(envelope), recovery.ENVELOPE_LENGTH)
        self.assertEqual(ticket[70:102], sha256(envelope).digest())

        def open_key(private_key, scope=None):
            context = recovery.ENVELOPE_DOMAIN + (ticket[:70] if scope is None else scope)
            ephemeral = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), envelope[:65])
            shared = private_key.exchange(ec.ECDH(), ephemeral)
            key = HKDF(algorithm=hashes.SHA256(), length=16, salt=self.challenge.nonce, info=context).derive(shared)
            return AESGCM(key).decrypt(envelope[65:77], envelope[77:], context + envelope[:65])

        self.assertEqual(open_key(recipient), b'k' * 16)
        with self.assertRaises(InvalidTag):
            open_key(ec.generate_private_key(ec.SECP256R1()))
        with self.assertRaises(InvalidTag):
            open_key(recipient, b'\x00' + ticket[1:70])
        with self.assertRaisesRegex(ValueError, 'recipient_invalid'):
            recovery.seal(self.key, b'\x04' + bytes(64), self.challenge, 5, b'k' * 16)
