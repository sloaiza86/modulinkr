"""Comprueba la conservación privada de la configuración administrativa."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from keycloak.management import CONFIGURATION,read_configuration,write_configuration


class ManagementConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        root=Path(self.folder.name)
        self.identity=SimpleNamespace(system=SimpleNamespace(owner=os.getuid(),path=lambda path:root/str(path).lstrip('/')))
        self.target=self.identity.system.path(CONFIGURATION);self.target.parent.mkdir(parents=True)
        self.account=SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid())
    def test_repeated_preparation_keeps_api_ownership_and_private_permissions(self):
        for revision in (1,2):
            write_configuration(self.identity,{'revision':revision},self.account)
            self.assertEqual(read_configuration(self.identity,self.account.pw_uid),{'revision':revision})
            self.assertEqual(self.target.stat().st_mode & 0o777,0o600)
            self.assertEqual(self.target.stat().st_uid,self.account.pw_uid)
        self.assertEqual(list(self.target.parent.glob('.identity-management-*')),[])
    def test_existing_public_configuration_is_not_overwritten(self):
        self.target.write_text('{}');self.target.chmod(0o644)
        with self.assertRaises(ValueError):write_configuration(self.identity,{'revision':2},self.account)
        self.assertEqual(self.target.read_text(),'{}')
    def test_symlink_configuration_is_rejected(self):
        other=self.target.with_name('other');other.write_text('{}');other.chmod(0o600)
        self.target.symlink_to(other)
        with self.assertRaises(OSError):write_configuration(self.identity,{'revision':2},self.account)
        self.assertEqual(other.read_text(),'{}')


if __name__=='__main__':unittest.main()
