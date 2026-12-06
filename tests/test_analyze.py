from mph.harness.analyze import profile, split_functions
from mph.lab.sim import sources


def test_every_legacy_function_is_found():
    src = sources()
    for name in ("calc_fee", "convert_amount", "post_payment", "reverse_payment", "update_status", "settle_batch",
                 "account_statement", "daily_position", "dormant_accounts", "interest_accrual",
                 "top_counterparties"):
        assert name in src


def test_analysis_finds_what_the_faults_hide_behind():
    src = sources()
    assert {"rounding", "range_table"} <= profile("calc_fee", src["calc_fee"]).features
    assert {"rounding", "effective_dating"} <= profile("convert_amount", src["convert_amount"]).features
    post = profile("post_payment", src["post_payment"])
    assert {"idempotency", "normalisation", "balance_check", "cross_currency"} <= post.features
    assert post.multi_write
    assert "nullable" in profile("dormant_accounts", src["dormant_accounts"]).features
    assert "ordering" in profile("account_statement", src["account_statement"]).features
    assert 30 in profile("reverse_payment", src["reverse_payment"]).thresholds


def test_split_ignores_comments_and_keeps_bodies():
    sql = """-- a comment with create function inside
create or replace function f(a int) returns int language sql as $$ select round(a / 2.0) $$;
create or replace function g() returns int language sql as $$ select 1 $$;"""
    fns = split_functions(sql)
    assert set(fns) == {"f", "g"}
    assert "rounding" in profile("f", fns["f"]).features
