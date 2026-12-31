"""Recuperación supervisada del Servidor Compose con la base de datos actual."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name) for name in ('gateway/pi-service', 'deploy', 'tools')]
from compose_update import (BACKUP_CAPTURE, BACKUP_RUNNER, BLUEPRINT_FILES, IMAGE_ID, LOCAL_TAG,
                            SERVICES, ComposeUpdate, runner_record, sync_runner_parent)
from install_compose_updates import compose_args, installed_worker_layout
from install_update_runtime import worker_status
from update_catalog import DIGEST, UpdateError, canonical, matched, version_number, write_bytes
from update_install import locked_server_backup, protected_directory, safe_target

STATE = Path('/var/lib/modulinkr-compose-updates/server')
SOCKET = Path('/run/modulinkr-compose-updates/server/control.sock')
BASE = {'entry', 'database'}
MIGRATION = re.compile(r'[0-9]{3}_[a-z0-9_]+\.sql')
POLICY = ('db/apply_migrations.sh', 'api/query_access.sql')
IMAGE_FILES = """
import hashlib, json
from pathlib import Path
root = Path('/opt/modulinkr')
files = [root / name for name in ('db/apply_migrations.sh', 'api/query_access.sql')]
files.extend((root / 'db/migrations').glob('*.sql'))
print(json.dumps({str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}))
"""
# Se contrasta el permiso efectivo, que también puede proceder de otro rol.
PRIVILEGES = """
SELECT has_function_privilege('modulinkr-api',
    'modulinkr_configuration.set_node_active(text,integer,text,text,boolean)', 'EXECUTE')
AND NOT has_function_privilege('modulinkr_consumer',
    'modulinkr_configuration.set_node_active(text,integer,text,text,boolean)', 'EXECUTE')
AND NOT has_table_privilege('modulinkr_consumer', 'public.schema_migrations',
                            'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
AND NOT has_table_privilege('modulinkr_consumer', 'public.deployment_readers',
                            'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname IN ('modulinkr_consumer','modulinkr-api')
                AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls));
"""


def require(condition, reason='update_recovery_incomplete'):
    if not condition:
        raise UpdateError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def trusted(path):
    info = safe_target(path).lstat()
    require(info.st_nlink == 1 and info.st_size > 0, 'update_runtime_file_untrusted')
    return path


def private(path):
    require(not trusted(path).stat().st_mode & 0o077, 'update_runtime_file_untrusted')
    return path


def read_record(path):
    require(private(path).stat().st_size <= 4 * 1024 * 1024)
    raw = path.read_bytes()
    obj = json.loads(raw)
    require(isinstance(obj, dict) and canonical(obj) == raw)
    return obj


def validate(record):
    services = list(SERVICES['server'])
    previous = record.get('previous_services')
    required = [name for name in services if name != 'update-distribution']
    require(record.get('migration_started') is True and 'installed' not in record
            and version_number(record.get('previous_version'))
            and matched(LOCAL_TAG, record.get('tag')) and record['tag'].startswith('modulinkr/server:')
            and not record['tag'].endswith(':previous')
            and matched(IMAGE_ID, record.get('image')) and matched(IMAGE_ID, record.get('replacement'))
            and record['image'] != record['replacement']
            and previous in (required, services) and record.get('services') == previous
            and 'previous_blueprint' in record and 'blueprint' in record
            and all(value is None or matched(DIGEST, value)
                    for value in (record['previous_blueprint'], record['blueprint'])))
    require(record.get('backup_runner_rollback') is True and 'backup_runner' in record)
    return previous


def expected_files():
    root = ROOT / 'server'
    files = [root / item for item in POLICY]
    files.extend((root / 'db/migrations').glob('*.sql'))
    return {str(f.relative_to(root)): digest(f.read_bytes()) for f in files}


def migrations(files, rows):
    expected = sorted((Path(name).name, value) for name, value in files.items() if name not in POLICY)
    require(expected and all(MIGRATION.fullmatch(name) and matched(DIGEST, value) for name, value in expected)
            and sorted(tuple(line.split('|')) for line in rows.splitlines()) == expected,
            'update_recovery_migrations_changed')
    return len(expected)


def schema_digest(data):
    # pg_dump y pg_restore generan una clave distinta para cada sesión de psql.
    data = re.sub(rb'(?m)^\\(un)?restrict [a-zA-Z0-9]+$', rb'\\\1restrict', data)
    require(b'CREATE TABLE public.schema_migrations' in data, 'update_recovery_schema_invalid')
    return digest(data)


class Recovery:
    def __init__(self, controller):
        self.controller = controller
        self.state = controller.state
        self.status = self.state / 'status.json'
        self.backup = self.state / 'postgres-before-update.dump'

    def postgres(self, *args, **kwargs):
        return self.controller.run_compose('exec', '-T', 'database', 'runuser', '-u', 'postgres',
                                           '--', *args, timeout=1800, **kwargs)

    def query(self, statement):
        return self.postgres('psql', '-XAtq', '-v', 'ON_ERROR_STOP=1', '-d', 'modulinkr',
                             '-c', statement).decode().strip()

    def database(self):
        files = expected_files()
        for image in (self.record['image'], self.record['replacement']):
            observed = self.controller.run([self.controller.docker, 'run', '--rm', '--pull', 'never',
                                            '--network', 'none', '--read-only', '--user', '65534',
                                            '--entrypoint', '/usr/bin/python3', image, '-IBc', IMAGE_FILES])
            require(json.loads(observed) == files, 'update_recovery_migrations_changed')
        count = migrations(files, self.query('SELECT filename,checksum FROM public.schema_migrations'))
        require(self.query(PRIVILEGES) == 't', 'update_recovery_permissions_changed')
        with private(self.backup).open('rb') as stream:
            checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
            stream.seek(0)
            self.postgres('pg_restore', '--exit-on-error', '--file=/dev/null', stdin=stream)
            stream.seek(0)
            before = self.postgres('pg_restore', '--schema-only', '--file=-', stdin=stream)
        schema = schema_digest(self.postgres('pg_dump', '--schema-only', '--dbname=modulinkr'))
        require(schema == schema_digest(before), 'update_recovery_schema_changed')
        return dict(migrations=count, schema=schema, backup=checksum)

    def layout(self):
        c, record = self.controller, self.record
        require(c.current_blueprint() == record['previous_blueprint']
                and trusted(c.version).read_text().strip() == record['previous_version'])
        if c.current_blueprint():
            directory = self.state / 'blueprints' / c.current_blueprint()
            checks = [hashlib.sha256(trusted(directory / name).read_bytes()).digest() for name in BLUEPRINT_FILES]
            require(digest(b''.join(checks)) == c.current_blueprint())
        for name, path in (('backup_runner', BACKUP_RUNNER), ('backup_capture', BACKUP_CAPTURE)):
            if name in record:
                require(record[name]['previous'] == runner_record(path, installed=True))
        for tag in (record['tag'], 'modulinkr/server:previous'):
            observed = c.run([c.docker, 'image', 'inspect', '--format', '{{.Id}}', tag]).decode().strip()
            require(observed == record['image'], 'update_recovery_image_changed')
        running = c.run_compose('ps', '--status', 'running', '--services').decode().split()
        require(BASE.issubset(running) and set(running).issubset(self.services)
                and len(set(running)) == len(running), 'update_recovery_services_changed')
        for service in running:
            containers = c.run_compose('ps', '--quiet', service).decode().split()
            require(len(containers) == 1 and c.descriptor(containers[0]) == (record['tag'], record['image']),
                    'update_recovery_image_changed')
        return set(running)

    def configuration(self):
        c = self.controller
        arguments = c.compose_arguments(self.record['previous_blueprint'])
        # Se incluyen las anulaciones y el entorno. Solo se conserva la huella conjunta.
        files = [(option, path, digest(trusted(Path(path)).read_bytes()))
                 for option, path in zip(arguments, arguments[1:]) if option in ('--file', '--env-file')]
        require(files and c.current_blueprint() == self.record['previous_blueprint'])
        model = json.loads(c.run_compose('config', '--format', 'json'))
        require(isinstance(model, dict) and model.get('name') == 'modulinkr-server'
                and isinstance(model.get('services'), dict), 'update_compose_layout_unsupported')
        for name in self.services:
            service = model['services'].get(name)
            require(isinstance(service, dict) and service.get('image') == self.record['tag'],
                    'update_recovery_image_changed')
        observed = c.run([c.docker, 'image', 'inspect', '--format', '{{.Id}}', self.record['tag']])
        require(observed.decode().strip() == self.record['image'], 'update_recovery_image_changed')
        return digest(canonical([files, model]))

    def verify(self):
        record = self.record
        self.controller.verify(record['tag'], record['image'], self.services)
        self.controller.verify_version(record['previous_version'])
        self.controller.check_server_runtime()

    def run(self, confirmation):
        journal = self.controller.journal
        status = read_record(self.status)
        if not os.path.lexists(journal):
            require(matched(DIGEST, confirmation) and status.get('phase') == 'rolled_back'
                    and status.get('recovery') == confirmation, 'update_recovery_not_pending')
            receipt = read_record(self.state / ('recovery-' + confirmation + '.json'))
            self.record = receipt['transaction']
            self.services = validate(self.record)
            require(digest(canonical(receipt)) == confirmation)
            self.verify()
            return dict(result='already_recovered', version=self.record['previous_version'])
        self.record = read_record(journal)
        self.services = validate(self.record)
        require(status.get('component') == 'server' and status.get('action') == 'install'
                and status.get('phase') in ('recovery_required', 'rolled_back')
                and matched(DIGEST, status.get('sha256')))
        running = self.layout()
        evidence = dict(transaction=self.record, package=status['sha256'], configuration=self.configuration(),
                        **self.database())
        token = digest(canonical(evidence))
        receipt = self.state / ('recovery-' + token + '.json')
        if os.path.lexists(receipt):
            require(read_record(receipt) == evidence)
        else:
            require(running == BASE and status['phase'] == 'recovery_required')
        result = dict(version=self.record['previous_version'], image=self.record['image'],
                      transaction=digest(canonical(self.record)), migrations=evidence['migrations'],
                      schema=evidence['schema'], backup=evidence['backup'], confirmation=token)
        if confirmation is None:
            return dict(result, result='compatible')
        require(confirmation == token, 'update_recovery_confirmation_changed')
        require(self.configuration() == evidence['configuration'], 'update_recovery_confirmation_changed')
        if not os.path.lexists(receipt):
            write_bytes(receipt, canonical(evidence))
        try:
            if running != set(self.services):
                self.controller.run_compose('up', '--no-deps', '--force-recreate', '--no-build', '--pull', 'never',
                                            '--wait', '--wait-timeout', '1200',
                                            *(name for name in self.services if name not in BASE), timeout=1230)
            self.verify()
            require(read_record(journal) == self.record and self.layout() == set(self.services))
            require(self.configuration() == evidence['configuration'], 'update_recovery_confirmation_changed')
            require(self.database() == {k: evidence[k] for k in ('migrations', 'schema', 'backup')})
            write_bytes(self.status, canonical(dict(status, phase='rolled_back', version=result['version'],
                                                     updated_at=time.time(), code=None, recovery=token)))
            journal.unlink()
            sync_runner_parent(journal)
        except BaseException:
            if os.path.lexists(journal):
                self.controller.stop_dependents(self.services)
            raise
        return dict(result, result='recovered')


def recover(confirmation):
    require(os.geteuid() == 0, 'update_recovery_privileges_required')
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME='/root', LANG='C')
    protected_directory(STATE)
    require(not STATE.stat().st_mode & 0o077)
    layout = installed_worker_layout('server')
    require(layout is not None, 'update_compose_layout_unsupported')
    controller = ComposeUpdate('server', compose_args('server', *layout)[2:], STATE)
    with safe_target(STATE / 'runtime.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with locked_server_backup():
            worker_status(SOCKET)
            return Recovery(controller).run(confirmation)


def main():
    parser = argparse.ArgumentParser(description='Comprueba la recuperación del Servidor sin sustituir sus datos.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--inspect', action='store_true', help='Comprueba la compatibilidad sin iniciar servicios.')
    mode.add_argument('--confirm', metavar='SHA256', help='Confirma la operación con la huella del diagnóstico.')
    args = parser.parse_args()
    try:
        if args.confirm is not None:
            require(matched(DIGEST, args.confirm), 'update_recovery_confirmation_invalid')
        print(json.dumps(recover(args.confirm), sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, UpdateError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, UpdateError) else 'update_recovery_failed'
        raise SystemExit(code) from None


if __name__ == '__main__':
    main()
