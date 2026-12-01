"""Small structured logging and request correlation helpers for the demo API."""
from __future__ import annotations

import contextvars
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any


correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trustchain_correlation_id", default="-")
logger = logging.getLogger("trustchain")


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            "correlation_id": correlation_id_var.get(),
        }
        fields = getattr(record, "event_fields", None)
        if isinstance(fields, dict):
            event.update(fields)
        return json.dumps(event, sort_keys=True, separators=(",", ":"), default=str)


def configure_logging() -> None:
    if not any(getattr(handler, "_trustchain_json", False) for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler._trustchain_json = True  # type: ignore[attr-defined]
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    level = logging.getLevelName(os.getenv("LOG_LEVEL", "INFO").strip().upper())
    logger.setLevel(level if isinstance(level, int) else logging.INFO)
    logger.propagate = False


def log_event(level: int, event: str, **fields: Any) -> None:
    logger.log(level, event, extra={"event_fields": fields})
