#!/usr/bin/env python3
"""Impide la firma si falla o se omite una prueba de recuperación de SQLite."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
ARDUINOJSON_VERSION = '7.4.3'
ARDUINOJSON_SHA256 = 'ab5fbb8268b846b5f4bc5a5fee11bb2c96f7b8b846f5bef6540afb6a9cc76a5b'
SUITES = {
    'gateway/pi-service': (
        'test_storage_recovery', 'test_rollback_recovery', 'test_sqlite_contention', 'test_return_route',
        'test_gateway_diagnostics',
        'test_backup_snapshot', 'test_remote_config_backup_transport', 'test_integration_verification',
    ),
    'gateway/pi-web': (
        'test_viewer_sqlite_recovery', 'test_supervision_contention', 'test_firmware_network',
        'test_operational_events', 'test_command_api', 'test_identity_api', 'test_delivery_routes',
        'test_locations_api.LocalLocationApiTests', 'test_node_activation', 'test_diagnostics_api',
    ),
    'server/api': ('test_sqlite_recovery_api',),
    'server/consumer': ('test_sqlite_recovery', 'test_durable_queue'),
}


def verify_record(annotation, revision):
    """Se exige la referencia al ensayo local de la revisión que se va a firmar."""
    record = re.search(
        r'; SQLite (\d+)/(\d+) sites, (\d+) fault checks, (\d+) s, 0 failures, '
        r'evidence ([a-f0-9]{64}) for ([a-f0-9]{40})\Z', annotation,
    )
    if not record or record[6] != revision:
        raise SystemExit('Missing SQLite audit for the selected revision')
    covered, total, checks, seconds = map(int, record.groups()[:4])
    if total < 1 or covered != total or checks != total * 2 or seconds < 1800:
        raise SystemExit('Incomplete SQLite recovery audit')
    print(f'SQLite local evidence SHA-256 {record[5]}', flush=True)
    return record[5]


# La etiqueta declara que se ha revisado el efecto del cambio sobre la carga.
# Si afecta a la frecuencia de consultas, al almacenamiento compartido o al
# propio ensayo, se exige la prueba completa aunque cambie solo el visor.
OUTSIDE_LOAD = re.compile(
    rb'(?:'
    rb'[\w./-]+\.md|docs/help/[\w./-]+\.(?:png|svg|webp|jpe?g)|'
    rb'gateway/pi-web/(?:'
    rb'frontend/(?:src|public|catalog|tests)/[\w./-]+\.(?:css|html|[jt]sx?|mjs|json|png|jpe?g|webp|avif|gif|ico|svg|woff2?)|'
    rb'frontend/index\.html|static/locales/[\w.-]+\.json|'
    rb'(?:smtp_api|ai_settings|assistant_(?:api|sessions|contract|catalog_v3)|modbus_ai_provider|'
    rb'lirki_(?:api|agent|store|cleanup)|chatgpt_(?:access|profiles|local))\.py)|'
    rb'server/api/smtp_settings\.py|'
    rb'(?:gateway/pi-(?:service|web)|server/(?:api|consumer)|tools)/tests/[\w./-]+\.(?:py|mjs)'
    rb')'
)


# Si cambia una entrada de la carga se repite el ensayo, incluso con revisión.
# El ensayo utiliza test_return_route.py para generar las tramas de radio.
LOAD_INPUTS = re.compile(
    rb'(?:'
    rb'gateway/pi-service/(?:gateway_service|radio_rx_parser|protocol|identity|buffer|'
    rb'mqtt_publisher|durable_queue|sqlite_contention|backup_snapshot|operational_events|gateway_diagnostics|'
    rb'firmware_incidents|maintenance|tests/test_return_route)|'
    rb'gateway/pi-web/(?:diagnosticsapi|netstatus|systemapi|event_observer|eventsapi|'
    rb'gateway_observations|maintenanceapi|backup_\w+|dbapi|modbus_queue)|'
    rb'server/api/(?:alarm_store|external_mqtt_store|database)'
    rb')\.py'
)

# La revisión abarca el cambio completo entre las dos revisiones de la etiqueta.
# Si cambia el ritmo de trabajo, el acceso a los datos compartidos o el ensayo,
# se exige una medición nueva aunque el cambio esté fuera de los módulos anteriores.
REVIEWABLE = re.compile(
    rb'(?:'
    rb'(?:gateway/pi-(?:service|web)|server/api)/\w+\.py|'
    rb'gateway/pi-service/install_(?:identity|supervision)\.sh|'
    rb'tools/check_sqlite_recovery\.py|\.github/workflows/bench-artifacts\.yml'
    rb')'
)


def workload_tree(revision, reviewed):
    """Se conservan los objetos y modos de los componentes de carga y las rutas sin clasificar."""
    tree = subprocess.check_output(['git', 'ls-tree', '-rz', '--full-tree', revision], cwd=ROOT)
    if not tree or not tree.endswith(b'\0'):
        raise SystemExit('Missing source tree for SQLite comparison')
    result = []
    for entry in tree[:-1].split(b'\0'):
        meta, name = entry.split(b'\t', 1)
        if meta.startswith(b'100644 blob ') and not LOAD_INPUTS.fullmatch(name):
            if OUTSIDE_LOAD.fullmatch(name) or (reviewed and REVIEWABLE.fullmatch(name)):
                continue
        if reviewed and meta.startswith(b'100755 blob ') and name == b'gateway/pi-web/install_gui_v2_bench.sh':
            continue
        result.append(entry)
    return result


def verify_bench_record(annotation, revision):
    """Se permite una referencia directa a un ensayo completo de la misma base funcional."""
    reused = re.search(
        r'; SQLite load unchanged( after shared code review)? from (v\d+\.\d+\.\d+-bench-v52) at ([a-f0-9]{40}), '
        r'evidence ([a-f0-9]{64}) for ([a-f0-9]{40})\Z', annotation,
    )
    if not reused:
        return verify_record(annotation, revision)
    reviewed, tag, base, expected, target = reused.groups()
    if target != revision or base == revision:
        raise SystemExit('Invalid SQLite load revision')
    ref = 'refs/tags/' + tag
    metadata = subprocess.check_output(
        ['git', 'for-each-ref', '--format=%(refname) %(objecttype) %(*objectname) %(contents:subject)', ref],
        cwd=ROOT, text=True,
    ).splitlines()
    prefix = f'{ref} tag {base} '
    if len(metadata) != 1 or not metadata[0].startswith(prefix):
        raise SystemExit('Missing annotated SQLite baseline')
    if verify_record(metadata[0][len(prefix):], base) != expected:
        raise SystemExit('SQLite baseline evidence mismatch')
    if subprocess.run(['git', 'merge-base', '--is-ancestor', base, revision], cwd=ROOT).returncode:
        raise SystemExit('SQLite baseline is not an ancestor')
    if workload_tree(base, reviewed) != workload_tree(revision, reviewed):
        raise SystemExit('SQLite load inputs changed or were not classified')
    print(f'Reused SQLite load test from {tag} at {base} for {revision}', flush=True)
    return expected


def prepare_arduinojson(directory):
    """Se usa la cabecera oficial del nodo antes de que PlatformIO instale sus bibliotecas."""
    version = ARDUINOJSON_VERSION
    url = f'https://github.com/bblanchon/ArduinoJson/releases/download/v{version}/ArduinoJson-v{version}.h'
    with urlopen(url, timeout=30) as response:
        header = response.read(1024 * 1024)
    if hashlib.sha256(header).hexdigest() != ARDUINOJSON_SHA256:
        raise SystemExit('ArduinoJson header checksum mismatch')
    (directory / 'ArduinoJson.h').write_bytes(header)


def check(service):
    source = ROOT / service
    sys.path[:0] = [str(path) for path in (
        source / 'tests', source, ROOT, ROOT / 'server', ROOT / 'gateway/pi-service', ROOT / 'gateway/pi-web',
    )]
    tests = unittest.TestSuite()
    for module in SUITES[service]:
        cases = unittest.defaultTestLoader.loadTestsFromName(module)
        if not cases.countTestCases():
            raise SystemExit(f'No recovery tests found in {module}')
        tests.addTests(cases)
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    if result.skipped or not result.wasSuccessful():
        raise SystemExit(f'SQLite recovery check failed for {service}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--tag')
    mode.add_argument('--bench-tag')
    mode.add_argument('--service', choices=SUITES)
    args = parser.parse_args()
    if args.service:
        check(args.service)
        return
    tag = args.bench_tag if args.bench_tag is not None else args.tag
    if tag is not None:
        annotation = subprocess.check_output(
            ['git', 'for-each-ref', '--format=%(contents:subject)', 'refs/tags/' + tag],
            cwd=ROOT, text=True,
        ).strip()
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        if args.bench_tag is not None:
            verify_bench_record(annotation, revision)
        else:
            verify_record(annotation, revision)
    with tempfile.TemporaryDirectory() as include:
        env = os.environ.copy()
        if tag is not None:
            prepare_arduinojson(Path(include))
            env['ARDUINOJSON_INCLUDE'] = include
        # Cada servicio carga sus propios módulos, igual que durante la ejecución normal.
        for service in SUITES:
            subprocess.run([sys.executable, '-B', __file__, '--service', service], cwd=ROOT, env=env, check=True)


if __name__ == '__main__':
    main()
