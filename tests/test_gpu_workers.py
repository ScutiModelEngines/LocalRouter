"""The Kitten2, Audio8, Ming3 and SGLang worker adapters, with fake libraries (the real ones need a GPU image)."""

import asyncio
import json
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import httpx
import pytest

WORKERS = Path(__file__).parents[1] / "workers"
sys.path += [str(WORKERS / name / "src") for name in ("common", "kitten2", "audio8", "ming3", "sglang")]
for library, names in {
    "scuti_tts_kitten2": {"Kitten2": None},
    "scuti_tts_audio8": {"Audio8": None},
    "scuti_tts_ming3": {"Ming3": None, "VOICES": ("US_Emma",)},
    "scuti_ocr_sglang": {"SGLang": lambda *a, **k: None, "server_env": lambda: {"A": "1"},
                         "server_command": lambda path, **k: ["serve", path]},
    "scuti_ocr_sglang.server": {"ngram_processor": lambda: None},
}.items():
    sys.modules.setdefault(library, ModuleType(library)).__dict__.update(names)

from worker_common import RunFile, RunRequest, WorkerError  # noqa: E402


class Fake:
    load_error = run_error = None
    unloaded = False
    voices = ("Bella",)

    async def load(self, *args):
        if self.load_error:
            raise self.load_error
        self.loaded = args
        return self

    async def synthesize(self, *args, **kwargs):
        if self.run_error:
            raise self.run_error
        self.call = (args, kwargs)
        return b"RIFF"

    async def recognize(self, image):
        if self.run_error:
            raise self.run_error
        return NS(text="hi")

    async def unload(self):
        self.unloaded = True


def speech(worker, files=(), **body):
    request = RunRequest(route="/v1/audio/speech", model="m", json=body, files=files)
    return asyncio.run(worker.run(request))


def status(call):
    with pytest.raises(WorkerError) as caught:
        call()
    return caught.value.status


@pytest.mark.parametrize("name,cls,library,quant,voice", [
    ("kitten2", "Kitten2Worker", "Kitten2", "packed", "Bella"),
    ("audio8", "Audio8Worker", "Audio8", "float32", "none"),
    ("ming3", "Ming3Worker", "Ming3", "packed", "US_Emma"),
])
def test_speech_workers(monkeypatch, name, cls, library, quant, voice):
    module = import_module(f"{name}_worker.worker")
    fake = Fake()
    monkeypatch.setattr(module, library, fake)
    worker = getattr(module, cls)()
    load = lambda: asyncio.run(worker.load("/models/w", {"quant": quant}))  # noqa: E731
    call = lambda: speech(worker, input="hi", voice=voice)  # noqa: E731
    load()
    assert fake.loaded == (("/models/w",) if name == "ming3" else ("/models/w", quant))
    assert (call().body, call().media_type) == (b"RIFF", "audio/wav")
    assert fake.call[0] == ("hi",) and fake.call[1]["voice"] == voice
    assert status(lambda: speech(worker, input="hi", voice="nobody")) == 422
    assert status(lambda: speech(worker, input="hi", voice=voice, response_format="mp3")) == 422
    for error in (ValueError("bad"), RuntimeError("/secret/path")):
        fake.run_error = error
        with pytest.raises(WorkerError) as caught:
            call()
        assert caught.value.status == 422 and "secret" not in caught.value.message
    for error, code in ((FileNotFoundError(), 409), (RuntimeError(), 503)):
        fake.load_error = error
        assert status(load) == code
    asyncio.run(worker.unload())
    assert fake.unloaded and status(call) == 503


def test_kitten2_cloning(monkeypatch):
    module = import_module("kitten2_worker.worker")
    fake = Fake()
    monkeypatch.setattr(module, "Kitten2", fake)
    worker = module.Kitten2Worker()
    asyncio.run(worker.load("/models/w", {"quant": "packed"}))
    clip = (RunFile("reference", "a.wav", "audio/wav", b"clip"),)
    speech(worker, files=clip, input="hi", reference_text="said")
    assert fake.call[1] == {"voice": None, "speed": 1.0, "reference": b"clip", "reference_text": "said"}
    assert status(lambda: speech(worker, files=clip, input="hi")) == 422
    assert status(lambda: speech(worker, files=clip, input="hi", voice="Bella", reference_text="said")) == 422


def test_audio8_cloning(monkeypatch):
    module = import_module("audio8_worker.worker")
    fake = Fake()
    monkeypatch.setattr(module, "Audio8", fake)
    worker = module.Audio8Worker()
    asyncio.run(worker.load("/models/w", {"quant": "float32"}))
    clip = (RunFile("reference", "a.wav", "audio/wav", b"clip"),)
    speech(worker, files=clip, input="hi", reference_text="said")
    assert fake.call[1] == {"voice": None, "speed": 1.0, "reference": b"clip", "reference_text": "said"}
    assert status(lambda: speech(worker, files=clip, input="hi")) == 422
    assert status(lambda: speech(worker, files=clip * 2, input="hi", reference_text="said")) == 422
    assert status(lambda: speech(worker, files=clip, input="hi", voice="none", reference_text="said")) == 422


def test_sglang(monkeypatch):
    module = import_module("sglang_worker.worker")
    worker = module.SGLangWorker()
    worker._sglang = fake = Fake()
    worker._process, worker._ready = NS(returncode=None), True

    def ocr():
        files = (RunFile("file", "a.png", "image/png", b"x"),)
        return asyncio.run(worker.run(RunRequest(route="/v1/ocr", model="m", files=files)))

    assert json.loads(ocr().body) == {"text": "hi", "confidence": None, "model": "m"}
    fake.run_error = ValueError("bad image")
    assert status(ocr) == 422
    fake.run_error = RuntimeError("rejected")
    assert status(ocr) == 502 and worker._ready
    fake.run_error = RuntimeError("gone")
    fake.run_error.__cause__ = httpx.ConnectError("refused")
    assert status(ocr) == 503 and not worker._ready

    started = []

    async def spawn(*command, env):
        started.append((command, env["A"]))

    monkeypatch.setattr(module.asyncio, "create_subprocess_exec", spawn)
    worker._directory = Path("/models/w")
    asyncio.run(worker._start_child())
    assert started == [(("serve", str(Path("/models/w"))), "1")]
