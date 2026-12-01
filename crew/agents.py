"""The five Foundry Crew agents. Each LLM agent = (spec file, model, input builder, output schema)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import llm, tools
from .trace import Trace


class Spec:
    def __init__(self, spec_dir: Path):
        self.dir = spec_dir
        self.cfg = json.loads((spec_dir / "config.json").read_text())
        self.version = self.cfg["version"]

    def prompt(self, agent: str) -> str:
        return (self.dir / f"{agent}.md").read_text()

    def model(self, agent: str) -> str:
        return self.cfg["models"][agent]


def _call(spec: Spec, trace: Trace, agent: str, user: str, *, repo=None, rnd=None,
          max_tokens=4000) -> dict:
    """Call an LLM agent, parse JSON, log to the trace. One re-ask on bad JSON."""
    r = llm.chat(spec.model(agent), spec.prompt(agent), user, max_tokens=max_tokens)
    try:
        out = llm.parse_json(r["text"])
        parse_ok = True
    except ValueError:
        trace.event(agent, "bad_json", repo=repo, round=rnd, llm=r,
                    summary="output was not valid JSON; re-asking once")
        r2 = llm.chat(spec.model(agent), spec.prompt(agent),
                      user + "\n\nYour previous reply was not valid JSON. Reply with ONLY the JSON object.",
                      max_tokens=max_tokens)
        r = {**r2, "input_tokens": r["input_tokens"] + r2["input_tokens"],
             "output_tokens": r["output_tokens"] + r2["output_tokens"],
             "latency_s": r["latency_s"] + r2["latency_s"]}
        out = llm.parse_json(r["text"])
        parse_ok = False
    trace.event(agent, "llm_call", repo=repo, round=rnd, llm=r, json_first_try=parse_ok)
    return out


# ---------------- Scout ----------------
def scout(spec: Spec, trace: Trace, candidates: list[dict]) -> list[dict]:
    slim = [{k: c.get(k) for k in ("full_name", "description", "language", "stars", "size_kb",
                                   "license", "archived", "pushed_at", "topics")} for c in candidates]
    out = _call(spec, trace, "scout", json.dumps(slim), max_tokens=12000)
    ranked = out.get("ranked", [])
    trace.event("scout", "result", data=ranked,
                summary=f"{sum(1 for r in ranked if r.get('go'))}/{len(ranked)} marked go")
    return ranked


# ---------------- Recon ----------------
def recon(spec: Spec, trace: Trace, repo: str, root: Path) -> dict:
    hits = tools.grep_seams(root)
    payload = {
        "repo": repo,
        "tree": tools.tree(root),
        "grep_hits": hits,
        "key_files": tools.key_files(root),
    }
    out = _call(spec, trace, "recon", json.dumps(payload, indent=1)[:60000], repo=repo)
    # keep only target files that exist
    tf = [f for f in out.get("target_files", []) if (root / f).is_file()]
    dropped = [f for f in out.get("target_files", []) if f not in tf]
    out["target_files"] = tf[: spec.cfg["max_target_files"]]
    out["hallucinated_files"] = dropped
    trace.event("recon", "result", repo=repo, data=out,
                summary=f"strategy={out.get('strategy')} targets={out['target_files']}"
                        + (f" (dropped {len(dropped)} nonexistent)" if dropped else ""))
    return out


# ---------------- Adapter ----------------
def adapter(spec: Spec, trace: Trace, repo: str, root: Path, rec: dict,
            feedback: list[str], rnd: int, prev_edits=None, plan=None) -> dict:
    names = list(rec["target_files"])
    if plan and spec.cfg.get("validate_plan"):
        names += [st["file"] for st in plan.get("steps", [])
                  if st.get("file") not in names and (root / st["file"]).is_file()]
    files = {f: tools.read_file(root, f, spec.cfg["excerpt_chars"]) for f in names}
    payload = {"repo": repo, "recon": rec, "target_files": files}
    if plan:
        payload["plan"] = plan
    if spec.cfg.get("include_model_list"):
        payload["concentrate_models_sample"] = tools.concentrate_models()
    if feedback:
        payload["feedback_from_previous_round"] = feedback
    if feedback and prev_edits is not None and spec.cfg.get("show_previous_patch"):
        payload["your_previous_edits"] = prev_edits
        payload["important"] = ("The repo has been RESET to its original state. Return a COMPLETE "
                                "edit list against the ORIGINAL files shown above, not a delta on "
                                "top of your previous edits.")
    out = _call(spec, trace, "adapter", json.dumps(payload, indent=1), repo=repo,
                rnd=rnd, max_tokens=spec.cfg.get("adapter_max_tokens", 8000))
    trace.event("adapter", "result", repo=repo, round=rnd,
                summary=f"{len(out.get('edits', []))} edits, strategy={out.get('strategy')}",
                data={"strategy": out.get("strategy"), "env_vars": out.get("env_vars"),
                      "notes": out.get("notes"),
                      "edits": [{"path": e.get("path"),
                                 "kind": "create" if "create" in e else "edit"}
                                for e in out.get("edits", [])]})
    return out


# ---------------- Verifier (deterministic tool agent) ----------------
ENV_RE = re.compile(r"CONCENTRATE_API_KEY|os\.environ|process\.env|getenv|env\(|api_key_env|\$\{?[A-Z_]+", re.I)


def verifier(trace: Trace, repo: str, root: Path, edits: list[dict], rnd: int,
             hints: bool = False) -> dict:
    tools.reset_repo(root)
    applied = tools.apply_edits(root, edits, hints=hints)
    checks = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    check("has_edits", len(edits) > 0, f"{len(edits)} edits")
    bad = [a for a in applied if not a["ok"]]
    check("edits_apply", not bad and applied,
          "; ".join(f"{a['path']}: {a['error']}" for a in bad))
    touched = sorted({a["path"] for a in applied if a["ok"]})
    syn = [(f, *tools.syntax_check(root, f)) for f in touched]
    sbad = [s for s in syn if not s[1]]
    check("syntax_ok", not sbad, "; ".join(f"{f}: {d}" for f, _, d in sbad))
    added = "\n".join((e.get("replace") or e.get("create") or "") for e in edits)
    check("base_url_present", "api.concentrate.ai/v1" in added,
          "" if "api.concentrate.ai/v1" in added else "patch never mentions https://api.concentrate.ai/v1")
    leak = tools.KEY_LEAK_RE.search(added)
    check("no_hardcoded_key", not leak, leak.group(0)[:12] + "…" if leak else "")
    check("key_from_env_or_config", bool(ENV_RE.search(added)),
          "" if ENV_RE.search(added) else "no env var / config lookup for the API key found")
    diff = tools.git_diff(root) if touched else ""
    lines = sum(1 for l in diff.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---"))
    report = {"passed": all(c["ok"] for c in checks), "checks": checks,
              "files_touched": touched, "diff_lines": lines, "diff": diff}
    trace.event("verifier", "result", repo=repo, round=rnd,
                summary=("PASS" if report["passed"] else "FAIL: " +
                         ", ".join(c["name"] for c in checks if not c["ok"])),
                data={k: v for k, v in report.items() if k != "diff"})
    return report


# ---------------- Reviewer ----------------
def reviewer(spec: Spec, trace: Trace, repo: str, rec: dict, ver: dict, rnd: int,
             root: Path = None, plan=None) -> dict:
    payload = {"repo": repo, "recon": rec,
               "verifier": {k: v for k, v in ver.items() if k != "diff"},
               "diff": ver["diff"][:40000]}
    if spec.cfg.get("include_model_list"):
        payload["concentrate_models_sample"] = tools.concentrate_models()
    if plan:
        payload["plan"] = plan
    if spec.cfg.get("reviewer_sees_files"):
        payload["original_target_files"] = {f: tools.read_file(root, f, 8000) for f in rec["target_files"]}
    out = _call(spec, trace, "reviewer", json.dumps(payload, indent=1), repo=repo, rnd=rnd)
    try:
        out["score"] = int(out.get("score", 0))
    except (TypeError, ValueError):
        out["score"] = 0
    trace.event("reviewer", "result", repo=repo, round=rnd,
                summary=f"{out.get('verdict')} ({out['score']}/10)", data=out)
    return out


# ---------------- Planner (v3+) ----------------
def planner(spec: Spec, trace: Trace, repo: str, root: Path, rec: dict) -> dict:
    files = {f: tools.read_file(root, f, spec.cfg["excerpt_chars"]) for f in rec["target_files"]}
    payload = {"repo": repo, "recon": rec, "target_files": files,
               "concentrate_models_sample": tools.concentrate_models()}
    out = _call(spec, trace, "planner", json.dumps(payload, indent=1), repo=repo, max_tokens=4000)
    steps = out.get("steps", [])
    if spec.cfg.get("validate_plan"):
        # a step may only touch a file that exists, or create one in an existing directory
        ok, dropped = [], []
        for st in steps:
            f = st.get("file", "")
            if (root / f).is_file() or ((root / f).parent.is_dir() and "create" in st.get("change", "").lower()):
                ok.append(st)
            else:
                dropped.append(f)
        steps = ok[: spec.cfg.get("max_plan_steps", 99)]
        out["steps"], out["dropped_steps"] = steps, dropped
    trace.event("planner", "result", repo=repo, data=out,
                summary=f"{out.get('integration_level')} plan, {len(steps)} steps"
                        + (f" (dropped {len(out['dropped_steps'])} on missing files)" if out.get("dropped_steps") else ""))
    return out
