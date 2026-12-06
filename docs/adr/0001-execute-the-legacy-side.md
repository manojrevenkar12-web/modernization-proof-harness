# 1. The legacy procedures are executed, not read

## Context
A converted procedure is usually checked by a reviewer reading old and new code side by side, plus acceptance tests
someone wrote by hand. Both trust a reading of fifteen-year-old PL/SQL: rounding modes, inclusive bounds, NULL
semantics and the order rows come back in are exactly what a reading misses.

## Decision
The legacy SQL runs in a real PostgreSQL. Every characterisation case and every month of traffic calls the stored
functions inside a transaction that is rolled back; their output and the ledger they leave are the expected values.
The Java module goes further: its dual-run test calls the same functions over JDBC beside MongoDB.

## Consequences
Expected values are never wrong because someone misread the SQL. The cost is a database in every test run and in CI,
and cases must be expressible as calls against a fixture state.
