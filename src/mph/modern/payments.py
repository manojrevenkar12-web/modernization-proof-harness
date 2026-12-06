"""The estate converted to MongoDB: the same procedures as application code over a document model.

Document model (chosen from access patterns, see harness/modeling.py):
- accounts:  one document per account; a never-active account has no `last_activity` field (not a null).
- payments:  one document per payment, `_id` is the ISO 20022 message id; its ledger entries and status history are
             embedded, because they are written with the payment, read with it, and bounded (at most six entries).
- fx_rates, fee_tiers, sanctions, counters: reference data and sequences.

Every procedure takes the converter's faults for it. A fault is a specific, realistic way a conversion goes wrong
(rounding half to even, a missing field read as not-null, writes outside a transaction, ...). With no faults the code
is the reference conversion; the tests and the dual run decide whether a given conversion is right, not this file.

Writes go through a unit of work: on a real MongoDB replica set it is a multi-document transaction; on mongomock
(local runs) it buffers writes and applies them at commit, which gives the same all-or-nothing result."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from bson.decimal128 import Decimal128

from ..world import Estate


class InjectedCrash(RuntimeError):
    """A process dying part-way through a procedure (failure injection in the characterisation tests)."""


def _round(x: Decimal, half_even: bool) -> int:
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_EVEN if half_even else ROUND_HALF_UP))


def _dec(v) -> Decimal:
    return v.to_decimal() if isinstance(v, Decimal128) else Decimal(str(v))


class _UnitOfWork:
    def __init__(self, store: Modern, atomic: bool):
        self.store, self.atomic, self.ops = store, atomic, []

    def do(self, coll: str, op: str, *args) -> None:
        if self.atomic:
            self.ops.append((coll, op, args))
        else:   # written at once: a crash part-way leaves what was already written
            self.store._tick()
            getattr(self.store.db[coll], op)(*args)

    def commit(self) -> None:
        if not self.atomic:
            return
        if self.store.crash_after is not None and len(self.ops) > self.store.crash_after:
            raise InjectedCrash()   # the transaction aborts: nothing is applied
        if self.store.session_capable:
            with self.store.client.start_session() as s:
                s.with_transaction(lambda sess: [getattr(self.store.db[c], o)(*a, session=sess)
                                                 for c, o, a in self.ops])
        else:
            for c, o, a in self.ops:
                getattr(self.store.db[c], o)(*a)


class Modern:
    def __init__(self, client, dbname: str, faults: dict[str, frozenset] | None = None):
        self.client, self.db = client, client[dbname]
        self.faults = faults or {}
        self.crash_after: int | None = None
        self._writes = 0
        self.session_capable = type(client).__module__.startswith("pymongo")

    # ---------------------------------------------------------------- setup and state
    def load(self, E: Estate) -> None:
        for c in ("accounts", "fx_rates", "fee_tiers", "sanctions", "payments", "counters"):
            self.db[c].drop()
        docs = []
        for a in E.accounts:
            d = {"_id": a["account_id"], **{k: v for k, v in a.items() if k != "account_id" and v is not None}}
            docs.append(d)
        self.db.accounts.insert_many(docs)
        self.db.fx_rates.insert_many([{**r, "rate": Decimal128(str(r["rate"]))} for r in E.fx_rates])
        self.db.fee_tiers.insert_many([dict(t) for t in E.fee_tiers])
        self.db.sanctions.insert_many([{"_id": n} for n in E.sanctions])
        self.db.counters.insert_many([{"_id": "entry", "v": 0}, {"_id": "history", "v": 0}])

    def dump(self) -> dict:
        return {c: list(self.db[c].find()) for c in ("accounts", "payments", "counters")}

    def restore(self, dumped: dict) -> None:
        for c, docs in dumped.items():
            self.db[c].delete_many({})
            if docs:
                self.db[c].insert_many([dict(d) for d in docs])

    def snapshot(self) -> dict:
        acc = {a["_id"]: (a["balance_minor"], a.get("last_activity"), a["status"]) for a in self.db.accounts.find()}
        pays, entries, hist = {}, [], {}
        for p in self.db.payments.find():
            pays[p["_id"]] = (p["status"], p["fee"], p["amount"], p.get("reason"))
            entries += [(p["_id"], e["account_id"], e["amount"], e["type"], e["posted_on"]) for e in p["entries"]]
            hist[p["_id"]] = [h["to"] for h in sorted(p["history"], key=lambda h: h["seq"])]
        return {"accounts": acc, "payments": pays, "entries": sorted(entries), "history": hist}

    def _tick(self) -> None:
        self._writes += 1
        if self.crash_after is not None and self._writes > self.crash_after:
            raise InjectedCrash()

    def _f(self, proc: str, fault: str) -> bool:
        return fault in self.faults.get(proc, ())

    def _seq(self, name: str, n: int = 1) -> int:
        doc = self.db.counters.find_one_and_update({"_id": name}, {"$inc": {"v": n}}, return_document=True)
        return doc["v"] - n + 1

    @contextmanager
    def _uow(self, proc: str):
        self._writes = 0
        u = _UnitOfWork(self, atomic=not self._f(proc, "non_atomic_writes"))
        yield u
        u.commit()

    # ---------------------------------------------------------------- dispatch
    def call(self, proc: str, args: tuple):
        try:
            return getattr(self, proc)(*args)
        except InjectedCrash:
            return "ERROR:CRASH"
        except _NoRate:
            return "ERROR:NO_RATE"
        except Exception as e:  # noqa: BLE001 - a converted procedure that throws is a behaviour difference
            return f"ERROR:{type(e).__name__}"

    # ---------------------------------------------------------------- reference data
    def calc_fee(self, amount: int, ccy: str, channel: str) -> int:
        P = "calc_fee"
        upper = "$gte" if self._f(P, "tier_boundary") else "$gt"
        tiers = list(self.db.fee_tiers.find({"ccy": ccy, "channel": channel, "min_amount": {"$lte": amount},
                                             "$or": [{"max_amount": None}, {"max_amount": {upper: amount}}]})
                     .sort("min_amount", -1).limit(1))
        if not tiers:
            return 0
        t = tiers[0]
        fee = _round(Decimal(amount) * t["fee_bps"] / Decimal(10000), self._f(P, "half_even_rounding"))
        return max(t["fee_min"], min(t["fee_max"], fee))

    def convert_amount(self, amount: int, ccy_from: str, ccy_to: str, on: str) -> int:
        P = "convert_amount"
        if ccy_from == ccy_to:
            return amount
        op = "$lt" if self._f(P, "rate_date_exclusive") else "$lte"
        rates = list(self.db.fx_rates.find({"ccy_from": ccy_from, "ccy_to": ccy_to, "valid_from": {op: on}})
                     .sort("valid_from", -1).limit(1))
        if not rates:
            raise _NoRate()
        return _round(Decimal(amount) * _dec(rates[0]["rate"]), self._f(P, "half_even_rounding"))

    # ---------------------------------------------------------------- posting
    def _screen(self, holder: str) -> bool:
        P = "post_payment"
        if self._f(P, "case_sensitive_match"):
            name = " ".join(holder.strip().split())
        elif self._f(P, "whitespace_not_collapsed"):
            name = holder.strip().upper()
        else:
            name = " ".join(holder.strip().split()).upper()
        return self.db.sanctions.find_one({"_id": name}) is not None

    def post_payment(self, msg_id, debtor, creditor, amount, ccy, value_date, channel) -> str:
        P = "post_payment"
        if not self._f(P, "no_idempotency") and self.db.payments.find_one({"_id": msg_id}, {"_id": 1}):
            return "DUPLICATE"
        d = self.db.accounts.find_one({"_id": debtor})
        c = self.db.accounts.find_one({"_id": creditor})
        if d is None or c is None or d["status"] != "ACTIVE" or c["status"] != "ACTIVE":
            return "REJECTED_ACCOUNT"
        if amount <= 0 or d["ccy"] != ccy:
            return "REJECTED_INVALID"
        fee = self.calc_fee(amount, ccy, channel)
        base = {"_id": msg_id, "debtor": debtor, "creditor": creditor, "amount": amount, "ccy": ccy,
                "value_date": value_date, "channel": channel, "fee": fee}
        if self._screen(c["holder_name"]):
            with self._uow(P) as u:
                u.do("payments", "insert_one", {**base, "status": "HELD", "reason": "SANCTIONS", "entries": [],
                                                "history": [{"from": None, "to": "HELD", "seq": self._seq("history")}]})
            return "HELD"
        need = amount if self._f(P, "fee_not_in_funds_check") else amount + fee
        if d["balance_minor"] < need:
            with self._uow(P) as u:
                u.do("payments", "insert_one", {**base, "status": "REJECTED", "reason": "INSUFFICIENT_FUNDS",
                                                "entries": [], "history": [{"from": None, "to": "REJECTED",
                                                                            "seq": self._seq("history")}]})
            return "REJECTED"
        credit = self.convert_amount(amount, ccy, c["ccy"], value_date)
        seq = self._seq("entry", 4 if fee > 0 else 2)
        entries = [{"seq": seq, "account_id": debtor, "ccy": d["ccy"], "amount": -amount, "type": "PRINCIPAL",
                    "posted_on": value_date},
                   {"seq": seq + 1, "account_id": creditor, "ccy": c["ccy"], "amount": credit, "type": "PRINCIPAL",
                    "posted_on": value_date}]
        if fee > 0:
            entries += [{"seq": seq + 2, "account_id": debtor, "ccy": d["ccy"], "amount": -fee, "type": "FEE",
                         "posted_on": value_date},
                        {"seq": seq + 3, "account_id": f"FEES-{ccy}", "ccy": ccy, "amount": fee, "type": "FEE",
                         "posted_on": value_date}]
        with self._uow(P) as u:
            u.do("payments", "insert_one", {**base, "status": "POSTED", "entries": entries,
                                            "history": [{"from": None, "to": "POSTED", "seq": self._seq("history")}]})
            u.do("accounts", "update_one", {"_id": debtor},
                 {"$inc": {"balance_minor": -amount - fee}, "$set": {"last_activity": value_date}})
            u.do("accounts", "update_one", {"_id": creditor},
                 {"$inc": {"balance_minor": credit}, "$set": {"last_activity": value_date}})
            if fee > 0:
                u.do("accounts", "update_one", {"_id": f"FEES-{ccy}"}, {"$inc": {"balance_minor": fee}})
        return "POSTED"

    def reverse_payment(self, msg_id, on, reason) -> str:
        P = "reverse_payment"
        p = self.db.payments.find_one({"_id": msg_id})
        if p is None or p["status"] != "POSTED":
            return "NOT_REVERSIBLE"
        age = (date.fromisoformat(on) - date.fromisoformat(p["value_date"])).days
        if age >= 30 if self._f(P, "window_off_by_one") else age > 30:
            return "TOO_LATE"
        orig = [e for e in sorted(p["entries"], key=lambda e: e["seq"]) if e["type"] != "REVERSAL"]
        if self._f(P, "fee_not_reversed"):
            orig = [e for e in orig if e["type"] == "PRINCIPAL"]
        seq = self._seq("entry", len(orig))
        rev = [{**e, "seq": seq + i, "amount": -e["amount"], "type": "REVERSAL", "posted_on": on}
               for i, e in enumerate(orig)]
        totals: dict[str, int] = defaultdict(int)
        for e in orig:
            totals[e["account_id"]] += e["amount"]
        with self._uow(P) as u:
            u.do("payments", "update_one", {"_id": msg_id},
                 {"$set": {"status": "REVERSED", "reason": reason},
                  "$push": {"entries": {"$each": rev},
                            "history": {"from": "POSTED", "to": "REVERSED", "seq": self._seq("history")}}})
            for acc, t in totals.items():
                u.do("accounts", "update_one", {"_id": acc}, {"$inc": {"balance_minor": -t}})
        return "REVERSED"

    def update_status(self, msg_id, to) -> str:
        P = "update_status"
        p = self.db.payments.find_one({"_id": msg_id})
        if p is None:
            return "UNKNOWN"
        ok = (p["status"] == "POSTED" and to == "SETTLED") or (p["status"] == "HELD" and to in ("RELEASED", "REJECTED"))
        if self._f(P, "no_state_machine"):
            ok = p["status"] != to
        if not ok:
            return "INVALID_TRANSITION"
        with self._uow(P) as u:
            u.do("payments", "update_one", {"_id": msg_id},
                 {"$set": {"status": to}, "$push": {"history": {"from": p["status"], "to": to,
                                                                "seq": self._seq("history")}}})
        return to

    def settle_batch(self, on) -> list[tuple]:
        P = "settle_batch"
        op = "$lt" if self._f(P, "value_date_exclusive") else "$lte"
        due = list(self.db.payments.find({"status": "POSTED", "value_date": {op: on}}, {"ccy": 1, "amount": 1}))
        due.sort(key=lambda p: p["_id"])
        with self._uow(P) as u:
            for p in due:
                u.do("payments", "update_one", {"_id": p["_id"], "status": "POSTED"},
                     {"$set": {"status": "SETTLED"}, "$push": {"history": {"from": "POSTED", "to": "SETTLED",
                                                                           "seq": self._seq("history")}}})
        if not due:
            return []
        if self._f(P, "total_across_currencies"):
            return [(min(p["ccy"] for p in due), len(due), sum(p["amount"] for p in due))]
        agg = self.db.payments.aggregate([
            {"$match": {"_id": {"$in": [p["_id"] for p in due]}}},
            {"$group": {"_id": "$ccy", "n": {"$sum": 1}, "total": {"$sum": "$amount"}}},
            {"$sort": {"_id": 1}}])
        return [(g["_id"], g["n"], g["total"]) for g in agg]

    # ---------------------------------------------------------------- reporting
    def _entries(self, match: dict) -> list[dict]:
        rows = self.db.payments.aggregate([{"$match": {"entries": {"$elemMatch": match}}}, {"$unwind": "$entries"},
                                           {"$project": {"msg": "$_id", "e": "$entries"}}])
        out = []
        for r in rows:
            e = r["e"]
            if all(_matches(e.get(k), v) for k, v in match.items()):
                out.append({**e, "msg": r["msg"]})
        return out

    def account_statement(self, account, d_from, d_to) -> list[tuple]:
        P = "account_statement"
        opening = sum(e["amount"] for e in self._entries({"account_id": account, "posted_on": {"$lt": d_from}}))
        hi = "$lt" if self._f(P, "end_date_exclusive") else "$lte"
        rows = self._entries({"account_id": account, "posted_on": {"$gte": d_from, hi: d_to}})
        key = (lambda e: (e["posted_on"], e["msg"])) if self._f(P, "unstable_tie_order") \
            else (lambda e: (e["posted_on"], e["seq"]))
        bal, out = opening, []
        for e in sorted(rows, key=key):
            bal += e["amount"]
            out.append((e["posted_on"], e["type"], e["amount"], bal))
        return out

    def daily_position(self, on) -> list[tuple]:
        P = "daily_position"
        rows = [e for e in self._entries({"posted_on": on}) if not e["account_id"].startswith("FEES-")]
        if self._f(P, "principal_only"):
            rows = [e for e in rows if e["type"] == "PRINCIPAL"]
        net: dict[str, int] = defaultdict(int)
        for e in rows:
            net[e["ccy"]] += e["amount"]
        return sorted(net.items())

    def dormant_accounts(self, as_of, days) -> list[str]:
        P = "dormant_accounts"
        cutoff = (date.fromisoformat(as_of) - timedelta(days=days)).isoformat()
        op = "$lt" if self._f(P, "window_off_by_one") else "$lte"
        if self._f(P, "missing_field_as_null"):
            q = {"last_activity": {op: cutoff}}
        else:
            q = {"$or": [{"last_activity": {op: cutoff}},
                         {"last_activity": {"$exists": False}, "opened_on": {op: cutoff}}]}
        q = {"$and": [q, {"status": "ACTIVE"}, {"_id": {"$not": {"$regex": "^FEES-"}}}]}
        return sorted(a["_id"] for a in self.db.accounts.find(q, {"_id": 1}))

    # ---------------------------------------------------------------- held-out estate
    def interest_accrual(self, account, d_from, d_to, rate_bps) -> int:
        P = "interest_accrual"
        rows = self._entries({"account_id": account, "posted_on": {"$lt": d_to}})
        basis = 360 if self._f(P, "act_360") else 365
        total, dd = Decimal(0), date.fromisoformat(d_from)
        while dd < date.fromisoformat(d_to):
            bal = sum(e["amount"] for e in rows if e["posted_on"] <= dd.isoformat())
            day = Decimal(bal) * rate_bps / Decimal(10000) / basis
            total += Decimal(_round(day, False)) if self._f(P, "daily_rounding") else day
            dd += timedelta(days=1)
        return _round(total, False)

    def top_counterparties(self, account, d_from, d_to, n) -> list[tuple]:
        P = "top_counterparties"
        statuses = ["POSTED", "SETTLED"] + (["REVERSED"] if self._f(P, "reversed_included") else [])
        agg = list(self.db.payments.aggregate([
            {"$match": {"debtor": account, "status": {"$in": statuses}, "value_date": {"$gte": d_from, "$lte": d_to}}},
            {"$group": {"_id": "$creditor", "total": {"$sum": "$amount"}}}]))
        if self._f(P, "unstable_tie_order"):
            agg.sort(key=lambda g: -g["total"])
        else:
            agg.sort(key=lambda g: (-g["total"], g["_id"]))
        return [(g["_id"], g["total"]) for g in agg[:n]]


class _NoRate(Exception):
    pass


def _matches(v, cond) -> bool:
    if isinstance(cond, dict):
        for op, x in cond.items():
            if v is None or not {"$lt": v < x, "$lte": v <= x, "$gt": v > x, "$gte": v >= x}[op]:
                return False
        return True
    return v == cond
