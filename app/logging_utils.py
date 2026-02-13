import logging
from typing import Optional


class SimpleLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        level = record.levelname
        message = record.getMessage()
        return f"[{level}] {message}"


def configure_logging(level: int = logging.INFO, handler: Optional[logging.Handler] = None) -> None:
    root = logging.getLogger()
    root.setLevel(level)

    if handler is None:
        logging.basicConfig(level=level, format="[%(levelname)s] %(message)s")
        return

    handler.setLevel(level)
    handler.setFormatter(SimpleLogFormatter())

    if not any(isinstance(h, type(handler)) for h in root.handlers):
        root.addHandler(handler)
