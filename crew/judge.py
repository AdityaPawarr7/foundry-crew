"""Independent evaluator: fixed rubric, different model family, NOT versioned with the specs.

Used only to *measure* the crew across iterations, so a spec change can't game its own grade.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import llm

RUBRIC = (Path(__file__).resolve().parent.parent / "eval" / "judge.md").read_text()
JUDGE_MODEL = "gpt-5.4"


def judge(trace, repo, rec, ver, ad) -> dict:
    payload = {"repo": repo, "project_summary": rec.get("summary"), "stack": rec.get("stack"),
               "adapter_notes": ad.get("notes"), "diff": ver["diff"][:40000]}
    try:
        r = llm.chat(JUDGE_MODEL, RUBRIC, json.dumps(payload, indent=1), max_tokens=800,
                     temperature=0)
        out = llm.parse_json(r["text"])
        b = out.get("breakdown", {})
        vals = [float(b[k]) for k in ("correctness", "minimality", "idiomatic", "usability", "safety", "first_class") if k in b]
        out["score"] = round(sum(vals) / len(vals), 1) if vals else float(out.get("score", 0))
        trace.event("judge", "result", repo=repo, llm=r, summary=f"{out['score']}/10", data=out)
        return out
    except Exception as e:
        trace.event("judge", "error", repo=repo, summary=str(e)[:200])
        return {"score": None, "breakdown": {}, "comment": f"judge error: {e}"}
