"""Revisión local con API de campañas real y radio sustituida por SQLite temporal."""
import argparse
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
import json
import time
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from gui_v2_workspace_fixture import create_handler
from test_firmware_campaigns import CampaignApiTests, UIDS, VERSION, image_bytes, request_body
import firmware_campaign_api as api
import firmware_schedule
import otaapi
import supervision
import identity
import firmware_incidents


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dist', required=True)
    parser.add_argument('--port', type=int, default=58318)
    parser.add_argument('--state', default='/private/tmp/modulinkr-campaign-browser-state')
    parser.add_argument('--current-image', action='store_true')
    parser.add_argument('--index-sample', action='store_true')
    parser.add_argument('--incident-sample', action='store_true')
    args = parser.parse_args()
    fixture = CampaignApiTests()
    fixture.setUp()
    nodes = [dict(origin=1, device_uid=UIDS[0], name='Sensor exterior', online=True, parent_id=255, hop_count=1, fw_version='0.0.92', version_observed_at=time.time()),
             dict(origin=2, device_uid=UIDS[1], name='Supernodo del invernadero', online=False, parent_id=1, hop_count=2, transport='nbiot')]
    if args.current_image:
        fixture.buffer.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=?,catalog_json=? WHERE origin_id=1',
                                    (VERSION, time.time() - 300, json.dumps({'device_uid': UIDS[0], 'boot_id': 1})))
        fixture.buffer.conn.commit()
    if args.index_sample:
        nodes.extend([
            dict(origin=3, device_uid='000000000003', name='Sensor del taller con nombre extenso para comprobar la lectura de destinatarios en ventanas estrechas', online=True, parent_id=255, hop_count=1, fw_version='0.0.93+bbbbbbbbbbbb'),
            dict(origin=4, device_uid='000000000004', name='Relé del almacén', online=True, parent_id=1, hop_count=2, fw_version='0.0.92+cccccccccccc'),
            dict(origin=5, device_uid='000000000005', name='Equipo con identidad en conflicto', online=False, identity_blocked=True),
            dict(origin=6, device_uid='000000000006', name='Sensor pendiente de observación', online=False),
            dict(origin=7, name='Equipo pendiente de identidad', online=False),
        ])
        for node in nodes[2:]:
            if not node.get('device_uid'):
                continue
            identity.observe(fixture.buffer.conn, node['origin'], node['device_uid'], 1)
            if node.get('fw_version'):
                fixture.buffer.conn.execute('INSERT OR REPLACE INTO node_catalog VALUES(?,?,?,?,?,0)',
                    (node['origin'], node['fw_version'], node['name'], json.dumps({'device_uid':node['device_uid'],'boot_id':1}), time.time()-300))
        fixture.buffer.conn.commit()
    data = dict(disponible=True, version=VERSION, sha256=__import__('hashlib').sha256(image_bytes()).hexdigest(), bytes=len(image_bytes()), release_notes=['Revisión local con datos controlados.'])
    notices = supervision.Notifications(fixture.root / 'notifications.json')
    base_handler = create_handler(args.dist, args.state)

    class Handler(base_handler):
        def campaigns(self, method):
            with api._store() as store:
                firmware_schedule.tick(store.conn, store.images.directory)
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or '{}') if method == 'POST' else None
            response = fixture.client.request(method, self.path, **({'json': body} if body is not None else {}))
            return self.reply(response.json(), response.status_code)

        def do_GET(self):
            scenario = Path(args.state).read_text().strip() if Path(args.state).exists() else ''
            if scenario == 'campaign-error' and self.path.startswith('/api/firmware/campaigns'):
                return self.reply({'code':'campaign_storage_unavailable'}, 503)
            if self.path.startswith('/api/sistema/notificaciones'):
                with api._store() as store:
                    firmware_schedule.tick(store.conn, store.images.directory)
                    notices.operations(store.conn, time.time())
                notices.save(time.time())
                return self.reply(notices.snapshot())
            if self.path.startswith('/api/firmware/campaigns'):
                return self.campaigns('GET')
            return super().do_GET()

        def do_POST(self):
            if self.path.startswith('/api/sistema/notificaciones/leidas'):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or '{}')
                notices.read(body.get('ids'))
                return self.reply(notices.snapshot())
            if self.path.startswith('/api/firmware/campaigns'):
                return self.campaigns('POST')
            return super().do_POST()

    try:
        with patch.object(otaapi, 'firmware', return_value=data), patch.object(api.netstatus, 'network_state', return_value={'nodes': nodes}):
            if args.index_sample:
                opening = datetime.now(ZoneInfo('Europe/Madrid')).date() + timedelta(days=2)
                for index in range(23):
                    body = dict(request_body(), request_id=f'{index+1:032x}', device_uids=[UIDS[1], '000000000003'] if index % 2 else [UIDS[1]], start_date=(opening+timedelta(days=index)).isoformat())
                    body.pop('starts_at')
                    response = fixture.client.post('/api/firmware/campaigns', json=body)
                    if response.status_code != 201:
                        raise RuntimeError(response.text)
                    campaign_id = response.json()['campaign_id']
                    state = 'scheduled' if index == 0 else ('draft','cancelled','completed','expired')[index % 4]
                    fixture.buffer.conn.execute('UPDATE firmware_campaigns SET state=?,created_at=? WHERE campaign_id=?', (state,time.time()-index*60,campaign_id))
                    if state in ('completed','cancelled'):
                        fixture.buffer.conn.execute('UPDATE firmware_campaign_targets SET state=? WHERE campaign_id=?', ('confirmed' if state == 'completed' else 'cancelled',campaign_id))
                    if state == 'completed':
                        count = response.json()['image']['fragment_count']
                        bitmap = ((1 << count)-1).to_bytes((count+7)//8,'little')
                        fixture.buffer.conn.execute('UPDATE firmware_campaign_targets SET received_map=? WHERE campaign_id=?', (bitmap,campaign_id))
                    fixture.buffer.conn.commit()
                print('Synthetic index sample: campaigns=23 nodes=7', flush=True)
            if args.incident_sample:
                now=time.time()
                samples=[('node_no_response','preparation','scheduled',False),('hash_mismatch','verification','paused',False),('rolled_back','boot','completed',True)]
                for index,(code,phase,state,recovered) in enumerate(samples):
                    response=fixture.client.post('/api/firmware/campaigns',json=dict(request_body(),request_id=f'{100+index:032x}',starts_at='2026-01-01T00:00:00Z',timezone='UTC',start_time='00:00',end_time='23:59',max_windows=None))
                    if response.status_code!=201:
                        raise RuntimeError(response.text)
                    cid=response.json()['campaign_id']
                    fixture.buffer.conn.execute('UPDATE firmware_campaigns SET state=?,created_at=? WHERE campaign_id=?',(state,now-index*300-300,cid))
                    firmware_incidents.record(fixture.buffer.conn,cid,UIDS[0],code,phase,now-index*60)
                    if recovered:
                        fixture.buffer.conn.execute("UPDATE firmware_campaign_targets SET state='confirmed',received_map=X'0f' WHERE campaign_id=?",(cid,))
                        firmware_incidents.resolve(fixture.buffer.conn,cid,UIDS[0],now)
                    fixture.buffer.conn.commit()
                    print(f'Synthetic incident: campaign={cid} code={code} recovered={recovered}',flush=True)
                print('Synthetic incident sample: campaigns=3',flush=True)
            print(f'HTTP 127.0.0.1:{args.port}; database={fixture.database}; simulated radio', flush=True)
            ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
    finally:
        fixture.doCleanups()


if __name__ == '__main__':
    main()
