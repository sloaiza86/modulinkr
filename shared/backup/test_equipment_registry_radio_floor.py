from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from shared.backup.equipment_registry_custody import (
    CONFLICT,
    RADIO_FLOOR_EXHAUSTED,
    RADIO_FLOOR_UNKNOWN,
    SCOPE_INVALID,
    EquipmentRegistryCustody,
    EquipmentRegistryCustodyError,
    RegistryReservation,
)


class EquipmentRegistryRadioFloorTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())) / 'protected'
        self.signing_key = Ed25519PrivateKey.generate()
        self.custody = EquipmentRegistryCustody.initialize(self.directory, self.signing_key)
        self.scope = dict(deployment_id='102030405060', device_uid='102030405061', installation_id='ac' * 16,
                          request_id='ba' * 16, mode='normal', minimum_boot=1)

    def reserve(self, **changes):
        return self.custody.reserve_radio_sessions(**(self.scope | changes))

    def test_existing_server_floor_survives_restart_and_lost_response(self):
        first = self.reserve(known_local_floor=3000)
        expected = {key: self.scope[key] for key in ('deployment_id', 'device_uid', 'installation_id', 'request_id')}
        self.assertEqual(first, dict(**expected, first_boot=3001, last_boot=3256, floor_known=True))
        self.custody = EquipmentRegistryCustody(self.directory, self.signing_key)
        restore = self.reserve(mode='restore', installation_id='ab' * 16, request_id='ce' * 16)
        self.assertEqual((restore['first_boot'], restore['last_boot']), (3257, 3512))
        self.assertEqual(self.reserve(known_local_floor=3512), first)
        newer = self.reserve(request_id='cb' * 16, minimum_boot=4000)
        self.assertEqual((newer['first_boot'], newer['last_boot']), (4001, 4256))

    def test_restore_cannot_establish_floor_from_archive_and_scope_is_physical(self):
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, RADIO_FLOOR_UNKNOWN):
            self.reserve(mode='restore', minimum_boot=12500)
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, SCOPE_INVALID):
            self.reserve(mode='restore', known_local_floor=12500)
        self.assertEqual(self.reserve()['first_boot'], 2)
        for scope in (dict(deployment_id='102030405062'), dict(device_uid='102030405063')):
            with self.subTest(scope=scope):
                with self.assertRaisesRegex(EquipmentRegistryCustodyError, RADIO_FLOOR_UNKNOWN):
                    self.reserve(**scope, mode='restore', request_id='bc' * 16)
                independent = self.reserve(**scope)
                self.assertEqual((independent['first_boot'], independent['last_boot']), (2, 257))

    def test_idempotent_request_rejects_changed_installation_minimum_and_mode(self):
        initial = self.reserve()
        for change in (dict(installation_id='cd' * 16), dict(minimum_boot=2), dict(mode='restore')):
            with self.subTest(change=change):
                with self.assertRaisesRegex(EquipmentRegistryCustodyError, CONFLICT):
                    self.reserve(**change)
        self.assertEqual(self.reserve(), initial)

    def test_counter_limits_do_not_wrap_or_reclaim_old_reservations(self):
        for change in (dict(mode='continue'), dict(minimum_boot=0), dict(minimum_boot=True),
                       dict(known_local_floor=0x100000000), dict(request_id='0' * 32)):
            with self.subTest(change=change):
                with self.assertRaisesRegex(EquipmentRegistryCustodyError, SCOPE_INVALID):
                    self.reserve(**change)
        last = self.reserve(minimum_boot=0xFFFFFFFE)
        self.assertEqual((last['first_boot'], last['last_boot']), (0xFFFFFFFF, 0xFFFFFFFF))
        with self.assertRaisesRegex(EquipmentRegistryCustodyError, RADIO_FLOOR_EXHAUSTED):
            self.reserve(request_id='ce' * 16)
        self.assertEqual(self.reserve(minimum_boot=0xFFFFFFFE), last)

    def test_concurrent_requests_for_same_physical_identity_allocate_disjoint_blocks(self):
        barrier = Barrier(4, timeout=5)

        def reserve(index):
            custody = EquipmentRegistryCustody(self.directory, self.signing_key)
            barrier.wait()
            request_id = f'{index:032x}'
            return custody.reserve_radio_sessions(**(self.scope | {'request_id': request_id}))

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(reserve, (1, 1, 2, 3)))
        self.assertEqual(results[0], results[1])
        self.assertCountEqual([(entry['first_boot'], entry['last_boot']) for entry in results[1:]],
                              [(2, 257), (258, 513), (514, 769)])

    def test_radio_sessions_do_not_advance_the_registry_generation(self):
        mutation = dict(deployment_id=self.scope['deployment_id'], epoch='ee' * 16,
                        expected_generation=0, operation_id='fe' * 16)
        reserved = self.custody.reserve(**mutation)
        self.assertEqual(reserved, RegistryReservation(1, committed=False))
        self.assertTrue(self.reserve()['floor_known'])
        self.assertEqual(self.custody.reserve(**mutation), reserved)
        restore = self.reserve(mode='restore', request_id='ea' * 16)
        self.assertEqual(restore['first_boot'], 258)
        self.assertEqual(self.custody.reserve(**mutation), reserved)
