"""Calcula la vigencia a partir de las hojas públicas instaladas en el Gateway."""
from functools import lru_cache
from pathlib import Path
import stat

from cryptography import x509
from cryptography.hazmat.primitives import hashes


DAY = 86400
CLIENT_RENEWAL_LEAD = 90 * DAY
MAX_PEM_BYTES = 32768
CERTIFICATE_START = b'-----BEGIN CERTIFICATE-----'
CERTIFICATE_END = b'-----END CERTIFICATE-----'


@lru_cache(maxsize=16)
def _public_validity(path, signature):
    with path.open('rb') as source:
        pem = bytearray()
        remaining = MAX_PEM_BYTES
        while remaining:
            line = source.readline(remaining)
            if not line:
                break
            remaining -= len(line)
            marker = line.strip()
            if not pem:
                if not marker.startswith(b'-----BEGIN '):
                    continue
                if marker != CERTIFICATE_START:
                    break
            pem.extend(line)
            if marker == CERTIFICATE_END:
                try:
                    leaf = x509.load_pem_x509_certificate(bytes(pem))
                    return (leaf.not_valid_before_utc.timestamp(), leaf.not_valid_after_utc.timestamp(),
                            leaf.fingerprint(hashes.SHA256()).hex(), leaf.issuer.rfc4514_string())
                except (ValueError, OverflowError):
                    break
    return None


def _describe(path, now, automatic_renewal, include_identity):
    result = dict(state='not_installed', automatic_renewal=automatic_renewal,
                  not_before=None, not_after=None, renewal_at=None, warning_at=None, critical_at=None)
    if include_identity:
        result.update(fingerprint=None, issuer=None)
    if not path:
        return result
    path = Path(path)
    try:
        info = path.stat()
        signature = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        dates = _public_validity(path, signature) if stat.S_ISREG(info.st_mode) else None
    except FileNotFoundError:
        return result
    except OSError:
        dates = None
    if not dates or dates[1] <= dates[0]:
        result['state'] = 'unavailable'
        return result

    not_before, not_after, fingerprint, issuer = dates
    lifetime = not_after - not_before
    warning_at = not_after - min(30 * DAY, lifetime / 3)
    critical_at = not_after - min(7 * DAY, lifetime / 10)
    if now < not_before:
        state = 'not_yet_valid'
    elif now >= not_after:
        state = 'expired'
    elif now >= critical_at:
        state = 'critical'
    elif now >= warning_at:
        state = 'expiring'
    else:
        state = 'active'
    result.update(state=state, not_before=not_before, not_after=not_after,
                  warning_at=warning_at, critical_at=critical_at,
                  renewal_at=max(not_before, not_after - CLIENT_RENEWAL_LEAD) if automatic_renewal else None)
    if include_identity:
        result.update(fingerprint=fingerprint, issuer=issuer)
    return result


def local_certificates(now, *, viewer_certificate, api_certificate, mqtt_directory, include_identity=False):
    return {
        'viewer_https': _describe(viewer_certificate, now, None, include_identity),
        'gateway_api': _describe(api_certificate, now, True, include_identity),
        'gateway_mqtt': _describe(mqtt_directory / 'gateway/client.pem', now, True, include_identity),
        'gateway_probe_mqtt': _describe(mqtt_directory / 'probe/client.pem', now, True, include_identity),
    }
