"""Entrega avisos de alarma pendientes mediante el SMTP de cada despliegue."""
from .alarm_message import render_alarm_message
from .errors import ApiError
from .smtp_settings import FAILURE_STATUS, SmtpFailure, mailbox, send_mail


RETRY_DELAYS = (60, 300)


def _retry(now, attempts, reason):
    if attempts <= len(RETRY_DELAYS):
        return 'retry', reason, now + RETRY_DELAYS[attempts - 1]
    return 'failed', reason, None


def _deliver(delivery, smtp_store, recipient_provider, now, sender, target_provider):
    deployment = delivery['deployment_id']
    attempts = delivery['attempts']
    try:
        _, configuration = smtp_store.load(deployment)
    except (ApiError, OSError):
        return _retry(now, attempts, 'smtp_store_unavailable')
    if configuration is None:
        return 'unconfigured', 'smtp_not_configured', None

    try:
        address = recipient_provider(deployment, delivery['recipient_id'])
    except (ApiError, OSError):
        return _retry(now, attempts, 'alarm_recipient_directory_unavailable')
    if not isinstance(address, str):
        return 'skipped', 'alarm_recipient_unavailable', None
    try:
        address = mailbox(address)
    except ValueError:
        return 'skipped', 'alarm_recipient_unavailable', None

    target = target_provider(deployment, delivery.get('condition', {}))
    subject, body = render_alarm_message(delivery, target)
    try:
        sender(configuration, address, subject, body)
    except SmtpFailure as error:
        code = str(error)
        if code == 'smtp_unreachable':
            return _retry(now, attempts, code)
        if code == 'smtp_test_unconfirmed' or code not in FAILURE_STATUS:
            return 'unconfirmed', 'smtp_delivery_unconfirmed', None
        return 'failed', code, None
    except Exception:
        return 'unconfirmed', 'smtp_delivery_unconfirmed', None
    return 'accepted', None, None


def dispatch_alarm_mail(store, smtp_store, recipient_provider, now: int, *, sender=send_mail,
                        target_provider=lambda deployment, condition: {}, limit=8):
    for sent in range(limit):
        delivery = store.claim_delivery(now)
        if delivery is None:
            return sent
        try:
            state, reason, retry_at = _deliver(delivery, smtp_store, recipient_provider, now, sender, target_provider)
        except Exception:
            state, reason, retry_at = 'failed', 'alarm_delivery_failed', None
        store.finish_delivery(delivery['id'], now, state, reason, retry_at=retry_at)
    return max(0, limit)
