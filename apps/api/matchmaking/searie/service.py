"""Minimal Anthropic Messages API client used by the SEARIE views."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


ASSETS_DIR = Path(__file__).resolve().parent / "assets"
BASE_KNOWLEDGE_PATH = ASSETS_DIR / "base-runtime.md"
SCORE_MODULES_DIR = ASSETS_DIR / "score-modules"
DETAIL_MODULES_DIR = ASSETS_DIR / "detail-modules"
API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_OPENER = "Give me my reading."


class SearieProviderError(Exception):
    """A safe-to-display failure from Anthropic."""


@dataclass(frozen=True)
class SearieResponse:
    text: str
    input_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: Decimal | None = None


def _prompt_with_knowledge(knowledge: str) -> str:
    prompt = (ASSETS_DIR / "system-prompt.md").read_text(encoding="utf-8")
    if "{{KNOWLEDGE}}" not in prompt:
        raise ImproperlyConfigured("SEARIE system prompt is missing its knowledge placeholder.")
    return prompt.replace("{{KNOWLEDGE}}", knowledge)


def _read_knowledge(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ImproperlyConfigured(f"SEARIE knowledge asset is unavailable: {path.name}.") from exc


def _has_named_entries(couple: dict[str, Any]) -> bool:
    for key in ("dealmakers", "dealbreakers"):
        entries = couple.get(key)
        if isinstance(entries, list) and any(
            isinstance(entry, str) or isinstance(entry, dict) and entry.get("title")
            for entry in entries
        ):
            return True
    return False


def _knowledge_for(couple: dict[str, Any]) -> tuple[str, list[str]]:
    """Build a small cached base plus only payload-relevant rule modules."""
    scores = couple.get("scores") if isinstance(couple.get("scores"), dict) else {}
    selected_paths: list[Path] = []

    if couple.get("chart_type") == "T":
        selected_paths.append(SCORE_MODULES_DIR / "timed-headline.md")
    elif couple.get("chart_type") == "NT":
        selected_paths.append(SCORE_MODULES_DIR / "not-timed-headline.md")
    else:
        raise ImproperlyConfigured("SEARIE couple payload is missing a valid chart type.")

    practical_keys = {"habits_schedules", "danger_meter", "obstacles", "karmic_baggage_difference"}
    if _has_named_entries(couple) or any(key in scores for key in practical_keys) or any(
        key in couple for key in ("dealmaker_total", "dealbreaker_total")
    ):
        selected_paths.append(SCORE_MODULES_DIR / "practical-modifiers.md")

    quality_keys = {"core_connection", "hsw", "sizzle", "karmic_glue", "chemistry", "yoni"}
    if any(key in scores for key in quality_keys):
        selected_paths.append(SCORE_MODULES_DIR / "connection-and-quality.md")

    if _has_named_entries(couple):
        selected_paths.append(DETAIL_MODULES_DIR / "deal-catalog.md")
    if isinstance(scores.get("karmic_glue"), dict) and scores["karmic_glue"].get("grid"):
        selected_paths.append(DETAIL_MODULES_DIR / "karmic-grid.md")
    if isinstance(scores.get("hsw"), dict) and scores["hsw"].get("aspects"):
        selected_paths.append(DETAIL_MODULES_DIR / "hsw-aspects.md")

    return _prompt_with_knowledge(_read_knowledge(BASE_KNOWLEDGE_PATH)), [
        _read_knowledge(path) for path in selected_paths
    ]


def _estimated_cost(*, model: str, input_tokens: int | None,
                    cache_read_input_tokens: int | None,
                    cache_creation_input_tokens: int | None,
                    output_tokens: int | None) -> Decimal | None:
    """Estimate USD from response usage; update prices through Django settings."""
    price = getattr(settings, "SEARIE_MODEL_PRICING", {}).get(model)
    if not price:
        return None
    million = Decimal("1000000")
    return sum((
        Decimal(input_tokens or 0) * Decimal(str(price["input"])) / million,
        Decimal(cache_read_input_tokens or 0) * Decimal(str(price["input"])) / million * Decimal("0.1"),
        Decimal(cache_creation_input_tokens or 0) * Decimal(str(price["input"])) / million * Decimal("1.25"),
        Decimal(output_tokens or 0) * Decimal(str(price["output"])) / million,
    ), Decimal("0"))


def _request(*, model: str, max_tokens: int, system: list[dict[str, Any]],
             messages: list[dict[str, str]], use_automatic_cache: bool) -> SearieResponse:
    api_key = (getattr(settings, "ANTHROPIC_API_KEY", "") or "").strip()
    if not api_key:
        raise ImproperlyConfigured("ANTHROPIC_API_KEY is not configured.")
    body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    if use_automatic_cache:
        # This moves the cache point forward with the conversation history.
        body["cache_control"] = {"type": "ephemeral"}
    try:
        response = requests.post(
            API_URL,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json=body,
            timeout=settings.SEARIE_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise SearieProviderError("SEARIE is temporarily unavailable. Please try again.") from exc
    if not response.ok:
        raise SearieProviderError("SEARIE is temporarily unavailable. Please try again.")
    try:
        payload = response.json()
        parts = [block["text"] for block in payload.get("content", []) if block.get("type") == "text"]
    except ValueError as exc:
        raise SearieProviderError("SEARIE returned an invalid response. Please try again.") from exc
    if not parts:
        raise SearieProviderError("SEARIE returned an empty response. Please try again.")
    usage = payload.get("usage", {})
    input_tokens = usage.get("input_tokens")
    cache_read_input_tokens = usage.get("cache_read_input_tokens")
    cache_creation_input_tokens = usage.get("cache_creation_input_tokens")
    output_tokens = usage.get("output_tokens")
    return SearieResponse(
        text="\n".join(parts),
        input_tokens=input_tokens,
        cache_read_input_tokens=cache_read_input_tokens,
        cache_creation_input_tokens=cache_creation_input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=_estimated_cost(
            model=model, input_tokens=input_tokens,
            cache_read_input_tokens=cache_read_input_tokens,
            cache_creation_input_tokens=cache_creation_input_tokens, output_tokens=output_tokens,
        ),
    )


def reply(*, couple: dict[str, Any], history: list[dict[str, str]], summary: str = "",
          initial: bool = False) -> SearieResponse:
    base_prompt, modules = _knowledge_for(couple)
    system = [
        {"type": "text", "text": base_prompt, "cache_control": {"type": "ephemeral"}},
        *(
            [{"type": "text", "text": "\n\n".join(modules), "cache_control": {"type": "ephemeral"}}]
            if modules else []
        ),
        {
            "type": "text",
            "text": "## This couple\n```json\n" + json.dumps(couple, separators=(",", ":")) + "\n```",
        },
    ]
    if summary:
        system.append({"type": "text", "text": "## Conversation memory\n" + summary})
    return _request(
        model=settings.ANTHROPIC_MODEL,
        max_tokens=settings.SEARIE_INITIAL_MAX_TOKENS if initial else settings.SEARIE_REPLY_MAX_TOKENS,
        system=system,
        messages=history,
        use_automatic_cache=True,
    )


def summarize(*, previous_summary: str, messages: list[dict[str, str]]) -> SearieResponse:
    transcript = "\n".join(f"{item['role'].upper()}: {item['content']}" for item in messages)
    prompt = (
        "Maintain compact durable memory for a relationship-guide conversation. Preserve only facts, "
        "relationship context, questions, conclusions, user preferences, corrections, and unresolved threads "
        "needed for a future reply. Do not invent facts, do not include boilerplate, and keep it under 220 words.\n\n"
        f"Existing memory:\n{previous_summary or '(none)'}\n\nNew transcript to incorporate:\n{transcript}"
    )
    return _request(
        model=settings.ANTHROPIC_SUMMARY_MODEL,
        max_tokens=settings.SEARIE_SUMMARY_MAX_TOKENS,
        system=[{"type": "text", "text": "You summarize conversation memory accurately and concisely."}],
        messages=[{"role": "user", "content": prompt}],
        use_automatic_cache=False,
    )
