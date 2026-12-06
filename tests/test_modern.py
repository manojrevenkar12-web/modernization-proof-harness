"""The converted code on its own (mongomock): unit of work, injected crashes, faults as switches."""
import mongomock

from mph.modern.payments import Modern


def _store(estate, faults=None):
    M = Modern(mongomock.MongoClient(), "t", faults)
    M.load(estate)
    return M


def _pay(estate, M, msg="T1", amount=150000):
    deb = next(a for a in estate.customers() if a["status"] == "ACTIVE" and a["balance_minor"] > 10 * amount
               and a["ccy"] == "EUR")
    cre = next(a for a in estate.customers() if a["status"] == "ACTIVE" and a["account_id"] != deb["account_id"]
               and a["account_id"] not in estate.sanctioned_accounts)
    return M.call("post_payment", (msg, deb["account_id"], cre["account_id"], amount, "EUR", estate.day(2), "SWIFT"))


def test_posting_and_retry(estate):
    M = _store(estate)
    assert _pay(estate, M) == "POSTED"
    before = M.snapshot()
    assert _pay(estate, M) == "DUPLICATE"
    assert M.snapshot() == before


def test_crash_mid_posting_leaves_nothing(estate):
    M = _store(estate)
    before = M.snapshot()
    M.crash_after = 2
    assert _pay(estate, M) == "ERROR:CRASH"
    assert M.snapshot() == before


def test_crash_without_a_transaction_leaves_half_a_posting(estate):
    M = _store(estate, {"post_payment": frozenset({"non_atomic_writes"})})
    before = M.snapshot()
    M.crash_after = 2
    assert _pay(estate, M) == "ERROR:CRASH"
    after = M.snapshot()
    assert after["payments"] and after != before


def test_half_even_fault_changes_only_half_units(estate):
    good, bad = _store(estate), _store(estate, {"calc_fee": frozenset({"half_even_rounding"})})
    t = next(t for t in estate.fee_tiers if t["fee_bps"] and t["max_amount"])
    a = t["min_amount"] + 1
    assert good.calc_fee(a, t["ccy"], t["channel"]) == bad.calc_fee(a, t["ccy"], t["channel"])
