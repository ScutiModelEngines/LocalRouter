"""Store, secrets, setup, login and tokens."""

from fastapi.testclient import TestClient

from localrouter.app import create_app
from localrouter.config import Config
from localrouter.core.records import BackendRef, SlotConfig
from localrouter.store.db import Store
from localrouter.store.secrets import SecretBox


def _store(tmp_path):
    return Store(tmp_path / "db.sqlite3", SecretBox(tmp_path / "key"))


def test_slot_round_trip_keeps_backend_records(tmp_path):
    config = SlotConfig("chat", "m", "q", "ollama", (BackendRef("local"), BackendRef("connection", 1, "r")))
    _store(tmp_path).save_slot(config)
    assert _store(tmp_path).slot("chat") == config
    assert _store(tmp_path).slots() == {"chat": config}


def test_secrets_are_not_stored_in_plain_text(tmp_path):
    store = _store(tmp_path)
    store.add_connection("c", "http://x", "sk-very-secret")
    _, token = store.create_token("t")
    store.set_admin_password("password-123")
    files = b"".join(path.read_bytes() for path in tmp_path.glob("db.sqlite3*"))
    for secret in ("sk-very-secret", token, "password-123"):
        assert secret.encode() not in files
    assert token.startswith("lr_") and store.check_token(token) and not store.check_token("lr_no")
    assert store.connections()[0].token == "sk-very-secret"
    assert store.update_connection(1, "c", "http://y", None).token == "sk-very-secret"
    assert store.update_connection(1, "c", "http://y", "").token is None


def test_first_run_setup_login_and_lockout(tmp_path, configs):
    app = create_app(Config(data_dir=tmp_path / "d", configs_dir=configs, web_dir=tmp_path / "none"), engines={})
    with TestClient(app) as client:
        code = app.state.services.setup_code.value
        assert client.get("/admin/state").json() == {"setup_needed": True}
        assert client.get("/admin/tokens").status_code == 401
        session = client.post("/admin/setup", json={"code": code, "password": "password-123"}).json()["session"]
        headers = {"Authorization": f"Bearer {session}"}
        made = client.post("/admin/tokens", json={"name": "a"}, headers=headers).json()
        assert "token" not in client.get("/admin/tokens", headers=headers).json()[0]
        assert client.get("/v1/models", headers={"x-api-key": made["token"]}).status_code == 200
        assert client.get("/v1/models").status_code == 401
        assert client.put("/admin/settings", json={"ollama_url": "http://o"}, headers=headers).status_code == 200
        assert client.get("/admin/settings", headers=headers).json() == {"ollama_url": "http://o"}
        wrong = [client.post("/admin/login", json={"password": "nope"}).status_code for _ in range(6)]
        assert wrong == [401] * 5 + [429]
        assert client.post("/admin/logout", headers=headers).status_code == 200
        assert client.get("/admin/tokens", headers=headers).status_code == 401
