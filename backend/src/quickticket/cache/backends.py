"""Backends for storing short-lived key-value data.

A backend is a key-value store with an optional expiry per value. Which backend
an application uses is decided from its cache URL, and the failure-marker
protocol layered over these stores lives in :mod:`quickticket.cache.fetch`.

"""

import logging
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Protocol, Self

import aiosqlite
from redis.asyncio import Redis

__all__ = (
    "Cache",
    "RedisCache",
    "SQLiteCache",
)

log = logging.getLogger(__name__)


def _validate_expiry(expiry: timedelta | None) -> None:
    """Reject expiries shorter than one second before they reach a cache backend.

    :param expiry:
        The expiry to validate. ``None`` means the value does not expire.
    :raises ValueError: If the expiry is less than one second.
    """
    if expiry is not None and expiry < timedelta(seconds=1):
        raise ValueError("expiry must be at least 1 second")


# Adapter pattern
class Cache(Protocol):
    async def __aenter__(self) -> Self: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> object: ...
    async def get(self, key: str) -> bytes | str | None: ...
    async def set(
        self,
        key: str,
        value: bytes | int | str,
        *,
        expiry: timedelta | None = None,
    ) -> object:
        """Set a key's value, optionally expiring it after a positive delay.

        :param key: The key to set.
        :param value: The value to store.
        :param expiry:
            How long the value should live.
            Must be at least one second when provided.
        :raises ValueError: If ``expiry`` is less than one second.
        """
        ...

    async def delete(self, key: str) -> bool: ...
    async def pop(self, key: str) -> bytes | str | None: ...


class RedisCache(Cache):
    def __init__(self, client: Redis) -> None:
        self.client = client

    async def __aenter__(self) -> Self:
        log.debug("Entering %s", type(self).__name__)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        log.debug("Closing %s", type(self).__name__)
        # await self.client.aclose()  # caller's repsonsibility

    async def get(self, key: str) -> bytes | str | None:
        log.debug("cache.get(%r)", key)
        return await self.client.get(key)

    async def set(
        self,
        key: str,
        value: bytes | bytearray | memoryview[int] | str | float,
        *,
        expiry: timedelta | None = None,
    ) -> None:
        _validate_expiry(expiry)
        log.debug("cache.set(%r)", key)
        await self.client.set(key, value, ex=expiry)

    async def delete(self, key: str) -> bool:
        log.debug("cache.delete(%r)", key)
        n_deleted = await self.client.delete(key)
        return n_deleted > 0

    async def pop(self, key: str) -> bytes | str | None:
        log.debug("cache.pop(%r)", key)
        return await self.client.getdel(key)


class SQLiteCache(Cache):
    def __init__(self, client: aiosqlite.Connection) -> None:
        self.client = client

    async def __aenter__(self) -> Self:
        log.debug("Entering %s", type(self).__name__)
        await self._create_schema()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        log.debug("Closing %s", type(self).__name__)
        # await self.client.close()  # caller's responsibility

    async def _create_schema(self) -> None:
        log.debug("Creating %s schema", type(self).__name__)
        await self.client.execute(
            """
            CREATE TABLE IF NOT EXISTS kv_cache (
                key TEXT PRIMARY KEY,
                value BLOB,
                expires_at TIMESTAMP
            );
            """,
        )
        await self.client.execute(
            "DELETE FROM kv_cache WHERE expires_at <= ?1",
            (datetime.now(UTC).timestamp(),),
        )
        await self.client.commit()  # aiosqlite does not autocommit

    async def get(self, key: str) -> bytes | str | None:
        log.debug("cache.get(%r)", key)

        c = await self.client.execute(
            "SELECT value FROM kv_cache WHERE key = ?1 AND (expires_at IS NULL OR expires_at > ?2)",
            (key, datetime.now(UTC).timestamp()),
        )
        row = await c.fetchone()
        if row is not None:
            return row[0]
        return None

    async def set(
        self,
        key: str,
        value: bytes | bytearray | memoryview[int] | str | float,
        *,
        expiry: timedelta | None = None,
    ) -> None:
        _validate_expiry(expiry)
        log.debug("cache.set(%r)", key)

        expires_at: float | None = None
        if expiry is not None:
            expires_at = (datetime.now(UTC) + expiry).timestamp()

        await self.client.execute(
            "INSERT INTO kv_cache (key, value, expires_at) VALUES (?1, ?2, ?3) "
            "ON CONFLICT DO UPDATE SET value = ?2, expires_at = ?3",
            (key, value, expires_at),
        )
        await self.client.commit()  # aiosqlite does not autocommit

    async def delete(self, key: str) -> bool:
        log.debug("cache.delete(%r)", key)

        c = await self.client.execute("DELETE FROM kv_cache WHERE key = ?1", (key,))
        await self.client.commit()  # aiosqlite does not autocommit
        return c.rowcount > 0

    async def pop(self, key: str) -> bytes | str | None:
        log.debug("cache.pop(%r)", key)

        c = await self.client.execute(
            "DELETE FROM kv_cache WHERE key = ?1 RETURNING value",
            (key,),
        )
        row = await c.fetchone()
        await self.client.commit()  # aiosqlite does not autocommit

        if row is not None:
            return row[0]
        return None
