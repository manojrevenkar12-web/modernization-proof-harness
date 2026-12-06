"""mph dev | heldout --confirm | model | report | check | serve | vectors"""
from __future__ import annotations

import argparse
import json
import sys

from .paths import REPORTS


def _write(name: str, data: dict) -> None:
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / name).write_text(json.dumps(data, indent=1, default=float) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mph", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("dev", help="every design on the development samples")
    h = sub.add_parser("heldout", help="run once on the held-out seeds and lock the result")
    h.add_argument("--confirm", action="store_true")
    sub.add_parser("model", help="compare document models on a month of traffic")
    sub.add_parser("report", help="regenerate README.md and the console data from reports/")
    sub.add_parser("check", help="check the claims and the held-out lock")
    v = sub.add_parser("vectors", help="export legacy-verified cases for the Java dual-run tests")
    v.add_argument("--out", default="java/src/test/resources/vectors.json")
    s = sub.add_parser("serve", help="run the HTTP service (uvicorn)")
    s.add_argument("--port", type=int, default=8080)
    args = ap.parse_args(argv)
    if args.cmd == "dev":
        from .lab.study import run_split
        _write("dev.json", run_split("dev"))
    elif args.cmd == "heldout":
        from .lab import lock
        from .lab.study import run_split
        if (REPORTS / "heldout.lock").exists():
            print("held-out already ran; see docs/HELDOUT_LOG.md", file=sys.stderr)
            return 1
        if not args.confirm:
            print("held-out runs once. Re-run with --confirm after configs/evals.yml is final.", file=sys.stderr)
            return 1
        _write("heldout.json", run_split("heldout"))
        lock.write()
    elif args.cmd == "model":
        from .modern.modelling import measure
        _write("data_model.json", measure())
    elif args.cmd == "report":
        from .lab.report import render
        render()
    elif args.cmd == "check":
        from .lab.report import check
        return check()
    elif args.cmd == "vectors":
        from .harness.vectors import export
        export(args.out)
    elif args.cmd == "serve":
        import uvicorn

        uvicorn.run("mph.service.app:app", host="0.0.0.0", port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
