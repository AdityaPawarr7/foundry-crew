"""Build the self-contained, Concentrate-themed dashboard.html from runs/."""
from __future__ import annotations

import json
from pathlib import Path


def _load(trace_file: Path) -> dict:
    t = json.loads(trace_file.read_text())
    patches = {}
    for p in (trace_file.parent / "patches").glob("*.diff"):
        patches[p.stem.replace("__", "/")] = p.read_text()[:16000]
    t["patches"] = patches
    # drop bulky fields the page doesn't need
    for r in t.get("repos", {}).values():
        r.pop("tb", None)
        for e in r.get("edits", []) or []:
            for k in ("find", "replace", "create"):
                if k in e and isinstance(e[k], str):
                    e[k] = e[k][:400]
    return t


def build(runs_dir: Path, out: Path) -> Path:
    runs = [_load(f) for f in sorted(runs_dir.glob("*/trace.json"))
            if f.parent.name not in ("maintenance", "e2e")]
    maint = [_load(f) for f in sorted((runs_dir / "maintenance").glob("*/trace.json"))]
    e2e = [_load(f) for f in sorted((runs_dir / "e2e").glob("*/trace.json"))]
    html = (TEMPLATE.replace("/*__RUNS__*/null", json.dumps(runs).replace("</", "<\\/"))
                    .replace("/*__MAINT__*/null", json.dumps(maint).replace("</", "<\\/"))
                    .replace("/*__E2E__*/null", json.dumps(e2e).replace("</", "<\\/")))
    out.write_text(html)
    (out.parent / "index.html").write_text(html)  # static hosts (Vercel) serve this at /
    return out


TEMPLATE = (Path(__file__).resolve().parent / "dashboard_template.html").read_text() \
    if (Path(__file__).resolve().parent / "dashboard_template.html").exists() else ""
