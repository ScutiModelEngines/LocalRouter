"""The whisper worker adapter, with a fake scuti_stt_whisper (the real one lives only in the worker image)."""

import asyncio
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

WORKERS = Path(__file__).parents[1] / "workers"
sys.path += [str(WORKERS / "common" / "src"), str(WORKERS / "whisper" / "src")]
sys.modules.setdefault("scuti_stt_whisper", ModuleType("scuti_stt_whisper")).Whisper = None

from whisper_worker import worker as module  # noqa: E402
from worker_common import RunFile, RunRequest, WorkerError  # noqa: E402

WORD = NS(start=0.123, end=0.456, word="hi")
RESULT = NS(text="hi", language="en", duration=1.5,
            segments=(NS(id=0, start=0.123, end=0.456, text="hi", words=(WORD,)),))


class Fake:
    load_error = run_error = None

    async def load(self, path, build, **options):
        if self.load_error:
            raise self.load_error
        self.loaded = (path, build, options)
        return self

    async def transcribe(self, audio, **options):
        if self.run_error:
            raise self.run_error
        self.call = (audio, options)
        return RESULT


@pytest.fixture
def fake(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(module, "Whisper", fake)
    return fake


def loaded(options=None):
    worker = module.WhisperWorker()
    asyncio.run(worker.load("/models/w", options or {}))
    return worker


def run(worker, form=None, route="/v1/audio/transcriptions", files=(RunFile("file", "a.wav", "audio/wav", b"x"),)):
    return asyncio.run(worker.run(RunRequest(route=route, model="whisper", form=form or {}, files=files)))


def status(call):
    with pytest.raises(WorkerError) as caught:
        call()
    return caught.value.status


def test_load_maps_options(fake):
    loaded({"quant": "float32", "cpu_threads": 4, "quant_model": "Systran/faster-whisper-base.en"})
    assert fake.loaded == ("/models/w", "float32", {"cpu_threads": 4, "english_only": True})
    loaded({"quant": "q4", "cpu_threads": "x"})
    assert fake.loaded == ("/models/w", "int8", {"cpu_threads": 0, "english_only": False})


def test_response_shapes(fake):
    worker = loaded()
    assert json.loads(run(worker).body) == {"text": "hi", "language": "en", "duration": 1.5}
    assert fake.call == (b"x", {"language": None, "beam_size": 1, "temperature": 0.0,
                                "word_timestamps": False, "vad_filter": False})
    text = run(worker, {"response_format": "text"})
    assert (text.body, text.media_type) == (b"hi", "text/plain; charset=utf-8")
    verbose = json.loads(run(worker, {"response_format": "verbose_json"}).body)
    assert verbose["segments"] == [{"id": 0, "start": 0.12, "end": 0.46, "text": "hi",
                                    "words": [{"start": 0.12, "end": 0.46, "word": "hi"}]}]
    assert fake.call[1]["word_timestamps"] is True


def test_refusals(fake):
    assert status(lambda: run(module.WhisperWorker())) == 503
    worker = loaded()
    assert status(lambda: run(worker, route="/v1/other")) == 422
    assert status(lambda: run(worker, files=())) == 422
    for form in ({"response_format": "srt"}, {"beam_size": "a"}, {"temperature": "a"}):
        assert status(lambda: run(worker, form)) == 422
    for error, code in ((ValueError("bad audio"), 422), (RuntimeError("/secret/path"), 502)):
        fake.run_error = error
        with pytest.raises(WorkerError) as caught:
            run(worker)
        assert caught.value.status == code and "secret" not in caught.value.message
    for error, code in ((FileNotFoundError(), 409), (RuntimeError(), 503)):
        fake.load_error = error
        assert status(loaded) == code
    asyncio.run(worker.unload())
    assert status(lambda: run(worker)) == 503
