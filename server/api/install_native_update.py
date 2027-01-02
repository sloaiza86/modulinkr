"""Actualiza el runtime nativo a partir de un paquete local revisado."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


PSQL = '/usr/bin/psql'
POSTGRES_SOCKET = '/var/run/postgresql'
RUNUSER = '/usr/sbin/runuser'
API = 'modulinkr-api.service'
ALARMS = 'modulinkr-alarms.service'
ALARM_PACKAGE = 'systemd/' + ALARMS
API_PACKAGE = 'systemd/' + API
CONSUMER = 'modulinkr-consumer.service'
OPTIONAL_UNITS = (ALARMS, CONSUMER, 'modulinkr-external-mqtt.service', 'modulinkr-query-access.service',
                  'modulinkr-monitor.service', 'modulinkr-external-mcp.service', 'modulinkr-mcp-registration.service',
                  'modulinkr-server-tls-renewal.service')
RENEWAL = 'server-tls/renew_certificate.py'
RECOVERY = 'modulinkr-server-package-recovery.service'
BASELINE = '014_history_time_index.sql'
HISTORY_MIGRATION = '017_replacement_history_readers.sql'
REPLACEMENT_RECEIPT_MIGRATION = '018_replacement_catalog_receipts.sql'
AVAILABILITY_MIGRATION = '019_server_availability.sql'
HEALTH_MIGRATION = '020_node_health_identity.sql'
ACTIVATION_MIGRATION = '021_node_activation.sql'
MIGRATIONS = ('015_node_config_revisions.sql', '016_identity_node_replacements.sql', HISTORY_MIGRATION,
              REPLACEMENT_RECEIPT_MIGRATION, AVAILABILITY_MIGRATION, HEALTH_MIGRATION, ACTIVATION_MIGRATION)
TARGETS = frozenset({
    ALARM_PACKAGE, API_PACKAGE,
    'api/authentication.py', 'api/context.py', 'api/diagnostic_routes.py', 'consumer/service_diagnostics.py',
    f'db/migrations/{ACTIVATION_MIGRATION}',
    'consumer/health.py', f'db/migrations/{HEALTH_MIGRATION}', 'api/alarm_routes.py', 'api/alarm_store.py',
    'api/admin.py', 'api/alarm_sources.py', 'api/alarm_worker.py', 'api/alarm_message.py', 'api/resource_history.py',
    'api/app.py', 'api/certificate_inventory.py',
    'api/configure_proxy.py', 'api/external_database.py', 'api/external_mqtt.py', 'api/external_mqtt_routes.py',
    'api/external_mqtt_service.py', 'api/external_mqtt_store.py', 'api/external_mqtt_worker.py',
    'api/external_mcp.py', 'api/reading_queries.py', 'api/mcp_identity.py', 'api/mcp_service.py',
    'api/mcp_commands.py', 'api/mcp_directory.py', 'api/mcp_install.py', 'api/mcp_access.sql',
    'api/mcp_connect.py', 'api/mcp_registration.py', 'api/viewer_address.py',
    'api/server_address.py', 'api/server_address_config.py', 'api/server_address_worker.py',
    'api/certificate_operation_worker.py', 'keycloak/https.py', 'keycloak/mcp_registration.py', RENEWAL,
    'api/query_access.py', 'api/query_access.sql', 'api/operation_routes.py', 'api/mqtt_installation.py',
    'api/initial_admin.py', 'api/user_history.py', 'api/user_management.py', 'api/user_provider.py',
    'api/user_routes.py', 'api/user_store.py', 'api/update_routes.py', 'api/update_schedules.py',
    'consumer/modbus_command.py', 'consumer/durable_queue.py', 'consumer/monitor_service.py', 'consumer/server_health.py',
    'api/certificate_operation_routes.py', 'api/certificate_revocations.py', 'api/data_routes.py',
    'api/availability_history.py', f'db/migrations/{AVAILABILITY_MIGRATION}',
    'api/enrollment_routes.py', 'api/gateway_radio_sessions.py', 'api/gateway_recovery_ticket.py', 'api/gateway_replacement.py',
    'api/identities.py', 'api/identity_routes.py', 'api/mqtt_consumer_identity.py', 'api/mqtt_policy.py',
    'api/mqtt_routes.py', 'api/node_config_routes.py', 'api/node_config_store.py',
    'api/node_mqtt_probe.py', 'api/node_mqtt_probe_routes.py', 'api/node_replacement_authority.py',
    'api/node_replacement_routes.py', 'api/node_replacement_ticket.py', 'api/history_labels.py', 'api/history_gaps.py',
    'api/public_trust_transition.py', 'api/smtp_settings.py', 'api/viewer_certificates.py',
    'consumer/consumer_service.py', 'consumer/identity_ingest.py', 'server-backup/backup_restore.py',
    f'db/migrations/{HISTORY_MIGRATION}', f'db/migrations/{REPLACEMENT_RECEIPT_MIGRATION}',
})
SQL_ENV = {'PATH': '/usr/sbin:/usr/bin:/bin', 'PGCONNECT_TIMEOUT': '5'}


def protected_source(path, *, directory=False):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if not check(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError('native_update_source_untrusted')
    return info


def load_updater():
    source = Path(__file__).absolute().parents[2] / 'gateway/service'
    for directory in (*reversed(source.parents), source):
        protected_source(directory, directory=True)
    for name in ('update_catalog.py', 'update_install.py', 'update_space.py', 'update_handoff.py',
                 'installer_server.py', 'verify_viewer_build.py'):
        protected_source(source / name)
    sys.path.insert(0, str(source))
    return importlib.import_module('update_install')


def sql(updater, account, database, statement):
    result = updater.run(RUNUSER, '-u', account, '--', PSQL, '-XqtA', '-v', 'ON_ERROR_STOP=1',
                         '-h', POSTGRES_SOCKET, '-d', database, '-c', statement,
                         env=SQL_ENV, capture_output=True, timeout=25)
    return result.stdout.decode().strip()


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def apply_migration(updater, staging, *, transaction=None, digest=None):
    updater.safe_target(Path('/etc/modulinkr/api.env'))
    database = updater.database_name()
    if sql(updater, 'postgres', database, f"""
        SELECT EXISTS(SELECT 1 FROM public.schema_migrations WHERE filename='{BASELINE}')
            AND EXISTS(SELECT 1 FROM pg_roles WHERE rolname='modulinkr-api'
                       AND rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication)
                       AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid))
    """) != 't':
        raise ValueError('native_update_database_baseline_required')

    directory = staging / 'migration'
    directory.mkdir(mode=0o700)
    for migration in MIGRATIONS:
        candidate = staging / 'db/migrations' / migration
        applied = sql(updater, 'postgres', database,
                      f"SELECT checksum FROM public.schema_migrations WHERE filename='{migration}'")
        if applied and applied != file_digest(candidate):
            raise ValueError('native_update_migration_checksum_mismatch')
        shutil.copyfile(candidate, directory / migration)
        if migration == HEALTH_MIGRATION and not applied and transaction is not None:
            # El consumidor anterior depende del índice que se sustituye en esta migración.
            updater.backup_database(transaction, digest, database)
    runner = f'{RUNUSER} -u postgres -- {PSQL} -h {POSTGRES_SOCKET}'
    updater.run('/bin/bash', str(staging / 'db/apply_migrations.sh'), '--db', database,
                '--dir', str(directory), env={**SQL_ENV, 'MODULINKR_PSQL': runner}, timeout=180)
    table = 'modulinkr_configuration.node_config_revisions'
    permissions = sql(updater, 'modulinkr-api', database, f"""
        SELECT current_user='modulinkr-api'
            AND has_table_privilege(current_user, '{table}', 'SELECT')
            AND has_table_privilege(current_user, '{table}', 'INSERT')
            AND NOT has_table_privilege(current_user, '{table}', 'UPDATE,DELETE,TRUNCATE')
            AND has_table_privilege(current_user, 'public.server_availability_observations', 'SELECT')
            AND NOT has_table_privilege(current_user, 'public.server_availability_observations', 'INSERT,UPDATE,DELETE,TRUNCATE')
    """)
    if permissions != 't':
        raise ValueError('native_update_database_permissions_invalid')


def check_runtime(updater, *, require_active):
    if (require_active and updater.systemctl('is-active', API) != 'active') or any(
        updater.systemctl('show', API, '--property=' + name, '--value') != value
        for name, value in (('User', 'modulinkr-api'), ('WorkingDirectory', str(updater.ROOT)))
    ):
        raise ValueError('native_update_server_layout_unsupported')
    if (updater.systemctl('is-enabled', RECOVERY) != 'enabled'
            or not (updater.SYSTEMD_DIRECTORY / (API + '.d/package-recovery.conf')).is_file()):
        raise ValueError('native_update_restart_recovery_required')
    active = tuple(unit for unit in OPTIONAL_UNITS
                   if updater.systemctl('show', unit, '--property=ActiveState', '--value') == 'active')
    return (API, *active)


def package_path(target):
    # La unidad de certificados importa el módulo desde server-tls.
    return 'renew_certificate.py' if target == RENEWAL else target


def local_package(updater, package, digest, staging):
    protected_source(package.parent, directory=True)
    info = protected_source(package)
    artifact = staging / 'server.tar.gz'
    with updater.input_file(package, updater.MAX_UNPACKED) as source:
        opened = os.fstat(source.fileno())
        if (opened.st_dev, opened.st_ino, opened.st_size) != (info.st_dev, info.st_ino, info.st_size):
            raise ValueError('native_update_package_changed')
        updater.download_verified(iter(lambda: source.read(128 * 1024), b''),
                                  {'size': info.st_size, 'sha256': digest}, artifact)
    content = staging / 'contents'
    files = updater.extract('server', artifact, content)
    if not ({package_path(path) for path in TARGETS} | {'db/migrations/' + migration for migration in MIGRATIONS}) <= files:
        raise ValueError('native_update_package_incomplete')
    return content


def rollback_reference(updater, digest):
    return updater.STATE / f'previous-server-native-{digest}'


def split_targets(files):
    units = tuple(unit for unit in (API, ALARMS) if 'systemd/' + unit in files)
    return set(files) - {ALARM_PACKAGE, API_PACKAGE}, units


def install(updater, package, digest, transaction, units):
    retained = rollback_reference(updater, digest)
    version = updater.version('server')
    with TemporaryDirectory(prefix='.server-native-', dir=updater.STATE) as workspace:
        staging = local_package(updater, package, digest, Path(workspace))
        capture = updater.SERVER_BACKUP_CAPTURE
        targets = TARGETS | {capture} if updater.enrolled_backup_capture(staging / capture) else TARGETS
        changed = {}
        for relative, target in transaction.file_targets(*split_targets(targets)):
            incoming = staging / package_path(relative)
            incoming_digest = file_digest(incoming)
            if not target.is_file() or file_digest(target) != incoming_digest:
                changed[relative] = incoming_digest
        if changed and (retained.exists() or retained.is_symlink()):
            raise ValueError('native_update_receipt_exists')
        if not changed:
            apply_migration(updater, staging)
            print('event=native_update_runtime_current', flush=True)
            return

        transaction.directory.mkdir(mode=0o700)
        try:
            updater.write_bytes(transaction.directory / 'native-receipt.json',
                                updater.canonical({'version': version, 'files': changed, 'sha256': digest}))
            runtime_files, unit_files = split_targets(changed)
            transaction.backup(runtime_files, units, version, systemd_files=unit_files)
            updater.systemctl('stop', *units)
            apply_migration(updater, staging, transaction=transaction, digest=digest)
            for relative, target in transaction.file_targets(runtime_files, unit_files):
                updater.write_bytes(target, (staging / package_path(relative)).read_bytes(), 0o755 if relative == capture else 0o644)
            if unit_files:
                updater.systemctl('daemon-reload')
            started_at = time.time()
            updater.systemctl('start', *units)
            updater.healthy(units, started_at)
            transaction.directory.rename(retained)
        except BaseException:
            transaction.restore()
            if not transaction.journal.exists():
                shutil.rmtree(transaction.directory)
            raise
    print(f'event=native_update_runtime_ready sha256={digest} files={len(changed)}', flush=True)


def rollback(updater, digest, transaction):
    reference = rollback_reference(updater, digest)
    updater.protected_directory(reference)
    receipt = json.loads(updater.load_input(reference / 'native-receipt.json', 32_768))
    files = receipt['files']
    if (receipt.get('sha256') != digest or not files or not files.keys() <= TARGETS | {updater.SERVER_BACKUP_CAPTURE}
            or receipt['version'] != updater.version('server')):
        raise ValueError('native_update_rollback_expired')
    for relative, target in transaction.file_targets(*split_targets(files)):
        if not target.is_file() or file_digest(target) != files[relative]:
            raise ValueError('native_update_rollback_expired')
    reference.rename(transaction.directory)
    recover(updater, digest, transaction)


def recover(updater, digest, transaction):
    updater.protected_directory(transaction.directory)
    receipt = json.loads(updater.load_input(transaction.directory / 'native-receipt.json', 32_768))
    files = receipt['files']
    if receipt.get('sha256') != digest or not files or not files.keys() <= TARGETS | {updater.SERVER_BACKUP_CAPTURE}:
        raise ValueError('native_update_rollback_expired')
    if transaction.journal.exists():
        journal = json.loads(updater.load_input(transaction.journal, 32_768))
        if (journal['files'].keys() != files.keys() or not set(journal['units']) <= {API, *OPTIONAL_UNITS}
                or tuple(journal.get('systemd_files', ())) != split_targets(files)[1]):
            raise ValueError('native_update_rollback_expired')
        transaction.restore()
    shutil.rmtree(transaction.directory)
    if (updater.STATE / updater.DATABASE_REVIEW).exists():
        raise ValueError('native_update_database_review_required')
    print(f'event=native_update_runtime_restored sha256={digest}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument('--package', type=Path)
    choices.add_argument('--rollback', action='store_true')
    choices.add_argument('--recover', action='store_true')
    parser.add_argument('--sha256', required=True)
    arguments = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('native_update_root_required')
    updater = load_updater()
    if not updater.matched(updater.DIGEST, arguments.sha256):
        parser.error('native_update_sha256_invalid')

    updater.protected_directory(updater.STATE)
    updater.protected_directory(updater.ROOT)
    updater.safe_target(updater.STATE / 'lock')
    transaction = updater.Transaction('server', action='native-refresh', digest=arguments.sha256)
    transaction.status_path = updater.STATE / 'native-server-status.json'
    with (updater.STATE / 'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, 'ERROR: native_update_in_progress\n')
        try:
            with updater.locked_server_backup():
                if (updater.STATE / updater.DATABASE_REVIEW).exists():
                    raise ValueError('native_update_database_review_required')
                if arguments.recover:
                    recover(updater, arguments.sha256, transaction)
                    return
                if transaction.directory.exists() or transaction.directory.is_symlink():
                    raise ValueError('native_update_previous_operation_pending')
                units = check_runtime(updater, require_active=not arguments.rollback)
                if arguments.rollback:
                    rollback(updater, arguments.sha256, transaction)
                else:
                    install(updater, arguments.package.absolute(), arguments.sha256, transaction, units)
        except (KeyError, OSError, ValueError, subprocess.SubprocessError, updater.UpdateError) as error:
            if transaction.journal.exists():
                parser.exit(1, 'ERROR: native_update_recovery_required\n')
            message = str(error)
            code = message if message.startswith(('native_update_', 'update_')) and message.isidentifier() else 'native_update_failed'
            parser.exit(1, f'ERROR: {code}\n')


if __name__ == '__main__':
    main()
