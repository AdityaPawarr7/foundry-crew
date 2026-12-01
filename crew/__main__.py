"""python -m crew run --spec specs/v1  |  python -m crew dashboard"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    f = ROOT / ".env"
    if f.is_file():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    load_env()
    ap = argparse.ArgumentParser(prog="crew")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the crew with a spec version")
    r.add_argument("--spec", default="specs/v1")
    r.add_argument("--candidates", default="candidates.txt")
    r.add_argument("--top", type=int, default=5)
    r.add_argument("--workers", type=int, default=3)
    r.add_argument("--label", default="")
    r.add_argument("--pin", default="", help="comma-separated repos to use instead of the Scout's picks")
    sub.add_parser("dashboard", help="rebuild dashboard.html from runs/")
    a = ap.parse_args()
    if a.cmd == "run":
        from .orchestrator import run
        d = run(ROOT / a.spec, ROOT / a.candidates, ROOT / "runs", Path(os.environ.get("CREW_WORKDIR", str(Path.home() / ".crew-work"))),
                top_n=a.top, workers=a.workers, label=a.label,
                pin=[x.strip() for x in a.pin.split(",") if x.strip()] or None)
        print(f"\ntrace: {d / 'trace.json'}")
    from .dashboard import build
    print("dashboard:", build(ROOT / "runs", ROOT / "dashboard.html"))


if __name__ == "__main__":
    main()
