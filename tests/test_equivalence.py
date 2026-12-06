"""Against the real stored procedures: the reference conversion matches, and each fault is exposed."""
from conftest import needs_pg

from mph.config import world
from mph.harness.analyze import profile
from mph.harness.compare import Runner
from mph.harness.testgen import boundary_cases
from mph.lab.sim import sources
from mph.world import rng_for, stream

pytestmark = needs_pg


def test_reference_matches_legacy_on_a_week_of_traffic(estate, legacy):
    calls = [c for c in stream(estate, world(), 1, "dual") if c.day < 7]
    R = Runner(estate, legacy)
    out = R.stream_exposure(calls, {})
    assert out["reference_divergences"] == 0


def test_aimed_cases_expose_the_posting_faults(estate, legacy):
    src = sources()
    R = Runner(estate, legacy)
    cases = boundary_cases("post_payment", profile("post_payment", src["post_payment"]), estate,
                           rng_for(1, "post_payment", "boundary"))
    space = {"post_payment": world()["estate"]["dev"]["procedures"]["post_payment"]}
    exp, bad = R.exposure(cases, space)
    assert bad == []
    found = {f for hits in exp.values() for _, f in hits}
    assert found == set(space["post_payment"])
