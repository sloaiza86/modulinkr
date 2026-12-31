"""Identidad sintética para pruebas de rutas existentes, sin credenciales del banco."""
import secrets
from identity_session import IdentitySettings, SessionManager
from test_identity_session import SyntheticAdapter


def manager():
    settings = IdentitySettings('https://identity.example/realms/modulinkr', 'fixture', secrets.token_urlsafe(32), 'https://gateway.example')
    return SessionManager(settings, SyntheticAdapter, authorization_loader=lambda item: {
        'canManage': True, 'permissions': [],
        'policy': {'idleMinutes': 30, 'maximumHours': 8},
    })


def authenticate(current):
    sid, item = current.create()
    sid, _ = current.submit(sid, item.csrf, {}, True)
    return current.submit(sid, item.csrf, {})[0]
