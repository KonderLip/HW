import asyncio
import json
import logging
import os
import random
import signal
from base64 import b64encode
from datetime import UTC, datetime
from weakref import WeakValueDictionary

import asyncpg
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, ConsumerRecord, TopicPartition
from aiokafka.errors import KafkaError
from prometheus_client import start_http_server
from pydantic import ValidationError

from cache import PredictionCache, create_redis
from database import acquire, create_pool
from jobs.kafka import kafka_producer
from observability.metrics import DLQ, E2E, MESSAGES, RETRIES
from observability.tracing import bind_trace, configure_logging, trace_id
from postgres import PostgresModerationStorage
from repositories import outbox, tasks
from repositories.moderation import (
    ItemClosedError,
    ItemNotFoundError,
    ModerationRepository,
)
from schemas import ModerationEvent
from services.moderation import ModelError, ModerationService
from settings import DLQ_TOPIC, KAFKA_BOOTSTRAP, REQUESTS_TOPIC, WORKER_METRICS_PORT

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
BASE_DELAY = 0.5
MAX_DELAY = 10.0
JITTER = 0.25
_event_locks = WeakValueDictionary()


class TemporaryModerationError(Exception):
    pass


class PermanentModerationError(Exception):
    pass


def backoff_delay(attempt: int) -> float:
    return min(BASE_DELAY * 2**attempt, MAX_DELAY) + random.uniform(0, JITTER)


def record_result(status: str, event: ModerationEvent | None = None) -> None:
    MESSAGES.labels(status).inc()
    if event is not None:
        E2E.observe(max(0, (datetime.now(UTC) - event.created_at).total_seconds()))


async def handle_event(
    pool: asyncpg.Pool, event: ModerationEvent, service: ModerationService
) -> None:
    # Сообщения одной партиции идут последовательно. Локальная блокировка
    # также исключает параллельный расчёт одного события в этом процессе.
    async with _event_locks.setdefault(event.event_id, asyncio.Lock()):
        try:
            async with acquire(pool) as conn:
                if await tasks.was_processed(conn, event.event_id):
                    logger.info("Пропускаем дубль события %s", event.event_id)
                    record_result("duplicate")
                    return

            try:
                approved = await service.simple_predict(event.item_id)
            except ItemClosedError:
                logger.info("Объявление %s уже закрыто", event.item_id)
                return

            # При ребалансировке другой воркер мог успеть записать результат.
            # Окончательная проверка и обновление происходят в одной транзакции.
            async with acquire(pool) as conn, conn.transaction():
                if not await tasks.register_event(conn, event.event_id):
                    logger.info("Пропускаем дубль события %s", event.event_id)
                    record_result("duplicate")
                    return
                updated = await service.repository.complete_task(
                    conn, event.task_id, event.item_id, is_violation=not approved
                )
                if not updated:
                    raise PermanentModerationError(
                        "Нет ожидающей задачи для объявления"
                    )
            record_result("completed", event)
            logger.info(
                "task_id=%s event_id=%s completed", event.task_id, event.event_id
            )
        except ItemNotFoundError as exc:
            raise PermanentModerationError(str(exc)) from exc
        except (
            ModelError,
            OSError,
            asyncpg.PostgresConnectionError,
            asyncpg.OperatorInterventionError,
            asyncpg.TooManyConnectionsError,
            asyncpg.TransactionRollbackError,
            asyncpg.InterfaceError,
        ) as exc:
            raise TemporaryModerationError(str(exc) or type(exc).__name__) from exc


async def handle_with_retry(
    pool: asyncpg.Pool, event: ModerationEvent, service: ModerationService
) -> tuple[Exception, int] | None:
    for attempt in range(MAX_ATTEMPTS):
        try:
            await handle_event(pool, event, service)
            return None
        except PermanentModerationError as exc:
            return exc, attempt + 1
        except TemporaryModerationError as exc:
            if attempt == MAX_ATTEMPTS - 1:
                return exc, MAX_ATTEMPTS
            logger.warning("Задача %s, попытка %s: %s", event.task_id, attempt + 1, exc)
            RETRIES.inc()
            await asyncio.sleep(backoff_delay(attempt))
        except Exception as exc:
            logger.exception("Непредвиденная ошибка задачи %s", event.task_id)
            return exc, attempt + 1


def original_message(raw: bytes | None):
    if raw is None:
        return None
    try:
        return json.loads(raw.decode())
    except UnicodeDecodeError:
        return {"base64": b64encode(raw).decode()}
    except (ValueError, RecursionError):
        return raw.decode()


async def send_to_dlq(
    producer: AIOKafkaProducer, msg: ConsumerRecord, error: Exception, attempts: int
) -> None:
    payload = {
        "original": original_message(msg.value),
        "error_type": type(error).__name__,
        "error": str(error) or type(error).__name__,
        "attempts": attempts,
        "failed_at": datetime.now(UTC).isoformat(),
        "source": {
            "topic": msg.topic,
            "partition": msg.partition,
            "offset": msg.offset,
        },
    }
    current = trace_id.get()
    await producer.send_and_wait(
        DLQ_TOPIC,
        key=msg.key,
        value=json.dumps(payload).encode(),
        headers=[("trace_id", current.encode())] if current else [],
    )
    DLQ.inc()
    logger.warning(
        "Сообщение %s/%s отправлено в DLQ: %s", msg.partition, msg.offset, error
    )


async def process_message(
    pool: asyncpg.Pool,
    service: ModerationService,
    consumer: AIOKafkaConsumer,
    producer: AIOKafkaProducer,
    msg: ConsumerRecord,
) -> None:
    header = dict(msg.headers or ()).get("trace_id")
    value = header.decode("ascii", errors="replace") if header else None
    with bind_trace(value):
        try:
            await handle_message(pool, service, producer, msg)
            # Подтверждаем только это сообщение после выхода из транзакции.
            partition = TopicPartition(msg.topic, msg.partition)
            await consumer.commit({partition: msg.offset + 1})
        except Exception:
            logger.exception("Ошибка обработки %s/%s", msg.partition, msg.offset)
            raise


async def handle_message(
    pool: asyncpg.Pool,
    service: ModerationService,
    producer: AIOKafkaProducer,
    msg: ConsumerRecord,
) -> None:
    try:
        event = ModerationEvent.model_validate_json(msg.value or b"")
    except ValidationError as exc:
        reason = exc.errors()[0]
        field = ".".join(map(str, reason["loc"])) or "payload"
        error = PermanentModerationError(f"{field}: {reason['msg']}")
        failure = (error, 1)
        # Для повреждённого сообщения сверяем идентификаторы с исходной записью.
        event = await outbox.find_event(pool, original_message(msg.value))
    else:
        failure = await handle_with_retry(pool, event, service)

    if failure:
        error, attempts = failure
        if event is None:
            await send_to_dlq(producer, msg, error, attempts)
            record_result("failed")
        else:
            async with acquire(pool) as connection, connection.transaction():
                registered = await tasks.register_event(connection, event.event_id)
                if registered:
                    reason = str(error) or type(error).__name__
                    updated = await service.repository.fail_task(
                        connection, event.task_id, event.item_id, reason
                    )
                    await send_to_dlq(producer, msg, error, attempts)
            if registered:
                record_result("failed", event if updated else None)
            else:
                record_result("duplicate")


async def consume(
    pool: asyncpg.Pool, service: ModerationService, stop: asyncio.Event
) -> None:
    async with kafka_producer() as producer:
        consumer = AIOKafkaConsumer(
            REQUESTS_TOPIC,
            bootstrap_servers=KAFKA_BOOTSTRAP,
            group_id="moderation-worker",
            client_id=f"worker-{os.getpid()}",
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        )
        try:
            await consumer.start()
            while not stop.is_set():
                batches = await consumer.getmany(timeout_ms=500, max_records=1)
                for batch in batches.values():
                    for msg in batch:
                        if stop.is_set():
                            return
                        await process_message(pool, service, consumer, producer, msg)
        finally:
            await consumer.stop()


async def main():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_shutdown(signum, frame):
        # Текущая обработка и commit должны завершиться до закрытия клиента.
        loop.call_soon_threadsafe(stop.set)

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    async with create_pool() as pool, create_redis() as redis:
        repository = ModerationRepository(
            PostgresModerationStorage(pool), PredictionCache(redis)
        )
        service = ModerationService(repository)
        while not stop.is_set():
            try:
                await consume(pool, service, stop)
            except (
                KafkaError,
                asyncpg.PostgresError,
                asyncpg.InterfaceError,
                OSError,
            ) as exc:
                logger.warning("Ошибка воркера: %s", exc)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5)
                except TimeoutError:
                    pass


if __name__ == "__main__":
    configure_logging("worker")
    start_http_server(WORKER_METRICS_PORT)
    asyncio.run(main())
