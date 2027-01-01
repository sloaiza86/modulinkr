"""Registro local de clientes OAuth de MCP en el ámbito gestionado de Keycloak."""
import argparse
import json
import pwd
import re
import secrets
from urllib.parse import urlencode

from api.mcp_identity import APPLICATIONS, Endpoint, SCOPE, WRITE_SCOPE
from api.mcp_registration import REGISTRATIONS, check_callback
from .management import read_configuration
from .realm import CONFIG_DIR, MANAGED_ATTRIBUTE, OWNER_ATTRIBUTE, REALM, LocalIdentity, identifier


def client_definition(client_id, endpoint, owner, redirect_uri, allow_writes):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}', client_id):
        raise ValueError('identity_mcp_client_invalid')
    human = redirect_uri is not None
    attributes = {OWNER_ATTRIBUTE: owner, 'modulinkr.mcp.resource': endpoint.resource,
                  'modulinkr.mcp.deployment': endpoint.deployment, 'access.token.signed.response.alg': 'RS256'}
    if human:
        check_callback(redirect_uri)
        attributes['pkce.code.challenge.method'] = 'S256'
    access_only = {'access.token.claim': 'true', 'id.token.claim': 'false', 'userinfo.token.claim': 'false'}
    return dict(clientId=client_id, protocol='openid-connect', enabled=True, publicClient=human,
                standardFlowEnabled=human, serviceAccountsEnabled=not human, consentRequired=human,
                implicitFlowEnabled=False, directAccessGrantsEnabled=False, fullScopeAllowed=False,
                redirectUris=[redirect_uri] if human else [], webOrigins=[], attributes=attributes,
                defaultClientScopes=['basic', SCOPE] + ([] if human else ['service_account']),
                optionalClientScopes=[WRITE_SCOPE] if allow_writes else [],
                protocolMappers=[
                    dict(name='modulinkr-mcp-audience', protocol='openid-connect', protocolMapper='oidc-audience-mapper',
                         config={**access_only, 'included.custom.audience': endpoint.resource}),
                    dict(name='modulinkr-mcp-deployment', protocol='openid-connect',
                         protocolMapper='oidc-hardcoded-claim-mapper',
                         config={**access_only, 'claim.name': 'modulinkr_deployment_id',
                                 'claim.value': endpoint.deployment, 'jsonType.label': 'String'})])


def ensure_scopes(identity, owner, names):
    existing = {s['name']: s for s in identity.call('/client-scopes')}
    if 'basic' not in existing:
        raise ValueError('identity_mcp_basic_scope_required')
    for name in names:
        attributes = {OWNER_ATTRIBUTE: owner, 'include.in.token.scope': 'true', 'display.on.consent.screen': 'true'}
        scope = existing.get(name)
        if not scope:
            identity.call('/client-scopes', 'POST', dict(name=name, protocol='openid-connect',
                                                          attributes=attributes), (201,))
        elif (scope.get('protocol') != 'openid-connect' or scope.get('protocolMappers')
              or not attributes.items() <= scope.get('attributes', {}).items()):
            raise ValueError('identity_mcp_scope_changed')


def check_client(actual, expected):
    for key, value in expected.items():
        if key in ('optionalClientScopes', 'defaultClientScopes', 'webOrigins', 'redirectUris'):
            valid = sorted(actual.get(key) or []) == sorted(value)
        elif key == 'attributes':
            valid = value.items() <= actual.get(key, {}).items()
        elif key == 'protocolMappers':
            found = {m['name']: m for m in actual.get(key, [])}
            valid = len(found) == len(value) and all(
                m['name'] in found and found[m['name']]['protocolMapper'] == m['protocolMapper']
                and m['config'].items() <= found[m['name']]['config'].items() for m in value)
        else:
            valid = actual.get(key) == value
        if not valid:
            raise ValueError('identity_mcp_client_changed:' + key)


def register(identity, owner, endpoint, client_id, redirect_uri, allow_writes, *, api_gid=None,
             registration_name=None):
    expected = client_definition(client_id, endpoint, owner, redirect_uri, allow_writes)
    clients = identity.call('/clients?' + urlencode({'clientId': client_id}))
    service = expected['serviceAccountsEnabled']
    private = registration_name is not None
    if private:
        # Solo se reutiliza una aplicación interactiva del índice nuevo. Un reintento
        # nunca cambia la devolución, los permisos ni las credenciales de un cliente.
        metadata = dict(oauth_client_id=client_id, name=registration_name, subject=None, allow_writes=allow_writes,
                        deployment=endpoint.deployment, issuer=endpoint.issuer, resource=endpoint.resource,
                        redirect_uri=redirect_uri)
        destination = REGISTRATIONS / (client_id + '.json')
        if identity.system.path(APPLICATIONS / destination.name).exists():
            raise ValueError('identity_mcp_client_conflict')
        if clients:
            if service:
                raise ValueError('identity_mcp_client_conflict')
            saved = json.loads(identity.installer.read_file(destination))
            # Una autorización de solo lectura puede utilizar un cliente que ya
            # admite órdenes. La definición de ese cliente se comprueba sin cambiarla.
            if not allow_writes and saved.get('allow_writes') is True:
                metadata['allow_writes'] = True
                expected = client_definition(client_id, endpoint, owner, redirect_uri, True)
            if saved != metadata:
                raise ValueError('identity_mcp_client_conflict')
        elif identity.system.path(destination).exists():
            raise ValueError('identity_mcp_client_conflict')
    if clients:
        actual = identity.call('/clients/' + identifier(identity.client(client_id)['id']))
        check_client(actual, expected)
    ensure_scopes(identity, owner, [SCOPE] + expected['optionalClientScopes'])
    if service and private:
        secret = secrets.token_hex(32)
    elif service:
        directory = CONFIG_DIR / 'mcp'
        identity.installer.directory(directory, 0o700)
        destination = directory / (client_id + '.json')
        # Se conserva la credencial antes del alta para poder reintentar una respuesta perdida.
        binding = dict(issuer=endpoint.issuer, resource=endpoint.resource, deployment=endpoint.deployment,
                       client_id=client_id, allow_writes=allow_writes)
        if not clients and not identity.system.path(destination).exists():
            identity.installer.write_file(destination, json.dumps(dict(binding, client_secret=secrets.token_hex(32))))
        saved = identity.read(destination)
        secret = saved.pop('client_secret')
        if binding != saved or not re.fullmatch('[a-f0-9]{64}', secret):
            raise ValueError('identity_mcp_handover_changed')
    if not clients:
        definition = dict(expected, secret=secret) if service else expected
        identity.call('/clients', 'POST', definition, (201,))
    path = '/clients/' + identifier(identity.client(client_id)['id'])
    actual = identity.call(path)
    check_client(actual, expected)
    result = dict(oauth_client_id=client_id, issuer=endpoint.issuer, resource=endpoint.resource,
                  scopes=[SCOPE] + expected['optionalClientScopes'])
    if service:
        if not secrets.compare_digest(identity.call(path + '/client-secret')['value'], secret):
            raise ValueError('identity_mcp_secret_changed')
        subject = identifier(identity.call(path + '/service-account-user')['id'])
        if private:
            result.update(subject=subject, client_secret=secret)
            metadata['subject'] = subject
        else:
            result.update(subject=subject, handover_file=str(destination))
    if private:
        if not clients:
            identity.installer.directory(REGISTRATIONS, 0o750, gid=api_gid)
            identity.installer.write_file(destination, json.dumps(metadata, sort_keys=True), mode=0o640, gid=api_gid)
        return result
    # La API solo puede leer los datos necesarios para seleccionar una aplicación.
    label = (actual.get('name') or '').strip()
    if not label.isprintable() or not 1 <= len(label) <= 128 or label.startswith('${'):
        label = client_id
    metadata = dict(oauth_client_id=client_id, name=label, subject=result.get('subject'), allow_writes=allow_writes,
                    deployment=endpoint.deployment, issuer=endpoint.issuer, resource=endpoint.resource)
    identity.installer.directory(APPLICATIONS, 0o750, gid=api_gid)
    identity.installer.write_file(APPLICATIONS / (client_id + '.json'), json.dumps(metadata, sort_keys=True),
                                  mode=0o640, gid=api_gid, replace=True)
    return result


def managed_endpoint(identity, resource=None):
    state = identity.state()
    identity.bootstrap()
    realm = identity.owned_realm(state)
    if (state['state'] != 'ready' or not realm or not realm.get('enabled')
            or realm.get('attributes', {}).get(MANAGED_ATTRIBUTE) != 'true'):
        raise ValueError('identity_management_configuration_required')
    settings = read_configuration(identity)
    deployments = {g['deployment_id'] for g in settings['gateway_clients'].values()}
    issuer = 'https://' + identity.metadata['hostname'] + '/realms/' + REALM
    if len(deployments) != 1 or settings['issuer'] != issuer:
        raise ValueError('identity_mcp_binding_invalid')
    if resource is None:
        resource = 'https://' + identity.metadata['hostname'] + '/mcp'
    return state['installation_id'], Endpoint(deployments.pop(), issuer, resource)


def prepare(client_id, resource, redirect_uri, allow_writes):
    identity = LocalIdentity()
    owner, endpoint = managed_endpoint(identity, resource)
    with identity.installer.lock():
        return register(identity, owner, endpoint, client_id, redirect_uri, allow_writes,
                        api_gid=pwd.getpwnam('modulinkr-api').pw_gid)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--client-id', required=True)
    parser.add_argument('--resource', required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--redirect-uri')
    mode.add_argument('--service-account', action='store_true')
    parser.add_argument('--allow-writes', action='store_true')
    args = parser.parse_args()
    try:
        result = prepare(args.client_id, args.resource, args.redirect_uri, args.allow_writes)
    except (OSError, ValueError, KeyError, TypeError) as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r'identity_[a-z0-9_:]+', str(error)) else None
        raise SystemExit(code or 'identity_mcp_preparation_failed') from None
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
