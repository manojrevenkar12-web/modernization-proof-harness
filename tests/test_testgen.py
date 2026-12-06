from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from mph.harness.analyze import profile
from mph.harness.testgen import Edit, _half_units, boundary_cases, random_cases
from mph.lab.sim import sources
from mph.world import rng_for


def _cases(proc, E):
    return boundary_cases(proc, profile(proc, sources()[proc]), E, rng_for(1, proc, "boundary"))


def test_both_sides_of_every_tier_bound(estate):
    amounts = {(c.call.args[0], c.call.args[1], c.call.args[2]) for c in _cases("calc_fee", estate)}
    for t in estate.fee_tiers:
        if t["max_amount"]:
            for a in (t["max_amount"] - 1, t["max_amount"]):
                assert (a, t["ccy"], t["channel"]) in amounts


def test_half_unit_amounts_really_land_on_half_a_unit():
    xs = [Decimal(a) * 5 / 10000 for a in _half_units(5, 10000, 100000, 1000000, 3)]
    assert len(xs) == 3 and all(x - int(x) == Decimal("0.5") for x in xs)
    # half away from zero and half to even disagree whenever the integer part is even
    assert any(x.quantize(Decimal(1), ROUND_HALF_UP) != x.quantize(Decimal(1), ROUND_HALF_EVEN) for x in xs)


def test_posting_cases_cover_retry_names_funds_and_crash(estate):
    cs = _cases("post_payment", estate)
    kinds = {c.strategy for c in cs}
    assert {"retry", "name_variant", "funds_edge", "crash"} <= kinds
    assert sorted(c.crash_after for c in cs if c.strategy == "crash") == [1, 2, 3]
    assert any(isinstance(s, Edit) and "  " in s.value for c in cs for s in c.setup)


def test_random_and_uat_cases_get_distinct_ids(estate):
    r = random_cases("calc_fee", estate, rng_for(1, "x"), 5)
    u = random_cases("calc_fee", estate, rng_for(1, "y"), 5, label="uat")
    assert not {c.id for c in r} & {c.id for c in u}
