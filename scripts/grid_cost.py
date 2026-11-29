"""Grid cost per task (#129 §3.4). Usage: GRID_RESULTS=<ledgers dir> python3 scripts/grid_cost.py docs/cost-data/grid-runs.txt
Needs exports/runs/<runId>/ (exports/export_run.sh). Run cost = setup $/h x (first submission -> region A healthy again),
plus B's instance while it runs for cold setups. Rates from §3.3 (saved Cost Explorer rates).
Start: earliest META createdAt of the run's rows (us-east-1 export). End: region_restored us-east-1
(Kamel's restore line). Cold B time: standby_start_requested -> region_restored us-west-2 (to 0)."""
import json, glob, os, sys
HOUR = {"A": 0.173, "B": 0.119, "C": 0.146}   # A = grid batch with 4 instances in A
INST = 0.0267                                  # one t3.small-class instance per hour (B while cold standby runs)
GA = os.environ.get("GRID_RESULTS", "results")  # folder holding the t48-grid-* ledgers
def rows(run):
    p = f"exports/runs/{run}/agent_state_us-east-1.json"; d = json.load(open(p))
    return d if isinstance(d, list) else d.get("Items", d)
def manual(run):
    out = []
    for p in glob.glob(f"{GA}/*/runs/{run}/manual-events.jsonl") + glob.glob(f"exports/runs/{run}/kamel-logs/manual-events.jsonl"):
        for l in open(p):
            if l.strip(): out.append(json.loads(l))
    return out
def ts(e):
    if "ts" in e: return float(e["ts"])
    from datetime import datetime
    return datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
def ev(e): return e.get("eventType") or e.get("event")
res = []
for slot, run, setup in [l.split() for l in open(sys.argv[1]) if l.strip() and not l.startswith("#")]:
    metas = [r for r in rows(run) if r.get("SK") == "META"]
    start = min(float(r["createdAt"]) / 1000 for r in metas)
    m = manual(run)
    endA = min(ts(e) for e in m if ev(e) == "region_restored" and e.get("region") == "us-east-1" and ts(e) > start)
    mins = (endA - start) / 60
    cost = HOUR[setup] * (endA - start) / 3600
    if setup in ("A", "B"):
        s = [ts(e) for e in m if ev(e) == "standby_start_requested"]
        e0 = [ts(e) for e in m if ev(e) == "region_restored" and e.get("region") == "us-west-2"]
        if s and e0: cost += INST * (max(e0) - min(s)) / 3600
    res.append((slot, run, setup, mins, len(metas), cost))
    print(f"| {slot} | {run} | {setup} | {mins:.1f} min | {len(metas)} | ${cost:.3f} | ${cost/len(metas):.4f} |")
for s in "ABC":
    r = [x for x in res if x[2] == s]
    if r:
        t = sum(x[5] for x in r); n = sum(x[4] for x in r)
        print(f"| **Setup {s}, {len(r)} runs** | | | {sum(x[3] for x in r)/len(r):.1f} min avg | {n} | ${t:.3f} | **${t/n:.4f}** |")
