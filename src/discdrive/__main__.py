"""Run the DiscDrive web server with ``python -m discdrive``."""

from __future__ import annotations

import uvicorn

from discdrive.config import get_settings
from discdrive.main import create_app


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
