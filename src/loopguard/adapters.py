"""Turn chat transcripts into the flat call list that `scan()` takes.

Both formats pair each tool call with its result by id.
"""

from __future__ import annotations

import json
from typing import Any


def _maybe_json(s: Any) -> Any:
    if isinstance(s, str):
        try:
            return json.loads(s)
        except ValueError:
            return s
    return s


def from_anthropic(messages: list[dict]) -> list[dict]:
    """Messages API format: assistant `tool_use` blocks, user `tool_result` blocks."""
    calls: list[dict] = []
    by_id: dict[str, dict] = {}
    for m in messages:
        content = m.get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                c = {"tool": b.get("name", "?"), "args": b.get("input")}
                calls.append(c)
                by_id[b.get("id", "")] = c
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in by_id:
                c = by_id[b["tool_use_id"]]
                res = b.get("content")
                if isinstance(res, list):
                    res = " ".join(x.get("text", "") for x in res if isinstance(x, dict))
                c["result"] = res
                c["error"] = bool(b.get("is_error"))
    return calls


def from_openai(messages: list[dict]) -> list[dict]:
    """Chat Completions format: assistant `tool_calls`, then `role: tool` messages."""
    calls: list[dict] = []
    by_id: dict[str, dict] = {}
    for m in messages:
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function", {})
            c = {"tool": fn.get("name", "?"), "args": _maybe_json(fn.get("arguments"))}
            calls.append(c)
            by_id[tc.get("id", "")] = c
        if m.get("role") == "tool" and m.get("tool_call_id") in by_id:
            by_id[m["tool_call_id"]]["result"] = m.get("content")
    return calls


def detect(data: Any) -> list[dict]:
    """Accept a flat call list, an Anthropic transcript or an OpenAI transcript."""
    if isinstance(data, dict):
        data = data.get("messages") or data.get("calls") or []
    if not isinstance(data, list) or not data:
        return []
    first = data[0]
    if "tool" in first:
        return data
    if any(m.get("tool_calls") or m.get("role") == "tool" for m in data):
        return from_openai(data)
    return from_anthropic(data)
