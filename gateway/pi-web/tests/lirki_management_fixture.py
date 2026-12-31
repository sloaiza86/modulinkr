"""Pruebas del flujo nativo de alarmas con los modelos y el almacén del Servidor en un directorio temporal."""
from __future__ import annotations

import time

from fastapi import HTTPException, Request

import alarm_api
import smtp_api
from api.smtp_settings import SmtpInput, SmtpStore, SmtpTest, snapshot as mail_snapshot
from api.alarm_routes import RuleInput, RuleRemoval
from api.alarm_store import AlarmStore

DEPLOYMENT = 'ffffffffffff'


def attach_management(app, gateway, directory, subject, admin):
    if not hasattr(gateway, 'alarm_store'):
        from gui_v2_review_backups import ReviewBackups
        gateway.review_backups = ReviewBackups()
        gateway.alarm_store = AlarmStore(getattr(gateway, 'fixture_directory', directory) / 'alarms-demo.sqlite')
        gateway.smtp_state = 'configured'
        gateway.mail_store = SmtpStore(getattr(gateway, 'fixture_directory', directory) / 'mail-demo.sqlite')
        gateway.mail_tests = []
        gateway.recipients = [dict(id=subject, name='Operación', username='operacion'),
                              dict(id='team', name='Turno de tarde', username='tarde')]

    def allowed(request):
        if not admin or request.method == 'POST' and request.headers.get('x-modulinkr-csrf') != 'workspace-fixture':
            raise HTTPException(403)

    @app.get('/api/backups')
    def backups(request: Request):
        allowed(request)
        status = gateway.review_backups.get('')
        if getattr(gateway, 'needs_backup_access', False):
            status['server']['source_available'] = False
        return status

    @app.post('/api/backups/create')
    async def create_backup(request: Request):
        allowed(request)
        data = await request.json()
        if data.get('component') == 'server' and getattr(gateway, 'needs_backup_access', False):
            with gateway.review_backups.lock:
                if not gateway.review_backups.authorizations.pop(data.get('access_id'), None):
                    raise HTTPException(409)
        return gateway.review_backups.post('/create', await request.body())

    @app.get('/api/identity/users')
    def users(request: Request):
        allowed(request)
        return dict(accounts=[], actorId=subject, revision=1, policy=dict(emailDelivery='available'),
                    profiles=[dict(id='limited', label='Consulta', administrator=False)], permissionGroups=[])

    @app.get('/api/smtp')
    def mail(request: Request):
        allowed(request)
        return smtp_api._public(mail_snapshot(*gateway.mail_store.load(DEPLOYMENT)))

    @app.post('/api/smtp')
    async def save_mail(request: Request):
        allowed(request)
        data = SmtpInput.model_validate(await smtp_api._body(request, smtp_api.SAVE_FIELDS))
        result = mail_snapshot(*gateway.mail_store.save(DEPLOYMENT, data))
        gateway.smtp_state = result['state']
        return smtp_api._public(result)

    @app.post('/api/smtp/test')
    async def test_mail(request: Request):
        allowed(request)
        body = SmtpTest.model_validate(await smtp_api._body(request, smtp_api.TEST_FIELDS))
        gateway.mail_tests.append(body.recipient)
        return smtp_api._public(dict(state='accepted'), test=True)

    @app.get('/api/alarms')
    def snapshot(request: Request):
        allowed(request)
        return alarm_api._public(dict(gateway.alarm_store.snapshot(DEPLOYMENT), smtp_state=gateway.smtp_state), 'alarms')

    @app.get('/api/alarms/options')
    def choices(request: Request):
        allowed(request)
        nodes = gateway.snapshot()['state']['nodes']
        identities = {n['origin']: n['device_uid'] for n in nodes}
        channels = [dict(c, device_uid=identities[row['node_id']]) for row in gateway.channels()
                    if row['node_id'] in identities for c in row['channels']]
        return alarm_api._public(dict(nodes=nodes, channels=channels, recipients=gateway.recipients,
                                 components=['gateway_radio'], certificates=['gateway_tls'],
                                 resources=[host + '_' + metric for host in ('gateway', 'server')
                                            for metric in ('cpu', 'memory', 'storage')]), 'alarms/options')

    @app.get('/api/alarms/episodes/{identifier}')
    def episode(request: Request, identifier: str):
        allowed(request)
        return alarm_api._public(gateway.alarm_store.episode(DEPLOYMENT, identifier), 'alarms/episodes/' + identifier)

    @app.post('/api/alarms/rules')
    async def save(request: Request):
        allowed(request)
        body = RuleInput.model_validate(await alarm_api._body(request, 'alarms/rules'))
        spec = body.model_dump(exclude={'id', 'revision'}, exclude_none=True)
        result = gateway.alarm_store.save_rule(DEPLOYMENT, body.id, body.revision, spec, int(time.time()))
        return alarm_api._public(result, 'alarms/rules')

    @app.post('/api/alarms/rules/remove')
    async def remove(request: Request):
        allowed(request)
        body = RuleRemoval.model_validate(await alarm_api._body(request, 'alarms/rules/remove'))
        return gateway.alarm_store.remove_rule(DEPLOYMENT, body.id, body.revision, int(time.time()))
