"""Adapter for model workers running in separate containers."""

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import httpx

from ..core.errors import BackendBusy, BackendRejected, BackendUnavailable, Conflict, Invalid
from ..core.interfaces import Backend
from ..core.records import ModelEntry
from ..core.run import RunRequest, RunResult, Runner
from ..progress import Progress

HUB = "https://huggingface.co"
TIMEOUT = httpx.Timeout(300.0, connect=10.0)


async def _worker_url(url_for: Callable[[str], str], service: str) -> str:
    override = await asyncio.to_thread(url_for, service)
    return (override or "").strip().rstrip("/") or f"http://worker-{service}:8000"


def _relative_path(value: str) -> str:
    if "\\" in value or ":" in value or any(part in ("", ".", "..") for part in value.split("/")):
        raise Invalid("Worker weight paths must be relative to the models directory")
    return value


class WorkerRunner:
    """Send the shared run request as multipart and return the worker's bytes."""

    def __init__(self, client: httpx.AsyncClient, url_for: Callable[[str], str], service: str, model: str) -> None:
        self._client = client
        self._url_for = url_for
        self._service = service
        self._model = model
        self.label = f"local:worker:{service}"

    async def run(self, request: RunRequest) -> RunResult:
        url = await _worker_url(self._url_for, self._service)
        # The worker's multipart parser expects meta as a text field and requires model.
        meta = json.dumps({"route": request.route, "model": self._model, "json": request.json, "form": request.form})
        files = [("meta", (None, meta.encode("utf-8"), "application/json"))]
        files.extend((file.field, (file.filename, file.data, file.media_type)) for file in request.files)

        label = f"Worker worker-{self._service}"
        try:
            response = await self._client.post(f"{url}/run", files=files, timeout=TIMEOUT)
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise BackendUnavailable(f"{label} is unreachable") from error

        status = response.status_code
        if response.is_success:
            return RunResult(response.content, response.headers.get("content-type", "application/octet-stream"), status)
        if status in (429, 503):
            raise BackendBusy(f"{label} is busy ({status})")
        if status == 404 or status >= 500 or response.is_redirect:
            raise BackendUnavailable(f"{label} failed with {status}")
        detail = ""
        if status not in (401, 403):
            try:
                detail = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                pass
        if isinstance(detail, str) and detail:
            raise BackendRejected(status, f"{label} refused the request ({status}): {detail[:200]}")
        raise BackendRejected(status, f"{label} refused the request ({status})")


class WorkerEngine:
    """Manage HTTP workers and the weights they read from the shared volume."""

    name = "worker"

    def __init__(
        self,
        client: httpx.AsyncClient,
        models_dir: Path,
        catalog: dict[str, ModelEntry],
        url_for: Callable[[str], str],
        options_for: Callable[[str, str], dict[str, int]] | None = None,
    ) -> None:
        self._client = client
        self._models_dir = Path(models_dir)
        self._catalog = catalog
        self._url_for = url_for
        self._options_for = options_for
        self._weights_lock = asyncio.Lock()

    def _build_options(self) -> Iterator[dict[str, str]]:
        for entry in self._catalog.values():
            for build in entry.builds:
                if "worker" in build.engines:
                    yield build.engines["worker"]

    async def statuses(self) -> list[dict]:
        services = sorted({options["service"] for options in self._build_options()})
        results = await asyncio.gather(*(self._healthy(service) for service in services))
        return [{"name": service, "healthy": healthy} for service, healthy in zip(services, results)]

    async def health(self) -> bool:
        return all(status["healthy"] for status in await self.statuses())

    async def _healthy(self, service: str) -> bool:
        url = await _worker_url(self._url_for, service)
        try:
            response = await self._client.get(f"{url}/health", timeout=5.0)
        except (httpx.HTTPError, httpx.InvalidURL):
            return False
        return response.status_code == 200

    async def load(self, entry: ModelEntry, quant: str) -> None:
        options = entry.options(quant, self.name)
        service = options["service"]
        url = await _worker_url(self._url_for, service)
        extra = {key: value for key, value in options.items() if key not in ("service", "repo", "files", "path", "base_url")}
        # Saved per-model speed options (cpu_threads for whisper) go into the worker's /load options.
        if service == "whisper" and self._options_for is not None:
            saved = await asyncio.to_thread(self._options_for, entry.name, self.name)
            extra.update(saved)
        # The current Whisper worker reads these values from options.
        extra.update(quant=quant, quant_model=options["repo"])
        body = {"model": entry.name, "quant": quant, "path": _relative_path(options["path"]), "options": extra}
        hint = f"Worker worker-{service} could not load {entry.name}. Check compose profile {service!r} is running."
        try:
            response = await self._client.post(f"{url}/load", json=body, timeout=TIMEOUT)
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise BackendUnavailable(hint) from error

        status = response.status_code
        if status == 409:
            raise Conflict(f"Worker worker-{service} could not find the weights for {entry.name}")
        if status == 404 or status >= 500 or response.is_redirect:
            raise BackendUnavailable(hint)
        if status == 429:
            raise BackendBusy(f"Worker worker-{service} is busy ({status})")
        if not response.is_success:
            raise BackendRejected(status, f"Worker worker-{service} load refused ({status})")

    async def unload(self, entry: ModelEntry, quant: str) -> None:
        service = entry.options(quant, self.name)["service"]
        url = await _worker_url(self._url_for, service)
        try:
            response = await self._client.post(f"{url}/unload", json={}, timeout=30.0)
        except (httpx.HTTPError, httpx.InvalidURL):
            return
        if response.status_code in (429, 503):
            raise BackendBusy(f"Worker worker-{service} is busy ({response.status_code})")
        if not response.is_success and response.status_code != 404:
            raise BackendUnavailable(f"Worker worker-{service} unload failed ({response.status_code})")

    def _targets(self, options: dict[str, str]) -> list[tuple[str, Path, str]]:
        """(name, local path, own URL or "") for each file; a "name=URL" entry has its own source."""
        root = self._models_dir.resolve()
        base = root / _relative_path(options["path"])
        resolved_base = base.resolve()
        if resolved_base == root or not resolved_base.is_relative_to(root):
            raise Invalid("Worker weight directory must stay below the models directory")
        entries = [entry.strip().partition("=") for entry in options["files"].split(",")]
        targets = [(name, base / _relative_path(name), url) for name, _, url in entries]
        if any(not path.resolve().is_relative_to(resolved_base) for _, path, _ in targets):
            raise Invalid("Worker weight files must stay below their weight directory")
        return targets

    async def downloaded(self) -> set[str]:
        def scan() -> set[str]:
            downloaded = set()
            for options in self._build_options():
                try:
                    targets = self._targets(options)
                    if all(path.is_file() for _, path, _ in targets):
                        downloaded.add(f"{options['path']}#{options['files']}")
                except (Invalid, OSError, RuntimeError):
                    continue
            return downloaded

        return await asyncio.to_thread(scan)

    async def download(self, entry: ModelEntry, quant: str, progress: Progress) -> None:
        options = entry.options(quant, self.name)
        base_url = options.get("base_url")
        source = "Weight server"
        if base_url is None:
            repo = quote(_relative_path(options["repo"]), safe="/")
            revision = quote(options.get("revision", "main"), safe="")
            base_url = f"{HUB}/{repo}/resolve/{revision}"
            source = "Hugging Face"
        base_url = base_url.rstrip("/")
        async with self._weights_lock:
            try:
                targets = await asyncio.to_thread(self._targets, options)
                for name, target, own_url in targets:
                    url = own_url or f"{base_url}/{quote(name, safe='/')}"
                    await self._download_file(url, target, f"{options['path']}/{name}", progress, "Weight server" if own_url else source)
            except (httpx.HTTPError, httpx.InvalidURL, OSError) as error:
                raise BackendUnavailable(f"Could not download worker weights for {entry.name}") from error
            finally:
                progress.finish()

    async def _download_file(self, url: str, target: Path, label: str, progress: Progress, source: str) -> None:
        def create_partial() -> Path:
            target.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as partial:
                return Path(partial.name)

        partial = await asyncio.to_thread(create_partial)
        try:
            async with self._client.stream("GET", url, follow_redirects=True, timeout=TIMEOUT) as response:
                if response.status_code != 200:
                    raise BackendUnavailable(f"{source} returned {response.status_code} for {label}")
                total = response.headers.get("content-length", "")
                progress.start(label, int(total) if total.isascii() and total.isdecimal() else None)
                done = 0
                async for chunk in response.aiter_bytes(1 << 20):
                    await asyncio.to_thread(self._append, partial, chunk)
                    done += len(chunk)
                    progress.set(done)
            await asyncio.to_thread(partial.replace, target)
        finally:
            await asyncio.to_thread(partial.unlink, missing_ok=True)

    @staticmethod
    def _append(path: Path, chunk: bytes) -> None:
        with path.open("ab") as output:
            output.write(chunk)

    async def delete(self, entry: ModelEntry, quant: str) -> None:
        options = entry.options(quant, self.name)

        def unlink() -> None:
            for _, path in self._targets(options):
                path.unlink(missing_ok=True)

        async with self._weights_lock:
            try:
                await asyncio.to_thread(unlink)
            except OSError as error:
                raise BackendUnavailable(f"Could not delete worker weights for {entry.name}") from error

    def backend(self, entry: ModelEntry, quant: str) -> Backend:
        raise Invalid("Worker engines do not support chat")

    def runner(self, entry: ModelEntry, quant: str) -> Runner:
        return WorkerRunner(self._client, self._url_for, entry.options(quant, self.name)["service"], entry.name)
