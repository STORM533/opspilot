"""Translate OpsPilot's text request to the selected model API."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.config import model_setting

PROVIDERS = ("compatible", "anthropic", "gemini")
DEFAULT_BASE_URLS = {
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
}


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int | None
    output_tokens: int | None


def token_count(usage: dict[str, Any], key: str) -> int | None:
    value = usage.get(key)
    return value if type(value) is int and value >= 0 else None


def text_blocks(blocks: list[dict[str, Any]]) -> str:
    return "".join(
        block["text"]
        for block in blocks
        if isinstance(block.get("text"), str)
        and block.get("type", "text") == "text"
        and not block.get("thought", False)
    )


async def complete(
    client: httpx.AsyncClient,
    provider: str,
    key: str,
    model: str,
    instructions: str,
    message: str,
    output_tokens: int,
    schema: dict[str, Any],
) -> Completion:
    base_url = (
        (model_setting("LLM_BASE_URL") or DEFAULT_BASE_URLS.get(provider, "")).strip().rstrip("/")
    )
    url = httpx.URL(base_url)
    if url.scheme not in {"http", "https"} or not url.host or url.query or url.fragment:
        raise ValueError("Invalid model API base URL")

    if provider == "anthropic":
        response = await client.post(
            f"{base_url}/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            json={
                "model": model,
                "system": instructions,
                "messages": [{"role": "user", "content": message}],
                "max_tokens": output_tokens,
            },
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage") or {}
        return Completion(
            text_blocks(data["content"]),
            token_count(usage, "input_tokens"),
            token_count(usage, "output_tokens"),
        )

    if provider == "gemini":
        response = await client.post(
            f"{base_url}/models/{quote(model, safe='')}:generateContent",
            headers={"x-goog-api-key": key},
            json={
                "systemInstruction": {"parts": [{"text": instructions}]},
                "contents": [{"role": "user", "parts": [{"text": message}]}],
                "generationConfig": {
                    "maxOutputTokens": output_tokens,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                },
            },
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usageMetadata") or {}
        candidates = data.get("candidates") or []
        blocks = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
        output = token_count(usage, "candidatesTokenCount")
        thoughts = token_count(usage, "thoughtsTokenCount") or 0
        return Completion(
            text_blocks(blocks),
            token_count(usage, "promptTokenCount"),
            output + thoughts if output is not None else None,
        )

    limit_field = model_setting("LLM_COMPATIBLE_TOKEN_LIMIT_FIELD") or "max_tokens"
    if limit_field not in {"max_tokens", "max_completion_tokens"}:
        raise ValueError("Invalid compatible API output limit field")
    response = await client.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {key}"} if key else {},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            limit_field: output_tokens,
        },
    )
    response.raise_for_status()
    data = response.json()
    usage = data.get("usage") or {}
    choices = data.get("choices") or []
    content = choices[0]["message"].get("content") if choices else None
    return Completion(
        content if isinstance(content, str) else "",
        token_count(usage, "prompt_tokens"),
        token_count(usage, "completion_tokens"),
    )
