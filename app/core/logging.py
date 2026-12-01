"""Structured logging with redaction of secrets."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

SECRET_PATTERN = re.compile(
    r"(api[_-]?key|api[_-]?secret|authorization|token|password|passphrase|secret|signature)",
    re.IGNORECASE,
)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if SECRET_PATTERN.search(message):
            record.msg = re.sub(
                r"(?i)(api[_-]?key|api[_-]?secret|authorization|token|password|passphrase|secret|signature)"
                r"(['\"\s:=]+)([^\s,'\"}]+)",
                r"\1\2<REDACTED>",
                message,
            )
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", json_output: bool = False) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactingFilter())
    handler.setFormatter(JsonFormatter() if json_output else logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
    ))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    logging.getLogger("httpx").setLevel(logging.WARNING)


logger = logging.getLogger("santo")
