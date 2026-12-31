"""Gateway y API reales con transporte HTTP controlado y PostgreSQL temporal."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
from urllib.parse import quote
from unittest.mock import patch

import httpx
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI
from fastapi.testclient import TestClient

FIRMWARE = Path(__file__).resolve().parents[3]
# Las pruebas del Servidor comparten nombres de módulo con las del visor.
with patch.object(sys, "path", [str(FIRMWARE / path) for path in ('gateway/pi-web', 'gateway/pi-service', 'server', 'server/api/tests', 'server/consumer/tests', 'server/consumer')] + sys.path):
    from test_security import CertificateFactory
    from test_postgres_queries import PostgresAdapter
    from test_physical_ingest import Database
    from api.app import create_app
    from api.configuration import Settings
    from api.identities import IdentityRegistry
    import identity_ingest
    import cloud_client
    import cloud_runtime
    import dataapi
    import dbapi
    import eventsapi
    import netstatus
    import operational_events


class CloudApiFixture:
    def __init__(self):
        self.directory = tempfile.TemporaryDirectory(prefix='modulinkr-cloud-roundtrip-')
        self.root = Path(self.directory.name)
        self.uid = '010203040506'
        self.process = Database()
        self.database = PostgresAdapter(self.process)
        self.factory = CertificateFactory()
        key, csr = self.factory.request(self.uid, 'gateway_api')
        self.pem = self.factory.sign(csr)
        self.certificate, self.key = self.root / 'client.pem', self.root / 'client.key'
        self.certificate.write_text(self.pem)
        self.key.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.key.chmod(0o600)
        configuration = Settings(str(self.root / 'registry.sqlite'), secrets.token_urlsafe(48))
        self.registry = IdentityRegistry(configuration.registry_path)
        self.fingerprint = self.registry.register(self.pem, self.uid, self.uid, 'gateway_api')
        self.api = TestClient(create_app(configuration, self.database, self.registry), raise_server_exceptions=False)
        self.auth = {'x-modulinkr-proxy-key': configuration.proxy_secret,
                     'x-modulinkr-client-verify': 'SUCCESS', 'x-modulinkr-client-cert': quote(self.pem)}
        stats = dict.fromkeys(('reg_bad','reg_ok','reg_synced','materialized','inserted','dup','quarantined','msg_bad'), 0)
        catalog = dict(schema_version='4.0', deployment_id=self.uid, node_id=1, device_uid='112233445566',
                       catalog_tag='0011223344556677', name='Sensor', reads=[dict(id='temp',name='Temperatura',unit='C',scale=1)])
        identity_ingest.register(self.process, 1, catalog, stats)
        for seq, source in ((1,255),(2,1)):
            identity_ingest.telemetry(self.process, source, dict(schema_version='4.0',deployment_id=self.uid,
                samples=[dict(origin=1,device_uid=catalog['device_uid'],catalog_tag=catalog['catalog_tag'],boot_id=1,
                              seq=seq,ts=1000+seq*10,v=[20+seq])]), stats)
        self.process.commit()
        self.local_path = self.root / 'local.sqlite'
        with sqlite3.connect(self.local_path) as local:
            local.executescript('CREATE TABLE identity_bindings(origin INTEGER PRIMARY KEY,uid TEXT,conflict INTEGER);')
            local.execute('INSERT INTO identity_bindings VALUES(255,?,0)', (self.uid,))
            operational_events.initialize(local)
        self.calls = []
        def forward(request):
            self.calls.append(request)
            headers = {**self.auth, **({'x-modulinkr-actor': request.headers['x-modulinkr-actor']} if 'x-modulinkr-actor' in request.headers else {})}
            if 'content-type' in request.headers: headers['content-type'] = request.headers['content-type']
            response = self.api.request(request.method, request.url.raw_path.decode(), content=request.content, headers=headers)
            return httpx.Response(response.status_code, headers=response.headers, content=response.content)
        client_class = cloud_client.CloudClient
        factory = lambda settings: client_class(settings, httpx.MockTransport(forward))
        origin = 'https://api.example.test'
        self.settings = cloud_client.CloudSettings(f'{origin}/api/v1', str(self.certificate), str(self.key),
                                                   trusted_origin=origin)
        self.patches = [patch.object(cloud_client,'CloudClient',side_effect=factory),
                        patch.object(cloud_runtime,'CloudClient',side_effect=factory),
                        patch.object(cloud_runtime,'_settings',self.settings),patch.object(netstatus,'DB_PATH',str(self.local_path)),
                        patch.dict(os.environ,{'MODULINKR_WEB_USER':'operator'})]
        cloud_runtime.clients.close()
        dataapi.clear_cache()
        for item in self.patches: item.start()
        app = FastAPI()
        @app.middleware('http')
        async def synthetic_identity(request, call_next):
            request.state.identity_subject = 'synthetic-subject'
            return await call_next(request)
        for router in (dataapi.router, dbapi.router, eventsapi.router): app.include_router(router)
        self.gateway = TestClient(app, raise_server_exceptions=False)
        self.gateway.cookies.set('modulinkr_s','test-session')

    def quarantine(self):
        self.process.execute_script("""SET search_path=ml_010203040506;
            INSERT INTO quarantine(origin,ts,seq,source,v,reason) VALUES
            (2,to_timestamp(1000),1,'lora','[5]','unknown_node'),
            (3,to_timestamp(1000),2,'nbiot','[7]','no_channels');""")

    def json(self, path, **params):
        response = self.gateway.get(path, params=params)
        if response.status_code != 200: raise AssertionError((response.status_code,response.text))
        return response.json()

    def close(self):
        self.gateway.close()
        self.api.close()
        cloud_runtime.clients.close()
        dataapi.clear_cache()
        for item in reversed(self.patches): item.stop()
        self.process.close()
        self.directory.cleanup()
