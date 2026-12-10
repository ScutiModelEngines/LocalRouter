"""Shipped catalog, hardware gate and model admin routes."""

import time
from pathlib import Path

import pytest

from localrouter.builds import HardwareGate
from localrouter.catalog import load_catalog
from localrouter.core.records import Build, ModelEntry, Requirements

SHIPPED = Path(__file__).parents[1] / "configs" / "models"
MACHINE = {"ram_total_mb": 8000, "ram_available_mb": 8000, "disk_free_mb": 10000, "arch": "x86_64",
           "cpu_flags": ["avx2"], "cpu_flags_readable": True, "gpu": None}


def _entry(file_mb=1000, requires=Requirements(), options=None):
    return ModelEntry("m", "M", "chat", "o/r", frozenset(),
                      (Build("q", file_mb, "", {"ollama": options or {}}, requires),))


def _gate(**changes):
    return HardwareGate(Path("."), probe=lambda _: {**MACHINE, **changes})


def test_shipped_catalog_loads():
    catalog = load_catalog(SHIPPED)
    assert {"bitnet2b", "lfm3"} <= set(catalog)
    assert catalog["bitnet2b"].options("i2_s", "llamacpp")["url"] == "http://bitnet:8080"


@pytest.mark.parametrize("entry, machine", [
    (_entry(file_mb=20000), {}),
    (_entry(requires=Requirements(gpu=True)), {}),
    (_entry(requires=Requirements(cpu_flags=("avx512f",))), {}),
    (_entry(requires=Requirements(arch=("aarch64",))), {}),
    (_entry(file_mb=1000), {"disk_free_mb": 10}),
])
def test_install_gate_blocks_a_proven_shortfall(entry, machine):
    verdict = _gate(**machine).check_install(entry, "q", "ollama")
    assert not verdict.ok and verdict.reason


def test_unreadable_values_warn_and_allow():
    gate = _gate(ram_total_mb=None, cpu_flags_readable=False)
    entry = _entry(requires=Requirements(cpu_flags=("avx2",)))
    for verdict in (gate.check_install(entry, "q", "ollama"), gate.check_activate(entry, "q", "ollama", [])):
        assert verdict.ok and verdict.warning


def test_activate_sums_filled_slots():
    entry = _entry(file_mb=3000)  # about 3700 MB each; the limit is 6800 MB
    assert _gate().check_activate(entry, "q", "ollama", []).ok
    assert not _gate().check_activate(entry, "q", "ollama", [(entry, "q", "ollama")]).ok


def test_download_runs_in_the_background_and_reports_failure(router):
    body = {"quant": "q4", "engine": "ollama"}

    async def fail(entry, quant, progress):
        raise RuntimeError("secret detail")

    router.engine.download = fail
    assert router.client.post("/admin/models/tiny/download", json=body, headers=router.admin).status_code == 202
    for _ in range(50):
        state = router.client.get("/admin/progress", headers=router.admin).json()
        if not state["running"]:
            break
        time.sleep(0.02)
    assert state["error"] and "secret" not in state["error"]
    listed = router.client.get("/admin/models", headers=router.admin).json()["models"][0]["builds"][0]
    assert listed["downloaded"] and listed["install_ok"]


def test_a_build_in_a_slot_cannot_be_deleted(router):
    router.fill_chat()
    response = router.client.post("/admin/models/tiny/delete", json={"quant": "q4", "engine": "ollama"},
                                  headers=router.admin)
    assert response.status_code == 409
