"""Sirve el visor local con el gateway simulado y el router real del asistente."""
import argparse
import getpass
import json
import os
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
from gui_v2_workspace_fixture import create_handler
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
import assistant_api as api
from assistant_sessions import Sessions
from user_permissions import authorize

PERMISSIONS = ["readings.view", "gateway.configure", "nodes.configure"]


def sample_manual():
    """Manual de una página con texto seleccionable para las pruebas por PDF."""
    text = (b"BT /F1 11 Tf 35 640 Td 16 TL (Emulator EM-17) Tj T* (Operational signals) Tj T* "
            b"(Input 7 at PDU address 7, FC02, one bit.) Tj T* "
            b"(Lamp at PDU address 9, FC05, one bit. Switches the indicator.) Tj ET")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 700] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [b"0000000000 65535 f \n"]
    for number, item in enumerate(objects, start=1):
        offsets.append(b"%010d 00000 n \n" % len(pdf))
        pdf.extend(b"%d 0 obj\n" % number + item + b"\nendobj\n")
    start = len(pdf)
    pdf.extend(b"xref\n0 %d\n" % len(offsets) + b"".join(offsets))
    pdf.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), start))
    return bytes(pdf)


def application():
    app = FastAPI()
    access = api.AssistantAccess("local-emulator", "preview")
    def identity(request: Request):
        authorize(request.method, request.url.path, {"permissions": PERMISSIONS})
        request.state.identity_subject = "local-emulator"
        request.state.ai_access = access
        request.state.ai_can_configure = True
        request.state.identity_origin = str(request.base_url).rstrip("/")
    app.include_router(api.router, dependencies=[Depends(identity)])
    return app


def example_catalog(pdf):
    source = {"source":"manual","location":"p. 1, Operational signals"}
    return {"schema":api.direct_catalog.SCHEMA,"device":{"model":"EM-17"},
            "sources":{"manual":"attachment:manual.pdf" if pdf else "https://example.org/em17"},
            "address_rules":{"map":{"convention":"pdu","radix":10,"quote":"PDU address","source":"manual","location":"p. 1"}},
            "reads":[{"id":"entrada","name":"Entrada digital","description":"Estado de la entrada 7.",
                      "address":7,"reference":"7","address_rule":"map","count":1,"function":"read_discrete_inputs","evidence":[source]}],
            "writes":[{"id":"lamp","name":"Indicador","description":"Conmuta el indicador.",
                       "address":9,"reference":"9","address_rule":"map","count":1,"function":"write_single_coil","ui":{"kind":"switch"},"evidence":[source]}],
            "pending":[]}


def example_catalog_review(pdf):
    data = example_catalog(pdf)
    data["review_scope"] = {"existing_keys": ["read-0"], "allow_new": True, "device_fields": []}
    data["reads"][0].update(previous_key="read-0", address=8, reference="8", description="Entrada revisada en el registro 8.")
    data["writes"][0].update(previous_key=None, id="alarm", name="Alarma", address=10, reference="10")
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=58642)
    catalog_mode = parser.add_mutually_exclusive_group()
    catalog_mode.add_argument("--catalog-live", action="store_true")
    catalog_mode.add_argument("--catalog-fixture", type=Path)
    parser.add_argument("--catalog-model", default="gpt-6-luna")
    parser.add_argument("--sample-pdf", type=Path)
    parser.add_argument("--frontend", type=Path, default=WEB/"frontend/dist")
    args = parser.parse_args()
    if args.sample_pdf:
        args.sample_pdf.write_bytes(sample_manual())
        return
    os.environ["MODULINKR_AI_ALLOW_INSECURE_DEV"] = "1"
    with tempfile.TemporaryDirectory() as root:
        api._store = Sessions(Path(root)/"sessions.sqlite3")
        key = getpass.getpass("Credencial de prueba (entrada oculta): ") if args.catalog_live else "local-emulator"
        model = args.catalog_model
        api.provider.state.update({"provider":"openai","model":model,"base_url":"https://api.openai.com/v1"}, key)
        api.provider.persist = lambda config, key: None
        if not args.catalog_live:
            api.test_provider_connection = lambda *args, **kwargs: None
            recording = args.catalog_fixture.read_text() if args.catalog_fixture else None
            def recorded_catalog(base, credential, payload, *, on_event, **kwargs):
                sample = recording or json.dumps(example_catalog(not payload.get("tools")))
                if payload["text"]["format"]["name"] == "modbus_catalog_review":
                    sample = json.dumps(example_catalog_review(not payload.get("tools")))
                on_event({"type": "response.created"})
                if payload.get("tools"):
                    on_event({"type": "response.web_search_call.searching"})
                for i in range(0, len(sample), 8192):
                    on_event({"type": "response.output_text.delta", "delta": sample[i:i+8192]})
                return {"status": "completed", "output_text": sample}
            api.direct_catalog.post_responses = recorded_catalog
        client = TestClient(application())
        parent = create_handler(str(args.frontend), str(Path(root)/"gateway.json"), True)
        class Handler(parent):
            def ai(self):
                if not self.path.startswith("/api/ai/"):
                    return False
                local = "127.0.0.1:" + str(args.port)
                if (self.headers.get("Host") != local or self.headers.get("Origin") not in (None, "http://" + local)
                        or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                    self.send_error(403)
                    return True
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > 14 * 1024 * 1024:
                    self.send_error(413)
                    return True
                result = client.request(self.command, self.path, content=self.rfile.read(length) if length else None,
                                        headers={"Content-Type":"application/json"})
                self.send_response(result.status_code)
                for k in ("content-type", "cache-control", "x-content-type-options", "content-security-policy"):
                    if k in result.headers:
                        self.send_header(k, result.headers[k])
                self.send_header("Content-Length",str(len(result.content)))
                self.end_headers()
                self.wfile.write(result.content)
                return True
            def do_GET(self):
                if self.path == "/api/identity/me":
                    return self.reply(dict(revision=1, actorId="local-emulator", canManage=False,
                                           permissions=PERMISSIONS, accounts=[], profiles=[], policy={}))
                if self.path == "/api/ai/chat?preference=true":
                    return self.reply(dict(key="local-emulator"))
                if self.path.startswith("/api/node-backups/") and self.path.split("/")[-1].isdigit():
                    return self.reply(dict(server_available=False, pending=None, revisions=[]))
                if not self.ai():
                    super().do_GET()
            def do_POST(self):
                if not self.ai():
                    super().do_POST()
            def log_message(self, format, *args):
                pass
        class EmulatorServer(ThreadingHTTPServer):
            request_queue_size = 128
        with EmulatorServer(("127.0.0.1", args.port), Handler) as server:
            print(f"Emulator http://127.0.0.1:{args.port}/  provider={'live' if args.catalog_live else 'fixture'}", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()

