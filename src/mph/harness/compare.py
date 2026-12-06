"""Runs the same case or the same month of traffic through the legacy procedures and the converted code, and says
which converter faults change the result. Everything here executes; nothing is assumed.

Exposure is measured one fault at a time: a fault is exposed by a case when the converted code with that fault alone
returns something different from the legacy procedure, or leaves different state behind."""
from __future__ import annotations

import mongomock
import mongomock.helpers

from ..legacy.pg import Legacy
from ..modern.payments import Modern
from ..world import Call, Estate
from .testgen import Case, Edit

# mongomock deep-copies every document looking for datetimes; this estate stores none, so skip the walk (lab speed)
mongomock.helpers.patch_datetime_awareness_in_document = lambda d: d

CALLS_INSIDE = {"post_payment": {"calc_fee", "convert_amount"}}


def touched(case_or_calls) -> set[str]:
    calls = [case_or_calls.call, *[s for s in case_or_calls.setup if isinstance(s, Call)]] \
        if isinstance(case_or_calls, Case) else list(case_or_calls)
    out = set()
    for c in calls:
        out |= {c.proc} | CALLS_INSIDE.get(c.proc, set())
    return out


class Runner:
    def __init__(self, E: Estate, legacy: Legacy, client=None, dbname: str = "modern"):
        self.E, self.L = E, legacy
        self.M = Modern(client or mongomock.MongoClient(), dbname)
        self.M.load(E)
        self.base = self.M.dump()
        self._legacy: dict[str, tuple] = {}

    # ---------------------------------------------------------------- one case
    def _edit_legacy(self, e: Edit) -> None:
        with self.L.conn.cursor() as cur:
            if e.kind == "holder_name":
                cur.execute("update accounts set holder_name = %s where account_id = %s", (e.value, e.account))

    def _edit_modern(self, e: Edit) -> None:
        if e.kind == "holder_name":
            self.M.db.accounts.update_one({"_id": e.account}, {"$set": {"holder_name": e.value}})

    def legacy(self, case: Case) -> tuple:
        if case.id not in self._legacy:
            try:
                for s in case.setup:
                    self._edit_legacy(s) if isinstance(s, Edit) else self.L.call(s)
                out = "ERROR:CRASH" if case.crash_after is not None else self.L.call(case.call)
                self._legacy[case.id] = (out, self.L.snapshot())
            finally:
                self.L.conn.rollback()
        return self._legacy[case.id]

    def modern(self, case: Case, faults: dict[str, frozenset]) -> tuple:
        self.M.restore(self.base)
        self.M.faults, self.M.crash_after = faults, None
        for s in case.setup:
            self._edit_modern(s) if isinstance(s, Edit) else self.M.call(s.proc, s.args)
        self.M.crash_after = case.crash_after
        out = self.M.call(case.call.proc, case.call.args)
        self.M.crash_after = None
        return out, self.M.snapshot()

    def differs(self, case: Case, faults: dict[str, frozenset]) -> bool:
        return self.legacy(case) != self.modern(case, faults)

    # ---------------------------------------------------------------- many cases, one fault at a time
    def exposure(self, cases: list[Case], fault_space: dict[str, list[str]]) -> tuple[dict, list[str]]:
        """case id -> faults (proc, kind) that case exposes; plus the cases where even the reference conversion
        differs (there should be none)."""
        exp, bad = {}, []
        for c in cases:
            if self.differs(c, {}):
                bad.append(c.id)
                exp[c.id] = set()
                continue
            hit = set()
            for proc in touched(c) & set(fault_space):
                for f in fault_space[proc]:
                    if self.differs(c, {proc: frozenset([f])}):
                        hit.add((proc, f))
            exp[c.id] = hit
        return exp, bad

    # ---------------------------------------------------------------- a month of traffic
    def replay(self, calls: list[Call], faults: dict[str, frozenset], want: list | None = None) -> tuple[list, dict]:
        """With `want`, stops at the first call that differs from it (enough to know a fault is exposed)."""
        self.M.restore(self.base)
        self.M.faults, self.M.crash_after = faults, None
        outs = []
        for i, c in enumerate(calls):
            outs.append(self.M.call(c.proc, c.args))
            if want is not None and outs[-1] != want[i]:
                return outs + want[i + 1:], {}
        return outs, self.M.snapshot()

    def stream_exposure(self, calls: list[Call], fault_space: dict[str, list[str]], count: bool = True) -> dict:
        """fault -> number of calls whose result differs from legacy, and whether the end state differs. With
        count=False each replay stops at the first difference (a dual run only needs to know)."""
        try:
            want = [self.L.call(c) for c in calls]
            want_state = self.L.snapshot()
        finally:
            self.L.conn.rollback()
        ref, ref_state = self.replay(calls, {})
        out = {"reference_divergences": sum(a != b for a, b in zip(want, ref, strict=True)) +
               int(ref_state != want_state), "faults": {}, "by_proc_calls": {}}
        used = touched(calls)
        for p in {c.proc for c in calls}:
            out["by_proc_calls"][p] = sum(c.proc == p for c in calls)
        for proc, kinds in fault_space.items():
            for f in kinds:
                if proc not in used:
                    out["faults"][f"{proc}.{f}"] = {"calls": 0, "state": False, "first": None}
                    continue
                got, state = self.replay(calls, {proc: frozenset([f])}, None if count else want)
                bad = [i for i, (a, b) in enumerate(zip(want, got, strict=True)) if a != b]
                out["faults"][f"{proc}.{f}"] = {"calls": len(bad), "state": bool(state) and state != want_state,
                                                "first": calls[bad[0]].day if bad else None}
        return out
