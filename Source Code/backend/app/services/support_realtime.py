"""Real-time Redis Pub/Sub + Server-Sent Events (SSE) for support tickets."""

import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import Request
from redis.asyncio import Redis

from app.config import settings


def _ticket_channel(ticket_id: uuid.UUID) -> str:
    return f"support:ticket:{ticket_id}"


INBOX_CHANNEL = "support:inbox"


async def publish_ticket_event(ticket_id: uuid.UUID, payload: dict[str, Any]) -> None:
    """Publish a support ticket update to both the ticket channel and the admin inbox channel."""
    data = json.dumps({"ticket_id": str(ticket_id), **payload})
    try:
        client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            await client.publish(_ticket_channel(ticket_id), data)
            await client.publish(INBOX_CHANNEL, data)
        finally:
            await client.aclose()
    except Exception:
        return


async def stream_channel(channel: str, request: Request) -> AsyncGenerator[str, None]:
    """Yield SSE `data:` frames from a Redis Pub/Sub channel until the client disconnects."""
    client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    pubsub = client.pubsub()
    await pubsub.subscribe(channel)
    idle_ticks = 0
    try:
        yield f"data: {json.dumps({'type': 'connected'})}\n\n"
        while True:
            if await request.is_disconnected():
                break
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg and msg.get("data"):
                idle_ticks = 0
                yield f"data: {msg['data']}\n\n"
            else:
                idle_ticks += 1
                if idle_ticks >= 15:
                    idle_ticks = 0
                    yield ": keepalive\n\n"
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
        await client.aclose()


def ticket_stream(ticket_id: uuid.UUID, request: Request) -> AsyncGenerator[str, None]:
    return stream_channel(_ticket_channel(ticket_id), request)


def inbox_stream(request: Request) -> AsyncGenerator[str, None]:
    return stream_channel(INBOX_CHANNEL, request)
