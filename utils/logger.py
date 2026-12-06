"""Centralized PII-redacted logging for Sahulat AI."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from utils.security import redact_pii

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LOG_DIR = _PROJECT_ROOT / "logs"
_LOG_FILE = _LOG_DIR / "sahulat.log"


class PIIRedactingFormatter(logging.Formatter):
    """Logging formatter that scrubs PII from every formatted log record."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_pii(formatted)


def get_logger(name: str = "sahulat_ai") -> logging.Logger:
    """Return a configured logger writing PII-redacted logs to logs/sahulat.log."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    level_name = os.getenv("SAHULAT_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logger.setLevel(level)

    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    formatter = PIIRedactingFormatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(logging.WARNING)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    logger.propagate = False
    return logger
