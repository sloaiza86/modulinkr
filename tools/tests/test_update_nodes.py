"""Verifica los controles de distribución del Atom con datos sintéticos y una clave efímera."""

from fnmatch import fnmatchcase
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / path) for path in ('tools', 'gateway/service', 'gateway/web', 'gateway/web/tests', 'server')]
from firmware_release_fixture import PUBLIC_KEY, RELEASE_KEY, sign_image
from check_sqlite_recovery import ARDUINOJSON_VERSION, prepare_arduinojson, verify_bench_record, verify_record

COMMIT = 'a' * 40


class SQLiteSigningTests(unittest.TestCase):
    base = '1' * 40
    tag = 'v1.0.0-bench-v52'
    digest = '2' * 64
    record = (f'Bench; SQLite 5/5 sites, 10 fault checks, 1800 s, 0 failures, '
              f'evidence {digest} for {base}')
    reuse = (f'Bench; SQLite load unchanged from {tag} at {base}, '
             f'evidence {digest} for {COMMIT}')
    viewer = 'gateway/web/frontend/src/'

    def verify(self, path, *, metadata=None, note=None, ancestor=True, mode='100644'):

        before = b'100644 blob ' + self.base.encode() + b'\tserver/api/app.py\0'
        after = before + f'{mode} blob {COMMIT}\t{path}\0'.encode()
        ref = 'refs/tags/' + self.tag
        tag = f'{ref} tag {self.base} {self.record}' if metadata is None else metadata

        def read(args, **kwargs):
            if args[1] == 'for-each-ref':
                self.assertEqual(args[-1], ref)
                return tag + '\n'
            self.assertEqual(args[:4], ['git', 'ls-tree', '-rz', '--full-tree'])
            return {self.base: before, COMMIT: after}[args[-1]]

        with patch('check_sqlite_recovery.subprocess.check_output', side_effect=read), \
                patch('check_sqlite_recovery.subprocess.run') as run:
            run.return_value.returncode = 0 if ancestor else 1
            result = verify_bench_record(note or self.reuse, COMMIT)
            run.assert_called_once_with(['git', 'merge-base', '--is-ancestor', self.base, COMMIT], cwd=ROOT)
            return result

    def test_only_bench_accepts_unchanged_load(self):
        for path in ('interface/settings/serviceMail43.jsx', 'interface/settings/Assistant43.jsx',
                     'interface/provider.ts', 'index.css', 'interface/workspace.css', 'assets/logo.svg',
                     'assets/welcome/photo.jpg', 'locales/workspace/ca-valencia.json',
                     'review/users-copy.es.json', 'components/vibra/progress-copy.es.json',
                     'locales/operations.json', 'locales/password-strength.oc-aranes.json'):
            with self.subTest(path=path):
                self.assertEqual(self.verify(self.viewer + path), self.digest)
        for path in ('docs/help/manual/es.md', 'docs/help/screens/es/manual-lirki.png',
                     'gateway/web/smtp_api.py', 'server/api/smtp_settings.py',
                     'gateway/web/assistant_api.py', 'gateway/web/lirki_api.py',
                     'server/api/tests/test_user_history.py', 'tools/tests/test_update_distribution.py',
                     'tools/tests/test_update_workers.py', 'server/consumer/tests/test_durable_queue.py',
                     'gateway/service/tests/test_config.py'):
            with self.subTest(path=path):
                self.assertEqual(self.verify(path), self.digest)
        with self.assertRaises(SystemExit):
            verify_record(self.reuse, COMMIT)
        self.assertEqual(verify_bench_record(self.record, self.base), self.digest)

    def test_shared_inputs_require_an_explicit_review(self):
        reviewed = self.reuse.replace('unchanged from', 'unchanged after shared code review from')
        for path in ('gateway/web/web_service.py', 'gateway/web/supervision.py',
                     'gateway/web/assistant_identity.py', 'gateway/web/lirki_data.py',
                     'gateway/service/update_catalog.py', 'gateway/service/update_install.py',
                     'gateway/web/cloud_client.py', 'gateway/web/lirki_reports.py',
                     'gateway/web/update_gateway.py', 'server/api/user_management.py',
                     'server/api/user_routes.py', 'tools/check_sqlite_recovery.py',
                     '.github/workflows/bench-artifacts.yml'):
            with self.subTest(path=path):
                with self.assertRaises(SystemExit):
                    self.verify(path)
                self.assertEqual(self.verify(path, note=reviewed), self.digest)
        self.assertEqual(self.verify('gateway/web/install_gui_v2_bench.sh', mode='100755',
                                     note=reviewed), self.digest)
        with self.assertRaises(SystemExit):
            self.verify('gateway/service/buffer.py', note=reviewed)

    def test_reception_persistence_recovery_and_unknown_changes_require_a_new_run(self):
        reviewed = self.reuse.replace('unchanged from', 'unchanged after shared code review from')
        for path in ('gateway/service/gateway_service.py', 'gateway/service/radio_rx_parser.py',
                     'gateway/service/buffer.py', 'gateway/service/mqtt_publisher.py',
                     'gateway/service/sqlite_contention.py', 'gateway/service/backup_snapshot.py',
                     'gateway/service/gateway_diagnostics.py', 'gateway/service/operational_events.py',
                     'gateway/service/tests/test_return_route.py', 'server/api/alarm_store.py',
                     'gateway/web/event_observer.py', 'gateway/web/maintenanceapi.py',
                     'gateway/service/requirements.txt', 'gateway/web/backup_snapshot.py',
                     'server/consumer/durable_queue.py', 'gateway/web/diagnosticsapi.py',
                     'gateway/web/netstatus.py', 'gateway/web/backup_store.py',
                     'gateway/web/frontend/package-lock.json', self.viewer + 'locales/es.json.py',
                     'other/logo.png', self.viewer + 'assets/a.png\nx.js'):
            for note in (self.reuse, reviewed):
                with self.subTest(path=path, note=note), self.assertRaises(SystemExit):
                    self.verify(path, note=note)
        for mode in ('120000', '100755', '160000'):
            with self.subTest(mode=mode), self.assertRaises(SystemExit):
                self.verify(self.viewer + 'main.css', mode=mode)

    def test_reuse_is_bound_to_a_direct_complete_ancestor_and_target(self):
        prefix = f'refs/tags/{self.tag} tag {self.base} '
        for fields in ({'metadata': ''}, {'metadata': prefix + self.reuse},
                       {'metadata': prefix + self.record.replace('1800 s', '1799 s')},
                       {'metadata': prefix + self.record.replace('5/5 sites', '4/5 sites')},
                       {'metadata': prefix.replace(' tag ', ' commit ') + self.record},
                       {'metadata': prefix + self.record.replace(self.base, '3' * 40)},
                       {'note': self.reuse.replace(self.digest, '4' * 64)},
                       {'note': self.reuse.replace(COMMIT, '5' * 40)},
                       {'note': self.reuse.replace(self.base, COMMIT)},
                       {'ancestor': False}):
            with self.subTest(fields=fields), self.assertRaises(SystemExit):
                self.verify(self.viewer + 'index.css', **fields)

    def test_bench_still_runs_recovery_for_every_service(self):
        import check_sqlite_recovery as gate

        with patch.object(gate.sys, 'argv', ['check_sqlite_recovery.py', '--bench-tag', self.tag]), \
                patch.object(gate.subprocess, 'check_output', side_effect=[self.reuse, COMMIT]), \
                patch.object(gate, 'verify_bench_record', return_value=self.digest) as verify, \
                patch.object(gate, 'prepare_arduinojson') as prepare, \
                patch.object(gate.subprocess, 'run') as run:
            gate.main()
        verify.assert_called_once_with(self.reuse, COMMIT)
        prepare.assert_called_once()
        self.assertEqual([call.args[0][-2:] for call in run.call_args_list],
                         [['--service', service] for service in gate.SUITES])
        self.assertTrue(all(call.kwargs['check'] for call in run.call_args_list))


class NodeDistributionTests(unittest.TestCase):
    def setUp(self):
        import node_package
        self.module = node_package
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        public = self.directory / 'test.pub'
        public.write_bytes(PUBLIC_KEY)
        env = patch.dict(os.environ, MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY=str(public))
        env.start()
        self.addCleanup(env.stop)
        self.archive = self.directory / 'nodes.tar.gz'
        self.app = self.directory / 'nodo-app.bin'
        self.usb = self.directory / 'nodo.bin'
        self.version = re.search(r'^#define MODULINKR_FIRMWARE_VERSION "([^"]+)"',
                                 (ROOT / 'nodo/src/main.cpp').read_text())[1]
        self.identity = self.version + '+010203040506'
        self.sources = node_package.source_digest(ROOT)
        self.make_pair()

    def make_pair(self, version=None, sources=None, commit=COMMIT, trusted=True, valid_layout=True):
        content = bytearray(512)
        content[0] = 0xE9
        struct.pack_into('<I', content, 32, 0xABCD5432)
        content[176:208] = bytes(range(1, 33))
        content.extend(f'MLFW:{version or self.version}\0MLNODE:{sources or self.sources}:{commit}\0'.encode())
        if trusted:
            content.extend(RELEASE_KEY.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
        app = sign_image(bytes(content))
        self.app.write_bytes(app)
        prefix = bytearray(65536)
        if valid_layout:
            struct.pack_into('<HBBII', prefix, 0x8000, 0x50AA, 1, 2, 0x9000, 0x5000)
        self.usb.write_bytes(prefix + app)
        self.digest = hashlib.sha256(app).hexdigest()
        for path in (self.app, self.usb):
            path.with_suffix('.bin.version').write_text(self.identity)
        self.app.with_suffix('.bin.sha256').write_text(self.digest)

    def verify_archive(self, names=('nodo-app.bin', 'nodo.bin'), commit=COMMIT):
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name in names:
                data = (self.directory / name).read_bytes()
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        return self.module.verify_package(ROOT, self.archive, commit)

    def test_signing_requires_a_full_recovery_audit_on_the_tagged_revision(self):
        flow = (ROOT / '.github/workflows/release.yml').read_text()
        verify, jobs = flow.split('\n  build:\n')
        build, signing = jobs.split('\n  sign:\n')
        self.assertIn('needs: verify', build)
        self.assertIn('needs: [verify, build]', signing)
        self.assertIn("RELEASE_TAG: ${{ github.event_name == 'push' && github.ref_name || inputs.tag }}", verify)
        self.assertIn('python tools/check_sqlite_recovery.py --tag "$RELEASE_TAG"', verify)
        self.assertIn('git cat-file -t "refs/tags/$RELEASE_TAG"', verify)
        self.assertIn('git rev-parse "refs/tags/$RELEASE_TAG^{commit}"', verify)
        self.assertIn('test "v$(cat VERSION)" = "$RELEASE_TAG"', verify)
        self.assertNotIn('--bench', flow)
        self.assertNotIn('continue-on-error: true', flow)

    def test_pre_sign_header_matches_node_version_and_rejects_invalid_downloads(self):
        project = (ROOT / 'nodo/platformio.ini').read_text()
        self.assertIn(f'bblanchon/ArduinoJson @ {ARDUINOJSON_VERSION}', [line.strip() for line in project.splitlines()])
        with patch('check_sqlite_recovery.urlopen', return_value=io.BytesIO(b'invalid')):
            with self.assertRaisesRegex(SystemExit, 'checksum mismatch'):
                prepare_arduinojson(self.directory)
        self.assertFalse((self.directory / 'ArduinoJson.h').exists())

    def test_sqlite_record_requires_all_sites_and_the_selected_revision(self):
        annotation = ('Bench; SQLite 5/5 sites, 10 fault checks, 1800 s, 0 failures, '
                      f'evidence {"b" * 64} for {COMMIT}')
        verify_record(annotation, COMMIT)
        for old, new in (('5/5', '4/5'), ('5/5', '0/0'), ('10 fault', '9 fault'), ('1800', '1799'),
                         ('0 failures', '1 failure'), ('b' * 64, ''), (COMMIT, 'c' * 40), (annotation, 'Bench')):
            with self.subTest(field=old), self.assertRaises(SystemExit):
                verify_record(annotation.replace(old, new), COMMIT)

    def test_production_publication_accepts_new_stable_tags_and_manual_runs_on_main(self):
        folder = ROOT / '.github/workflows'
        workflow = (folder / 'release.yml').read_text()
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn("  push:\n    tags: ['v[0-9]+.[0-9]+.[0-9]+']", workflow)
        self.assertNotRegex(workflow, r'(?m)^  (pull_request|workflow_run|schedule):|^    branches:')
        self.assertIn("github.event_name == 'push' && github.ref_type == 'tag'", workflow)
        self.assertIn('github.event.created && !github.event.deleted && !github.event.forced', workflow)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'", workflow)
        self.assertIn('test "$(git rev-parse refs/remotes/origin/main)" = "$GITHUB_SHA"', workflow)
        checks, signing = workflow.split('\n  sign:\n')
        signing, publishing = signing.split('\n  publish:\n')
        self.assertIn('test "$APPROVED_TAG" = "$RELEASE_TAG"', checks)
        self.assertNotIn('secrets.', checks + publishing)
        self.assertIn('environment: release-signing', signing)
        self.assertIn('PACKAGE_METADATA: ${{ needs.verify.outputs.packages }}', signing)
        self.assertNotIn('inputs.installers', signing)
        self.assertIn("needs.verify.outputs.installers == 'true'", signing)
        seal = signing.split('\n  seal:\n', 1)[1]
        self.assertIn('archive --format=tar.gz "$GITHUB_SHA"', seal)
        self.assertIn('LICENSE LICENSING.md THIRD_PARTY_NOTICES.md licensing/', seal)
        self.assertLess(seal.index('> licenses.tar.gz'), seal.index('sha256sum -- * > SHA256SUMS'))
        self.assertIn('environment: release-publication', publishing)
        self.assertNotIn('contents: write', checks + signing)
        self.assertIn('contents: write', publishing)
        self.assertNotIn('gh release', checks + signing)
        self.assertIn('gh release create', publishing)
        self.assertNotIn('--clobber', publishing)
        self.assertLess(publishing.index('sha256sum --check'), publishing.index('gh release create'))
        for name in ('ci', 'build', 'installers', 'security', 'documentation', 'wiki-sync'):
            other = (folder / (name + '.yml')).read_text()
            self.assertNotIn('secrets.MODULINKR_', other)
            self.assertNotIn('gh release', other)

    def test_manual_changes_use_only_the_wiki_review_path(self):
        flow = (ROOT / '.github/workflows/wiki-sync.yml').read_text()
        read, write = flow.split('\n  propose:\n')
        self.assertIn('gollum:', read)
        self.assertIn('tools/wiki/manuals.py review', read)
        self.assertIn('--base "$base/manifest.json"', read)
        self.assertNotIn('contents: write', read)
        self.assertIn("needs.compare.outputs.status == 'pending-review'", write)
        self.assertIn("--include='docs/help/*'", write)
        self.assertIn('gh pr create', write)
        self.assertNotIn('gh pr merge', write)
        self.assertNotIn('--force', write)

    def test_bench_catalog_is_independent_and_release_still_checks_prior_catalog(self):
        import release_packages
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import NoEncryption, PrivateFormat

        key = Ed25519PrivateKey.generate()
        private = self.directory / 'catalog.pem'
        public = self.directory / 'catalog.pub'
        private.touch(mode=0o600)
        private.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        public.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
        tag = 'v0.64.0-bench-update'
        metadata = {'server': {'notes': [], 'requires': {}},
                    'gateway': {'notes': [], 'requires': {'server': '0.64.0'}}}
        for component in metadata:
            with tarfile.open(self.directory / f'{component}.tar.gz', 'w:gz') as archive:
                body = component.encode()
                entry = tarfile.TarInfo('update-runtime.json')
                entry.size = len(body)
                archive.addfile(entry, io.BytesIO(body))
        with patch.object(release_packages, 'previous_release', side_effect=ValueError('bad_previous')) as prior:
            release_packages.sign(self.directory, tag, COMMIT, metadata, public, private, bench=True)
            raw = (self.directory / release_packages.CATALOG_NAME).read_bytes()
            catalog = release_packages.verify_catalog(raw, public)
            self.assertEqual(set(catalog.data['packages']), set(metadata))
            for name, items in [('v0.64.0-release', metadata), (tag, {'server': metadata['server']})]:
                with self.assertRaisesRegex(ValueError, 'update_bench_catalog_invalid'):
                    release_packages.sign(self.directory, name, COMMIT, items, public, private, bench=True)
            prior.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'bad_previous'):
                release_packages.sign(self.directory, tag, COMMIT, metadata, public, private)
            prior.assert_called_once_with(public)

    def test_release_checks_radio_manifest_outside_public_assets(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        self.assertIn('--radio-record "$RUNNER_TEMP/update-build/radio-distribution.json"', workflow)
        self.assertNotIn('radio-distribution.json', workflow.split('\n  seal:\n')[-1])

    def test_signed_pair_matches_catalog_and_installation(self):
        expected = self.identity, self.digest
        self.assertEqual(self.verify_archive(), expected)
        self.assertEqual(self.module.verify_distribution(ROOT, self.directory), expected)

    def test_gateway_docker_checks_the_copied_pair_and_exports_only_the_public_key(self):
        docker = (ROOT / 'deploy/gateway/Dockerfile').read_text()
        self.assertIn('--mount=type=bind,target=/source', docker)
        self.assertIn('--mount=type=secret,id=node_release_public_key,required=true', docker)
        self.assertIn('MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY=/run/secrets/node_release_public_key', docker)
        self.assertIn('/source /opt/modulinkr/service /etc/modulinkr-firmware-release.pem', docker)
        self.assertLess(docker.index('COPY gateway/service/'), docker.index("<<'VERIFY_NODE'"))
        self.assertLess(docker.index("<<'VERIFY_NODE'"), docker.index('USER 10001:10001'))
        script = docker.split("<<'VERIFY_NODE'\n", 1)[1].split('\nVERIFY_NODE', 1)[0]
        public = Path(os.environ['MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY'])
        public.write_bytes(PUBLIC_KEY + b'not part of public key\n')
        target = self.directory / 'installed.pem'
        source = self.directory / 'context'
        for name in self.module.inputs(ROOT) + [Path('gateway/service/firmware_images.py'),
                                               Path('gateway/service/firmware_release.py'),
                                               Path('gateway/web/firmwaremeta.py')]:
            (source / name).parent.mkdir(exist_ok=True, parents=True)
            (source / name).write_bytes((ROOT / name).read_bytes())

        def verify():
            return subprocess.run([sys.executable, '-IB', '-', str(source), str(self.directory), str(target)],
                                  input=script, text=True, capture_output=True, timeout=15)

        result = verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), PUBLIC_KEY)
        target.unlink()
        self.make_pair(sources='0' * 64)
        self.assertIn('update_node_source_mismatch', verify().stderr)
        self.assertFalse(target.exists())
        self.make_pair()
        self.usb.write_bytes(self.usb.read_bytes()[:-1])
        self.assertIn('update_node_merged_application_mismatch', verify().stderr)
        self.assertFalse(target.exists())
        self.make_pair()
        public.unlink()
        self.assertNotEqual(verify().returncode, 0)
        self.assertFalse(target.exists())

    def test_usb_availability_and_download_require_the_verified_pair(self):
        import configapi
        import firmware_release
        import update_gateway

        with patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY) as key, \
                patch.object(configapi, 'NODE_FIRMWARE_IMAGE', self.usb), \
                patch.object(update_gateway, 'selected_firmware', return_value=self.usb):
            self.assertTrue(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().path, str(self.usb))
            key.return_value = b''
            self.assertFalse(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().status_code, 404)
            key.return_value = PUBLIC_KEY
            self.make_pair(version='0.0.81')
            for path in (self.usb, self.app):
                path.with_suffix('.bin.version').write_text('0.0.81+010203040506')
            self.assertFalse(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().status_code, 409)
            self.make_pair()
            self.app.write_bytes(self.app.read_bytes()[:-1])
            self.assertFalse(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().status_code, 404)

    def test_usb_accepts_verified_download_without_distribution_version_files(self):
        import configapi
        import firmware_release
        import update_gateway

        for path in (self.usb, self.app):
            path.with_suffix('.bin.version').unlink()
        with patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY), \
                patch.object(update_gateway, 'selected_firmware', return_value=self.usb):
            self.assertTrue(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().path, str(self.usb))
            self.app.with_suffix('.bin.sha256').write_text('0' * 64)
            self.assertFalse(configapi.firmware_info()['flash_ready'])
            self.assertEqual(configapi.nodo_bin().status_code, 404)

    def test_direct_install_checks_staged_pair_before_replacing_the_previous_files(self):
        import firmware_release
        installer = ROOT / 'gateway/service/installer/lib/install_runtime.py'
        spec = importlib.util.spec_from_file_location('install_runtime', installer)
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        service = self.directory / 'gateway/service'
        service.mkdir(parents=True)
        web = service.parent / 'web'
        web.mkdir()
        (web / 'firmwaremeta.py').write_bytes((ROOT / 'gateway/web/firmwaremeta.py').read_bytes())
        (service / 'gateway_service.py').write_text('revision = 1')
        target = self.directory / 'live/service'
        target.parent.mkdir()
        def copy_pair():
            for name in self.directory.glob('nodo*.bin*'):
                (service / name.name).write_bytes(name.read_bytes())
        copy_pair()
        with patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY):
            runtime.install(service, target, None)
            installed = {file.name:file.read_bytes() for file in target.iterdir()}
            self.assertEqual(installed['nodo-app.bin'], self.app.read_bytes())
            self.assertEqual(installed['nodo.bin'], self.usb.read_bytes())
            (service / 'gateway_service.py').write_text('revision = 2')
            self.make_pair(commit='b' * 40)
            copy_pair()
            replace = os.replace
            def interrupted(source, destination):
                if destination == target / 'nodo.bin':
                    raise OSError('injected')
                return replace(source, destination)
            with patch.object(runtime.os, 'replace', side_effect=interrupted), self.assertRaises(OSError):
                runtime.install(service, target, None)
            self.assertEqual(installed, {file.name:file.read_bytes() for file in target.iterdir()})
            for name in ('nodo-app.bin', 'nodo.bin', 'nodo-app.bin.version', 'nodo-app.bin.sha256'):
                copy_pair()
                (service / name).write_bytes(b'invalid')
                with self.subTest(name=name), self.assertRaises(ValueError):
                    runtime.install(service, target, None)
                self.assertEqual(installed, {file.name:file.read_bytes() for file in target.iterdir()})
            copy_pair()
            (service / 'nodo.bin.version').unlink()
            with self.assertRaises((ValueError, FileNotFoundError)):
                runtime.install(service, target, None)
            self.assertEqual(installed, {file.name:file.read_bytes() for file in target.iterdir()})
            copy_pair()
            checkout = self.directory / 'nodo/src'
            checkout.mkdir(parents=True)
            (checkout / 'main.cpp').write_text('#define MODULINKR_FIRMWARE_VERSION "0.0.1"')
            with patch.object(self.module, 'source_digest', return_value='0'*64), self.assertRaisesRegex(
                    ValueError, 'update_node_source_mismatch'):
                runtime.install(service, target, None)
            self.assertEqual(installed, {file.name:file.read_bytes() for file in target.iterdir()})

    def test_gateway_compares_catalog_commit_without_access_to_node_sources(self):
        import firmware_release
        import update_gateway

        self.verify_archive()
        package = dict(asset=self.archive.name, application_sha256=self.digest, version=self.identity, commit=COMMIT)
        with patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY), \
                patch.object(self.module, 'source_digest', side_effect=AssertionError):
            update_gateway.prepare_images(self.directory, package, 'nodes')
            self.assertEqual(self.app.with_suffix('.bin.sha256').read_text(), self.digest)
            for change in (dict(commit='f' * 40), dict(application_sha256='0' * 64),
                           dict(version=self.version + '+000000000000')):
                with self.subTest(change=change), self.assertRaises(update_gateway.UpdateError):
                    update_gateway.prepare_images(self.directory, dict(package, **change), 'nodes')

    def test_gateway_identifies_untrusted_node_firmware_before_installation(self):
        import firmware_release
        import update_gateway

        self.verify_archive()
        package = dict(asset=self.archive.name, application_sha256=self.digest, version=self.identity, commit=COMMIT)
        other = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        with patch.object(firmware_release, 'public_key_pem', return_value=other), self.assertRaisesRegex(
                update_gateway.UpdateError, '^update_node_image_untrusted$'):
            update_gateway.prepare_images(self.directory, package, 'nodes')

        for path in (self.app, self.usb):
            data = bytearray(path.read_bytes())
            data[-1] ^= 1
            path.write_bytes(data)
        with tarfile.open(self.archive, 'w:gz') as archive:
            for path in (self.app, self.usb):
                archive.add(path, arcname=path.name)
        with self.assertRaisesRegex(update_gateway.UpdateError, '^update_node_image_untrusted$'):
            update_gateway.prepare_images(self.directory, package, 'nodes')

    def test_public_key_export_includes_only_normalized_public_data(self):
        path = Path(os.environ['MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY'])
        path.write_bytes(PUBLIC_KEY + b'not part of public key\n')
        self.assertEqual(self.module.public_key_bytes(), PUBLIC_KEY)
        path.write_bytes(b'')
        with self.assertRaises(ValueError):
            self.module.public_key_bytes()

    def test_source_digest_changes_with_generated_policy_and_code_inputs(self):
        root = self.directory / 'source'
        for name in self.module.inputs(ROOT):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / name).read_bytes())
        self.assertEqual(self.module.source_digest(root), self.sources)
        for name in ('nodo/src/main.cpp', 'shared/firmware_network_wire.h', 'gateway/service/rak_policy.json',
                     'nodo/tools/firmware_release.py', 'nodo/platformio.ini'):
            with self.subTest(name=name):
                path = root / name
                original = path.read_bytes()
                path.write_bytes(original + b'\n')
                self.assertNotEqual(self.module.source_digest(root), self.sources)
                path.write_bytes(original)
        (root / 'nodo/src/new.cpp').write_text('')
        self.assertNotEqual(self.module.source_digest(root), self.sources)

    def test_pair_requires_exact_usb_application_and_preserves_nvs(self):
        original = self.usb.read_bytes()
        for invalid in (original + b'extra', original[:-1], original[:65536] + self.app.read_bytes()[:-1] + bytes([original[-1] ^ 1])):
            with self.subTest(length=len(invalid)), self.assertRaises(ValueError):
                self.usb.write_bytes(invalid)
                self.verify_archive()
        self.make_pair(valid_layout=False)
        with self.assertRaises(ValueError):
            self.verify_archive()

    def test_publication_requires_current_revision_version_sources_and_key(self):
        for change in (dict(version='9.9.9'), dict(sources='0' * 64), dict(commit='b' * 40),
                       dict(commit='local'), dict(trusted=False)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.make_pair(**change)
                self.verify_archive()

    def test_invalid_signature_even_when_both_copies_agree(self):
        signed = self.app.read_bytes()
        invalid = signed[:-1] + bytes([signed[-1] ^ 1])
        self.app.write_bytes(invalid)
        self.usb.write_bytes(self.usb.read_bytes()[:65536] + invalid)
        with self.assertRaises(ValueError):
            self.verify_archive()

    def test_incomplete_reordered_or_duplicate_members_are_rejected(self):
        for names in (('nodo-app.bin',), ('nodo.bin', 'nodo-app.bin'),
                      ('nodo-app.bin', 'nodo.bin', 'nodo-app.bin')):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.verify_archive(names)

    def test_local_distribution_checks_both_version_files_and_application_digest(self):
        self.make_pair(commit='local')
        self.assertEqual(self.module.verify_distribution(ROOT, self.directory), (self.identity, self.digest))
        for name in ('nodo.bin.version', 'nodo-app.bin.version', 'nodo-app.bin.sha256'):
            path = self.directory / name
            original = path.read_text()
            path.write_text('mismatch')
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.module.verify_distribution(ROOT, self.directory)
            path.write_text(original)

    def test_candidate_header_does_not_need_a_signing_or_public_key(self):
        script = ROOT / 'nodo/tools/firmware_release.py'
        spec = importlib.util.spec_from_file_location('node_build', script)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        project = self.directory / 'nodo'
        with patch.dict(os.environ, {}, clear=True), patch.object(build, 'DEFAULT_PUBLIC_KEY', project / 'missing'):
            with patch.object(self.module, 'source_digest', return_value=self.sources):
                header = (build.generate(project) / 'firmware_release_key.h').read_text()
        self.assertIn('configured = false', header)
        self.assertIn(f'MLNODE:{self.sources}:local', header)


class NodeInstallerTests(unittest.TestCase):
    def test_gateway_context_includes_all_node_inputs_and_only_requires_key_at_build_time(self):
        import node_package
        patterns = (ROOT / '.dockerignore').read_text().splitlines()
        for path in node_package.inputs(ROOT):
            rule = next(p for p in reversed(patterns) if fnmatchcase(path.as_posix(), p.removeprefix('!')))
            self.assertTrue(rule.startswith('!'), path)
        compose = (ROOT / 'deploy/gateway/compose.yml').read_text()
        self.assertIn('      secrets:\n        - node_release_public_key', compose)
        self.assertIn('node_release_public_key:\n    file: ${MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY:-/etc/modulinkr-firmware-release.pem}', compose)
        workflow = (ROOT / '.github/workflows/installers.yml').read_text()
        self.assertNotIn('MODULINKR_NODE_SIGNING_PEM', workflow)
        self.assertIn('MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY=', workflow)
        self.assertLess(workflow.index('tools/radio_package.py verify'), workflow.index('docker compose'))
        self.assertLess(workflow.index('verify_distribution('), workflow.index('docker compose'))

    def test_service_log_installer_leaves_node_images_untouched(self):
        script = (ROOT / 'gateway/service/install_event_log.sh').read_text()
        self.assertNotRegex(script, r'nodo(-app)?\.bin')

    def test_identity_installer_validates_pair_before_stopping_services(self):
        script = (ROOT / 'gateway/service/install_identity.sh').read_text()
        self.assertIn('service/nodo-app.bin.version', script)
        for module in ('web/event_observer.py', 'web/gateway_observations.py',
                       'service/sqlite_contention.py', 'service/durable_queue.py'):
            self.assertIn(module, script)
        self.assertLess(script.index('verify_node_pair('), script.index('systemctl stop'))

    def test_direct_installer_prepares_verification_dependencies_first(self):
        script = (ROOT / 'gateway/service/installer/install.sh').read_text()
        self.assertLess(script.index('gw_install_packages'), script.index('runtime_prepare'))

    def test_release_build_and_catalog_use_the_same_public_key_and_revision(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        build = (ROOT / '.github/workflows/build.yml').read_text()
        for content in (workflow, build):
            self.assertIn('vars.MODULINKR_NODE_PUBLIC_PEM', content)
            self.assertIn('export MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY=', content)
        self.assertIn('MODULINKR_NODE_SOURCE_REVISION: ${{ github.sha }}', build)
        self.assertIn('cmp "$MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY" -', workflow)
        self.assertIn('test "$(cat "$source/source-commit.txt")" = "$GITHUB_SHA"', workflow)
        self.assertIn('verify_package(', (ROOT / 'tools/sign_node_update.sh').read_text())
