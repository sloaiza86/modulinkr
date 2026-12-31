"""Los nodos conservan Web Serial y la radio solo admite el USB del Gateway."""
import ast
from pathlib import Path
import unittest

WEB=Path(__file__).resolve().parents[1]

class UsbBoundaryTests(unittest.TestCase):
    def test_host_flash_implementations_are_removed(self):
        for filename in ('configapi.py',):
            names={n.name for n in ast.parse((WEB/filename).read_text()).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
            self.assertNotIn('flash',names)
        for filename in ('flash_nodo.sh','flash_radio.sh'):
            self.assertFalse((WEB.parent/'pi-service'/filename).exists())

    def test_browser_radio_firmware_download_is_disabled(self):
        source=ast.parse((WEB/'radioapi.py').read_text())
        endpoint=next(node for node in source.body if isinstance(node,ast.FunctionDef) and node.name=='firmware_bin')
        self.assertIn('radio_browser_usb_disabled',ast.unparse(endpoint))
        self.assertNotIn('FileResponse',ast.unparse(endpoint))
