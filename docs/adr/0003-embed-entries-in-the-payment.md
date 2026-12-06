# 3. Ledger entries and status history are embedded in the payment document

## Context
A table-for-table port gives payments, ledger entries and status history their own collections: about nine
documents written per posting, joined back at read time. Embedding entries in the account document makes statements
one read, but busy accounts grow without bound.

## Decision
A payment document carries its entries and history; accounts hold balances. A posting inserts one payment and
updates the touched accounts in one multi-document transaction. Statements read payments through a multikey index on
`entries.account_id` and `entries.posted_on`. `mph model` measures all three models on a month of traffic.

## Consequences
Fewer documents per write and no unbounded document. A posting still needs a transaction, because balances live on
the accounts; a design that kept balances only as a sum of entries would drop that need at the cost of reads.
