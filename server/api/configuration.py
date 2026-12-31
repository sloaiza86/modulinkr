"""Configuración del servicio local y su frontera con el proxy TLS."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


def protected_value(filename: str) -> str:
    path = Path(filename)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError('credential_file_permissions')
    value = path.read_text().strip()
    if not value or '\n' in value or '\r' in value:
        raise ValueError('credential_file_invalid')
    return value


@dataclass(frozen=True)
class Settings:
    registry_path: str
    proxy_secret: str
    db_host: str = '/var/run/postgresql'
    db_port: int = 5432
    db_name: str = 'modulinkr'
    db_user: str = 'modulinkr-api'
    db_password: str = ''
    pool_size: int = 4
    pool_timeout: float = 5
    ca_url: str = 'https://localhost:9000'
    ca_root: str = '/etc/modulinkr/pki/root_ca.crt'
    ca_password_file: str = '/etc/modulinkr/pki/provisioner-password'
    user_management_config: str = '/etc/modulinkr/user-management.json'
    ca_path: str = '/var/lib/modulinkr-api/step'
    mqtt_endpoint_file: str = '/etc/modulinkr/mqtt-endpoint.json'
    mqtt_policy_status_file: str = '/var/lib/modulinkr-api/mqtt-policy-status.json'
    certificate_inventory_file: str = '/etc/modulinkr/certificate-inventory.json'

    def __post_init__(self):
        if len(self.proxy_secret) < 32 or not 1 <= self.pool_size <= 16:
            raise ValueError('api_configuration_invalid')
        if self.db_host not in ('127.0.0.1', 'localhost', '::1', '/var/run/postgresql'):
            raise ValueError('database_must_be_local')
        if self.ca_url not in ('https://localhost:9000', 'https://127.0.0.1:9000'):
            raise ValueError('issuer_must_be_local')

    @classmethod
    def from_environment(cls):
        return cls(
            user_management_config=os.environ.get('MODULINKR_USER_MANAGEMENT_CONFIG', '/etc/modulinkr/user-management.json'),
            registry_path=os.environ.get('MODULINKR_API_REGISTRY', '/var/lib/modulinkr-api/identities.sqlite'),
            proxy_secret=protected_value(os.environ.get('MODULINKR_API_PROXY_SECRET_FILE', '/etc/modulinkr/api-proxy-secret')),
            db_host=os.environ.get('MODULINKR_API_DB_HOST', '/var/run/postgresql'),
            db_port=int(os.environ.get('MODULINKR_API_DB_PORT', '5432')),
            db_name=os.environ.get('MODULINKR_API_DB_NAME', 'modulinkr'),
            db_user=os.environ.get('MODULINKR_API_DB_USER', 'modulinkr-api'),
            db_password=os.environ.get('MODULINKR_API_DB_PASSWORD', ''),
            pool_size=int(os.environ.get('MODULINKR_API_POOL_SIZE', '4')),
            ca_url=os.environ.get('MODULINKR_CA_URL', 'https://localhost:9000'),
            ca_root=os.environ.get('MODULINKR_CA_ROOT', '/etc/modulinkr/pki/root_ca.crt'),
            ca_password_file=os.environ.get('MODULINKR_CA_PASSWORD_FILE', '/etc/modulinkr/pki/provisioner-password'),
            ca_path=os.environ.get('MODULINKR_CA_PATH', '/var/lib/modulinkr-api/step'),
            mqtt_endpoint_file=os.environ.get('MODULINKR_MQTT_ENDPOINT_FILE', '/etc/modulinkr/mqtt-endpoint.json'),
            mqtt_policy_status_file=os.environ.get('MODULINKR_MQTT_POLICY_STATUS_FILE', '/var/lib/modulinkr-api/mqtt-policy-status.json'),
            certificate_inventory_file=os.environ.get('MODULINKR_CERTIFICATE_INVENTORY', '/etc/modulinkr/certificate-inventory.json'),
        )
