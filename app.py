"""DiscDrive entry point.

Run the web server:

    uv run uvicorn app:app --host 0.0.0.0 --port 3000

Run the CLI (same file, for convenience). It talks to a running server:

    python app.py up ./photo.jpg /backups/photo.jpg
    python app.py down /backups/photo.jpg ./photo.jpg
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

CLI_COMMANDS = {"up", "down", "ls", "mkdir", "mv", "rm", "search", "stats"}

_args = sys.argv[1:]
_is_cli = bool(_args) and (
    _args[0].startswith("-") or any(arg in CLI_COMMANDS for arg in _args)
)

if not _is_cli:
    from discdrive.main import create_app

    app = create_app()


def _run_server() -> None:
    import uvicorn

    from discdrive.config import get_settings

    settings = get_settings()
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    if _is_cli:
        from discdrive.cli import main

        raise SystemExit(main())
    _run_server()
