"""Comprueba la procedencia de los avisos que se distribuyen con el visor."""
import csv
import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def package_key(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def inventory(name):
    with (ROOT / f'licensing/{name}.tsv').open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def notices(name):
    return (ROOT / f'licensing/{name}-notices.txt').read_text(encoding='utf-8')


class DistributionInventoryTests(unittest.TestCase):
    def test_notice_ids_match_the_original_text(self):
        for name in ('firmware', 'frontend', 'keycloak', 'platform', 'python'):
            records = re.split(r'^=+\n(?=\[[A-Z]+-)', notices(name), flags=re.M)[1:]
            self.assertTrue(records, name)
            identifiers = set()
            for record in records:
                header, text = re.split(r'^-{20,}\n', record, maxsplit=1, flags=re.M)
                digest = hashlib.sha256(text.strip('\n').encode()).hexdigest()[:12]
                self.assertRegex(header.splitlines()[0], rf'^\[[A-Z]+-{digest}\]$')
                self.assertNotIn(digest, identifiers)
                identifiers.add(digest)

    def test_firmware_and_oled_font_sources_have_matching_notices(self):
        identifiers = set(re.findall(r'^\[(FW-[0-9a-f]+)\]$', notices('firmware'), re.M))
        for name, field in (('firmware', 'archive_sha256'), ('firmware-fonts', 'source_sha256')):
            rows = inventory(name)
            self.assertTrue(rows)
            for row in rows:
                self.assertRegex(row[field], r'^[0-9a-f]{64}$')
                self.assertTrue(row['notice_ids'])
                self.assertFalse(set(row['notice_ids'].split()) - identifiers)

    def test_keycloak_notices_cover_the_declared_runtime_and_embedded_archives(self):
        release = json.loads((ROOT / 'server/keycloak/release.json').read_text())
        text = notices('keycloak')
        self.assertIn(release['archive'], text)
        identifiers = set(re.findall(r'^\[(KC-[0-9a-f]+)\]$', text, re.M))
        rows = inventory('keycloak')
        archives = {r['path']: r['archive_sha256'] for r in rows if r['entry'] == 'archive'}
        self.assertTrue(archives)
        for row in rows:
            with self.subTest(coordinates=row['coordinates']):
                self.assertRegex(row['archive_sha256'], r'^[0-9a-f]{64}$')
                if row['notice_ids'] == 'see archive':
                    self.assertEqual(row['entry'], 'embedded')
                    self.assertEqual(row['archive_sha256'], archives[row['path']])
                    continue
                refs = row['notice_ids']
                if refs == 'metadata':
                    refs = row['reference_ids']
                    if refs == 'public domain declaration':
                        continue
                self.assertTrue(refs)
                self.assertFalse(set(refs.split()) - identifiers)

    def test_python_distributions_have_matching_notices(self):
        identifiers = set(re.findall(r'^\[(PY-[0-9a-f]+)\]$', notices('python'), re.M))
        for row in inventory('python'):
            with self.subTest(distribution=row['distribution']):
                self.assertRegex(row['sha256'], r'^[0-9a-f]{64}$')
                self.assertTrue(row['notice_ids'])
                if row['notice_ids'] == 'UNRESOLVED':
                    self.assertEqual(row['package'], 'bacpypes3')
                    continue
                self.assertFalse(set(row['notice_ids'].split()) - identifiers)

    def test_mcp_server_includes_the_declared_inputs_and_linux_dependencies(self):
        rows = [r for r in inventory('python') if 'server-mcp' in r['profiles'].split()]
        text = notices('python')
        packages = {package_key(r['package']): r for r in rows}
        self.assertEqual(len(rows), len(packages))
        for path in ('server/api/requirements.txt', 'server/requirements-mcp.txt'):
            for line in (ROOT / path).read_text().splitlines():
                if not line.strip() or line.startswith(('#', '-r ')):
                    continue
                name = package_key(re.match(r'[\w.-]+', line)[0])
                self.assertIn(name, packages)
                self.assertIn('server-mcp', packages[name]['direct_in'].split())
                if '==' in line:
                    self.assertEqual(packages[name]['version'], line.split('==')[1])
        self.assertEqual(packages['mcp']['version'], packages['mcp-types']['version'])
        for name in ('attrs', 'httpcore2', 'httpx2', 'jsonschema', 'jsonschema-specifications',
                     'opentelemetry-api', 'python-multipart', 'referencing', 'rpds-py',
                     'sse-starlette', 'truststore'):
            self.assertIn(name, packages)
        for row in rows:
            wheel = row['distribution']
            self.assertRegex(wheel, r'(none-any|manylinux[\w.]+x86_64)\.whl$')
            self.assertTrue(wheel in text, wheel)
