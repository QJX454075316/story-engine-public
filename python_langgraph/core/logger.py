"""
Structured JSON logger for Story OS.

Outputs JSON log records to stderr (stdout is reserved for the JSONL stdio protocol).
Each record includes a correlation `turn_id` so all logs from one agent turn can be linked.

Usage:
    from .logger import get_logger, turn_id_var
    logger = get_logger(__name__)
    logger.info("something happened", extra={"key": "value"})
"""

import json
import logging
import os
import sys
import contextvars
from datetime import datetime, timezone

turn_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("turn_id", default="")


_STANDARD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "module": record.name,
            "msg": record.getMessage(),
        }
        tid = turn_id_var.get("")
        if tid:
            entry["turn_id"] = tid
        for key, val in record.__dict__.items():
            if key not in _STANDARD_ATTRS and key != "message":
                entry[key] = val
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = str(record.exc_info[1])
        return json.dumps(entry, ensure_ascii=False, default=str)


_configured = False


def get_logger(name: str) -> logging.Logger:
    global _configured
    if not _configured:
        _configured = True
        root = logging.getLogger("story_os")
        root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
        root.propagate = False

    if name.startswith("python_langgraph."):
        name = name[len("python_langgraph."):]
    logger = logging.getLogger(f"story_os.{name}")
    return logger
