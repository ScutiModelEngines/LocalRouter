"""The Paradee, Moonshine and Piper worker adapters, with fake libraries (the real ones live only in the worker images)."""

import asyncio
import json
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

WORKERS = Path(__file__).parents[1] / "workers"
NAMES = {"paradee": "Paradee", "moonshine": "Moonshine", "piper": "Piper"}
sys.path += [str(WORKERS / name / "src") for name in ("common", *NAMES)]
for name, cls in NAMES.items():
    library = f"scuti_{'stt' if name == 'moonshine' else 'tts'}_{name}"
    setattr(sys.modules.setdefault(library, ModuleType(library)), cls, None)

from worker_common import RunFile, RunRequest, WorkerError  # noqa: E402

TRANSCRIPT = NS(text="hi", language="en", duration=1.5,
                segments=(NS(id=0, start=0.0, end=1.5, text="hi", words=()),))


class Fake:
    load_error = run_error = None
    voices = ("af_heart",)

    async def load(self, *args):
        if self.load_error:
            raise self.load_error
        self.loaded = args
        return self

    async def _answer(self, result, args, kwargs):
        if self.run_error:
            raise self.run_error
        self.call = (args, kwargs)
        return result

    async def synthesize(self, *args, **kwargs):
        return await self._answer(b"RIFF", args, kwargs)

    async def transcribe(self, *args, **kwargs):
        return await self._answer(TRANSCRIPT, args, kwargs)


def make(name, monkeypatch, options):
    module = import_module(f"{name}_worker.worker")
    fake = Fake()
    monkeypatch.setattr(module, NAMES[name], fake)
    return getattr(module, f"{NAMES[name]}Worker")(), fake, options


def speech(worker, **body):
    return asyncio.run(worker.run(RunRequest(route="/v1/audio/speech", model="m", json=body)))


def transcribe(worker, **form):
    files = (RunFile("file", "a.wav", "audio/wav", b"x"),)
    return asyncio.run(worker.run(RunRequest(route="/v1/audio/transcriptions", model="m", form=form, files=files)))


def status(call):
    with pytest.raises(WorkerError) as caught:
        call()
    return caught.value.status


def check_errors(worker, fake, options, call):
    """Both halves of the error mapping, then nothing loaded after unload."""
    for error, code in ((ValueError("bad"), 422), (RuntimeError("/secret/path"), 502)):
        fake.run_error = error
        with pytest.raises(WorkerError) as caught:
            call()
        assert caught.value.status == code and "secret" not in caught.value.message
    for error, code in ((FileNotFoundError(), 409), (RuntimeError(), 503)):
        fake.load_error = error
        assert status(lambda: asyncio.run(worker.load("/models/w", options))) == code
    asyncio.run(worker.unload())
    assert status(call) == 503


def test_paradee(monkeypatch):
    worker, fake, options = make("paradee", monkeypatch, {})
    asyncio.run(worker.load("/models/w", options))
    assert speech(worker, input="hi", voice="af_heart").body == b"RIFF"
    assert fake.call == (("hi",), {"voice": "af_heart", "speed": 1.0})
    for body in ({"input": "hi"}, {"input": "hi", "voice": "nobody"},
                 {"input": "hi", "voice": "af_heart", "response_format": "mp3"}):
        assert status(lambda: speech(worker, **body)) == 422
    check_errors(worker, fake, options, lambda: speech(worker, input="hi", voice="af_heart"))


def test_piper(monkeypatch):
    worker, fake, options = make("piper", monkeypatch, {"quant": "en_US-amy-low"})
    asyncio.run(worker.load("/models/w", options))
    assert fake.loaded == ("/models/w", "en_US-amy-low")
    assert speech(worker, input="hi", voice="default", speed=2).media_type == "audio/wav"
    assert fake.call == (("hi",), {"voice": "default", "speed": 2})
    for body in ({"input": "hi"}, {"input": "hi", "voice": "other"},
                 {"input": "hi", "voice": "default", "response_format": "mp3"}):
        assert status(lambda: speech(worker, **body)) == 422
    assert status(lambda: asyncio.run(worker.load("/models/w", {}))) == 422
    check_errors(worker, fake, options, lambda: speech(worker, input="hi", voice="default"))


def test_moonshine(monkeypatch):
    worker, fake, options = make("moonshine", monkeypatch, {"quant": "base-float"})
    asyncio.run(worker.load("/models/w", options))
    assert fake.loaded == ("/models/w", "base-float")
    asyncio.run(worker.load("/models/x/tiny-float", {}))
    assert fake.loaded == ("/models/x/tiny-float", "tiny-float")
    assert json.loads(transcribe(worker).body) == {"text": "hi", "language": "en", "duration": 1.5}
    assert transcribe(worker, response_format="text").body == b"hi"
    verbose = json.loads(transcribe(worker, response_format="verbose_json").body)
    assert verbose["segments"] == [{"id": 0, "start": 0.0, "end": 1.5, "text": "hi", "words": []}]
    assert status(lambda: transcribe(worker, response_format="srt")) == 422
    check_errors(worker, fake, options, lambda: transcribe(worker))
