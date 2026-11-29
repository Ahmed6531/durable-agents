"""Grid run list for cost per task (#129 §3.4): writes docs/cost-data/runs-grid.json for
scripts/cost_report.py --runs. One entry per counted grid slot (28 of 30).

    GRID_RESULTS=<folder with the t48-grid-* ledgers> python3 scripts/grid_cost.py

start = first submission (earliest META createdAt), end = region A healthy again.
- Setups A and C (exports/runs/<runId>/, exports/export_run.sh): end = Kamel's region_restored
  line for us-east-1; for setup A, bUpMinutes = standby_start_requested until B is set back to 0.
- Setup B (Nov 24-25 runs, no restore lines kept): rows saved in docs/cost-data/setup-b/;
  end = last task DONE + 108 s (median A restore over the grid, §1), and B counted up for the
  whole run, so these are a slight upper bound.
- C-S1-1/2 are the credited c-s1-r4/r5 runs from docs/cost-data/runs-setup-c.json.
"""
import glob, json, os
from datetime import datetime, timezone

GA = os.environ.get("GRID_RESULTS", "results")
A_RESTORE_S = 108
SLOTS = [  # slot, runId, setup (A = grid batch with 4 instances in A -> cost_report setup "A4")
    ("C-S1-3", "s1-c-f4b4a623d936", "C"), ("C-S1-4", "s1-c-3d43bd9f15e0", "C"), ("C-S1-5", "s1-c-45445618f151", "C"),
    ("C-S2-1", "s2-c-684908badc98", "C"), ("C-S2-2", "s2-c-670bce91b1e4", "C"), ("C-S2-3", "s2-c-5434fa0660df", "C"),
    ("C-S3-1", "s3-c-0169a718dbf1", "C"), ("C-S3-2", "s3-c-ee5b060d3d5c", "C"), ("C-S3-3", "s3-c-2fb74d001552", "C"),
    ("A-S1-1", "s1-a-f5217ab2e963", "A4"), ("A-S1-2", "s1-a-699ec7f9de68", "A4"), ("A-S1-3", "s1-a-281922e061fa", "A4"),
    ("A-S1-4", "s1-a-1a8474da622c", "A4"), ("A-S1-5", "s1-a-ed6bc1a8c847", "A4"), ("A-S3-1", "s3-a-ed8205c32d34", "A4"),
] + [(f"B-{p[:2].upper()}-{i}", p, "B") for ps in ("s1-r2 s1-r3 s1-r4 s1-r5 s1-r6", "s2-r1 s2-r2 s2-r3",
     "s3-r2 s3-r3 s3-r4") for i, p in enumerate(ps.split(), 1)]  # credited from the freeze review (t48-grid-001)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ts(e):
    if "ts" in e:
        return float(e["ts"])
    return datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()


def manual(run):
    out = []
    for p in glob.glob(f"{GA}/*/runs/{run}/manual-events.jsonl") + glob.glob(f"exports/runs/{run}/kamel-logs/*manual-events.jsonl"):
        out += [json.loads(l) for l in open(p) if l.strip()]
    return out


def entry(slot, run, setup):
    ev = lambda e: e.get("eventType") or e.get("event")
    if setup == "B":
        rows = json.load(open(f"docs/cost-data/setup-b/{run}.json"))
        start = min(r["createdAt"] for r in rows) / 1000
        end = max(r["updatedAt"] for r in rows) / 1000 + A_RESTORE_S
        return dict(runId=run + "-", slot=slot, setup="B", start=iso(start), end=iso(end), tasks=len(rows),
                    bUpMinutes=round((end - start) / 60, 1), note="end = last DONE + 108 s; B up whole run (upper bound)")
    d = json.load(open(f"exports/runs/{run}/agent_state_us-east-1.json"))
    metas = [r for r in (d if isinstance(d, list) else d.get("Items", d)) if r.get("SK") == "META"]
    start = min(float(r["createdAt"]) for r in metas) / 1000
    m = manual(run)
    end = min(ts(e) for e in m if ev(e) == "region_restored" and e.get("region") == "us-east-1" and ts(e) > start)
    out = dict(runId=run, slot=slot, setup=setup, start=iso(start), end=iso(end), tasks=len(metas))
    if setup == "A4":
        s = [ts(e) for e in m if ev(e) == "standby_start_requested" and ts(e) > start]
        b0 = [ts(e) for e in m if ev(e) in ("region_restore_started", "region_restored")
              and e.get("region") == "us-west-2" and ts(e) > start]  # B set back to 0
        out["bUpMinutes"] = round((max(b0) - min(s)) / 60, 1)
    out["note"] = "submit to region A healthy again (Kamel's restore line)"
    return out


if __name__ == "__main__":
    runs = json.load(open("docs/cost-data/runs-setup-c.json"))
    for r, slot in zip(runs, ("C-S1-1", "C-S1-2")):
        r["slot"] = slot
    runs += [entry(*s) for s in SLOTS]
    json.dump(runs, open("docs/cost-data/runs-grid.json", "w"), indent=1)
    print(len(runs), "runs -> docs/cost-data/runs-grid.json")
