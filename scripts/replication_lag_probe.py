"""T26: measure Global Table replication lag from region A to region B.

Each run:
  1. insert: put a marker item in A, poll B until it is there;
  2. update: change the marker in A (like a lease renewal), poll B until the new
     value is there.

Lag is measured from the moment A acknowledged the write to the first read in B that
returns it. All times come from one monotonic clock on the machine running the probe,
so clock skew between machines plays no part. Every value is an upper bound: it
includes the polling period and the round trip of one read to B. Run it from a machine
in region A (CloudShell in us-east-1) so the A write is short.

Markers use PK "PROBE#<runId>-<n>", SK "PROBE" and no `status` attribute, so they
never enter status-index and the recovery job never sees them. Every marker is deleted
at the end, also after an error or Ctrl-C.

Usage:
  python3 scripts/replication_lag_probe.py --runs 20 --csv lag.csv
Output: one CSV row per run, then a JSON summary on stdout.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
import uuid


def wait_for(client, table, key, attr, expected, poll_s, timeout_s):
    """Poll `client` until item `key` has attr == expected. Returns (seconds, reads)."""
    start, reads = time.monotonic(), 0
    while True:
        reads += 1
        item = client.get_item(TableName=table, Key=key, ConsistentRead=True).get("Item")
        if item and item.get(attr, {}).get("N") == str(expected):
            return time.monotonic() - start, reads
        if time.monotonic() - start >= timeout_s:
            return None, reads
        time.sleep(poll_s)


def measure_once(a, b, table, pk, poll_s, timeout_s):
    key = {"PK": {"S": pk}, "SK": {"S": "PROBE"}}
    row = {"pk": pk}

    t = time.monotonic()
    a.put_item(TableName=table, Item={**key, "type": {"S": "probe"}, "seq": {"N": "1"},
                                      "createdAt": {"N": str(int(time.time() * 1000))}})
    row["insert_write_ms"] = round((time.monotonic() - t) * 1000, 1)
    lag, reads = wait_for(b, table, key, "seq", 1, poll_s, timeout_s)
    row["insert_lag_ms"] = None if lag is None else round(lag * 1000, 1)
    row["insert_reads"] = reads

    t = time.monotonic()
    a.update_item(TableName=table, Key=key, UpdateExpression="SET seq = :two",
                  ExpressionAttributeValues={":two": {"N": "2"}})
    row["update_write_ms"] = round((time.monotonic() - t) * 1000, 1)
    lag, reads = wait_for(b, table, key, "seq", 2, poll_s, timeout_s)
    row["update_lag_ms"] = None if lag is None else round(lag * 1000, 1)
    row["update_reads"] = reads
    return row


def summarize(values):
    got = [v for v in values if v is not None]
    if not got:
        return {"n": 0, "timeouts": len(values)}
    ordered = sorted(got)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return {"n": len(got), "timeouts": len(values) - len(got),
            "median_ms": round(statistics.median(got), 1), "p90_ms": p90,
            "min_ms": ordered[0], "max_ms": ordered[-1]}


def read_rtt_ms(b, table, samples=10):
    """Round trip of one read to B from here: the resolution of every lag value."""
    key = {"PK": {"S": "PROBE#rtt"}, "SK": {"S": "PROBE"}}
    times = []
    for _ in range(samples):
        t = time.monotonic()
        b.get_item(TableName=table, Key=key, ConsistentRead=True)
        times.append((time.monotonic() - t) * 1000)
    return round(statistics.median(times), 1)


def run(a, b, table, runs, pause_s, poll_s, timeout_s, csv_path=None, out=sys.stdout):
    run_id = uuid.uuid4().hex[:8]
    rows, keys = [], []
    try:
        rtt = read_rtt_ms(b, table)
        for n in range(runs):
            pk = f"PROBE#{run_id}-{n:03d}"
            keys.append({"PK": {"S": pk}, "SK": {"S": "PROBE"}})
            row = measure_once(a, b, table, pk, poll_s, timeout_s)
            row["run"] = n
            rows.append(row)
            print(json.dumps(row), file=sys.stderr)
            time.sleep(pause_s)
    finally:
        for key in keys:
            try:
                a.delete_item(TableName=table, Key=key)
            except Exception as e:  # keep cleaning the rest
                print(f"cleanup failed for {key['PK']['S']}: {e}", file=sys.stderr)
    if csv_path:
        fields = ["run", "pk", "insert_write_ms", "insert_lag_ms", "insert_reads",
                  "update_write_ms", "update_lag_ms", "update_reads"]
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    summary = {"runId": run_id, "runs": len(rows), "pollMs": round(poll_s * 1000),
               "readRttToReplicaMs": rtt,
               "insert": summarize([r["insert_lag_ms"] for r in rows]),
               "update": summarize([r["update_lag_ms"] for r in rows])}
    print(json.dumps(summary, indent=2), file=out)
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--table", default="agent_state")
    p.add_argument("--source", default="us-east-1", help="region A (writes)")
    p.add_argument("--replica", default="us-west-2", help="region B (reads)")
    p.add_argument("--runs", type=int, default=20)
    p.add_argument("--pause", type=float, default=2.0, help="seconds between runs")
    p.add_argument("--poll-ms", type=float, default=20.0)
    p.add_argument("--timeout", type=float, default=120.0, help="seconds before a run is a timeout")
    p.add_argument("--csv")
    a = p.parse_args(argv)
    import boto3
    run(boto3.client("dynamodb", region_name=a.source),
        boto3.client("dynamodb", region_name=a.replica),
        a.table, a.runs, a.pause, a.poll_ms / 1000, a.timeout, a.csv)


if __name__ == "__main__":
    main()
