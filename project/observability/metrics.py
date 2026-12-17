from time import process_time

from prometheus_client import Counter, Gauge, Histogram

# Первые границы различают ответы из Redis за единицы миллисекунд.
# В середине важны 300 мс модели на стенде и 400 мс SLO. Дальше видны
# таймаут в 3 с, полный диапазон задержек до 6 с и перегрузка сервиса.
BUCKETS = (
    0.001,
    0.0025,
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.15,
    0.2,
    0.25,
    0.3,
    0.35,
    0.4,
    0.5,
    0.75,
    1,
    1.5,
    2,
    2.5,
    3,
    3.5,
    4,
    5,
    6,
    8,
    10,
)

HTTP_REQUESTS = Counter(
    "http_requests_total", "Ответы HTTP", ["method", "path", "status"]
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "Время ответа HTTP",
    ["method", "path"],
    buckets=BUCKETS,
)
IN_FLIGHT = Gauge("http_in_flight_requests", "Запросы в обработке")

MODEL_IN_FLIGHT = Gauge("model_in_flight", "Одновременные вызовы модели")
MODEL_REJECTED = Counter("model_rejected_total", "Отказы при ожидании места у модели")
PREDICTIONS = Counter("model_predictions_total", "Вызовы модели", ["result"])
MODEL_DURATION = Histogram(
    "model_prediction_duration_seconds", "Время работы модели", buckets=BUCKETS
)
CACHE_REQUESTS = Counter(
    "cache_requests_total", "Чтения кэша и ошибки Redis", ["result"]
)

MESSAGES = Counter("moderation_messages_total", "Обработанные сообщения", ["status"])
RETRIES = Counter("moderation_retries_total", "Повторные попытки модерации")
DLQ = Counter("moderation_dlq_total", "Подтверждённые публикации в DLQ")
E2E = Histogram(
    "moderation_task_e2e_seconds",
    "От создания задачи до сохранения результата",
    buckets=(0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 10, 15, 30, 60, 120, 300, 600, 1800),
)
OUTBOX_SIZE = Gauge("outbox_unpublished", "Неотправленные события")
OUTBOX_AGE = Gauge(
    "outbox_oldest_unpublished_age_seconds",
    "Возраст старейшего неотправленного события",
)

PG_SIZE = Gauge("pg_pool_size", "Лимит соединений PostgreSQL")
PG_IN_USE = Gauge("pg_pool_in_use", "Соединения в работе")
PG_WAITERS = Gauge("pg_pool_waiters", "Запросы в ожидании соединения")
PG_WAIT = Histogram("pg_pool_acquire_seconds", "Ожидание соединения", buckets=BUCKETS)
PG_TIMEOUTS = Counter("pg_pool_timeouts_total", "Таймауты получения соединения")

# process_time доступен и на Windows, где нет стандартного /proc.
Gauge("app_cpu_seconds", "Процессорное время процесса").set_function(process_time)

for result in ("ok", "violation", "timeout", "error"):
    PREDICTIONS.labels(result)
for result in ("hit", "miss", "error"):
    CACHE_REQUESTS.labels(result)
for status in ("completed", "duplicate", "failed"):
    MESSAGES.labels(status)
