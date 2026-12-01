"""Tester agent: end-to-end proof that a patched project really talks to Concentrate.

For each verified patch in a run:
  1. Fresh-clone the repo, apply the stored patch.
  2. The Tester (LLM) reads the README, packaging files, the diff and the Adapter's enable notes
     and writes a setup command and a smoke command that sends one prompt through the
     project's new Concentrate path.
  3. Tools run them in an isolated venv / toolchain, three times:
       positive   real CONCENTRATE_API_KEY, OPENAI_API_KEY deliberately invalid
                  -> must print the sentinel reply, proving the call went to Concentrate
       negative   CONCENTRATE_API_KEY=bad -> must NOT print the sentinel (control: the key is
                  really what authenticates the request)
  4. Result: pass | fail_setup | fail_positive | fail_control | skipped.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import agents, llm, tools
from .trace import Trace

# v1 of the Tester asked the model to echo a sentinel string; some models refuse "say exactly X"
# prompts (shell_gpt's reply: "I can't comply with demands to output an exact phrase"), which
# was a false failure. An arithmetic question every model answers is a cleaner signal.
SENTINEL = "4183"
PROMPT = "What is 47 * 89? Reply with only the number."


def _run(cmd: str, cwd: Path, env: dict, timeout: int) -> tuple[int, str]:
    if not cwd.is_dir():
        return 127, f"working directory missing: {cwd}"
    try:
        p = subprocess.run(["bash", "-lc", cmd], cwd=str(cwd), env=env, capture_output=True,
                           text=True, timeout=timeout)
        return p.returncode, (p.stdout + "\n" + p.stderr)[-3000:]
    except subprocess.TimeoutExpired as e:
        return 124, f"timeout after {timeout}s: {str(e.stdout or '')[-500:]}"


def _fresh_home(env: dict, tag: str) -> None:
    h = Path(env["HOME"]).with_name(Path(env["HOME"]).name.split("~")[0] + "~" + tag)
    shutil.rmtree(h, ignore_errors=True)
    h.mkdir(parents=True)
    env["HOME"] = str(h)


def _base_env(root: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CONCENTRATE", "OPENAI", "ANTHROPIC"))}
    env.update(HOME=str(root.parent / f"home-{root.name}"), PIP_DISABLE_PIP_VERSION_CHECK="1",
               VIRTUAL_ENV=str(root / ".e2e-venv"),
               PATH=f"{root / '.e2e-venv' / 'bin'}:{os.environ.get('PATH', '')}")
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    return env


def test_repo(spec: agents.Spec, trace: Trace, repo: str, r: dict, patch_f: Path, workdir: Path) -> dict:
    t0 = time.time()
    root = tools.clone(repo, workdir)
    code, out = tools.sh(["git", "apply", str(patch_f.resolve())], cwd=str(root))
    if code != 0:
        return {"status": "fail_setup", "stage": "apply", "detail": out[-400:]}
    files = {n: tools.read_file(root, n, 4000) for n in
             ("README.md", "pyproject.toml", "setup.py", "requirements.txt", "package.json", "go.mod", "Makefile")
             if (root / n).is_file()}
    payload = {"repo": repo, "stack": r.get("stack"), "enable_notes": r.get("notes"),
               "acceptance": (r.get("plan") or {}).get("acceptance"),
               "diff": patch_f.read_text()[:12000], "files": files,
               "sentinel_prompt": PROMPT, "expected_answer": SENTINEL, "available": "uv (can create venvs with any Python 3.10-3.13 via `uv venv -p 3.12`), pip, go 1.2x, node 22, npm"}
    key = os.environ.get("CONCENTRATE_API_KEY", "")
    scrub = lambda s: s.replace(key, "<CONCENTRATE_API_KEY>") if key else s
    env = _base_env(root)
    attempts, last_setup, plan = [], None, {}
    for attempt in (1, 2, 3):
        if attempt == 2:
            payload["previous_attempt"] = {"plan": plan, "result": attempts[-1]}
            payload["instruction"] = ("Your previous commands did not show the sentinel. Fix the "
                                      "COMMANDS only (you cannot change the project). If the output "
                                      "shows the patch itself is broken, keep the same commands.")
        plan = agents._call(spec, trace, "tester", json.dumps(payload, indent=1), repo=repo,
                            rnd=attempt, max_tokens=3000)
        trace.event("tester", "plan", repo=repo, round=attempt, data=plan,
                    summary=(plan.get("smoke") or plan.get("skip") or "")[:160])
        if plan.get("skip"):
            return {"status": "skipped", "detail": plan.get("skip"), "plan": plan}
        if plan.get("setup") != last_setup:
            if last_setup is not None:
                shutil.rmtree(root / ".e2e-venv", ignore_errors=True)
            c, o = _run(plan.get("setup", "true"), root, env, timeout=480)
            last_setup = plan.get("setup")
            if c != 0:
                attempts.append({"stage": "setup", "exit": c, "out": scrub(o)[-1200:]})
                continue
        extra = {k: str(v) for k, v in (plan.get("env") or {}).items()
                 if "KEY" not in k.upper() and k not in ("PATH", "HOME", "VIRTUAL_ENV")}
        _fresh_home(env, "neg")
        neg_env = {**env, **extra, "CONCENTRATE_API_KEY": "ck-invalid-e2e", "OPENAI_API_KEY": "sk-invalid-e2e-openai"}
        c2, o2 = _run(plan["smoke"] + " < /dev/null", root, neg_env, timeout=180)
        _fresh_home(env, "pos")
        pos_env = {**env, **extra, "CONCENTRATE_API_KEY": key, "OPENAI_API_KEY": "sk-invalid-e2e-openai"}
        c1, o1 = _run(plan["smoke"] + " < /dev/null", root, pos_env, timeout=180)
        attempts.append({"stage": "positive", "exit": c1, "out": scrub(o1)[-1200:]})
        if SENTINEL in o1:
            break
    else:
        last = attempts[-1]
        return {"status": "fail_setup" if last["stage"] == "setup" else "fail_positive",
                "stage": last["stage"], "plan": plan, "attempts": len(attempts),
                "positive": last, "detail": last["out"][-600:], "duration_s": round(time.time() - t0, 1)}
    status = "pass" if SENTINEL not in o2 else "fail_control"
    return {"status": status, "plan": plan, "attempts": attempt,
            "positive": {"exit": c1, "out": scrub(o1)[-1200:]},
            "negative": {"exit": c2, "out": scrub(o2)[-800:]}, "duration_s": round(time.time() - t0, 1)}


def e2e(root_dir: Path, run_id: str | None = None, repos: list[str] | None = None,
        workdir: Path | None = None, workers: int = 3) -> Path:
    runs_dir = root_dir / "runs"
    run_dir = runs_dir / run_id if run_id else sorted(
        p.parent for p in runs_dir.glob("*/trace.json") if p.parent.name not in ("maintenance", "e2e"))[-1]
    src = json.loads((run_dir / "trace.json").read_text())
    spec = agents.Spec(root_dir / "specs" / src["meta"]["spec_version"])
    if not (spec.dir / "tester.md").exists():
        spec.prompt = lambda a, _d=root_dir: (_d / "eval" / "tester.md").read_text() if a == "tester" else (spec.dir / f"{a}.md").read_text()
    spec.cfg["models"].setdefault("tester", "claude-sonnet-4-6")
    ts = time.strftime("%Y%m%d-%H%M%S")
    trace = Trace(runs_dir / "e2e" / ts, {"kind": "e2e", "of_run": src["meta"]["run_id"],
                                         "spec_version": spec.version, "sentinel": SENTINEL,
                                         "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    wd = (workdir or Path.home() / ".crew-work") / f"e2e-{ts}"
    wd.mkdir(parents=True, exist_ok=True)
    todo = []
    for repo, r in src["repos"].items():
        if repos and repo not in repos:
            continue
        pf = run_dir / "patches" / (repo.replace("/", "__") + ".diff")
        if r.get("checks") and all(c["ok"] for c in r["checks"]) and pf.exists():
            todo.append((repo, r, pf))

    def one(item):
        repo, r, pf = item
        trace.set_repo(repo, status="running")
        try:
            res = test_repo(spec, trace, repo, r, pf, wd)
        except Exception as e:
            res = {"status": "error", "detail": str(e)[:400]}
        trace.event("tester", "result", repo=repo, summary=f"{res['status']}"
                    + (f" ({res.get('stage')})" if res.get("stage") else ""))
        trace.set_repo(repo, **res)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, todo))
    trace.event("tester", "done", summary=json.dumps(
        {s: sum(1 for v in trace.repos.values() if v.get("status") == s)
         for s in {v.get("status") for v in trace.repos.values()}}))
    shutil.rmtree(wd, ignore_errors=True)
    return trace.run_dir
