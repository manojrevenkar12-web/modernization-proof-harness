"""Characterisation cases: inputs to run through the legacy procedure and the converted code alike.

Two generators. `random_cases` draws ordinary inputs from the estate, the way hand-written acceptance tests usually
do. `boundary_cases` reads the procedure's profile (analyze.py) and aims at the places conversions go wrong: tier
edges, exact half-unit amounts, effective dates, nulls, name variants, retries, windows, ties, every status pair and
crashes part-way through a procedure that writes more than once.

A case may set up state first: prior calls (post a payment, settle a day) and fixture edits (how a holder's name is
typed). Both sides get the same setup."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import gcd

import numpy as np

from ..world import Call, Estate
from .analyze import Profile


@dataclass(frozen=True)
class Edit:
    """A fixture edit applied to both sides before a case: kind in {holder_name, balance}."""
    kind: str
    account: str
    value: object


@dataclass(frozen=True)
class Case:
    id: str
    proc: str
    call: Call
    setup: tuple = field(default_factory=tuple)
    crash_after: int | None = None
    strategy: str = "random"


class _Gen:
    def __init__(self, E: Estate, rng: np.random.Generator, prefix: str):
        self.E, self.r, self.prefix, self.n = E, rng, prefix, 0
        self.cust = [a for a in E.customers()]
        self.clean = [a for a in self.cust if a["account_id"] not in E.sanctioned_accounts]

    def mid(self) -> str:
        self.n += 1
        return f"{self.prefix}{self.n:05d}"

    def day(self, i: int) -> str:
        return self.E.day(i)

    def acc(self, ccy: str | None = None, rich: bool = False) -> dict:
        pool = [a for a in self.clean if (ccy is None or a["ccy"] == ccy)] or self.clean
        if rich:
            pool = [a for a in pool if a["balance_minor"] > 200000] or pool
        return pool[int(self.r.integers(0, len(pool)))]

    def amount(self) -> int:
        return int(np.clip(self.r.lognormal(10.5, 1.2), 100, 2_000_000))

    def pay(self, debtor: dict, creditor: dict, amount: int, day: int, channel: str = "SEPA",
            msg: str | None = None) -> Call:
        return Call("post_payment", (msg or self.mid(), debtor["account_id"], creditor["account_id"], amount,
                                     debtor["ccy"], self.day(day), channel), day)

    def history(self, k: int, last_day: int = 20) -> list[Call]:
        """k ordinary payments spread over the days before `last_day`."""
        out = []
        for _ in range(k):
            d, c = self.acc(rich=True), self.acc()
            if d["account_id"] == c["account_id"]:
                continue
            out.append(self.pay(d, c, min(self.amount(), 100000), int(self.r.integers(0, last_day)),
                                str(self.r.choice(["SEPA", "SWIFT", "INSTANT"]))))
        return out


# ---------------------------------------------------------------------------------------------------- random
def random_cases(proc: str, E: Estate, rng: np.random.Generator, n: int, label: str = "random") -> list[Case]:
    g = _Gen(E, rng, f"{label[0].upper()}{proc[:3].upper()}")
    out = []
    for i in range(n):
        cid = f"{proc}:{label}:{i}"
        d = int(rng.integers(0, 40))
        if proc == "calc_fee":
            out.append(Case(cid, proc, Call(proc, (g.amount(), str(rng.choice(E_ccy(E))),
                                                   str(rng.choice(["SEPA", "SWIFT", "INSTANT"]))))))
        elif proc == "convert_amount":
            a, b = rng.choice(E_ccy(E), 2, replace=False)
            out.append(Case(cid, proc, Call(proc, (g.amount(), str(a), str(b), g.day(d)))))
        elif proc == "post_payment":
            deb, cre = g.acc(rich=True), g.acc()
            out.append(Case(cid, proc, g.pay(deb, cre, g.amount(), d, str(rng.choice(["SEPA", "SWIFT", "INSTANT"]))),
                            tuple(g.history(3))))
        elif proc == "reverse_payment":
            h = g.history(4)
            p = h[int(rng.integers(0, len(h)))] if h else g.pay(g.acc(True), g.acc(), 5000, 1)
            out.append(Case(cid, proc, Call(proc, (p.args[0], g.day(p.day + int(rng.integers(0, 20))), "REQ")),
                            tuple(h)))
        elif proc == "update_status":
            h = g.history(3)
            out.append(Case(cid, proc, Call(proc, (h[0].args[0] if h else "NONE",
                                                   str(rng.choice(["SETTLED", "RELEASED", "REJECTED"])))), tuple(h)))
        elif proc == "settle_batch":
            out.append(Case(cid, proc, Call(proc, (g.day(int(rng.integers(5, 25))),)), tuple(g.history(5))))
        elif proc == "account_statement":
            h = g.history(6)
            acc = h[0].args[1] if h else g.acc()["account_id"]
            lo, hi = g.day(int(rng.integers(0, 10))), g.day(int(rng.integers(10, 25)))
            out.append(Case(cid, proc, Call(proc, (acc, lo, hi)),
                            tuple(h)))
        elif proc == "daily_position":
            h = g.history(6)
            out.append(Case(cid, proc, Call(proc, (g.day(h[0].day if h else 1),)), tuple(h)))
        elif proc == "dormant_accounts":
            out.append(Case(cid, proc, Call(proc, (g.day(int(rng.integers(0, 30))), int(rng.choice([30, 90, 180])))),
                            tuple(g.history(2))))
        elif proc == "interest_accrual":
            h = g.history(5)
            acc = h[0].args[2] if h else g.acc()["account_id"]
            out.append(Case(cid, proc, Call(proc, (acc, g.day(0), g.day(int(rng.integers(5, 25))), 150)), tuple(h)))
        elif proc == "top_counterparties":
            h = g.history(6)
            acc = h[0].args[1] if h else g.acc()["account_id"]
            out.append(Case(cid, proc, Call(proc, (acc, g.day(0), g.day(30), 3)), tuple(h)))
    return out


def E_ccy(E: Estate) -> list[str]:
    return sorted({a["ccy"] for a in E.accounts})


# ---------------------------------------------------------------------------------------------------- boundaries
def boundary_cases(proc: str, P: Profile, E: Estate, rng: np.random.Generator) -> list[Case]:
    g = _Gen(E, rng, f"B{proc[:3].upper()}")
    f = P.features
    out: list[Case] = []

    def add(strategy: str, call: Call, setup=(), crash=None):
        out.append(Case(f"{proc}:{strategy}:{len(out)}", proc, call, tuple(setup), crash, strategy))

    tiers = E.fee_tiers
    if proc == "calc_fee":
        for t in tiers:
            if "range_table" in f:
                for a in {t["min_amount"], t["min_amount"] + 1} | (
                        {t["max_amount"] - 1, t["max_amount"], t["max_amount"] + 1} if t["max_amount"] else set()):
                    if a > 0:
                        add("tier_edge", Call(proc, (a, t["ccy"], t["channel"])))
            if "rounding" in f and t["fee_bps"]:
                for a in _half_units(t["fee_bps"], 10000, t["min_amount"], t["max_amount"] or 3_000_000, 3):
                    add("half_unit", Call(proc, (a, t["ccy"], t["channel"])))
    elif proc == "convert_amount":
        pairs = sorted({(r["ccy_from"], r["ccy_to"]) for r in E.fx_rates})
        for a, b in pairs:
            rates = sorted((r for r in E.fx_rates if (r["ccy_from"], r["ccy_to"]) == (a, b)),
                           key=lambda r: r["valid_from"])
            if "effective_dating" in f:
                for r in rates[1:3]:
                    vf = date.fromisoformat(r["valid_from"])
                    for dd in (vf - timedelta(days=1), vf):
                        add("effective_date", Call(proc, (100003, a, b, dd.isoformat())))
            if "rounding" in f:
                r = rates[2]
                for amt in _half_units_rate(r["rate"], 2):
                    add("half_unit", Call(proc, (amt, a, b, r["valid_from"])))
    elif proc == "post_payment":
        deb = g.acc(rich=True)
        if "idempotency" in f:
            p = g.pay(deb, g.acc(), 5000, 3)
            add("retry", p, [p])
        if "normalisation" in f:
            for sid in E.sanctioned_accounts:
                acc = next(a for a in E.accounts if a["account_id"] == sid)
                first, last = acc["holder_name"].split()[0], acc["holder_name"].split()[-1]
                variants = (acc["holder_name"], f"{first.lower()} {last.lower()}", f"{first.upper()}  {last.upper()}",
                            f" {first.title()} {last.title()} ")
                for variant in variants:
                    add("name_variant", g.pay(deb, acc, 5000, 3), [Edit("holder_name", sid, variant)])
        if "balance_check" in f:
            for ch in ("SEPA", "SWIFT", "INSTANT"):
                lo = min(t["fee_min"] for t in tiers if t["channel"] == ch and t["ccy"] == deb["ccy"])
                for gap in (0, 1, max(1, lo // 2), lo, lo + 1):
                    amt = deb["balance_minor"] - gap
                    if amt > 0:
                        add("funds_edge", g.pay(deb, g.acc(), amt, 3, ch))
        if "cross_currency" in f:
            for c in E_ccy(E):
                other = g.acc(ccy=c)
                if other["ccy"] != deb["ccy"]:
                    add("cross_currency", g.pay(deb, other, 123457, 4, "SWIFT"))
        if "multi_write" in f:
            for k in range(1, 4):   # the posting path writes four times; the process dies after k of them
                add("crash", g.pay(deb, g.acc(), 7000, 3, "SWIFT"), crash=k)
    elif proc == "reverse_payment":
        deb, cre = g.acc(rich=True), g.acc()
        if "threshold" in f or "date_window" in f:
            for t in P.thresholds or (30,):
                for k in (t - 1, t, t + 1):
                    p = g.pay(deb, cre, 5000, 1, "SWIFT")
                    add("window_edge", Call(proc, (p.args[0], g.day(1 + k), "REQ")), [p])
        p = g.pay(deb, cre, 250000, 2, "SWIFT")
        add("with_fee", Call(proc, (p.args[0], g.day(3), "REQ")), [p])
        add("twice", Call(proc, (p.args[0], g.day(4), "REQ")), [p, Call(proc, (p.args[0], g.day(3), "REQ"))])
        if "multi_write" in f:
            for k in range(1, 4):
                p = g.pay(deb, cre, 6000, 2, "SWIFT")
                add("crash", Call(proc, (p.args[0], g.day(3), "REQ")), [p], crash=k)
    elif proc == "update_status":
        deb, cre = g.acc(rich=True), g.acc()
        sanctioned = next(a for a in E.accounts if a["account_id"] == E.sanctioned_accounts[0])
        targets = [x for x in P.literals if x in ("SETTLED", "RELEASED", "REJECTED", "POSTED", "HELD")]
        for state in ("POSTED", "HELD", "SETTLED", "REVERSED"):
            for to in targets:
                if state == "HELD":
                    p = g.pay(deb, sanctioned, 4000, 2)
                    setup = [p]
                else:
                    p = g.pay(deb, cre, 4000, 2)
                    setup = [p] + ([Call("settle_batch", (g.day(2),))] if state == "SETTLED" else []) + \
                        ([Call("reverse_payment", (p.args[0], g.day(3), "REQ"))] if state == "REVERSED" else [])
                add("status_pair", Call(proc, (p.args[0], to)), setup)
    elif proc == "settle_batch":
        ccys = E_ccy(E)
        setup = []
        for i, c in enumerate(ccys):
            d = g.acc(ccy=c, rich=True)
            setup += [g.pay(d, g.acc(ccy=c), 3000 + i, day) for day in (9, 10, 11)]
        for on in (9, 10, 11):
            add("value_date_edge", Call(proc, (g.day(on),)), setup)
    elif proc == "account_statement":
        deb, cre = g.acc(rich=True), g.acc()
        p1, p2, p3 = g.pay(deb, cre, 4000, 5, "SWIFT"), g.pay(deb, cre, 7000, 5, "SEPA"), g.pay(cre, deb, 900, 6)
        rev = Call("reverse_payment", (p1.args[0], g.day(6), "REQ"))
        setup = [p1, p2, p3, rev, g.pay(deb, cre, 1100, 6, "SWIFT")]
        for a, b in ((5, 6), (5, 5), (6, 6), (4, 5), (6, 7)):
            add("date_edge_ties", Call(proc, (deb["account_id"], g.day(a), g.day(b))), setup)
            add("date_edge_ties", Call(proc, (cre["account_id"], g.day(a), g.day(b))), setup)
    elif proc == "daily_position":
        deb, cre = g.acc(rich=True), g.acc()
        p1 = g.pay(deb, cre, 250000, 5, "SWIFT")
        setup = [p1, g.pay(cre, deb, 900, 5), Call("reverse_payment", (p1.args[0], g.day(5), "REQ"))]
        add("entry_types", Call(proc, (g.day(5),)), setup)
        add("entry_types", Call(proc, (g.day(6),)), setup)
    elif proc == "dormant_accounts":
        for a in g.cust[:12]:
            base = date.fromisoformat(a["last_activity"] or a["opened_on"])
            for days in (90,):
                for k in (-1, 0, 1):
                    add("window_edge", Call(proc, ((base + timedelta(days=days + k)).isoformat(), days)))
    else:   # a procedure the harness has no specific strategy for: generic strategies by feature
        out += _generic(proc, P, g)
    return out


def _generic(proc: str, P: Profile, g: _Gen) -> list[Case]:
    out = []
    deb = g.acc(rich=True)
    others = [g.acc() for _ in range(4)]
    setup = [g.pay(deb, others[0], 5000, 2), g.pay(deb, others[1], 5000, 3), g.pay(deb, others[2], 2500, 4),
             g.pay(deb, others[2], 2500, 5), g.pay(others[3], deb, 777, 3)]
    if "status_literals" in P.features:
        setup.append(Call("reverse_payment", (setup[0].args[0], g.day(6), "REQ")))
    setup.append(Call("settle_batch", (g.day(4),)))
    for a, b in ((0, 10), (2, 5), (3, 3), (4, 9)):
        if proc == "interest_accrual":
            call = Call(proc, (deb["account_id"], g.day(a), g.day(b), 150))
        elif proc == "top_counterparties":
            call = Call(proc, (deb["account_id"], g.day(a), g.day(b), 2))
        else:
            continue
        out.append(Case(f"{proc}:generic:{len(out)}", proc, call, tuple(setup), None, "generic"))
    return out


def _half_units(bps: int, denom: int, lo: int, hi: int, k: int) -> list[int]:
    """Amounts a in [lo, hi) with a * bps / denom exactly x.5."""
    out, a = [], max(lo, 1)
    step = 1
    while a < hi and len(out) < k:
        if (a * bps * 2) % (denom * 2) == denom:
            out.append(a)
            a += denom // gcd(bps, denom) * 3
        else:
            a += step
    return out


def _half_units_rate(rate: float, k: int) -> list[int]:
    """Amounts whose conversion at an 8-decimal rate lands exactly on .5 (solving a linear congruence)."""
    R, M, target = round(rate * 10 ** 8), 10 ** 8, 5 * 10 ** 7
    d = gcd(R, M)
    if target % d:
        return []
    m = M // d
    x0 = (target // d) * pow(R // d, -1, m) % m
    return [x0 + i * m for i in range(k) if x0 + i * m > 0 and x0 + i * m < 10 ** 9]
