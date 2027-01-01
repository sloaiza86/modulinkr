"""Verifica agregación y CSV con las consultas del visor sobre datos controlados."""
import ast
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import re
import unittest
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'server'))
from api.history_gaps import separated_buckets
from api.history_labels import csv_text, label_channel_devices, reading_labels


class HttpError(Exception):
    def __init__(self, code, message): self.code=code; super().__init__(message)


class Cursor:
    def __init__(self, db, named=False): self.db=db; self.cur=db.cursor(); self.named=named
    def __enter__(self): return self
    def __exit__(self,*args): self.cur.close()
    def execute(self, sql, params):
        if re.search(r'%(?!s|%)', sql):
            raise AssertionError('Porcentaje literal sin parametrizar en SQL PostgreSQL')
        if sql.count('%s') != len(params):
            raise AssertionError('Cantidad de parámetros SQL incorrecta')
        self.catalog_dates = 'c.active_from' in sql
        self.channel_devices = 'FROM identity_catalogs i' in sql
        if self.channel_devices:
            sql = sql.replace('i.channel_ids && %s::bigint[]',
                              'EXISTS(SELECT 1 FROM json_each(i.channel_ids) WHERE value IN (SELECT value FROM json_each(%s)))')
            params = (json.dumps(params[0]),)
        self.catalog_definitions = 'FROM identity_catalogs WHERE' in sql
        if self.catalog_definitions:
            sql = sql.replace("catalog_json->'reads'", "json_extract(catalog_json, '$.reads')")
            sql = sql.replace('channel_ids && %s::bigint[]',
                              'EXISTS(SELECT 1 FROM json_each(channel_ids) WHERE value IN (SELECT value FROM json_each(%s)))')
            params = (json.dumps(params[0]),)
        sql=sql.replace('extract(epoch FROM s.ts)','s.ts')
        sql=sql.replace('IS NOT DISTINCT FROM','IS')
        params=list(params)
        if 'ANY(%s)' in sql:
            index=sql[:sql.index('ANY(%s)')].count('%s')
            ids=params.pop(index); sql=sql.replace('ANY(%s)','('+','.join('%s' for _ in ids)+')').replace('= (','IN (')
            params[index:index]=ids
        sql=sql.replace('%s','?')
        params=[x.timestamp() if isinstance(x,datetime) else x for x in params]
        self.cur.execute(sql,params)
    def _row(self, row):
        if row is not None and self.channel_devices:
            origin, ids, catalog, current, uid, inactive = row
            return origin, json.loads(ids), json.loads(catalog), bool(current), uid, inactive
        if row is not None and self.catalog_definitions:
            if len(row) == 5:
                uid, tag, origin, channel_ids, catalog = row
                return uid, tag, origin, json.loads(channel_ids), json.loads(catalog)
            uid, origin, channel_ids, reads = row
            return uid, origin, json.loads(channel_ids), json.loads(reads)
        if row is None or not self.catalog_dates: return row
        end = len(row) - (2 if self.named else 0)
        return (*row[:end-2], *(datetime.fromisoformat(x) if x else None for x in row[end-2:end]), *row[end:])
    def fetchone(self): return self._row(self.cur.fetchone())
    def fetchall(self): return [self._row(row) for row in self.cur.fetchall()]
    def __iter__(self):
        for row in self.cur:
            row = self._row(row)
            yield (datetime.fromtimestamp(row[0],timezone.utc),*row[1:]) if self.named else row


class Conn:
    def __init__(self, db): self.db=db
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def set_session(self, *, readonly, isolation_level): pass
    def cursor(self,name=None): return Cursor(self.db,bool(name))
    def close(self): pass


class SourcesTests(unittest.TestCase):
    def setUp(self):
        tree=ast.parse((Path(__file__).resolve().parents[3]/'server/api/data_routes.py').read_text())
        funcs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in
               ('_parse_channels','_parse_range','_catalog_date','_replacement_lineage','_unify_channels',
                '_resolve_channels','_equipment_channels','_activity_series','_equipment_series','catalog_nodes','series','export_csv')]
        for f in funcs: f.decorator_list=[]
        self.env=dict(Query=lambda x,**kwargs:x,HTTPException=HttpError,ApiError=HttpError,datetime=datetime,timezone=timezone,
                      separated_buckets=separated_buckets, csv_text=csv_text, reading_labels=reading_labels, label_channel_devices=label_channel_devices,
                      MAX_POINTS_CAP=2000,CSV_MAX_ROWS=500000,csv=csv,io=io,time=time,
                      ClosingStreamingResponse=lambda content,**kw:content, __name__='api.data_routes',__package__='api')
        exec(compile(ast.Module(body=funcs,type_ignores=[]),'dataapi.py','exec'),self.env)
        series, export, nodes = self.env['series'], self.env['export_csv'], self.env['catalog_nodes']
        self.env['series'] = lambda channels,desde,hasta,max_puntos=800,via='all',unificar=False: series(channels,desde,hasta,max_puntos,via,unificar)
        self.env['export_csv'] = lambda channels,desde,hasta,via='all',unificar=False: export(channels,desde,hasta,via,unificar)
        self.env['nodos'] = lambda incluir_anteriores=False,unificar=False: nodes(incluir_anteriores,unificar)
        self.db=sqlite3.connect(':memory:'); self.addCleanup(self.db.close)
        self.db.create_function('current_schema', 0, lambda: 'ml_010203040506')
        self.db.executescript('''ATTACH DATABASE ':memory:' AS modulinkr_configuration;
        CREATE TABLE modulinkr_configuration.node_activation_changes(deployment_id,device_uid,active,changed_at,change_id);
        CREATE TABLE nodes(node_id,name);
        CREATE TABLE channels(channel_id,read_id,unit,node_id,position,name,active_from,active_to);
        CREATE TABLE node_location_configs(device_uid,origin,catalog_tag);
        CREATE TABLE identity_catalogs(device_uid,origin,channel_ids,catalog_json,tag DEFAULT 1);
        CREATE TABLE samples(sample_id,ts,origin,source,device_uid DEFAULT '001122334455',catalog_tag DEFAULT 1);
        CREATE TABLE sample_values(sample_id,channel_id,value);
        INSERT INTO nodes VALUES(2,'Sensor ambiental');
        INSERT INTO channels VALUES(1,'temperature','C',2,0,'Temperatura','1970-01-01T00:00:00+00:00',NULL);
        INSERT INTO samples(sample_id,ts,origin,source) VALUES(1,1767225610,2,'lora'),(2,1767225620,2,'nbiot'),(3,1767225630,2,'lora');
        INSERT INTO sample_values VALUES(1,1,20),(2,1,22),(3,1,24);''')
        self.add_channel_catalog(1)
        for key in ('GATEWAY_CHANNELS', 'SERVER_CHANNELS'):
            self.env[key] = ast.literal_eval(next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == key for target in n.targets)))
        self.env['_conn']=lambda:Conn(self.db)
        self.args=dict(channels='1',desde='2026-01-01T00:00:00Z',hasta='2026-01-01T01:00:00Z')

    def add_channel_catalog(self, *channel_ids):
        read = dict(device='meter', slave_id=1, function=3, address=10, count=1,
                    type='u16', byte_order='big', scale=1, offset=0)
        self.db.execute('INSERT INTO identity_catalogs(device_uid,origin,channel_ids,catalog_json) VALUES(?,?,?,?)',
                        ('001122334455', 2, json.dumps(channel_ids),
                         json.dumps({'name': 'Sensor ambiental', 'reads': [read for _ in channel_ids]})))

    def test_selected_channel_uses_the_matching_device_or_a_safe_fallback(self):
        def device(tag, origin, name, number):
            catalog = dict(reads=[dict(device=number, slave_id=6)],
                           raw_modbus=dict(devices=[dict(name='Otro', slave_id=5), dict(name=name, slave_id=6)]))
            self.db.execute('INSERT INTO identity_catalogs VALUES (?,?,?,?,?)',
                            ('aa', origin, '[1]', json.dumps(catalog), tag))
        device(1, 2, 'Anterior', 1)
        device(2, 2, 'Sensor ambiental', 1)
        device(3, 5, 'Otro nodo', 1)
        def selected():
            return self.env['nodos'](unificar=True)[0]['channels'][0]
        self.assertNotIn('device_name', selected())
        self.db.execute("INSERT INTO node_location_configs VALUES ('aa', 2, 2)")
        channel = selected()
        self.assertEqual((channel['device'], channel['device_name']), (1, 'Sensor ambiental'))
        self.assertNotIn('raw_modbus', channel)
        self.assertNotIn('device', self.env['nodos']()[-1]['channels'][0])

    def test_equivalent_unit_label_preserves_previous_samples(self):
        self.db.executescript("""UPDATE channels SET active_to='2026-01-01T00:30:00+00:00' WHERE channel_id=1;
        INSERT INTO channels VALUES(2,'temperature','°C',2,0,'Temperatura','2026-01-01T00:30:00+00:00',NULL);
        INSERT INTO samples(sample_id,ts,origin,source) VALUES(4,1767227410,2,'lora');
        INSERT INTO sample_values VALUES(4,2,26);""")
        self.add_channel_catalog(2)
        resolved=self.env['_resolve_channels'](Cursor(self.db),[2],True)
        self.assertEqual(resolved[0]['channel_ids'],[2,1])
        self.assertEqual(resolved[0]['unit'],'°C')
        isolated=self.env['_resolve_channels'](Cursor(self.db),[2],False)
        self.assertEqual(isolated[0]['channel_ids'],[2])
        result=self.env['series'](**{**self.args,'channels':'2'},max_puntos=2000,unificar=True)
        points=result['series'][0]['points']
        self.assertEqual([point[1] for point in points],[20,22,24,None,26])
        self.assertEqual(self.db.execute('SELECT unit FROM channels WHERE channel_id=1').fetchone()[0],'C')

    def test_humidity_label_alias_preserves_both_catalogs(self):
        self.db.executescript("""UPDATE channels SET read_id='humidity',name='Humedad',unit='%RH',active_to='2026-01-01T00:30:00+00:00';
        INSERT INTO channels VALUES(2,'humidity','% HR',2,0,'Humedad','2026-01-01T00:30:00+00:00',NULL);""")
        self.add_channel_catalog(2)
        resolved=self.env['_resolve_channels'](Cursor(self.db),[2],True)
        self.assertEqual(resolved[0]['channel_ids'],[2,1])
        self.assertEqual(resolved[0]['unit'],'% HR')

    def test_unification_does_not_merge_other_units_or_names(self):
        self.db.executescript("""INSERT INTO channels VALUES(2,'temperature','°F',2,0,'Temperatura','2026-01-01T00:30:00+00:00',NULL);
        INSERT INTO channels VALUES(3,'temperature','°C',2,0,'Temperatura calibrada','2026-01-01T00:30:00+00:00',NULL);""")
        self.add_channel_catalog(2, 3)
        for channel in (2,3):
            resolved=self.env['_resolve_channels'](Cursor(self.db),[channel],True)
            self.assertEqual(resolved[0]['channel_ids'],[channel])

    def test_mixed_bucket_counts_and_filters(self):
        result=self.env['series'](**self.args,max_puntos=10)
        self.assertEqual(result['series'][0]['points'][0][1:],[22,2,1])
        result=self.env['series'](**self.args,max_puntos=10,via='nbiot')
        self.assertEqual(result['series'][0]['points'][0][1:],[22,0,1])

    def test_source_averages_remain_separate_in_same_bucket(self):
        self.db.execute('UPDATE sample_values SET value=50 WHERE sample_id=2')
        series = self.env['series'](**self.args, max_puntos=10)['series'][0]
        self.assertEqual(series['source_points']['lora'][0][1:], [22, 2, 0])
        self.assertEqual(series['source_points']['nbiot'][0][1:], [50, 0, 1])
        self.assertEqual(series['points'][0][1:], [31.333333, 2, 1])
        filtered = self.env['series'](**self.args, max_puntos=10, via='lora')['series'][0]
        self.assertIsNone(filtered['source_points']['nbiot'][0][1])

    def test_csv_keeps_original_source_and_respects_filter(self):
        text=''.join(self.env['export_csv'](**self.args,via='lora'))
        rows=list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows),2)
        self.assertEqual({r['via'] for r in rows},{'lora'})

    def test_invalid_filter_is_rejected(self):
        for name in ('series','export_csv'):
            with self.assertRaises(HttpError): self.env[name](**self.args,via="lora' OR true")

    def add_previous(self):
        cut = '2026-10-12T20:40:00+00:00'
        self.db.execute('UPDATE channels SET active_from=? WHERE channel_id=1', (cut,))
        self.db.execute('INSERT INTO channels VALUES(2,?,?,?,?,?,?,?)',
                        ('temperature','C',2,0,'Temperatura anterior','1970-01-01T00:00:00+00:00',cut))
        self.db.execute('INSERT INTO nodes VALUES(3,?)', ('Nodo retirado',))
        self.db.execute('INSERT INTO channels VALUES(3,?,?,?,?,?,?,?)',
                        ('humidity','%RH',3,0,'Humedad','1970-01-01T00:00:00+00:00',cut))

    def test_catalog_default_only_current_and_optional_previous(self):
        self.add_previous()
        current = self.env['nodos']()
        self.assertEqual([c['channel_id'] for n in current if n['node_id'] not in (0,255) for c in n['channels']], [1])
        full = self.env['nodos'](incluir_anteriores=True)
        self.assertEqual([c['channel_id'] for n in full if n['node_id'] not in (0,255) for c in n['channels']], [1,2,3])
        self.assertEqual(full[0]['channels'][1]['name'], 'Temperatura anterior')
        self.assertEqual(full[0]['channels'][1]['active_to'], '2026-10-12T20:40:00+00:00')
        self.assertTrue(full[1]['previous'])
        self.assertFalse(full[0]['previous'])

    def test_history_before_catalog_change_and_csv_keep_identity(self):
        self.add_previous()
        self.db.execute('UPDATE sample_values SET channel_id=2')
        args = {**self.args, 'channels':'2'}
        old = self.env['series'](**args, max_puntos=10)['series'][0]
        self.assertEqual(old['points'][0][1:], [22,2,1])
        current = self.env['series'](**self.args, max_puntos=10)['series'][0]
        self.assertEqual(current['points'], [])
        rows = list(csv.DictReader(io.StringIO(''.join(self.env['export_csv'](**args)))))
        self.assertEqual(len(rows), 3)
        self.assertNotIn('channel_id', rows[0])
        self.assertEqual({r['node_id'] for r in rows}, {'2'})
        self.assertEqual({r['read_id'] for r in rows}, {'temperature'})
        self.assertEqual({r['measure'] for r in rows}, {'Temperatura anterior'})
        self.assertEqual({r['active_to'] for r in rows}, {'2026-10-12T20:40:00+00:00'})

    def compatible_versions(self):
        self.add_previous()
        self.db.execute("UPDATE channels SET name='Temperatura' WHERE channel_id=2")
        self.add_channel_catalog(2)
        cut = int(datetime.fromisoformat('2026-10-12T20:40:00+00:00').timestamp())
        self.db.execute('UPDATE samples SET ts=? WHERE sample_id=1',(cut-20,))
        self.db.execute('UPDATE samples SET ts=? WHERE sample_id=2',(cut-10,))
        self.db.execute('UPDATE samples SET ts=? WHERE sample_id=3',(cut+10,))
        self.db.execute('UPDATE sample_values SET channel_id=2 WHERE sample_id IN (1,2)')
        self.db.execute('UPDATE sample_values SET value=50 WHERE sample_id=2')
        return dict(channels='1',desde='2026-10-12T20:39:00Z',hasta='2026-10-12T20:41:00Z',unificar=True)

    def test_logical_catalog_has_one_entry_with_previous_members(self):
        self.compatible_versions()
        nodes = self.env['nodos'](unificar=True)
        self.assertEqual(len([n for n in nodes if n['node_id'] not in (0,255)]),1)
        self.assertEqual(len(nodes[0]['channels']),1)
        channel = nodes[0]['channels'][0]
        self.assertEqual(channel['channel_id'],1)
        self.assertEqual(set(channel['channel_ids']),{1,2})
        self.assertFalse(channel['previous'])
        self.assertEqual(channel['active_from'],'1970-01-01T00:00:00+00:00')
        self.assertIsNone(channel['active_to'])

    def test_unified_series_includes_previous_samples_and_keeps_sources(self):
        args = self.compatible_versions()
        result = self.env['series'](**args,max_puntos=2000)['series']
        self.assertEqual(len(result),1)
        self.assertEqual([p[1] for p in result[0]['points']],[20,50,24])
        self.assertEqual(set(result[0]['channel_ids']),{1,2})
        self.assertEqual([p[1] for p in result[0]['source_points']['lora']],[20,None,24])
        self.assertEqual([p[1] for p in result[0]['source_points']['nbiot']],[None,50,None])
        both = self.env['series'](**{**args,'channels':'2,1'},max_puntos=2000)['series']
        self.assertEqual(both,result)
        rows = list(csv.DictReader(io.StringIO(''.join(self.env['export_csv'](**args)))))
        self.assertEqual(len(rows),3)
        self.assertEqual({row['node'] for row in rows}, {'Sensor ambiental'})
        self.assertEqual([row['active_from'] for row in rows],
                         ['1970-01-01T00:00:00+00:00'] * 2 + ['2026-10-12T20:40:00+00:00'])

    def test_bucket_average_is_weighted_by_samples_across_versions(self):
        args = self.compatible_versions()
        args.update(desde='2026-10-12T20:00:00Z',hasta='2026-10-12T22:00:00Z')
        result = self.env['series'](**args,max_puntos=10)['series'][0]
        self.assertEqual(result['points'][0][1:],[31.333333,2,1])
        self.assertEqual(result['source_points']['lora'][0][1],22)
        self.assertEqual(result['source_points']['nbiot'][0][1],50)

    def test_node_read_name_and_unit_are_required_for_continuity(self):
        self.compatible_versions()
        for field,value in [('node_id',3),('read_id','other'),('name','Otra temperatura'),('unit','F')]:
            original = self.db.execute(f'SELECT {field} FROM channels WHERE channel_id=2').fetchone()[0]
            self.db.execute(f'UPDATE channels SET {field}=? WHERE channel_id=2',(value,))
            channel = self.env['nodos'](unificar=True)[0]['channels'][0]
            self.assertEqual(channel['channel_ids'],[1],field)
            self.db.execute(f'UPDATE channels SET {field}=? WHERE channel_id=2',(original,))

    def test_retired_versions_are_one_previous_measure_and_null_units_match(self):
        self.compatible_versions()
        self.db.execute('UPDATE channels SET unit=NULL WHERE node_id=2')
        current = self.env['nodos'](unificar=True)[0]['channels'][0]
        self.assertEqual(set(current['channel_ids']),{1,2})
        self.db.execute("UPDATE channels SET active_to='2026-10-13T00:00:00+00:00' WHERE channel_id=1")
        self.assertEqual([n for n in self.env['nodos'](unificar=True) if n['node_id'] not in (0,255)],[])
        old = self.env['nodos'](incluir_anteriores=True,unificar=True)[0]['channels'][0]
        self.assertEqual(old['channel_id'],1)
        self.assertEqual(set(old['channel_ids']),{1,2})
        self.assertTrue(old['previous'])

    def test_missing_channel_is_rejected_before_series_query(self):
        for name in ('series','export_csv'):
            with self.assertRaises(HttpError) as error:
                self.env[name](**{**self.args,'channels':'1,999'},unificar=True)
            self.assertEqual(error.exception.code,404)
