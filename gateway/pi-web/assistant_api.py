"""API del asistente documental de GUI V2. El resultado pertenece al borrador."""
import asyncio
import assistant_catalog_v3 as direct_catalog
import base64
import binascii
import logging
import os
import sqlite3
import subprocess
import threading
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from pydantic import Field, SecretStr, ValidationError

from ai_settings import (AiSettingsError, ProviderRuntime, provider_environment, runtime_provider,
                         save_container_provider, security_state, uses_container_provider_storage,
                         validate_config)
from assistant_contract import Draft, Model
from assistant_identity import AssistantAccess, principal
from assistant_sessions import ACTIVE, SessionError, Sessions
from modbus_ai_provider import ProviderCallError, test_provider_connection

LOG = logging.getLogger("modulinkr.web.assistant")

MAX_FILE = 10 * 1024 * 1024
SET_AI_SH = Path("/usr/local/libexec/modulinkr-web/set_ai.sh")


class AssistantRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle_errors(request):
            try:
                response = await handler(request)
            except sqlite3.Error:
                code = "chat_data_unavailable" if request.url.path.startswith("/api/ai/chat/") else "analysis_failed"
                response = JSONResponse({"detail": code}, status_code=503)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid_input"}, status_code=422)
            except SessionError as exc:
                response = JSONResponse({"detail": exc.code}, status_code=exc.status)
            response.headers["Cache-Control"] = "no-store"
            return response
        return handle_errors


def read_body(model, maximum=96 * 1024):
    async def parse(request: Request):
        chunks = bytearray()
        async for block in request.stream():
            if len(chunks) + len(block) > maximum:
                raise HTTPException(413, "input_limit")
            chunks.extend(block)
        try:
            return model.model_validate_json(chunks)
        except ValidationError:
            raise HTTPException(422, "invalid_input") from None

    return Depends(parse)


router = APIRouter(prefix="/api/ai", route_class=AssistantRoute)
_store = None
_store_lock = threading.Lock()


def session_path():
    return _store.path if _store is not None else Path(os.environ.get("MODULINKR_AI_SESSION_DB", "/var/lib/modulinkr-ai/sessions.sqlite3"))


def sessions():
    global _store
    with _store_lock:
        if _store is None:
            _store = Sessions(session_path())
        return _store


async def cleanup_sessions():
    while True:
        path = session_path()
        if _store is not None or path.is_file():
            try:
                await asyncio.to_thread(lambda: sessions().purge())
            except (OSError, sqlite3.Error, ValueError) as exc:
                LOG.warning("Assistant session cleanup failed (%s)", type(exc).__name__)
        await asyncio.sleep(300)


class ProviderForm(Model):
    provider: Literal["openai", "openrouter", "anthropic", "gemini", "openai_compatible"]
    model: str = Field(max_length=160)
    base_url: str = Field(max_length=2048)
    api_key: SecretStr | None = None


class Provider:
    def __init__(self, state=None):
        self.state = state if state is not None else ProviderRuntime()

    def status(self):
        config, key, verified = self.state.snapshot()
        return {**config, "credential_configured": bool(key), "connection_tested": verified,
                "available": bool(key and verified and security_state()["security_ready"])}

    def active(self):
        config, key, verified = self.state.snapshot()
        security = security_state()
        if not (key and verified and security["security_ready"]):
            raise SessionError("provider_unavailable", 409)
        return {**config, "allow_loopback": security["security_mode"] == "development"}, key

    def persist(self, config, key):
        values = provider_environment(config, key)
        try:
            if uses_container_provider_storage():
                save_container_provider(values)
                return
            lines = [f"{name}={value}" for name, value in values.items()]
            subprocess.run(["sudo", "-n", str(SET_AI_SH)], input="\n".join(lines) + "\n",
                           text=True, timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        except (OSError, subprocess.SubprocessError):
            raise SessionError("provider_save_failed", 502) from None

    def configure(self, form):
        security = security_state()
        if not security["security_ready"]:
            raise SessionError("provider_security_required", 403)
        lock = self.state.operation_lock
        if not lock.acquire(blocking=False):
            raise SessionError("analysis_busy")
        try:
            raw = form.model_dump(include={"provider", "base_url", "model"})
            raw["api_key"] = form.api_key.get_secret_value() if form.api_key else ""
            try:
                config = validate_config(raw, allow_local_http=security["security_mode"] == "development")
            except AiSettingsError:
                raise SessionError("invalid_provider", 422) from None
            supplied = config.pop("api_key")
            saved_config, saved_key, _ = self.state.snapshot()
            same_destination = all(config[k] == saved_config.get(k) for k in ("provider", "base_url"))
            key = supplied or (saved_key if same_destination else "")
            if not key:
                raise SessionError("provider_key_required", 422)
            try:
                test_provider_connection(config, key, security_mode=security["security_mode"])
            except ProviderCallError:
                raise SessionError("provider_check_failed", 502) from None
            self.persist(config, key)
            self.state.update(config, key)
            return self.status()
        finally:
            lock.release()


provider = Provider(runtime_provider)


def owner(request):
    subject = getattr(request.state, "identity_subject", None)
    if not subject:
        raise HTTPException(401, "identity_session_required")
    return subject


def personal(request):
    subject = owner(request)
    access = getattr(request.state, "ai_access", None)
    if (access is None or access.owner[0] != subject or access.closed
            or access.issuer != getattr(request.state, "identity_issuer", access.issuer)):
        raise HTTPException(401, "identity_session_required")
    return access


def catalog_owner(request):
    return principal(getattr(request.state, "identity_issuer", None), owner(request))


def effective_status():
    settings = provider.status()
    return {key: settings[key] for key in ("available", "provider", "model")}


class Revision(Model):
    revision: int = Field(ge=1)


@router.get("/provider", operation_id="readProvider")
def read_provider(request: Request, response: Response):
    owner(request)
    response.headers["Cache-Control"] = "no-store"
    return provider.status()


@router.get("/provider/me", operation_id="readProviderAccess")
def read_access(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    personal(request)
    return {**effective_status(), "can_configure": request.state.ai_can_configure}


@router.get("/status", operation_id="readAssistantStatus")
def status(request: Request, response: Response):
    owner(request)
    response.headers["Cache-Control"] = "no-store"
    return effective_status()


def change_provider(operation, *args):
    lock = sessions().worker
    if not lock.acquire(False):
        raise SessionError("analysis_busy")
    try:
        return operation(*args)
    finally:
        lock.release()


@router.post("/provider", operation_id="configureProvider")
def configure(request: Request, body: ProviderForm = read_body(ProviderForm)):
    owner(request)
    return change_provider(provider.configure, body)


def decode_manual(encoded):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise SessionError("unreadable_document", 422) from None
    if len(raw) > MAX_FILE:
        raise SessionError("document_too_large", 422)
    if not raw[:1024].lstrip().lower().startswith(b"%pdf-"):
        raise SessionError("unsupported_document", 422)
    return raw


class CatalogInput(Model):
    draft_id: str = Field(min_length=1, max_length=120)
    device_key: str = Field(min_length=1, max_length=100)
    model: str = Field(default="", max_length=160)
    filename: str = Field(default="", max_length=180)
    pdf: str = Field(default="", max_length=(MAX_FILE + 2) // 3 * 4)
    locale: direct_catalog.Locale = "es"


class CatalogSelection(Model):
    draft: Draft
    selected: list[str] = Field(max_length=24)
    inspect: list[str] = Field(default_factory=list, max_length=32)
    catalog_revision: int | None = Field(default=None, ge=1)
    controls: dict[str, direct_catalog.Presentation] = Field(default_factory=dict, max_length=56)
    update_presentations: list[str] = Field(default_factory=list, max_length=4)
    device_fields: list[direct_catalog.DeviceField] = Field(default_factory=list, max_length=2)


class CatalogReview(Revision):
    instruction: str = Field(min_length=1)
    locale: direct_catalog.Locale = "es"


def catalog_status(doc):
    if doc["phase"] not in ("catalog", "catalog_review"):
        raise SessionError("session_not_found", 404)
    started = doc.get("catalog_started", doc["events"][0]["at"])
    # Una consulta del visor puede abarcar varios hitos y muchas actualizaciones del mismo recuento.
    latest = None
    milestones = {}
    for entry in doc["events"]:
        code = entry["code"]
        if entry["at"] < started or code not in {
                "sending_name", "sending_pdf", "processing", "searching", "opening", "receiving"}:
            continue
        latest = entry
        if code in milestones:
            del milestones[code]
        milestones[code] = {"code": code}
        if code == "opening":
            milestones[code]["domain"] = entry["details"].get("domain", "")
    return {**{k: doc[k] for k in ("id", "status", "revision", "draft_id", "device_key", "error")},
            "started": started, "is_review": doc["phase"] == "catalog_review",
            "activity": latest, "milestones": list(milestones.values())[:-1]}


@router.post("/catalogs", operation_id="extractModbusCatalog", status_code=202)
def create_catalog(request: Request, body: CatalogInput = read_body(CatalogInput, (MAX_FILE + 2) // 3 * 4 + 4096)):
    subject = catalog_owner(request)
    config, key = provider.active()
    name = body.model.strip()
    raw = None
    if body.pdf:
        raw = decode_manual(body.pdf)
    if not name and raw is None:
        raise SessionError("model_required", 422)
    store = sessions()
    with store.lock:
        if getattr(getattr(request.state, "ai_access", None), "closed", False):
            raise HTTPException(401, "identity_session_required")
        session = store.create(subject, name, raw, body.draft_id, body.device_key)
    def run(_snapshot, notify):
        return direct_catalog.extract(config, key, name, raw, notify, locale=body.locale)
    try:
        return catalog_status(store.start(session["id"], subject, session["revision"], "catalog", run))
    except SessionError:
        store.discard(session["id"], subject, session["revision"])
        raise


@router.get("/catalogs/{sid}", operation_id="readModbusCatalogStatus")
def read_catalog_status(sid: str, request: Request):
    return catalog_status(sessions().read(sid, catalog_owner(request)))


@router.get("/catalogs/{sid}/result", operation_id="readModbusCatalog")
def read_catalog(sid: str, request: Request):
    doc = sessions().direct_result(sid, catalog_owner(request))
    return {**doc["direct_catalog"], "revision": doc["revision"]}


@router.post("/catalogs/{sid}/review", operation_id="reviewModbusCatalog", status_code=202)
def review_catalog(sid: str, request: Request, body: CatalogReview = read_body(CatalogReview)):
    subject = catalog_owner(request)
    instruction = body.instruction.strip()
    if not instruction:
        raise SessionError("invalid_input", 422)
    store = sessions()
    config, key = provider.active()
    def run(snapshot, notify):
        previous = store.direct_result(sid, subject)["direct_catalog"]
        name = snapshot["identity"].get("model") or previous["device"]["model"]
        raw = store.catalog_manual(sid, subject)
        return direct_catalog.extract(config, key, name, raw, notify, catalog=previous, instruction=instruction,
                                      locale=body.locale)
    return catalog_status(store.start(sid, subject, body.revision, "catalog_review", run))


@router.post("/catalogs/{sid}/preview", operation_id="previewModbusImport")
def preview_catalog(sid: str, request: Request, body: CatalogSelection = read_body(CatalogSelection)):
    doc = sessions().direct_result(sid, catalog_owner(request))
    if body.catalog_revision is not None and body.catalog_revision != doc["revision"]:
        raise SessionError("session_changed")
    if doc["draft_id"] != body.draft.draft_id or doc["device_key"] != body.draft.device_key:
        raise SessionError("device_changed", 409)
    try:
        return direct_catalog.selection_preview(
            doc["direct_catalog"], body.selected, body.draft, body.inspect,
            controls={k: ui.model_dump(exclude_none=True) for k, ui in body.controls.items()},
            update_presentations=body.update_presentations, device_fields=body.device_fields)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise SessionError("invalid_draft", 422) from None


@router.post("/catalogs/{sid}/discard", operation_id="discardModbusCatalog", status_code=204)
def discard_catalog(sid: str, request: Request, body: Revision = read_body(Revision)):
    subject = catalog_owner(request)
    doc = catalog_status(sessions().read(sid, subject))
    if doc["status"] in ACTIVE:
        raise SessionError("analysis_busy")
    sessions().discard(sid, subject, body.revision)
    return Response(status_code=204)
