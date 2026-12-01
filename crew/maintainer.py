"""Maintainer agent: keeps finished integrations fresh as upstream projects and Concentrate move.

`python3 -m crew sync` checks every verified patch from the latest run:
  1. Fresh-clone upstream HEAD; if the base commit moved, record the drift.
  2. `git apply --check` the stored patch against the new HEAD.
  3. If it no longer applies, hand the Adapter the old edits + the failure and let it repair the
     patch (Verifier re-checks it). Result: fresh | upstream_moved_ok | repaired | broken.
  4. Diff Concentrate's live /v1/models against the last snapshot and flag patches that
     reference model ids that disappeared.
`--simulate-drift` perturbs each target file before step 2 (clearly labelled in the output) so the
repair path can be demonstrated even when upstream hasn't changed today.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import agents, tools
from .trace import Trace


def _latest_run(runs_dir: Path, run_id: str | None) -> Path:
    if run_id:
        return runs_dir / run_id
    runs = sorted(p.parent for p in runs_dir.glob("*/trace.json"))
    if not runs:
        raise SystemExit("no runs to maintain")
    return runs[-1]


def _models_check(runs_dir: Path) -> dict:
    tools._MODELS = None
    snap_f = runs_dir / "models_snapshot.json"
    try:
        import urllib.request
        with urllib.request.urlopen("https://api.concentrate.ai/v1/models", timeout=20) as r:
            now = sorted(m["id"] for m in json.loads(r.read()).get("data", []))
    except Exception as e:
        return {"error": str(e)[:200]}
    prev = json.loads(snap_f.read_text()) if snap_f.exists() else None
    snap_f.write_text(json.dumps(now))
    if prev is None:
        return {"count": len(now), "added": [], "removed": [], "first_snapshot": True,
                "ids": now, "prev_ids": now}
    return {"count": len(now), "added": sorted(set(now) - set(prev)),
            "removed": sorted(set(prev) - set(now)), "ids": now, "prev_ids": prev}


def _perturb(root: Path, rel: str, edits: list[dict]) -> str:
    """Simulate upstream drift: change the exact text our edits anchor on."""
    p = root / rel
    text = p.read_text(errors="ignore")
    for e in edits:
        if e.get("path") == rel and e.get("find") and e["find"] in text:
            first = e["find"].splitlines()[0]
            ind = re.match(r"\s*", first).group(0)
            marker = "#" if p.suffix in (".py", ".toml", ".yaml", ".yml", ".sh") else "//"
            text = text.replace(first, f"{ind}{marker} upstream refactor (simulated drift)\n{first.rstrip()}  ", 1)
            p.write_text(text)
            return "anchor changed"
    return "no anchor found"


def sync(root_dir: Path, run_id: str | None = None, simulate_drift: bool = False,
         workdir: Path | None = None) -> Path:
    runs_dir = root_dir / "runs"
    run_dir = _latest_run(runs_dir, run_id)
    src = json.loads((run_dir / "trace.json").read_text())
    spec = agents.Spec(root_dir / "specs" / src["meta"]["spec_version"])
    ts = time.strftime("%Y%m%d-%H%M%S")
    out_dir = runs_dir / "maintenance" / ts
    trace = Trace(out_dir, {"kind": "maintenance", "of_run": src["meta"]["run_id"],
                            "spec_version": spec.version, "simulated_drift": simulate_drift,
                            "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    models = _models_check(runs_dir)
    trace.meta["models"] = {k: v for k, v in models.items() if k not in ("ids", "prev_ids")}
    trace.event("maintainer", "models", summary=(
        f"{models.get('count')} Concentrate models; +{len(models.get('added', []))} "
        f"-{len(models.get('removed', []))} since last snapshot"))
    live_ids = set(models.get("ids", []))
    known_ids = set(models.get("prev_ids", [])) | live_ids
    workdir = (workdir or Path.home() / ".crew-work") / f"sync-{ts}"
    workdir.mkdir(parents=True, exist_ok=True)

    for repo, r in src["repos"].items():
        patch_f = run_dir / "patches" / (repo.replace("/", "__") + ".diff")
        if not r.get("checks") or not all(c["ok"] for c in r["checks"]) or not patch_f.exists():
            continue
        t0 = time.time()
        try:
            root = tools.clone(repo, workdir)
            new_sha = tools.head_sha(root)
            moved = bool(r.get("base_sha")) and new_sha != r.get("base_sha")
            sim = ""
            if simulate_drift and r.get("edits"):
                target = next((e["path"] for e in r["edits"] if "find" in e), None)
                if target:
                    sim = _perturb(root, target, r["edits"])
                    tools.sh(["git", "add", "-A"], cwd=str(root))
                    tools.sh(["git", "-c", "user.name=sim", "-c", "user.email=sim@x",
                              "commit", "-qm", "simulated upstream drift"], cwd=str(root))
            code, out = tools.sh(["git", "apply", "--check", str(patch_f.resolve())], cwd=str(root))
            added_lines = "\n".join(l for l in patch_f.read_text().splitlines()
                                    if l.startswith("+") and not l.startswith("+++"))
            quoted = set(re.findall(r'["\']([a-z0-9][a-z0-9.\-/]+)["\']', added_lines))
            stale = sorted(m for m in quoted if m in known_ids and m not in live_ids)
            if code == 0:
                status = "upstream_moved_ok" if moved else "fresh"
                trace.event("maintainer", "check", repo=repo,
                            summary=f"{status}: patch applies to {new_sha[:8]}")
                rec = {"status": status}
            else:
                trace.event("maintainer", "drift", repo=repo,
                            summary=f"patch no longer applies to {new_sha[:8]}: {out.strip()[:160]}")
                recon = {"repo": repo, "strategy": r.get("strategy"), "stack": r.get("stack"),
                         "target_files": [f for f in r.get("target_files", []) if (root / f).is_file()],
                         "summary": "Maintenance repair: re-apply an existing Concentrate integration."}
                fb = [f"MAINTAINER: upstream changed and your previous patch no longer applies "
                      f"(git apply: {out.strip()[:300]}). Re-anchor the same change on the CURRENT "
                      f"file contents shown above; keep the integration behaviour identical."]
                repaired = None
                for rnd in (1, 2):
                    ad = agents.adapter(spec, trace, repo, root, recon, fb, rnd, r.get("edits"),
                                        r.get("plan"))
                    ver = agents.verifier(trace, repo, root, ad.get("edits", []), rnd, hints=True)
                    if ver["passed"]:
                        repaired = ver
                        break
                    fb = [f"VERIFIER {c['name']} failed: {c['detail']}" for c in ver["checks"] if not c["ok"]]
                if repaired:
                    (out_dir / "patches").mkdir(exist_ok=True)
                    (out_dir / "patches" / patch_f.name).write_text(repaired["diff"])
                    rec = {"status": "repaired", "repair_rounds": rnd,
                           "diff_lines": repaired["diff_lines"]}
                else:
                    rec = {"status": "broken"}
                trace.event("maintainer", "result", repo=repo, summary=rec["status"])
            trace.set_repo(repo, **rec, base_sha=r.get("base_sha"), upstream_sha=new_sha,
                           upstream_moved=moved, simulated_drift=sim or None,
                           stale_models=stale, duration_s=round(time.time() - t0, 1))
        except Exception as e:
            trace.event("maintainer", "error", repo=repo, summary=str(e)[:200])
            trace.set_repo(repo, status="error", error=str(e)[:300])
    trace.event("maintainer", "done", summary=json.dumps(
        {s: sum(1 for v in trace.repos.values() if v.get("status") == s)
         for s in {v.get("status") for v in trace.repos.values()}}))
    return out_dir
