"""Three document models for the same ledger, measured on a month of simulated traffic and projected to a
production volume: what each costs per write, per statement read, and how far its largest document is from
MongoDB's 16 MB limit.

- embed (the one implemented): a payment document carries its ledger entries and status history; accounts hold
  balances. One payment insert plus the touched accounts per posting.
- reference (a table-for-table port): payments, ledger entries and status history in their own collections.
- over_embed: ledger entries pushed into the account document they belong to. Statements read one document, but
  busy accounts (the fee accounts take an entry on nearly every payment) grow without bound.
"""
from __future__ import annotations

import bson
import mongomock

from ..config import world
from ..world import build, stream
from .payments import Modern

LIMIT = 16 * 1024 * 1024


def _size(doc: dict) -> int:
    return len(bson.encode(doc))


def measure(seed: int = 1, split: str = "dev") -> dict:
    W = world()
    E = build(W, split, seed)
    M = Modern(mongomock.MongoClient(), f"model_{seed}")
    M.load(E)
    calls = stream(E, W, seed, "dual")
    for c in calls:
        M.call(c.proc, c.args)
    days = W["stream"]["days"]
    pays = list(M.db.payments.find())
    accounts = {a["_id"]: a for a in M.db.accounts.find()}
    posts = [p for p in pays if p["entries"]]
    statements = [c for c in calls if c.proc == "account_statement"]

    # writes per successful posting: documents touched inside the one transaction
    accounts_touched = sum(len({e["account_id"] for e in p["entries"]}) for p in posts) / max(1, len(posts))
    entries_per = sum(len(p["entries"]) for p in posts) / max(1, len(posts))
    history_per = sum(len(p["history"]) for p in posts) / max(1, len(posts))

    # statement reads: documents fetched for one 8-day statement
    def entries_of(acc, lo, hi):
        return [(p, e) for p in pays for e in p["entries"] if e["account_id"] == acc and lo <= e["posted_on"] <= hi]

    embed_reads = ref_reads = 0
    for c in statements:
        acc, lo, hi = c.args
        hits = entries_of(acc, "0000-00-00", hi)   # opening balance needs every earlier entry too
        embed_reads += len({p["_id"] for p, _ in hits})
        ref_reads += len(hits)
    n_st = max(1, len(statements))

    # over-embedding: each account document carries its own entries
    by_acc: dict[str, list[dict]] = {}
    for p in pays:
        for e in p["entries"]:
            by_acc.setdefault(e["account_id"], []).append({k: v for k, v in e.items() if k != "account_id"})
    grown = {a: _size({**accounts[a], "entries": es}) - _size(accounts[a]) for a, es in by_acc.items()}
    biggest = max(grown, key=grown.get)
    per_day_sim = grown[biggest] / days
    sim_rate = len([c for c in calls if c.proc == "post_payment"]) / days
    prod_rate = W["modelling"]["production_payments_per_day"]
    per_day_prod = per_day_sim * prod_rate / sim_rate

    embed_sizes = [_size(p) for p in pays]
    ref_payment = [_size({k: v for k, v in p.items() if k not in ("entries", "history")}) for p in pays]
    return {
        "seed": seed, "days": days, "payments": len(pays), "postings": len(posts),
        "payments_per_day_simulated": sim_rate, "payments_per_day_production": prod_rate,
        "models": {
            "embed": {
                "docs_per_posting": 1 + accounts_touched, "statement_docs_read": embed_reads / n_st,
                "largest_doc_bytes": max(embed_sizes), "mean_doc_bytes": sum(embed_sizes) / len(embed_sizes),
                "days_to_16mb": None, "indexes": ["payments: entries.account_id + entries.posted_on (multikey)"],
                "transaction": "payment insert + account balance updates",
            },
            "reference": {
                "docs_per_posting": 1 + entries_per + history_per + accounts_touched,
                "statement_docs_read": ref_reads / n_st,
                "largest_doc_bytes": max(ref_payment), "mean_doc_bytes": sum(ref_payment) / len(ref_payment),
                "days_to_16mb": None, "indexes": ["ledger_entries: account_id + posted_on", "status_history: payment"],
                "transaction": "payment, entries and history inserts + account balance updates",
            },
            "over_embed": {
                "docs_per_posting": 1 + accounts_touched, "statement_docs_read": 1.0,
                "largest_doc_bytes": _size(accounts[biggest]) + grown[biggest], "mean_doc_bytes": None,
                "largest_doc": biggest, "bytes_per_day_production": per_day_prod,
                "days_to_16mb": LIMIT / per_day_prod if per_day_prod else None,
                "indexes": [], "transaction": "payment insert + entry pushes into account documents",
            },
        },
    }
