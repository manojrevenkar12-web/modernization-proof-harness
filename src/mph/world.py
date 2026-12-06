"""The legacy estate's data (accounts, rates, fee tiers, the sanctions list) and the traffic it sees.

The same fixtures are loaded into PostgreSQL for the legacy procedures and into MongoDB for the converted code, so
any difference in what they return or leave behind is a difference in behaviour."""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

FIRST = ["Maria", "Jan", "Aoife", "Luca", "Sofia", "Piotr", "Emma", "Liam", "Chloe", "Noah", "Anna", "Oisin",
         "Elena", "Tomas", "Sarah", "Hugo", "Lena", "Conor", "Marta", "Felix"]
LAST = ["Rossi", "Nowak", "Murphy", "Schmidt", "Garcia", "Kelly", "Dubois", "Kowalski", "Brennan", "Fischer",
        "Lopez", "Byrne", "Moreau", "Wojcik", "Walsh", "Weber", "Costa", "Ryan", "Novak", "Keane"]


def rng_for(*keys) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("|".join(map(str, keys)).encode()))


@dataclass(frozen=True)
class Call:
    """One call into the estate: a procedure and its arguments. Dates are ISO strings."""
    proc: str
    args: tuple
    day: int = 0

    def key(self) -> str:
        return f"{self.proc}{self.args}"


@dataclass
class Estate:
    start: date
    accounts: list[dict]
    fx_rates: list[dict]
    fee_tiers: list[dict]
    sanctions: list[str]
    procedures: dict[str, list[str]]          # procedure -> fault kinds it can suffer
    sanctioned_accounts: list[str] = field(default_factory=list)

    def day(self, i: int) -> str:
        return (self.start + timedelta(days=int(i))).isoformat()

    def customers(self) -> list[dict]:
        return [a for a in self.accounts if not a["account_id"].startswith("FEES-")]


def norm(name: str) -> str:
    return " ".join(name.strip().split()).upper()


def build(W: dict, split: str, seed: int) -> Estate:
    r = rng_for(seed, "estate")
    start = date.fromisoformat(W["start_date"])
    accounts = []
    for i in range(W["customer_accounts"]):
        ccy = str(r.choice(W["currencies"]))
        opened = start - timedelta(days=int(r.integers(120, 2000)))
        never = r.random() < W["dormant_share"]
        last = None if never else (start - timedelta(days=int(r.integers(1, 200)))).isoformat()
        accounts.append({"account_id": f"ACC{i + 1:03d}", "holder_name": f"{r.choice(FIRST)} {r.choice(LAST)}",
                         "ccy": ccy, "balance_minor": int(r.integers(*W["opening_balance"])), "status": "ACTIVE",
                         "opened_on": opened.isoformat(), "last_activity": last})
    for ccy in W["currencies"]:
        accounts.append({"account_id": f"FEES-{ccy}", "holder_name": f"FEE INCOME {ccy}", "ccy": ccy,
                         "balance_minor": 0, "status": "ACTIVE",
                         "opened_on": (start - timedelta(days=3000)).isoformat(),
                         "last_activity": None})
    styles = W["holder_name_styles"][split]
    picks = r.choice(W["customer_accounts"], size=W["sanctioned_holders"], replace=False)
    sanctions, sanctioned = [], []
    for k, i in enumerate(sorted(int(x) for x in picks)):
        a = accounts[i]
        first, last = a["holder_name"].split()
        sanctions.append(norm(a["holder_name"]))
        style = styles[k % len(styles)]
        a["holder_name"] = f"{first.lower()} {last}" if style == "case" else f"{first}  {last}"
        sanctioned.append(a["account_id"])
    sanctions += [norm(f"{f} {s}") for f, s in (("Viktor", "Orlov"), ("Imran", "Qadir"))]
    rates = []
    for pair, base in W["fx"]["base_rates"].items():
        a, b = pair.split("_")
        rate = base
        for d in range(-14, W["stream"]["days"] * 2 + 1, W["fx"]["change_every_days"]):
            rate = rate * (1 + r.normal(0, W["fx"]["drift"]))
            vf = (start + timedelta(days=d)).isoformat()
            rates.append({"ccy_from": a, "ccy_to": b, "valid_from": vf, "rate": round(rate, 8)})
            rates.append({"ccy_from": b, "ccy_to": a, "valid_from": vf, "rate": round(1 / rate, 8)})
    tiers = [{"ccy": ccy, "channel": ch, "min_amount": t[0], "max_amount": t[1], "fee_bps": t[2], "fee_min": t[3],
              "fee_max": t[4]} for ccy in W["currencies"] for ch, ts in W["fee_tiers"].items() for t in ts]
    procs = W["estate"][split]["procedures"]
    return Estate(start, accounts, rates, tiers, sanctions, procs, sanctioned)


def stream(E: Estate, W: dict, seed: int, purpose: str) -> list[Call]:
    """A month of production-like traffic. `purpose` keys the luck: the dual run and the month after cutover see
    different traffic from the same estate."""
    S = W["stream"]
    r = rng_for(seed, "stream", purpose)
    cust = [a for a in E.customers() if a["status"] == "ACTIVE"]
    sent: list[tuple[int, str, str]] = []   # (day, msg_id, debtor)
    calls: list[Call] = []
    n = 0
    for d in range(S["days"]):
        day = E.day(d)
        for _ in range(int(r.poisson(S["payments_per_day"]))):
            if sent and r.random() < S["retry_share"]:
                _, mid, deb = sent[int(r.integers(0, len(sent)))]
                prev = next(c for c in calls if c.proc == "post_payment" and c.args[0] == mid)
                calls.append(Call("post_payment", prev.args, d))
                continue
            deb = cust[int(r.integers(0, len(cust)))]
            pool = E.sanctioned_accounts if r.random() < 0.03 else [a["account_id"] for a in cust]
            cred = str(r.choice([x for x in pool if x != deb["account_id"]]))
            amt = int(np.clip(r.lognormal(*S["amount_lognormal"]), 100, 3_000_000))
            if r.random() < 0.2:   # round amounts are common and land on tier bounds
                amt = int(r.choice([100000, 500000, 1000000, 1500000]))
            n += 1
            mid = f"MSG{seed}{purpose[0].upper()}{n:06d}"
            channel = str(r.choice(list(W["fee_tiers"])))
            calls.append(Call("post_payment", (mid, deb["account_id"], cred, amt, deb["ccy"], day, channel), d))
            sent.append((d, mid, deb["account_id"]))
        for (_, mid, _) in [x for x in sent if x[0] == d - 1]:
            if r.random() < 0.08:
                calls.append(Call("update_status", (mid, str(r.choice(["RELEASED", "REJECTED", "SETTLED"]))), d))
        for _ in range(int(r.poisson(S["payments_per_day"] * S["reversal_share"]))):
            if sent:
                sd, mid, _ = sent[int(r.integers(0, len(sent)))]
                calls.append(Call("reverse_payment", (mid, day, "CUSTOMER_REQUEST"), d))
        if d >= 1:
            calls.append(Call("settle_batch", (E.day(d - 1),), d))
        calls.append(Call("daily_position", (day,), d))
        for _ in range(S["statements_per_day"]):
            acc = cust[int(r.integers(0, len(cust)))]["account_id"]
            calls.append(Call("account_statement", (acc, E.day(max(0, d - 7)), day), d))
        if d % S["dormant_check_every_days"] == 0:
            calls.append(Call("dormant_accounts", (day, 90), d))
        if "interest_accrual" in E.procedures and d % 7 in range(S["interest_runs_per_week"]):
            acc = cust[int(r.integers(0, len(cust)))]["account_id"]
            calls.append(Call("interest_accrual", (acc, E.day(max(0, d - 7)), day, 150), d))
        if "top_counterparties" in E.procedures:
            for _ in range(S["top_counterparty_runs_per_day"]):
                acc = cust[int(r.integers(0, len(cust)))]["account_id"]
                calls.append(Call("top_counterparties", (acc, E.day(max(0, d - 14)), day, 3), d))
    return calls
