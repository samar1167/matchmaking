#!/usr/bin/env python3
"""Run a SEARIE conversation against the Anthropic Messages API.

Examples:
    export ANTHROPIC_API_KEY=...
    python scripts/searie/run_searie.py --example test2-rare-match --message 'Give me my reading.'
    python scripts/searie/run_searie.py --couple /path/to/couple.json

The second command starts an interactive conversation.  Type ``/quit`` to
finish it.  This script is deliberately independent of Django so it can also
be used for QA before the application integration is complete.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import requests


SCRIPT_DIR = Path(__file__).resolve().parent
# Override with ANTHROPIC_MODEL or --model when a deployment pins a model.
DEFAULT_MODEL = "claude-sonnet-4-6"
DEFAULT_OPENER = "Give me my reading."
API_URL = "https://api.anthropic.com/v1/messages"


def json_file(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as source:
            return json.load(source)
    except FileNotFoundError as exc:
        raise ValueError(f"File not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc


def history_file(path: Path) -> list[dict[str, str]]:
    data = json_file(path)
    if not isinstance(data, list) or any(
        not isinstance(turn, dict)
        or turn.get("role") not in {"user", "assistant"}
        or not isinstance(turn.get("content"), str)
        for turn in data
    ):
        raise ValueError(
            "History must be a JSON array of {'role': 'user'|'assistant', "
            "'content': '...'} objects."
        )
    return data


def example_path(name: str) -> Path:
    filename = name if name.endswith(".json") else f"{name}.json"
    return SCRIPT_DIR / "examples" / filename


def build_system(couple: dict[str, Any], use_cache: bool) -> list[dict[str, Any]]:
    prompt_path = SCRIPT_DIR / "system-prompt.md"
    knowledge_path = SCRIPT_DIR / "knowledge.md"
    try:
        prompt = prompt_path.read_text(encoding="utf-8")
        knowledge = knowledge_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ValueError(f"Required SEARIE asset is missing: {exc.filename}") from exc

    if "{{KNOWLEDGE}}" not in prompt:
        raise ValueError(f"{prompt_path} does not contain the {{\u007bKNOWLEDGE\u007d}} placeholder.")

    static_block: dict[str, Any] = {
        "type": "text",
        "text": prompt.replace("{{KNOWLEDGE}}", knowledge),
    }
    if use_cache:
        static_block["cache_control"] = {"type": "ephemeral"}

    couple_block = "## This couple\n```json\n" + json.dumps(couple, indent=2) + "\n```"
    return [static_block, {"type": "text", "text": couple_block}]


def request_reply(
    *,
    api_key: str,
    model: str,
    max_tokens: int,
    system: list[dict[str, Any]],
    messages: list[dict[str, str]],
) -> str:
    response = requests.post(
        API_URL,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
        },
        timeout=120,
    )
    if not response.ok:
        try:
            detail = response.json().get("error", {}).get("message", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Anthropic API returned HTTP {response.status_code}: {detail}")

    body = response.json()
    text_parts = [block["text"] for block in body.get("content", []) if block.get("type") == "text"]
    if not text_parts:
        raise RuntimeError(f"Anthropic response did not contain text: {body}")
    return "\n".join(text_parts)


def save_history(path: Path, messages: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(messages, indent=2) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Talk to SEARIE using a Dilanu couple payload.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--couple", type=Path, help="Path to a couple JSON payload.")
    source.add_argument("--example", help="Bundled example name, with or without .json.")
    parser.add_argument("--message", help="Send one message and exit instead of starting a chat.")
    parser.add_argument("--history", type=Path, help="JSON conversation history to continue.")
    parser.add_argument("--save-history", type=Path, help="Write the updated conversation history here.")
    parser.add_argument("--model", default=os.getenv("ANTHROPIC_MODEL", DEFAULT_MODEL))
    parser.add_argument("--max-tokens", type=int, default=800)
    parser.add_argument("--no-cache", action="store_true", help="Disable Anthropic prompt caching.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print("ANTHROPIC_API_KEY is required. Export it before running this script.", file=sys.stderr)
        return 2
    if args.max_tokens < 1:
        print("--max-tokens must be positive.", file=sys.stderr)
        return 2

    try:
        payload_path = args.couple or example_path(args.example)
        couple = json_file(payload_path)
        if not isinstance(couple, dict):
            raise ValueError("The couple payload must be a JSON object.")
        messages = history_file(args.history) if args.history else []
        system = build_system(couple, use_cache=not args.no_cache)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    def respond(user_text: str) -> bool:
        messages.append({"role": "user", "content": user_text})
        try:
            reply = request_reply(
                api_key=api_key,
                model=args.model,
                max_tokens=args.max_tokens,
                system=system,
                messages=messages,
            )
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            messages.pop()
            print(f"Request failed: {exc}", file=sys.stderr)
            return False
        messages.append({"role": "assistant", "content": reply})
        print(f"\nSEARIE: {reply}\n")
        if args.save_history:
            save_history(args.save_history, messages)
        return True

    if args.message:
        return 0 if respond(args.message) else 1

    # The invisible opener gives SEARIE the expected headline-led first reading.
    if not messages and not respond(DEFAULT_OPENER):
        return 1
    print("Type a message, or /quit to exit.")
    while True:
        try:
            user_text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user_text.lower() in {"/quit", "/exit"}:
            break
        if user_text:
            respond(user_text)
    if args.save_history:
        save_history(args.save_history, messages)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
