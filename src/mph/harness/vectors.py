"""Exports legacy-verified cases for the Java implementation: the estate's fixtures, and for each case its setup,
call and the output and end balances the legacy stored procedures produced. The Java tests replay them on MongoDB
(and, through JDBC, on PostgreSQL) and must match."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..config import world
from ..legacy.pg import Legacy
from ..paths import ROOT
from ..world import Call, build, rng_for
from .analyze import profile
from .testgen import Edit, boundary_cases, random_cases

PROCS = ("calc_fee", "convert_amount", "post_payment")


def export(out: str, seed: int = 1) -> Path:
    from ..lab.sim import sources

    W = world()
    E = build(W, "dev", seed)
    L = Legacy(f"mph_vectors_{seed}")
    src = sources()
    vectors = []
    try:
        L.load(E)
        for proc in PROCS:
            cases = boundary_cases(proc, profile(proc, src[proc]), E, rng_for(seed, proc, "boundary")) + \
                random_cases(proc, E, rng_for(seed, proc, "random"), 8)
            for c in cases:
                if c.crash_after is not None:
                    continue
                try:
                    for s in c.setup:
                        if isinstance(s, Edit):
                            with L.conn.cursor() as cur:
                                cur.execute("update accounts set holder_name = %s where account_id = %s",
                                            (s.value, s.account))
                        else:
                            L.call(s)
                    got = L.call(c.call)
                    snap = L.snapshot()
                finally:
                    L.conn.rollback()
                touched = {a for x in [c.call, *[s for s in c.setup if isinstance(s, Call)]] for a in x.args
                           if isinstance(a, str) and a in snap["accounts"]}
                vectors.append({
                    "id": c.id, "proc": c.call.proc, "args": list(c.call.args),
                    "setup": [{"edit": "holder_name", "account": s.account, "value": s.value} if isinstance(s, Edit)
                              else {"proc": s.proc, "args": list(s.args)} for s in c.setup],
                    "expected": got,
                    "balances": {a: snap["accounts"][a][0] for a in sorted(touched | {"FEES-EUR", "FEES-USD",
                                                                                      "FEES-GBP", "FEES-PLN"})},
                })
    finally:
        L.close()
    doc = {"estate": {"accounts": E.accounts, "fx_rates": E.fx_rates, "fee_tiers": E.fee_tiers,
                      "sanctions": E.sanctions}, "vectors": vectors}
    p = Path(out) if Path(out).is_absolute() else ROOT / out
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"{len(vectors)} legacy-verified vectors for {', '.join(PROCS)} -> {p}", file=sys.stderr)
    return p
