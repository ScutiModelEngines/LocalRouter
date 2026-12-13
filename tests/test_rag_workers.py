"""The embed and rerank workers (fake libraries), their catalog files and the rerank route."""

import asyncio
import base64
import json
import struct
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import httpx
import pytest

ROOT = Path(__file__).parents[1]
sys.path += [str(ROOT / "workers" / name / "src") for name in ("common", "embed", "rerank")]


@dataclass(frozen=True)
class Item:
    text: str | None = None
    images: tuple = ()
    audio: tuple = ()
    videos: tuple = ()


class Fake:
    load_error = run_error = None

    def __init__(self):
        self.calls, self.gate, self.running = [], None, None

    async def load(self, *args, **kwargs):
        if self.load_error:
            raise self.load_error
        return self

    async def unload(self):
        pass

    async def _call(self, args, kwargs, result):
        self.calls.append((args, kwargs))
        if self.gate:
            self.running.set()
            await self.gate.wait()
        if self.run_error:
            raise self.run_error
        return result

    async def embed(self, inputs, **kwargs):
        return await self._call((inputs,), kwargs, NS(vectors=[[1.0, 0.5] for _ in inputs], tokens=7, truncated=0))

    async def rerank(self, query, documents, **kwargs):
        ranked = [NS(index=len(documents) - 1, score=0.9), NS(index=0, score=0.1)]
        return await self._call((query, documents), kwargs, NS(results=ranked, tokens=5, truncated=1))


for library, names in {"scuti_emb_harrier": {"Harrier": None, "DEFAULT_INSTRUCTION": "harrier task"},
                       "scuti_emb_gemma2": {"Gemma2Embedder": None, "Item": Item, "DEFAULT_INSTRUCTION": "gemma task"},
                       "scuti_rrk_qwen3": {"Qwen3Reranker": None}, "scuti_rrk_bge": {"BgeReranker": None}}.items():
    module = sys.modules.setdefault(library, ModuleType(library))
    for name, value in names.items():
        setattr(module, name, value)

from worker_common import RunRequest, WorkerError, create_app  # noqa: E402

embed_module = import_module("embed_worker.worker")
rerank_module = import_module("rerank_worker.worker")

HARRIER, GEMMA = "microsoft/harrier-oss-v1-0.6b", "google/embeddinggemma-2"
QWEN, BGE = "Qwen/Qwen3-Reranker-0.6B", "BAAI/bge-reranker-v2-m3"


def options(repo):
    return {"quant_model": repo, "quant": "bfloat16"}


def embedder(monkeypatch, repo):
    fake = Fake()
    monkeypatch.setattr(embed_module, "Harrier" if repo == HARRIER else "Gemma2Embedder", fake)
    worker = embed_module.EmbedWorker()
    asyncio.run(worker.load("/models/x", options(repo)))
    return worker, fake


def reranker(monkeypatch, repo):
    fake = Fake()
    library, name = ("scuti_rrk_qwen3", "Qwen3Reranker") if repo == QWEN else ("scuti_rrk_bge", "BgeReranker")
    monkeypatch.setattr(sys.modules[library], name, fake)
    worker = rerank_module.RerankWorker()
    asyncio.run(worker.load("/models/x", options(repo)))
    return worker, fake


def run(worker, route, body):
    return json.loads(asyncio.run(worker.run(RunRequest(route=route, model="m", json=body))).body)


def embed(worker, **body):
    return run(worker, "/v1/embeddings", body)


def rerank(worker, **body):
    return run(worker, "/v1/rerank", body)


def status(call):
    with pytest.raises(WorkerError) as error:
        call()
    return error.value.status


def test_embed_instruction_shape_and_base64(monkeypatch):
    worker, fake = embedder(monkeypatch, HARRIER)
    out = embed(worker, input=["a", "b"])
    assert fake.calls[-1] == ((["a", "b"],), {"instruction": None})
    assert out["data"][1] == {"object": "embedding", "index": 1, "embedding": [1.0, 0.5]}
    assert out["usage"] == {"prompt_tokens": 7, "total_tokens": 7} and out["model"] == "m"
    out = embed(worker, input="q", input_type="query", encoding_format="base64")
    assert fake.calls[-1][1] == {"instruction": "harrier task"}
    assert struct.unpack("<2f", base64.b64decode(out["data"][0]["embedding"])) == (1.0, 0.5)


def test_embed_media_are_base64_only(monkeypatch):
    worker, fake = embedder(monkeypatch, GEMMA)
    embed(worker, input={"text": "t", "images": [base64.b64encode(b"png").decode()]}, dimensions=256)
    assert fake.calls[-1] == (([Item(text="t", images=(b"png",))],), {"instruction": None, "dimensions": 256})
    for bad in ("C:/secret.png", "https://example.com/a.png", 5):
        assert status(lambda: embed(worker, input={"images": [bad]})) == 422
    assert status(lambda: embed(worker, input={"images": ["aaaa"] * 17})) == 422
    assert len(fake.calls) == 1


@pytest.mark.parametrize("body", [
    {"input": {"images": ["aaaa"]}}, {"input": "a", "dimensions": 256}, {"input": [1, 2]}, {"input": []},
    {"input": "a", "input_type": "other"}, {"input": ["a"] * 2049}, {"input": "a", "encoding_format": "hex"},
])
def test_embed_refuses(monkeypatch, body):
    worker, fake = embedder(monkeypatch, HARRIER)
    assert status(lambda: embed(worker, **body)) == 422 and not fake.calls


@pytest.mark.parametrize("error,expected", [(ValueError("bad"), 422), (RuntimeError("C:/x"), 502)])
def test_run_errors(monkeypatch, error, expected):
    for worker, fake, call in ((*embedder(monkeypatch, HARRIER), lambda w: embed(w, input="a")),
                               (*reranker(monkeypatch, BGE), lambda w: rerank(w, query="q", documents=["d"]))):
        fake.run_error = error
        assert status(lambda: call(worker)) == expected


@pytest.mark.parametrize("error,expected", [(FileNotFoundError(), 409), (ValueError("bad"), 422), (RuntimeError(), 503)])
def test_load_errors(monkeypatch, error, expected):
    monkeypatch.setattr(Fake, "load_error", error)
    assert status(lambda: embedder(monkeypatch, HARRIER)) == expected
    assert status(lambda: reranker(monkeypatch, QWEN)) == expected


def test_unknown_model_is_refused():
    for worker in (embed_module.EmbedWorker(), rerank_module.RerankWorker()):
        assert status(lambda: asyncio.run(worker.load("/models/x", options("org/other")))) == 422


@pytest.mark.parametrize("repo", [QWEN, BGE])
def test_rerank_shape(monkeypatch, repo):
    worker, fake = reranker(monkeypatch, repo)
    out = rerank(worker, query="q", documents=["a", "b"])
    assert out["results"] == [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]
    assert out["usage"] == {"total_tokens": 5} and out["truncated"] == 1
    out = rerank(worker, query="q", documents=["a", "b"], return_documents=True, top_n=2)
    assert out["results"][0]["document"] == {"text": "b"} and fake.calls[-1][1] == {"top_n": 2}
    for body in ({"query": "q"}, {"query": "q", "documents": "a"}, {"query": "q", "documents": [1]},
                 {"query": "q", "documents": ["a"] * 1001},
                 {"query": "q", "documents": ["a"], "return_documents": "yes"}):
        assert status(lambda: rerank(worker, **body)) == 422


def test_worker_queues_requests_and_takes_large_bodies(monkeypatch, tmp_path):
    """A second request waits for the first instead of failing, and the meta field passes 1 MB."""
    monkeypatch.setattr(sys.modules["worker_common.serve"], "MODELS_DIR", str(tmp_path))
    fake = Fake()
    monkeypatch.setattr(embed_module, "Harrier", fake)
    app = create_app(embed_module.EmbedWorker())

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://worker") as client:
            loaded = await client.post("/load", json={"model": "m", "path": "x", "quant": "bfloat16",
                                                      "options": options(HARRIER)})
            assert loaded.status_code == 200, loaded.text

            def post(text):
                meta = json.dumps({"route": "/v1/embeddings", "model": "m", "json": {"input": text}, "form": {}})
                return client.post("/run", files=[("meta", (None, meta.encode(), "application/json"))])

            fake.gate, fake.running = asyncio.Event(), asyncio.Event()
            first = asyncio.create_task(post("x" * 2_000_000))
            await asyncio.wait_for(fake.running.wait(), 5)
            second = asyncio.create_task(post("b"))
            await asyncio.sleep(0.05)
            assert not second.done()
            fake.gate.set()
            return await first, await second

    assert [reply.status_code for reply in asyncio.run(go())] == [200, 200]


def test_catalog_and_rerank_route(tmp_path):
    from fastapi.testclient import TestClient

    from localrouter.app import create_app as create_router
    from localrouter.catalog import load_catalog
    from localrouter.config import Config

    catalog = load_catalog(ROOT / "configs" / "models")
    for name, slot, service in (("harrier", "embedding", "embed"), ("embeddinggemma2", "embedding", "embed"),
                                ("qwen3-reranker", "rerank", "rerank"), ("bge-reranker", "rerank", "rerank")):
        entry = catalog[name]
        build = entry.options("bfloat16", "worker")
        assert (entry.slot, build["service"]) == (slot, service)
        assert "model.safetensors" in build["files"].split(",") and len(build["revision"]) == 40

    app = create_router(Config(data_dir=tmp_path / "data", configs_dir=ROOT / "configs" / "models",
                               web_dir=tmp_path / "none"))
    with TestClient(app) as client:
        token = app.state.services.store.create_token("t")[1]
        reply = client.post("/v1/rerank", json={"query": "q", "documents": ["a"]},
                            headers={"Authorization": f"Bearer {token}"})
        assert reply.status_code == 503  # the route exists and its slot is empty


def test_admin_rerank_test_lists_every_document():
    from localrouter.api.admin_slots import _test_output, _test_run_request

    form = {"documents": "one\n\n two \nthree\nfour"}
    request = asyncio.run(_test_run_request("rerank", form, "q"))
    assert request.json == {"query": "q", "documents": ["one", " two ", "three", "four"], "return_documents": True}
    body = {"results": [{"index": i, "relevance_score": 0.5, "document": {"text": d}}
                        for i, d in enumerate(request.json["documents"])]}
    text = _test_output("rerank", NS(body=json.dumps(body).encode(), media_type="application/json", status=200))["text"]
    assert text.splitlines()[3] == "4. 0.500  four"
