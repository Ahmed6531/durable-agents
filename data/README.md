# Dataset

`tickets-v0.jsonl` (T17): 20 payment support tickets, one JSON object per line. Orders and
the refund policy come from `tools/payments.py`; `tests/test_dataset.py` keeps the two in sync.

| Field | Meaning |
|---|---|
| `taskId` | Ticket ID, `v0-01` … `v0-20` (the runner's fixed denominator) |
| `category` | `refund_within_limit` (6), `refund_above_limit` (4), `failed_payment` (3), `dispute` (3), `status_question` (4) |
| `orderId` | The one order the ticket is about (`ORD-1001` … `ORD-1020`) |
| `ticketText` | What `POST /tasks` sends. Contains exactly one order ID; refund requests contain exactly one `$` amount, status questions none |
| `expectedTools` | Tool calls in order |
| `expectedOutcome` | `finalAction` (`refunded`, `escalated`, `denied`, `informed`), `reason` (policy reason or null), `refund` (`{orderId, amount}` or null), `notified` (true) |

Tool paths:
- refund allowed: lookup_payment → check_refund_policy → issue_refund → notify_customer
- refund refused: lookup_payment → check_refund_policy → notify_customer (`escalated` if above the $100 limit, else `denied`)
- status question: lookup_payment → notify_customer

## Dataset v1 (T38)

`tickets-v1.jsonl`: 40 tickets. `v1-01` … `v1-20` are the v0 tickets; `v1-21` … `v1-40` are
`multi_refund` tickets that ask for refunds on two orders, so a task runs 6–8 iterations and a
failure can land mid-task (8 both refunded, 6 one refunded, 6 both refused). Same orders as v0,
so the deployed tools need no change.

Differences from v0:
- `orderIds` (list, ticket order) instead of `orderId`. The text has one `$` amount per order, in the same order.
- Tools repeat per order (lookup → check → issue if allowed), then one `notify_customer` (on the first order).
- `finalAction`: the per-order outcomes, unique, sorted and joined with `+` (e.g. `escalated+refunded`).
- `reason`: a list of policy reasons in ticket order. `refund`: one object if one refund, else a list sorted by `orderId`.

`agent/outcome.py` builds the same shape from the checkpoint and outbox, so the runner's
`canonical(expected) == canonical(actual)` works for both files. For Bedrock samples use the
single-order tickets; the prompt targets one order per ticket.

## Verifying a task (metrics.md: verified-correct completion)

A task is correct when it is DONE and its outbox rows match `expectedOutcome`:
- `refund` not null: exactly one `issue_refund` row for the task, with that `orderId` and `amount`.
- `refund` null: no `issue_refund` row for the task.
- `notified`: exactly one `notify_customer` row for the task.

More than one row for the same tool and task is a duplicate side effect, counted separately.

## `s1-long5.jsonl` (Day 5 S1 runs)

Five long tickets copied unchanged from `tickets-v1.jsonl`, so a region failure lands mid-task:

| Ticket | Iterations | Expected | Refunds |
| --- | ---: | --- | --- |
| v1-21 | 8 | refunded (two orders) | ORD-1001 $45, ORD-1006 $60 |
| v1-23 | 8 | refunded (two orders) | ORD-1003 $30, ORD-1005 $99 |
| v1-29 | 7 | escalated+refunded | ORD-1001 $45 (second order above limit) |
| v1-31 | 7 | denied+refunded | ORD-1004 $12.50 (second order disputed) |
| v1-38 | 6 | denied+escalated | none |

6 refunds per run, refunds at iterations 2 and 5. Checked locally: all five reach the expected outcome together in one store, in setups A and B, with seeds 0 and 7. Use with the runner: `--dataset data/s1-long5.jsonl` (it scopes task IDs per run).
