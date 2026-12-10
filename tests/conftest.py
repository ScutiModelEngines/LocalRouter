"""A real app over a temporary data folder, with one catalog model and a scripted engine."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localrouter.app import create_app
from localrouter.config import Config
from localrouter.core.types import Done, TextDelta, Usage

MODEL = {"name": "tiny", "title": "Tiny", "slot": "chat", "repo": "org/tiny", "capabilities": ["tools"],
         "builds": [{"quant": "q4", "file_mb": 1, "engines": {"ollama": {}}}]}


class FakeBackend:
    label = "local:ollama"

    def __init__(self, engine):
        self.engine = engine

    async def chat(self, request):
        self.engine.requests.append(request)
        try:
            for item in self.engine.events:
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            self.engine.closed += 1

    async def count_tokens(self, request):
        return None


class FakeEngine:
    name = "ollama"

    def __init__(self):
        self.events = [TextDelta("hi"), Done("stop", Usage(3, 1))]
        self.requests, self.loaded, self.closed = [], [], 0
        self.load_error = None

    async def health(self):
        return True

    async def load(self, entry, quant):
        if self.load_error:
            raise self.load_error
        self.loaded.append(entry.name)

    async def unload(self, entry, quant):
        pass

    async def downloaded(self):
        return {"hf.co/org/tiny:q4"}

    async def download(self, entry, quant, progress):
        progress.start("tiny", 1)
        progress.finish()

    async def delete(self, entry, quant):
        pass

    def backend(self, entry, quant):
        return FakeBackend(self)


class Router:
    def __init__(self, client, app, engine):
        self.client, self.app, self.engine = client, app, engine
        self.services = app.state.services
        self.admin = {"Authorization": f"Bearer {self.services.sessions.create()}"}
        _, plain = self.services.store.create_token("test")
        self.auth = {"Authorization": f"Bearer {plain}"}

    def fill_chat(self, backends=({"kind": "local"},)):
        body = {"model": "tiny", "quant": "q4", "engine": "ollama", "backends": list(backends)}
        return self.client.put("/admin/slots/chat", json=body, headers=self.admin)


@pytest.fixture
def configs(tmp_path):
    folder = tmp_path / "configs"
    folder.mkdir()
    (folder / "tiny.json").write_text(json.dumps(MODEL), "utf-8")
    return folder


@pytest.fixture
def router(tmp_path, configs):
    engine = FakeEngine()
    app = create_app(Config(data_dir=tmp_path / "data", configs_dir=configs, web_dir=tmp_path / "none"),
                     engines={"ollama": engine})
    with TestClient(app) as client:
        yield Router(client, app, engine)
