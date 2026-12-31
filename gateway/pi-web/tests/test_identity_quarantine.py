"""La identidad física del Gateway delimita el histórico y los borrados remotos."""
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cloud_runtime
from cloud_client import CloudError


class DeploymentSelectionTests(unittest.TestCase):
    def test_only_verified_gateway_scope_can_be_opened(self):
        local=MagicMock()
        cursor=local.__enter__.return_value.execute.return_value
        with patch.object(cloud_runtime.netstatus,'_conn',return_value=local):
            cursor.fetchone.return_value=('010203040506',0)
            self.assertEqual(cloud_runtime.gateway_uid(),'010203040506')
            for row in (None,('000000000000',0),('invalid',0),('010203040506',1)):
                cursor.fetchone.return_value=row
                with self.assertRaises(CloudError):cloud_runtime.gateway_uid()


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_PGLITE') and shutil.which('node'),'Se requiere el motor PostgreSQL temporal.')
class QuarantineIsolationTests(unittest.TestCase):
    def test_review_and_delete_leave_public_records_untouched(self):
        from cloud_api_fixture import CloudApiFixture
        fixture=CloudApiFixture();self.addCleanup(fixture.close)
        fixture.quarantine()
        fixture.process.query("INSERT INTO public.quarantine(origin,ts,seq,source,v,reason) VALUES(1,to_timestamp(1000),1,'lora','[99]','no_channels')")
        headers={'x-modulinkr-quarantine':'1'}
        preview=fixture.gateway.post('/api/datos/cuarentena/borrado/preparar',json={'scope':'all'},headers=headers)
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual(preview.json()['count'],2)
        result=fixture.gateway.post('/api/datos/cuarentena/borrado/confirmar',json={'token':preview.json()['token']},headers=headers)
        self.assertEqual(result.json()['deleted'],2)
        self.assertEqual(fixture.process.query('SELECT count(*) FROM ml_010203040506.quarantine')['rows'],[[0]])
        self.assertEqual(fixture.process.query('SELECT v FROM public.quarantine')['rows'],[[[99]]])


if __name__=='__main__': unittest.main()
