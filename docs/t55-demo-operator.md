# Dashboard operator card — two demonstrations

The demo is scheduled for 18:30 Lebanon time on 29 November 2026. Ahmed will announce the reference UTC time for each run. The dashboard is read-only; Kamel controls failures and restoration, Ahmed submits tickets, Ram records, and Mazen watches logs.

## Before the demonstrations

1. Ask Ahmed for the **run ID and all five accepted full task IDs** (or the runner's `task-manifest.json` / `client-events.jsonl`) as soon as they are available, plus each reference UTC time. A run prefix alone is not enough to discover tasks in this dashboard. Do not guess IDs or reuse the prior run's list.
2. From the original repository, start the dashboard in a terminal:

   ```sh
   cd ~/Desktop/durable-agents
   python3 dashboard/serve.py --api http://durable-agents.click --port 8080
   ```

   Open **http://127.0.0.1:8080** on the same Mac. The printed loopback URL matters. Select **Live · HTTP API**, set **Every second**, and paste the five task IDs or load the manifest. Choose **Refresh now**. The server only proxies fixed GET routes.
3. Check the **HTTP API** badge, responding region A, application version, worker and recovery health. Region B is displayed as unknown unless it independently responds; a provisioned standby is not proof of health. Ensure exactly five intended IDs appear. Global counts and the outbox are not scoped to the list.
4. In a second terminal, once Ahmed gives the exact run ID, start a **new** independent external probe before the failure. Replace `RUN_ID_FROM_AHMED` with that run's actual ID:

   ```sh
   cd ~/Desktop/durable-agents
   mkdir -p results/demo-observations
   RUN_ID=RUN_ID_FROM_AHMED
   python3 -m experiments.probe --url http://durable-agents.click --interval 1 --timeout 2 --duration 1800 --run-id "$RUN_ID" --output "results/demo-observations/${RUN_ID}-$(date -u +%Y%m%dT%H%M%SZ)-external.csv"
   ```

   Keep the probe terminal running through restoration; stop with Control-C once coverage is sufficient. It flushes each sample and never overwrites an existing file. Use a fresh command and filename for the second run. Load the saved CSV under **External probe observations**; one file is one client stream, and sampling gaps remain gaps. A newly recorded demo will not have a source-hash-matched T53 failover number until processed by the team's calculator.

## During each run

- Seven minutes before reference time the team performs its independent crash test; three minutes before, Kamel sets slowdown; two minutes before, Ahmed submits. At reference time show all five actual task rows RUNNING in A and tell Ahmed if the list or states do not match.
- After Kamel triggers failure at reference +30 seconds, show the responding region, browser-session region timeline and task owners/status. A transient outage or stale value is labeled; do not describe a dashboard refresh as an external-probe failover measurement. Recovery is unknown unless supported by the team's event/calculator evidence; a scanner reporting healthy is not itself a task resume.
- When B completes the five, show task statuses and outcomes. DONE is not a correctness check. Ask Ahmed/Ram for the expected-outcome checker result and Kamel/Ram for the audit. The dashboard's visible outbox duplicate-key count is a global surviving-row observation, not proof of physical exactly-once execution.
- For the report context, open **A/B/C results**; it shows the saved final snapshot, its omitted slots, task totals, cost assumptions, measurement coverage and charts. These are historical grid results, not measurements of the live demo.
- Before run two, save the first probe CSV and record the IDs, reference time and screenshots. Replace **all five** IDs with run two's actual list or manifest and press **Refresh now**. The dashboard clears the old task scope, region timeline and loaded probe; the saved CSV stays on disk. Start a new independent probe with the new run ID and filename. Check the rows before failure.

## Offline fallback

If live service or connectivity is unavailable, keep the evidence you have and start a separate terminal:

```sh
cd ~/Desktop/durable-agents
python3 dashboard/serve.py --api http://127.0.0.1:1 --port 8081
```

Open **http://127.0.0.1:8081**, select **Recorded S1 replay**, and use Play/Pause, Restart, speed and event navigation. This is the genuine historical `c-s1-r4` replay, explicitly labeled recorded; it needs neither AWS credentials nor Internet. It has five observed A→B resumes and terminal checker outcomes, but no historical external probe, so probe-defined failover is unavailable. Return to the live tab only when connectivity returns and re-enter the current demo's actual IDs. Never present replay as live.

## Speaking guide

- Before: “These are the five accepted demo tasks. A is the responding region; the other region's deep health is not directly observed here.”
- During: “The route and task ownership are separate. The timeline records what this browser observed; the independent probe records discrete health requests.”
- After: “These tasks show DONE in B. Correctness and duplicate-execution conclusions require the team's checker and audit; the outbox display is a snapshot.”
- Fallback: “This is a recorded prior S1 run, not the live demonstration. Its exact probe failover is unavailable.”

Preserve the two probe CSVs, Ahmed's accepted-ID manifests, reference/failure/restore event timestamps, screenshots or recording, and the team's outcome and audit results under distinct run IDs. Do not reset or tear down anything from the dashboard.
