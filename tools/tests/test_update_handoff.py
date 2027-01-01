"""Prueba la selección y el arranque real del instalador sin acceder a servicios del equipo."""

import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'gateway/service'))
import update_catalog as catalog
import update_handoff as handoff


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = self.state / 'installer-server'
        self.archive = self.state / 'server.tar.gz'

    def candidate(self, change=b'# revision 2\n', *, wrong_hash=False):
        names = catalog.engine_names('server', 'compose')
        files = {name: (catalog.RUNTIME_DIRECTORY / name).read_bytes() for name in names}
        # La copia de prueba no puede escribir en el directorio de instalación del anfitrión.
        files['update_install.py'] += b'\nROOT = STATE = Path(__file__).parents[2]\ndef version(component): return "1.0.0"\n'
        files['installer_server.py'] += change
        header = json.loads(catalog.runtime_manifest('server', ROOT))
        for mode in ('native', 'compose'):
            header['engines'][mode] = catalog.runtime_digest(
                {name: files[name] for name in catalog.engine_names('server', mode)})
        if wrong_hash:
            files['installer_server.py'] += b'# incomplete\n'
        entries = {catalog.RUNTIME_MANIFEST: catalog.canonical(header)}
        entries.update({'installer/' + name: contents for name, contents in files.items()})
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name, contents in entries.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(contents)
                archive.addfile(entry, io.BytesIO(contents))
        self.package = dict(asset=self.archive.name, version='2.0.0', size=self.archive.stat().st_size,
                            sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())

    def select(self, mode='native'):
        return handoff.installer('server', mode, self.state, self.archive, self.package)

    def test_only_the_affected_installers_change(self):
        def engines():
            return {(component, mode): digest for component in ('server', 'gateway')
                    for mode, digest in json.loads(catalog.runtime_manifest(component, ROOT))['engines'].items()}

        before = engines()
        read = Path.read_bytes
        for module, affected in (
            ('installer_server.py', {('server', 'native'), ('server', 'compose')}),
            ('installer_gateway.py', {('gateway', 'native'), ('gateway', 'compose')}),
            ('compose_update.py', {('gateway', 'compose'), ('server', 'compose')}),
            ('update_space.py', set(before)),
        ):
            with self.subTest(module=module), patch.object(
                    Path, 'read_bytes', lambda p: read(p) + (b'\n' if p.name == module else b'')):
                self.assertEqual({key for key, value in engines().items() if before[key] != value}, affected)

    def test_worker_stops_at_invalid_product_and_reverts_selection(self):
        self.candidate()
        before = handoff.selection(self.registry)
        # El paquete contiene el instalador correcto y carece de los archivos del producto.
        with self.assertRaisesRegex(catalog.UpdateError, 'update_archive_incomplete'):
            with self.select() as selected:
                handoff.resume(selected, 'server', 'native', self.archive, self.package)
        self.assertEqual(handoff.selection(self.registry), before)

    def test_reuse_and_recovery_after_a_failed_probe(self):
        self.candidate()
        with self.select() as first:
            self.assertTrue(first.is_dir())
        with patch.object(handoff, 'prepare', side_effect=AssertionError('unexpected renewal')):
            with self.select() as same:
                self.assertEqual(first, same)
        self.candidate(change=b'raise ImportError("test")\n')
        with self.assertRaisesRegex(catalog.UpdateError, 'update_runtime_invalid'), self.select():
            self.fail('unexpected activation')
        self.assertEqual(handoff.selection(self.registry)['current'], first.name)
        self.candidate(change=b'# revision 3\n')
        with self.select() as second:
            self.assertNotEqual(first, second)
        self.assertEqual(handoff.selection(self.registry), dict(current=second.name, previous=first.name))
        self.assertTrue(first.is_dir())

    def test_unverified_or_cross_component_code_never_runs(self):
        self.candidate(wrong_hash=True)
        with patch.object(handoff, 'run', side_effect=AssertionError('unexpected startup')):
            with self.assertRaisesRegex(catalog.UpdateError, 'update_runtime_mismatch'), self.select():
                self.fail('unexpected activation')
            with self.assertRaisesRegex(catalog.UpdateError, 'update_runtime_invalid'), handoff.installer(
                    'gateway', 'compose', self.state, self.archive, dict(self.package, asset='gateway.tar.gz')):
                self.fail('unexpected activation')
        self.assertIsNone(handoff.selection(self.registry)['current'])

    def test_recovery_keeps_the_engine_that_created_the_journal(self):
        from compose_update import ComposeUpdate
        self.candidate()
        controller = ComposeUpdate('server', (), self.state)
        with self.assertRaises(InterruptedError):
            with self.select('compose') as selected:
                controller.journal.touch()
                raise InterruptedError
        self.assertEqual(handoff.selection(self.registry)['current'], selected.name)
        controller.journal.unlink()
        self.assertEqual(handoff.recover('server', 'compose', self.state, controller=controller), 'failed')
        (selected / 'installer_server.py').write_bytes(b'# damaged\n')
        with self.assertRaisesRegex(catalog.UpdateError, 'update_runtime_mismatch'):
            handoff.recover('server', 'compose', self.state, controller=controller)
