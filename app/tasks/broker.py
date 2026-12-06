"""
TaskIQ broker configuration.
Uses Redis as the message queue backend in production.
"""
from taskiq_redis import ListQueueBroker
from app.core.config import settings

broker = ListQueueBroker(url=settings.REDIS_URL)
