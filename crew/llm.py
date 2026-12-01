"""Tiny Concentrate client (OpenAI-compatible /v1/chat/completions), stdlib only.

The crew eats its own dog food: every agent talks to its model *through Concentrate*,
the same gateway the Adapter agent is wiring into other projects.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

BASE_URL = os.environ.get("CONCENTRATE_BASE_URL", "https://api.concentrate.ai/v1")


class LLMError(RuntimeError):
    pass


def _key() -> str:
    key = os.environ.get("CONCENTRATE_API_KEY", "").strip()
    if not key:
        raise LLMError("CONCENTRATE_API_KEY is not set (put it in .env)")
    return key


def chat(model: str, system: str, user: str, *, max_tokens: int = 4000,
         temperature: float = 0.2, retries: int = 2) -> dict:
    """Return {text, input_tokens, output_tokens, latency_s, model}."""
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    data = json.dumps(body).encode()
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            f"{BASE_URL}/chat/completions", data=data, method="POST",
            headers={"Authorization": f"Bearer {_key()}",
                     "Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                resp = json.loads(r.read())
            text = resp["choices"][0]["message"].get("content") or ""
            usage = resp.get("usage") or {}
            return {
                "text": text,
                "input_tokens": usage.get("prompt_tokens", 0),
                "output_tokens": usage.get("completion_tokens", 0),
                "latency_s": round(time.time() - t0, 2),
                "model": model,
            }
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
        except Exception as e:  # network, timeout, bad JSON
            last = repr(e)
        time.sleep(2 * (attempt + 1))
    raise LLMError(last or "unknown LLM error")


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_json(text: str):
    """Pull the first JSON object out of a model reply (tolerates fences/prose)."""
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    for c in candidates:
        c = c.strip()
        start = c.find("{")
        if start < 0:
            continue
        depth, in_str, esc = 0, False, False
        for i, ch in enumerate(c[start:], start):
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(c[start:i + 1])
                    except json.JSONDecodeError:
                        break
    raise ValueError("no JSON object found in model output")
