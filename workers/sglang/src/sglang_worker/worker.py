"""Run Baidu's SGLang server for Unlimited OCR 2 as a child process in this container.

The worker serves the LocalRouter contract on port 8000 and starts ``python -m
sglang.launch_server`` on loopback port 10000 with the flags and ``SGLANG_UOCR_*``
variables of the old ``OCR_SGLang_Model`` service (its ``src/engine.py``). Each
``/v1/ocr`` request becomes one OpenAI-style chat call: the image as a ``data:`` URL
and Baidu's parse prompt, answered with the parsed text. Weights come from the read-only
volume; nothing downloads at run time. UNTESTED: the old service image was never built
and this worker has never run on a GPU host.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from worker_common import RunFile, RunRequest, RunResult, Worker, WorkerError

INTERNAL_PORT = 10000
SERVED_NAME = "Unlimited-OCR-2"  # --served-model-name; what the chat call's "model" field needs
HEALTH_DEADLINE_SECONDS = 240  # under the router's 300 s load timeout; a slow load keeps going, runs stay busy
RESTART_BACKOFF_SECONDS = 5.0
CHAT_TIMEOUT = httpx.Timeout(280.0, connect=5.0)

# Baidu's parse prompt, copied from the old service's OCR call (its playground body and docs).
PARSE_PROMPT = "<PAGE><image>Multi page parsing."


def _chat_body() -> dict[str, Any]:
    """The OpenAI-style chat body the old service's OCR client sent, with its defaults.

    The defaults are the old service's: its playground body (temperature,
    skip_special_tokens, images_config, custom_params, max_tokens) and its settings
    defaults for the server-side limits."""
    return {
        "model": SERVED_NAME,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": ""}},
                    {"type": "text", "text": PARSE_PROMPT},
                ],
            }
        ],
        "temperature": 0,
        "skip_special_tokens": False,
        "images_config": {"crop_mode": True},
        "custom_params": {
            "ngram_size": 35,
            "window_size": 128,
            "page_token_id": 128827,
            "eos_token_id": 1,
            "max_page_tokens": 20000,
        },
        "max_tokens": 2048,
    }


def server_env() -> dict[str, str]:
    """The SGLANG_UOCR_* variables of Baidu's README, at the old service's defaults."""
    return {
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "SGLANG_UOCR_EANABLE_DOC_LIMIT": "1",  # spelled as in the README
        "SGLANG_UOCR_DOC_GUNDAM_PAGE_WINDOW": "10",
        "SGLANG_UOCR_DOC_BASE_PAGE_WINDOW": "10",
        "SGLANG_UOCR_MAX_PAGE_TOKENS": "20000",
        "SGLANG_OPT_UOCR_SAM_REL_POS_BIAS_MB": "64",
        "SGLANG_UOCR_SHM_WRAP_MODEL_DATA": "1",
        "SGLANG_UOCR_SHM_WRAP_MIN_MB": "1",
        "SGLANG_VLM_CACHE_SIZE_MB": "0",
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    }


def server_command(model_path: str) -> list[str]:
    """``python -m sglang.launch_server`` with the flags of Baidu's README, as the old service ran it."""
    return [
        sys.executable, "-m", "sglang.launch_server",
        "--model-path", model_path, "--served-model-name", SERVED_NAME,
        "--chat-template", "unlimited-ocr", "--tokenizer-backend", "fastokens", "--tokenizer-worker-num", "8",
        "--mem-fraction-static", "0.7", "--max-running-requests", "64", "--max-prefill-tokens", "2048",
        "--enable-custom-logit-processor", "--enable-streaming-session", "--allow-auto-truncate", "--disable-radix-cache",
        "--mm-preprocess-cache-size-mb", "0",
        "--cuda-graph-backend-decode", "full", "--cuda-graph-max-bs-decode", "64",
        "--cuda-graph-backend-prefill", "full", "--cuda-graph-max-bs-prefill", "16384",
        "--cuda-graph-bs-prefill", "1024", "2048",
        "--cuda-graph-config", '{"prefill": {"backend": "full", "full_prefill_max_req": 64}}',
        "--host", "127.0.0.1", "--port", str(INTERNAL_PORT),
    ]


def ngram_processor() -> str | None:
    """Baidu's no-repeat n-gram logit processor, as the SGLang wheel spells it; None when unavailable."""
    try:
        from sglang.srt.sampling.custom_logit_processor import DeepseekOCRNoRepeatNGramLogitProcessor

        return DeepseekOCRNoRepeatNGramLogitProcessor.to_str()
    except Exception:
        return None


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


def _image_media_type(file: RunFile) -> str | None:
    """The media type for the data: URL, sniffed from the bytes themselves."""
    data = file.data
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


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
    """One supervised SGLang child process for Baidu Unlimited OCR 2, the way the old service ran it."""

    slot = "ocr"

    def __init__(self) -> None:
        super().__init__()
        self._directory: Path | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._supervisor: asyncio.Task | None = None
        self._ready = False
        self._processor: str | None = None
        self._http = httpx.AsyncClient()

    async def load(self, path: str, options: dict[str, Any]) -> None:
        directory = Path(path)
        await asyncio.to_thread(_check_weights, directory)
        has_cuda, has_torch = await asyncio.to_thread(_cuda_available)
        if not has_torch:
            raise WorkerError(503, "The SGLang runtime (torch) is missing from this worker image")
        if not has_cuda:
            raise WorkerError(503, "SGLang OCR needs an NVIDIA GPU with CUDA")
        self._processor = await asyncio.to_thread(ngram_processor)
        await self._stop_child()
        self._directory = directory
        self._process = await asyncio.create_subprocess_exec(
            *server_command(str(directory)),
            env={**os.environ, **server_env()},
        )
        self._ready = False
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
        media = _image_media_type(request.files[0])
        if media is None:
            raise WorkerError(422, "Send a valid PNG, JPEG or WebP image")
        if self._process.returncode is not None:
            raise WorkerError(503, "The SGLang server stopped; the worker is restarting it, try again shortly")
        if not self._ready:
            raise WorkerError(503, "The SGLang server is still loading its weights, try again shortly")

        body = _chat_body()
        body["messages"][0]["content"][0]["image_url"]["url"] = (
            f"data:{media};base64,{base64.b64encode(request.files[0].data).decode('ascii')}"
        )
        if self._processor:
            body["custom_logit_processor"] = self._processor

        try:
            response = await self._http.post(
                f"http://127.0.0.1:{INTERNAL_PORT}/v1/chat/completions", json=body, timeout=CHAT_TIMEOUT
            )
        except httpx.HTTPError:
            self._ready = False
            raise WorkerError(503, "The SGLang server is not reachable") from None
        if response.status_code != 200:
            raise WorkerError(502, "The SGLang server rejected the parse call")
        try:
            text = response.json()["choices"][0]["message"]["content"]
            if not isinstance(text, str):
                raise TypeError
        except (ValueError, KeyError, IndexError, TypeError):
            raise WorkerError(502, "The SGLang server answered without a parsed text") from None

        model = self.model or request.model
        reply = json.dumps({"text": text, "confidence": None, "model": model}, ensure_ascii=False)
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
        try:
            self._ready = (
                await self._http.get(f"http://127.0.0.1:{INTERNAL_PORT}/health", timeout=3.0)
            ).status_code == 200
        except httpx.HTTPError:
            self._ready = False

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
            *server_command(str(self._directory)),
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
