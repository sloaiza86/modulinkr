"""Evaluación y entrega de alarmas desacopladas de la API y del consumidor."""
import logging
import os
from pathlib import Path
from threading import Event, Thread
import time

from psycopg2.extras import execute_values
from consumer import service_diagnostics

from .alarm_mail import dispatch_alarm_mail
from .alarm_routes import AlarmRecipients
from .alarm_sources import AlarmSources
from .alarm_store import AlarmObservation, AlarmStore
from .configuration import Settings
from .database import Database
from .identities import IdentityRegistry
from .smtp_settings import SmtpStore
from .user_management import UserManagement
from .user_provider import KeycloakManagement, ManagementSettings
from .user_store import UserStore

LOG = logging.getLogger('modulinkr.alarms')
TRACE = service_diagnostics.TRACES['alarms']


def evaluate_alarms(store, sources, now):
    failed = False
    for deployment, rule, active in store.enabled_rules():
        try:
            observation = sources.observe(deployment, rule, now, active)
        except Exception as error:
            LOG.warning('event=alarm.observation_failed deployment=%s rule=%s type=%s retry=true',
                        deployment, rule['id'], type(error).__name__)
            observation = AlarmObservation(None, 'alarm_source_unavailable')
        try:
            store.record(deployment, rule['id'], rule['revision'], observation, now)
        except Exception as error:
            failed = True
            LOG.error('event=alarm.record_failed deployment=%s rule=%s type=%s retry=true',
                      deployment, rule['id'], type(error).__name__)
    if failed:
        raise RuntimeError('alarm_evaluation_incomplete')


def publish_episodes(store, database):
    """Proyecta los valores y fechas sin copiar destinatarios, reglas ni contenido del correo."""
    with store.connection() as source:
        if source is None:
            return
        deployments = source.execute('SELECT DISTINCT deployment_id FROM rules').fetchall()
    for (deployment,) in deployments:
        with database.connection(deployment) as connection:
            connection.set_session(readonly=False)
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 FROM modulinkr_queries.clients WHERE deployment=%s LIMIT 1', (deployment,))
                if not cursor.fetchone():
                    continue
                cursor.execute("""SELECT COALESCE(min(opened_at) FILTER (WHERE closed_at IS NULL),
                                   max(opened_at),0) FROM modulinkr_queries.episodes WHERE deployment=%s""",
                               (deployment,))
                since = cursor.fetchone()[0]
                with store.connection() as source:
                    if source is None:
                        continue
                    # La proyección temporal permite cerrar la lectura antes de esperar a PostgreSQL.
                    source.execute('''CREATE TEMP TABLE projection AS
                        SELECT r.deployment_id,e.id,e.rule_id,e.opened_at,e.closed_at,e.observed_at,e.value
                        FROM episodes e JOIN rules r ON e.rule_id=r.id
                        WHERE r.deployment_id=? AND (e.opened_at>=? OR e.closed_at IS NULL)''', (deployment, since))
                    source.commit()
                    rows = source.execute('SELECT * FROM temp.projection')
                    execute_values(cursor, """INSERT INTO modulinkr_queries.episodes AS existing
                        (deployment,episode_id,rule_id,opened_at,closed_at,observed_at,value) VALUES %s
                        ON CONFLICT (deployment,episode_id) DO UPDATE SET
                        closed_at=excluded.closed_at,observed_at=excluded.observed_at,value=excluded.value
                        WHERE (existing.closed_at,existing.observed_at,existing.value) IS DISTINCT FROM
                              (excluded.closed_at,excluded.observed_at,excluded.value)""", (tuple(row) for row in rows))


def periodic(interval, activity, task, stop):
    while not stop.is_set():
        started = time.monotonic()
        try:
            activity(int(time.time()))
            if service_diagnostics.expiry('alarms'):
                TRACE.debug('event=diagnostic.alarm_cycle task=%s duration_ms=%d',
                            task, (time.monotonic() - started) * 1000)
            marker = os.environ.get('MODULINKR_ALARM_HEARTBEAT')
            if marker:
                Path(marker + '-' + task).touch()
        except Exception as error:
            LOG.error('event=alarm.%s_failed type=%s', task, type(error).__name__)
        stop.wait(max(0, interval - (time.monotonic() - started)))


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    settings = Settings.from_environment()
    data = Path(settings.registry_path).parent
    database = Database(settings)
    registry = IdentityRegistry(settings.registry_path)
    store = AlarmStore(data / 'alarms.sqlite')
    smtp = SmtpStore(data / 'smtp.sqlite')
    management = None
    if Path(settings.user_management_config).is_file():
        configuration = ManagementSettings.load(settings.user_management_config)
        management = UserManagement(KeycloakManagement(configuration), UserStore(configuration.store_path))
    recipients = AlarmRecipients(management)
    sources = AlarmSources(database, registry, settings)
    stop = Event()

    def deliver(now):
        dispatch_alarm_mail(store, smtp, recipients.resolve, now, target_provider=sources.notification_target)

    delivery = Thread(target=periodic,
                      args=(15, deliver, 'delivery', stop),
                      daemon=True)
    publication = Thread(target=periodic, args=(15, lambda _: publish_episodes(store, database), 'projection', stop),
                         daemon=True)
    publication.start()
    delivery.start()
    try:
        periodic(15, lambda now: evaluate_alarms(store, sources, now), 'evaluation', stop)
    finally:
        stop.set()
        delivery.join()
        publication.join()
        database.close()
        if management is not None:
            management.provider.close()


if __name__ == '__main__':
    main()
