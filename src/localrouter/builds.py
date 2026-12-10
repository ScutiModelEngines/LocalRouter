"""The hardware gate: can this build be installed (downloaded) on, and activated (loaded into a slot on) this machine.

`check_install` compares one build's needs against the whole machine. `check_activate` sums the needs of every filled
slot's build plus the new one against total memory with headroom, because several models sit in memory at once.
A value that cannot be read gives `Verdict(ok=True, warning=...)`.
The memory estimate is arithmetic, not a measurement: `requires` when the build declares it, else file size * 1.1 + 400 MB.
shortcut: free memory is read when the check runs and does not know what the engines load next."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .core.records import ModelEntry, Requirements, Verdict
from . import hardware

RAM_SHARE = 0.85  # headroom of total RAM the sum of loaded builds may claim
VRAM_SHARE = 0.9  # headroom of total VRAM
CONTEXT_OVERHEAD_MB = 400  # context and runtime on top of the weights
ESTIMATE_FACTOR = 1.1  # weights in memory are a little larger than on disk


def estimate_mb(build_mb: int, requires: Requirements | None = None) -> int:
    """Memory the build needs while running. An explicit `requires.ram_mb` wins over the estimate."""
    if requires and requires.ram_mb:
        return requires.ram_mb
    return round(build_mb * ESTIMATE_FACTOR + CONTEXT_OVERHEAD_MB)


def need_of(entry: ModelEntry, quant: str) -> tuple[int, Requirements]:
    """(memory MB, requirements) of one build; `requires.ram_mb` is the memory need when set."""
    build = entry.build(quant)
    return estimate_mb(build.file_mb, build.requires), build.requires


def _flags_needs(entry: ModelEntry, quant: str, engine: str) -> set[str]:
    """CPU flags this build needs: the catalog `cpu` option(s) plus `requires.cpu_flags`."""
    needs = set(entry.build(quant).requires.cpu_flags)
    option = entry.options(quant, engine).get("cpu")
    if option:
        needs.add(option)
    return needs


def _compare_arch(required: tuple[str, ...], machine: str | None) -> str | None:
    """Why this architecture cannot run the build, or None (no requirement, or it matches, or it is unreadable)."""
    if not required or machine is None:
        return None
    machine_l = machine.lower()
    aliases = {"amd64": "x86_64", "arm64": "aarch64", "x86-64": "x86_64", "armv8l": "aarch64", "armv8a": "aarch64"}
    machine_norm = aliases.get(machine_l, machine_l)
    for need in required:
        if aliases.get(need.lower(), need.lower()) == machine_norm:
            return None
    return f"Needs a {', '.join(sorted(required))} machine; this one is {machine}."


def _compare_flags(required: set[str], flags: set[str] | None) -> str | None:
    if not required or flags is None:
        return None
    missing = {flag.upper() for flag in required} - {flag.upper() for flag in flags}
    if missing:
        return f"Needs a CPU with {', '.join(sorted(missing))}; this one does not have it."
    return None


class HardwareGate:
    def __init__(self, models_dir: Path, probe: Callable[[Path], dict] = hardware.probe) -> None:
        self.models_dir = Path(models_dir)
        self.probe = probe  # injectable: tests pass a fake machine

    def check_install(self, entry: ModelEntry, quant: str, engine: str) -> Verdict:
        """May this build be downloaded here? Blocks on a proven shortfall of RAM, VRAM, GPU, CPU flags,
        architecture or disk; an unreadable value warns instead."""
        machine = self.probe(self.models_dir)
        need, requires = need_of(entry, quant)
        warnings: list[str] = []

        # RAM check
        if machine["ram_total_mb"] is None:
            warnings.append("Total memory could not be read, so RAM was not checked.")
        elif need > machine["ram_total_mb"]:
            return Verdict(False, f"Needs about {need} MB of memory; this machine has {machine['ram_total_mb']} MB.")

        # GPU requirement check
        gpu = machine.get("gpu")
        if requires.gpu and gpu is None:
            return Verdict(False, "Needs an NVIDIA GPU; none is visible to this container.")

        # VRAM check (when GPU is required or using GPU for VRAM-based build)
        if requires.vram_mb and gpu is not None:
            vram_need = requires.vram_mb
            if vram_need > gpu["vram_total_mb"] * VRAM_SHARE:
                return Verdict(False, f"Needs about {vram_need} MB of GPU memory; this card has {gpu['vram_total_mb']} MB.")

        # CPU flags check
        flags = set(machine.get("cpu_flags", [])) if machine.get("cpu_flags_readable", True) else None
        flags_needed = _flags_needs(entry, quant, engine)
        if flags is None:
            if flags_needed:
                warnings.append(f"CPU flags could not be read, so {', '.join(sorted(f.upper() for f in flags_needed))} could not be checked.")
        elif reason := _compare_flags(flags_needed, flags):
            return Verdict(False, reason)

        # Architecture check
        machine_arch = machine.get("arch")
        if machine_arch is None:
            if requires.arch:
                warnings.append("The architecture could not be read, so it was not checked.")
        elif reason := _compare_arch(requires.arch, machine_arch):
            return Verdict(False, reason)

        # Disk space check
        disk = machine.get("disk_free_mb")
        if disk is None:
            warnings.append("Free disk could not be read, so it was not checked.")
        elif disk < entry.build(quant).file_mb:
            return Verdict(False, f"Needs {entry.build(quant).file_mb} MB of disk; {disk} MB are free.")

        return Verdict(True, "", "; ".join(warnings))

    def check_activate(self, entry: ModelEntry, quant: str, engine: str,
                       others: list[tuple[ModelEntry, str, str]]) -> Verdict:
        """May this build be loaded into a slot now? The sum of its need and every other filled slot's need must fit
        into total memory (RAM) times headroom; a GPU-required build sums VRAM instead. Unreadable values warn."""
        machine = self.probe(self.models_dir)
        requires = entry.build(quant).requires

        total, label, share = machine["ram_total_mb"], "memory", RAM_SHARE
        if requires.gpu:
            gpu = machine.get("gpu")
            if gpu is None:
                return Verdict(False, "Needs an NVIDIA GPU; none is visible to this container.")
            total, label, share = gpu["vram_total_mb"], "GPU memory", VRAM_SHARE

        if total is None:
            return Verdict(True, warning=f"{label.capitalize()} total could not be read, so activation was not checked.")

        # The sum of this build's need and every other filled slot's need.
        # GPU builds share VRAM, the others share RAM: only the same pool adds up.
        sum_need = 0
        for item, item_quant in [(entry, quant), *((other, q) for other, q, _ in others)]:
            need, needs = need_of(item, item_quant)
            if needs.gpu == requires.gpu:
                sum_need += (needs.vram_mb or need) if needs.gpu else need

        if sum_need > total * share:
            return Verdict(False, f"{sum_need} MB of {label} would be in use; this machine has {total} MB, and {round(share * 100)}% is the limit.")

        return Verdict(True)