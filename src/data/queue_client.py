"""
Queue client backed by RabbitMQ (aio-pika) + Redis (status tracking).

Design decisions
----------------
* All real work is in async methods (prefixed _async_).
* Workers (booking_worker, fraud_worker) are async — they call the
  async methods directly via  await queue_client_instance.async_*().
* The FastAPI route handlers are sync — they call the thin sync
  wrappers (enqueue / ack / nack_and_requeue / set_status / get_status)
  which schedule the coroutine on the running loop with
  asyncio.run_coroutine_threadsafe and block until done.
* get_status / get_depth are called from sync contexts and use the
  synchronous redis client directly.

Dead-letter exchange
--------------------
Every queue  <name>  gets a companion  <name>.dead  queue.
Messages that are nack-ed without requeue land there automatically.
"""

import asyncio
import json
import os
import uuid
from concurrent.futures import Future
from typing import Any, Dict, Optional

import aio_pika
import aio_pika.abc
import redis
import redis.asyncio as aioredis

RABBITMQ_URL    = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
REDIS_URL       = os.getenv("REDIS_URL",    "redis://localhost:6379/0")
STATUS_TTL_SECS = 3600


class QueueMessage:
    """Mirrors the old in-memory QueueMessage so workers need no changes."""

    def __init__(self, message_id: str, payload: Dict[str, Any],
                 retry_count: int = 0,
                 _raw: Optional[aio_pika.abc.AbstractIncomingMessage] = None):
        self.message_id  = message_id
        self.payload     = payload
        self.retry_count = retry_count
        self._raw        = _raw


class QueueClient:

    def __init__(self):
        self._connection: Optional[aio_pika.abc.AbstractRobustConnection] = None
        # Separate channels: publish channel for enqueue, consume channel for dequeue.
        # Sharing one channel causes Basic.Get RPCs to be cancelled when the channel
        # is simultaneously used for publish operations.
        self._publish_channel: Optional[aio_pika.abc.AbstractChannel]  = None
        self._consume_channel: Optional[aio_pika.abc.AbstractChannel]  = None
        self._in_flight:  Dict[str, QueueMessage]                       = {}

        self._redis_sync  = redis.from_url(REDIS_URL, decode_responses=True)
        self._redis_async: Optional[aioredis.Redis] = None

    async def _ensure_connection(self):
        if self._connection is None or self._connection.is_closed:
            self._connection = await aio_pika.connect_robust(RABBITMQ_URL)
            self._publish_channel = None
            self._consume_channel = None

    async def _get_publish_channel(self) -> aio_pika.abc.AbstractChannel:
        await self._ensure_connection()
        if self._publish_channel is None or self._publish_channel.is_closed:
            self._publish_channel = await self._connection.channel()
        return self._publish_channel

    async def _get_consume_channel(self) -> aio_pika.abc.AbstractChannel:
        await self._ensure_connection()
        if self._consume_channel is None or self._consume_channel.is_closed:
            self._consume_channel = await self._connection.channel()
            await self._consume_channel.set_qos(prefetch_count=1)
        return self._consume_channel

    async def _aredis(self) -> aioredis.Redis:
        if self._redis_async is None:
            self._redis_async = aioredis.from_url(REDIS_URL, decode_responses=True)
        return self._redis_async

    async def _declare(self, ch: aio_pika.abc.AbstractChannel,
                       name: str) -> aio_pika.abc.AbstractQueue:
        """Declare durable queue with dead-letter exchange."""
        dlx = await ch.declare_exchange(
            f"{name}.dlx", aio_pika.ExchangeType.DIRECT, durable=True
        )
        dl_q = await ch.declare_queue(f"{name}.dead", durable=True)
        await dl_q.bind(dlx, routing_key=name)
        return await ch.declare_queue(
            name, durable=True,
            arguments={"x-dead-letter-exchange":    f"{name}.dlx",
                       "x-dead-letter-routing-key": name},
        )

    def _run(self, coro) -> Any:
        """
        Schedule a coroutine on the running event loop from sync code.
        Works whether called from a FastAPI sync route or a thread.
        """
        try:
            loop = asyncio.get_running_loop()
            future: Future = asyncio.run_coroutine_threadsafe(coro, loop)
            return future.result()
        except RuntimeError:
            # No running loop — create one
            return asyncio.run(coro)

    # ------------------------------------------------------------------ #
    #  Async-native API (used directly by async workers)                  #
    # ------------------------------------------------------------------ #

    async def async_enqueue(self, queue_name: str,
                             payload: Dict[str, Any]) -> str:
        return await self._publish(queue_name, payload, str(uuid.uuid4()), 0)

    async def _publish(self, queue_name, payload, message_id, retry_count):
        ch  = await self._get_publish_channel()
        await self._declare(ch, queue_name)

        body = json.dumps({**payload,
                           "_message_id":  message_id,
                           "_retry_count": retry_count}).encode()

        r = await self._aredis()
        await r.hset(f"mq:status:{message_id}", mapping={"status": "queued", "booking_id": ""})
        await r.expire(f"mq:status:{message_id}", STATUS_TTL_SECS)

        await ch.default_exchange.publish(
            aio_pika.Message(
                body=body,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=message_id,
            ),
            routing_key=queue_name,
        )

        # Track known queue names for get_total_depth
        await r.sadd("mq:known_queues", queue_name)
        return message_id

    async def async_dequeue(self, queue_name: str) -> Optional[QueueMessage]:
        ch    = await self._get_consume_channel()
        queue = await self._declare(ch, queue_name)

        from src.gateway.metrics import DEPTH
        DEPTH.labels(queue_name).set(queue.declaration_result.message_count)
        raw = await queue.get(no_ack=False, fail=False)
        if raw is None:
            return None

        data        = json.loads(raw.body.decode())
        message_id  = data.pop("_message_id",  str(uuid.uuid4()))
        retry_count = data.pop("_retry_count", 0)

        msg = QueueMessage(message_id, data, retry_count, _raw=raw)
        self._in_flight[message_id] = msg

        r = await self._aredis()
        await r.hset(f"mq:status:{message_id}", "status", "processing")
        return msg

    async def async_ack(self, message_id: str) -> bool:
        msg = self._in_flight.pop(message_id, None)
        if msg and msg._raw:
            await msg._raw.ack()
            return True
        return False

    async def async_nack_and_requeue(self, queue_name: str, message_id: str):
        msg = self._in_flight.pop(message_id, None)
        if not msg:
            return
        msg.retry_count += 1
        await self._republish(queue_name, msg)

    async def async_requeue_no_retry(self, queue_name: str, message_id: str):
        """Requeue without incrementing retry_count. Used for transient quota errors."""
        msg = self._in_flight.pop(message_id, None)
        if not msg:
            return
        await self._republish(queue_name, msg)

    async def _republish(self, queue_name, msg):
        try:
            await self._publish(queue_name, msg.payload, msg.message_id, msg.retry_count)
        except Exception:
            if msg._raw:
                await msg._raw.nack(requeue=True)
            raise
        if msg._raw:
            await msg._raw.ack()

    async def async_set_status(self, message_id: str, status: str,
                                booking_id: Optional[str] = None):
        r = await self._aredis()
        mapping: Dict[str, str] = {"status": status}
        if booking_id:
            mapping["booking_id"] = booking_id
        await r.hset(f"mq:status:{message_id}", mapping=mapping)
        await r.expire(f"mq:status:{message_id}", STATUS_TTL_SECS)

    # ------------------------------------------------------------------ #
    #  Sync wrappers — same names as the old in-memory client             #
    #  Called from sync FastAPI route handlers                            #
    # ------------------------------------------------------------------ #

    def enqueue(self, queue_name: str, payload: Dict[str, Any]) -> str:
        return self._run(self.async_enqueue(queue_name, payload))

    def dequeue(self, queue_name: str) -> Optional[QueueMessage]:
        return self._run(self.async_dequeue(queue_name))

    def ack(self, message_id: str) -> bool:
        return self._run(self.async_ack(message_id))

    def nack_and_requeue(self, queue_name: str, message_id: str):
        self._run(self.async_nack_and_requeue(queue_name, message_id))

    def set_status(self, message_id: str, status: str,
                   booking_id: Optional[str] = None):
        self._run(self.async_set_status(message_id, status, booking_id))

    def get_status(self, message_id: str) -> Optional[Dict[str, Any]]:
        """Sync read from Redis — called from GET /queue/{message_id}."""
        data = self._redis_sync.hgetall(f"mq:status:{message_id}")
        return data if data else None

    def get_depth(self, queue_name: str) -> int:
        """Approximate depth via passive declare. Returns 0 on error."""
        try:
            return self._run(self._async_get_depth(queue_name))
        except Exception:
            return 0

    async def _async_get_depth(self, queue_name: str) -> int:
        ch = await self._get_publish_channel()
        try:
            q = await ch.declare_queue(queue_name, durable=True, passive=True)
            return q.declaration_result.message_count
        except Exception:
            return 0

    def get_total_depth(self) -> int:
        try:
            return self._run(self._async_get_total_depth())
        except Exception:
            return 0

    async def _async_get_total_depth(self) -> int:
        r     = await self._aredis()
        names = await r.smembers("mq:known_queues")
        total = 0
        for name in names:
            total += await self._async_get_depth(name)
        return total


# Global singleton
queue_client_instance = QueueClient()