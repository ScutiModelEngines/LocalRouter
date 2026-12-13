"""Run Baidu's SGLang server for Unlimited OCR 2 as a child process in this container.

The worker serves the LocalRouter contract on port 8000 and starts the SGLang
server (command and environment from the ``scuti_ocr_sglang`` library) as a
child process on loopback port 10000, supervised and probed over HTTP through
the library's ``SGLang`` client. Each ``/v1/ocr`` request becomes one
``recognize`` call. Weights come from the read-only volume; nothing downloads
at run time. UNTESTED: the old service image was never built and this worker
has never run on a GPU host.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from scuti_ocr_sglang import SGLang, server_command, server_env
from scuti_ocr_sglang.server import ngram_processor
from worker_common import RunRequest, RunResult, Worker, WorkerError

INTERNAL_PORT = 10000
HEALTH_DEADLINE_SECONDS = 240  # under the router's 300 s load timeout; a slow load keeps going, runs stay busy
RESTART_BACKOFF_SECONDS = 5.0

_log = logging.getLogger(__name__)

# Every file of baidu/Unlimited-OCR-2 the SGLang server reads from --model-path:
# the checkpoint, its tokenizer, and the local modules its auto_map and sparse-attention
# code imports. The SGLang wheel and the assets of the repo stay out of the weights.
REQUIRED_FILES = (
    "config.json",
    "generation_config.json",
    "model-00001-of-00002.safetensors",
    "model-00002-of-00002.safetensors",
    "model.safetensors.index.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "modeling_unlimitedocr.py",
    "configuration_deepseek_v2.py",
    "modeling_deepseekv2.py",
    "deepencoder.py",
    "conversation.py",
    "packing_patch.py",
    "dash_attention.py",
    "_sparse_base_impl.py",
    "sparse_gather_triton.py",
    "sparse_gather_e2e_triton.py",
)


def _check_weights(directory: Path) -> None:
    """Every file SGLang reads from --model-path must be on the volume."""
    missing = [name for name in REQUIRED_FILES if not (directory / name).is_file()]
    if missing:
        raise WorkerError(409, "SGLang OCR weights are missing: " + ", ".join(missing))


def _cuda_available() -> tuple[bool, bool]:
    """(CUDA available, torch present) — the GPU gate the worker makes before loading."""
    try:
        import torch

        return bool(torch.cuda.is_available()), True
    except Exception:
        return False, False


class SGLangWorker(Worker):
    """One supervised SGLang child process for Baidu Unlimited OCR 2."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._directory: Path | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._supervisor: asyncio.Task | None = None
        self._ready = False
        self._http = httpx.AsyncClient()
        self._sglang = SGLang(f"http://127.0.0.1:{INTERNAL_PORT}", client=self._http)

    async def load(self, path: str, options: dict[str, Any]) -> None:
        directory = Path(path)
        await asyncio.to_thread(_check_weights, directory)
        has_cuda, has_torch = await asyncio.to_thread(_cuda_available)
        if not has_torch:
            raise WorkerError(503, "The SGLang runtime (torch) is missing from this worker image")
        if not has_cuda:
            raise WorkerError(503, "SGLang OCR needs an NVIDIA GPU with CUDA")
        # The client calls this on each request; its first call imports sglang, so do that off the event loop.
        await asyncio.to_thread(ngram_processor)
        await self._stop_child()
        self._directory = directory
        self._ready = False
        self._process = await asyncio.create_subprocess_exec(
            *server_command(str(directory), python=sys.executable, port=INTERNAL_PORT),
            env={**os.environ, **server_env()},
        )
        self._supervisor = asyncio.create_task(self._supervise())
        # A load can outlive the router's load timeout: then this still succeeds and runs stay busy.
        await self._wait_ready(HEALTH_DEADLINE_SECONDS)
        if self._process is not None and self._process.returncode is not None:
            raise WorkerError(503, "The SGLang server stopped while loading its weights")

    async def unload(self) -> None:
        await self._stop()

    async def run(self, request: RunRequest) -> RunResult:
        if self._process is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/ocr":
            raise WorkerError(422, "SGLang OCR only handles /v1/ocr")
        if len(request.files) != 1 or request.files[0].field != "file":
            raise WorkerError(422, "Send exactly one image part named file")
        if self._process.returncode is not None:
            raise WorkerError(503, "The SGLang server stopped; the worker is restarting it, try again shortly")
        if not self._ready:
            raise WorkerError(503, "The SGLang server is still loading its weights, try again shortly")

        try:
            result = await self._sglang.recognize(request.files[0].data)
        except ValueError as exc:
            raise WorkerError(422, str(exc)) from exc
        except RuntimeError as exc:
            if isinstance(exc.__cause__, httpx.HTTPError):
                self._ready = False
                raise WorkerError(503, "The SGLang server is not reachable") from exc
            _log.exception("The SGLang server rejected the parse call")
            raise WorkerError(502, "The SGLang server rejected the parse call") from exc

        model = self.model or request.model
        reply = json.dumps({"text": result.text, "confidence": None, "model": model}, ensure_ascii=False)
        return RunResult(body=reply.encode("utf-8"), media_type="application/json")

    # --- the child: started by load, probed and restarted by the supervisor, stopped by unload ---

    async def _wait_ready(self, deadline: float) -> bool:
        """Poll the child's /health. A still-loading server at the deadline is not a failure."""
        loop = asyncio.get_running_loop()
        end = loop.time() + deadline
        while not self._ready:
            if self._process is None or self._process.returncode is not None:
                return self._ready
            if loop.time() >= end:
                return self._ready
            await asyncio.sleep(2.0)
            await self._probe_once()
        return self._ready

    async def _probe_once(self) -> None:
        if self._process is None or self._process.returncode is not None:
            self._ready = False
            return
        self._ready = await self._sglang.ready()

    async def _supervise(self) -> None:
        """Keep the child running and ``_ready`` current, like the old service's supervise loop."""
        while True:
            if self._process is not None and self._process.returncode is not None:
                await asyncio.sleep(RESTART_BACKOFF_SECONDS)
                if self._process is not None:  # an unload between the death and the restart
                    await self._start_child()
            await self._probe_once()
            await asyncio.sleep(2.0)

    async def _start_child(self) -> None:
        """Restart the child on the directory load started it with."""
        if self._directory is None:
            return
        self._ready = False
        self._process = await asyncio.create_subprocess_exec(
            *server_command(str(self._directory), python=sys.executable, port=INTERNAL_PORT),
            env={**os.environ, **server_env()},
        )

    async def _stop_child(self) -> None:
        if self._supervisor is not None:
            self._supervisor.cancel()
            try:
                await self._supervisor
            except BaseException:
                pass
            self._supervisor = None
        process, self._process = self._process, None
        self._ready = False
        if process is not None and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 30)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()

    async def _stop(self) -> None:
        await self._stop_child()
        self._directory = None
