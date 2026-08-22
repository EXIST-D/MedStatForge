"""Redis boundary.  The API remains usable for local review when Redis is absent."""

from __future__ import annotations

import os

import redis


QUEUE_KEY = "medstatforge:analysis-runs"
COMPOSITE_PREFIX = "composite:"


def client() -> redis.Redis:
    return redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)


def enqueue(run_id: str) -> bool:
    try:
        client().rpush(QUEUE_KEY, run_id)
        return True
    except redis.RedisError:
        # A durable RunRecord is retained; an operator can restart the worker after Redis returns.
        return False


def enqueue_composite(composite_run_id: str) -> bool:
    """Place a durable parent-run reference on the same bounded Worker queue."""
    return enqueue(f"{COMPOSITE_PREFIX}{composite_run_id}")
