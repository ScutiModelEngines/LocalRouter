"""Slot selection and lifecycle: which model answers a slot, and which backends serve it."""

import asyncio
import logging

from ..builds import HardwareGate
from ..core.errors import Conflict, Invalid, ModelNotInSlot, NotFound, SlotUnavailable
from ..core.interfaces import EngineAdapter
from ..core.records import SLOTS, BackendRef, ModelEntry, SlotConfig

_log = logging.getLogger("uvicorn.error")


class SlotService:
    """Owns slot state: the config of record in the store, and the configs currently serving.

    `set` saves before it loads, so a failed load keeps the saved config and the next
    `restore` picks it up again. The active dict holds what is currently serving;
    `resolve` reads only the active dict.
    """

    def __init__(self, store, catalog: dict[str, ModelEntry], engines: dict[str, EngineAdapter],
                 gate: HardwareGate) -> None:
        self._store = store
        self._catalog = catalog
        self._engines = engines
        self._gate = gate
        self._active: dict[str, SlotConfig] = {}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ request time

    def resolve(self, slot_name: str, requested_model: str | None) -> SlotConfig:
        """Sync. Unknown slot: NotFound. Empty: SlotUnavailable. Any other model name:
        ModelNotInSlot naming the active model."""
        if slot_name not in SLOTS:
            raise NotFound(f"Unknown slot {slot_name!r}")
        config = self._active.get(slot_name)
        if config is None or config.model is None:
            raise SlotUnavailable(f"Slot {slot_name!r} is empty. Pick a model on the admin page.")
        if requested_model not in (None, slot_name, config.model):
            raise ModelNotInSlot(
                f"Unknown model {requested_model!r} for slot {slot_name!r}; "
                f"the active model is {config.model!r}")
        return config

    def snapshot(self) -> dict[str, SlotConfig]:
        """Sync. The configs currently serving, keyed by slot name."""
        return dict(self._active)

    # ------------------------------------------------------------------ admin actions

    async def set(self, config: SlotConfig) -> SlotConfig:
        """Validate, unload the old local model, save, load the new one, make it active.

        A load failure keeps the new config saved and serving (so a fallback backend still
        answers) and re-raises.
        """
        if config.name not in SLOTS:
            raise NotFound(f"Unknown slot {config.name!r}")
        if not config.backends:
            raise Invalid(f"Slot {config.name!r} needs at least one backend")
        if not config.model or not isinstance(config.model, str):
            raise Invalid(f"Slot {config.name!r} needs a model name")

        async with self._lock:
            await self._validate(config)
            old = self._active.get(config.name)
            new_local = self._local_of(config)
            old_local = self._local_of(old) if old else None
            if old_local and (new_local is None or old_local != new_local):
                await self._unload_quietly(old_local)
            await asyncio.to_thread(self._store.save_slot, config)
            self._active[config.name] = config
            if new_local is not None:
                engine_name, entry, quant = new_local
                await self._engines[engine_name].load(entry, quant)
            return config

    async def clear(self, slot_name: str) -> None:
        if slot_name not in SLOTS:
            raise NotFound(f"Unknown slot {slot_name!r}")
        async with self._lock:
            old = self._active.pop(slot_name, None)
            await asyncio.to_thread(self._store.save_slot, SlotConfig(slot_name))
            local = self._local_of(old) if old else None
            if local is not None:
                await self._unload_quietly(local)

    async def restore(self) -> None:
        """Load the saved local models at startup, never raises."""
        try:
            saved = await asyncio.to_thread(self._store.slots)
        except Exception:  # noqa: BLE001 - restore must never fail startup
            _log.warning("Reading saved slots failed; starting with empty slots", exc_info=True)
            return
        for name, config in saved.items():
            if name not in SLOTS or config.model is None:
                continue
            local = self._local_of(config)
            self._active[name] = config  # served even when the load fails, so fallback backends answer
            if local is None:
                continue
            engine_name, entry, quant = local
            engine = self._engines.get(engine_name)
            if engine is None:
                _log.warning("Slot %s: engine %s is not available", name, engine_name)
                continue
            try:
                await engine.load(entry, quant)
            except Exception as error:  # noqa: BLE001 - one failed slot must not stop the others
                _log.warning("Restoring slot %s with %s (%s on %s) failed: %s",
                             name, config.model, quant, engine_name, error)
                continue
            _log.info("Slot %s serving %s (%s on %s)", name, config.model, quant, engine_name)

    # ------------------------------------------------------------------ helpers

    def _local_of(self, config: SlotConfig | None) -> tuple[str, ModelEntry, str] | None:
        """(engine name, entry, quant) when the config has a local backend, else None."""
        if config is None or config.engine is None or config.quant is None or config.model is None:
            return None
        if not any(ref.kind == "local" for ref in config.backends):
            return None
        entry = self._catalog.get(config.model)
        if entry is None:
            return None
        return config.engine, entry, config.quant

    async def _validate(self, config: SlotConfig) -> None:
        local_refs = any(ref.kind == "local" for ref in config.backends)
        if local_refs:
            if config.quant is None or config.engine is None:
                raise Invalid(f"Slot {config.name!r} with a local backend needs a build and an engine")

            entry = self._catalog.get(config.model)
            if entry is None:
                raise NotFound(f"Unknown model {config.model!r}")
            if entry.slot != config.name:
                raise Invalid(f"Model {entry.name!r} serves the {entry.slot!r} slot, not {config.name!r}")
            try:
                build = entry.build(config.quant)
            except KeyError:
                raise Invalid(f"Model {config.model!r} has no build {config.quant!r}") from None
            if config.engine not in build.engines:
                raise Invalid(f"Build {config.quant!r} of {config.model!r} does not list engine {config.engine!r}")
            engine = self._engines.get(config.engine)
            if engine is None:
                raise Invalid(f"Engine {config.engine!r} is not available in this stack")

            sources = await engine.downloaded()
            if entry.source(config.quant, config.engine) not in sources:
                raise Conflict(f"Build {config.quant!r} of {config.model!r} is not downloaded; "
                               "download it on the admin page first")

            others = []
            for name, active in self._active.items():
                if name == config.name:
                    continue
                other_local = self._local_of(active)
                if other_local is not None:
                    others.append((other_local[1], other_local[2], other_local[0]))
            verdict = await asyncio.to_thread(
                self._gate.check_activate, entry, config.quant, config.engine, others)
            if not verdict.ok:
                raise Conflict(verdict.reason or "The hardware gate refuses this build")

        for ref in config.backends:
            if ref.kind == "connection":
                connection = await asyncio.to_thread(self._store.connection, ref.connection_id)
                if connection is None:
                    raise Invalid(f"Connection {ref.connection_id} does not exist")

    async def _unload_quietly(self, local: tuple[str, ModelEntry, str]) -> None:
        engine_name, entry, quant = local
        try:
            await self._engines[engine_name].unload(entry, quant)
        except Exception:  # noqa: BLE001 - a failed unload must not block switching
            _log.warning("Unloading %s (%s from %s) failed; continuing", entry.name, quant, engine_name,
                         exc_info=True)
