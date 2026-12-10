"""LocalRouter settings needed before startup."""

import os
from pathlib import Path

_PROJECT_ROOT = Path(__file__).absolute().parents[2]


class Config:
    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 29656,
        data_dir: Path = Path("data"),
        models_dir: Path | None = None,
        configs_dir: Path = Path("configs/models"),
        web_dir: Path = Path("web"),
        ollama_url: str = "http://ollama:11434",
    ) -> None:
        self.host = host
        self.port = port
        self.data_dir = _PROJECT_ROOT / data_dir
        self.models_dir = self.data_dir / "models" if models_dir is None else _PROJECT_ROOT / models_dir
        self.configs_dir = _PROJECT_ROOT / configs_dir
        self.web_dir = _PROJECT_ROOT / web_dir
        self.ollama_url = ollama_url

    @classmethod
    def from_env(cls) -> "Config":
        models_dir = os.getenv("SERVICE_MODELS_DIR")
        return cls(
            host=os.getenv("SERVICE_HOST", "0.0.0.0"),
            port=int(os.getenv("SERVICE_PORT", "29656")),
            data_dir=Path(os.getenv("SERVICE_DATA_DIR", "data")),
            models_dir=Path(models_dir) if models_dir is not None else None,
            configs_dir=Path(os.getenv("SERVICE_CONFIGS_DIR", "configs/models")),
            web_dir=Path(os.getenv("SERVICE_WEB_DIR", "web")),
            ollama_url=os.getenv("SERVICE_OLLAMA_URL", "http://ollama:11434"),
        )
