from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cloud_client import CloudSettings
import gateway_radio_session_runtime as runtime


DEPLOYMENT = '010203040506'
GATEWAY = '010203040507'
REQUEST = {'installation_id': 'a' * 32, 'request_id': 'b' * 32, 'minimum_boot': 8}
RECEIPT = dict(deployment_id=DEPLOYMENT, device_uid=GATEWAY, installation_id=REQUEST['installation_id'],
               request_id=REQUEST['request_id'], first_boot=9, last_boot=264)


class GatewayRadioSessionRuntimeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.database = root / 'gateway.db'
        self.config = CloudSettings('https://server.test', '', '', trusted_origin='https://server.test',
                                    deployment_id=DEPLOYMENT)
        self.enterContext(patch.object(runtime.netstatus, 'DB_PATH', self.database))
        self.enterContext(patch.object(runtime.cloud_runtime, 'settings', return_value=self.config))
        self.enterContext(patch.object(runtime.cloud_runtime, 'gateway_uid', return_value=GATEWAY))
        self.connection = self.enterContext(patch.object(runtime.cloud_runtime, 'connection_id', return_value='current'))
        self.client = Mock()
        self.enterContext(patch.object(runtime.cloud_runtime, 'lease', side_effect=lambda _: nullcontext(self.client)))
        self.enterContext(patch.object(runtime.setup_state, 'runtime_write_access', return_value=nullcontext(True)))
        self.ledger_factory = self.enterContext(patch.object(runtime, 'RadioSessionLedger'))
        self.ledger = self.ledger_factory.return_value
        self.ledger.prepare_request.return_value = REQUEST

    def test_replenishment_reuses_machine_identity_and_rejects_a_foreign_receipt(self):
        self.client.request.return_value = dict(RECEIPT, deployment_id=GATEWAY)
        with self.assertRaisesRegex(ValueError, 'gateway_radio_sessions_response_invalid'):
            runtime.replenishment()
        self.ledger.accept_reservation.assert_not_called()
        self.client.request.return_value = RECEIPT
        self.assertTrue(runtime.replenishment())
        self.client.request.assert_called_with('POST', runtime.GATEWAY_RADIO_SESSIONS_PATH, body=REQUEST, timeout=5)
        self.ledger.accept_reservation.assert_called_once_with(RECEIPT)
        self.client.request.reset_mock()
        self.ledger.prepare_request.return_value = None
        self.assertFalse(runtime.replenishment())
        self.client.request.assert_not_called()

    def test_changed_tls_connection_cannot_apply_a_pending_response(self):
        self.client.request.return_value = RECEIPT
        self.connection.side_effect = ('old', 'new')
        with self.assertRaisesRegex(ValueError, 'gateway_radio_sessions_identity_changed'):
            runtime.replenishment()
        self.ledger.accept_reservation.assert_not_called()

    def test_same_gateway_restore_authenticates_the_session_before_adopting(self):
        validate = Mock(side_effect=(None, runtime.setup_state.SetupError('setup_session_required')))
        remote = Mock()
        operation = 'c' * 32
        arguments = dict(deployment=DEPLOYMENT, gateway=GATEWAY, operation=operation, validate=validate)
        with patch.object(runtime, 'reserve_restored_gateway_sessions', return_value=RECEIPT) as reserve:
            with self.assertRaisesRegex(ValueError, 'setup_session_required'):
                runtime.reserve_for_restore(remote, 'native', self.database, **arguments)
            self.ledger.accept_reservation.assert_not_called()
            reserve.assert_called_once_with(remote, 'native', DEPLOYMENT, GATEWAY, REQUEST)
            validate.side_effect = None
            runtime.reserve_for_restore(remote, 'native', self.database, **arguments)
        self.ledger.prepare_request.assert_called_with(GATEWAY, restore=True, restoration_id=operation)
        self.ledger.accept_reservation.assert_called_once_with(RECEIPT)
