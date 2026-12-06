-- Procedures the harness was not built against. They join the estate only in the held-out run.

-- Interest on an account for [p_from, p_to): end-of-day balance each day, ACT/365, rounded once at the end.
create or replace function interest_accrual(p_account text, p_from date, p_to date, p_rate_bps int) returns bigint
language plpgsql stable as $$
declare
    v_total numeric := 0;
    v_bal bigint;
    d date := p_from;
begin
    while d < p_to loop
        select coalesce(sum(amount), 0) into v_bal from ledger_entries
         where account_id = p_account and posted_on <= d;
        v_total := v_total + v_bal * p_rate_bps / 10000.0 / 365;
        d := d + 1;
    end loop;
    return round(v_total)::bigint;
end $$;

-- The account's largest creditors by value over a period, posted or settled payments only, ties by account id.
create or replace function top_counterparties(p_account text, p_from date, p_to date, p_n int)
returns table (creditor text, total bigint)
language sql stable as $$
    select p.creditor, sum(p.amount)::bigint as total from payments p
     where p.debtor = p_account and p.status in ('POSTED', 'SETTLED') and p.value_date between p_from and p_to
     group by p.creditor
     order by total desc, p.creditor asc
     limit p_n
$$;
