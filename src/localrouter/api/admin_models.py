"""Admin models: list, download, delete, progress. All routes need an admin session."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, Request

from ..auth import require_admin
from ..builds import HardwareGate, estimate_mb
from ..core.errors import Conflict, Invalid, NotFound, RouterError
from ..core.options import fields_for, get_options, set_options, validate_values
from ..core.records import ModelEntry

router = APIRouter(prefix="/admin")
_log = logging.getLogger("uvicorn.error")


def _downloading(request: Request) -> bool:
    task = getattr(request.app.state, "download", None)
    return task is not None and not task.done()


def _services(request: Request):
    return request.app.state.services


async def _body(request: Request) -> dict:
    raw = await request.body()
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise Invalid("Body must be a JSON object") from None
    if not isinstance(body, dict):
        raise Invalid("Body must be a JSON object")
    return body


def _choice(body: dict) -> tuple[str, str]:
    """The (quant, engine) a download/delete asks for."""
    quant, engine = body.get("quant"), body.get("engine")
    if not isinstance(quant, str) or not quant:
        raise Invalid("Missing quant")
    if not isinstance(engine, str) or not engine:
        raise Invalid("Missing engine")
    return quant, engine


def _entry_build(services, model_name: str, quant: str, engine: str):
    """The (entry, build) the path and body name, or the error that says why not."""
    entry = services.catalog.get(model_name)
    if entry is None:
        raise NotFound(f"No such model: {model_name}")
    try:
        build = entry.build(quant)
    except KeyError:
        raise Invalid(f"{model_name} has no build {quant}") from None
    if engine not in build.engines:
        raise Invalid(f"This build runs on: {', '.join(build.engines)}.")
    return entry, build


@router.get("/models")
async def list_models(request: Request, _admin: None = Depends(require_admin)) -> dict:
    """Every model with its builds, engines, download status, install verdicts, and the hardware probe."""
    services = _services(request)
    gate = services.gate

    machine = await asyncio.to_thread(gate.probe, services.config.models_dir)
    gate = HardwareGate(services.config.models_dir, probe=lambda _: machine)  # one probe for every row

    # One downloaded() call per engine, not per build.
    downloaded_by_engine: dict[str, set[str]] = {}
    for engine, adapter in services.engines.items():
        try:
            downloaded_by_engine[engine] = await adapter.downloaded()
        except Exception:
            downloaded_by_engine[engine] = set()  # an engine that is down shows nothing downloaded

    rows = []
    for name, entry in sorted(services.catalog.items()):
        builds_info = []
        for build in entry.builds:
            need = estimate_mb(build.file_mb, build.requires)
            for engine in build.engines:
                service = build.engines[engine].get("service") if engine == "worker" else None
                has_options = bool(fields_for(engine, slot=entry.slot, service=service))
                verdict = await asyncio.to_thread(gate.check_install, entry, build.quant, engine)
                activate_verdict = await asyncio.to_thread(gate.check_activate, entry, build.quant, engine, [])
                source = entry.source(build.quant, engine)
                builds_info.append({
                    "quant": build.quant,
                    "engine": engine,
                    "estimated_mb": need,
                    "file_mb": build.file_mb,
                    "note": build.note,
                    "install_ok": verdict.ok,
                    "install_reason": verdict.reason,
                    "warning": verdict.warning,
                    "activate_ok": activate_verdict.ok,
                    "activate_reason": activate_verdict.reason,
                    "source": source,
                    "downloaded": source in downloaded_by_engine.get(engine, set()),
                    "has_options": has_options,
                })
        rows.append({
            "name": name,
            "title": entry.title,
            "slot": entry.slot,
            "capabilities": sorted(entry.capabilities),
            "repo": entry.repo,
            "builds": builds_info,
        })

    return {"hardware": machine, "models": rows}


@router.post("/models/{model_name}/download", status_code=202)
async def download_model(request: Request, model_name: str, _admin: None = Depends(require_admin)) -> dict:
    """Start one build's download in the background. 409 when the gate refuses or another one runs."""
    services = _services(request)
    gate = services.gate
    progress_obj = services.progress

    quant, engine = _choice(await _body(request))

    entry, _build = _entry_build(services, model_name, quant, engine)

    verdict = await asyncio.to_thread(gate.check_install, entry, quant, engine)
    if not verdict.ok:
        raise Conflict(verdict.reason)

    adapter = services.engines.get(engine)
    if adapter is None:
        raise Conflict(f"Engine {engine} is not available.")

    # No await between this check and create_task, so two requests cannot both start one.
    if _downloading(request):
        raise Conflict("Another download is running; wait for it to finish.")
    state = request.app.state
    state.download_error = ""

    async def run() -> None:
        try:
            await adapter.download(entry, quant, progress_obj)
        except RouterError as error:
            state.download_error = error.message
        except Exception:
            _log.exception("Download of %s failed", model_name)
            state.download_error = "Download failed; see the router log."
        finally:
            progress_obj.finish()

    state.download = asyncio.create_task(run())
    return {"downloading": entry.source(quant, engine)}


@router.post("/models/{model_name}/delete")
async def delete_model(request: Request, model_name: str, _admin: None = Depends(require_admin)) -> dict:
    """Delete a downloaded build. 409 when a download is running or a slot uses the build."""
    services = _services(request)

    quant, engine = _choice(await _body(request))

    if _downloading(request):
        raise Conflict("A download is running; wait for it to finish.")

    entry, _build = _entry_build(services, model_name, quant, engine)

    # 409 when a saved slot still selects this build as a local backend (2C's slot routes manage that state).
    saved = await asyncio.to_thread(services.store.slots)
    for slot_name, config in saved.items():
        if (config.model == model_name and config.quant == quant and config.engine == engine
                and any(ref.kind == "local" for ref in config.backends)):
            raise Conflict(f"Slot {slot_name} runs this build; clear or change the slot first.")

    adapter = services.engines.get(engine)
    if adapter is None:
        raise Conflict(f"Engine {engine} is not available.")

    await adapter.delete(entry, quant)
    return {"deleted": entry.source(quant, engine)}


def _option_fields(entry: ModelEntry, engine: str) -> tuple[dict, ...]:
    """Use the same eligibility as the build rows, even for models with mixed builds."""
    for build in entry.builds:
        build_options = build.engines.get(engine)
        if build_options is not None:
            fields = fields_for(engine, slot=entry.slot, service=build_options.get("service"))
            if fields:
                return fields
    return ()


@router.get("/models/{model_name}/options")
async def get_model_options(request: Request, model_name: str, _admin: None = Depends(require_admin)) -> dict:
    """Editable per-model engine option fields and their saved values."""
    services = _services(request)
    entry = services.catalog.get(model_name)
    if entry is None:
        raise NotFound(f"No such model: {model_name}")
    engine = request.query_params.get("engine", "")
    if not isinstance(engine, str) or not engine:
        raise Invalid("Missing engine")
    fields = _option_fields(entry, engine)
    values = await asyncio.to_thread(get_options, services.store, model_name, engine) if fields else {}
    return {"fields": fields, "values": values}


@router.put("/models/{model_name}/options")
async def put_model_options(request: Request, model_name: str, _admin: None = Depends(require_admin)) -> dict:
    """Replace per-model engine option values; omitted keys use defaults."""
    services = _services(request)
    entry = services.catalog.get(model_name)
    if entry is None:
        raise NotFound(f"No such model: {model_name}")
    body = await _body(request)
    engine = body.get("engine")
    values = body.get("values")
    if not isinstance(engine, str) or not engine:
        raise Invalid("Missing engine")
    if not isinstance(values, dict):
        raise Invalid("values must be an object")
    fields = _option_fields(entry, engine)
    if not fields:
        raise Invalid("This model and engine have no editable options")
    cleaned = validate_values(fields, values)
    await asyncio.to_thread(set_options, services.store, model_name, engine, cleaned)
    return {"fields": fields, "values": cleaned}


@router.get("/progress")
async def download_progress(request: Request, _admin: None = Depends(require_admin)) -> dict:
    """{active, label, done, total} in bytes (total is null while unknown), plus running and the last error."""
    return {**_services(request).progress.snapshot(), "running": _downloading(request),
            "error": getattr(request.app.state, "download_error", "")}
