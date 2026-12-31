"""Contrasta el inventario de la interfaz con las versiones que se instalan."""
import csv
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class FrontendInventoryTests(unittest.TestCase):
    def test_images_audio_and_video_match_the_media_inventory(self):
        frontend = ROOT / 'gateway/pi-web/frontend'
        assets = frontend / 'src/assets'
        media = {p.relative_to(assets).as_posix() for p in assets.rglob('*')
                 if p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.wav', '.mp4'}}
        with (ROOT / 'licensing/frontend-media.tsv').open(encoding='utf-8') as stream:
            rows = list(csv.DictReader(stream, delimiter='\t'))
        self.assertCountEqual([row['asset'] for row in rows], media)
        for row in rows:
            with self.subTest(asset=row['asset']):
                self.assertTrue(row['origin'].strip() and row['usage'].strip())
                self.assertEqual(hashlib.sha256((assets / row['asset']).read_bytes()).hexdigest(), row['sha256'])
                if row['notice']:
                    self.assertTrue((frontend / row['notice']).is_file())

    def test_container_build_includes_the_public_notices(self):
        rules = (ROOT / '.dockerignore').read_text().splitlines()
        public = ROOT / 'gateway/pi-web/frontend/public'
        for path in public.rglob('*.txt'):
            name = path.relative_to(ROOT).as_posix()
            rule = next(p for p in reversed(rules) if fnmatchcase(name, p.removeprefix('!')))
            self.assertTrue(rule.startswith('!'), name)

    def test_web_download_contains_the_adapted_component_and_media_notices(self):
        frontend = ROOT / 'gateway/pi-web/frontend'
        public = frontend / 'public'
        sources = [public / 'assets/notification-notices.txt', public / 'assets/welcome-notices.txt',
                   public / 'easyui-LICENSE.txt', public / 'mapcn-LICENSE.txt',
                   frontend / 'src/assets/network/MDI-LICENSE.txt']
        for item in (frontend / 'src/components').rglob('*.txt'):
            if item.name.endswith(('NOTICE.txt', 'LICENSE.txt')):
                sources.append(item)
        notices = (ROOT / 'licensing/frontend-notices.txt').read_text(encoding='utf-8')
        self.assertNotIn('ldrs-LICENSE.txt', notices)
        self.assertFalse((public / 'ldrs-LICENSE.txt').exists())
        for path in sources:
            with self.subTest(path=path):
                text = path.read_text(encoding='utf-8').strip()
                identifier = hashlib.sha256(text.encode()).hexdigest()[:12]
                self.assertIn(f'[WEB-{identifier}]', notices)
                self.assertEqual(notices.count(text), 1)

    def test_locked_packages_have_an_attribution_and_the_corresponding_integrity(self):
        lock = ROOT / 'gateway/pi-web/frontend/package-lock.json'
        packages = json.loads(lock.read_text(encoding='utf-8'))['packages']
        with (ROOT / 'licensing/npm.tsv').open(encoding='utf-8') as stream:
            rows = list(csv.DictReader(stream, delimiter='\t'))
        self.assertCountEqual([row['lock_path'] for row in rows], [key for key in packages if key])
        notices = (ROOT / 'licensing/frontend-notices.txt').read_text(encoding='utf-8')
        identifiers = set(re.findall(r'^\[(WEB-[0-9a-f]+)\]$', notices, re.M))
        for row in rows:
            path = row['lock_path']
            entry = packages[path]
            with self.subTest(path=path):
                self.assertEqual(row['version'], entry['version'])
                self.assertEqual(row['package'], path.split('node_modules/')[-1])
                parent = path.rsplit('/node_modules/', 1)[0]
                source = packages[parent] if entry.get('inBundle') else entry
                self.assertEqual(row['integrity'], source['integrity'])
                self.assertTrue(row['notice_ids'].split())
                self.assertFalse(set(row['notice_ids'].split()) - identifiers)
                if row['evidence'] == 'archive':
                    self.assertIn(f"{row['package']}@{row['version']} | ", notices)
