"""Reproduce las dos entradas de producción y una carga diferida de segundo nivel."""
import json


INDEX = '<html lang="es"><script type="module" src="/assets/app.js"></script><link href="/assets/app.css"></html>'
MESSAGES = {locale: f'{locale}-abc.md' for locale in ('es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes')}
FILES = {
    'index.html': INDEX.encode(),
    'assets/app.js': b'import("./portal-entry-abc.js");import("./runtime-def.js")',
    'assets/app.css': b'body { color: black; }',
    'assets/portal-entry-abc.js': json.dumps(['/assets/' + name for name in MESSAGES.values()]).encode(),
    'assets/runtime-def.js': b'import("./new-hash.js")',
    'assets/new-hash.js': b'new module',
    'assets/help-manuals.json': json.dumps(MESSAGES).encode(),
    **{'assets/' + name: name.encode() for name in MESSAGES.values()},
}


def write_viewer(dist):
    (dist / 'assets').mkdir(parents=True, exist_ok=True)
    for name, content in FILES.items():
        (dist / name).write_bytes(content)
