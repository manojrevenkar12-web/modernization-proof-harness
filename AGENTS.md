# AGENTS.md

Prove that stored-procedure logic moved from PostgreSQL to MongoDB by an AI converter still behaves as before, and
measure which gates make that proof.

## Invariants

1. **The legacy procedures are the truth, executed.** Every expected value comes from running `legacy/sql` in
   PostgreSQL inside a transaction that is rolled back. Nothing is asserted from a reading of the SQL.
2. **The reference conversion is equivalent.** `src/mph/modern/payments.py` with no faults must match the legacy
   procedures on every characterisation case and every month of traffic. `reference_mismatches` and
   `reference_divergences` are zero; a non-zero value is a bug in the conversion, never a result.
3. **Faults are switches, exposure is measured.** A converter fault is a named switch per procedure. Whether a case,
   a crash or a month of traffic exposes it is found by running it one fault at a time, never assumed.
4. **Same luck for every design.** Randomness is keyed by seed and purpose (`rng_for`): the same converter makes the
   same faults in every design, and gates draw from one shared stream. Designs differ only by their switches.
5. **Money is exact.** Minor units are integers, rates are `Decimal` / `Decimal128`, rounding is half away from zero
   as in PostgreSQL `round(numeric)`. No floats touch an amount.
6. **A posting is atomic.** Every write of one procedure call goes through the unit of work (a session transaction
   on MongoDB). Failure injection checks it.
7. **Settings live in config.** The estate, traffic, fault kinds, converter rates, hours and costs are in `configs/`.
8. **Reports are generated.** `README.md` and `web/public/data/report.json` come from `mph report`; edit
   `docs/README.template.md`. CI fails if they differ.
9. **Held-out runs once.** `mph heldout --confirm` writes `reports/heldout.lock` with hashes of every decision file
   (`src/mph/lab/lock.py`). Changing one afterwards fails `mph check`. Failures go in `docs/HELDOUT_LOG.md`.

## Commands

```bash
pip install -e ".[dev]"
export MPH_PG_DSN="host=localhost port=5432 user=postgres password=postgres dbname=postgres"
ruff check src tests && pytest -q
mph dev && mph model && mph report && mph check
mph vectors                                   # after changing the posting path or the estate
cd java && MPH_MONGO_URI="mongodb://localhost:27017/?replicaSet=rs0" \
  MPH_PG_JDBC="jdbc:postgresql://localhost:5432/postgres?user=postgres&password=postgres" mvn -q test
cd web && npm ci && npx tsc -b && npm test && npm run build
```

## Conventions

- Python 3.11+, ruff (line length 120), type hints; progress goes to stderr.
- Java 21, the MongoDB sync driver, no framework. The Java port mirrors the Python reference conversion; the vectors
  in `java/src/test/resources/vectors.json` are exported from the legacy side and are the contract between them.
- A new fault kind needs: the switch in the converted code, its rate in `configs/agent.yml` if not the default, a
  case strategy that aims at it (or a stated reason none can), a row in `FAULTS` in `lab/report.py`, and a test.
- Console: feature folders under `web/src/features`, tokens in `web/src/shared/theme.css`, every view handles
  loading, error and empty states. Each design has a colour and a shape; never colour alone.
- Commits: imperative subject, body says why.
