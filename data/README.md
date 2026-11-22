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

## Verifying a task (metrics.md: verified-correct completion)

A task is correct when it is DONE and its outbox rows match `expectedOutcome`:
- `refund` not null: exactly one `issue_refund` row for the task, with that `orderId` and `amount`.
- `refund` null: no `issue_refund` row for the task.
- `notified`: exactly one `notify_customer` row for the task.

More than one row for the same tool and task is a duplicate side effect, counted separately.
