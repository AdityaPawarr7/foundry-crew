"""Deterministic tools the agents use. Agents decide; tools do."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

CODE_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".mjs", ".cjs",
            ".yaml", ".yml", ".toml", ".json", ".env", ".example", ".md"}
SKIP_DIRS = {".git", "node_modules", "dist", "build", "vendor", "__pycache__",
             ".venv", "venv", "site-packages", "docs", "test", "tests", "examples"}
SEAM_RE = re.compile(
    r"openai|base_?url|api\.openai\.com|OPENAI_API_KEY|chat/completions|/v1/responses|api_base",
    re.I)


def sh(cmd: list[str], cwd: str | None = None, timeout: int = 120,
       limit: int | None = 4000) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    out = p.stdout + p.stderr
    return p.returncode, out if limit is None else out[-limit:]


# ---------- GitHub ----------
def github_meta(full_name: str) -> dict:
    try:
        return _github_meta(full_name)
    except Exception:
        # some networks only allow the search API; it returns the same repo object
        import urllib.parse
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": f"repo:{full_name}"})
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "foundry-crew"})
        with urllib.request.urlopen(req, timeout=30) as r:
            items = json.loads(r.read()).get("items", [])
        if not items:
            raise
        return _shape(items[0])


def _github_meta(full_name: str) -> dict:
    req = urllib.request.Request(f"https://api.github.com/repos/{full_name}",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "foundry-crew"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read())
    return _shape(d)


def _shape(d: dict) -> dict:
    return {
        "full_name": d["full_name"],
        "description": (d.get("description") or "")[:300],
        "language": d.get("language"),
        "stars": d.get("stargazers_count", 0),
        "size_kb": d.get("size", 0),
        "license": (d.get("license") or {}).get("spdx_id"),
        "archived": d.get("archived", False),
        "pushed_at": d.get("pushed_at"),
        "default_branch": d.get("default_branch"),
        "topics": d.get("topics", [])[:8],
        "html_url": d.get("html_url"),
    }


def head_sha(root: Path) -> str:
    _, out = sh(["git", "rev-parse", "HEAD"], cwd=str(root))
    return out.strip().splitlines()[-1] if out.strip() else ""


def clone(full_name: str, workdir: Path) -> Path:
    dest = workdir / full_name.replace("/", "__")
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    code, out = sh(["git", "clone", "--depth", "1", "--quiet",
                    f"https://github.com/{full_name}.git", str(dest)], timeout=300)
    if code != 0:
        raise RuntimeError(f"clone failed: {out[-500:]}")
    return dest


# ---------- Repo inspection ----------
def _walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            yield Path(dirpath) / f


def tree(root: Path, limit: int = 250) -> str:
    out = []
    for p in sorted(_walk(root)):
        rel = p.relative_to(root)
        if len(rel.parts) <= 4:
            out.append(str(rel))
        if len(out) >= limit:
            out.append("... (truncated)")
            break
    return "\n".join(out)


def grep_seams(root: Path, limit: int = 60) -> list[dict]:
    hits = []
    for p in _walk(root):
        if p.suffix.lower() not in CODE_EXT and not p.name.startswith(".env"):
            continue
        if p.suffix == ".md" or p.stat().st_size > 400_000:
            continue
        try:
            for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                if SEAM_RE.search(line):
                    hits.append({"file": str(p.relative_to(root)), "line": i,
                                 "text": line.strip()[:160]})
                    if len(hits) >= limit:
                        return hits
        except OSError:
            continue
    return hits


def read_file(root: Path, rel: str, max_chars: int = 14000) -> str:
    p = (root / rel).resolve()
    if not str(p).startswith(str(root.resolve())) or not p.is_file():
        return f"<<missing: {rel}>>"
    t = p.read_text(errors="ignore")
    return t if len(t) <= max_chars else t[:max_chars] + "\n... (truncated)"


def key_files(root: Path) -> dict[str, str]:
    names = ["README.md", "pyproject.toml", "package.json", "go.mod", "setup.py",
             ".env.example", "config.example.yaml", "config-example.yaml"]
    return {n: read_file(root, n, 3000) for n in names if (root / n).is_file()}


# ---------- Applying + verifying edits ----------
def _closest(text: str, find: str, n: int = 3) -> str:
    import difflib
    first = (find.strip().splitlines() or [""])[0].strip()
    lines = text.splitlines()
    best = difflib.get_close_matches(first, [l.strip() for l in lines], n=n, cutoff=0.4)
    return " | ".join(best)


def apply_edits(root: Path, edits: list[dict], hints: bool = False) -> list[dict]:
    """edits: [{path, find, replace}] or [{path, create: <content>}]. Returns per-edit results."""
    results = []
    for e in edits:
        path = e.get("path", "")
        p = (root / path).resolve()
        if not str(p).startswith(str(root.resolve())):
            results.append({"path": path, "ok": False, "error": "path escapes repo"})
            continue
        if "create" in e:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(e["create"])
            results.append({"path": path, "ok": True, "kind": "create"})
            continue
        if not p.is_file():
            results.append({"path": path, "ok": False, "error": "file not found"})
            continue
        text = p.read_text(errors="ignore")
        find = e.get("find", "")
        n = text.count(find) if find else 0
        if n != 1:
            err = f"find-string matched {n} times (need exactly 1)"
            if hints and n == 0:
                c = _closest(text, find)
                if c:
                    err += f". Closest real lines in the file: {c[:400]}"
            if hints and n > 1:
                err += ". Include more surrounding lines so it is unique."
            results.append({"path": path, "ok": False, "error": err})
            continue
        p.write_text(text.replace(find, e.get("replace", ""), 1))
        results.append({"path": path, "ok": True, "kind": "edit"})
    return results


def syntax_check(root: Path, rel: str) -> tuple[bool, str]:
    p = root / rel
    if not p.is_file():
        return False, "missing"
    suf = p.suffix.lower()
    try:
        if suf == ".py":
            import ast
            ast.parse(p.read_text(errors="ignore"), filename=str(p))
            return True, ""
        if suf in {".js", ".mjs", ".cjs"}:
            if shutil.which("node"):
                code, out = sh(["node", "--check", str(p)])
                return code == 0, out.strip()[-300:]
        if suf == ".json":
            json.loads(p.read_text())
            return True, ""
        if suf in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore
                yaml.safe_load(p.read_text())
            except ImportError:
                pass
            return True, ""
        if suf == ".toml":
            try:
                import tomllib  # py3.11+
                tomllib.loads(p.read_text())
            except ImportError:
                pass
            return True, ""
        if suf == ".go" and shutil.which("gofmt"):
            code, out = sh(["gofmt", "-l", "-e", str(p)])
            return code == 0, out.strip()[-300:]
    except Exception as ex:
        return False, str(ex)[:300]
    return True, "no checker for this file type (skipped)"


def git_diff(root: Path) -> str:
    sh(["git", "add", "-A"], cwd=str(root))
    # BUG FIXED after v5: sh() used to keep only the LAST 4000 chars, so stored patches (and the
    # diffs the Reviewer and Judge read) were cut off for any patch over ~4 KB.
    _, out = sh(["git", "diff", "--cached", "--stat"], cwd=str(root), limit=None)
    _, full = sh(["git", "diff", "--cached", "--binary"], cwd=str(root), limit=None)
    return out + "\n" + full


def reset_repo(root: Path):
    sh(["git", "reset", "--hard", "--quiet"], cwd=str(root))
    sh(["git", "clean", "-fdq"], cwd=str(root))


KEY_LEAK_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9_\-]{20,}|ck_[A-Za-z0-9]{16,})")


def concentrate_smoke(model: str = "claude-haiku-4-5") -> dict:
    """Live gateway check (playbook 3a + a 1-token round trip)."""
    from . import llm
    try:
        r = llm.chat(model, "Reply with exactly: OK", "ping", max_tokens=20, retries=0)
        return {"ok": bool(r["text"].strip()), "latency_s": r["latency_s"]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


_MODELS = None


def concentrate_models() -> list[str]:
    """A short, real list of model ids from GET /v1/models (cached)."""
    global _MODELS
    if _MODELS is None:
        try:
            with urllib.request.urlopen("https://api.concentrate.ai/v1/models", timeout=20) as r:
                ids = [m["id"] for m in json.loads(r.read()).get("data", [])]
            pref = [i for i in ids if i in ("auto",) or i.startswith(("claude-sonnet", "claude-haiku", "gpt-5.4", "gpt-4.1", "gemini-2.5"))]
            _MODELS = ["auto"] + pref[:15] if "auto" not in pref else pref[:16]
        except Exception:
            _MODELS = ["auto", "claude-sonnet-4-6", "claude-haiku-4-5", "gpt-5.4", "gpt-5.4-mini"]
    return _MODELS
