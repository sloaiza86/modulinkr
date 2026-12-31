"""Comprueba la entrega de alarmas y la clasificación de los fallos SMTP."""
from collections import deque
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from api.alarm_mail import dispatch_alarm_mail
from api.alarm_message import preview_alarm_message
from api.errors import ApiError
from api.smtp_settings import SmtpConfiguration, SmtpFailure, SmtpInput, SmtpStore
from smtp_fixture import smtp_sink


DEPLOYMENT = '111111111111'
OTHER_DEPLOYMENT = '222222222222'
RECIPIENT = 'fixture-recipient'
ADDRESS = 'operator@example.invalid'
EPISODE = 'a' * 32
NOW = 1767225660


def delivery(**overrides):
    return dict(id=1, deployment_id=DEPLOYMENT, episode_id=EPISODE, transition='opened', recipient_id=RECIPIENT,
                attempts=1, name='Temperatura del proceso', kind='measurement_high', occurred_at=NOW) | overrides


class Outbox:
    def __init__(self, *rows):
        self.rows = deque(rows)
        self.finished = []

    def claim_delivery(self, now):
        return self.rows.popleft() if self.rows else None

    def finish_delivery(self, delivery_id, now, state, reason, retry_at=None):
        self.finished.append((delivery_id, now, state, reason, retry_at))


class AlarmMailTests(unittest.TestCase):
    def setUp(self):
        self.recipient = Mock(return_value=ADDRESS)
        self.smtp = Mock()
        self.smtp.load.return_value = (1, SmtpConfiguration('smtp.example.invalid', 465, 'tls',
                                                           'sender@example.invalid', 'ModuLinkr', '', ''))

    def local_relay(self, **options):
        directory = Path(self.enterContext(TemporaryDirectory()))
        sink = self.enterContext(smtp_sink(directory, **options))
        self.enterContext(patch.dict(os.environ, {'SSL_CERT_FILE': str(sink.root_certificate)}))
        store = SmtpStore(directory / 'smtp.sqlite')
        store.save(DEPLOYMENT, SmtpInput(revision=0, host=sink.hostname, port=sink.port, security='starttls',
                                         sender_address='sender@example.invalid', sender_name='ModuLinkr',
                                         username=sink.username, password=sink.password))
        return sink, store

    def test_includes_node_reading_and_threshold_even_with_a_custom_name(self):
        condition = dict(device_uid='0123456789ab', channel_id=81, threshold=25.5)
        queue = Outbox(delivery(name='Aviso tarde', condition=condition))
        target = Mock(return_value=dict(origin=2, node='Sala técnica', reading='Temperatura', unit='°C'))
        sender = Mock()
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender, target_provider=target)
        target.assert_called_once_with(DEPLOYMENT, condition)
        body = sender.call_args.args[-1]
        self.assertIn('Aviso tarde', body)
        self.assertIn('Nodo: Sala técnica (nodo 2)', body)
        self.assertIn('Lectura: Temperatura', body)
        self.assertIn('Umbral: 25,5 °C', body)
        self.assertEqual(queue.finished, [(1, NOW, 'accepted', None, None)])

    def test_preview_matches_the_content_submitted_to_the_mail_server(self):
        condition = dict(kind='measurement_high', device_uid='0123456789ab', channel_id=81, threshold=123456.78)
        target = dict(origin=2, node='Sala técnica', reading='Temperatura', unit='°C')
        name = 'Aviso tarde'
        messages = preview_alarm_message(name, condition, True, target, NOW)
        self.assertTrue(all('Umbral: 123456,78 °C' in message['body'] for message in messages.values()))
        queue = Outbox(*(delivery(id=index, name=name, condition=condition, episode_id='DEMO-001', transition=transition)
                         for index, transition in enumerate(messages, start=1)))
        sender = Mock()
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender,
                            target_provider=Mock(return_value=target))
        self.assertEqual([call.args[-2:] for call in sender.call_args_list],
                         [(message['subject'], message['body']) for message in messages.values()])

    def test_accepts_open_and_recovery_through_local_authenticated_tls(self):
        sink, smtp = self.local_relay()
        queue = Outbox(delivery(), delivery(id=2, transition='recovered', kind='gateway_offline'))
        self.assertEqual(dispatch_alarm_mail(queue, smtp, self.recipient, NOW), 2)
        self.assertEqual(queue.finished, [(1, NOW, 'accepted', None, None), (2, NOW, 'accepted', None, None)])
        self.assertEqual(sink.authenticated, [True, True])
        self.assertEqual(len(sink.messages), 2)
        subjects = ['Alarma activa en ModuLinkr', 'Alarma resuelta en ModuLinkr']
        for record, subject in zip(sink.messages, subjects, strict=True):
            self.assertEqual(record['recipient'], ADDRESS)
            self.assertTrue(record['secured'])
            message = BytesParser(policy=policy.default).parsebytes(record['data'])
            self.assertEqual(message['Subject'], subject)
            body = message.get_content()
            self.assertIn('Temperatura del proceso', body)
            self.assertIn('01/01/2026 a las 00:01 UTC', body)
            self.assertIn(EPISODE, body)
            self.assertNotIn(DEPLOYMENT, body)
            self.assertNotIn(ADDRESS, body)
            self.assertNotIn(sink.password, body)

    def test_unconfigured_deployment_never_uses_another_relay_or_resolves_recipient(self):
        sink, smtp = self.local_relay()
        queue = Outbox(delivery(deployment_id=OTHER_DEPLOYMENT))
        dispatch_alarm_mail(queue, smtp, self.recipient, NOW)
        self.assertEqual(queue.finished, [(1, NOW, 'unconfigured', 'smtp_not_configured', None)])
        self.recipient.assert_not_called()
        self.assertFalse(sink.messages or sink.authenticated)

    def test_recipient_is_scoped_and_revalidated_before_sending(self):
        self.recipient.side_effect = [None, 'operator@example.invalid\r\nBcc: copy@example.invalid']
        queue = Outbox(delivery(), delivery(id=2))
        sender = Mock()
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender)
        self.assertEqual(queue.finished, [(1, NOW, 'skipped', 'alarm_recipient_unavailable', None),
                                         (2, NOW, 'skipped', 'alarm_recipient_unavailable', None)])
        self.assertEqual([call.args for call in self.recipient.call_args_list], [(DEPLOYMENT, RECIPIENT)] * 2)
        sender.assert_not_called()

    def test_definite_failure_retries_with_budget_and_reloads_configuration(self):
        queue = Outbox(delivery(), delivery(id=2, attempts=2), delivery(id=3, attempts=3))
        sender = Mock(side_effect=SmtpFailure('smtp_unreachable'))
        self.assertEqual(dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender, limit=2), 2)
        self.assertEqual(len(queue.rows), 1)
        self.assertEqual(dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender), 1)
        self.assertEqual(queue.finished, [(1, NOW, 'retry', 'smtp_unreachable', NOW + 60),
                                         (2, NOW, 'retry', 'smtp_unreachable', NOW + 300),
                                         (3, NOW, 'failed', 'smtp_unreachable', None)])
        self.assertEqual([call.args for call in self.smtp.load.call_args_list], [(DEPLOYMENT,)] * 3)

    def test_lookup_errors_are_sanitized_and_use_retry_budget(self):
        self.smtp.load.side_effect = [ApiError(503, 'sensitive database details'), self.smtp.load.return_value]
        self.recipient.side_effect = ApiError(503, 'sensitive directory details')
        queue = Outbox(delivery(), delivery(id=2, attempts=3))
        sender = Mock()
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender)
        self.assertEqual(queue.finished, [(1, NOW, 'retry', 'smtp_store_unavailable', NOW + 60),
                                         (2, NOW, 'failed', 'alarm_recipient_directory_unavailable', None)])
        sender.assert_not_called()

    def test_smtp_rejection_is_terminal(self):
        queue = Outbox(delivery())
        sender = Mock(side_effect=SmtpFailure('smtp_recipient_rejected'))
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender)
        self.assertEqual(queue.finished, [(1, NOW, 'failed', 'smtp_recipient_rejected', None)])

    def test_real_disconnect_after_data_is_unconfirmed_without_retry(self):
        sink, smtp = self.local_relay(disconnect_after_data=True)
        queue = Outbox(delivery())
        dispatch_alarm_mail(queue, smtp, self.recipient, NOW)
        self.assertEqual(queue.finished, [(1, NOW, 'unconfirmed', 'smtp_delivery_unconfirmed', None)])
        self.assertEqual(dispatch_alarm_mail(queue, smtp, self.recipient, NOW + 60), 0)
        self.assertEqual(len(sink.messages), 1)

    def test_tls_error_after_data_is_also_unconfirmed(self):
        session = Mock()
        session.ehlo.return_value = session.mail.return_value = session.rcpt.return_value = (250, b'ok')
        session.data.side_effect = ssl.SSLError('internal details')
        queue = Outbox(delivery())
        with patch('api.smtp_settings.smtplib.SMTP_SSL', return_value=session):
            dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW)
        self.assertEqual(queue.finished, [(1, NOW, 'unconfirmed', 'smtp_delivery_unconfirmed', None)])
        session.data.assert_called_once()

    def test_unexpected_transport_error_is_unconfirmed_without_leaking_details(self):
        queue = Outbox(delivery(), delivery(id=2))
        sender = Mock(side_effect=[SmtpFailure('untrusted remote response'), RuntimeError('unexpected transport details')])
        dispatch_alarm_mail(queue, self.smtp, self.recipient, NOW, sender=sender)
        self.assertEqual(queue.finished, [(1, NOW, 'unconfirmed', 'smtp_delivery_unconfirmed', None),
                                         (2, NOW, 'unconfirmed', 'smtp_delivery_unconfirmed', None)])
