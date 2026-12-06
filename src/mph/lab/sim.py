"""One sample: measure what every test suite and every month of traffic exposes (by running them), then play each
design's conversion through its gates on those measurements.

The expensive part, `measure`, runs once per sample: characterisation cases and two months of traffic through
PostgreSQL and MongoDB, one converter fault at a time. Designs then differ only in which faults their converter
makes (sampled from configs/agent.yml), which gates they have, and what those gates were measured to catch."""
from __future__ import annotations

import os
import sys

from ..config import agent, lab, world
from ..harness.analyze import profile, split_functions
from ..harness.compare import Runner, touched
from ..harness.testgen import boundary_cases, random_cases
from ..legacy.pg import Legacy
from ..paths import LEGACY_SQL
from ..world import build, rng_for, stream


def sources() -> dict[str, str]:
    return split_functions("".join(p.read_text(encoding="utf-8") for p in sorted(LEGACY_SQL.glob("*.sql"))))


def measure(split: str, seed: int) -> dict:
    W, A = world(), agent()
    E = build(W, split, seed)
    L = Legacy(f"mph_{split}_{seed}_{os.getpid()}")
    try:
        L.load(E)
        R = Runner(E, L)
        fs = E.procedures
        src = sources()
        suites: dict[str, dict] = {"random": {}, "uat": {}, "boundary": {}, "crash": {}}
        profiles, bad, cases_n = {}, [], {}
        for proc in fs:
            P = profile(proc, src[proc])
            profiles[proc] = {"lines": P.lines, "writes": P.writes, "features": sorted(P.features)}
            rc = random_cases(proc, E, rng_for(seed, proc, "random"), A["tests"]["random_cases"])
            uc = random_cases(proc, E, rng_for(seed, proc, "uat"), A["tests"]["uat_cases"], label="uat")
            bc = boundary_cases(proc, P, E, rng_for(seed, proc, "boundary"))
            for name, cs in (("random", rc), ("uat", uc), ("boundary", [c for c in bc if c.strategy != "crash"]),
                             ("crash", [c for c in bc if c.strategy == "crash"])):
                exp, b = R.exposure(cs, fs)
                bad += b
                suites[name][proc] = sorted({f"{p}.{k}" for v in exp.values() for p, k in v})
                cases_n[f"{name}.{proc}"] = len(cs)
        dual = R.stream_exposure(stream(E, W, seed, "dual"), fs, count=False)
        after = R.stream_exposure(stream(E, W, seed, "after"), fs)
        print(f"[{split}] seed {seed} measured: {sum(cases_n.values())} cases, reference mismatches {len(bad)}, "
              f"dual-run reference divergences {dual['reference_divergences']}", file=sys.stderr)
        return {"seed": seed, "procedures": fs, "profiles": profiles, "suites": suites, "cases": cases_n,
                "reference_mismatches": len(bad) + dual["reference_divergences"] + after["reference_divergences"],
                "dual": dual["faults"], "after": after["faults"], "after_calls": after["by_proc_calls"]}
    finally:
        L.close()


def play(m: dict, design: dict, A: dict, name: str) -> dict:
    """One design through the gates, on one sample's measurements."""
    seed = m["seed"]
    # same luck across designs: every design with the same converter makes the same faults, and reviews and fixes
    # draw from shared streams, so paired differences come from the gates
    inject = rng_for(seed, design["converter"], "inject")
    r = rng_for(seed, "gates")
    conv = A["converter"][design["converter"]]
    H, C, FL = A["hours"], A["cost"], A["fix_loop"]
    exposed: dict[str, set] = {}
    for suite in design["tests"]:
        for proc, fl in m["suites"][suite].items():
            exposed.setdefault(proc, set()).update(fl)
    if design["crash_tests"]:
        for proc, fl in m["suites"]["crash"].items():
            exposed.setdefault(proc, set()).update(fl)
    detected_by_tests = set().union(*exposed.values()) if exposed else set()
    dual = {f for f, v in m["dual"].items() if v["calls"] or v["state"]}

    faults: set[str] = set()
    for proc, kinds in m["procedures"].items():
        for k in kinds:
            p = conv["by_fault"].get(k, conv["default"])
            if inject.random() < p:
                faults.add(f"{proc}.{k}")
    injected = len(faults)
    log = {"review": 0, "tests_agent": 0, "tests_human": 0, "dual_run": 0, "regressions": 0, "escalated": 0}
    hours = 0.0
    tokens = 0.0
    lines = sum(v["lines"] for v in m["profiles"].values())
    if design["converter"] == "human":
        conv_h = sum(H["manual_base"] + H["manual_per_line"] * v["lines"] for v in m["profiles"].values())
        hours += conv_h
    else:
        hours += H["ai_setup_per_proc"] * len(m["procedures"])
        tokens += C["tokens_per_line"] * lines
    # review by reading
    if design["review"] != "none":
        catch = A["review"]["human_catch" if design["review"] == "human" else "quick_catch"]
        if design["review"] == "human":
            hours += H["review_share"] * hours
        for f in sorted(faults):
            if r.random() < catch:
                faults.discard(f)
                log["review"] += 1
                hours += H["fix_per_fault"]
    # characterisation tests, with the agent's fix loop or people fixing
    if design["tests"]:
        found = {f for f in faults if f in detected_by_tests}
        if design["fix_loop"]:
            for _ in range(FL["max_iterations"]):
                found = {f for f in faults if f in detected_by_tests}
                if not found:
                    break
                for f in sorted(found):
                    tokens += C["tokens_per_fix"]
                    if r.random() < FL["fix_rate"]:
                        faults.discard(f)
                        log["tests_agent"] += 1
                        if r.random() < FL["regression"]:
                            proc = f.split(".")[0]
                            new = [f"{proc}.{k}" for k in m["procedures"][proc] if f"{proc}.{k}" not in faults]
                            if new:
                                faults.add(str(r.choice(new)))
                                log["regressions"] += 1
            found = {f for f in faults if f in detected_by_tests}
            log["escalated"] += len(found)
        for f in sorted(found):
            faults.discard(f)
            log["tests_human"] += 1
            hours += H["fix_per_fault"]
        if design["fix_loop"]:   # the harness is built once and serves the whole estate
            hours += H["harness_setup"] * len(m["procedures"]) / H["harness_setup_estate_procs"]
    # dual run on a month of production-like traffic
    if design["dual_run"]:
        for f in sorted(faults):
            if f in dual:
                faults.discard(f)
                log["dual_run"] += 1
                hours += H["fix_per_fault"] + H["triage_per_divergence"]
    # the month after cutover
    escaped = sorted(faults)
    incident = [f for f in escaped if m["after"].get(f, {}).get("calls") or m["after"].get(f, {}).get("state")]
    wrong_calls = sum(m["after"].get(f, {}).get("calls", 0) for f in escaped)
    pre_hours = hours
    hours += H["incident_per_fault"] * len(incident)
    llm_eur = tokens / 1e6 * C["eur_per_million_tokens"]
    procs = m["procedures"]
    clean = sum(1 for p in procs if not any(f.startswith(p + ".") for f in escaped))
    return {
        "faults_injected": injected, "faults_escaped": len(escaped), "incident_faults": len(incident),
        "latent_faults": len(escaped) - len(incident), "wrong_results_after": wrong_calls,
        "procs_clean": clean, "procs": len(procs), "clean_share": clean / len(procs),
        "caught_review": log["review"], "caught_tests_agent": log["tests_agent"],
        "caught_tests_human": log["tests_human"], "caught_dual_run": log["dual_run"],
        "regressions": log["regressions"], "escalated": log["escalated"],
        "hours_to_cutover": pre_hours, "hours_incidents": hours - pre_hours, "hours_total": hours,
        "llm_eur": llm_eur, "cost_eur": hours * C["eur_per_hour"] + llm_eur,
        "escaped": escaped,
    }


def detection_power(m: dict) -> dict:
    """Share of the estate's possible faults each gate would catch, if every fault were made."""
    every = [f"{p}.{k}" for p, ks in m["procedures"].items() for k in ks]
    def share(found: set) -> float:
        return sum(f in found for f in every) / len(every)
    s = m["suites"]
    u = lambda name: set().union(*[set(v) for v in s[name].values()]) if s[name] else set()  # noqa: E731
    dual = {f for f, v in m["dual"].items() if v["calls"] or v["state"]}
    return {"uat": share(u("uat")), "random": share(u("random")), "boundary": share(u("boundary") | u("crash")),
            "boundary_and_random": share(u("boundary") | u("crash") | u("random")), "dual_run": share(dual),
            "all_gates": share(u("boundary") | u("crash") | u("random") | dual),
            "faults_possible": len(every),
            "never_caught": sorted(f for f in every if f not in (u("boundary") | u("crash") | u("random") | dual))}


def _designs() -> dict:
    L = lab()
    out = dict(L["designs"])
    for k, v in L["ablations"].items():
        d = dict(L["designs"][L["primary"]])
        d.update(v)
        out[k] = d
    return out


def run_seed(split: str, seed: int) -> dict:
    A = agent()
    m = measure(split, seed)
    res = {name: play(m, d, A, name) for name, d in _designs().items()}
    return {"seed": seed, "measure": {k: m[k] for k in ("cases", "reference_mismatches", "profiles")},
            "power": detection_power(m), "suites": m["suites"], "dual": m["dual"], "after": m["after"],
            "designs": res}


_ = touched   # re-exported for tests
