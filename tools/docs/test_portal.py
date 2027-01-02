"""Pruebas del contrato HTTP y de la copia que se incorpora al portal."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openapi_schema import check_parameters, schema_for
from portal import assemble, verify


class ParameterTests(unittest.TestCase):
    def test_gateway_identity_paths(self):
        paths = {'/api/ai/chat': {'get': {'operationId': 'chat'}}}
        for path, methods in (('/resources/{tail}', ['get', 'head']),
                              ('/realms/modulinkr/{tail}', ['get', 'head', 'options', 'post'])):
            paths[path] = {method: {'operationId': path.split('/')[1]} for method in methods}
        with patch('openapi_schema.application') as application:
            application.return_value.openapi.return_value = {'paths': paths}
            result = schema_for('gateway')['paths']
        self.assertEqual(result.pop('/api/ai/chat'), {'get': {'operationId': 'chat'}})
        for methods in result.values():
            for method, operation in methods.items():
                param, = operation['parameters']
                self.assertEqual((param['in'], param['name'], param['schema']['type']), ('path', 'tail', 'string'))
                self.assertIs(param['required'], True)
                self.assertEqual(operation['operationId'], operation['x-fastapi-operation-id'] + '_' + method)

    def test_invalid_path_parameters(self):
        item = {'in': 'path', 'name': 'item', 'required': True}
        for parameters in ([], [item, item], [dict(item, required=False)], [dict(item, name='other')]):
            with self.subTest(parameters=parameters), self.assertRaisesRegex(ValueError, 'path parameters'):
                check_parameters('/items/{item}', 'get', {'parameters': parameters})


class PortalTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        for folder in ('openapi', 'cpp', 'typescript'):
            (self.root / folder).mkdir()
        for surface in ('gateway', 'server'):
            schema = {'paths': {'/example': {'get': {'operationId': 'example'}}}}
            (self.root / f'openapi/{surface}.json').write_text(json.dumps(schema))
        page = '<html><head></head><body>{}</body></html>'
        for name in ('http', 'firmware', 'python'):
            (self.root / f'{name}.html').write_text(page.format(
                '<a id="local" href="#local">Página</a><a href="openapi/gateway.json">JSON</a>'
                '<form action="http.html"></form><script src="search.js"></script>'))
        (self.root / 'search.js').touch()
        (self.root / 'cpp/index.html').write_text(page.format(''))
        (self.root / 'cpp/doxygen.css').write_text('@media (prefers-color-scheme: dark) {\n  html:not(.dark-mode) {}}')
        (self.root / 'typescript/index.html').write_text(page.format(
            '<div class="tsd-theme-toggle"><select id="tsd-theme"></select></div>'))
        assemble(self.root)
        self.index = self.root / 'http/index.html'

    def test_nested_links_and_header(self):
        with redirect_stdout(StringIO()):
            verify(self.root)
        text = self.index.read_text()
        for attr in ('href="#local"', 'href="../openapi/gateway.json"', 'src="../search.js"', 'action="../http.html"'):
            self.assertIn(attr, text)
        self.assertIn('html[data-theme="dark"]', (self.root / 'cpp/doxygen.css').read_text())
        self.assertNotIn('tsd-theme', (self.root / 'typescript/index.html').read_text())

    def test_invalid_copy(self):
        text = self.index.read_text()
        for html, reason in (
            ('<a href="#missing">Destino</a>', 'Unknown anchor'),
            ('<img src="absent.png">', 'Broken link'),
            ('<script src="https://example.org/lib.js"></script>', 'External resource'),
            ('<script type="module" src="/docs-shell/header.js"></script>', 'Invalid shared header'),
            ('<p>/home/example/file</p>', 'Private material'),
        ):
            with self.subTest(html=html), self.assertRaisesRegex(ValueError, reason):
                self.index.write_text(text.replace('</body>', html + '</body>'))
                verify(self.root)

    def test_unexpected_file(self):
        (self.root / 'backup.sqlite').touch()
        with self.assertRaisesRegex(ValueError, 'Unexpected file'):
            verify(self.root)

    def test_symlink(self):
        (self.root / 'alias.html').symlink_to(self.index)
        with self.assertRaisesRegex(ValueError, 'Unexpected symlink'):
            verify(self.root)
