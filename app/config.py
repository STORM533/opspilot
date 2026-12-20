import os
from decimal import Decimal
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


@lru_cache
def engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_pre_ping=True, pool_timeout=5)


def database() -> AsyncEngine:
    return engine(os.environ["DATABASE_URL"])


def decimal_setting(name: str, default: str, *, allow_zero: bool = False) -> Decimal:
    value = Decimal(os.getenv(name, default))
    if not value.is_finite() or value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{name} must contain a valid finite price or budget")
    return value
