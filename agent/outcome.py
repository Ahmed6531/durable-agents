"""What a task actually did, in the dataset's expectedOutcome shape (data/README.md), so the
runner can compare canonical(expected) == canonical(actual). Side effects come from the outbox,
not from the model's answer.

Service use, for GET /tasks/{id} once the task is DONE:
    task["actualOutcome"] = actual_outcome(store, task_id)
    task["outcomeEvidenceComplete"] = task["actualOutcome"] is not None
"""


def actual_outcome(store, task_id):
    """{finalAction, reason, refund, notified}, or None if the task has no final answer yet.
    Duplicate rows make refund a list / notified False, so a duplicated effect never verifies."""
    cp = store.get_checkpoint(task_id)
    if cp is None or not cp.history or "answer" not in cp.history[-1]:
        return None
    # one policy reason per order checked, in ticket order (multi-order tickets give a list)
    reasons = [((h.get("observation") or {}).get("result") or {}).get("reason") for h in cp.history
               if (h.get("action") or {}).get("tool") == "check_refund_policy"]
    # shortcut: list_outbox scans the table; fine at tens of tasks, filter by task in the store if it grows
    rows = [r for r in store.list_outbox() if r.get("taskId") == task_id]
    refunds = sorted(({"orderId": r["args"]["orderId"], "amount": float(r["args"]["amount"])}
                      for r in rows if r.get("tool") == "issue_refund"), key=lambda x: (x["orderId"], x["amount"]))
    notes = sum(1 for r in rows if r.get("tool") == "notify_customer")
    return {"finalAction": cp.history[-1]["answer"],
            "reason": reasons[0] if len(reasons) == 1 else (reasons or None),
            "refund": refunds[0] if len(refunds) == 1 else (refunds or None),
            "notified": notes == 1}
