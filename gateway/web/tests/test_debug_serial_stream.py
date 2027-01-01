"""El diagnóstico USB no abre puertos serie desde el gateway."""
import ast
from pathlib import Path
import unittest

class BrowserSerialTests(unittest.TestCase):
    def test_gateway_serial_stream_is_removed(self):
        web=Path(__file__).resolve().parents[1]
        tree=ast.parse((web/'debugapi.py').read_text())
        names={n.name for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        self.assertTrue(names.isdisjoint({'serial_monitor','_serial_stream','puertos'}))
        interface = web / 'frontend/src/interface'
        panel = (interface / 'settings/trace45Panel.jsx').read_text(encoding='utf-8')
        streams = (interface / 'diagnostic-streams.ts').read_text(encoding='utf-8')
        model = (interface / 'settings/use-trace.js').read_text(encoding='utf-8')
        screen = (interface / 'settings/Trace45.jsx').read_text(encoding='utf-8')
        self.assertIn('useTrace45()', screen)
        self.assertIn('useDiagnosticStreams()', model)
        self.assertIn('session.onLine = line =>', streams)
        self.assertNotIn('/api/debug/serial', panel + model + streams)
