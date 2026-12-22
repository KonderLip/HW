import json
import logging
from datetime import UTC, datetime

import settings
from observability.tracing import trace_id

logger = logging.getLogger(__name__)


def log_prediction(item_id: int, result: bool, endpoint: str) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "trace_id": trace_id.get(),
        "item_id": item_id,
        "result": result,
        "endpoint": endpoint,
    }
    try:
        settings.LOGS_DIR.mkdir(exist_ok=True)
        with (settings.LOGS_DIR / "predictions.jsonl").open(
            "a", encoding="utf-8"
        ) as log:
            log.write(json.dumps(record) + "\n")
    except OSError:
        logger.exception("Не удалось записать решение по объявлению %s", item_id)
