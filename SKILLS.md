# SKILLS.md

Repeatable tasks in this repository.

## Add a stored procedure to the estate
1. Write it in `legacy/sql/02_procedures.sql` (or `03_heldout_procedures.sql` if it must stay unseen), add its call
   signature to `SIG` in `src/mph/legacy/pg.py`.
2. Convert it in `src/mph/modern/payments.py` and list its fault kinds under `estate` in `configs/world.yml`.
3. Make traffic call it in `world.stream`, and run `pytest -q tests/test_equivalence.py`: the reference conversion
   must match on every call before anything else.
4. Check `mph.harness.analyze.profile` finds its structure; add a case strategy in `testgen.boundary_cases`.

## Add a converter fault kind
1. Add the switch to the procedure in `payments.py` (`self._f(P, "<kind>")`), list it in `configs/world.yml`.
2. Run the procedure's aimed cases with that fault alone (`Runner.exposure`); if none exposes it, write the strategy
   that would, or record why no gate can.
3. Describe it in `FAULTS` in `lab/report.py`.

## Port a procedure to Java
1. Add it to `PaymentsPort`, `MongoPayments` and `LegacyJdbcPayments`.
2. Add its name to `PROCS` in `src/mph/harness/vectors.py`, run `mph vectors`, and extend `Vectors.call`.
3. Run the Java dual run against a replica set (see AGENTS.md).

## Re-run the study and refresh the README
`mph dev && mph model && mph report`, commit `reports/`, `README.md` and `web/public/data/report.json` together.

## Take console screenshots
`cd web && npm run build && npx vite preview --port 4318`, then `python docs/screenshots/shoot.py`.
