from base64 import b64encode
import ftplib
import hashlib
from io import BytesIO
from pathlib import Path
import ssl
import stat
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_destinations as backups


FILENAME = 'modulinkr-gateway-' + 'a' * 32 + '.tar.gz'
OTHER = 'modulinkr-server-' + 'b' * 32 + '.mlbackup'
HOST_KEY = b'fake host key'
FINGERPRINT = 'SHA256:' + b64encode(hashlib.sha256(HOST_KEY).digest()).decode('ascii').rstrip('=')


def destination(kind='ftps', **updates):
    value = dict(kind=kind, host='Storage.Example', path='/backup', username='backup-user',
                 credential='fictional password')
    if kind == 'sftp':
        value['host_fingerprint'] = FINGERPRINT
    if kind == 'smb':
        value['path'] = '/share/backup'
    return {**value, **updates}


class ExampleFTPS:
    def __init__(self):
        self.files = {OTHER: b'other backup'}
        self.file_types = {}
        self.events = []
        self.sizes = []

    def connect(self, host, port):
        self.events.append(('connect', host, port))

    def auth(self):
        self.events.append(('auth',))

    def login(self, username, password):
        self.events.append(('login', username, password))

    def prot_p(self):
        self.events.append(('prot_p',))

    def cwd(self, path):
        self.events.append(('cwd', path))

    def close(self):
        self.events.append(('close',))

    def voidcmd(self, command):
        if command != 'TYPE I':
            raise AssertionError(command)

    def size(self, name):
        if name not in self.files:
            raise ftplib.error_perm('550 File not found')
        return len(self.files[name])

    def storbinary(self, command, source, *, blocksize):
        _, name = command.split(' ', 1)
        self.events.append(('write', name))
        self.files[name] = source.read()

    def retrbinary(self, command, receive, *, blocksize):
        _, name = command.split(' ', 1)
        self.events.append(('read', name))
        if name not in self.files:
            raise ftplib.error_perm('550 File not found')
        content = self.files[name]
        for offset in range(0, len(content), blocksize):
            block = content[offset:offset + blocksize]
            self.sizes.append(len(block))
            receive(block)

    def retrlines(self, command, receive):
        self.events.append(('list', command))
        for name in self.files:
            receive(self._mlsd_line(name) if command == 'MLSD' else name)

    def _mlsd_line(self, name):
        kind = self.file_types.get(name, 'file')
        return f'type={kind};size={len(self.files[name])};modify=20261203091011; {name}'

    def sendcmd(self, command):
        action, name = command.split(' ', 1)
        if action != 'MLST':
            raise AssertionError(command)
        self.events.append(('info', name))
        if name not in self.files:
            raise ftplib.error_perm('550 File not found')
        return f'250-Listing\n {self._mlsd_line(name)}\n250 End'

    def rename(self, old, new):
        self.events.append(('rename', old, new))
        self.files[new] = self.files.pop(old)

    def delete(self, name):
        self.events.append(('delete', name))
        if name not in self.files:
            raise ftplib.error_perm('550 Cannot delete')
        del self.files[name]


class BackupDestinationsTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.source = Path(root.name) / FILENAME
        self.source.write_bytes(b'backup archive')

    def test_validate_normalizes_default_ports_absolute_paths_and_hosts(self):
        self.assertEqual(backups.validate_destination(destination())['host'], 'storage.example')
        self.assertEqual(backups.validate_destination(destination('sftp', path='/'))['port'], 22)
        self.assertEqual(backups.validate_destination(destination('ftps', host='[2001:db8::23]'))['host'], '2001:db8::23')
        self.assertEqual(backups.validate_destination(destination('smb', path='/share/My Backups/'))['path'],
                         '/share/My Backups')
        self.assertEqual(backups.validate_destination(destination('smb'))['port'], 445)

    def test_rejects_unsafe_input_before_starting_any_remote_connection(self):
        invalid = [destination('ftp'), destination(port=True), destination(port=65536),
                   destination(host='storage.example/path'), destination(host='10.1.1.5:22'),
                   destination(path='backup'), destination(path='/backup/../private'),
                   destination(path='/backup//reports'), destination(path='/backup\nDELE other'),
                   destination(username='user\r\n'), destination(credential='secret\x00part'),
                   destination('sftp', host_fingerprint='SHA256:short'), destination('smb', path='/'),
                   destination('smb', path='/share/../other'), destination('smb', path='/share/report:stream'),
                   destination('smb', path='/share/other.'), destination('smb', path='/share/AUX.txt')]
        with patch.object(backups, '_FTPSClient') as client:
            for record in invalid:
                with self.subTest(record={key: value for key, value in record.items() if key != 'credential'}):
                    with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.INVALID + '$'):
                        backups.test_destination(record)
            for name in ('../' + FILENAME, FILENAME + '.part', '/archive/' + FILENAME, 'notes.txt', '.probe.part'):
                with self.subTest(name=name):
                    with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.INVALID + '$'):
                        backups.remove_backup(destination(), name, source=self.source)
            client.assert_not_called()

    def test_ftps_checks_tls_before_credentials_and_protects_the_data_connection(self):
        remote = ExampleFTPS()
        with patch.object(backups, '_FTPSClient', return_value=remote) as client:
            backups.test_destination(destination())
        context = client.call_args.kwargs['context']
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual([event[0] for event in remote.events[:5]], ['connect', 'auth', 'login', 'prot_p', 'cwd'])
        created = remote.events[5][1]
        self.assertRegex(created, r'^\.modulinkr-check-[0-9a-f]{32}\.part$')
        self.assertEqual(remote.events[6], ('read', created))
        renamed = remote.events[8][2]
        self.assertEqual(remote.events[9], ('delete', renamed))
        self.assertEqual(remote.files, {OTHER: b'other backup'})

    def test_ftps_does_not_send_credentials_when_the_certificate_fails(self):
        remote = Mock(spec=ExampleFTPS)
        remote.auth.side_effect = ssl.SSLCertVerificationError('certificate rejected')
        with patch.object(backups, '_FTPSClient', return_value=remote):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRUST + '$'):
                backups.test_destination(destination())
        remote.login.assert_not_called()
        remote.close.assert_called_once()

    def test_ftps_reuses_the_verified_control_session_for_passive_data(self):
        context = Mock()
        client = backups._FTPSClient(context=context)
        client.host = 'storage.example'
        client.sock = Mock()
        with patch.object(ftplib.FTP, 'ntransfercmd', return_value=(Mock(), 5)) as open_data:
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRUST + '$'):
                client.ntransfercmd('NLST')
            open_data.assert_not_called()
            client._prot_p = True
            data, size = client.ntransfercmd('NLST')
        self.assertEqual((data, size), (context.wrap_socket.return_value, 5))
        context.wrap_socket.assert_called_once_with(open_data.return_value[0], server_hostname=client.host,
                                                  session=client.sock.session)

    def test_publish_uses_same_directory_temporary_name_and_accepts_identical_retry(self):
        remote = ExampleFTPS()
        data = b'a' * (backups.BLOCK_SIZE * 2 + 11)
        self.source.write_bytes(data)
        with patch.object(backups, '_FTPSClient', return_value=remote):
            backups.upload_backup(destination(), self.source, FILENAME)
            backups.upload_backup(destination(), self.source, FILENAME)
        writes = [event for event in remote.events if event[0] == 'write']
        self.assertEqual(len(writes), 1)
        self.assertRegex(writes[0][1], r'^\.modulinkr-upload-[0-9a-f]{32}\.part$')
        self.assertIn(('rename', writes[0][1], FILENAME), remote.events)
        self.assertEqual(remote.files, {OTHER: b'other backup', FILENAME: data})
        self.assertEqual(remote.sizes, [backups.BLOCK_SIZE, backups.BLOCK_SIZE, 11] * 2)

    def test_ftps_checks_an_empty_folder_when_nlst_returns_550(self):
        remote = ExampleFTPS()
        remote.files.clear()
        remote.mlsd = Mock(side_effect=lambda: ((name, {}) for name in remote.files))
        with patch.object(backups, '_FTPSClient', return_value=remote), \
                patch.object(remote, 'retrlines', side_effect=ftplib.error_perm('550 No files found')):
            backups.upload_backup(destination(), self.source, FILENAME)
        self.assertEqual(remote.files, {FILENAME: self.source.read_bytes()})
        remote.mlsd.assert_called()

        remote.files.clear()
        remote.mlsd.side_effect = ftplib.error_perm('550 Access denied')
        with patch.object(backups, '_FTPSClient', return_value=remote), \
                patch.object(remote, 'retrlines', side_effect=ftplib.error_perm('550 Access denied')):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRANSFER + '$'):
                backups.upload_backup(destination(), self.source, FILENAME)
        self.assertEqual(remote.files, {})

    def test_rejects_a_truncated_or_altered_temporary_backup_before_rename(self):
        for damaged in (b'back', b'Backup archive'):
            remote = ExampleFTPS()
            write = remote.storbinary

            def damage_after_write(command, source, *, blocksize):
                write(command, source, blocksize=blocksize)
                remote.files[command.split(' ', 1)[1]] = damaged

            remote.storbinary = damage_after_write
            with self.subTest(damaged=damaged):
                with patch.object(backups, '_FTPSClient', return_value=remote):
                    with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRANSFER + '$'):
                        backups.upload_backup(destination(), self.source, FILENAME)
                self.assertFalse(any(event[0] == 'rename' for event in remote.events))
                self.assertEqual(remote.files, {OTHER: b'other backup'})

    def test_existing_different_data_is_never_replaced_on_retry(self):
        remote = ExampleFTPS()
        for other in (b'different data', b'short', b'longer than the archive'):
            remote.files[FILENAME] = other
            with self.subTest(other=other), patch.object(backups, '_FTPSClient', return_value=remote):
                with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.EXISTS + '$'):
                    backups.upload_backup(destination(), self.source, FILENAME)
            self.assertEqual(remote.files[FILENAME], other)
        self.assertFalse(any(event[0] in ('write', 'delete') for event in remote.events))

    def test_failed_rename_cleans_only_the_new_temporary_file_and_removal_is_idempotent(self):
        remote = ExampleFTPS()
        remote.rename = Mock(side_effect=ftplib.error_perm('550 Permission denied: fictional password'))
        with patch.object(backups, '_FTPSClient', return_value=remote):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRANSFER + '$'):
                backups.upload_backup(destination(), self.source, FILENAME)
            remote.files[FILENAME] = self.source.read_bytes()
            self.assertTrue(backups.remove_backup(destination(), FILENAME, source=self.source))
            self.assertTrue(backups.remove_backup(destination(), FILENAME, source=self.source))
        writes = [event[1] for event in remote.events if event[0] == 'write']
        self.assertIn(('delete', writes[0]), remote.events)
        self.assertEqual(remote.files, {OTHER: b'other backup'})

    def test_ftps_does_not_report_success_when_retention_lacks_delete_permission(self):
        remote = ExampleFTPS()
        remote.files[FILENAME] = self.source.read_bytes()
        remote.delete = Mock(side_effect=ftplib.error_perm('550 Permission denied'))
        with patch.object(backups, '_FTPSClient', return_value=remote):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRANSFER + '$'):
                backups.remove_backup(destination(), FILENAME, source=self.source)
        self.assertIn(FILENAME, remote.files)

    def test_ftps_lists_published_regular_backups_and_reads_without_modifying_destination(self):
        remote = ExampleFTPS()
        link = 'modulinkr-gateway-' + 'c' * 32 + '.mlbackup'
        directory = 'modulinkr-gateway-' + 'd' * 32 + '.tar.gz'
        remote.files.update({FILENAME: b'example archive', link: b'linked data', directory: b'text',
                             'modulinkr-upload-' + 'e' * 32 + '.part': b'pending', '../' + FILENAME: b'outside'})
        remote.file_types.update({link: 'OS.unix=slink', directory: 'dir'})
        originals = remote.files.copy()
        output = BytesIO()
        with patch.object(backups, '_FTPSClient', return_value=remote), patch.object(backups, 'BLOCK_SIZE', 3):
            self.assertEqual(backups.list_backups(destination(), 'gateway'), [
                dict(filename=FILENAME, size_bytes=len(originals[FILENAME]), modified_at='2026-12-03T09:10:11+00:00')])
            count = backups.download_backup(destination(), FILENAME, output, max_bytes=len(originals[FILENAME]))
            with self.assertRaisesRegex(backups.BackupDestinationError, '^backup_unknown$'):
                backups.download_backup(destination(), link, BytesIO(), max_bytes=1024)
        self.assertEqual((count, output.getvalue()), (len(originals[FILENAME]), originals[FILENAME]))
        self.assertGreater(len(remote.sizes), 1)
        self.assertEqual(remote.files, originals)
        self.assertEqual([entry for entry in remote.events if entry[0] == 'read'], [('read', FILENAME)])
        self.assertFalse(any(entry[0] in ('write', 'rename', 'delete') for entry in remote.events))

    def test_ftps_listing_is_bounded_even_when_entries_do_not_match(self):
        remote = ExampleFTPS()
        remote.files = {'notes.txt': b'text', '.upload.part': b'data', FILENAME: b'archive'}
        with patch.object(backups, '_FTPSClient', return_value=remote), \
                patch.object(backups, 'MAX_BACKUP_DIRECTORY_ENTRIES', 2):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.LIST_TOO_LARGE + '$'):
                backups.list_backups(destination(), 'gateway')
        self.assertEqual(remote.events[-1], ('close',))

    def test_ftps_download_can_use_mlsd_when_mlst_is_unavailable(self):
        remote = ExampleFTPS()
        remote.files[FILENAME] = b'backup archive'
        output = BytesIO()
        with patch.object(backups, '_FTPSClient', return_value=remote), \
                patch.object(remote, 'sendcmd', side_effect=ftplib.error_perm('502 Command not implemented')):
            backups.download_backup(destination(), FILENAME, output, max_bytes=1024)
            self.assertIn(('list', 'MLSD'), remote.events)
            self.assertEqual(output.getvalue(), remote.files[FILENAME])
            with patch.object(remote, 'retrlines', side_effect=ftplib.error_perm('502 Command not implemented')):
                with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.UNSUPPORTED + '$'):
                    backups.list_backups(destination(), 'gateway')
                with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.UNSUPPORTED + '$'):
                    backups.download_backup(destination(), FILENAME, BytesIO(), max_bytes=1024)
        self.assertEqual([entry for entry in remote.events if entry[0] == 'read'], [('read', FILENAME)])

    def test_ftps_download_enforces_declared_size_limit_and_cancellation(self):
        remote = ExampleFTPS()
        remote.files[FILENAME] = b'123456789'
        with patch.object(backups, '_FTPSClient', return_value=remote), patch.object(backups, 'BLOCK_SIZE', 3):
            with self.assertRaisesRegex(backups.BackupDestinationError, '^backup_upload_too_large$'):
                backups.download_backup(destination(), FILENAME, BytesIO(), max_bytes=8)
            self.assertNotIn(('read', FILENAME), remote.events)
            output = BytesIO()
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.CANCELLED + '$'):
                backups.download_backup(destination(), FILENAME, output, max_bytes=9,
                                        cancelled=lambda: output.tell() >= 3)
            self.assertEqual(output.getvalue(), b'123')
            self.assertEqual(remote.events[-1], ('close',))

            for declared, max_bytes, code in ((6, 8, 'backup_upload_too_large'), (6, 10, backups.TRANSFER),
                                               (12, 12, backups.TRANSFER)):
                with self.subTest(declared=declared, max_bytes=max_bytes), \
                        patch.object(remote, 'sendcmd', return_value=f'250-Listing\n type=file;size={declared}; {FILENAME}\n250 End'):
                    with self.assertRaisesRegex(backups.BackupDestinationError, '^' + code + '$'):
                        backups.download_backup(destination(), FILENAME, BytesIO(), max_bytes=max_bytes)
        self.assertEqual(remote.files[FILENAME], b'123456789')

    def test_sftp_pins_the_host_before_authentication_and_opens_files_exclusively(self):
        class SSHException(Exception):
            pass

        paramiko = ModuleType('paramiko')
        paramiko.MissingHostKeyPolicy = object
        paramiko.SSHException = SSHException
        paramiko.AuthenticationException = type('AuthenticationException', (SSHException,), {})
        paramiko.SSHClient = Mock()
        ssh = paramiko.SSHClient.return_value
        ssh.__enter__ = Mock(return_value=ssh)
        ssh.__exit__ = Mock(return_value=None)
        channel = ssh.get_transport.return_value.open_session.return_value
        channel.__enter__ = Mock(return_value=channel)
        channel.__exit__ = Mock(return_value=None)
        paramiko.SFTPClient = Mock()
        sftp_context = paramiko.SFTPClient.return_value
        sftp_context.__enter__ = Mock(return_value=sftp_context)
        sftp_context.__exit__ = Mock(return_value=None)
        sftp_context.stat.return_value = SimpleNamespace(st_mode=stat.S_IFDIR)
        sftp_context.lstat.side_effect = [FileNotFoundError(2, 'missing'),
                                         SimpleNamespace(st_mode=stat.S_IFREG, st_size=self.source.stat().st_size)]
        target = BytesIO()
        output = Mock(__enter__=Mock(return_value=target), __exit__=Mock(return_value=None))
        sftp_context.open.side_effect = [output, BytesIO(self.source.read_bytes())]
        authenticated = Mock()

        def verify(host, port, **kwargs):
            policy = ssh.set_missing_host_key_policy.call_args.args[0]
            policy.missing_host_key(ssh, host, SimpleNamespace(asbytes=lambda: HOST_KEY))
            authenticated(kwargs)

        ssh.connect.side_effect = verify
        with patch.dict(sys.modules, {'paramiko': paramiko}):
            wrong_fingerprint = 'SHA256:' + 'A' * 43
            with self.assertRaisesRegex(backups.BackupDestinationError, '^' + backups.TRUST + '$'):
                backups.test_destination(destination('sftp', host_fingerprint=wrong_fingerprint))
            authenticated.assert_not_called()
            backups.upload_backup(destination('sftp'), self.source, FILENAME)
        args = authenticated.call_args.args[0]
        self.assertEqual(args['password'], destination('sftp')['credential'])
        self.assertFalse(args['allow_agent'])
        self.assertFalse(args['look_for_keys'])
        channel.settimeout.assert_called_once_with(backups.TIMEOUT)
        channel.invoke_subsystem.assert_called_once_with('sftp')
        temporary, mode = sftp_context.open.call_args_list[0].args
        self.assertEqual(mode, 'wbx')
        self.assertEqual(sftp_context.open.call_args_list[1].args, (temporary, 'rb'))
        self.assertRegex(temporary, r'^/backup/\.modulinkr-upload-[0-9a-f]{32}\.part$')
        sftp_context.rename.assert_called_once_with(temporary, '/backup/' + FILENAME)
        self.assertEqual(target.getvalue(), b'backup archive')

        link = 'modulinkr-gateway-' + 'c' * 32 + '.mlbackup'
        metadata = dict(st_mode=stat.S_IFREG, st_size=self.source.stat().st_size, st_mtime=0)
        sftp_context.listdir_iter.return_value = iter([
            SimpleNamespace(filename=FILENAME, **metadata), SimpleNamespace(filename=link, st_mode=stat.S_IFLNK)])
        sftp_context.lstat.side_effect = [SimpleNamespace(**metadata), SimpleNamespace(st_mode=stat.S_IFLNK)]
        sftp_context.open.side_effect = [BytesIO(self.source.read_bytes())]
        output = BytesIO()
        with patch.dict(sys.modules, {'paramiko': paramiko}):
            self.assertEqual(backups.list_backups(destination('sftp'), 'gateway'), [
                dict(filename=FILENAME, size_bytes=metadata['st_size'], modified_at='1970-01-01T00:00:00+00:00')])
            backups.download_backup(destination('sftp'), FILENAME, output, max_bytes=metadata['st_size'])
            with self.assertRaisesRegex(backups.BackupDestinationError, '^backup_unknown$'):
                backups.download_backup(destination('sftp'), link, BytesIO(), max_bytes=1024)
        self.assertEqual(output.getvalue(), self.source.read_bytes())
        sftp_context.listdir_iter.assert_called_once_with('/backup', read_aheads=1)
        self.assertEqual(sftp_context.open.call_args.args, ('/backup/' + FILENAME, 'rb'))
        self.assertEqual(sftp_context.open.call_count, 3)

    def test_smb_uses_a_private_encrypted_session_and_never_resends_the_password(self):
        smb = ModuleType('smbclient')
        smb.register_session = Mock()
        smb.reset_connection_cache = Mock()
        smb.stat = Mock(side_effect=[SimpleNamespace(st_mode=stat.S_IFDIR), FileNotFoundError(2, 'missing'),
                                    SimpleNamespace(st_mode=stat.S_IFREG, st_size=self.source.stat().st_size)])
        smb.open_file = Mock(side_effect=[BytesIO(), BytesIO(self.source.read_bytes())])
        smb.rename = Mock()
        smb.remove = Mock()

        class SMBException(Exception):
            pass

        exceptions = ModuleType('smbprotocol.exceptions')
        exceptions.SMBException = SMBException
        exceptions.SMBAuthenticationError = type('SMBAuthenticationError', (SMBException,), {})
        exceptions.LogonFailure = type('LogonFailure', (SMBException,), {})
        modules = {'smbclient': smb, 'smbprotocol.exceptions': exceptions}
        with patch.dict(sys.modules, modules):
            backups.upload_backup(destination('smb', port=1445), self.source, FILENAME)
        options = smb.register_session.call_args.kwargs
        self.assertEqual(smb.register_session.call_args.args, ('storage.example',))
        self.assertEqual(options['port'], 1445)
        self.assertTrue(options['encrypt'])
        self.assertTrue(options['require_signing'])
        self.assertEqual(options['auth_protocol'], 'ntlm')
        self.assertEqual(options['connection_timeout'], 30)
        self.assertEqual(options['password'], destination('smb')['credential'])
        self.assertEqual(smb.stat.call_args_list[0].args, (r'\\storage.example\share\backup',))
        self.assertFalse(smb.stat.call_args_list[1].kwargs['follow_symlinks'])
        self.assertEqual([call.kwargs['mode'] for call in smb.open_file.call_args_list], ['xb', 'rb'])
        temporary = smb.open_file.call_args_list[0].args[0]
        self.assertEqual(smb.open_file.call_args_list[1].args, (temporary,))
        smb.rename.assert_called_once_with(temporary, r'\\storage.example\share\backup' + '\\' + FILENAME,
                                         **{key: value for key, value in options.items()
                                            if key not in ('username', 'password')})
        self.assertTrue(all('password' not in call.kwargs for call in smb.open_file.call_args_list))
        smb.reset_connection_cache.assert_called_once_with(fail_on_error=False,
                                                            connection_cache=options['connection_cache'])

        directory = 'modulinkr-gateway-' + 'c' * 32 + '.tar.gz'
        metadata = SimpleNamespace(st_mode=stat.S_IFREG, st_size=self.source.stat().st_size, st_mtime=0)
        regular_entry = SimpleNamespace(name=FILENAME)
        directory_entry = SimpleNamespace(name=directory)
        smb.scandir = Mock(return_value=iter([regular_entry, directory_entry]))
        smb.stat.reset_mock()
        folder = SimpleNamespace(st_mode=stat.S_IFDIR)
        smb.stat.side_effect = [folder, metadata, folder, folder, metadata]
        smb.open_file.side_effect = [BytesIO(self.source.read_bytes())]
        output = BytesIO()
        network = destination('smb', port=1445)
        with patch.dict(sys.modules, modules):
            self.assertEqual(backups.list_backups(network, 'gateway'), [
                dict(filename=FILENAME, size_bytes=metadata.st_size, modified_at='1970-01-01T00:00:00+00:00')])
            backups.download_backup(network, FILENAME, output, max_bytes=metadata.st_size)
        self.assertEqual(output.getvalue(), self.source.read_bytes())
        listed = smb.register_session.call_args_list[-2].kwargs
        read_options = {key: value for key, value in listed.items() if key not in ('username', 'password')}
        share = r'\\storage.example\share\backup'
        smb.scandir.assert_called_once_with(share, **read_options)
        for call, name in zip(smb.stat.call_args_list[1:3], (FILENAME, directory), strict=True):
            self.assertEqual(call.args, (share + '\\' + name,))
            self.assertEqual(call.kwargs, {'follow_symlinks': False, **read_options})
            self.assertIs(call.kwargs['connection_cache'], listed['connection_cache'])
            self.assertEqual(call.kwargs['port'], 1445)
            self.assertTrue(call.kwargs['encrypt'] and call.kwargs['require_signing'])
        self.assertEqual(smb.open_file.call_args.args, (r'\\storage.example\share\backup' + '\\' + FILENAME,))
        self.assertEqual(smb.open_file.call_args.kwargs['mode'], 'rb')
        self.assertEqual(smb.open_file.call_count, 3)


if __name__ == '__main__':
    unittest.main()
