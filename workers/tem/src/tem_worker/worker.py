"""TEM-XL/2 class-conditional ImageNet image generation on the GPU.

TEM (Transformer Energy Model, arXiv 2610.31889) makes a 256x256 PNG for one of
the 1000 ImageNet classes: Langevin sampling from noise in the Stable Diffusion
VAE latent space, then a VAE decode. The sampler, defaults (60 steps, step size
500, fresh noise per call) and class matching come from the old IMG_TEM_Model
service; steps, step size and seed are not exposed here.

The model code (``tem.py``, github.com/int-lee/TEM at a pinned commit, no
upstream license) is vendored into the image at build time by the Dockerfile,
never fetched at run time. Weights are loaded only from the read-only weights
volume. One generation runs at a time (the shared worker lock); one run takes
about 7 s on the RTX 4050.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import secrets
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worker_common import RunRequest, RunResult, Worker, WorkerError

if TYPE_CHECKING:
    from numpy import ndarray

CHECKPOINT_FILE = "TEM-XL-2_imagenet256_ema.pth"
CHECKPOINT_SHA256 = "02eee5f8d90a633055ae0441559ee5ae89928bc1cb4dfa931ae3bae2ba55e4f8"  # Google Drive file: verify it
VAE_SCALE = 0.18215
LATENT_SIZE, LATENT_CHANNELS = 32, 4
NOISE_STD, CLIP_NORM = 0.05, 100.0  # the paper's values for 256 px
STEPS, STEP_SIZE = 60, 500.0  # the old service's defaults; not request fields
SIZE = "256x256"
NUM_CLASSES = 1000
MODEL_CODE_DIR = Path("/app/_tem_code")

# Class names come from torchvision (the old service's source) at load time and
# fall back to bare ids when it does not ship them.
EXAMPLE_CLASS_IDS = (207, 933, 779)  # golden retriever, school bus, volcano


def _class_names() -> list[str]:
    try:
        from torchvision.models._meta import _IMAGENET_CATEGORIES

        names = list(_IMAGENET_CATEGORIES)
    except Exception:  # names are a convenience; numeric ids always work
        return [f"class {i}" for i in range(NUM_CLASSES)]
    if len(names) != NUM_CLASSES:
        raise WorkerError(503, f"expected {NUM_CLASSES} ImageNet class names, got {len(names)}")
    return names


def _load_sampler(path: Path) -> tuple[tuple[Any, Any], list[str]]:
    """Blocking load of the TEM model and the VAE from the weights folder."""
    import torch

    if not (MODEL_CODE_DIR / "tem.py").is_file():
        raise WorkerError(503, "the vendored TEM model code is missing from the image")
    if str(MODEL_CODE_DIR) not in sys.path:
        sys.path.insert(0, str(MODEL_CODE_DIR))
    if not torch.cuda.is_available():
        raise WorkerError(503, "TEM needs an NVIDIA GPU (CUDA is unavailable)")

    checkpoint = path / CHECKPOINT_FILE
    if not checkpoint.is_file():
        raise WorkerError(409, f"weights missing: {CHECKPOINT_FILE} is not under the model folder")
    vae_ok = (path / "vae" / "config.json").is_file() and (
        (path / "vae" / "diffusion_pytorch_model.safetensors").is_file()
        or (path / "vae" / "diffusion_pytorch_model.bin").is_file()
    )
    if not vae_ok:
        raise WorkerError(409, "weights missing: the VAE files are not under the model folder")

    with checkpoint.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != CHECKPOINT_SHA256:
            raise WorkerError(409, "the TEM checkpoint does not match the published SHA-256; download it again")

    from diffusers import AutoencoderKL
    from tem import build_tem

    data = torch.load(checkpoint, map_location="cpu", mmap=True, weights_only=True)
    state = {key.removeprefix("module."): value for key, value in data["ema_model_state_dict"].items()}
    heads = tuple(data["head_layers"]) if data.get("head_layers") is not None else None
    model = build_tem("XL", input_size=LATENT_SIZE, in_channels=LATENT_CHANNELS,
                      num_classes=state["y_embedder.embedding_table.weight"].shape[0], patch_size=2,
                      num_energy_heads=3, head_layers=heads)
    model.load_state_dict(state)
    model = model.to("cuda").eval().requires_grad_(False)
    # The VAE was downloaded next to the checkpoint by the router (worker.json
    # lists the files under vae/), so no Hub access is needed here.
    vae = AutoencoderKL.from_pretrained(path / "vae", local_files_only=True).to("cuda").eval().requires_grad_(False)
    return (model, vae), _class_names()


def _resolve_class(prompt: str, classes: list[str]) -> int:
    """The class id for a numeric id 0 to 999 or a class label, matched case-insensitively.

    A label matches one comma part exactly first, else the one class that contains the
    text (the old service's resolve_class). 0 or several matches are refused.
    """
    text = prompt.strip()
    if text.isascii() and text.isdigit():
        class_id = int(text)
        if class_id < len(classes):
            return class_id
        raise WorkerError(422, f"class id must be 0 to {len(classes) - 1}")

    needle = text.lower()
    exact = [i for i, name in enumerate(classes)
             if needle in {part.strip().lower() for part in name.split(",")}]
    found = exact or [i for i, name in enumerate(classes) if needle and needle in name.lower()]
    examples = ", ".join(f"{i} ({classes[i]})" for i in EXAMPLE_CLASS_IDS)
    if not found:
        raise WorkerError(
            422,
            "TEM is class-conditional: the prompt must be one of the 1000 ImageNet classes "
            f"or a class id 0 to 999, not free text. Examples: {examples}.",
        )
    if len(found) > 1:
        listed = ", ".join(classes[i] for i in found[:5])
        raise WorkerError(
            422,
            f"{prompt!r} matches {len(found)} ImageNet classes ({listed}, ...); "
            "send the numeric class id instead.",
        )
    return found[0]


def _generate(model: Any, vae: Any, class_id: int, seed: int) -> bytes:
    """Blocking Langevin sampling and VAE decode; returns PNG bytes."""
    import numpy as np
    import torch
    from PIL import Image

    dev = torch.device("cuda")
    gen = torch.Generator(device=dev).manual_seed(seed)
    x = torch.randn(1, LATENT_CHANNELS, LATENT_SIZE, LATENT_SIZE, device=dev, generator=gen)
    label = torch.tensor([class_id], device=dev)
    for step in range(STEPS):
        x.requires_grad_(True)
        if step < STEPS - 1:  # the last step is noise-free
            x = x + torch.randn(x.shape, device=dev, generator=gen) * NOISE_STD
        with torch.autocast(dev.type, dtype=torch.bfloat16, enabled=dev.type == "cuda"):
            energy = model(x, label)
        grad = torch.autograd.grad(energy.sum(), x)[0]
        x = x - STEP_SIZE * grad
        norm = x.flatten(1).norm(dim=1).view(-1, 1, 1, 1)
        x = (x * torch.clamp(CLIP_NORM / norm, max=1.0)).detach()
    with torch.no_grad():
        pixels = (vae.decode(x / VAE_SCALE).sample * 127.5 + 128.0).clamp(0, 255)
    array: ndarray = pixels[0].permute(1, 2, 0).to(torch.uint8).cpu().numpy()
    buffer = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(array)).save(buffer, "PNG")
    return buffer.getvalue()


class TemWorker(Worker):
    """Serve one TEM build at a time using the shared worker lock."""

    slot = "image"
    BUILD = "ema"  # the one build; the router sends it in the load options (self.quant is the base class's)

    def __init__(self) -> None:
        super().__init__()
        self._loaded: tuple[Any, Any] | None = None
        self._classes: list[str] = []

    async def load(self, path: str, options: dict[str, Any]) -> None:
        quant = options.get("quant")
        if quant is not None and quant != self.BUILD:
            raise WorkerError(422, f"quant must be {self.BUILD!r}")
        try:
            loaded, classes = await asyncio.to_thread(_load_sampler, Path(path))
        except WorkerError:
            raise
        except FileNotFoundError as exc:
            raise WorkerError(409, "weights missing for the TEM build") from exc
        except Exception as exc:
            raise WorkerError(503, "TEM failed to load") from exc
        self._loaded = loaded
        self._classes = classes

    async def unload(self) -> None:
        self._loaded = None
        self._classes = []

    async def run(self, request: RunRequest) -> RunResult:
        if self._loaded is None:
            raise WorkerError(503, "nothing loaded")
        if request.route != "/v1/images/generations":
            raise WorkerError(422, f"unknown route {request.route!r}")

        payload = request.json or {}
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise WorkerError(422, "prompt must be a non-empty string: an ImageNet class label or id 0 to 999")
        if payload.get("response_format", "b64_json") != "b64_json":
            raise WorkerError(422, 'only response_format "b64_json" is supported')
        size = payload.get("size")
        if size is not None and size != SIZE:
            raise WorkerError(422, f"TEM only makes {SIZE} images; size must be {SIZE!r}")
        n = payload.get("n", 1)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 4:
            raise WorkerError(422, "n must be an integer between 1 and 4")

        class_id = _resolve_class(prompt, self._classes)
        model, vae = self._loaded
        data = []
        for _ in range(n):  # in sequence: one GPU sampling at a time, about 7 s each
            # Fresh noise per image, as in the old service; the seed is not exposed.
            seed = secrets.randbelow(2**32)
            png = await asyncio.to_thread(_generate, model, vae, class_id, seed)
            data.append({"b64_json": base64.b64encode(png).decode("ascii")})
        body = json.dumps({"created": int(time.time()), "data": data}).encode("utf-8")
        return RunResult(body=body, media_type="application/json")
