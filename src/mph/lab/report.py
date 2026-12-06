"""Builds README.md and web/public/data/report.json from reports/. Never edit those two files by hand."""
from __future__ import annotations

import json
import re
import sys

import yaml

from ..paths import CONFIG, REPORTS, ROOT
from . import lock
from .contract import evaluate

WEB_DATA = ROOT / "web" / "public" / "data"

NAMES = {
    "manual_rewrite": "Today: engineers rewrite by hand",
    "ai_alone": "AI conversion, glanced at and shipped",
    "harness": "**The harness**",
    "harness_random_tests_only": "Random cases only",
    "harness_boundary_only": "Analysis-aimed cases only",
    "harness_no_crash_tests": "No failure injection",
    "harness_no_fix_loop": "No agent fix loop (people fix)",
    "harness_no_dual_run": "No dual run",
}
WHAT = {
    "manual_rewrite": "An engineer rewrites each stored procedure, a second engineer reviews it, and hand-written "
                      "acceptance tests run before cutover",
    "ai_alone": "A model converts each procedure from its SQL; the output gets a quick read and ships",
    "harness": "A model converts; the harness reads the SQL, generates characterisation cases aimed at what it "
               "found, injects failures part-way through multi-write procedures, runs everything against the live "
               "legacy procedures, loops failures back to the agent (people take what it cannot fix), then replays "
               "a month of traffic through both before cutover",
}
FAULTS = {
    "tier_boundary": "fee tier bound on the wrong side",
    "half_even_rounding": "rounds half to even (PostgreSQL rounds half away from zero)",
    "rate_date_exclusive": "rate effective date treated as exclusive",
    "no_idempotency": "a re-sent message id posts twice",
    "case_sensitive_match": "sanctions name match is case-sensitive",
    "whitespace_not_collapsed": "sanctions match does not collapse spaces",
    "fee_not_in_funds_check": "funds check ignores the fee",
    "non_atomic_writes": "several writes without a transaction",
    "window_off_by_one": "date window one day short",
    "fee_not_reversed": "reversal leaves the fee",
    "no_state_machine": "any status change allowed",
    "total_across_currencies": "batch totals summed across currencies",
    "value_date_exclusive": "value date treated as exclusive",
    "unstable_tie_order": "rows with equal keys come back in any order",
    "end_date_exclusive": "statement end date exclusive",
    "principal_only": "position leaves out fees",
    "missing_field_as_null": "a missing field is not treated as SQL NULL",
    "daily_rounding": "interest rounded every day, not once",
    "act_360": "ACT/360 day count instead of ACT/365",
    "reversed_included": "reversed payments counted",
}


def _load(name: str) -> dict | None:
    p = REPORTS / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def pct(v, d: int = 0, sign: bool = False) -> str:
    if v is None:
        return "–"
    s = f"{100 * abs(v):.{d}f}%"
    return ("+" if v >= 0 else "−") + s if sign else ("−" + s if v < 0 else s)


def num(v, d: int = 0, sign: bool = False) -> str:
    if v is None:
        return "–"
    s = f"{abs(v):,.{d}f}"
    return ("+" if v >= 0 else "−") + s if sign else ("−" + s if v < 0 else s)


def eur(v, d: int = 0, sign: bool = False) -> str:
    if v is None:
        return "–"
    s = f"€{abs(v):,.{d}f}"
    return ("+" if v >= 0 else "−") + s if sign else ("−" + s if v < 0 else s)


def ci(x: dict, f=num, d: int = 1) -> str:
    return f"{f(x['mean'], d, True)} [{f(x['lo'], d, True)}, {f(x['hi'], d, True)}]"


def _table(head, rows, right=None) -> str:
    right = right if right is not None else set(range(1, len(head)))
    rule = "|" + "|".join("---:" if i in right else "---" for i in range(len(head))) + "|"
    return "\n".join(["| " + " | ".join(head) + " |", rule] + ["| " + " | ".join(r) + " |" for r in rows])


def m(r, d, k):
    return r["designs"][d][k]["mean"]


def designs_table(r: dict, names=("manual_rewrite", "ai_alone", "harness")) -> str:
    rows = []
    for d in names:
        rows.append([NAMES[d], num(m(r, d, "faults_injected"), 1), num(m(r, d, "faults_escaped"), 1),
                     num(m(r, d, "incident_faults"), 1), num(m(r, d, "latent_faults"), 1),
                     num(m(r, d, "wrong_results_after"), 0), pct(m(r, d, "clean_share")),
                     num(m(r, d, "hours_to_cutover"), 1), num(m(r, d, "hours_incidents"), 0),
                     eur(m(r, d, "cost_eur")), eur(m(r, d, "llm_eur"), 2)])
    return _table(["Design", "Faults made", "Faults reaching production", "…causing incidents", "…latent",
                   "Wrong results in the month after", "Procedures clean", "Hours to cutover", "Incident hours",
                   "Cost (modelled)", "of which model tokens"], rows)


def paired_table(r: dict) -> str:
    p = r["paired"]
    rows = []
    for other in ("manual_rewrite", "ai_alone"):
        rows.append([f"vs {NAMES[other].lower()}", ci(p[f"faults_escaped_vs_{other}"]),
                     ci(p[f"incident_faults_vs_{other}"]), ci(p[f"wrong_results_after_vs_{other}"], num, 0),
                     ci(p[f"hours_to_cutover_vs_{other}"]), ci(p[f"cost_eur_vs_{other}"], eur, 0)])
    return _table(["Harness minus …", "Faults reaching production", "Incidents", "Wrong results after",
                   "Hours to cutover", "Cost"], rows)


def ablation_table(r: dict) -> str:
    p = r["paired"]
    rows = []
    for k in [k for k in r["designs"] if k.startswith("harness_")]:
        def g(x, k=k):
            return p[f"{k}.{x}"]["mean"]
        rows.append([NAMES[k], num(g("faults_escaped"), 1, True), num(g("incident_faults"), 1, True),
                     num(g("wrong_results_after"), 0, True), num(g("hours_to_cutover"), 1, True),
                     num(g("escalated"), 1, True), eur(g("cost_eur"), 0, True)])
    return _table(["Switch turned off", "Faults reaching production", "Incidents", "Wrong results after",
                   "Hours to cutover", "Escalated to people", "Cost"], rows)


def power_table(r: dict) -> str:
    P = r["power"]
    rows = [[lab, pct(P[k]["mean"])] for k, lab in (
        ("uat", "Today's hand-written acceptance tests (random inputs)"),
        ("random", "Random cases"),
        ("boundary", "Cases aimed at what the SQL analysis found, with failure injection"),
        ("boundary_and_random", "Aimed and random cases"),
        ("dual_run", "A month of dual-run traffic alone"),
        ("all_gates", "Everything"))]
    return _table(["Gate", "Share of possible faults exposed"], rows)


def gates_table(r: dict) -> str:
    n = len(r["seeds"])
    rows = []
    for f, g in sorted(r["gates"].items()):
        proc, kind = f.split(".", 1)
        def c(k, g=g):
            return "✓" if g[k] == n else ("·" if g[k] == 0 else f"{g[k]}/{n}")
        rows.append([f"`{proc}`", FAULTS.get(kind, kind), c("uat"), c("random"), c("boundary"), c("crash"),
                     c("dual"), num(g["after_calls"], 0)])
    return _table(["Procedure", "Fault", "UAT", "Random", "Aimed", "Crash", "Dual run",
                   "Wrong results in a month if shipped"], rows, right={7})


def model_table(dm: dict | None) -> str:
    if not dm:
        return "_Run `mph model` first._"
    rows = []
    labels = {"embed": "**Embed entries and history in the payment** (implemented)",
              "reference": "One collection per table (a straight port)",
              "over_embed": "Entries inside the account document"}
    for k, lab in labels.items():
        x = dm["models"][k]
        days = x["days_to_16mb"]
        rows.append([lab, num(x["docs_per_posting"], 1), num(x["statement_docs_read"], 1),
                     num(x["largest_doc_bytes"] / 1024, 1) + " KB",
                     "never" if days is None else f"{num(days, 0)} days", ", ".join(x["indexes"]) or "none"])
    return _table(["Model", "Documents written per posting", "Documents read per statement",
                   "Largest document (simulated month)", "Largest document reaches 16 MB at production volume",
                   "Indexes needed"], rows, right={1, 2, 3, 4})


def claims_md(claims: list[dict]) -> str:
    def f(v):
        return "–" if v is None else (f"{v:.4g}" if isinstance(v, float) else str(v))
    return _table(["", "Claim", "Value", "Against"],
                  [["✅" if c["passed"] else "❌", c["claim"], f(c["value"]), f(c["against"])] for c in claims],
                  right={2, 3})


def dev_vs_heldout(dev: dict, held: dict) -> str:
    rows = []
    for k, lab, f in (("faults_injected", "Faults made", lambda v: num(v, 1)),
                      ("faults_escaped", "Faults reaching production", lambda v: num(v, 1)),
                      ("incident_faults", "Incidents", lambda v: num(v, 1)),
                      ("wrong_results_after", "Wrong results in the month after", lambda v: num(v, 0)),
                      ("clean_share", "Procedures clean", pct),
                      ("hours_to_cutover", "Hours to cutover", lambda v: num(v, 1)),
                      ("cost_eur", "Cost (modelled)", eur)):
        rows.append([lab, f(m(dev, "harness", k)), f(m(held, "harness", k)), f(m(held, "ai_alone", k)),
                     f(m(held, "manual_rewrite", k))])
    return _table(["", "Harness, development", "Harness, held-out", "AI alone, held-out", "Manual, held-out"], rows)


def build() -> dict:
    dev = _load("dev")
    if dev is None:
        raise SystemExit("run `mph dev` first")
    held = _load("heldout")
    dm = _load("data_model")
    r = held or dev
    claims = evaluate(r, yaml.safe_load((CONFIG / "evals.yml").read_text(encoding="utf-8")))
    w = yaml.safe_load((CONFIG / "world.yml").read_text(encoding="utf-8"))
    split = "heldout" if held else "dev"
    procs = w["estate"][split]["procedures"]
    lines = sum(v["lines"] for v in r["profiles"].values())
    p = r["paired"]
    v = {
        "primary_split": "five held-out estates with procedures and faults never seen while building, run once"
        if held else "the five development estates",
        "seeds": ", ".join(map(str, r["seeds"])), "procs": str(len(procs)), "lines": num(lines),
        "faults_possible": num(r["power"]["faults_possible"]["mean"]),
        "accounts": str(w["customer_accounts"]), "stream_days": str(w["stream"]["days"]),
        "stream_rate": str(w["stream"]["payments_per_day"]),
        "cases": num(sum(r["cases"].values())),
        "designs_table": designs_table(r), "paired_table": paired_table(r), "ablation_table": ablation_table(r),
        "power_table": power_table(r), "gates_table": gates_table(r), "model_table": model_table(dm),
        "claims": claims_md(claims), "claims_held": f"{sum(c['passed'] for c in claims)} of {len(claims)}",
        "dev_vs_heldout": dev_vs_heldout(dev, held) if held else "_Held-out not run yet._",
        "reference_mismatches": num(r["reference_mismatches"]),
        "esc_h": num(m(r, "harness", "faults_escaped"), 1), "esc_ai": num(m(r, "ai_alone", "faults_escaped"), 1),
        "esc_man": num(m(r, "manual_rewrite", "faults_escaped"), 1),
        "inc_h": num(m(r, "harness", "incident_faults"), 1), "inc_ai": num(m(r, "ai_alone", "incident_faults"), 1),
        "inc_man": num(m(r, "manual_rewrite", "incident_faults"), 1),
        "hrs_ai": num(m(r, "ai_alone", "hours_to_cutover"), 1),
        "hrs_h": num(m(r, "harness", "hours_to_cutover"), 1),
        "hrs_man": num(m(r, "manual_rewrite", "hours_to_cutover"), 1),
        "cost_h": eur(m(r, "harness", "cost_eur")), "cost_ai": eur(m(r, "ai_alone", "cost_eur")),
        "cost_man": eur(m(r, "manual_rewrite", "cost_eur")),
        "pow_b": pct(r["power"]["boundary"]["mean"]), "pow_r": pct(r["power"]["random"]["mean"]),
        "pow_u": pct(r["power"]["uat"]["mean"]), "pow_d": pct(r["power"]["dual_run"]["mean"]),
        "crash_esc": num(p["harness_no_crash_tests.faults_escaped"]["mean"], 1, True),
        "fix_hours": num(p["harness_no_fix_loop.hours_to_cutover"]["mean"], 1, True),
        "never": ", ".join(f"`{k}`" for k in sorted(r["never_caught"])) or "none",
        "dm_embed_docs": num(dm["models"]["embed"]["docs_per_posting"], 1) if dm else "–",
        "dm_ref_docs": num(dm["models"]["reference"]["docs_per_posting"], 1) if dm else "–",
        "dm_days": num(dm["models"]["over_embed"]["days_to_16mb"], 0) if dm else "–",
        "dm_prod": num(dm["payments_per_day_production"]) if dm else "–",
    }
    text = (ROOT / "docs" / "README.template.md").read_text(encoding="utf-8")
    missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)) - set(v))
    if missing:
        raise SystemExit(f"README template uses unknown variables: {missing}")
    readme = re.sub(r"\{\{(\w+)\}\}", lambda mm: v[mm.group(1)], text)
    slim = {k: {kk: vv for kk, vv in x.items() if kk not in ("per_seed", "profiles")} if x else None
            for k, x in (("dev", dev), ("heldout", held))}
    web = {"primary": split, **slim, "claims": claims, "data_model": dm,
           "names": {k: n.strip("*") for k, n in NAMES.items()}, "what": WHAT, "faults": FAULTS,
           "profiles": r["profiles"]}
    return {"readme": readme, "web": web, "primary": split}


def render() -> None:
    w = build()
    (ROOT / "README.md").write_text(w["readme"], encoding="utf-8")
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    (WEB_DATA / "report.json").write_text(json.dumps(w["web"], indent=1, default=float) + "\n", encoding="utf-8")
    print(f"README.md and web/public/data/report.json from {w['primary']} results", file=sys.stderr)


def check() -> int:
    held = _load("heldout")
    claims = evaluate(held or _load("dev"), yaml.safe_load((CONFIG / "evals.yml").read_text(encoding="utf-8")))
    for c in claims:
        print(f"{'PASS' if c['passed'] else 'FAIL'}  {c['id']}: {c['value']} vs {c['against']}")
    print(f"{sum(c['passed'] for c in claims)} of {len(claims)} claims hold on {'held-out' if held else 'dev'}")
    problems = lock.check()
    for q in problems:
        print(f"LOCK  {q}")
    return 1 if problems else 0
