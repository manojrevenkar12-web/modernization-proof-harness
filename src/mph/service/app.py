"""HTTP API over the harness: analyse a procedure, list the cases the harness would aim at it, call the converted
code, and serve the generated report to the console.

The converted code runs on MongoDB at MPH_MONGO_URI (a replica set, for transactions) or, without it, on an
in-memory mongomock store loaded with a development estate."""
from __future__ import annotations

import json
import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..config import world
from ..harness.analyze import profile, split_functions
from ..harness.testgen import Edit, boundary_cases
from ..lab.sim import sources
from ..modern.payments import Modern
from ..world import build, rng_for

app = FastAPI(title="modernization-proof-harness", version="0.1.0")
READS = {"calc_fee", "convert_amount", "account_statement", "daily_position", "dormant_accounts",
         "interest_accrual", "top_counterparties"}


class SqlIn(BaseModel):
    sql: str = Field(min_length=1, max_length=200_000)


class CallIn(BaseModel):
    proc: str
    args: list


@lru_cache(maxsize=1)
def _estate():
    return build(world(), "dev", 1)


@lru_cache(maxsize=1)
def _modern() -> Modern:
    uri = os.environ.get("MPH_MONGO_URI")
    if uri:
        import pymongo

        M = Modern(pymongo.MongoClient(uri), os.environ.get("MPH_MONGO_DB", "mph_service"))
    else:
        import mongomock

        M = Modern(mongomock.MongoClient(), "mph_service")
    M.load(_estate())
    return M


@app.get("/health")
def health() -> dict:
    return {"ok": True, "store": "mongodb" if os.environ.get("MPH_MONGO_URI") else "mongomock"}


@app.post("/analyze")
def analyze(body: SqlIn) -> dict:
    fns = split_functions(body.sql)
    if not fns:
        raise HTTPException(422, "no CREATE FUNCTION found")
    out = []
    for name, sql in fns.items():
        p = profile(name, sql)
        out.append({"name": name, "lines": p.lines, "writes": p.writes, "features": sorted(p.features),
                    "thresholds": list(p.thresholds), "literals": list(p.literals)})
    return {"functions": out}


@app.get("/procedures")
def procedures() -> dict:
    src = sources()
    return {"procedures": [{"name": n, **{k: v for k, v in vars(profile(n, s)).items() if k != "name"},
                            "features": sorted(profile(n, s).features)} for n, s in src.items()]}


@app.get("/procedures/{name}/cases")
def cases(name: str, limit: int = 50) -> dict:
    src = sources()
    if name not in src:
        raise HTTPException(404, f"unknown procedure {name}")
    cs = boundary_cases(name, profile(name, src[name]), _estate(), rng_for(1, name, "boundary"))
    by: dict[str, int] = {}
    for c in cs:
        by[c.strategy] = by.get(c.strategy, 0) + 1
    return {"procedure": name, "total": len(cs), "by_strategy": by,
            "sample": [{"id": c.id, "strategy": c.strategy, "args": list(c.call.args), "crash_after": c.crash_after,
                        "setup": len(c.setup), "edits": sum(isinstance(s, Edit) for s in c.setup)}
                       for c in cs[:limit]]}


@app.post("/call")
def call(body: CallIn) -> dict:
    """Read-only procedures only: the service shares one store."""
    if body.proc not in READS:
        raise HTTPException(403, f"{body.proc} writes; only read procedures can be called here")
    out = _modern().call(body.proc, tuple(body.args))
    return {"proc": body.proc, "result": json.loads(json.dumps(out, default=str))}
