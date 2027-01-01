"""Prepara un cliente confidencial por Gateway sin permisos administrativos."""
import argparse
import json
import re
import secrets
from urllib.parse import urlencode, urlsplit

from ..installation import CONFIG_DIR
from ..realm import ADMIN_ROLE, LocalIdentity, OWNER_ATTRIBUTE
from ..management import CONFIGURATION, MANAGED_ATTRIBUTE, USER_ROLE, FACTOR_ROLE, gateway_definition, read_configuration


def client_definition(client_id, public_origin, installation_id):
    parsed = urlsplit(public_origin)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment
            or parsed.username or parsed.password or not re.fullmatch(r'[A-Za-z0-9.:[\]-]+', parsed.netloc)
            or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', client_id)):
        raise ValueError('identity_gateway_client_parameters_invalid')
    public_origin = 'https://' + parsed.netloc.lower()
    if parsed.port == 443:
        public_origin = public_origin.removesuffix(':443')
    return {
        'clientId': client_id, 'protocol': 'openid-connect', 'enabled': True,
        'publicClient': False, 'standardFlowEnabled': True, 'directAccessGrantsEnabled': False,
        'serviceAccountsEnabled': False, 'implicitFlowEnabled': False, 'fullScopeAllowed': False,
        'redirectUris': [public_origin + '/auth/callback'], 'webOrigins': [],
        'attributes': {OWNER_ATTRIBUTE: installation_id, 'modulinkr.embedded_login': 'true',
                       'pkce.code.challenge.method': 'S256', 'id.token.signed.response.alg': 'RS256',
                       'post.logout.redirect.uris': public_origin + '/auth/logout/callback'},
        'protocolMappers': [{'name': 'modulinkr-roles', 'protocol': 'openid-connect',
                            'protocolMapper': 'oidc-usermodel-realm-role-mapper',
                            'config': {'claim.name': 'realm_access.roles', 'jsonType.label': 'String',
                                       'multivalued': 'true', 'id.token.claim': 'true', 'access.token.claim': 'true'}}],
    }


def prepare(client_id, public_origin, identity=None):
    identity = identity or LocalIdentity()
    state = identity.state()
    expected = client_definition(client_id, public_origin, state['installation_id'])
    public_origin = expected['redirectUris'][0].removesuffix('/auth/callback')
    identity.bootstrap()
    realm = identity.owned_realm(state)
    if realm is None:
        raise ValueError('identity_owned_realm_required')
    binding = None
    if realm.get('attributes', {}).get(MANAGED_ATTRIBUTE) == 'true' and identity.system.path(CONFIGURATION).exists():
        binding = read_configuration(identity).get('gateway_clients', {}).get(client_id)
        if binding:
            if binding['origin'] != public_origin:
                raise ValueError('identity_gateway_origin_changed')
            expected = gateway_definition(expected, binding)
    directory = CONFIG_DIR / 'gateways'
    identity.installer.directory(directory, 0o700)
    destination = directory / (client_id + '.json')
    clients = identity.call('/clients?' + urlencode({'clientId': client_id}))
    if len(clients) > 1:
        raise ValueError('identity_gateway_client_ambiguous')
    if clients:
        registered = identity.call('/clients/' + clients[0]['id'])
        redirect_uris = registered.get('redirectUris') or []
        if (registered.get('attributes', {}).get(OWNER_ATTRIBUTE) != state['installation_id']
                or sorted(redirect_uris) != sorted(expected['redirectUris'])):
            raise ValueError('identity_unmanaged_gateway_client')
        saved = identity.read(destination)
        actual = identity.call('/clients/' + registered['id'] + '/client-secret')['value']
        if not secrets.compare_digest(saved['client_secret'], actual):
            raise ValueError('identity_gateway_client_secret_changed')
        if binding and saved['public_origin'] != public_origin:
            identity.write(destination, dict(saved, public_origin=public_origin))
        expected['secret'] = actual
        identity.call('/clients/' + registered['id'], 'PUT', expected, (204,))
    else:
        if identity.system.path(destination).exists():
            raise ValueError('identity_gateway_handover_without_client')
        expected['secret'] = secrets.token_hex(32)
        identity.call('/clients', 'POST', expected, (201,))
        registered = identity.call('/clients?' + urlencode({'clientId': client_id}))[0]
        saved = {'issuer': 'https://' + identity.metadata['hostname'] + '/realms/modulinkr',
                 'client_id': client_id, 'client_secret': expected['secret'], 'public_origin': public_origin,
                 'idle_seconds': 1800, 'maximum_seconds': 28800}
        identity.write(destination, saved)
    roles = [identity.call('/roles/' + name) for name in ((ADMIN_ROLE,USER_ROLE,FACTOR_ROLE) if binding else (ADMIN_ROLE,))]
    identity.call('/clients/' + registered['id'] + '/scope-mappings/realm', 'POST', roles, (204,))
    return {'client_id': client_id, 'handover_file': str(destination), 'administrative_permissions': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--client-id', required=True)
    parser.add_argument('--gateway-origin', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.client_id, args.gateway_origin), sort_keys=True))
    except (OSError, ValueError, KeyError):
        raise SystemExit('identity_gateway_client_preparation_failed') from None


if __name__ == '__main__':
    main()
