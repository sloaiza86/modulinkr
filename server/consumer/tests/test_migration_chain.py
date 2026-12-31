"""Compara el esquema creado desde cero con el de un despliegue existente en 010."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

from test_physical_ingest import Database

SERVER = Path(__file__).resolve().parents[2]
RUNNER = SERVER / 'db/apply_migrations.sh'
MIGRATIONS = sorted((SERVER / 'db/migrations').glob('*.sql'))
EXISTING = '010203040506'
NEW = 'abcdefabcdef'

# Se ejecuta el instalador real y solo se sustituye la conexión de psql por
# dos descriptores locales. PGlite conserva la sesión durante la comprobación.
ADAPTER = r"""
exec 3<&0 4>&1
psql() {
    if [[ "${@: -2:1}" == "-c" ]]; then
        printf '%s' "${@: -1}" > "$WORK/statement"
    else
        cat > "$WORK/statement"
    fi
    echo execute >&4
    read -r status <&3
    [ "$status" = ok ] || return 1
    cat "$WORK/result"
}
source "$1" --dir "$2"
"""


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'), 'PGlite required')
class MigrationChainTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.temp / 'migration chain'
        self.directory.mkdir()
        self.db = Database(self.directory)
        self.addCleanup(self.db.close)
        self.db.query('SET SESSION AUTHORIZATION postgres')

    def apply(self, limit, success=True):
        for path in MIGRATIONS[:limit]:
            shutil.copyfile(path, self.directory / path.name)
        output = []
        with subprocess.Popen(['bash', '-c', ADAPTER, 'adapter', str(RUNNER), str(self.directory)],
                              env=dict(os.environ, WORK=str(self.temp), MODULINKR_PSQL='psql'),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True) as process:
            for line in process.stdout:
                if line.strip() != 'execute':
                    output.append(line)
                    continue
                sql = (self.temp / 'statement').read_text()
                try:
                    if sql.lstrip().startswith('SELECT'):
                        rows = self.db.query(sql)['rows']
                        value = {True: 't', False: 'f'}.get(rows[0][0], rows[0][0]) if rows else ''
                    else:
                        self.db.execute_script(sql)
                        value = ''
                    (self.temp / 'result').write_text(value + '\n')
                    process.stdin.write('ok\n')
                except RuntimeError as error:
                    self.db.rollback()
                    output.append(str(error))
                    process.stdin.write('fail\n')
                process.stdin.flush()
            self.assertEqual(process.wait(timeout=10) == 0, success, ''.join(output))
        return ''.join(output)

    def scope(self, deployment):
        schema = 'ml_' + deployment
        def rows(sql):
            return sorted(tuple(value.replace(schema, 'scope') if isinstance(value, str) else value
                                for value in row) for row in self.db.query(sql, [schema])['rows'])
        return dict(
            tables=rows('SELECT tablename FROM pg_tables WHERE schemaname=$1'),
            columns=rows("""SELECT table_name,column_name,udt_name,is_nullable,is_identity,
                coalesce(column_default,'') FROM information_schema.columns WHERE table_schema=$1"""),
            indexes=rows("""SELECT tablename,indisunique,indisprimary,substring(indexdef FROM ' USING .*')
                FROM pg_indexes JOIN pg_index ON indexrelid=to_regclass(format('%I.%I',schemaname,indexname))
                WHERE schemaname=$1"""),
            constraints=rows("""SELECT relname,contype,pg_get_constraintdef(pg_constraint.oid) FROM pg_constraint
                JOIN pg_class ON conrelid=pg_class.oid WHERE connamespace=to_regnamespace($1)"""))

    def test_existing_scope_matches_a_fresh_one_and_keeps_history(self):
        self.apply(10)
        self.db.execute_script(f"""SELECT public.ensure_modulinkr_locations('{EXISTING}');
            SELECT public.ensure_modulinkr_events('{EXISTING}');
            INSERT INTO ml_{EXISTING}.nodes(node_id,name,device_uid) VALUES(1,'Sensor','112233445566');
            INSERT INTO ml_{EXISTING}.samples(origin,ts,seq,source,device_uid,boot_id,catalog_tag)
                VALUES(1,to_timestamp(1000),1,'lora','112233445566',1,'0000000000000001');""")
        self.apply(len(MIGRATIONS))
        for deployment in (EXISTING, NEW):
            self.db.query('SELECT public.ensure_modulinkr_assignments($1)', [deployment])
            self.db.query('SELECT public.ensure_modulinkr_events($1)', [deployment])
        self.assertEqual(self.db.query(f'SELECT device_uid,read_statuses FROM ml_{EXISTING}.samples')['rows'],
                         [['112233445566', None]])
        previous, current = self.scope(EXISTING), self.scope(NEW)
        for part in previous:
            self.assertEqual(previous[part], current[part], part)
        self.apply(len(MIGRATIONS))
        self.assertEqual(self.db.query('SELECT filename,checksum FROM schema_migrations ORDER BY filename')['rows'],
                         [[p.name, hashlib.sha256(p.read_bytes()).hexdigest()] for p in MIGRATIONS])

    def test_failed_registration_rolls_back_ddl_and_allows_retry(self):
        self.apply(1)
        self.db.execute_script("ALTER TABLE schema_migrations ADD CONSTRAINT stop CHECK(filename NOT LIKE '003%')")
        self.apply(3, success=False)
        self.assertEqual(self.db.query("SELECT to_regclass('public.node_health')")['rows'], [[None]])
        self.db.execute_script('ALTER TABLE schema_migrations DROP CONSTRAINT stop')
        self.apply(3)
        self.assertEqual(self.db.query('SELECT count(*)::int FROM schema_migrations')['rows'], [[3]])

    def test_health_index_rollback_preserves_history_and_requires_compatible_consumer(self):
        self.apply(19)
        scope = 'ml_' + EXISTING
        self.db.query('SELECT public.ensure_modulinkr_assignments($1)', [EXISTING])
        self.db.query(f"INSERT INTO {scope}.nodes(node_id,name) VALUES(1,'Sensor')")
        counters = 'node_id,boots,probes,reinits,resets,reboots'
        fields = counters + ',fault,reset_reason,tx_psend,tx_done,rx_valid'
        values = "1,1,0,0,0,0,'ninguno',1,0,0,0"
        previous = (f'INSERT INTO {scope}.node_health ({fields}) VALUES ({values}) '
                    f'ON CONFLICT ({counters}) DO NOTHING RETURNING node_id')
        self.assertEqual(self.db.query(previous)['rows'], [[1]])

        # Si no se puede registrar 020, el consumidor que usa el índice
        # anterior debe seguir reconociendo el evento ya guardado.
        self.db.query("ALTER TABLE schema_migrations ADD CONSTRAINT stop CHECK(filename NOT LIKE '020%')")
        self.apply(20, success=False)
        self.assertEqual(self.db.query(previous)['rows'], [])
        self.assertEqual(self.db.query("SELECT filename FROM schema_migrations WHERE filename LIKE '020%'")['rows'], [])
        self.db.query('ALTER TABLE schema_migrations DROP CONSTRAINT stop')
        self.apply(20)
        with self.assertRaisesRegex(RuntimeError, 'no unique or exclusion constraint'):
            self.db.query(previous)
        self.db.rollback()

        # Tras la sustitución del equipo se pueden repetir los contadores.
        # Restaurar el índice antiguo ya no permite conservar todas las filas.
        for uid in ('112233445566', 'aabbccddeeff'):
            self.db.query(f'INSERT INTO {scope}.node_health ({fields},device_uid,boot_id) '
                          f'VALUES ({values},$1,1)', [uid])
        with self.assertRaisesRegex(RuntimeError, 'could not create unique index'):
            self.db.query(f'CREATE UNIQUE INDEX previous_health ON {scope}.node_health ({counters})')
        self.db.rollback()
        self.assertEqual(self.db.query(f'SELECT device_uid FROM {scope}.node_health ORDER BY health_id')['rows'],
                         [[None], ['112233445566'], ['aabbccddeeff']])

    def test_changed_checksum_stops_before_the_next_migration(self):
        self.apply(1)
        self.db.execute_script("UPDATE schema_migrations SET checksum='changed'")
        self.assertIn('migration_checksum_mismatch', self.apply(3, success=False))
        self.assertEqual(self.db.query('SELECT count(*)::int FROM schema_migrations')['rows'], [[1]])

    def test_consumers_have_no_write_access_to_migration_tracking_or_reader_enrollment(self):
        roots = [str(SERVER.parent), str(SERVER), str(SERVER.parent / 'gateway/pi-service')]
        with patch.object(sys, 'path', roots + sys.path):
            from deploy.server import container_runtime as runtime
        self.db.execute_script('CREATE ROLE modulinkr_consumer LOGIN')
        self.apply(len(MIGRATIONS))
        native = subprocess.run(['bash', '-c', '''
            source "$1"
            step() { :; }
            ok() { :; }
            _psql_super() { cat; }
            db_grant_app
        ''', 'native', str(SERVER / 'lib/database.sh')], env=dict(os.environ, MODULINKR_DB_USER='modulinkr'),
            text=True, capture_output=True, check=True).stdout
        with patch.object(runtime, 'APP', SERVER), patch.object(runtime, 'wait_for'), \
                patch.object(runtime, 'command'), patch.object(runtime, 'secret', return_value=''), \
                patch.object(runtime, 'psql', return_value='1') as sql:
            runtime.prepare_database()
        container = sql.call_args.kwargs['data']
        for role, policy in [('modulinkr', native), ('modulinkr_consumer', container)]:
            with self.subTest(role=role):
                self.db.execute_script(policy)
                self.assertEqual(self.db.query("""SELECT
                    has_table_privilege($1,'public.schema_migrations','INSERT,UPDATE,DELETE,TRUNCATE'),
                    has_table_privilege($1,'public.deployment_readers','INSERT,UPDATE,DELETE,TRUNCATE'),
                    has_table_privilege($1,'public.cloud_resources','INSERT'),
                    has_table_privilege($1,'modulinkr_configuration.node_activation_changes','SELECT'),
                    has_table_privilege($1,'modulinkr_configuration.node_activation_changes','INSERT')""",
                    [role])['rows'], [[False, False, True, True, False]])

    def test_candidate_restore_records_installed_migrations_and_refuses_a_mismatched_history(self):
        with patch.object(sys, 'path', [str(SERVER.parent), *sys.path]):
            from deploy.server import backup_restore
        self.apply(16)
        self.db.execute_script('GRANT ALL ON public.schema_migrations, public.deployment_readers TO modulinkr')
        with patch.object(backup_restore, 'INSTALLED_MIGRATIONS', SERVER / 'db/migrations'):
            for name in backup_restore.HISTORY_MIGRATIONS:
                self.db.execute_script(backup_restore.history_migration_sql(name, 'native'))
            self.assertEqual(self.db.query('SELECT count(*)::int FROM public.schema_migrations')['rows'],
                             [[16 + len(backup_restore.HISTORY_MIGRATIONS)]])
            self.assertEqual(self.db.query("""SELECT
                has_table_privilege('modulinkr','public.schema_migrations','UPDATE'),
                has_table_privilege('modulinkr','public.deployment_readers','INSERT')""")['rows'], [[False, False]])
            self.apply(len(MIGRATIONS))
            self.db.execute_script("UPDATE public.schema_migrations SET checksum='changed' WHERE filename LIKE '017%'")
            with self.assertRaisesRegex(RuntimeError, 'migration_checksum_mismatch'):
                self.db.execute_script(backup_restore.history_migration_sql(backup_restore.HISTORY_MIGRATIONS[0], 'native'))
            self.db.rollback()
