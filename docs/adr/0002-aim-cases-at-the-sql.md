# 2. Characterisation cases are aimed at what the SQL analysis finds

## Context
Random inputs, and acceptance tests written as ordinary examples, rarely land on a tier bound, an amount that is
exactly half a unit after a fee or an FX rate, the day a rate takes effect, a name typed with two spaces, or a re-sent
message id. Those are where conversions go wrong.

## Decision
`harness/analyze.py` profiles each function (rounding, range tables, thresholds, date bounds, effective dating,
nullable columns, normalisation, idempotency keys, multi-write paths). `harness/testgen.py` turns each finding into
cases: both sides of each bound, half-unit amounts solved from the rate as a linear congruence, effective-date edges,
name variants, retries, and a crash after each write of a multi-write procedure. Random cases run beside them.

## Consequences
The aimed cases expose nearly every fault kind with a few hundred cases per estate. They only aim at structure the
regular expressions recognise; a procedure written in a style they miss gets generic cases, and the held-out estate
tests that.
