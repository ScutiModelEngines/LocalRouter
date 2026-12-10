"""Start the LocalRouter HTTP server."""

import uvicorn

from .app import create_app
from .config import Config


def main() -> None:
    config = Config.from_env()
    uvicorn.run(create_app(config), host=config.host, port=config.port)


if __name__ == "__main__":
    main()
