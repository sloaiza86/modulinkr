"""Plazos de las hojas cliente de la autoridad privada del despliegue."""

SECONDS_PER_DAY = 86400
ENROLLMENT_SIGNING_TTL_SECONDS = 60
CLIENT_VALIDITY_DAYS = 365
CLIENT_VALIDITY_STEP = f'{CLIENT_VALIDITY_DAYS * 24}h'
CLIENT_RENEWAL_DAYS = 90
EXPIRY_WARNING_DAYS = 30
EXPIRY_CRITICAL_DAYS = 7


def signing_in_progress(signing_at, now):
    return signing_at is not None and now - signing_at < ENROLLMENT_SIGNING_TTL_SECONDS


def client_certificate_timing(certificate):
    start = certificate.not_valid_before_utc.timestamp()
    end = certificate.not_valid_after_utc.timestamp()
    lifetime = end - start
    return {
        'renewal_at': max(start, end - CLIENT_RENEWAL_DAYS * SECONDS_PER_DAY),
        'warning_at': end - min(EXPIRY_WARNING_DAYS * SECONDS_PER_DAY, lifetime / 3),
        'critical_at': end - min(EXPIRY_CRITICAL_DAYS * SECONDS_PER_DAY, lifetime / 10),
    }
