"""The Tesseract, PaddleOCR and TEM worker adapters, with fake libraries, and the TEM catalog entry."""

import asyncio
import json
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

ROOT = Path(__file__).parents[1]
NAMES = {"tesseract": ("ocr", "Tesseract"), "paddle": ("ocr", "PaddleOcr"), "tem": ("img", "Tem")}
sys.path += [str(ROOT / "workers" / name / "src") for name in ("common", *NAMES)]
for name, (group, cls) in NAMES.items():
    library = f"scuti_{group}_{name}"
    setattr(sys.modules.setdefault(library, ModuleType(library)), cls, None)

from worker_common import RunFile, RunRequest, WorkerError  # noqa: E402


class Fake:
    load_error = run_error = None
    unloaded = False

    async def load(self, *args, **kwargs):
        if self.load_error:
            raise self.load_error
        self.loaded = (args, kwargs)
        return self

    async def _answer(self, result, args, kwargs):
        if self.run_error:
            raise self.run_error
        self.call = (args, kwargs)
        return result

    async def recognize(self, *args, **kwargs):
        return await self._answer(NS(text="hi", confidence=90.0), args, kwargs)

    async def generate(self, *args, **kwargs):
        return await self._answer([b"png"], args, kwargs)

    async def unload(self):
        self.unloaded = True


def make(name, cls, monkeypatch):
    module = import_module(f"{name}_worker.worker")
    fake = Fake()
    monkeypatch.setattr(module, NAMES[name][1], fake)
    return getattr(module, cls)(), fake


def ocr(worker, data=b"x", field="file"):
    files = (RunFile(field, "a.png", "image/png", data),)
    return asyncio.run(worker.run(RunRequest(route="/v1/ocr", model="m", files=files)))


def image(worker, **body):
    return asyncio.run(worker.run(RunRequest(route="/v1/images/generations", model="m", json=body)))


def status(call):
    with pytest.raises(WorkerError) as caught:
        call()
    return caught.value.status


def check_errors(worker, fake, path, options, call):
    """Both halves of the error mapping, then nothing loaded after unload."""
    for error, code in ((ValueError("bad"), 422), (RuntimeError("/secret/path"), 502)):
        fake.run_error = error
        with pytest.raises(WorkerError) as caught:
            call()
        assert caught.value.status == code and "secret" not in caught.value.message
    for error, code in ((ValueError(), 422), (FileNotFoundError(), 409), (RuntimeError(), 503)):
        fake.load_error = error
        assert status(lambda: asyncio.run(worker.load(path, options))) == code
    asyncio.run(worker.unload())
    assert status(call) == 503


@pytest.mark.parametrize("name,cls,build", [("tesseract", "TesseractWorker", "fast"),
                                            ("paddle", "PaddleOCRWorker", "ppocrv5-cpu")])
def test_ocr_workers(monkeypatch, name, cls, build):
    worker, fake = make(name, cls, monkeypatch)
    path = f"/models/{name}/{build}"
    asyncio.run(worker.load(path, {"quant": build}))
    assert fake.loaded == ((Path(f"/models/{name}"), build), {})
    assert json.loads(ocr(worker).body) == {"text": "hi", "confidence": 90.0, "model": "m"}
    assert status(lambda: ocr(worker, field="image")) == 422
    assert status(lambda: ocr(worker, data=bytes(10 * 1024 * 1024 + 1))) == 413
    if name == "paddle":
        assert status(lambda: asyncio.run(worker.load(path, {"quant": "paddleocr-vl"}))) == 503
    check_errors(worker, fake, path, {"quant": build}, lambda: ocr(worker))
    assert fake.unloaded is (name == "paddle")


def test_tem(monkeypatch):
    worker, fake = make("tem", "TemWorker", monkeypatch)
    asyncio.run(worker.load("/models/tem", {"quant": "ema"}))
    assert fake.loaded == (("/models/tem",), {"build": "ema"})
    assert json.loads(image(worker, prompt="207").body)["data"] == [{"b64_json": "cG5n"}]
    assert fake.call == (("207",), {"n": 1})
    for body in ({"response_format": "url"}, {"size": "512x512"}):
        assert status(lambda: image(worker, prompt="207", **body)) == 422
    assert status(lambda: asyncio.run(worker.load("/models/tem", {"quant": "raw"}))) == 422
    check_errors(worker, fake, "/models/tem", {}, lambda: image(worker, prompt="207"))
    assert fake.unloaded


def test_tem_catalog_downloads_the_model_code():
    entry = json.loads((ROOT / "configs" / "models" / "tem.json").read_text("utf-8"))
    files = entry["builds"][0]["engines"]["worker"]["files"].split(",")
    assert "code/tem.py" in [item.partition("=")[0] for item in files]
