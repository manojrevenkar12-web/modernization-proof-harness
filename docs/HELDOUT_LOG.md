# Held-out log

The held-out estates (seeds 101–105) add a spacing variant of sanctioned names, two procedures never seen while the
harness was built (`interest_accrual`, `top_counterparties`) and four new fault kinds. They run once, after
`configs/evals.yml` is final; `reports/heldout.lock` records the hashes of every decision file.

## Run of 6 December 2026: 12 of 13 claims hold

**Failed: `crash_tests_matter`.** Turning failure injection off let no extra fault through on the held-out estates.
The AI converter did not make the `non_atomic_writes` fault on any of the five held-out estates (a 0.45 chance per
estate; checked by replaying the injection stream), so there was no half-finished write for crash tests to catch.
The claim was about the gate's value on the estates drawn, and on these it had none. Failure injection still exposes
that fault on every estate when it is injected (see the gate table); the claim is left failed, not rewritten.

**Never caught: `top_counterparties.unstable_tie_order`.** No gate exposed it on any estate: the counterparty ranking
is not called by the month of traffic, and no case produced two counterparties with equal totals. The analysis found
`ordering` in the procedure, but `testgen` has no tie strategy for it, only for statements. It stayed latent in one
estate (0 wrong results in the month after, because nothing called it). Fix for a next version: a tie case for every
procedure with `ordering`, written before any new held-out run.

**New on held-out and caught:** names that differ by a double space (aimed name variants and the dual run, every
estate); `interest_accrual` daily rounding and ACT/360 (random cases and the dual run; the aimed cases miss ACT/360
because the analysis does not read day-count conventions); reversed payments counted in `top_counterparties` (aimed
cases on 3 of 5 estates, the dual run on all).
