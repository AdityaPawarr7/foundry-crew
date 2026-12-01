"""Re-grade finished runs with complete diffs.

Found during end-to-end testing: before the fix in tools.sh/git_diff, stored patches kept only
the last ~4 KB of each diff, so for bigger patches the Reviewer and the Judge graded a fragment.
This command rebuilds every verified patch from the Adapter's recorded edits (full text is in
trace.json), saves the complete diff, and re-runs ONLY the Judge (fixed rubric, same model).
Reviewer decisions inside the original runs are left as they were and reported as such.
"""
from __future__ import annotations

import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import judge, tools
from .trace import Trace


def rejudge(root_dir: Path, workdir: Path, workers: int = 6) -> None:
    runs_dir = root_dir / "runs"
    run_dirs = [p.parent for p in sorted(runs_dir.glob("*/trace.json"))
                if p.parent.name not in ("maintenance", "e2e")]
    traces = {d: json.loads((d / "trace.json").read_text()) for d in run_dirs}
    by_repo: dict[str, list] = {}
    for d, t in traces.items():
        for repo, r in t["repos"].items():
            if r.get("checks") and all(c["ok"] for c in r["checks"]) and r.get("edits"):
                by_repo.setdefault(repo, []).append(d)
    log = Trace(runs_dir / "rejudge" / time.strftime("%Y%m%d-%H%M%S"), {"kind": "rejudge"})
    wd = workdir / "rejudge"
    wd.mkdir(parents=True, exist_ok=True)

    def one(repo):
        root = tools.clone(repo, wd)
        for d in by_repo[repo]:
            r = traces[d]["repos"][repo]
            tools.reset_repo(root)
            res = tools.apply_edits(root, r["edits"])
            if not all(x["ok"] for x in res):
                log.event("rejudge", "skip", repo=repo, summary=f"{d.name}: edits no longer apply")
                continue
            diff = tools.git_diff(root)
            lines = sum(1 for l in diff.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---"))
            pf = d / "patches" / (repo.replace("/", "__") + ".diff")
            old = pf.read_text() if pf.exists() else ""
            (d / "patches_truncated").mkdir(exist_ok=True)
            (d / "patches_truncated" / pf.name).write_text(old)
            pf.write_text(diff)
            rec = {"summary": r.get("notes"), "stack": r.get("stack")}
            jd = judge.judge(log, repo, rec, {"diff": diff}, {"notes": r.get("notes")})
            r["judge_score_truncated"] = r.get("judge_score")
            r["judge_truncated"] = r.get("judge")
            r["judge_score"], r["judge"] = jd["score"], jd
            r["diff_lines"], r["diff_chars"] = lines, len(diff)
            r["diff_was_truncated"] = len(old) < len(diff)
            log.event("rejudge", "result", repo=repo,
                      summary=f"{d.name}: {r['judge_score_truncated']} -> {jd['score']} "
                              f"({len(old)} -> {len(diff)} chars)")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, list(by_repo)))
    for d, t in traces.items():
        t["meta"]["rejudged"] = time.strftime("%Y-%m-%d %H:%M:%S")
        (d / "trace.json").write_text(json.dumps(t, indent=1))
    shutil.rmtree(wd, ignore_errors=True)
