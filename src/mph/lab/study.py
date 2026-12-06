"""Every design on every sample of a split, then paired comparisons (design minus design, sample by sample) with
t-intervals over the samples."""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy import stats

from ..config import lab
from .sim import run_seed

PAIRED = ("faults_escaped", "incident_faults", "wrong_results_after", "hours_to_cutover", "hours_total", "cost_eur",
          "clean_share", "escalated", "caught_dual_run")


def _ci(x) -> dict:
    a = np.asarray([v for v in x if v is not None], dtype=float)
    if len(a) == 0:
        return {"mean": None, "lo": None, "hi": None, "n": 0}
    m = float(a.mean())
    if len(a) < 2:
        return {"mean": m, "lo": m, "hi": m, "n": 1}
    h = float(stats.t.ppf(0.975, len(a) - 1) * a.std(ddof=1) / np.sqrt(len(a)))
    return {"mean": m, "lo": m - h, "hi": m + h, "n": len(a)}


def _sub(a, b):
    return None if a is None or b is None else a - b


def aggregate(split: str, L: dict, runs: list[dict]) -> dict:
    names = list(runs[0]["designs"])
    metrics = [k for k, v in runs[0]["designs"][names[0]].items() if isinstance(v, (int, float))]
    D = {n: {m: _ci([r["designs"][n][m] for r in runs]) for m in metrics} for n in names}
    prim, p = L["primary"], {}
    for other in ("manual_rewrite", "ai_alone"):
        for m in PAIRED:
            p[f"{m}_vs_{other}"] = _ci([_sub(r["designs"][prim][m], r["designs"][other][m]) for r in runs])
    for k in L["ablations"]:
        for m in PAIRED:
            p[f"{k}.{m}"] = _ci([_sub(r["designs"][k][m], r["designs"][prim][m]) for r in runs])
    power = {k: _ci([r["power"][k] for r in runs]) for k in runs[0]["power"] if k not in ("never_caught",)}
    never: dict[str, int] = {}
    for r in runs:
        for f in r["power"]["never_caught"]:
            never[f] = never.get(f, 0) + 1
    escaped: dict[str, dict[str, int]] = {}
    for r in runs:
        for n in names:
            for f in r["designs"][n]["escaped"]:
                escaped.setdefault(n, {})[f] = escaped.setdefault(n, {}).get(f, 0) + 1
    gates: dict[str, dict] = {}
    for r in runs:
        for f in r["dual"]:
            g = gates.setdefault(f, {"random": 0, "uat": 0, "boundary": 0, "crash": 0, "dual": 0, "after_calls": []})
            for s in ("random", "uat", "boundary", "crash"):
                g[s] += any(f in v for v in r["suites"][s].values())
            g["dual"] += bool(r["dual"][f]["calls"] or r["dual"][f]["state"])
            g["after_calls"].append(r["after"][f]["calls"])
    for g in gates.values():
        g["after_calls"] = float(np.mean(g["after_calls"]))
    return {"split": split, "seeds": [r["seed"] for r in runs], "designs": D, "paired": p, "power": power,
            "never_caught": never, "escaped": escaped, "gates": gates,
            "reference_mismatches": sum(r["measure"]["reference_mismatches"] for r in runs),
            "cases": {k: int(np.mean([r["measure"]["cases"][k] for r in runs])) for k in runs[0]["measure"]["cases"]},
            "profiles": runs[0]["measure"]["profiles"],
            "per_seed": {str(r["seed"]): {n: {k: v for k, v in d.items() if k != "escaped"}
                                          for n, d in r["designs"].items()} for r in runs}}


def run_split(split: str) -> dict:
    L = lab()
    seeds = L["seeds"][split]
    workers = max(1, min(len(seeds), int(os.environ.get("MPH_WORKERS", os.cpu_count() or 1))))
    if workers == 1:
        runs = [run_seed(split, s) for s in seeds]
    else:
        with ProcessPoolExecutor(workers) as ex:
            runs = list(ex.map(run_seed, [split] * len(seeds), seeds))
    return aggregate(split, L, runs)
