import os
from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


@lru_cache
def engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_pre_ping=True, pool_timeout=5)


def database() -> AsyncEngine:
    return engine(os.environ["DATABASE_URL"])


def decimal_setting(name: str, default: str, *, allow_zero: bool = False) -> Decimal:
    value = Decimal(model_setting(name, default))
    if not value.is_finite() or value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{name} must contain a valid finite price or budget")
    return value


# Isolate credentials and pricing across concurrent ARQ jobs.
model_overrides: ContextVar[dict[str, str] | None] = ContextVar("model_overrides", default=None)


def model_setting(name: str, default: str = "") -> str:
    values = model_overrides.get()
    if values is None or name == "LLM_DAILY_BUDGET_USD":
        return os.getenv(name, default)
    return values.get(name, default)
