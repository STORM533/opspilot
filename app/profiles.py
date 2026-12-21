"""The worker owns model secrets. Only profile identifiers and display fields reach SQL."""

import json
import os
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.providers import PROVIDERS
from app.telemetry import TARGET


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    provider: Literal["compatible", "gemini", "anthropic"]
    model: str = Field(min_length=1, max_length=160)
    api_key: SecretStr = SecretStr("")
    base_url: str = ""
    input_price: float = Field(ge=0)
    output_price: float = Field(ge=0)
    token_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"

    def settings(self) -> dict[str, str]:
        return {
            "LLM_PROVIDER": self.provider,
            "LLM_MODEL_PRIMARY": self.model,
            "LLM_BASE_URL": self.base_url,
            "LLM_API_KEY": self.api_key.get_secret_value(),
            "LLM_INPUT_USD_PER_MTOK": str(self.input_price),
            "LLM_OUTPUT_USD_PER_MTOK": str(self.output_price),
            "LLM_COMPATIBLE_TOKEN_LIMIT_FIELD": self.token_field,
        }


def profiles() -> dict[str, Profile]:
    try:
        entries = TypeAdapter(list[Profile]).validate_json(os.getenv("LLM_PROFILES") or "[]")
    except ValidationError:
        raise ValueError("Invalid worker LLM_PROFILES configuration") from None
    result: dict[str, Profile] = {}
    for entry in entries:
        if entry.id in ("replay", "default") or entry.id in result:
            raise ValueError("Duplicate or reserved profile identifier")
        if entry.provider == "compatible" and not entry.base_url:
            raise ValueError("Compatible profiles require a base URL")
        if entry.provider != "compatible" and not entry.api_key.get_secret_value().strip():
            raise ValueError("Missing model credential")
        result[entry.id] = entry
    return result


def catalog() -> dict[str, Any]:
    provider = os.getenv("LLM_PROVIDER", "replay")
    options = {"replay": {"provider": "replay", "model": "deterministic-v1"}}
    if provider in PROVIDERS:
        options["default"] = {"provider": provider, "model": os.getenv("LLM_MODEL_PRIMARY", "")}
    for name, profile in profiles().items():
        options[name] = {"provider": profile.provider, "model": profile.model}
    return {
        "profiles": options,
        "target": TARGET.model_dump(include={"name", "job", "service", "alerts"}),
        "default": "default" if "default" in options else "replay",
        "slack": bool(os.getenv("SLACK_WEBHOOK_URL")),
        "langfuse": all(
            os.getenv(k) for k in ("LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")
        ),
        "budget": os.getenv("LLM_DAILY_BUDGET_USD", "1.00"),
    }


async def register(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await conn.execute(
            text("""
            UPDATE model_settings SET catalog=CAST(:catalog AS jsonb)
        """),
            {"catalog": json.dumps(catalog())},
        )


async def active_settings(db: AsyncEngine) -> dict[str, str] | None:
    async with db.connect() as conn:
        choice = await conn.scalar(text("SELECT selected FROM model_settings"))
    if choice is None or choice == "default":
        return None
    profile = profiles().get(choice)
    return profile.settings() if profile else {"LLM_PROVIDER": "replay"}
