"""FastAPI wiring and application lifecycle."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import admin_auth, admin_models, admin_slots, chat_completions, messages, models, responses
from .auth import Sessions, SetupCode
from .builds import HardwareGate
from .catalog import load_catalog
from .config import Config
from .core.errors import RouterError
from .core.interfaces import EngineAdapter
from .core.options import make_options_for
from .engines.llamacpp import LlamaCppEngine
from .engines.ollama import OllamaEngine
from .engines.worker import WorkerEngine
from .progress import Progress
from .routing.dispatcher import Dispatcher
from .routing.slots import SlotService
from .services import Services
from .store.db import Store
from .store.secrets import SecretBox

_log = logging.getLogger("uvicorn.error")


def _startup_storage(config: Config) -> tuple[Store, SetupCode]:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.models_dir.mkdir(parents=True, exist_ok=True)
    box = SecretBox(config.data_dir / "connection.key")
    store = Store(config.data_dir / "localrouter.sqlite3", box)

    if store.setting("ollama_url") is None:
        store.set_setting("ollama_url", config.ollama_url)

    setup_code = SetupCode(store)
    if not store.admin_password_set() and setup_code.value is not None:
        _log.info("LocalRouter first-run setup code: %s", setup_code.value)

    return store, setup_code


def create_app(config: Config | None = None, engines: dict[str, EngineAdapter] | None = None) -> FastAPI:
    config = Config.from_env() if config is None else config
    web_mounted = False

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal web_mounted

        async with httpx.AsyncClient() as client:
            store, setup_code = await asyncio.to_thread(_startup_storage, config)
            catalog = await asyncio.to_thread(load_catalog, config.configs_dir)

            def ollama_url() -> str:
                return store.setting("ollama_url", config.ollama_url)

            ollama_options_for = make_options_for(store)
            worker_options_for = make_options_for(store)

            adapters: dict[str, EngineAdapter] = (
                {
                    "ollama": OllamaEngine(client, ollama_url, ollama_options_for),
                    "llamacpp": LlamaCppEngine(client, config.models_dir),
                    "worker": WorkerEngine(client, config.models_dir, catalog,
                                           lambda service: store.setting(f"worker_url_{service}", ""),
                                           worker_options_for),
                }
                if engines is None
                else engines.copy()
            )
            gate = HardwareGate(config.models_dir)
            slots = SlotService(store, catalog, adapters, gate)
            app.state.services = Services(
                config=config,
                store=store,
                catalog=catalog,
                engines=adapters,
                gate=gate,
                slots=slots,
                dispatcher=Dispatcher(slots, store, catalog, adapters, client),
                progress=Progress(),
                sessions=Sessions(),
                setup_code=setup_code,
                client=client,
            )

            if not web_mounted and await asyncio.to_thread(config.web_dir.is_dir):
                app.mount("/", StaticFiles(directory=config.web_dir, html=True, check_dir=False), name="web")
                web_mounted = True

            restoration = asyncio.create_task(slots.restore())
            try:
                yield
            finally:
                restoration.cancel()
                with suppress(asyncio.CancelledError):
                    await restoration

    app = FastAPI(title="LocalRouter", lifespan=lifespan)

    @app.exception_handler(RouterError)
    async def router_error(request: Request, error: RouterError) -> JSONResponse:
        path = request.url.path
        if path == "/v1/chat/completions":
            body = chat_completions.error_body(error)
        elif path == "/v1/responses":
            body = responses.error_body(error)
        elif path.startswith("/v1/messages"):
            body = messages.error_body(error)
        elif path.startswith("/v1/"):
            body = chat_completions.error_body(error)  # every other API route answers in the OpenAI shape
        else:
            body = {"detail": error.message, "code": error.code}
        return JSONResponse(status_code=error.status, content=body)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    for api in (admin_auth, admin_models, admin_slots, models, chat_completions, responses, messages):
        app.include_router(api.router)

    # Non-chat slot routes: each module owns one route and touches no shared file.
    # A route not written yet does not exist as a module; skip it.
    import importlib
    import importlib.util
    for name in ("embeddings", "rerank", "systemone", "audio_transcriptions", "audio_speech",
                 "ocr", "images_generations", "videos", "music", "text_cleanup"):
        if importlib.util.find_spec(f".api.{name}", __package__) is None:
            continue  # a module that exists but is broken still fails loudly
        app.include_router(importlib.import_module(f".api.{name}", __package__).router)

    return app
