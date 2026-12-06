-- Business logic as stored functions, the way the legacy payment hub has it. Each function is what the
-- modernisation has to reproduce on MongoDB, behaviour for behaviour, including the awkward parts.

create or replace function norm_name(p text) returns text
language sql immutable as $$
    select upper(regexp_replace(trim(p), '\s+', ' ', 'g'))
$$;

-- Fee for a payment: the tier whose [min, max) range holds the amount, basis points rounded half away from zero,
-- clamped to the tier's minimum and maximum fee.
create or replace function calc_fee(p_amount bigint, p_ccy char(3), p_channel text) returns bigint
language plpgsql stable as $$
declare
    t fee_tiers%rowtype;
begin
    select * into t from fee_tiers
     where ccy = p_ccy and channel = p_channel and min_amount <= p_amount
       and (max_amount is null or p_amount < max_amount)
     order by min_amount desc limit 1;
    if not found then
        return 0;
    end if;
    return greatest(t.fee_min, least(t.fee_max, round(p_amount * t.fee_bps / 10000.0)))::bigint;
end $$;

-- Amount in another currency at the rate in force on a date (the latest rate valid on or before it).
create or replace function convert_amount(p_amount bigint, p_from char(3), p_to char(3), p_on date) returns bigint
language plpgsql stable as $$
declare
    v_rate numeric;
begin
    if p_from = p_to then
        return p_amount;
    end if;
    select rate into v_rate from fx_rates
     where ccy_from = p_from and ccy_to = p_to and valid_from <= p_on
     order by valid_from desc limit 1;
    if v_rate is null then
        raise exception 'NO_RATE';
    end if;
    return round(p_amount * v_rate)::bigint;
end $$;

-- Post a payment: idempotent on the ISO 20022 message id, sanctions-screened on the creditor's name, funds
-- checked including the fee, double-entry ledger, credit converted into the creditor's currency.
create or replace function post_payment(p_msg_id text, p_debtor text, p_creditor text, p_amount bigint,
                                        p_ccy char(3), p_value_date date, p_channel text) returns text
language plpgsql as $$
declare
    d accounts%rowtype;
    c accounts%rowtype;
    v_fee bigint;
    v_credit bigint;
    v_pid bigint;
begin
    if exists (select 1 from payments where msg_id = p_msg_id) then
        return 'DUPLICATE';
    end if;
    select * into d from accounts where account_id = p_debtor for update;
    select * into c from accounts where account_id = p_creditor for update;
    if d.account_id is null or c.account_id is null or d.status <> 'ACTIVE' or c.status <> 'ACTIVE' then
        return 'REJECTED_ACCOUNT';
    end if;
    if p_amount <= 0 or d.ccy <> p_ccy then
        return 'REJECTED_INVALID';
    end if;
    v_fee := calc_fee(p_amount, p_ccy, p_channel);
    if exists (select 1 from sanctions where name_norm = norm_name(c.holder_name)) then
        insert into payments (msg_id, debtor, creditor, amount, ccy, value_date, channel, fee, status, reason)
        values (p_msg_id, p_debtor, p_creditor, p_amount, p_ccy, p_value_date, p_channel, v_fee, 'HELD', 'SANCTIONS')
        returning payment_id into v_pid;
        insert into status_history (payment_id, from_status, to_status) values (v_pid, null, 'HELD');
        return 'HELD';
    end if;
    if d.balance_minor < p_amount + v_fee then
        insert into payments (msg_id, debtor, creditor, amount, ccy, value_date, channel, fee, status, reason)
        values (p_msg_id, p_debtor, p_creditor, p_amount, p_ccy, p_value_date, p_channel, v_fee, 'REJECTED',
                'INSUFFICIENT_FUNDS')
        returning payment_id into v_pid;
        insert into status_history (payment_id, from_status, to_status) values (v_pid, null, 'REJECTED');
        return 'REJECTED';
    end if;
    v_credit := convert_amount(p_amount, p_ccy, c.ccy, p_value_date);
    insert into payments (msg_id, debtor, creditor, amount, ccy, value_date, channel, fee, status)
    values (p_msg_id, p_debtor, p_creditor, p_amount, p_ccy, p_value_date, p_channel, v_fee, 'POSTED')
    returning payment_id into v_pid;
    insert into ledger_entries (payment_id, account_id, amount, entry_type, posted_on)
    values (v_pid, p_debtor, -p_amount, 'PRINCIPAL', p_value_date),
           (v_pid, p_creditor, v_credit, 'PRINCIPAL', p_value_date);
    update accounts set balance_minor = balance_minor - p_amount, last_activity = p_value_date
     where account_id = p_debtor;
    update accounts set balance_minor = balance_minor + v_credit, last_activity = p_value_date
     where account_id = p_creditor;
    if v_fee > 0 then
        insert into ledger_entries (payment_id, account_id, amount, entry_type, posted_on)
        values (v_pid, p_debtor, -v_fee, 'FEE', p_value_date),
               (v_pid, 'FEES-' || p_ccy, v_fee, 'FEE', p_value_date);
        update accounts set balance_minor = balance_minor - v_fee where account_id = p_debtor;
        update accounts set balance_minor = balance_minor + v_fee where account_id = 'FEES-' || p_ccy;
    end if;
    insert into status_history (payment_id, from_status, to_status) values (v_pid, null, 'POSTED');
    return 'POSTED';
end $$;

-- Reverse a posted payment within 30 days of its value date: every principal and fee entry is mirrored.
create or replace function reverse_payment(p_msg_id text, p_on date, p_reason text) returns text
language plpgsql as $$
declare
    p payments%rowtype;
begin
    select * into p from payments where msg_id = p_msg_id for update;
    if not found or p.status <> 'POSTED' then
        return 'NOT_REVERSIBLE';
    end if;
    if p_on - p.value_date > 30 then
        return 'TOO_LATE';
    end if;
    insert into ledger_entries (payment_id, account_id, amount, entry_type, posted_on)
    select payment_id, account_id, -amount, 'REVERSAL', p_on
      from ledger_entries
     where payment_id = p.payment_id and entry_type <> 'REVERSAL'
     order by entry_id;
    update accounts a set balance_minor = a.balance_minor - e.total
      from (select account_id, sum(amount) as total from ledger_entries
             where payment_id = p.payment_id and entry_type <> 'REVERSAL' group by account_id) e
     where a.account_id = e.account_id;
    update payments set status = 'REVERSED', reason = p_reason where payment_id = p.payment_id;
    insert into status_history (payment_id, from_status, to_status) values (p.payment_id, 'POSTED', 'REVERSED');
    return 'REVERSED';
end $$;

-- ISO 20022 status changes (pacs.002): only these transitions exist.
create or replace function update_status(p_msg_id text, p_to text) returns text
language plpgsql as $$
declare
    p payments%rowtype;
begin
    select * into p from payments where msg_id = p_msg_id for update;
    if not found then
        return 'UNKNOWN';
    end if;
    if not ((p.status = 'POSTED' and p_to = 'SETTLED') or (p.status = 'HELD' and p_to in ('RELEASED', 'REJECTED'))) then
        return 'INVALID_TRANSITION';
    end if;
    update payments set status = p_to where payment_id = p.payment_id;
    insert into status_history (payment_id, from_status, to_status) values (p.payment_id, p.status, p_to);
    return p_to;
end $$;

-- End-of-day settlement: every posted payment with a value date on or before the day settles; totals per currency.
create or replace function settle_batch(p_on date) returns table (ccy char(3), n bigint, total bigint)
language plpgsql as $$
begin
    insert into status_history (payment_id, from_status, to_status)
    select payment_id, 'POSTED', 'SETTLED' from payments
     where status = 'POSTED' and value_date <= p_on order by payment_id;
    return query
    with s as (
        update payments set status = 'SETTLED'
         where status = 'POSTED' and value_date <= p_on
        returning payments.ccy, payments.amount
    )
    select s.ccy, count(*)::bigint, sum(s.amount)::bigint from s group by s.ccy order by s.ccy;
end $$;

-- Statement lines for an account between two dates, inclusive, with a running balance from the opening balance.
create or replace function account_statement(p_account text, p_from date, p_to date)
returns table (posted_on date, entry_type text, amount bigint, balance bigint)
language plpgsql stable as $$
declare
    v_open bigint;
begin
    select coalesce(sum(e.amount), 0) into v_open from ledger_entries e
     where e.account_id = p_account and e.posted_on < p_from;
    return query
    select e.posted_on, e.entry_type, e.amount,
           (v_open + sum(e.amount) over (order by e.posted_on, e.entry_id))::bigint
      from ledger_entries e
     where e.account_id = p_account and e.posted_on between p_from and p_to
     order by e.posted_on, e.entry_id;
end $$;

-- Net movement per currency on a day, across every entry type.
create or replace function daily_position(p_on date) returns table (ccy char(3), net bigint)
language plpgsql stable as $$
begin
    return query
    select a.ccy, sum(e.amount)::bigint
      from ledger_entries e join accounts a on a.account_id = e.account_id
     where e.posted_on = p_on and a.account_id not like 'FEES-%'
     group by a.ccy order by a.ccy;
end $$;

-- Active customer accounts with no activity for p_days; an account that never moved counts from its opening day.
create or replace function dormant_accounts(p_as_of date, p_days int) returns setof text
language sql stable as $$
    select account_id from accounts
     where status = 'ACTIVE' and account_id not like 'FEES-%'
       and coalesce(last_activity, opened_on) <= p_as_of - p_days
     order by account_id
$$;
