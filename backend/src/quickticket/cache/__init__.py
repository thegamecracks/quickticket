"""Cache backends and the policies layered over them.

:mod:`quickticket.cache.backends` stores short-lived key-value data in SQLite or
Redis. The cache-aside policy for external resources lives in
:mod:`quickticket.cache.fetch`.

"""

from .backends import (
    Cache as Cache,
    RedisCache as RedisCache,
    SQLiteCache as SQLiteCache,
)
from .fetch import (
    ERROR_TTL as ERROR_TTL,
    FetchFailed as FetchFailed,
    cache_key as cache_key,
    cached_fetch as cached_fetch,
)

__all__ = (
    "ERROR_TTL",
    "Cache",
    "FetchFailed",
    "RedisCache",
    "SQLiteCache",
    "cache_key",
    "cached_fetch",
)
