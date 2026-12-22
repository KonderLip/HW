import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

import settings

trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)


@contextmanager
def bind_trace(value: str | None):
    # Значение должно без потерь пройти через HTTP и заголовки Kafka.
    if (
        not value
        or len(value) > 128
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        value = uuid4().hex
    token = trace_id.set(value)
    try:
        yield value
    finally:
        trace_id.reset(token)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "service": self.service,
            "level": record.levelname,
            "trace_id": trace_id.get(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


def configure_logging(service: str) -> None:
    settings.LOGS_DIR.mkdir(exist_ok=True)
    log = logging.FileHandler(
        settings.LOGS_DIR / f"{service}.jsonl", encoding="utf-8", delay=True
    )
    stream = logging.StreamHandler()
    formatter = JsonFormatter(service)
    for handler in (stream, log):
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[stream, log], force=True)
    if service == "api":
        for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
            logger = logging.getLogger(name)
            logger.handlers.clear()
            logger.propagate = True
