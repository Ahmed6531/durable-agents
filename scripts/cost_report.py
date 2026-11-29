"""Cost section numbers (T54, Kamel): project spend from Cost Explorer, measured unit rates,
cost per setup per hour, and cost per task for a list of runs.

    python -m scripts.cost_report --start 2026-11-20 --end 2026-11-28 \
        --out docs/cost-data/cost-2026-11-27.json [--runs docs/cost-data/runs.json]

Every number in docs/report-infrastructure-cost.md comes from the saved JSON this writes.

Method:
- Cost Explorer `get_cost_and_usage`, record type Usage (gross, before credits), grouped by
  service and usage type, daily. Cost Explorer lags up to a day, so the last day is partial.
- The `project` tag is not activated for cost allocation, so lines that are not this project
  are excluded by usage type (--exclude; defaults are the two found on Nov 26).
- Unit rate = billed cost / billed quantity for the ALB, LCU, t3.small, public IPv4 and EBS lines.
- Cost per setup per hour = always-on part (2 ALBs with LCU + their 4 public IPs) plus the
  running instances (each: t3.small + 1 public IP + an 8 GB gp3 disk).
- Cost per task (with --runs) = setup cost per hour x run duration / tasks in the run, plus,
  for cold-standby setups, region B's instance for the minutes it ran (bUpMinutes).
  Per-request services (DynamoDB, SQS, Lambda, the stub model) are below a cent per run and
  are reported separately as the period total, not per task.

Each run in --runs is {"runId", "setup", "start", "end", "tasks", "bUpMinutes" (optional)}
with ISO UTC times; start = clean start or submission, end = region A healthy again.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone

DEFAULT_EXCLUDE = ["USW2-BoxUsage:t3.micro", "EUW2-EBS:VolumeUsage.gp3"]
# Instances per setup (A runs a_desired = 2 since #98; B is warm only in setup C).
TOPOLOGY = {"A": {"A": 2, "B": 0}, "B": {"A": 2, "B": 0}, "C": {"A": 2, "B": 1}, "night": {"A": 0, "B": 0},
            "A4": {"A": 4, "B": 0}}  # A4: the grid's setup A batch (4 tickets need 4 workers)
DISK_GB = 8
HOURS_PER_MONTH = 730


def fetch(ce, start, end):
    """Daily cost and quantity per (service, usage type)."""
    rows, token = [], None
    while True:
        kw = dict(TimePeriod={"Start": start, "End": end}, Granularity="DAILY",
                  Metrics=["UnblendedCost", "UsageQuantity"],
                  Filter={"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Usage"]}},
                  GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"},
                           {"Type": "DIMENSION", "Key": "USAGE_TYPE"}])
        if token:
            kw["NextPageToken"] = token
        r = ce.get_cost_and_usage(**kw)
        for day in r["ResultsByTime"]:
            for g in day["Groups"]:
                rows.append({"day": day["TimePeriod"]["Start"], "service": g["Keys"][0],
                             "usageType": g["Keys"][1],
                             "cost": float(g["Metrics"]["UnblendedCost"]["Amount"]),
                             "quantity": float(g["Metrics"]["UsageQuantity"]["Amount"]),
                             "unit": g["Metrics"]["UsageQuantity"]["Unit"],
                             "estimated": day.get("Estimated", False)})
        token = r.get("NextPageToken")
        if not token:
            return rows


def rate(rows, match):
    cost = sum(r["cost"] for r in rows if match(r["usageType"]))
    qty = sum(r["quantity"] for r in rows if match(r["usageType"]))
    return {"cost": round(cost, 4), "quantity": round(qty, 3), "rate": (cost / qty) if qty else None}


def summarize(rows, exclude):
    excluded = [r for r in rows if r["usageType"] in exclude]
    rows = [r for r in rows if r["usageType"] not in exclude]
    by_service, by_day = defaultdict(float), defaultdict(float)
    for r in rows:
        by_service[r["service"]] += r["cost"]
        by_day[r["day"]] += r["cost"]
    alb = rate(rows, lambda u: u.endswith("LoadBalancerUsage"))
    lcu = rate(rows, lambda u: u.endswith("LCUUsage"))
    ec2 = rate(rows, lambda u: u.endswith("BoxUsage:t3.small"))
    ip = rate(rows, lambda u: u.endswith("PublicIPv4:InUseAddress"))
    ebs = rate(rows, lambda u: u.endswith("EBS:VolumeUsage.gp3"))
    lcu_per_alb_hour = lcu["cost"] / alb["quantity"] if alb["quantity"] else 0.0
    always_on = 2 * (alb["rate"] + lcu_per_alb_hour) + 4 * ip["rate"]
    per_instance = ec2["rate"] + ip["rate"] + DISK_GB * ebs["rate"] / HOURS_PER_MONTH
    per_setup = {}
    for name, t in TOPOLOGY.items():
        h = always_on + (t["A"] + t["B"]) * per_instance
        per_setup[name] = {"instances": t, "usdPerHour": round(h, 4), "usdPerDay": round(24 * h, 2)}
    return {
        "total": round(sum(by_service.values()), 2),
        "byService": {k: round(v, 3) for k, v in sorted(by_service.items(), key=lambda x: -x[1]) if v >= 0.005},
        "byDay": {k: round(v, 3) for k, v in sorted(by_day.items())},
        "excluded": {"usageTypes": sorted({r["usageType"] for r in excluded}),
                     "cost": round(sum(r["cost"] for r in excluded), 3)},
        "unitRates": {"albHour": alb, "lcu": lcu, "lcuPerAlbHour": round(lcu_per_alb_hour, 5),
                      "t3smallHour": ec2, "publicIpv4Hour": ip, "ebsGp3GbMonth": ebs},
        "alwaysOnUsdPerHour": round(always_on, 4),
        "perInstanceUsdPerHour": round(per_instance, 4),
        "perSetup": per_setup,
    }


def per_task(runs, summary):
    out = []
    for run in runs:
        t0 = datetime.fromisoformat(run["start"].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(run["end"].replace("Z", "+00:00"))
        hours = (t1 - t0).total_seconds() / 3600
        cost = summary["perSetup"][run["setup"]]["usdPerHour"] * hours
        cost += summary["perInstanceUsdPerHour"] * run.get("bUpMinutes", 0) / 60
        out.append({"runId": run["runId"], "setup": run["setup"], "minutes": round(hours * 60, 1),
                    "tasks": run["tasks"], "runUsd": round(cost, 4),
                    "perTaskUsd": round(cost / run["tasks"], 5)})
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", required=True, help="first day, YYYY-MM-DD")
    p.add_argument("--end", required=True, help="day after the last, YYYY-MM-DD (exclusive)")
    p.add_argument("--out", required=True, help="JSON file to write")
    p.add_argument("--runs", help="JSON list of runs for cost per task")
    p.add_argument("--exclude", nargs="*", default=DEFAULT_EXCLUDE, help="usage types that are not this project")
    a = p.parse_args(argv)
    import boto3
    rows = fetch(boto3.client("ce", region_name="us-east-1"), a.start, a.end)
    s = summarize(rows, set(a.exclude))
    result = {"generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "period": {"start": a.start, "endExclusive": a.end,
                         "estimatedDays": sorted({r["day"] for r in rows if r["estimated"]}),
                         "note": "Cost Explorer marks the current month as estimated until it closes, "
                                 "and lags up to a day, so the last day is partial"},
              "source": "Cost Explorer get_cost_and_usage, RECORD_TYPE=Usage, gross before credits",
              **s}
    if a.runs:
        result["runs"] = per_task(json.load(open(a.runs)), s)
    with open(a.out, "w") as f:
        json.dump(result, f, indent=1)
    print(f"total ${s['total']} | setup A/B ${s['perSetup']['A']['usdPerHour']}/h, "
          f"C ${s['perSetup']['C']['usdPerHour']}/h, night ${s['perSetup']['night']['usdPerHour']}/h -> {a.out}")
    for r in result.get("runs", []):
        print(f"  {r['runId']}: setup {r['setup']}, {r['minutes']} min, {r['tasks']} tasks, "
              f"${r['runUsd']} per run, ${r['perTaskUsd']} per task")
    return 0


if __name__ == "__main__":
    sys.exit(main())
