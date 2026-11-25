"""T44: one audited S2 or S3 run against the real regions (setup B), from CloudShell.

  python3 scripts/t44_run.py S2 s2-r1     # A fails right after a checkpoint lands
  python3 scripts/t44_run.py S3 s3-r1     # A goes slow (slow_region.sh), then fails

Same 5 long tickets as S1 (data/s1-long5.jsonl, #101), task IDs prefixed with the run name.
Both scenarios: precheck (A healthy, setup B, nothing in flight, B at 0) -> submit -> wait
until tasks are mid-run -> failure -> start_standby.sh B -> wait until all are DONE or
FAILED in B's replica -> restore_region.sh A and B (also after an error or Ctrl-C).

S2 (docs/metrics.md: failure trigger after_checkpoint): A is paced with PACE_MS per
iteration (default 10000) so tasks are spread out. Once a task is at iteration 2 or more,
the script polls A's table (strongly consistent) and, on the next checkpoint of any task,
sets A's slow-down to 300000 ms and runs fail_region.sh A. The freeze keeps A from starting
its next iteration while the instance is still shutting down (fail_region.sh does not stop
work in flight, docs/duplicates.md).

S3: A is paced at PACE_MS (default 5000) until mid-run, then slow_region.sh A <S3_SLOW_MS>
<S3_WAIT_S> (defaults 40000, 90). 40000 is over the 30 s lease, so A's workers lose their
own leases while asleep: the split-brain guard (lease check before each tool call, guarded
checkpoint) must stop them when they wake.

Writes ~/t44/<run>/timeline.jsonl, scripts.log and samples.jsonl (every task in both
replicas once a second, for the audit's --samples). Then audit:
  python -m scripts.audit_run --prefix s2-r1- --events-from-cloudwatch --since-min 30 \
      --samples ~/t44/s2-r1/samples.jsonl --out ~/t44/s2-r1/audit.json
"""
import json, os, subprocess, sys, threading, time, urllib.request

import boto3

SCENARIO, RUN = sys.argv[1].upper(), sys.argv[2]
assert SCENARIO in ("S2", "S3"), "scenario must be S2 or S3"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.expanduser(f"~/t44/{RUN}")
os.makedirs(OUT, exist_ok=True)
PACE_MS = int(os.environ.get("PACE_MS", "10000" if SCENARIO == "S2" else "5000"))
S3_SLOW_MS = os.environ.get("S3_SLOW_MS", "40000")
S3_WAIT_S = os.environ.get("S3_WAIT_S", "90")
FREEZE_MS = "300000"  # agent/loop.py MAX_SLOW_MS
TICKETS = os.environ.get("TICKETS", os.path.join(HERE, "..", "data", "s1-long5.jsonl"))
REGIONS = ("us-east-1", "us-west-2")
TABLE = "agent_state"
elb = boto3.client("elbv2", region_name="us-east-1")
A_URL = "http://" + elb.describe_load_balancers(Names=["agent-alb-use1"])["LoadBalancers"][0]["DNSName"]
tickets = [json.loads(l) for l in open(TICKETS) if l.strip()]
ids = [f"{RUN}-{t['taskId']}" for t in tickets]
ddb = {r: boto3.client("dynamodb", region_name=r) for r in REGIONS}
asg = {r: boto3.client("autoscaling", region_name=r) for r in REGIONS}
ssm_a = boto3.client("ssm", region_name="us-east-1")
log = open(os.path.join(OUT, "timeline.jsonl"), "a")


def note(event, **kw):
    rec = {"ts": time.time(), "event": event, "scenario": SCENARIO, **kw}
    log.write(json.dumps(rec) + "\n"); log.flush()
    print(time.strftime("%H:%M:%S"), event, json.dumps(kw) if kw else "", flush=True)


def get(path):
    with urllib.request.urlopen(A_URL + path, timeout=8) as r:
        return json.loads(r.read())


def task(region, tid):
    it = ddb[region].get_item(TableName=TABLE, Key={"PK": {"S": f"TASK#{tid}"}, "SK": {"S": "META"}},
                              ConsistentRead=True).get("Item")
    if not it:
        return None
    n = lambda k: int(it[k]["N"]) if k in it else None
    s = lambda k: it[k]["S"] if k in it and "S" in it[k] else None
    return {"status": s("status"), "iteration": n("iteration"), "version": n("version"),
            "ownerRegion": s("ownerRegion"), "leaseOwner": s("leaseOwner"), "leaseEpoch": n("leaseEpoch")}


def script(name, *args):
    env = dict(os.environ, RUN_ID=RUN, SCENARIO=SCENARIO)
    p = subprocess.run(["bash", os.path.join(HERE, name), *args], env=env, capture_output=True, text=True)
    with open(os.path.join(OUT, "scripts.log"), "a") as f:
        f.write(f"$ {name} {' '.join(args)}\n{p.stdout}{p.stderr}\n")
    if p.returncode:
        raise RuntimeError(f"{name} {args} failed: {p.stderr.strip()[-500:]}")
    note("script_done", script=name, args=list(args), out=p.stdout.strip()[-300:])


def desired(region):
    g = asg[region].describe_auto_scaling_groups(
        AutoScalingGroupNames=[f"agent-asg-{'use1' if region == 'us-east-1' else 'usw2'}"])
    return g["AutoScalingGroups"][0]["DesiredCapacity"]


def slow_a(ms):
    ssm_a.put_parameter(Name="/agents/slow-down-ms", Type="String", Overwrite=True, Value=str(ms))


stop = threading.Event()


def sampler():
    """Every task in both replicas, once a second, for the audit's history checks."""
    with open(os.path.join(OUT, "samples.jsonl"), "a") as f:
        while not stop.is_set():
            for r in REGIONS:
                for tid in ids:
                    try:
                        v = task(r, tid)
                    except Exception as e:  # a throttled read must not end the run
                        v = {"error": str(e)[:200]}
                    if v:
                        f.write(json.dumps({"ts": time.time(), "replica": r, "taskId": tid, **v}) + "\n")
            f.flush()
            stop.wait(1)


# ---------- precheck ----------
rh = get("/region-health"); st = get("/status")
note("precheck", region=rh.get("region"), appVersion=rh.get("appVersion"), setup=rh.get("setup"),
     counts=st.get("counts"), bDesired=desired("us-west-2"), paceMs=PACE_MS)
assert rh.get("region") == "us-east-1" and rh.get("ok"), "region A is not healthy"
assert rh.get("setup") == "B", f"region A runs setup {rh.get('setup')}: S2/S3 need setup B"
assert st["counts"].get("NEW", 0) == 0 and st["counts"].get("RUNNING", 0) == 0, "other tasks are in flight"
assert desired("us-west-2") == 0, "region B is not at its standby size (0)"
assert all(task("us-east-1", t) is None for t in ids), "task IDs already used: pick a new run name"
# slow_region.sh runs fail_region.sh directly (s3-r1 lost its failure step to a missing +x).
assert all(os.access(os.path.join(HERE, f), os.X_OK) for f in ("fail_region.sh", "slow_region.sh")), \
    "scripts/*.sh are not executable: chmod +x scripts/*.sh"

touched = False
sampling = threading.Thread(target=sampler, daemon=True)
try:
    touched = True  # from here on, always restore (restore_region.sh resets the slow-down)
    slow_a(PACE_MS)
    note("pace_set", region="us-east-1", slowMs=PACE_MS)
    time.sleep(7)  # the agent caches SSM values for 5 s
    for t, tid in zip(tickets, ids):
        req = urllib.request.Request(A_URL + "/tasks", method="POST",
                                     data=json.dumps({"taskId": tid, "ticketText": t["ticketText"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            assert r.status == 202
    note("submitted", tasks=ids)
    sampling.start()

    # ---------- wait until mid-run ----------
    deadline = time.time() + 600
    while True:
        view = {tid: task("us-east-1", tid) or {} for tid in ids}
        if any((v.get("iteration") or 0) >= 2 for v in view.values()) or time.time() > deadline:
            break
        time.sleep(1)
    note("mid_run", iterations={t: v.get("iteration") for t, v in view.items()},
         versions={t: v.get("version") for t, v in view.items()})

    # ---------- failure ----------
    if SCENARIO == "S2":
        last = {t: v.get("version") for t, v in view.items()}
        deadline = time.time() + 300
        hit = None
        while hit is None and time.time() < deadline:
            for tid in ids:
                v = task("us-east-1", tid) or {}
                if v.get("status") == "RUNNING" and (v.get("version") or 0) > (last.get(tid) or 0):
                    hit = (tid, v)
                    break
                last[tid] = v.get("version")
            else:
                time.sleep(0.25)
        assert hit, "no checkpoint seen within 300 s"
        seen = time.time()
        slow_a(FREEZE_MS)
        note("checkpoint_seen", task=hit[0], version=hit[1]["version"], iteration=hit[1]["iteration"],
             frozenAfterMs=int((time.time() - seen) * 1000))
        t_fail = time.time()
        script("fail_region.sh", "A")
        note("a_failed", secondsAfterCheckpoint=round(time.time() - seen, 2),
             iterations={t: (task("us-east-1", t) or {}).get("iteration") for t in ids})
    else:
        t_fail = time.time()
        script("slow_region.sh", "A", S3_SLOW_MS, S3_WAIT_S)
        note("a_failed", slowMs=int(S3_SLOW_MS), slowSeconds=int(S3_WAIT_S),
             iterations={t: (task("us-east-1", t) or {}).get("iteration") for t in ids})
    script("start_standby.sh", "B")

    # ---------- wait for B to finish everything (read B's replica) ----------
    deadline = time.time() + 1200
    while True:
        view = {tid: task("us-west-2", tid) for tid in ids}
        if all(v and v["status"] in ("DONE", "FAILED") for v in view.values()) or time.time() > deadline:
            break
        time.sleep(5)
    note("finished" if time.time() <= deadline else "timeout", tasks=view,
         takenOver=sum(1 for v in view.values() if v and v["ownerRegion"] == "us-west-2"),
         failStartedAt=t_fail)
    time.sleep(5)  # a few more samples after the last write, for replication
finally:
    stop.set()
    if touched:
        for letter in ("A", "B"):
            try:
                script("restore_region.sh", letter)
            except Exception as e:
                note(f"restore_{letter}_failed", error=str(e))
    note("restored" if touched else "nothing_changed", aDesired=desired("us-east-1"),
         bDesired=desired("us-west-2"))
