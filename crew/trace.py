"""Structured run trace -> runs/<run_id>/trace.json (feeds the dashboard)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class Trace:
    def __init__(self, run_dir: Path, meta: dict):
        self.run_dir = run_dir
        self.t0 = time.time()
        self.meta = meta
        self.events: list[dict] = []
        self.repos: dict[str, dict] = {}
        self.lock = threading.RLock()
        run_dir.mkdir(parents=True, exist_ok=True)

    def event(self, agent: str, kind: str, *, repo=None, round=None, llm=None,
              summary: str = "", data=None, **extra):
        e = {"t": round_(time.time() - self.t0), "agent": agent, "kind": kind,
             "repo": repo, "round": round, "summary": summary}
        if llm:
            e.update(model=llm["model"], input_tokens=llm["input_tokens"],
                     output_tokens=llm["output_tokens"], latency_s=llm["latency_s"])
        if data is not None:
            e["data"] = data
        e.update(extra)
        with self.lock:
            self.events.append(e)
        tag = f"[{agent}{'/' + repo.split('/')[-1] if repo else ''}{' r' + str(round) if round else ''}]"
        print(f"{e['t']:7.1f}s {tag:<34} {kind}: {summary}", flush=True)
        self.save()

    def set_repo(self, repo: str, **fields):
        with self.lock:
            self.repos.setdefault(repo, {}).update(fields)
        self.save()

    def save(self):
        with self.lock:
            self._save()

    def _save(self):
        doc = {"meta": {**self.meta, "elapsed_s": round_(time.time() - self.t0)},
               "repos": self.repos, "events": self.events}
        (self.run_dir / "trace.json").write_text(json.dumps(doc, indent=1))


def round_(x):
    return round(x, 2)
