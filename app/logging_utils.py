import logging
from logging.handlers import RotatingFileHandler
import sys
from typing import Optional

from app.utils import get_user_data_dir


class SimpleLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        level = record.levelname
        message = record.getMessage()
        return f"[{level}] {message}"


def configure_logging(level: int = logging.INFO, handler: Optional[logging.Handler] = None) -> None:
    root = logging.getLogger()
    root.setLevel(level)

    if handler is None:
        if getattr(sys, "frozen", False):
            log_path = get_user_data_dir() / "logs" / "server.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                log_path,
                maxBytes=2_000_000,
                backupCount=4,
                encoding="utf-8",
            )
        else:
            logging.basicConfig(level=level, format="[%(levelname)s] %(message)s")
            return

    handler.setLevel(level)
    if isinstance(handler, RotatingFileHandler):
        handler.setFormatter(
            logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s")
        )
    else:
        handler.setFormatter(SimpleLogFormatter())

    if not any(isinstance(existing, type(handler)) for existing in root.handlers):
        root.addHandler(handler)
