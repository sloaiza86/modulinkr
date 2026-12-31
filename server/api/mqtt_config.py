"""Configuración mTLS nativa de Mosquitto con identidad y ACL separadas."""
from pathlib import Path


def broker_configuration(port, certificate, key, client_ca, acl, crl, *, bind='', local_listener=None,
                         local_trust=None):
    if type(port) is not int or not 1 <= port <= 65535 or bind not in ('', '127.0.0.1'):
        raise ValueError('mqtt_listener_invalid')
    paths = [str(Path(value)) for value in (certificate, key, client_ca, acl, crl)]
    if any(any(character.isspace() for character in value) or '\x00' in value for value in paths):
        raise ValueError('mqtt_listener_path_invalid')
    certificate, key, client_ca, acl, crl = paths
    configuration = f'''# Listener MQTT con certificados cliente individuales.
per_listener_settings false
allow_anonymous false
acl_file {acl}
max_inflight_messages 20
max_queued_messages 10000
message_size_limit 65536

listener {port}{' ' + bind if bind else ''}
max_connections 1024
certfile {certificate}
keyfile {key}
cafile {client_ca}
crlfile {crl}
require_certificate true
use_identity_as_username true
use_username_as_clientid true
tls_version tlsv1.2
'''
    if local_listener is not None:
        local_port, local_certificate, local_key = local_listener
        if type(local_port) is not int or not 1 <= local_port <= 65535 or local_port == port:
            raise ValueError('mqtt_local_listener_invalid')
        local_paths = [str(Path(value)) for value in (local_certificate, local_key, *(local_trust or (client_ca, crl)))]
        if any(any(character.isspace() for character in value) or '\x00' in value for value in local_paths):
            raise ValueError('mqtt_listener_path_invalid')
        # La sesión persistente del consumidor conserva su client_id al retirar la contraseña.
        configuration += f'''
listener {local_port} 127.0.0.1
max_connections 8
certfile {local_paths[0]}
keyfile {local_paths[1]}
cafile {local_paths[2]}
crlfile {local_paths[3]}
require_certificate true
use_identity_as_username true
use_username_as_clientid false
tls_version tlsv1.2
'''
    return configuration
