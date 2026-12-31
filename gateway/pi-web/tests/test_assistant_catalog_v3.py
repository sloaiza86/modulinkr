"""Comprueba la extracción directa, la selección y los límites del borrador."""
import base64
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assistant_catalog_v3 import Activity, SCHEMA, extract, merge_review, normalize, request_payload, selection_preview
from assistant_contract import Draft
from assistant_catalog_v3 import AnalysisError


def row(address, write=False, **changes):
    value = {"id": f"{'w' if write else 'r'}_{address}", "name": f"Registro {address}", "description": "Valor documentado.",
             "function": "write_single_register" if write else "read_holding_registers", "address": address,
             "count": 1, "type": "int16", "address_rule":"map", "reference":str(address),
             "evidence": [{"source": "doc", "location": f"tabla, fila {address}"}]}
    if write:
        value["ui"] = {"kind": "number", "min": 0, "max": 50}
    return {**value, **changes}


def source(reads=None, writes=None):
    return {"schema": SCHEMA, "device": {"model": "Meter"}, "reads": reads or [], "writes": writes or [],
            "sources": {"doc": "attachment:manual.pdf"}, "pending": [],
            "address_rules":{"map":{"convention":"pdu","radix":10,"source":"doc","location":"p. 1","quote":"PDU address"}}}


def draft(devices=None):
    return Draft(draft_id="draft", device_key="here", revision="rev", node_name_bytes=5,
                 location_bytes=4, configuration_bytes=320,
                 devices=devices or [{"key": "here", "name": "Equipo", "reads": [], "writes": []}])


class CatalogTest(unittest.TestCase):
    def test_activity_only_reports_observed_milestones_of_the_current_analysis(self):
        from assistant_api import catalog_status

        events = [
            {"at": 1, "code": "sending_pdf"},
            {"at": 2, "code": "sending_name"},
            {"at": 3, "code": "processing"},
            {"at": 4, "code": "searching"},
            {"at": 5, "code": "opening", "details": {"domain": "manual.example", "other": "ignored"}},
            {"at": 6, "code": "receiving", "details": {"reads": 1, "writes": 0}},
            {"at": 7, "code": "receiving", "details": {"reads": 2, "writes": 1}},
            {"at": 8, "code": "phase_completed"},
        ]
        doc = dict(id="session", status="running", revision=2, draft_id="draft", device_key="device",
                   error=None, phase="catalog", catalog_started=2, events=events)
        status = catalog_status(doc)
        self.assertEqual(status["activity"], events[6])
        self.assertEqual(status["milestones"], [
            {"code": "sending_name"}, {"code": "processing"}, {"code": "searching"},
            {"code": "opening", "domain": "manual.example"}])
        review = catalog_status(dict(doc, phase="catalog_review", catalog_started=9))
        self.assertIsNone(review["activity"])
        self.assertEqual(review["milestones"], [])

    def test_command_ids_only_limit_writes(self):
        catalog = normalize(source([row(0)]), True)
        ctx = draft()
        ctx.devices[0]["reads"] = [row(3, id="r")]
        for ident in ("w", "W0", "wa-", "wa\n", "_0", "w_123456"):
            ctx.devices[0]["writes"] = [row(4, True, id=ident)]
            issues = selection_preview(catalog, ["read-0"], ctx)["preview"]["issues"]
            self.assertEqual("invalid_existing_id" in issues, ident not in ("_0", "w_123456"), ident)

    def test_existing_modbus_device_limits_apply_before_additions(self):
        catalog = normalize(source([row(0)]), True)
        for field, value in (("name", "é"*9), ("inter_read_ms", 5001), ("inter_read_ms", False),
                             ("slave_id", 0), ("read_mode", "unexpected")):
            ctx = draft()
            ctx.devices[0][field] = value
            self.assertIn("invalid_draft", selection_preview(catalog, ["read-0"], ctx)["preview"]["issues"])

    def test_preview_counts_final_bytes_for_each_transport(self):
        catalog = normalize(source([row(0)]), True)
        ctx = draft()
        def preview():
            return selection_preview(catalog, ["read-0"], ctx)["preview"]
        added = preview()["capacity_after"]["configuration_bytes"] - ctx.configuration_bytes
        for route, limit in (("usb", 16384), ("mesh", 4096)):
            ctx.transport = route
            for length in (4096, 4097, 16384, 16385):
                with self.subTest(route=route, length=length):
                    ctx.configuration_bytes = length - added
                    result = preview()
                    self.assertEqual("configuration_size" in result["issues"], length > limit)
                    self.assertEqual("usb_only" in result["warnings"], 4096 < length <= limit)
        ctx.transport = "usb"
        ctx.configuration_bytes = 4110 - added
        ctx.mesh_bytes = 4096 - added
        self.assertNotIn("usb_only", preview()["warnings"])

    def test_presentation_updates_require_exact_existing_write_and_explicit_selection(self):
        path = Path(__file__).resolve().parents[3] / "nodo/tests/fixtures/motion-controls.json"
        device = json.loads(path.read_text())["modbus"]["devices"][0]
        original = next(item for item in device["writes"] if item["id"] == "band")
        ui = original.pop("ui")
        target = {"key": "here", "name": "WT901", "reads": [], "writes": [original]}
        ctx = draft([target])
        catalog = normalize(source(writes=[row(31, True, type="uint16", ui=ui)]), True)
        key = "write-0"
        inspection = selection_preview(catalog, [], ctx, [key])
        self.assertEqual(inspection["existing_writes"], {key: {"id": "band"}})
        self.assertFalse(inspection["unavailable"])
        self.assertFalse(inspection["preview"]["updates"])
        skipped = selection_preview(catalog, [key], ctx)["preview"]
        self.assertEqual(skipped["skipped_existing"], [key])
        result = selection_preview(catalog, [key], ctx, update_presentations=[key])["preview"]
        self.assertFalse(result["additions"] or result["issues"])
        self.assertEqual(result["updates"], [{"candidate_id": key, "id": "band", "ui": ui}])
        self.assertIn({"label": "20 Hz", "value": 4}, ui["options"])
        self.assertEqual(result["capacity_after"]["writes_remaining"], 3)
        self.assertNotIn("ui", original)
        self.assertNotIn("ui", ctx.devices[0]["writes"][0])
        self.assertNotEqual(skipped["selection_revision"], result["selection_revision"])
        ctx.devices[0]["writes"][0]["scale"] = 0.1
        self.assertEqual(selection_preview(catalog, [key], ctx)["preview"]["conflicts"], [key])
        with self.assertRaisesRegex(ValueError, "device_changed"):
            selection_preview(catalog, [key], ctx, update_presentations=[key])

    def test_edited_controls_cannot_override_missing_evidence_and_respect_byte_limits(self):
        data = source(writes=[row(0, True), row(1, True, reference=None)])
        catalog = normalize(data, True)
        ctx = draft()
        edited = {"kind": "action", "value": 4, "description": "Á" * 160}
        result = selection_preview(catalog, ["write-0", "write-1"], ctx,
                                   controls={"write-0": edited, "write-1": edited})
        self.assertEqual(result["control_issues"], {"write-0": "description_too_long"})
        self.assertIn("address_unconfirmed", result["preview"]["issues"])
        self.assertFalse(result["preview"]["additions"])
        self.assertEqual(catalog["entries"][0]["ui"]["kind"], "number")
        self.assertEqual(selection_preview(catalog, ["write-0"], ctx)["preview"]["additions"][0]
                         ["operation"]["ui"]["kind"], "number")

    def test_number_conversion_checks_bounds_and_step_and_accepts_a_local_correction(self):
        for scale, offset, ui, issue in (
                (0.1, 0, {"step": 0.01}, "invalid_step"), (0.1, 0, {"min": 0.05}, "unrepresentable_value"),
                (0.1, 0, {"max": 6553.6}, "unrepresentable_value"), (1, 0, {"step": 0}, "invalid_step"),
                (0.1, 0.05, {"min": 0.05, "step": 0.1}, None),
                (-0.1, 10, {"min": 0, "max": 10, "step": 0.2}, None)):
            with self.subTest(scale=scale, offset=offset, ui=ui):
                catalog = normalize(source(writes=[row(5, True, type="uint16", scale=scale, offset=offset,
                                                       ui={"kind": "number", **ui})]), True)
                self.assertEqual(catalog["entries"][0]["issue"], issue)
                selection = selection_preview(catalog, ["write-0"], draft())
                self.assertEqual(selection["control_issues"].get("write-0"), issue)
                if issue:
                    self.assertFalse(selection["preview"]["additions"])
                fixed = {"kind": "number", "min": offset, "step": abs(scale), "confirm": True}
                corrected = selection_preview(catalog, ["write-0"], draft(), controls={"write-0": fixed})
                self.assertFalse(corrected["control_issues"] or corrected["preview"]["issues"])
                self.assertEqual(corrected["preview"]["additions"][0]["operation"]["ui"], fixed)

    def test_recovered_catalog_cannot_bypass_increment_validation(self):
        catalog = normalize(source(writes=[row(3, True, scale=0.1)]), True)
        catalog["entries"][0]["ui"]["step"] = 0.01
        result = selection_preview(catalog, ["write-0"], draft())
        self.assertEqual(result["control_issues"], {"write-0": "invalid_step"})
        self.assertFalse(result["preview"]["additions"])
        self.assertIsNone(catalog["entries"][0]["issue"])

    def test_feedback_offer_uses_the_target_device_and_remaps_new_read_ids(self):
        data = source([row(1, id="state")], [row(3, True, ui={"kind": "number", "read_ids": ["state"]})])
        catalog = normalize(data, True)
        ctx = draft()
        ctx.devices.append({"key": "other", "name": "B", "reads": [row(1, id="state")], "writes": []})
        self.assertEqual(selection_preview(catalog, [], ctx, ["write-0"])["feedback"], {"write-0": ["read-0"]})
        result = selection_preview(catalog, ["write-0", "read-0"], ctx)
        self.assertFalse(result["feedback"])
        read, write = [item["operation"] for item in result["preview"]["additions"]]
        self.assertNotEqual(read["id"], "state")
        self.assertEqual(write["ui"]["read_ids"], [read["id"]])
        ctx.devices[0]["reads"] = [read]
        self.assertFalse(selection_preview(catalog, ["write-0"], ctx)["feedback"])

    def test_read_conversion_and_device_settings_need_no_register_write(self):
        data = source([row(6, function="read_discrete_inputs", type=None, scale=-1, offset=1)],
                      [row(8, True, function="write_single_coil", type=None, scale=-1, ui={"kind": "switch"})])
        data["device"].update(read_mode="individual", inter_read_ms=0)
        catalog = normalize(data, True)
        self.assertNotIn("read_mode", catalog["device"])
        with self.assertRaisesRegex(ValueError, "invalid_draft"):
            selection_preview(catalog, [], draft(), device_fields=["inter_read_ms"])
        data["device"]["evidence"] = [{"source": "doc", "location": "p. 7"}]
        catalog = normalize(data, True)
        ctx = draft()
        ctx.devices[0].update(read_mode="grouped", inter_read_ms=250)
        self.assertFalse(selection_preview(catalog, [], ctx)["preview"]["device_changes"])
        only = selection_preview(catalog, [], ctx, device_fields=["inter_read_ms"])["preview"]
        self.assertEqual(only["device_changes"], {"inter_read_ms": 0})
        self.assertEqual(only["capacity_after"]["configuration_bytes"], 318)
        self.assertEqual(ctx.devices[0]["inter_read_ms"], 250)
        preview = selection_preview(catalog, ["read-0"], ctx, device_fields=["read_mode"])["preview"]
        self.assertEqual(preview["device_changes"], {"read_mode": "individual"})
        op = preview["additions"][0]["operation"]
        self.assertEqual((op["scale"], op["offset"]), (-1, 1))
        self.assertNotIn("type", op)
        self.assertEqual(catalog["entries"][1]["issue"], "bit_conversion")

    def test_review_only_updates_requested_device_settings_and_preserves_original_evidence(self):
        initial = source([row(1)])
        initial["sources"]["doc"] = "https://example.test/first"
        initial["device"].update(read_mode="grouped", inter_read_ms=250, slave_id=7,
                                 evidence=[{"source": "doc", "location": "p. 7"}])
        catalog = normalize(initial, False)
        response = source()
        response["sources"]["doc"] = "https://example.test/second"
        response["device"].update(read_mode="individual", inter_read_ms=0, slave_id=99,
                                  evidence=[{"source": "doc", "location": "p. 9"}])
        response["review_scope"] = {"existing_keys": [], "allow_new": False, "device_fields": ["inter_read_ms"]}
        result = merge_review(catalog, normalize(response, False, review=True))
        self.assertEqual(result["entries"], catalog["entries"])
        self.assertEqual(result["device"]["read_mode"], "grouped")
        self.assertEqual(result["device"]["slave_id"], 7)
        self.assertEqual(result["device"]["inter_read_ms"], 0)
        self.assertEqual(catalog["device"]["inter_read_ms"], 250)
        self.assertEqual([result["sources"][e["source"]] for e in result["device"]["evidence"]],
                         ["https://example.test/first", "https://example.test/second"])
        self.assertFalse(selection_preview(result, [], draft())["preview"]["device_changes"])
        response["device"].pop("evidence")
        with self.assertRaisesRegex(AnalysisError, "catalog_review_conflict"):
            merge_review(catalog, normalize(response, False, review=True))

    def test_languages_apply_to_extraction_and_review_without_changing_protocol_identifiers(self):
        for locale, language in (("es","Spanish (Spain)"),("en","English"),("ca","Catalan"),
                                 ("ca-valencia","Valencian"),("eu","Basque"),("gl","Galician"),("oc-aranes","Aranese")):
            for existing in (None, normalize(source(), True)):
                data = request_payload("model", "Meter", b"PDF", catalog=existing, instruction="Test", locale=locale)
                self.assertIn(language, data["instructions"])
                if locale != "es":
                    self.assertNotIn("Spanish", data["instructions"])
                self.assertIn("read_mode", data["text"]["format"]["schema"]["$defs"]["Device"]["properties"])

    def test_api_allows_only_documented_settings_and_local_presentations(self):
        import assistant_api as api
        from assistant_emulator import application
        from fastapi.testclient import TestClient

        data = source([row(7)], [row(3, True)])
        data["device"].update(inter_read_ms=100, evidence=data["reads"][0]["evidence"])
        stored = {"direct_catalog": normalize(data, True), "device_key": "here", "draft_id": "draft", "revision": 3}
        ctx = draft()
        ctx.devices[0].update(read_mode="grouped", inter_read_ms=250)
        ctx.devices[0]["writes"].append({"function": "write_single_register", "count": 1, "type": "int16",
                                         "id": "test", "name": "Local", "address": 3})
        control = {"kind": "action", "value": 1, "read_ids": ["r_7"]}
        body = {"draft": ctx.model_dump(), "selected": ["write-0", "read-0"], "catalog_revision": 3,
                "controls": {"write-0": control}, "update_presentations": ["write-0"], "device_fields": ["inter_read_ms"]}
        url = "/api/ai/catalogs/example/preview"
        with patch.object(api, "sessions") as store, patch.object(api.provider, "active") as request_provider, \
                TestClient(application()) as client:
            store.return_value.direct_result.return_value = stored
            result = client.post(url, json=body)
            self.assertEqual(result.status_code, 200, result.text)
            preview = result.json()["preview"]
            self.assertEqual(preview["updates"], [{"id": "test", "candidate_id": "write-0", "ui": control}])
            self.assertEqual(preview["device_changes"], {"inter_read_ms": 100})
            self.assertEqual(preview["additions"][0]["kind"], "read")
            for change in ({"device_fields": ["read_mode"]}, {"device_fields": ["slave_id"]},
                           {"controls": {"write-0": {**control, "address": 12}}}, {"update_presentations": ["read-0"]}):
                self.assertEqual(client.post(url, json={**body, **change}).status_code, 422)
            self.assertEqual(client.post(url, json={**body, "catalog_revision": 1}).status_code, 409)
            self.assertEqual(client.post("/api/ai/catalogs", json={"locale":"other", "draft_id":"draft",
                                                                  "device_key":"here", "model":"X"}).status_code, 422)
            request_provider.assert_not_called()

    def test_existing_catalog_survives_restart_and_retired_rows_stay_private(self):
        from assistant_sessions import SessionError, Sessions

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sessions.db"
            # La tabla y el documento reproducen una sesión V3 guardada antes de la retirada.
            now = time.time()
            stored = {"id": "v3", "phase": "catalog", "status": "ready", "revision": 3, "run": None,
                      "identity": {"model": "Meter"}, "draft_id": "draft", "device_key": "here",
                      "events": [], "sources": [], "candidates": [], "error": None,
                      "direct_catalog": {"coordinates_checked": True, "entries": [{"key": "read-0"}]}}
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, owner TEXT NOT NULL, updated REAL NOT NULL, payload TEXT NOT NULL, manual BLOB)")
                for i in range(8):
                    retired = {**stored, "id": f"old-{i}", "phase": "extract", "status": "running"}
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (retired["id"], "owner", now, json.dumps(retired), None))
                db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", ("v3", "owner", now, json.dumps(stored), b"%PDF-saved"))
            from assistant_identity import issuer_prefix, principal
            issuer = "https://identity.example/realms/test"
            owner = principal(issuer, "owner")
            with patch("assistant_identity.original_prefix", return_value=issuer_prefix(issuer)):
                store = Sessions(path)
            self.assertEqual(store.direct_result("v3", owner), stored)
            self.assertEqual(store.catalog_manual("v3", owner), b"%PDF-saved")
            with self.assertRaisesRegex(SessionError, "session_not_found"):
                store.read("old-1", owner)
            with self.assertRaisesRegex(SessionError, "session_not_found"):
                store.direct_result("v3", principal(issuer, "someone-else"))
            self.assertEqual(store.create(owner, "Meter", None, "draft", "here")["phase"], "catalog")

    def test_review_request_recovers_original_pdf_and_preserves_result_on_failure(self):
        import assistant_api as api
        from assistant_emulator import application, sample_manual
        from assistant_sessions import Sessions, SessionError
        from fastapi.testclient import TestClient
        manual=sample_manual()
        requests=[]
        def provider(base,key,payload,**options):
            requests.append(payload)
            if len(requests)==2:
                return {"status":"incomplete"}
            wire=source([row(12,previous_key="read-0")] if len(requests)>1 else [row(3)])
            if len(requests)>1:
                wire["review_scope"]={"existing_keys":["read-0"],"allow_new":False}
            return {"status":"completed","output_text":json.dumps(wire)}
        def finish(client,url):
            for _ in range(100):
                state=client.get(url).json()
                if state["status"] not in ("queued","running"):
                    return state
                time.sleep(.02)
            self.fail("La revisión no terminó")
        with tempfile.TemporaryDirectory() as folder, patch.object(api,"_store",Sessions(Path(folder)/"db")), \
             patch.object(api.provider,"active",return_value=({"model":"test","base_url":"https://api.openai.com/v1"},"fixture")), \
             patch.object(api.direct_catalog,"post_responses",side_effect=provider), \
             TestClient(application()) as client:
            start=client.post("/api/ai/catalogs",json={"draft_id":"draft","device_key":"here","locale":"gl","pdf":base64.b64encode(manual).decode()})
            self.assertEqual(start.status_code,202)
            state=start.json();sid=state["id"];url="/api/ai/catalogs/"+sid
            ready=finish(client,url)
            before=client.get(url+"/result").json()
            self.assertIn("Galician", requests[0]["instructions"])
            self.assertEqual(client.post(url+"/review",json={"revision":ready["revision"],"instruction":"   "}).status_code,422)
            self.assertEqual(client.post(url+"/review",json={"revision":ready["revision"],"instruction":"Revisa el registro."}).status_code,202)
            failed=finish(client,url)
            self.assertTrue(failed["is_review"])
            self.assertEqual(failed["error"],"catalog_incomplete")
            self.assertEqual(client.get(url+"/result").json()["entries"],before["entries"])
            self.assertEqual(client.post(url+"/review",json={"revision":ready["revision"],"instruction":"Otra vez"}).status_code,409)
            self.assertEqual(client.post(url+"/review",json={"revision":failed["revision"],"locale":"eu","instruction":"Revisa el registro."}).status_code,202)
            done=finish(client,url)
            self.assertIn("Basque", requests[-1]["instructions"])
            self.assertEqual(done["status"],"ready")
            row_after,=client.get(url+"/result").json()["entries"]
            self.assertEqual((row_after["key"],row_after["address"]),("read-0",12))
            payload={"draft":draft().model_dump(),"selected":["read-0"],"catalog_revision":before["revision"]}
            self.assertEqual(client.post(url+"/preview",json=payload).status_code,409)
            with self.assertRaises(SessionError):
                api.sessions().direct_result(sid,"another-user")
            self.assertEqual(len(requests),3)
            for query in requests[1:]:
                blocks=query["input"][0]["content"]
                self.assertEqual(base64.b64decode(blocks[1]["file_data"].split(",")[1]),manual)

    def test_review_preserves_row_keys_and_drafts_while_merging_documented_changes(self):
        original=source([row(7),row(8)], [row(71,True)])
        original["sources"]["doc"]="https://example.org/old"
        original["pending"]=[{"name":"Alarma","reason":"Falta la tabla","missing_fields":["address"],"evidence":[]}]
        catalog=normalize(original,False)
        saved=deepcopy(catalog)
        response=source([row(80,id="changed",scale=0.1,previous_key="read-1")],
                        [row(70,True,previous_key="pending-0",ui={"kind":"number","read_ids":["changed"]})])
        response["review_scope"]={"existing_keys":["read-1","pending-0"],"allow_new":True}
        response["sources"]["doc"]="https://example.org/new"
        combined=merge_review(catalog,normalize(response,False,review=True))
        self.assertEqual(catalog,saved)
        rows={r["key"]:r for r in combined["entries"]}
        self.assertEqual(rows["read-0"],catalog["entries"][0])
        self.assertEqual((rows["read-1"]["id"],rows["read-1"]["address"],rows["read-1"]["review_state"]),("r_8",80,"updated"))
        self.assertEqual((rows["write-1"]["review_state"],rows["write-1"]["ui"]["read_ids"]),("added",["r_8"]))
        self.assertEqual(combined["pending"],[])
        self.assertEqual([combined["sources"][rows[k]["evidence"][0]["source"]] for k in ("read-0","read-1")],
                         ["https://example.org/old","https://example.org/new"])
        selected=selection_preview(combined,["read-1","write-0"],draft())["preview"]
        self.assertEqual([r["operation"]["address"] for r in selected["additions"]],[80,71])
        response["reads"][0]["previous_key"]="read-missing"
        with self.assertRaisesRegex(AnalysisError,"catalog_review_conflict"):
            merge_review(catalog,normalize(response,False,review=True))
        self.assertEqual(catalog,saved)

    def test_review_uses_original_input_and_keeps_unconfirmed_changes_pending(self):
        catalog=normalize(source([row(16)]),True)
        for raw in (None,b"%PDF-1.4 original"):
            calls=[]
            def transport(base,key,payload,**options):
                calls.append(payload)
                response=source()
                response["review_scope"]={"existing_keys":["read-0"],"allow_new":False}
                response["pending"]=[{"name":"Escala","previous_key":"read-0","reason":"El manual no da otra escala.",
                                      "missing_fields":["scale"],"evidence":[]}]
                return {"status":"completed","output_text":json.dumps(response)}
            result=extract({"model":"test","base_url":"https://api.openai.com/v1"},"fixture","Meter",raw,lambda *_:None,
                           transport,catalog=catalog,instruction="Comprueba la escala")["direct_catalog"]
            payload,=calls
            self.assertEqual(payload["text"]["format"]["name"],"modbus_catalog_review")
            self.assertIs(payload["text"]["format"]["strict"],True)
            self.assertEqual("tools" in payload,not raw)
            content=payload["input"][0]["content"]
            self.assertEqual(content[0]["text"],"Comprueba la escala")
            schema=payload["text"]["format"]["schema"]
            self.assertEqual(next(iter(schema["properties"])),"review_scope")
            if raw:
                self.assertEqual(base64.b64decode(content[1]["file_data"].split(",")[1]),raw)
            prompt=json.loads(content[-1]["text"])
            self.assertEqual(prompt["instruction"],"Comprueba la escala")
            self.assertEqual(prompt["current_catalog"]["operations"][0][0],"read-0")
            self.assertEqual(result["entries"],catalog["entries"])
            self.assertEqual(result["review_pending"],1)
            self.assertEqual(result["pending"][0]["reason"],"El manual no da otra escala.")

    def test_review_ignores_operations_outside_the_requested_scope(self):
        catalog=normalize(source([row(2),row(7)],[row(9,True)]),True)
        response=source([row(12,previous_key="read-0"),row(7,previous_key="read-1",description="Otra redacción"),
                         row(18,previous_key=None)],[row(19,True,previous_key="write-0")])
        response["review_scope"]={"existing_keys":["read-0"],"allow_new":False}
        revised=merge_review(catalog,normalize(response,True,review=True))
        self.assertEqual([r["address"] for r in revised["entries"]],[12,7,9])
        self.assertEqual(revised["entries"][1:],catalog["entries"][1:])
        response["reads"]=response["reads"][1:]
        with self.assertRaisesRegex(AnalysisError,"catalog_review_conflict"):
            merge_review(catalog,normalize(response,True,review=True))

    def test_one_call_by_name_or_original_pdf(self):
        config = {"model": "model", "base_url": "https://api.openai.com/v1"}
        for file in [None, b"%PDF-1.4\noriginal"]:
            calls = []
            def provider(base, key, payload, **opts):
                calls.append(payload)
                opts["on_event"]({"type": "response.created"})
                return {"status": "completed", "output_text": json.dumps(source())}
            extract(config, "fixture", "Meter" if not file else "", file, lambda *_: None, provider)
            self.assertEqual(len(calls), 1)
            payload = calls[0]
            self.assertEqual(payload["text"]["format"]["type"], "json_schema")
            self.assertTrue(payload["text"]["format"]["strict"])
            schema = payload["text"]["format"]["schema"]
            for obj in (schema, *schema["$defs"].values()):
                self.assertFalse(obj["additionalProperties"])
                self.assertEqual(set(obj["required"]), set(obj["properties"]))
            self.assertEqual(payload["store"], False)
            if file:
                self.assertNotIn("tools", payload)
                self.assertEqual(schema["$defs"]["SourceRef"]["properties"]["url"]["enum"], ["attachment:manual.pdf"])
                attachment = payload["input"][0]["content"][1]
                self.assertEqual(base64.b64decode(attachment["file_data"].split(",")[1]), file)
            else:
                self.assertEqual(payload["tools"], [{"type": "web_search"}])
                self.assertEqual(schema["$defs"]["SourceRef"]["properties"]["url"]["pattern"], "^https?://")
                self.assertNotIn("attachment:manual.pdf", json.dumps(payload))
        self.assertNotIn("maxItems", json.dumps(request_payload("model", "Meter", None)))

    def test_stream_counts_only_complete_top_level_entries(self):
        a = Activity(lambda *args: None)
        doc = source([row(0, name='comillas "{ y }"'), row(1)], [row(2, True)])
        for c in json.dumps(doc):
            a.delta(c)
        self.assertEqual((a.reads, a.writes), (2, 1))

    def test_final_message_and_structured_references(self):
        wire = source([row(16, reference="0x10")])
        wire["sources"] = [{"id": "doc", "url": "attachment:manual.pdf"}]
        rule = wire["address_rules"]["map"]
        wire["address_rules"] = [{"id": "map", **rule}]
        def message(phase, text):
            return {"type":"message","phase":phase,"content":[{"type":"output_text","text":text}]}
        def provider(*args, **opts):
            return {"status":"completed","output":[message("commentary","Consultando el manual."),
                                                   message("final_answer",json.dumps(wire))]}
        result = extract({"model":"test","base_url":"https://api.openai.com/v1"}, "fixture",
                         "", b"PDF", lambda *_:None, provider)["direct_catalog"]
        self.assertIsNone(result["entries"][0]["issue"])
        self.assertEqual(result["entries"][0]["address"],16)
        wire["address_rules"].append({"id":"map", **rule, "radix":16})
        with self.assertRaisesRegex(AnalysisError, "catalog_invalid"):
            normalize(wire, True)

    def test_limits_apply_only_to_selected_subset(self):
        items = normalize(source([row(i) for i in range(2720)], [row(i, True) for i in range(20)]), True)
        self.assertEqual(len(items["entries"]), 2740)
        original = draft()
        selected = [f"read-{i}" for i in range(8)] + [f"write-{i}" for i in range(4)]
        result = selection_preview(items, selected, original, ["read-2719", "write-19"])
        self.assertEqual(result["preview"]["issues"], [])
        self.assertEqual(len(result["preview"]["additions"]), 12)
        self.assertEqual(result["unavailable"], {"read-2719": "node_capacity", "write-19": "device_capacity"})
        self.assertEqual(original.devices[0]["reads"], [])
        self.assertEqual(selection_preview(items, ["read-2719"], original)["preview"]["additions"][0]["operation"]["address"], 2719)

    def test_existing_devices_ids_and_byte_budget(self):
        catalog = normalize(source([row(0), row(1)]), True)
        existing = {**row(0), "id": "r_1"}
        ctx = draft([{"key": "other", "name": "Otro", "reads":[existing], "writes":[]},
                     {"key":"here","name":"Equipo","reads":[{**existing,"id":"r_0"}],"writes":[]}])
        saved = deepcopy(ctx.devices)
        result = selection_preview(catalog, ["read-1"], ctx, ["read-0"])
        self.assertEqual(result["unavailable"]["read-0"], "already_present")
        self.assertNotEqual(result["preview"]["additions"][0]["operation"]["id"], "r_1")
        self.assertEqual(ctx.devices, saved)
        ctx.configuration_bytes=4090
        self.assertIn("configuration_size", selection_preview(catalog, ["read-1"], ctx)["preview"]["issues"])

    def test_preserves_all_control_types_and_maps_feedback(self):
        reads = [row(1, id="reference_voltage_from_catalog")]
        controls = [row(1, True, ui={"kind":"number","min":0,"max":16,"step":1,"advanced":True,"confirm":True,"read_ids":[reads[0]["id"]]}),
                    row(2, True, ui={"kind":"select","options":[{"label":"Manual","value":0},{"label":"Auto","value":1}]}),
                    row(3, True, ui={"kind":"action","value":7}),
                    row(4, True, function="write_single_coil", type=None, ui={"kind":"switch","labels":["Bomba"]})]
        catalog = normalize(source(reads,controls), True)
        selected=["write-0","write-1","read-0","write-2","write-3"]
        result=selection_preview(catalog, selected, draft())["preview"]
        self.assertFalse(result["issues"])
        operations=[a["operation"] for a in result["additions"]]
        for op, original in zip(operations[1:],controls):
            for k,v in original["ui"].items():
                self.assertEqual(op["ui"][k], [operations[0]["id"]] if k=="read_ids" else v)
        separate=selection_preview(catalog, ["write-0"], draft())["preview"]
        self.assertIn("feedback_unselected",separate["warnings"])
        self.assertNotIn("read_ids",separate["additions"][0]["operation"]["ui"])

    def test_keeps_documentation_when_a_row_cannot_be_imported(self):
        data=source([row(3,unit="°C o °F según la variante"),row(5,count=2,type="float32")],
                    [row(8,True,ui={"kind":"select","options":[{"label":str(x),"value":x} for x in range(9)]})])
        catalog=normalize(data,True)
        self.assertEqual([r["issue"] for r in catalog["entries"]],[None,"operation_shape","presentation_options"])
        self.assertEqual(catalog["entries"][0]["unit_note"],data["reads"][0]["unit"])
        prev=selection_preview(catalog,["read-0"],draft())["preview"]
        self.assertIn("unit_in_catalog",prev["warnings"])
        self.assertNotIn("unit",prev["additions"][0]["operation"])
        data["sources"]["doc"]="javascript:alert(1)"
        self.assertEqual(normalize(data,False)["entries"][0]["issue"],"evidence_missing")

    def test_suggested_defaults_do_not_disable_operator_inputs(self):
        doc=source(writes=[row(1,True,ui={"kind":"number","min":1,"max":9,"value":3,"options":[]}),
                           row(2,True,ui={"kind":"select","value":0,"options":[{"value":0,"label":"Auto"}]}),
                           row(3,True,ui={"kind":"action","value":7})])
        items=normalize(doc,True)
        preview=selection_preview(items,["write-0","write-1","write-2"],draft())["preview"]
        self.assertFalse(preview["issues"])
        controls=[a["operation"]["ui"] for a in preview["additions"]]
        self.assertEqual([c.get("value") for c in controls],[None,None,7])
        self.assertEqual(controls[0]["min"],1)
        self.assertEqual(controls[1]["options"],[{"value":0,"label":"Auto"}])

    def test_incomplete_output_is_never_ready(self):
        self.assertNotIn("maxItems",json.dumps(request_payload("model","Meter",None)))
        def truncated(*args,**kwargs): return {"status":"incomplete","output_text":"{}"}
        with self.assertRaisesRegex(AnalysisError,"catalog_incomplete"):
            extract({"model":"x","base_url":"https://api.openai.com/v1"}, "fixture","Meter",None,lambda *_:None,truncated)

    def test_printed_coordinates_frames_and_numbered_tables(self):
        doc=source([row(0,reference="0x0001",function="read_input_registers",request_hex="01 04 00 01 00 01 60 0A"),
                    row(0,reference="0x0009"),row(40123,reference="40123",address_rule="modicon"),
                    row(2,reference="2",address_rule="ordinal"),row(1,reference="2",address_rule="unknown"),
                    row(3,reference="3",address_rule="ordinal",request_hex="01 04 00 01 00 01 60 0A")])
        for key,convention,quote in [("modicon","modicon","Holding register 4xxxx"),("ordinal","one_based","Register numbering starts at 1"),
                                    ("unknown","one_based","Modbus protocol uses zero-based addresses")]:
            doc["address_rules"][key]={**doc["address_rules"]["map"],"convention":convention,"quote":quote}
        rows=normalize(doc,True)["entries"]
        self.assertEqual([x["address"] for x in rows[:4]],[1,9,122,1])
        self.assertTrue(all(not x["issue"] for x in rows[:4]))
        self.assertEqual([x["issue"] for x in rows[4:]],["address_unconfirmed","address_conflict_manual"])

    def test_mt02a_combined_request_confirms_each_documented_register(self):
        request = "01 03 00 00 00 02 C4 0B"
        doc = source([row(i, request_hex=request) for i in (0, 1)])
        doc["device"]["model"] = "MT-02A"
        catalog = normalize(doc, True)
        self.assertEqual([(r["address"], r["count"], r["issue"]) for r in catalog["entries"]],
                         [(0, 1, None), (1, 1, None)])
        for i in (0, 1):
            preview = selection_preview(catalog, [f"read-{i}"], draft())["preview"]
            self.assertFalse(preview["issues"])
            self.assertEqual(preview["additions"][0]["operation"]["address"], i)

    def test_grouped_request_does_not_override_a_conflict(self):
        request = "01 03 00 00 00 02 C4 0B"
        for item in (row(2), row(1, reference="0"), row(1, function="read_input_registers"),
                     row(1, count=2, type="float32", byte_order="ABCD")):
            item["request_hex"] = request
            with self.subTest(item=item):
                self.assertEqual(normalize(source([item]), True)["entries"][0]["issue"],
                                 "address_conflict_manual")
        item = row(0, reference="1", request_hex=request)
        doc = source([item])
        doc["address_rules"]["map"]["convention"] = "one_based"
        self.assertEqual(normalize(doc, True)["entries"][0]["issue"], "address_unconfirmed")

    def test_grouped_request_requires_valid_frame_and_complete_range(self):
        for address, request in ((0, "01 03 00 00 00 02 C4 00"),
                                 (0, "01 03 00 00 00 7E C5 EA"),
                                 (65535, "01 03 FF FF 00 02 C4 2F")):
            item = row(address, request_hex=request)
            with self.subTest(request=request):
                self.assertEqual(normalize(source([item]), True)["entries"][0]["issue"],
                                 "address_conflict_manual")
        request = "01 03 00 00 00 03 05 CB"
        for address, issue in ((1, None), (2, "address_conflict_manual")):
            item = row(address, count=2, type="float32", byte_order="ABCD", request_hex=request)
            self.assertEqual(normalize(source([item]), True)["entries"][0]["issue"], issue)
        item = row(0, True, function="write_multiple_registers", request_hex="01 10 00 00 00 02 04 00 01 00 02 23 AE")
        self.assertEqual(normalize(source(writes=[item]), True)["entries"][0]["issue"], "address_conflict_manual")

    def test_request_resolves_two_documented_address_columns(self):
        doc=source([row(25, reference="19", address_rule="number", count=2, type="float32", byte_order="CDAB",
                        request_hex="F2 03 00 19 00 02 01 0F")])
        doc["address_rules"]["map"]["radix"]=16
        doc["address_rules"]["number"]={**doc["address_rules"]["map"],"convention":"one_based","radix":10,
                                        "quote":"Register number starts from 1."}
        signal=normalize(doc,True)["entries"][0]
        self.assertEqual((signal["issue"], signal["address"], signal["address_rule"]), (None,25,"map"))
        doc["reads"][0]["address"]=24
        self.assertEqual(normalize(doc,True)["entries"][0]["issue"],"address_conflict_manual")
        self.assertEqual(request_payload("gpt-5.4-mini","model",None)["reasoning"],{"effort":"medium"})
