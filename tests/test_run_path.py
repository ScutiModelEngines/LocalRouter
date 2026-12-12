"""Non-chat run path: dispatcher, routes, Ollama runner, worker engine and the worker base package."""

import asyncio
import base64
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from localrouter.app import create_app
from localrouter.config import Config
from localrouter.core.errors import BackendBusy, BackendRejected, BackendUnavailable
from localrouter.core.records import Build, ModelEntry, Requirements
from localrouter.core.run import RunFile, RunRequest, RunResult
from localrouter.engines.ollama import OllamaEngine
from localrouter.engines.worker import WorkerEngine
from localrouter.progress import Progress

from conftest import MODEL, FakeEngine, Router

sys.path.insert(0, str(Path(__file__).parents[1] / "workers" / "common" / "src"))
from worker_common import RunResult as WorkerResult, Worker, WorkerError, create_app as create_worker_app  # noqa: E402


def _model(name, slot):
    return {"name": name, "title": name, "slot": slot, "repo": f"org/{name}", "capabilities": [],
            "builds": [{"quant": "q", "file_mb": 1, "engines": {"ollama": {}}}]}


class RunEngine(FakeEngine):
    """FakeEngine that also runs non-chat slots and records what it was asked."""

    def __init__(self):
        super().__init__()
        self.runs, self.run_error = [], None

    async def downloaded(self):
        return {"hf.co/org/emb:q", "hf.co/org/stt:q", "hf.co/org/tts:q", "hf.co/org/ocr:q", "hf.co/org/img:q", "hf.co/org/cl:q"}

    def runner(self, entry, quant):
        engine = self

        class Runner:
            label = "local:ollama"

            async def run(self, request):
                engine.runs.append(request)
                if engine.run_error:
                    raise engine.run_error
                return RunResult(b'{"ok":true}', "application/json")

        return Runner()


@pytest.fixture
def run_router(tmp_path):
    folder = tmp_path / "configs"
    folder.mkdir()
    for model in (MODEL, _model("emb", "embedding"), _model("stt", "transcription"), _model("tts", "speech"), _model("ocr", "ocr"), _model("img", "image"), _model("cl", "cleanup")):
        (folder / f"{model['name']}.json").write_text(json.dumps(model), "utf-8")
    engine = RunEngine()
    app = create_app(Config(data_dir=tmp_path / "data", configs_dir=folder, web_dir=tmp_path / "none"),
                     engines={"ollama": engine})
    with TestClient(app) as client:
        router = Router(client, app, engine)
        for slot, model in (("embedding", "emb"), ("transcription", "stt"), ("speech", "tts"), ("ocr", "ocr"), ("image", "img"), ("cleanup", "cl")):
            body = {"model": model, "quant": "q", "engine": "ollama", "backends": [{"kind": "local"}]}
            assert client.put(f"/admin/slots/{slot}", json=body, headers=router.admin).status_code == 200
        yield router


def test_embeddings_route_passes_json_and_names_backend(run_router):
    reply = run_router.client.post("/v1/embeddings", json={"model": "emb", "input": "x"}, headers=run_router.auth)
    assert reply.status_code == 200 and reply.json() == {"ok": True}
    assert reply.headers["x-localrouter-backend"] == "local:ollama"
    assert run_router.engine.runs[0].json == {"input": "x"} and run_router.engine.runs[0].model == "emb"


def test_route_errors_use_the_openai_shape(run_router):
    post = run_router.client.post
    assert post("/v1/embeddings", json={"model": "nope", "input": "x"}, headers=run_router.auth).status_code == 404
    assert post("/v1/embeddings", json={"input": "x"}).json()["error"]  # no token: 401 in the same shape
    assert post("/v1/embeddings", content=b"[1]", headers=run_router.auth).status_code == 422
    assert post("/v1/systemone", json={"state": ""}, headers=run_router.auth).status_code == 503  # empty slot
    run_router.engine.run_error = BackendBusy("busy")
    assert post("/v1/embeddings", json={"input": "x"}, headers=run_router.auth).status_code == 503
    run_router.engine.run_error = BackendRejected(400, "bad input")
    assert post("/v1/embeddings", json={"input": "x"}, headers=run_router.auth).status_code == 400


def test_transcription_upload(run_router):
    def upload(**fields):
        return run_router.client.post("/v1/audio/transcriptions", headers=run_router.auth,
                                      data={"model": "stt", **fields}, files={"file": ("a.wav", b"RIFF", "audio/wav")})

    assert upload(language="en").status_code == 200
    request = run_router.engine.runs[0]
    assert request.form == {"response_format": "json", "language": "en"} and request.files[0].data == b"RIFF"
    assert upload(response_format="srt").status_code == 422
    assert upload(temperature="2").status_code == 422
    missing = run_router.client.post("/v1/audio/transcriptions", data={"model": "stt"}, headers=run_router.auth)
    assert missing.status_code == 422


def _ollama_run(handler, action):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await action(OllamaEngine(client, lambda: "http://ollama"))

    return asyncio.run(go())


def _entry(slot, **ollama):
    build = Build("q", 1, "", {"ollama": ollama}, Requirements())
    return ModelEntry("m", "M", slot, "o/r", frozenset(), (build,))


def test_ollama_runner_replaces_model_and_maps_errors():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(404 if len(seen) == 2 else 200, json={"answers": {}})

    async def action(engine):
        runner = engine.runner(_entry("decision", model="d3:2b"), "q")
        result = await runner.run(RunRequest("/v1/systemone", "d3", json={"state": "s"}))
        with pytest.raises(BackendUnavailable):  # model missing in Ollama lets a fallback answer
            await runner.run(RunRequest("/v1/systemone", "d3", json={"state": "s"}))
        return result

    result = _ollama_run(handler, action)
    assert seen[0] == ("/v1/systemone", {"state": "s", "model": "d3:2b"}) and result.media_type == "application/json"


@pytest.mark.parametrize("slot, path", [("chat", "/api/generate"), ("embedding", "/api/embed"), ("decision", "/api/show")])
def test_ollama_load_warms_up_per_slot(slot, path):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={})

    async def action(engine):
        await engine.load(_entry(slot, model="x"), "q")
        await engine.unload(_entry(slot, model="x"), "q")

    _ollama_run(handler, action)
    assert paths[0] == path and len(paths) == (1 if slot == "decision" else 2)


WORKER_BUILD = {"service": "stt", "repo": "org/w", "files": "a.bin,b.json", "path": "org/w"}


def _worker_engine(client, tmp_path):
    entry = ModelEntry("w", "W", "transcription", "org/w", frozenset(),
                       (Build("q", 1, "", {"worker": WORKER_BUILD}, Requirements()),))
    return entry, WorkerEngine(client, tmp_path, {"w": entry}, lambda service: "")


def _worker_run(tmp_path, handler, action):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            entry, engine = _worker_engine(client, tmp_path)
            return await action(entry, engine)

    return asyncio.run(go())


def test_worker_download_needs_every_file_and_source_is_the_path(tmp_path):
    def handler(request):
        if request.url.host == "huggingface.co":
            return httpx.Response(302, headers={"Location": f"http://cdn{request.url.path}"})
        return httpx.Response(200, content=request.url.path.encode())

    async def action(entry, engine):
        assert await engine.downloaded() == set()
        await engine.download(entry, "q", Progress())
        return entry.source("q", "worker"), await engine.downloaded()

    source, downloaded = _worker_run(tmp_path, handler, action)
    assert source == "org/w#a.bin,b.json" and downloaded == {source}
    assert (tmp_path / "org" / "w" / "b.json").read_bytes() == b"/org/w/resolve/main/b.json"
    (tmp_path / "org" / "w" / "b.json").unlink()
    assert _worker_run(tmp_path, handler, lambda entry, engine: engine.downloaded()) == set()


def test_worker_runner_sends_multipart_and_maps_statuses(tmp_path):
    replies = iter([httpx.Response(200, content=b"x", headers={"content-type": "text/plain"}),
                    httpx.Response(503), httpx.Response(422, json={"error": {"message": "bad audio"}})])
    bodies = []

    def handler(request):
        bodies.append(request.content)
        return next(replies)

    async def action(entry, engine):
        runner = engine.runner(entry, "q")
        request = RunRequest("/v1/audio/transcriptions", "w", form={"language": "en"},
                             files=(RunFile("file", "a.wav", "audio/wav", b"RIFF"),))
        first = await runner.run(request)
        with pytest.raises(BackendBusy):
            await runner.run(request)
        with pytest.raises(BackendRejected) as rejected:
            await runner.run(request)
        return first, rejected.value

    first, rejected = _worker_run(tmp_path, handler, action)
    assert first.body == b"x" and b'"route": "/v1/audio/transcriptions"' in bodies[0] and b"RIFF" in bodies[0]
    assert "bad audio" in rejected.message


def test_worker_load_body_and_missing_weights(tmp_path):
    seen = []

    def handler(request):
        seen.append((str(request.url), json.loads(request.content)))
        return httpx.Response(409 if len(seen) == 2 else 200, json={})

    async def action(entry, engine):
        await engine.load(entry, "q")
        with pytest.raises(Exception, match="could not find the weights"):
            await engine.load(entry, "q")

    _worker_run(tmp_path, handler, action)
    url, body = seen[0]
    assert url == "http://worker-stt:8000/load" and body["path"] == "org/w" and body["model"] == "w"


class EchoWorker(Worker):
    slot = "transcription"

    async def load(self, path, options):
        if path.endswith("missing"):
            raise WorkerError(409, "weights missing")

    async def unload(self):
        pass

    async def run(self, request):
        return WorkerResult(json.dumps({"form": request.form, "files": [f.filename for f in request.files]}).encode(),
                            "application/json")


def test_worker_base_serves_the_contract(monkeypatch, tmp_path):
    monkeypatch.setattr(sys.modules["worker_common.serve"], "MODELS_DIR", str(tmp_path))  # the package name "serve" is the function
    client = TestClient(create_worker_app(EchoWorker()))
    meta = json.dumps({"route": "/r", "model": "m", "form": {"a": "1"}})
    run = lambda: client.post("/run", files={"meta": (None, meta), "file": ("a.wav", b"x", "audio/wav")})  # noqa: E731
    assert run().status_code == 503  # nothing loaded
    assert client.post("/load", json={"model": "m", "path": "missing"}).status_code == 409
    assert client.post("/load", json={"model": "m", "path": "../escape"}).status_code == 422
    assert client.post("/load", json={"model": "m", "quant": "q", "path": "ok"}).status_code == 200
    assert client.get("/health").json() == {"status": "ok", "slot": "transcription", "loaded": {"model": "m", "quant": "q"}}
    assert run().json() == {"form": {"a": "1"}, "files": ["a.wav"]}
    assert client.post("/unload", json={}).status_code == 200 and run().status_code == 503


def test_speech_route_validates_and_passes_json(run_router):
    post = lambda **body: run_router.client.post("/v1/audio/speech", json=body, headers=run_router.auth)  # noqa: E731
    ok = post(model="tts", input="hello", voice="default", speed=1.5)
    assert ok.status_code == 200 and run_router.engine.runs[-1].json == {
        "input": "hello", "voice": "default", "response_format": "wav", "speed": 1.5}
    for bad in ({"voice": "v"}, {"input": "", "voice": "v"}, {"input": "x" * 5001, "voice": "v"},
                {"input": "x"}, {"input": "x", "voice": "v", "response_format": "mp3"},
                {"input": "x", "voice": "v", "speed": 3}, {"input": "x", "voice": "v", "speed": True}):
        assert post(**bad).status_code == 422, bad


def test_worker_download_honors_revision(tmp_path):
    urls = []

    def handler(request):
        urls.append(request.url.path)
        return httpx.Response(200, content=b"x")

    async def action(entry, engine):
        await engine.download(entry, "q", Progress())

    WORKER_BUILD["revision"] = "v1.2"
    try:
        _worker_run(tmp_path, handler, action)
    finally:
        del WORKER_BUILD["revision"]
    assert urls == ["/org/w/resolve/v1.2/a.bin", "/org/w/resolve/v1.2/b.json"]


def test_ocr_upload_limits_and_form(run_router):
    post = lambda data=None, files=None, **kw: run_router.client.post(  # noqa: E731
        "/v1/ocr", headers=run_router.auth, data=data, files=files, **kw)
    ok = post(data={"model": "ocr"}, files={"file": ("a.png", b"image-bytes", "image/png")})
    assert ok.status_code == 200 and run_router.engine.runs[-1].files[0].filename == "a.png"
    assert post(files={"file": ("a.png", b"x" * (20 * 1024 * 1024 + 1), "image/png")}).status_code == 413
    assert post(data={"model": "ocr"}).status_code == 422  # no file
    assert post(json={"a": 1}).status_code == 422  # not multipart


def test_worker_download_from_base_url(tmp_path):
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, content=b"x")

    async def action(entry, engine):
        await engine.download(entry, "q", Progress())

    WORKER_BUILD["base_url"] = "https://raw.example.org/tessdata/main/"
    try:
        _worker_run(tmp_path, handler, action)
    finally:
        del WORKER_BUILD["base_url"]
    assert urls == ["https://raw.example.org/tessdata/main/a.bin", "https://raw.example.org/tessdata/main/b.json"]


def test_catalog_rejects_a_bad_base_url(tmp_path):
    from localrouter.catalog import CatalogError, load_catalog
    model = _model("bad", "ocr")
    model["builds"][0]["engines"] = {"worker": {**WORKER_BUILD, "base_url": "ftp://x/y"}}
    (tmp_path / "bad.json").write_text(json.dumps(model), "utf-8")
    with pytest.raises(CatalogError, match="base_url"):
        load_catalog(tmp_path)


def test_images_route_validation(run_router):
    def post(**body):
        return run_router.client.post("/v1/images/generations", headers=run_router.auth, json=body)

    assert post(prompt="volcano", n=2).status_code == 200
    assert run_router.engine.runs[-1].json == {"prompt": "volcano", "n": 2}
    for bad in ({}, {"prompt": ""}, {"prompt": "a", "n": 5}, {"prompt": "a", "n": True},
                {"prompt": "a", "response_format": "url"}, {"prompt": "a", "size": 256}):
        assert post(**bad).status_code == 422, bad
    assert run_router.client.post("/v1/images/generations", json={"prompt": "a"}).status_code == 401


def test_worker_download_file_with_own_url(tmp_path):
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, content=b"x")

    async def action(entry, engine):
        await engine.download(entry, "q", Progress())
        return await engine.downloaded()

    before = WORKER_BUILD["files"]
    WORKER_BUILD["files"] = "big.pth=https://drive.example.org/dl?id=1&confirm=t,vae/c.json"
    try:
        downloaded = _worker_run(tmp_path, handler, action)
    finally:
        WORKER_BUILD["files"] = before
    assert urls[0] == "https://drive.example.org/dl?id=1&confirm=t" and urls[1].endswith("/resolve/main/vae/c.json")
    assert len(downloaded) == 1 and (tmp_path / "org" / "w" / "big.pth").is_file()


def test_cleanup_route_validates_and_fills_defaults(run_router):
    def post(**body):
        return run_router.client.post("/v1/text/cleanup", headers=run_router.auth, json=body)

    assert post(text="um hello there").status_code == 200
    assert run_router.engine.runs[-1].json == {"text": "um hello there", "styling": "casual", "structure": "prose", "context": "general"}
    for bad in ({}, {"text": ""}, {"text": "x" * 6001}, {"text": "caf\u00e9"}, {"text": "a", "styling": "loud"}):
        assert post(**bad).status_code == 422, bad


def test_cleanup_runner_sends_raw_qwen_prompt():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"response": " Hello there. "})

    async def action(engine):
        runner = engine.runner(_entry("cleanup", model="s1-mini:f16"), "q")
        return await runner.run(RunRequest("/v1/text/cleanup", None, json={"text": "um hello there", "styling": "formal"}))

    result = _ollama_run(handler, action)
    path, body = seen[0]
    assert path == "/api/generate" and body["raw"] is True and body["stream"] is False and body["model"] == "s1-mini:f16"
    assert "[Styling: formal] [Structure: prose] [Context: general]\num hello there<|im_end|>" in body["prompt"]
    assert body["prompt"].endswith("<|im_start|>assistant\n<think>\n\n</think>\n\n")
    assert json.loads(result.body) == {"text": "Hello there.", "model": "s1-mini:f16"}


def test_speech_route_forwards_a_reference_clip(run_router):
    wav = b"RIFF\x00\x00\x00\x00WAVEdata"
    clip = base64.b64encode(wav).decode()

    def post(**body):
        return run_router.client.post("/v1/audio/speech", headers=run_router.auth, json={"input": "hi", **body})

    assert post(reference_audio_base64="data:audio/wav;base64," + clip, reference_text=" hello ").status_code == 200
    sent = run_router.engine.runs[-1]
    assert sent.json == {"input": "hi", "response_format": "wav", "reference_text": "hello"}
    assert [(f.field, f.data) for f in sent.files] == [("reference", wav)]
    good = {"reference_audio_base64": clip, "reference_text": "hello"}
    for bad in ({"reference_audio_base64": clip}, {"reference_text": "hello"}, {**good, "voice": "x"},
                {**good, "reference_audio_base64": "not base64!"},
                {**good, "reference_audio_base64": base64.b64encode(b"ID3 mp3").decode()}):
        assert post(**bad).status_code == 422, bad


def test_admin_engines_reports_each_worker(router, tmp_path):
    def handler(request):
        if request.url.host == "worker-b":
            raise httpx.ConnectError("down")
        return httpx.Response(200)

    builds = lambda name: (Build("q", 1, "", {"worker": {**WORKER_BUILD, "service": name}}, Requirements()),)  # noqa: E731
    catalog = {n: ModelEntry(n, n, "speech", "org/w", frozenset(), builds(n)) for n in ("b", "a")}
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router.services.engines["worker"] = WorkerEngine(client, tmp_path, catalog, lambda service: "")

    rows = {row["name"]: row for row in router.client.get("/admin/engines", headers=router.admin).json()}

    assert rows["worker"] == {"name": "worker", "healthy": False,
                              "workers": [{"name": "a", "healthy": True}, {"name": "b", "healthy": False}]}
    assert "workers" not in rows["ollama"]
