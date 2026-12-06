-- The legacy payments ledger: the kind of schema a bank's payment hub has carried for fifteen years.
-- Amounts are integers in minor units (cents); rates are numeric. Business logic lives in stored functions.
create table accounts (
    account_id    text primary key,
    holder_name   text not null,
    ccy           char(3) not null,
    balance_minor bigint not null default 0,
    status        text not null default 'ACTIVE',
    opened_on     date not null,
    last_activity date
);

create table fx_rates (
    ccy_from   char(3) not null,
    ccy_to     char(3) not null,
    valid_from date not null,
    rate       numeric(18, 8) not null,
    primary key (ccy_from, ccy_to, valid_from)
);

create table fee_tiers (
    ccy             char(3) not null,
    channel         text not null,
    min_amount      bigint not null,
    max_amount      bigint,               -- null: no upper bound; the bound itself belongs to the next tier
    fee_bps         int not null,
    fee_min         bigint not null,
    fee_max         bigint not null
);

create table sanctions (name_norm text primary key);

create table payments (
    payment_id  bigserial primary key,
    msg_id      text not null unique,      -- ISO 20022 MsgId: the idempotency key
    debtor      text not null references accounts,
    creditor    text not null references accounts,
    amount      bigint not null,
    ccy         char(3) not null,
    value_date  date not null,
    channel     text not null,
    fee         bigint not null default 0,
    status      text not null,
    reason      text
);

create table ledger_entries (
    entry_id   bigserial primary key,
    payment_id bigint not null references payments,
    account_id text not null references accounts,
    amount     bigint not null,             -- signed, in the account's currency
    entry_type text not null,               -- PRINCIPAL | FEE | REVERSAL
    posted_on  date not null
);

create table status_history (
    payment_id  bigint not null references payments,
    from_status text,
    to_status   text not null,
    seq         bigserial
);
