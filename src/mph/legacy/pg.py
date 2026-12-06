"""The legacy side: the real stored procedures running in PostgreSQL.

Each characterisation case runs inside a transaction that is rolled back afterwards, so every case starts from the
same fixture state; a dual run replays a whole month in one transaction. Outputs and end states are normalised into
the same shapes the converted code returns, so they can be compared value for value."""
from __future__ import annotations

import os
from datetime import date

import psycopg

from ..paths import LEGACY_SQL
from ..world import Call, Estate

SIG = {   # procedure -> (SQL, kind): scalar returns one value, rows returns a list of tuples, column a list
    "calc_fee": ("select calc_fee(%s::bigint, %s::char(3), %s)", "scalar"),
    "convert_amount": ("select convert_amount(%s::bigint, %s::char(3), %s::char(3), %s::date)", "scalar"),
    "post_payment": ("select post_payment(%s, %s, %s, %s::bigint, %s::char(3), %s::date, %s)", "scalar"),
    "reverse_payment": ("select reverse_payment(%s, %s::date, %s)", "scalar"),
    "update_status": ("select update_status(%s, %s)", "scalar"),
    "settle_batch": ("select * from settle_batch(%s::date)", "rows"),
    "account_statement": ("select * from account_statement(%s, %s::date, %s::date)", "rows"),
    "daily_position": ("select * from daily_position(%s::date)", "rows"),
    "dormant_accounts": ("select * from dormant_accounts(%s::date, %s::int)", "column"),
    "interest_accrual": ("select interest_accrual(%s, %s::date, %s::date, %s::int)", "scalar"),
    "top_counterparties": ("select * from top_counterparties(%s, %s::date, %s::date, %s::int)", "rows"),
}
WRITES = {"post_payment", "reverse_payment", "update_status", "settle_batch"}


def dsn() -> str:
    return os.environ.get("MPH_PG_DSN", "host=/tmp port=55433 user=postgres dbname=postgres")


def _norm(v):
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        return v.strip() if len(v) == 3 else v   # char(3) currency codes
    if hasattr(v, "is_integer") or type(v).__name__ == "Decimal":
        return int(v)
    return v


class Legacy:
    def __init__(self, dbname: str, conninfo: str | None = None):
        base = conninfo or dsn()
        with psycopg.connect(base, autocommit=True) as c:
            c.execute(f"drop database if exists {dbname}")
            c.execute(f"create database {dbname}")
        self.conn = psycopg.connect(_with_db(base, dbname))
        with self.conn.cursor() as cur:
            for f in sorted(LEGACY_SQL.glob("*.sql")):
                cur.execute(f.read_text(encoding="utf-8"))
        self.conn.commit()
        self.dbname, self.base = dbname, base

    def close(self, drop: bool = True) -> None:
        self.conn.close()
        if drop:
            with psycopg.connect(self.base, autocommit=True) as c:
                c.execute(f"drop database if exists {self.dbname}")

    def load(self, E: Estate) -> None:
        with self.conn.cursor() as cur:
            cur.execute("truncate status_history, ledger_entries, payments, sanctions, fee_tiers, fx_rates, accounts "
                        "restart identity cascade")
            cur.executemany("insert into accounts values (%s, %s, %s, %s, %s, %s, %s)",
                            [(a["account_id"], a["holder_name"], a["ccy"], a["balance_minor"], a["status"],
                              a["opened_on"], a["last_activity"]) for a in E.accounts])
            cur.executemany("insert into fx_rates values (%s, %s, %s, %s)",
                            [(r["ccy_from"], r["ccy_to"], r["valid_from"], r["rate"]) for r in E.fx_rates])
            cur.executemany("insert into fee_tiers values (%s, %s, %s, %s, %s, %s, %s)",
                            [(t["ccy"], t["channel"], t["min_amount"], t["max_amount"], t["fee_bps"], t["fee_min"],
                              t["fee_max"]) for t in E.fee_tiers])
            cur.executemany("insert into sanctions values (%s)", [(n,) for n in E.sanctions])
        self.conn.commit()

    def call(self, c: Call):
        sql, kind = SIG[c.proc]
        with self.conn.cursor() as cur:
            cur.execute("savepoint c")
            try:
                cur.execute(sql, c.args)
                rows = cur.fetchall()
            except psycopg.Error as e:
                cur.execute("rollback to savepoint c")
                msg = (e.diag.message_primary or type(e).__name__).split()[0]
                return f"ERROR:{msg}"
            cur.execute("release savepoint c")
        if kind == "scalar":
            return _norm(rows[0][0])
        if kind == "column":
            return [_norm(r[0]) for r in rows]
        return [tuple(_norm(x) for x in r) for r in rows]

    def snapshot(self) -> dict:
        with self.conn.cursor() as cur:
            cur.execute("select account_id, balance_minor, last_activity, status from accounts")
            acc = {r[0]: (int(r[1]), _norm(r[2]) if r[2] else None, r[3]) for r in cur.fetchall()}
            cur.execute("select msg_id, status, fee, amount, reason from payments")
            pays = {r[0]: (r[1], int(r[2]), int(r[3]), r[4]) for r in cur.fetchall()}
            cur.execute("select p.msg_id, e.account_id, e.amount, e.entry_type, e.posted_on from ledger_entries e "
                        "join payments p using (payment_id)")
            entries = sorted((r[0], r[1], int(r[2]), r[3], _norm(r[4])) for r in cur.fetchall())
            cur.execute("select p.msg_id, h.to_status from status_history h join payments p using (payment_id) "
                        "order by h.seq")
            hist: dict[str, list] = {}
            for m, s in cur.fetchall():
                hist.setdefault(m, []).append(s)
        return {"accounts": acc, "payments": pays, "entries": entries, "history": hist}

    def case(self, setup: list[Call], c: Call, crash: bool = False):
        """Run setup calls and one case, return (output, end state), and leave the database as it was. A crash
        mid-procedure aborts its transaction, so the legacy state is the state before the call."""
        try:
            for s in setup:
                self.call(s)
            if crash:
                out = "ERROR:CRASH"
            else:
                out = self.call(c)
            return out, self.snapshot()
        finally:
            self.conn.rollback()

    def replay(self, calls: list[Call]) -> list:
        try:
            return [self.call(c) for c in calls]
        finally:
            self.conn.rollback()

    def function_source(self, name: str) -> str:
        with self.conn.cursor() as cur:
            cur.execute("select prosrc from pg_proc where proname = %s", (name,))
            row = cur.fetchone()
            cur.fetchall()
        return row[0] if row else ""


def _with_db(conninfo: str, dbname: str) -> str:
    parts = [p for p in conninfo.split() if not p.startswith("dbname=")]
    return " ".join(parts + [f"dbname={dbname}"])
