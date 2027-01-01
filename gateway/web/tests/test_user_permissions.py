"""Comprueba los límites del catálogo sobre las operaciones efectivas del Gateway."""
from pathlib import Path
import sys
import unittest
from fastapi import HTTPException
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from user_permissions import authorize, required_permissions


class PermissionsTests(unittest.TestCase):
    def allowed(self,method,path,permissions): authorize(method,path,{'canManage':False,'permissions':permissions})

    def test_matrix_requires_every_grant_on_direct_calls(self):
        for method,path,grants in [
            ('GET','/api/datos/csv',['readings.view','data.export']),
            ('GET','/api/alarms',['alarms.view']), ('POST','/api/alarms/rules',['alarms.manage']),
            ('GET','/api/logs/diagnostico',['diagnostics.view']),
            ('POST','/api/logs/diagnostico/services',['diagnostics.run']),
            ('POST','/api/backups/create',['backups.create']),
            ('POST','/api/updates/schedules',['updates.install']),
            ('POST','/api/updates/install/server',['updates.install']),
            ('POST','/api/updates/install/gateway',['updates.install']),
            ('POST','/api/updates/install/gateway',['updates.gateway']),
            ('POST','/api/updates/prepare/radio',['firmware.install']),
        ]:
            with self.subTest(method=method,path=path):
                self.allowed(method,path,grants)
                for key in grants:
                    with self.assertRaises(HTTPException):
                        self.allowed(method,path,set(grants)-{key})
        for path in ('/api/updates/schedules','/api/updates/install/server',
                     '/api/backups/restore','/api/backups/recovery-code','/api/identity/operations/policy'):
            with self.assertRaises(HTTPException):
                self.allowed('POST',path,['firmware.install','gateway.configure','backups.create','updates.gateway'])

    def test_integration_scope_and_dependencies(self):
        for service in ('database', 'mqtt', 'mcp'):
            base = '/api/integrations/'+service
            prefix = 'integrations.'+service+'.'
            view = prefix+'view'
            self.allowed('GET',base,[view])
            self.allowed('POST',base+'/clients/client_1/revoke',[view,prefix+'credentials'])
            client = [view,prefix+'credentials']
            if service!='database':
                self.allowed('POST',base+'/settings',[view,prefix+'toggle'])
                client.append(prefix+'configure')
            else:
                self.assertIsNone(required_permissions('POST',base+'/settings'))
            self.allowed('POST',base+'/clients',client)
            if service in ('mqtt', 'mcp'):
                self.allowed('POST', base + '/preview', client)
                self.assertIsNone(required_permissions('GET', base + '/preview'))
            else:
                self.assertIsNone(required_permissions('POST', base + '/preview'))
            if service == 'mcp':
                self.allowed('POST', base + '/connect', client)
                self.assertIsNone(required_permissions('GET', base + '/connect'))
            else:
                self.assertIsNone(required_permissions('POST', base + '/connect'))
            for key in client:
                with self.assertRaises(HTTPException):
                    self.allowed('POST',base+'/clients',set(client+[prefix+'toggle'])-{key})
            for other in ('database','mcp','mqtt'):
                if other != service:
                    with self.assertRaises(HTTPException):
                        self.allowed('GET','/api/integrations/'+other,client)

    def test_only_current_viewer_path_is_registered(self):
        self.assertEqual(required_permissions('GET', '/'), ())
        for path in ('/v2', '/v2/'):
            with self.subTest(path=path):
                self.assertIsNone(required_permissions('GET', path))

    def test_retired_assistants_have_no_permission_rules(self):
        for method, path in (("GET", "/api/ia/estado"), ("POST", "/api/ia/guardar"),
                             ("POST", "/api/ia/modbus/proponer"), ("POST", "/api/ai/sessions"),
                             ("GET", "/api/ai/sessions/previous"), ("POST", "/api/ai/sessions/previous/extract")):
            with self.subTest(method=method, path=path):
                self.assertIsNone(required_permissions(method, path))

    def test_reading_profile_cannot_write_or_restart(self):
        self.allowed('GET','/api/red/resumen',['readings.view'])
        for path in ('/api/comandos/nodos/1','/api/mantenimiento/nodos/1/restart','/api/mantenimiento/reiniciar/gateway'):
            with self.assertRaises(HTTPException): self.allowed('POST',path,['readings.view'])
    def test_firmware_exception_does_not_grant_node_or_gateway_writes(self):
        self.allowed('POST','/api/firmware/campaigns',['firmware.install'])
        self.allowed('POST','/api/config/lora/firmware/instalar',['firmware.install'])
        with self.assertRaises(HTTPException): self.allowed('POST','/api/config/lora/enviar',['firmware.install'])

    def test_usb_firmware_does_not_require_campaign_or_history_access(self):
        for path in ('/api/config/firmware', '/api/config/rak', '/api/config/lora/firmware',
                     '/api/config/lora/firmware/difusion'):
            self.allowed('GET', path, ['firmware.install'])
        self.allowed('POST', '/api/firmware/attempts/usb', ['firmware.install'])
        for path in ('/api/firmware/attempts', '/api/firmware/campaigns', '/api/firmware/campaigns/options'):
            with self.assertRaises(HTTPException) as denied:
                self.allowed('GET', path, ['firmware.install'])
            self.assertEqual(denied.exception.status_code, 403)
            self.allowed('GET', path, ['firmware.install', 'readings.view'])

    def test_new_operations_have_separate_permissions(self):
        for path,permission in (('/api/cloud/connection','gateway.configure'),('/api/mantenimiento/reiniciar/web','gateway.restart'),('/api/sistema/notificaciones/leidas','notifications.confirm'),('/api/datos/cuarentena/borrado/confirmar','data.manage')):
            self.allowed('POST',path,[permission])
            with self.assertRaises(HTTPException): self.allowed('POST',path,['readings.view'])
    def test_unknown_operation_denied(self):
        self.assertIsNone(required_permissions('POST','/api/new-operation'))
        with self.assertRaises(HTTPException): self.allowed('POST','/api/new-operation',['readings.view'])
    def test_administrator_retains_all_operations(self):
        authorize('POST','/api/new-operation',{'canManage':True,'permissions':[]})

    def test_configuration_read_has_the_same_rules_for_request_and_result(self):
        for method, path in (('POST', '/api/config/mesh/leer'),
                             ('POST', '/api/config/mesh/leer/cancelar'),
                             ('POST', '/api/config/lora/leer'),
                             ('GET', '/api/config/lora/leer/estado')):
            with self.subTest(path=path):
                self.allowed(method, path, ['nodes.configure', 'readings.view'])
                for access in ([], ['nodes.configure'], ['readings.view'], ['lora.configure']):
                    with self.assertRaises(HTTPException) as error:
                        self.allowed(method, path, access)
                    self.assertEqual(error.exception.status_code, 403)
        self.allowed('GET', '/api/red/resumen', ['readings.view'])

    def test_control_write_requires_read_access_even_with_write_grant(self):
        path = '/api/comandos/nodos/7'
        self.allowed('GET', path, ['readings.view'])
        self.allowed('POST', path, ['readings.view', 'controls.write'])
        for access in ([], ['controls.write'], ['readings.view']):
            with self.subTest(access=access):
                with self.assertRaises(HTTPException) as error:
                    self.allowed('POST', path, access)
                self.assertEqual(error.exception.status_code, 403)

    def test_temporary_silence_requires_radio_access_for_both_operations(self):
        for method, path in (('POST', '/api/config/lora/silencio'),
                             ('GET', '/api/config/lora/silencio/estado')):
            with self.subTest(path=path):
                self.allowed(method, path, ['lora.configure'])
                for access in ([], ['nodes.configure'], ['readings.view']):
                    with self.assertRaises(HTTPException):
                        self.allowed(method, path, access)
        with self.assertRaises(HTTPException):
            self.allowed('GET', '/api/config/red', ['lora.configure'])

    def test_network_config_requires_both_permissions(self):
        self.allowed('POST','/api/config/mesh/enviar',['nodes.configure','lora.configure'])
        with self.assertRaises(HTTPException): self.allowed('POST','/api/config/mesh/enviar',['nodes.configure'])

    def test_integrated_raw_identity_and_radio_routes_remain_scoped(self):
        for method, path, permission in (
            ('GET','/api/modbus/raw/nodes','readings.view'),
            ('GET','/api/modbus/raw/requests/123','readings.view'),
            ('POST','/api/modbus/raw/nodes/1/requests','readings.view'),
            ('POST','/api/mqtt/devices/enrollments','nodes.configure'),
            ('POST','/api/mqtt/devices/identity-installations','nodes.configure'),
            ('POST','/api/mqtt/devices/identity-checks','nodes.configure'),
            ('GET','/api/radio/firmware/status','firmware.install'),
            ('POST','/api/radio/firmware/update','firmware.install'),
        ):
            self.allowed(method,path,[permission])
            with self.assertRaises(HTTPException):
                self.allowed(method,path,[])

    def test_assistant_routes_keep_provider_and_node_permissions_separate(self):
        for method, path, permission in (
            ('GET', '/api/ai/provider', 'gateway.configure'),
            ('POST', '/api/ai/provider', 'gateway.configure'),
            ('GET', '/api/ai/status', 'nodes.configure'),
            ('POST', '/api/ai/catalogs', 'nodes.configure'),
            ('GET', '/api/ai/catalogs/session', 'nodes.configure'),
            ('GET', '/api/ai/catalogs/session/result', 'nodes.configure'),
            ('POST', '/api/ai/catalogs/session/preview', 'nodes.configure'),
            ('POST', '/api/ai/catalogs/session/discard', 'nodes.configure'),
            ('POST', '/api/ai/catalogs/session/review', 'nodes.configure'),
        ):
            with self.subTest(method=method, path=path):
                self.allowed(method, path, [permission])
                for other in {'gateway.configure', 'nodes.configure', 'readings.view'} - {permission}:
                    with self.assertRaises(HTTPException):
                        self.allowed(method, path, [other])
