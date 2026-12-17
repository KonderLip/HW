import os
from pathlib import Path

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
REQUESTS_TOPIC = "moderation.requests"
DLQ_TOPIC = "moderation.requests.dlq"
LOGS_DIR = Path(__file__).resolve().parent / "logs"

MODEL_DELAY_MIN_S = float(os.getenv("MODEL_DELAY_MIN_S", "0.1"))
MODEL_DELAY_MAX_S = float(os.getenv("MODEL_DELAY_MAX_S", "6"))
MODEL_FAILURE_RATE = float(os.getenv("MODEL_FAILURE_RATE", "0"))
MODEL_TIMEOUT_S = float(os.getenv("MODEL_TIMEOUT_S", "3"))
MODEL_MAX_CONCURRENCY = int(os.getenv("MODEL_MAX_CONCURRENCY", "64"))
MODEL_QUEUE_TIMEOUT_S = float(os.getenv("MODEL_QUEUE_TIMEOUT_S", "0.02"))
PG_POOL_ACQUIRE_TIMEOUT_S = float(os.getenv("PG_POOL_ACQUIRE_TIMEOUT_S", "0.3"))
WORKER_METRICS_PORT = int(os.getenv("WORKER_METRICS_PORT", "8001"))

if not 0 <= MODEL_DELAY_MIN_S <= MODEL_DELAY_MAX_S:
    raise ValueError("Expected 0 <= MODEL_DELAY_MIN_S <= MODEL_DELAY_MAX_S")
if not 0 <= MODEL_FAILURE_RATE <= 1:
    raise ValueError("MODEL_FAILURE_RATE must be between 0 and 1")
if MODEL_MAX_CONCURRENCY < 0 or not 0 <= MODEL_QUEUE_TIMEOUT_S < float("inf"):
    raise ValueError("Model concurrency and queue timeout must be non-negative")
if MODEL_TIMEOUT_S <= 0 or PG_POOL_ACQUIRE_TIMEOUT_S <= 0:
    raise ValueError("Timeouts must be positive")
