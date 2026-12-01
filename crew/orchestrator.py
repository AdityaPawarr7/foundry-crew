"""Orchestrator: Scout -> (per repo) Recon -> [Adapter -> Verifier -> Reviewer] loop -> Judge."""
from __future__ import annotations

import json
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import agents, discover, judge, tools
from .trace import Trace


def run_repo(spec: agents.Spec, trace: Trace, repo: str, workdir: Path, run_dir: Path):
    t0 = time.time()
    trace.set_repo(repo, status="running")
    try:
        root = tools.clone(repo, workdir)
        base_sha = tools.head_sha(root)
        trace.set_repo(repo, base_sha=base_sha)
        trace.event("orchestrator", "cloned", repo=repo, summary=f"{root.name} @ {base_sha[:8]}")
        rec = agents.recon(spec, trace, repo, root)
        if not rec["target_files"]:
            trace.set_repo(repo, status="no_targets", rounds=0, recon=rec,
                           duration_s=round(time.time() - t0, 1))
            return
        plan = agents.planner(spec, trace, repo, root, rec) if spec.cfg.get("planner") else None
        if plan:
            trace.set_repo(repo, plan=plan)
        feedback: list[str] = []
        final = None
        best = None  # best verified+reviewed round (used when keep_best is on)
        prev_edits = None
        rounds_log = []
        for rnd in range(1, spec.cfg["max_rounds"] + 1):
            ad = agents.adapter(spec, trace, repo, root, rec, feedback, rnd, prev_edits, plan)
            prev_edits = ad.get("edits", [])
            ver = agents.verifier(trace, repo, root, ad.get("edits", []), rnd,
                                  hints=spec.cfg.get("verifier_hints", False))
            entry = {"round": rnd, "verifier_passed": ver["passed"],
                     "failed_checks": [c["name"] for c in ver["checks"] if not c["ok"]]}
            if not ver["passed"]:
                feedback = [f"VERIFIER {c['name']} failed: {c['detail']}"
                            for c in ver["checks"] if not c["ok"]]
                entry["verifier_feedback"] = feedback[:4]
                rounds_log.append(entry)
                final = {"adapter": ad, "verifier": ver, "review": None}
                continue
            rev = agents.reviewer(spec, trace, repo, rec, ver, rnd, root, plan)
            entry.update(review_verdict=rev.get("verdict"), review_score=rev["score"],
                         review_feedback=(rev.get("feedback") or "")[:400],
                         plan_coverage=rev.get("plan_coverage"))
            rounds_log.append(entry)
            final = {"adapter": ad, "verifier": ver, "review": rev}
            if best is None or rev["score"] >= best["review"]["score"]:
                best = final
            undone = [k for k, v in (rev.get("plan_coverage") or {}).items() if v != "done"]
            if spec.cfg.get("require_plan_coverage") and undone and rev.get("verdict") == "approve":
                rev["verdict"] = "revise"
                rev["gate"] = f"plan steps not done: {', '.join(undone)}"
                entry["review_verdict"] = "revise (gate)"
                trace.event("orchestrator", "gate", repo=repo, round=rnd,
                            summary=f"approval blocked: plan steps not done {undone}")
            if rev.get("verdict") == "approve" and rev["score"] >= spec.cfg["reviewer_min_score"]:
                break
            feedback = [f"REVIEWER: {rev.get('feedback', '')}"] + \
                       [f"ISSUE: {i}" for i in rev.get("issues", [])] + \
                       ([f"GATE: finish plan steps {undone}"] if spec.cfg.get("require_plan_coverage") and undone else [])

        if spec.cfg.get("keep_best") and best is not None and best is not final:
            trace.event("orchestrator", "keep_best", repo=repo,
                        summary=f"last round was worse; reverting to best patch (review {best['review']['score']})")
            final = best
            tools.reset_repo(root)
            final["verifier"] = agents.verifier(trace, repo, root, final["adapter"].get("edits", []), 0)
        ver, rev, ad = final["verifier"], final["review"], final["adapter"]
        approved = bool(rev and rev.get("verdict") == "approve" and not rev.get("gate")
                        and rev["score"] >= spec.cfg["reviewer_min_score"] and ver["passed"])
        status = "approved" if approved else ("verify_failed" if not ver["passed"] else "rejected")
        patch = run_dir / "patches" / (repo.replace("/", "__") + ".diff")
        patch.parent.mkdir(exist_ok=True)
        patch.write_text(ver.get("diff", ""))
        # Independent judge (fixed rubric + different model family, identical across versions)
        jd = judge.judge(trace, repo, rec, ver, ad) if ver["passed"] else \
            {"score": 0, "breakdown": {}, "comment": "patch did not pass verification"}
        trace.set_repo(repo, status=status, rounds=len(rounds_log), rounds_log=rounds_log,
                       strategy=rec.get("strategy"), stack=rec.get("stack"),
                       target_files=rec["target_files"],
                       hallucinated_files=rec.get("hallucinated_files", []),
                       files_touched=ver["files_touched"], diff_lines=ver["diff_lines"],
                       checks=ver["checks"], review_score=rev["score"] if rev else None,
                       judge_score=jd["score"], judge=jd,
                       env_vars=ad.get("env_vars"), notes=ad.get("notes"),
                       edits=ad.get("edits", []),
                       plan_coverage=(rev or {}).get("plan_coverage"),
                       review_checklist=(rev or {}).get("checklist"),
                       duration_s=round(time.time() - t0, 1))
    except Exception as e:
        trace.event("orchestrator", "error", repo=repo, summary=str(e)[:300])
        trace.set_repo(repo, status="error", error=str(e)[:500],
                       tb=traceback.format_exc()[-1500:], duration_s=round(time.time() - t0, 1))


def run(spec_dir: Path, candidates_file: Path, out_root: Path, workdir: Path,
        top_n: int = 5, workers: int = 3, label: str = "", pin=None) -> Path:
    spec = agents.Spec(spec_dir)
    run_id = time.strftime("%Y%m%d-%H%M%S") + f"-{spec.version}"
    run_dir = out_root / run_id
    trace = Trace(run_dir, {"run_id": run_id, "spec_version": spec.version,
                            "spec_notes": spec.cfg.get("notes", ""), "label": label,
                            "config": spec.cfg, "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    smoke = tools.concentrate_smoke()
    trace.event("orchestrator", "gateway_check", summary=f"Concentrate smoke test {smoke}")
    if not smoke.get("ok"):
        raise SystemExit(f"Concentrate gateway check failed: {smoke}")

    names = [l.strip() for l in candidates_file.read_text().splitlines()
             if l.strip() and not l.startswith("#")]
    if pin:
        names += [p for p in pin if p not in names]
    cands = []
    for n in names:
        try:
            m = tools.github_meta(n)
            m["source"] = "seed list"
            cands.append(m)
        except Exception as e:
            trace.event("orchestrator", "meta_error", repo=n, summary=str(e)[:200])
    if spec.cfg.get("discover"):
        found = discover.search(trace, exclude={c["full_name"].lower() for c in cands})
        cands += found
    trace.meta["candidates"] = cands
    ranked = agents.scout(spec, trace, cands)
    go = [r["repo"] for r in sorted(ranked, key=lambda r: -float(r.get("score", 0)))
          if r.get("go")][:top_n]
    if pin:  # hold the repo set fixed across versions so iterations are comparable
        go = pin
    trace.meta["scout"] = ranked
    trace.meta["selected"] = go
    for r in ranked:
        if r["repo"] not in go:
            trace.set_repo(r["repo"], status="skipped_by_scout", scout_reason=r.get("reason"))
    workdir = workdir / run_id
    workdir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(lambda r: run_repo(spec, trace, r, workdir, run_dir), go))
    trace.event("orchestrator", "done", summary=json.dumps(
        {s: sum(1 for v in trace.repos.values() if v.get("status") == s)
         for s in {v.get("status") for v in trace.repos.values()}}))
    return run_dir
