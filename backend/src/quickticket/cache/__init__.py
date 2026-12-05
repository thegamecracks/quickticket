"""Cache backends and the policies layered over them.

:mod:`quickticket.cache.backends` stores short-lived key-value data in SQLite or
Redis. The cache-aside policy for external resources lives in
:mod:`quickticket.cache.fetch`.

"""

from .backends import (
    Cache as Cache,
    RedisCache as RedisCache,
    SQLiteCache as SQLiteCache,
    cache_error_message as cache_error_message,
    cache_mark_failed as cache_mark_failed,
)

__all__ = (
    "Cache",
    "RedisCache",
    "SQLiteCache",
    "cache_error_message",
    "cache_mark_failed",
)
