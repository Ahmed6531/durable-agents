#!/usr/bin/env bash
# Usage: scripts/create_issues.sh   (needs `gh auth login` and to be run inside the repo)
set -euo pipefail
for l in P0 P1 P2 infra service agent state tools experiments dashboard docs presentation feature bug risk contract-change spike blocked needs-review integration-checkpoint risk-replication risk-duplicate risk-lease risk-queue risk-split-brain; do
  gh label create "$l" --force >/dev/null 2>&1 || true
done
python3 - <<'P'
import csv,subprocess
for r in csv.DictReader(open('docs/backlog.csv')):
    body=f"Owner: {r['owner']}\nPriority: {r['priority']}\nDepends on: {r['depends_on']}\nEstimate: {r['est_h']} h\nDay: {r['day']}\n\nDefinition of done: see docs/10-Day-Execution-Plan.md"
    subprocess.run(['gh','issue','create','--title',f"{r['id']} {r['task']}",'--body',body,'--label',r['priority']],check=True)
P
