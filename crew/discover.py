"""Discovery: find candidate OSS LLM projects on GitHub (no hand-picked list required)."""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request

QUERIES = [
    "llm chat openai in:description,readme stars:>5000 archived:false",
    "openai-compatible in:description,readme stars:>2000 archived:false",
    "ai agent framework openai in:description stars:>8000 archived:false",
    "topic:llm topic:openai stars:>3000 archived:false",
]
MAX_SIZE_KB = 1_200_000  # skip giant monorepos


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "foundry-crew"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def search(trace, exclude: set[str] = frozenset(), per_query: int = 15) -> list[dict]:
    seen, out = set(exclude), []
    for q in QUERIES:
        url = ("https://api.github.com/search/repositories?" +
               urllib.parse.urlencode({"q": q, "sort": "stars", "order": "desc",
                                       "per_page": per_query}))
        try:
            items = _get(url).get("items", [])
        except Exception as e:
            trace.event("discovery", "search_error", summary=f"{q[:40]}…: {str(e)[:120]}")
            continue
        added = 0
        for d in items:
            fn = d["full_name"]
            if fn.lower() in seen or d.get("size", 0) > MAX_SIZE_KB:
                continue
            seen.add(fn.lower())
            out.append({
                "full_name": fn, "description": (d.get("description") or "")[:300],
                "language": d.get("language"), "stars": d.get("stargazers_count", 0),
                "size_kb": d.get("size", 0),
                "license": (d.get("license") or {}).get("spdx_id"),
                "archived": d.get("archived", False), "pushed_at": d.get("pushed_at"),
                "topics": d.get("topics", [])[:8], "html_url": d.get("html_url"),
                "source": f"github search: {q}",
            })
            added += 1
        trace.event("discovery", "search", summary=f"+{added} repos from “{q}”",
                    data={"query": q, "added": added})
        time.sleep(1.5)  # unauthenticated search: 10 req/min
    return out
