"""What this machine (or container) can give a model: RAM, CPU flags and architecture, free disk, NVIDIA GPU.

Read with the standard library only (no psutil): `nvidia-smi` for the GPU, `/proc/meminfo` or Windows'
`GlobalMemoryStatusEx` for memory, `/proc/cpuinfo` or `platform` for flags and architecture, `shutil.disk_usage`
for free disk. Every field is None when it cannot be read, and the gate must treat None as "unknown, do not block".
Callers wrap `probe` in `asyncio.to_thread`: `nvidia-smi` is a subprocess."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _ram_mb() -> tuple[int | None, int | None]:
    """(total, available) in MB."""
    try:
        if os.name == "nt":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tpage", ctypes.c_ulonglong), ("apage", ctypes.c_ulonglong),
                            ("tvirt", ctypes.c_ulonglong), ("avirt", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]

            status = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.total // 2**20, status.avail // 2**20
        values = {}
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                key, _, rest = line.partition(":")
                values[key] = int(rest.split()[0]) // 1024  # kB to MB
        return values["MemTotal"], values["MemAvailable"]
    except (OSError, KeyError, ValueError, AttributeError):
        return None, None


def cpu_flags() -> set[str] | None:
    """CPU feature flags of this machine (Linux, also inside a container: it shows the host's CPU); None when
    unreadable (Windows has no /proc/cpuinfo, so flags count as unknown there)."""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith(("flags", "Features")):
                return set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return None


def architecture() -> str | None:
    """Machine architecture ("x86_64", "aarch64", ...); None when it cannot be read."""
    try:
        return platform.machine() or None
    except Exception:  # pragma: no cover - platform.machine never fails in practice
        return None


def free_disk_mb(folder: Path) -> int | None:
    """Free bytes on the disk that holds `folder`, in MB; None when the folder does not exist or cannot be read."""
    try:
        return shutil.disk_usage(folder).free // 2**20
    except OSError:
        return None


def _gpu() -> dict[str, Any] | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.free,compute_cap", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, check=True).stdout.splitlines()
        name, total, free, cap = [part.strip() for part in out[0].split(",")]
        return {"name": name, "vram_total_mb": int(total), "vram_free_mb": int(free), "compute_capability": cap}
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


def probe(models_dir: Path) -> dict[str, Any]:
    total, available = _ram_mb()
    return {"cpu_cores": os.cpu_count(), "cpu_flags": sorted(cpu_flags() or []), "cpu_flags_readable": cpu_flags() is not None,
            "arch": architecture(), "ram_total_mb": total, "ram_available_mb": available,
            "disk_free_mb": free_disk_mb(models_dir), "gpu": _gpu()}


def describe(hardware: dict[str, Any] | None) -> str:
    """One line for the admin page."""
    if hardware is None:
        return "Hardware could not be read."
    memory = ("unknown" if hardware["ram_total_mb"] is None
              else f"{hardware['ram_available_mb']} MB of {hardware['ram_total_mb']} MB memory free")
    disk = "disk unknown" if hardware["disk_free_mb"] is None else f"{hardware['disk_free_mb']} MB of disk free"
    gpu = hardware["gpu"]
    card = f"{gpu['name']} with {gpu['vram_free_mb']} MB of {gpu['vram_total_mb']} MB GPU memory free" if gpu else "no NVIDIA GPU"
    arch = f", {hardware['arch']}" if hardware["arch"] else ""
    return f"This machine: {hardware['cpu_cores']} CPU cores{arch}, {memory}, {disk}, {card}."
