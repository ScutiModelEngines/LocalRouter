"""llama.cpp and bitnet.cpp engine adapter."""

import asyncio
import json

import httpx
import pytest

from localrouter.core.errors import BackendRejected, BackendUnavailable, Invalid
from localrouter.core.records import Build, ModelEntry, Requirements
from localrouter.core.types import ChatRequest, Done, Message, TextDelta, TextPart, Usage
from localrouter.engines.llamacpp import LlamaCppEngine
from localrouter.progress import Progress


def _entry(ref="m.gguf", **options):
    build = Build("q", 1, "", {"llamacpp": {"ref": ref, "url": "http://side", **options}}, Requirements())
    return ModelEntry("m", "M", "chat", "o/r", frozenset(), (build,))


ASK = ChatRequest(None, (Message("user", (TextPart("hi"),)),))


def _run(tmp_path, handler, action):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await action(LlamaCppEngine(client, tmp_path))

    return asyncio.run(run())


def _chat(tmp_path, handler, entry):
    async def action(engine):
        return [event async for event in engine.backend(entry, "q").chat(ASK)]

    return _run(tmp_path, handler, action)


def _bitnet(tokens=3, stop=True):
    def handler(request):
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"tokens": [0] * tokens})
        body = json.loads(request.content)
        assert body["prompt"] == "User: hi<|eot_id|>Assistant: "
        assert request.extensions["timeout"]["read"] >= 60  # CPU generation is slow
        text = 'data: {"content": "yo"}\n\n'
        if stop:
            text += 'data: {"content": "", "stop": true, "tokens_evaluated": 3, "tokens_predicted": 1}\n\n'
        return httpx.Response(200, text=text)

    return handler


def test_bitnet_prompt_and_events(tmp_path):
    events = _chat(tmp_path, _bitnet(), _entry(prompt="bitnet"))
    assert events == [TextDelta("yo"), Done("stop", Usage(3, 1))]


@pytest.mark.parametrize("handler, error", [(_bitnet(tokens=5000), BackendRejected),
                                            (_bitnet(stop=False), BackendUnavailable)])
def test_bitnet_failures(tmp_path, handler, error):
    with pytest.raises(error):
        _chat(tmp_path, handler, _entry(prompt="bitnet"))


def test_download_follows_redirect_and_drops_a_stale_part(tmp_path):
    def handler(request):
        if request.url.host == "huggingface.co":
            return httpx.Response(302, headers={"Location": "http://cdn/file"})
        return httpx.Response(200, content=b"GGUF-data")

    folder = tmp_path / "o" / "r"
    folder.mkdir(parents=True)
    (folder / "m.gguf.part").write_bytes(b"old junk")
    _run(tmp_path, handler, lambda engine: engine.download(_entry(), "q", Progress()))
    assert (folder / "m.gguf").read_bytes() == b"GGUF-data"
    assert _run(tmp_path, handler, lambda engine: engine.downloaded()) == {"o/r/m.gguf"}


def test_download_failure_leaves_nothing(tmp_path):
    with pytest.raises(BackendUnavailable):
        _run(tmp_path, lambda request: httpx.Response(404),
             lambda engine: engine.download(_entry(), "q", Progress()))
    assert not list(tmp_path.rglob("*.gguf*"))


def test_download_cannot_leave_the_models_folder(tmp_path):
    with pytest.raises(Invalid):
        _run(tmp_path, lambda request: httpx.Response(200),
             lambda engine: engine.download(_entry(ref="../../../x.gguf"), "q", Progress()))
