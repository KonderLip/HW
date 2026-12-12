from contextlib import asynccontextmanager

from aiokafka import AIOKafkaProducer

from settings import KAFKA_BOOTSTRAP


@asynccontextmanager
async def kafka_producer():
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP, acks="all", request_timeout_ms=10_000
    )
    try:
        await producer.start()
        yield producer
    finally:
        await producer.stop()
