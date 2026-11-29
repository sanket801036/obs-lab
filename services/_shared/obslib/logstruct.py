"""Structured JSON logging.

Every service logs one JSON object per line to stdout. Promtail ships these
to Loki, so the field names here are the labels/filters we query with LogQL.
"""
import json
import logging
import os
import sys
import time


SERVICE = os.getenv("SERVICE_NAME", "unknown")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "service": SERVICE,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        # anything passed via logger.info("x", extra={"extra_fields": {...}})
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update(extra)
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(level: str | None = None) -> logging.Logger:
    level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # uvicorn has its own handlers; force it through ours so every line is JSON
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    # Third-party loggers that are informative once and noise forever. httpx
    # logs a line per outbound request at INFO: on a service that polls 20
    # containers every 15 seconds that is ~80 lines a minute of pure volume,
    # which both hides real events and fills the Loki volume for no benefit.
    # Their warnings and errors still come through.
    for noisy in ("httpx", "httpcore", "urllib3", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return logging.getLogger(SERVICE)


def log(logger: logging.Logger, level: str, msg: str, **fields) -> None:
    """logger shortcut that puts arbitrary fields into the JSON line."""
    logger.log(getattr(logging, level.upper()), msg, extra={"extra_fields": fields})
