import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
DEPLOYMENT = ROOT / 'deploy/gateway'
OVERLAY = 'compose.ai-origin.yml'
MODULES = [str(ROOT / name) for name in ('gateway/pi-web', 'gateway/pi-service', 'tools', 'tools/tests')]
with patch.object(sys, 'path', MODULES + sys.path):
    from viewer_fixture import FILES, write_viewer
    import assistant_api
    import assistant_identity
    from compose_update import ComposeUpdate
    import lirki_api
    from lirki_store import Conversations
    import release_packages
    import update_install


class ContainerAiTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_both_databases_share_private_storage_in_the_persistent_volume(self):
        entrypoint = (DEPLOYMENT / 'container-entrypoint.sh').read_text()
        web = entrypoint.split('web)', 1)[1].split('exec python -m container_viewer', 1)[0]
        variable = re.search(r'^\s*export MODULINKR_AI_SESSION_DB=(/[^\s]+)$', web, re.M)
        self.assertIsNotNone(variable)
        volume = Path('/var/lib/modulinkr-web')
        self.assertIn('gateway-web:' + str(volume), (DEPLOYMENT / 'compose.yml').read_text())
        path = self.root / Path(variable[1]).relative_to(volume)
        self.assertEqual(path, self.root / 'ai/sessions.sqlite3')
        with patch.dict(os.environ, MODULINKR_AI_SESSION_DB=str(path)), patch.object(assistant_api, '_store', None):
            self.assertEqual(assistant_api.sessions().path, path)
            chat = Conversations(lirki_api.chat_path())
            self.assertEqual(chat.path, path.with_name('lirki.sqlite3'))
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
            for file in (path, chat.path):
                self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)

    def test_origin_proof_is_a_separate_read_only_mount(self):
        base = (DEPLOYMENT / 'compose.yml').read_text()
        self.assertNotIn('MODULINKR_AI_DATA_ORIGIN', base)
        overlay = (DEPLOYMENT / OVERLAY).read_text()
        self.assertIn('source: ${MODULINKR_AI_DATA_ORIGIN:?', overlay)
        self.assertIn('target: ' + str(assistant_identity.ORIGIN_FILE), overlay)
        self.assertIn('read_only: true', overlay)
        self.assertIn('create_host_path: false', overlay)
        self.assertEqual(assistant_identity.ORIGIN_OWNER, 0)
        self.assertIn('install -d -o 0 -g 0 -m 0755 /etc/modulinkr-ai', (DEPLOYMENT / 'Dockerfile').read_text())

    def test_update_delivers_the_overlay_without_enabling_it(self):
        with patch.object(release_packages, 'viewer_assets', return_value=[]):
            paths = release_packages.release_paths('gateway')
        destinations = {target for _, target in paths}
        for name in ('assistant_identity', 'assistant_sessions', 'lirki_store', 'lirki_reports'):
            self.assertIn('pi-web/' + name + '.py', destinations)
        self.assertIn((DEPLOYMENT / OVERLAY, 'compose/' + OVERLAY), paths)
        self.assertFalse(update_install.permitted_file('server', 'compose/' + OVERLAY))
        write_viewer(self.root)
        paths.extend((self.root / name, 'pi-web/frontend/dist/' + name) for name in FILES)
        with patch.object(release_packages, 'release_paths', return_value=paths):
            release_packages.package(self.root, 'gateway')
        package = self.root / release_packages.COMPONENTS['gateway'][0]
        unpacked = self.root / 'runtime'
        update_install.extract('gateway', package, unpacked)
        self.assertEqual((unpacked / 'compose/container-entrypoint.sh').read_bytes(),
                         (DEPLOYMENT / 'container-entrypoint.sh').read_bytes())
        for active in (False, True):
            arguments = ['--file', str(DEPLOYMENT / 'compose.yml')]
            if active:
                arguments += ['--file', str(DEPLOYMENT / OVERLAY)]
            controller = ComposeUpdate('gateway', arguments, self.root)
            version = controller.store_blueprint(unpacked / 'compose')
            self.assertEqual((self.root / 'blueprints' / version / OVERLAY).read_bytes(),
                             (DEPLOYMENT / OVERLAY).read_bytes())
            effective = controller.compose_arguments(version)
            self.assertEqual(sum(Path(arg).name == OVERLAY for arg in effective), int(active))
            if active:
                self.assertIn(str(DEPLOYMENT / OVERLAY), effective)
