"""File logging for the backend.

The app used ``logging`` from the start but never configured a handler, so every
warning and every uncaught traceback went to a terminal that was usually closed.
Diagnosing a stall then came down to sampling CPU and VRAM from outside, which
is guesswork. One rotating file fixes that.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(log_dir: Path, *, level: int = logging.INFO) -> None:
    handlers = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler, RotatingFileHandler)
    ]
    root = logging.getLogger()
    if root.level > level or not root.handlers:
        root.setLevel(level)
    if handlers:
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_dir / "api.log",
        maxBytes=8 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(handler)
