# 10-Day Execution Plan: Multi-Region Durable AI Agents on AWS

Nov 20, 2026 · @Ahmed Faleh

## Plan at a glance

The plan puts a thin end-to-end version on AWS by Day 3, a working failover with resume by Day 5, a core freeze at the end of Day 7, experiments on Days 7 and 8, and the report, demo and submission on Days 9 and 10. CloudPilot is excluded.

### Assumptions to confirm on Day 1

- [ ] **Day 10 is the submission and presentation day.** Not confirmed. If the deadline is earlier, drop Days 8 and 9 buffer first.
- [ ] **About 5 focused hours per person per day,** plus a 15-minute standup. If the team has less, cut P1 and P2 tasks, never the critical path.
- [ ] **One shared AWS account hosts the deployment.** Five separate $100 accounts cannot share one stack. Whether credits can be pooled across accounts is not verified; Kamel checks on Day 1 and the team decides which account is used.
- [ ] **Region pair: us-east-1 (A) and us-west-2 (B) by default,** subject to the Day 1 Bedrock check. Route 53 health-check metrics live in us-east-1, which is why it is the default for A.
- [ ] **Stack: Python 3.11 and boto3 everywhere, FastAPI for the service API, Terraform for infrastructure, no Docker.** Instance user data installs the service from a zip in S3 and runs it under systemd. Reason: fewer moving parts to debug. If the team already knows CDK better, pick CDK on Day 1 and do not change later.
- [ ] **Stub model for almost all experiment runs;** Bedrock for the demo and a small sample of runs.
- [ ] **A domain name for Route 53 failover.** Failover records need a hosted zone. Kamel uses an existing domain or registers a cheap one on Day 1.

### Scope

- **P0 (must work):** two regions, ALB plus Auto Scaling plus EC2 in each, Global Table, checkpoints, intent and effect records, leases, recovery job, Route 53 failover, payment tool Lambdas, failure injector, probe client, experiment runner, setups A, B and C under scenario S1, plus S0 crash points and S2.
- **P1 (if on schedule):** S3 (slow then dead), more runs per cell, dashboard polish, an AMI to speed up instance boot.
- **Stretch:** setup D (strong consistency).
- **Excluded:** CloudPilot (policy gate, approvals, red-team tests, AI recovery agent).

### Critical path

1. Contracts signed off (Day 1).
2. Infrastructure in region A and the app artifact deploying to it (Day 2).
3. Thin end-to-end version in region A (Day 3).
4. Region B, Route 53 failover and the recovery job (Day 4).
5. Resume after failover proven at least once (Day 5).
6. Experiment modes and automation ready (Day 6).
7. Core freeze, then experiment runs (Days 7 and 8).
8. Report, demo, submission (Days 9 and 10).

Work that runs in parallel to this chain: the payment Lambdas and dataset, the failure injector, the probe client and dashboard, the experiment runner, and the report skeleton.

### Daily rhythm

- **15-minute standup, same time every day.** Each person says what was verified done, what is next, and what blocks them.
- **10-minute end-of-day update:** the board is current, and the deploy state (what is running in AWS) is posted in the team chat.
- **Integration checkpoints (60 to 90 minutes, everyone together):** Days 3, 4, 5, 7 and 9.
- **Buffer:** each day keeps about 20 percent of time free for AWS debugging. Day 5 afternoon and Day 8 afternoon are larger buffers.

### Rules

- **Interfaces first.** Nobody builds against an interface that is not in the contracts file. A contract change needs a pull request approved by both sides.
- **One person applies Terraform (Kamel).** Everyone else proposes infrastructure changes by pull request. This avoids state conflicts.
- **Started is not done.** A task moves to Done only with evidence in its issue (a log, command output or screenshot) and a check by someone other than the owner.
- **Time-box AWS debugging.** If you are stuck for 45 minutes, say so in the chat immediately.
- **Cost hygiene.** Budget alerts are on from Day 1. Region B runs at its standby size and everything is stopped at the end of each day unless an experiment run is going.
- **Core freeze at the end of Day 7.** After that, bug fixes only.

### How to read the daily plan

Each person's line lists the steps in order, then **Deliver** (the exact output) and **Done when** (how it is verified). Hours are focused working hours and are estimates, not promises.

## Roadmap, Days 1 to 3

### Day 1: Agree the contracts and prepare the ground

**Objective:** every interface is written down and approved, the shared AWS account and the region and model choices are settled, and region A's network exists.

- **Ahmed (about 5 h).** Steps: (1) create the GitHub repo with folders /agent, /state, /service, /tools, /infra, /experiments, /dashboard, /docs, a Makefile with empty targets and a README; (2) draft docs/contracts.md from Section C of this plan; (3) run the contracts meeting, settle disagreements, merge by pull request; (4) request Bedrock model access in both regions, invoke it once from the CLI in each, and record model ID, latency and token counts in docs/bedrock.md (do this early, access approval may take time); (5) write the `call_model()` interface and its stub mode (random policy derived from seed, taskId and iteration, so a resumed iteration picks the same action) with the Action and Final types. **Deliver:** contracts.md merged, bedrock.md, stub `call_model()`. **Done when:** the four others approved the contracts pull request, and running the stub demo twice with the same seed prints the same action sequence.
- **Kamel (about 5 h).** Steps: (1) with the team, pick the shared account, create an IAM user or role for each of the five, turn on MFA for admin; (2) set Budgets alerts at $20, $50 and $80 and check whether credits can be pooled; (3) get the domain and Route 53 hosted zone; (4) write the Terraform skeleton with remote state in an S3 bucket in a third region, plus provider aliases for A and B; (5) apply a VPC in each region with public subnets in two availability zones (no NAT gateway, to avoid its cost; instances get public IPs, or add VPC endpoints for DynamoDB, SQS, SSM and Bedrock), route tables and security groups. **Deliver:** account access for all five, budget alerts, hosted zone, infra/ with the network applied in A and B. **Done when:** `terraform plan` shows no changes in both regions, and each teammate's `aws sts get-caller-identity` works.
- **Mazen (about 5 h).** Steps: (1) read the contracts draft; (2) build the FastAPI service skeleton with /health, POST /tasks, GET /tasks/{id} and GET /status on an in-memory store; (3) put the queue behind a `Queue` class with a local implementation (SQS version comes on Day 2); (4) draft the systemd unit and `bootstrap.sh` for instance user data (install Python, download the zip from S3, install dependencies, start the service); (5) write `make package` to build the zip. **Deliver:** service running locally, bootstrap draft. **Done when:** `curl localhost:8000/health` returns 200, and a created task reaches DONE through a placeholder worker.
- **Ram (about 5 h).** Steps: (1) write the DynamoDB item design (keys, item types, attributes, conditional-write rules) into the contracts; (2) define the `StateStore` interface; (3) implement an in-memory version with unit tests for intent conflicts, version conflicts and lease claim and expiry; (4) start the DynamoDB version with conditional expressions, tested against DynamoDB Local. **Deliver:** state/store.py, in-memory implementation, tests. **Done when:** pytest passes and Ahmed can import `StateStore` and call every method.
- **Mohamed (about 5 h).** Steps: (1) write docs/metrics.md with the exact definition of each metric and the events it is computed from; (2) define the event log schema and a shared `events.py` helper (`log_event(...)`); (3) write the probe client, which calls /health every second and logs timestamp, status and the region reported in the response; (4) define the experiment config format (YAML for scenarios and setups). **Deliver:** metrics.md, events.py, probe.py. **Done when:** the probe runs against Mazen's local service and writes a CSV, and all five have signed off the metric definitions.

**Dependencies:** everyone depends on the contracts meeting. Kamel's account access blocks all AWS work, so it comes first. Ram, Mazen and Mohamed work from the draft until the contracts are merged.

**Integration point:** the contracts meeting (90 minutes, early in the day). Nothing is built against an interface that is not merged.

**Buffer and risk today:** Bedrock access may be slow to approve (request it first). If the domain or hosted zone is delayed, continue and fix before Day 4.

### Day 2: Region A infrastructure and the local agent loop

**Objective:** region A runs the hello-world service on EC2 behind an ALB and Auto Scaling group, the tables and queues exist, and the agent loop completes tickets locally with the stub model, fake tools and the in-memory state.

- **Kamel (about 6 h, the busiest person today).** Steps: (1) Global Table `agent_state` (on-demand, streams enabled, with a global secondary index on status) in A with a replica in B, plus the events table; (2) SQS queue and dead-letter queue in both regions; (3) SSM parameters for the crash point and a slow-down delay in both regions; (4) one S3 artifact bucket per region; (5) IAM instance profile (DynamoDB, SQS, SSM read, Lambda invoke, Bedrock invoke, logs, artifact bucket read); (6) launch template, Auto Scaling group (min 1, max 2), ALB, target group with health path /health in region A, with a public IP assigned in the launch template. **Deliver:** the Terraform for all of it. **Done when:** `curl http://<ALB DNS>/health` returns 200 from an instance, the replica in B shows ACTIVE in the CLI or console, and `terraform plan` is clean.
- **Mazen (about 5 h).** Steps: (1) implement the SQS version of `Queue` (send, long-poll receive, delete, visibility timeout); (2) `make upload` to push the zip to S3; (3) as soon as the network and instance profile exist, launch one throwaway instance in A by hand to debug `bootstrap.sh` early; (4) once Kamel's Auto Scaling group is up, replace its instances with an instance refresh. **Deliver:** a working bootstrap and artifact pipeline. **Done when:** a fresh instance boots, installs, and passes the ALB health check without manual steps (verified with Kamel).
- **Ram (about 5 h).** Steps: (1) finish the DynamoDB `StateStore` (intent, effect, checkpoint, lease, recovery query on the status index for RUNNING tasks with an expired lease); (2) run the same test suite against both the in-memory and DynamoDB versions; (3) write `replication_lag_probe.py` (write a marker in A, poll B, record milliseconds), to run once Kamel's table exists; (4) run the suite against the real table in A. **Deliver:** state/dynamo\_store.py, shared tests, probe script. **Done when:** the same conformance tests pass on both implementations, including against the real table.
- **Ahmed (about 5 h).** Steps: (1) dataset v0, 20 payment tickets with expected outcomes (refund within limit, refund above limit, failed payment, dispute, status question); (2) `run_iteration` against the `StateStore` interface with the stub model and fake in-process tools behind a `ToolClient` interface; (3) write the four payment Lambda handlers (lookup\_payment, check\_refund\_policy, issue\_refund, notify\_customer) with the outbox conditional write, keyed taskId#iteration#tool and never derived from model-chosen arguments, tested locally; (4) add crash-hook calls at the four points and log events with Mohamed's helper. **Deliver:** agent/loop.py, dataset, tool handlers. **Done when:** all 20 tickets reach DONE locally with the expected outcome, each iteration shows intent, tool and checkpoint in the event log, and a crash at each of the four points followed by a rerun resumes with no second outbox record.
- **Mohamed (about 5 h).** Steps: (1) dashboard v0 as a static page reading /status and /tasks from a configurable base URL (mock data first); (2) experiment runner skeleton `run_experiment.py --scenario S1 --setup B --runs 1` (submit tickets, start probe, call the failure script, wait, collect, write CSV); (3) metrics script that computes every metric from the event files. **Deliver:** dashboard v0, runner, metrics script. **Done when:** the metrics script gives the right numbers on two hand-made event files that were checked by hand.

**Dependencies:** Kamel's infrastructure blocks Mazen's AWS test and Ram's real-table test. Ahmed needs Ram's in-memory store and Mohamed's event helper (both from Day 1). Kamel needs Mazen's bootstrap for the launch template.

**Integration point (last 30 minutes):** Kamel and Mazen get the service behind the ALB. Ahmed and Ram run the agent loop from a laptop against the real table in A.

**Buffer and risk today:** Kamel's day is the likely overrun. If the Auto Scaling group is not up by evening, Mazen debugs on the hand-launched instance and the ASG moves to the first hour of Day 3.

### Day 3: Thin end-to-end version in region A (Integration checkpoint 1)

**Objective:** a ticket posted to the ALB is processed by the agent on EC2, calls the payment Lambdas, writes checkpoints to the Global Table, reaches DONE and appears on the dashboard.

- **Kamel (about 5 h).** Steps: (1) Terraform for the four payment Lambdas, their IAM roles and log groups in A and B (using the zips Ahmed's `make package-tools` produces); (2) apply the region B network, ALB and Auto Scaling group with desired capacity 0 (cold standby); (3) set up CloudWatch log groups for the service. **Deliver:** Lambdas deployed in both regions, region B stack defined. **Done when:** invoking issue\_refund from the CLI returns the contracted JSON, and invoking it again with the same key returns replayed = true.
- **Mazen (about 5 h).** Steps: (1) deploy service v1 to A with the real SQS queue, DynamoDB store and Lambda tool client; (2) add GET /status (region, instance ID, task counts) and GET /outbox; (3) `make deploy-app` that uploads the zip and refreshes instances. **Deliver:** the service running in A. **Done when:** a POST /tasks through the ALB ends with the task DONE.
- **Ram (about 5 h).** Steps: (1) wire the DynamoDB store into the service; (2) add lease claim before processing and lease renewal each iteration, and check the lease owner before every tool call; (3) make checkpoint writes conditional on the version number; (4) run the replication lag probe 20 times and record median and maximum in docs/replication.md as measurements, not guarantees. **Deliver:** lease and version logic in the service, replication.md. **Done when:** two workers started on the same task against the real table result in exactly one of them proceeding.
- **Ahmed (about 5 h).** Steps: (1) deploy the payment Lambdas with Kamel's Terraform; (2) implement the Lambda `ToolClient` with retries; (3) test the Bedrock mode of `call_model()` from an instance using its instance role; (4) run 10 tickets end to end on AWS with the stub and 3 with Bedrock; (5) fix what breaks. **Deliver:** tools deployed, 13 logged runs. **Done when:** 10 of 10 stub tickets reach DONE with the expected outcome (checked by hand against the dataset) and exactly one outbox record exists per refund; Bedrock failures, if any, are understood and logged.
- **Mohamed (about 5 h).** Steps: (1) point the dashboard and the probe at the ALB; (2) show tasks, current step, active region and outbox counts; (3) run the probe for 10 minutes continuously; (4) run the experiment runner against region A once (setup B, no failure, 5 tickets) to prove the data pipeline. **Deliver:** live dashboard, one results CSV from AWS. **Done when:** the dashboard shows tickets completing live and the CSV contains the expected events.

**Dependencies:** Mazen's deployment needs Kamel's Lambdas and Ahmed's tool client. Ahmed's AWS runs need Mazen's deployment. Mohamed's AWS run needs all of the above.

**Integration point (Checkpoint 1, 90 minutes, late in the day):** one live ticket end to end with all five watching. Every defect found becomes an issue with an owner before the meeting ends.

**Go or no-go:** if the end-to-end run is not working by the end of Day 3, Day 4 morning is reserved for fixing it, region B Route 53 work slips by half a day, and dashboard polish is cut.

## Roadmap, Days 4 to 6

### Day 4: Region B, DNS failover and the first failure

**Objective:** region B is a working cold standby, Route 53 fails over between the two ALBs, and the first failure test (S0, a crash at one point) recovers correctly in region A.

- **Kamel (about 6 h).** Steps: (1) finish region B (ALB, target group, ASG at 0, same Lambdas, SQS, SSM); (2) Route 53 failover records with a health check per ALB, using the shortest check interval and failure threshold the console offers (read the real values and the price from the console before relying on them, they are not assumed here); (3) write `fail_region.sh A` (ASG to 0 plus a security group block) and `restore_region.sh A`; (4) write `start_standby.sh B` (ASG desired 1). **Deliver:** Terraform and scripts. **Done when:** curling the domain returns region A, and after running fail\_region the domain returns region B within the measured time (write the measured time down, do not assume it).
- **Mazen (about 5 h).** Steps: (1) implement the recovery job in the service: every 30 seconds query the status index for RUNNING tasks with an expired lease (no full table scan), claim the lease and re-enqueue the next iteration; (2) have a worker in B detect tasks owned by A through the replicated table; (3) add a startup recovery scan so a freshly booted standby recovers immediately; (4) add GET /region-health for the probe. **Deliver:** recovery job v1. **Done when:** killing the worker process mid-task on A causes the same region's recovery to finish the task without a second outbox record.
- **Ram (about 5 h).** Steps: (1) add the owner-region field and a lease with expiry to the item design; (2) write the failover rules: B may take a task only when the lease is expired plus a safety margin; (3) have the recovery claim use a conditional write and record the claim version; (4) write a test that simulates stale replication, where B sees a checkpoint one version behind. **Deliver:** lease and claim logic, the stale-read test. **Done when:** the stale-read test shows B redoing one iteration, never skipping one, and the outcome is documented.
- **Ahmed (about 5 h).** Steps: (1) implement the SSM crash-point reader (read the flag at each of the four points, cache for 5 seconds); (2) write `crash_test.py` that sets the flag, submits one ticket, waits for recovery and verifies the three questions: finished once, no duplicate outbox record, history is complete; (3) run it for the three points that matter (before\_intent, after\_tool, before\_checkpoint) in region A; (4) fix the bugs it finds. **Deliver:** crash hooks, crash\_test.py, three passing runs. **Done when:** all three crash points give exactly one outbox record and a complete history, three runs each.
- **Mohamed (about 5 h).** Steps: (1) build the experiment runner for S0 and S1 including failure injection through the scripts; (2) add a region-switch timeline to the dashboard (which region answers, when it changed); (3) add the duplicate-execution counter, computed from the outbox rows grouped by key; (4) run S0 once and keep the output. **Deliver:** runner for S0 and S1, the timeline view. **Done when:** an S0 run produces a CSV with failover time left blank and duplicates equal to 0.

**Dependencies:** Mazen's recovery job needs Ram's lease logic (agree the claim function signature in the morning). Mohamed's S1 runner needs Kamel's failure scripts. Ahmed's crash test needs the recovery job.

**Integration point (Checkpoint 2, 60 minutes, mid-afternoon):** Mazen, Ram and Ahmed show a crash and recovery in A with the dashboard open. Kamel shows DNS switching.

**Buffer and risk today:** the real risk is the cross-region claim. Do not try to be clever: use the lease with a margin, record what happens and move on to the next day's test.

### Day 5: Full cross-region failover, setups A and B

**Objective:** the full S1 failure works. Region A is stopped mid-task, region B starts, and every in-flight task finishes without a duplicate. Setup A (no checkpointing) exists for comparison.

- **Kamel (about 5 h).** Steps: (1) make the standby start automatic or one command (`start_standby.sh`), and record how long an instance takes from launch to a healthy ALB target; (2) check the Auto Scaling health check grace period; (3) examine what happens to the SQS queue in A when A dies (the messages are stuck); document it and agree with Ram and Mazen how in-flight tasks are rediscovered (from the table, not from the queue). **Deliver:** standby start script, boot time measurement, docs/queue-recovery.md. **Done when:** start\_standby takes B from 0 to a healthy target and the time is recorded across 3 tries.
- **Mazen (about 5 h).** Steps: (1) make the recovery job rebuild the work list from the table, not from SQS (query the status index for RUNNING tasks), and enqueue into B's own queue; (2) add the setup switch (`SETUP=A` disables checkpoint writes and resumes from iteration 0); (3) the task submission path keeps working on whichever region answers. **Deliver:** table-driven recovery, setup switch. **Done when:** after A is stopped with 5 tasks in flight, B completes all 5.
- **Ram (about 5 h).** Steps: (1) run S1 with 5 tasks and review the table by hand: every task has exactly one effect record per (task, iteration); (2) investigate any task where an effect record was written in A but not yet replicated when B took over, and write down what it did; (3) implement the mitigation chosen (the margin before takeover; idempotency key passed to the payment Lambda so a repeated call is replayed); (4) re-run. **Deliver:** the cross-region analysis, mitigation, docs/duplicates.md. **Done when:** 5 S1 runs show 0 duplicate outbox records, or each duplicate is explained and counted honestly.
- **Ahmed (about 5 h).** Steps: (1) implement setup A (no checkpoint, no intent) in the loop behind the same interface; (2) dataset v1, 40 tickets including long multi-step ones (6 to 8 iterations) so that failures hit mid-task; (3) run S1 for setups A and B, 3 runs each, with the stub; (4) read the outcomes against the dataset. **Deliver:** setup A, dataset v1, 6 runs. **Done when:** setup B finishes without duplicates, and setup A shows the expected repeated work, both as numbers from the event log.
- **Mohamed (about 5 h).** Steps: (1) compute failover time (the first failed probe to the first successful one from B), recovery time and work lost from the event logs; (2) check the computed values by hand on two runs; (3) show both on the dashboard; (4) begin the results notebook or script that makes tables and charts. **Deliver:** metrics validated, first charts. **Done when:** the numbers from the script match a hand calculation on two runs.

**Dependencies:** Mazen's table-driven recovery is the blocker for everyone's S1 run, so it is the first thing today. Ram's analysis needs real S1 runs.

**Integration point:** run S1 together once at midday as a rehearsal, with everybody watching their part. Fix the findings in the afternoon.

**Buffer and risk today:** if the cross-region duplicate cannot be fully removed, keep the honest result: count it, explain it, and move on. A documented limit is a valid finding.

### Day 6: Setup C, scenarios S2 and S3, and the cost and recovery review

**Objective:** setup C (warm standby) works, S2 and S3 run, and the team has reviewed everything built so far and agreed what is frozen.

- **Kamel (about 5 h).** Steps: (1) configure setup C (ASG min 1 in B, idle worker polling); (2) write `slow_region.sh A` for S3 (add a delay through the SSM slow-down parameter, then stop A after N seconds); (3) track real spend with Cost Explorer and write the cost per setup per hour as measured values, not guesses. **Deliver:** setup C, slow script, cost sheet v1. **Done when:** setup C completes the same S1 run; the failover comparison with B is a result to report, not a condition.
- **Mazen (about 5 h).** Steps: (1) make the worker in B ignore tasks whose lease is still valid (split-brain protection for S3); (2) add a lease renewal heartbeat and make sure a slow worker that wakes up after losing its lease does not call a tool (check the lease before each tool call); (3) add idle polling for the warm standby. **Deliver:** split-brain guard. **Done when:** in an S3 run with A slow, only one region performs each iteration.
- **Ram (about 5 h).** Steps: (1) run S2 (crash right after a checkpoint) 3 times; (2) run S3 3 times; (3) confirm in the table that version numbers never go backward and the lease owner changes only once; (4) record the findings. **Deliver:** S2 and S3 results and notes. **Done when:** every run has been checked in the table and notes written.
- **Ahmed (about 5 h).** Steps: (1) run setup C on S1 3 times; (2) run Bedrock mode once end to end on each setup to make sure real model calls work; (3) prepare the 3-minute demo flow (the exact commands and what the audience sees) and test it; (4) code review session with Mazen's loop code. **Deliver:** setup C runs, demo script v1. **Done when:** the demo runs from start to finish twice without manual fixes.
- **Mohamed (about 5 h).** Steps: (1) extend the runner for S2, S3 and all setups; (2) write the batch script for the full experiment grid (see Day 7); (3) add the cost per task calculation using Kamel's cost sheet; (4) include a summary table on the dashboard. **Deliver:** complete runner and summary table. **Done when:** a dry run of the grid (1 run each) finishes without errors.

**Dependencies:** setup C needs Kamel first. S3 needs the split-brain guard from Mazen. The batch script needs all scenarios.

**Integration point (Checkpoint 3, 90 minutes, end of day):** feature freeze review. The team decides what is in and what is out. Anything not working becomes either a documented limit or is dropped. After this meeting no new features are started.

**Buffer and risk today:** S3 (slow then dead) is the hardest scenario. If it is not stable by the evening it is reported as partial, not forced.

## Roadmap, Days 7 to 10

### Day 7: Full experiment runs

**Objective:** run the full experiment grid and collect every result. No code changes except bug fixes that block a run.

- **Mohamed (about 6 h, lead today).** Steps: (1) launch the batch for setups A, B and C across S1, S2 and S3 with the minimum run counts agreed (5 runs per cell for S1, 3 for S2 and S3; if time runs short, S1 first); (2) check each run's output file as it lands and mark invalid runs (infrastructure errors) with the reason, never silently drop them; (3) keep a run log (run ID, setup, scenario, start time, valid or not). **Deliver:** raw results folder and run log. **Done when:** every planned cell has its runs, or the missing ones are listed with the reason.
- **Kamel (about 5 h).** Steps: (1) run the failure and restore scripts between runs, and verify the starting state before each (A healthy, B at its setup state, queues empty, table clean of test data); (2) watch the account for stuck instances and the spend; (3) take Cost Explorer numbers at the end of the day. **Deliver:** clean state between runs, cost numbers. **Done when:** no run started from a dirty state, and spend is within the budget lines.
- **Mazen (about 5 h).** Steps: (1) on call to fix service bugs, with a time limit of 30 minutes per issue before escalating; (2) check service logs after each batch for errors that did not stop a run but could distort it; (3) prepare the final deployment snapshot (tag the release in Git). **Deliver:** tagged release v1.0. **Done when:** the tag is created and `make deploy-app` from a clean checkout reproduces the service.
- **Ram (about 5 h).** Steps: (1) audit the table after each batch: every task completed once, outbox rows unique per key, lease owners consistent; (2) list the cases where anything unexpected happened; (3) start the correctness section of the report (what held, what did not). **Deliver:** audit notes. **Done when:** each valid run has an audit verdict.
- **Ahmed (about 5 h).** Steps: (1) run the Bedrock end-to-end sample (5 tasks per setup, not the whole grid, to keep cost low); (2) compare action choices between stub and Bedrock on the same tickets; (3) draft the architecture and method sections of the report. **Deliver:** Bedrock sample, draft sections. **Done when:** Bedrock results are logged and the draft sections are in the docs folder.

**Dependencies:** everyone waits on Mohamed's batch. Others do their audits as results arrive.

**Integration point:** a short checkpoint at midday and one at the end of the day to decide which missing cells to rerun on Day 8.

**Buffer and risk today:** infrastructure flakiness will invalidate some runs. That is why Day 8 starts with reruns.

### Day 8: Reruns, analysis and the dashboard

**Objective:** fill the gaps, turn the data into tables and charts, and finish the dashboard.

- **Mohamed (about 6 h).** Steps: (1) rerun missing or invalid cells in the morning; (2) produce the final tables (median, minimum and maximum, count, for each metric, setup and scenario); (3) produce 3 to 4 charts (failover time per setup, work lost, duplicates, cost per task); (4) finish the dashboard with a results page. **Deliver:** results tables, charts, final dashboard. **Done when:** every number in the report comes from a script and a saved file, and a teammate can regenerate the tables with one command.
- **Ram (about 5 h).** Steps: (1) finish the correctness analysis; (2) write the limits section honestly (replication lag measurements, the duplicate window, lease margin, what was not tested); (3) review Mohamed's tables for claims that the data does not support. **Deliver:** correctness and limits sections. **Done when:** every claim has a run or table behind it.
- **Kamel (about 5 h).** Steps: (1) write the cost section from Cost Explorer (total spend, spend per setup, cost per task); (2) write the infrastructure section with the final diagram, regions and resources; (3) write the reproduction steps for infrastructure (`terraform apply`, scripts, order). **Deliver:** cost and infrastructure sections. **Done when:** a teammate follows the steps on a clean checkout without help (dry check by reading, destroy and rebuild only if the budget allows).
- **Mazen (about 5 h).** Steps: (1) write the service and recovery sections; (2) clean the code, remove dead code and dead flags, update the README with install, run and deploy; (3) make sure `make test` passes. **Deliver:** README, clean code, sections. **Done when:** a new person can run the service locally from the README.
- **Ahmed (about 5 h).** Steps: (1) assemble the report from the sections, check consistency across them; (2) update the slide deck to the payments and EC2 design (the old deck is out of date); (3) first rehearsal outline. **Deliver:** report draft v1, updated deck v1. **Done when:** the report has every section, even if rough.

**Dependencies:** charts need all reruns done. The report needs every section writer.

**Integration point (Checkpoint 4, 60 minutes, end of day):** read the report draft together and list the gaps.

**Buffer and risk today:** if the reruns do not fill a cell, report the missing cell as missing.

### Day 9: Freeze, documentation, deck and rehearsal

**Objective:** nothing new is built. The report and slides are final, the demo is rehearsed, and a recorded backup of the demo exists.

- **Ahmed (about 6 h).** Steps: (1) finalize the report; (2) finalize the deck (problem, payments scenario, architecture, loop, failure scenarios, results, limits, what was learned); (3) rehearse the full presentation twice with a timer; (4) record the demo as a backup video. **Deliver:** final report, final deck, backup video. **Done when:** the presentation fits the time limit with the demo included.
- **Kamel (about 5 h).** Steps: (1) check the infrastructure is in the state needed for the demo (A running, B at the chosen standby state) and write the pre-demo checklist; (2) run the demo scripts three times; (3) set a billing alarm and a teardown plan. **Deliver:** pre-demo checklist, teardown script. **Done when:** the demo setup is reproducible with the checklist in 10 minutes.
- **Mazen (about 5 h).** Steps: (1) fix only documented bugs, nothing else; (2) finalize the repo (README, license, structure); (3) rehearse his part of the talk. **Deliver:** final repo state. **Done when:** a clean clone passes the test suite.
- **Ram (about 5 h).** Steps: (1) final check of correctness and limits statements against the data; (2) prepare answers to the likely hard questions (why a Global Table, what about replication lag, why not strong consistency, what happens in split-brain); (3) rehearse. **Deliver:** question and answer sheet. **Done when:** the team has read it and each answer points to a result in the data.
- **Mohamed (about 5 h).** Steps: (1) finalize the dashboard and make it work with saved results as a fallback (static data) in case AWS is not available in the room; (2) put final charts into the deck and report; (3) rehearse. **Deliver:** final dashboard and charts. **Done when:** the dashboard works offline from saved data.

**Dependencies:** the deck needs the final charts first (morning). The rehearsal needs the deck.

**Integration point (Checkpoint 5, 2 hours, afternoon):** one full run of the presentation and the live demo with the team as the audience. Record the issues.

**Buffer and risk today:** this is the only day with no new work, so it absorbs spillover from Day 8.

### Day 10: Final rehearsal, submission and buffer

**Objective:** submit with time to spare, and be ready to present.

- **Everyone (morning).** Run the full rehearsal one more time. Fix wording, not content. Each person verifies their own part of the submission checklist (Section F).
- **Ahmed.** Package the submission (report, deck, repo link, any required files) and submit. **Done when:** the submission is confirmed and a copy is saved offline.
- **Kamel.** Final check of the demo environment, then, after the presentation or submission as required, tear down the unneeded resources. **Done when:** the spend is stopped as agreed.
- **Mazen, Ram, Mohamed.** Remain available for fixes, check the repo tag and the offline dashboard, and prepare the backup laptop with the video and static dashboard.

**Dependencies:** none new. This day is the buffer.

**Integration point:** a short go or no-go meeting at the start of the day.

**Buffer and risk today:** if anything from Days 7 to 9 slipped, it is absorbed here, but only things on the submission checklist.

## A. Prioritized master backlog

Priorities: P0 = the project fails without it, P1 = needed for the full experiment set, P2 = valuable but can be cut. Estimates are in hours of one person and are guesses until Day 3 shows our real speed. Owners: AF Ahmed, KS Kamel, MH Mazen, RH Ram, MI Mohamed.

| ID | Task | Owner | Pri | Depends on | Est (h) | Day |
| --- | --- | --- | --- | --- | --- | --- |
| T01 | Repo, folders, Makefile, README | AF | P0 | none | 1 | 1 |
| T02 | Contracts document (Section C) and approval meeting | AF | P0 | T01 | 3 | 1 |
| T03 | Shared AWS account, IAM users, MFA, budget alerts | KS | P0 | none | 2 | 1 |
| T04 | Domain and Route 53 hosted zone | KS | P0 | T03 | 1 | 1 |
| T05 | Terraform skeleton, remote state, VPC and security groups in A and B | KS | P0 | T03 | 4 | 1 |
| T06 | Bedrock model access in both regions and smoke test | AF | P0 | T03 | 1 | 1 |
| T07 | `call_model()` with stub mode (seeded) | AF | P0 | T02 | 3 | 1 |
| T08 | FastAPI service skeleton (/health, /tasks, /status) | MH | P0 | T02 | 3 | 1 |
| T09 | DynamoDB item design and `StateStore` interface | RH | P0 | T02 | 3 | 1 |
| T10 | In-memory store with conformance tests | RH | P0 | T09 | 3 | 1 |
| T11 | Metrics definitions and event log schema | MI | P0 | T02 | 3 | 1 |
| T12 | Probe client (1 request per second) | MI | P0 | T11 | 2 | 1 |
| T13 | Global Table, events table, SQS and DLQ, SSM parameters, S3 buckets | KS | P0 | T05 | 4 | 2 |
| T14 | IAM instance profile, launch template, ASG, ALB in region A | KS | P0 | T05, T21 | 4 | 2 |
| T15 | SQS-backed `Queue` and `bootstrap.sh` with `make package` and `make upload` | MH | P0 | T08, T13 | 5 | 2 |
| T16 | DynamoDB `StateStore` and conformance tests on the real table | RH | P0 | T10, T13 | 5 | 2 |
| T17 | Dataset v0 (20 tickets) | AF | P0 | T02 | 2 | 2 |
| T18 | `run_iteration` with fake tools and crash hooks | AF | P0 | T07, T10, T11 | 5 | 2 |
| T19 | Four payment Lambda handlers with outbox write | AF | P0 | T09 | 3 | 2 |
| T20 | Dashboard v0 and experiment runner skeleton | MI | P1 | T11 | 5 | 2 |
| T21 | First hand-launched instance to debug bootstrap | MH | P0 | T05, T15 | 1 | 2 |
| T22 | Lambdas in Terraform for A and B | KS | P0 | T19 | 3 | 3 |
| T23 | Region B network, ALB, ASG at 0 | KS | P0 | T05 | 3 | 3 |
| T24 | Service v1 deployed in A with real queue, store, tools | MH | P0 | T14, T15, T16, T22 | 5 | 3 |
| T25 | Lease claim, renewal and version-conditional checkpoint writes | RH | P0 | T16 | 4 | 3 |
| T26 | Replication lag probe and docs/replication.md | RH | P1 | T13 | 2 | 3 |
| T27 | Lambda `ToolClient`, Bedrock mode test from EC2 | AF | P0 | T22, T24 | 3 | 3 |
| T28 | Thin end-to-end run (10 stub tickets, 3 Bedrock) | AF | P0 | T24, T27 | 3 | 3 |
| T29 | Dashboard and probe pointed at the ALB, first CSV from AWS | MI | P1 | T24 | 3 | 3 |
| T30 | Route 53 failover records and health checks | KS | P0 | T04, T23 | 4 | 4 |
| T31 | `fail_region.sh`, `restore_region.sh`, `start_standby.sh` | KS | P0 | T23 | 3 | 4 |
| T32 | Recovery job (scan RUNNING with expired lease) | MH | P0 | T25 | 5 | 4 |
| T33 | Failover rules and stale-read test | RH | P0 | T25 | 4 | 4 |
| T34 | SSM crash-point reader and `crash_test.py` | AF | P0 | T18, T32 | 5 | 4 |
| T35 | Runner for S0 and S1, region-switch timeline, duplicate counter | MI | P1 | T31 | 5 | 4 |
| T36 | Table-driven recovery into region B's queue | MH | P0 | T32 | 4 | 5 |
| T37 | Setup switch and setup A (no checkpoint) | MH / AF | P0 | T32 | 4 | 5 |
| T38 | Dataset v1 (40 tickets, long tasks) | AF | P1 | T17 | 2 | 5 |
| T39 | Cross-region duplicate analysis and mitigation | RH | P0 | T36 | 5 | 5 |
| T40 | Standby boot time measurement and queue recovery document | KS | P1 | T31 | 3 | 5 |
| T41 | Metrics validated by hand on two runs | MI | P0 | T35 | 3 | 5 |
| T42 | Setup C (warm standby) | KS | P1 | T40 | 3 | 6 |
| T43 | Split-brain guard (lease check before every tool call) | MH | P0 | T25, T32 | 4 | 6 |
| T44 | S2 and S3 runs and table audit | RH | P1 | T43 | 4 | 6 |
| T45 | `slow_region.sh` for S3 and cost sheet v1 | KS | P1 | T31 | 3 | 6 |
| T46 | Demo script and Bedrock end-to-end checks | AF | P0 | T36 | 4 | 6 |
| T47 | Full experiment batch script and cost per task | MI | P1 | T35, T45 | 4 | 6 |
| T48 | Experiment runs (the grid) | MI + all | P0 | T42, T43, T47 | 12 | 7 |
| T49 | State reset between runs, spend monitoring | KS | P0 | T48 | 4 | 7 |
| T50 | Audit of table after each batch | RH | P1 | T48 | 4 | 7 |
| T51 | Bedrock sample (5 tasks per setup) | AF | P2 | T46 | 3 | 7 |
| T52 | Release tag v1.0 | MH | P0 | T48 | 1 | 7 |
| T53 | Reruns, final tables and charts | MI | P0 | T48 | 6 | 8 |
| T54 | Report sections (infra, service, correctness and limits, cost) | KS / MH / RH | P0 | T53 | 12 | 8 |
| T55 | Final dashboard with offline fallback | MI | P1 | T53 | 3 | 8 to 9 |
| T56 | README cleanup and `make test` green | MH | P0 | T52 | 3 | 8 |
| T57 | Report assembly and deck update to payments and EC2 design | AF | P0 | T54 | 8 | 8 to 9 |
| T58 | Question and answer sheet | RH | P1 | T54 | 2 | 9 |
| T59 | Demo recording and rehearsals (at least 2) | AF + all | P0 | T46, T57 | 6 | 9 to 10 |
| T60 | Teardown script and billing alarm | KS | P1 | T49 | 2 | 9 |
| T61 | Submission package and upload | AF | P0 | T57, T56 | 2 | 10 |
| T62 | Stretch: setup D (multi-region strong consistency) | RH | P2 | T48 | 10 | not planned |

**Critical path.** T02 contracts, then T05 network, T13 tables and queues, T14 ASG and ALB, T24 service v1, T28 thin end-to-end (Day 3), T32 recovery job, T36 table-driven recovery, T43 split-brain guard, T48 the experiment grid (Day 7), T53 tables, T57 report, T61 submission. A one-day slip on any of these moves the deadline unless a P1 or P2 task is cut.

**Parallel work.** Days 1 to 3 run five tracks at once: infrastructure (KS), service (MH), state (RH), agent (AF) and measurement (MI). They meet only at the integration checkpoints.

**Cut order if we fall behind:** T62 first, then T51, T58, T55 polish, setup C (T42), S3 (T44 partly), and only then setup A comparisons. Never cut T28, T36, T43, T48, T61.

**Capacity check.** The estimates in the table add up to roughly 225 hours across five people over ten days, about 4.5 hours a day each, which leaves room for classes, meetings and one bad day. If your real availability is lower, remove items from the cut list above now, not on Day 8.

## B. GitHub Projects board structure

**One repository, one Project board.** Use the task IDs from Section A as issue titles (for example `T24 Service v1 deployed in A`) so the backlog and the board never drift apart.

**Board columns:** Backlog, Ready (dependencies done, owner assigned), In progress (limit 2 per person), Blocked (needs a named blocker in the comment), In review (pull request open), Done (definition of done checked in the issue).

**Custom fields:** Owner, Priority (P0, P1, P2), Day (1 to 10), Estimate (hours), Area, Blocked by (task ID).

**Labels.**

- Priority: `P0`, `P1`, `P2`.
- Area: `infra`, `service`, `agent`, `state`, `tools`, `experiments`, `dashboard`, `docs`, `presentation`.
- Type: `feature`, `bug`, `risk`, `contract-change`, `spike`.
- Status flags: `blocked`, `needs-review`, `integration-checkpoint`.
- Risk tags: `risk-replication`, `risk-duplicate`, `risk-lease`, `risk-queue`, `risk-split-brain`.

**Milestones:** one per integration checkpoint: CP0 Contracts (Day 1), CP1 Thin end-to-end (Day 3), CP2 Crash and recovery in A (Day 4), CP3 Feature freeze (Day 6), CP4 Report draft (Day 8), CP5 Full rehearsal (Day 9), Submission (Day 10).

**Views:** a board by status, a table grouped by owner, and a roadmap by day. Each person looks at the by-owner view every morning.

**Rules.**

1. One issue has one owner. If two people are needed, split it into two issues with an agreed interface.
2. Every issue carries its definition of done as a checklist, copied from this plan.
3. A pull request needs one reviewer (not the author) and is merged the same day, or the issue goes to Blocked.
4. Changes to a contract open a `contract-change` issue, and all five must approve it before merge.
5. Branches are short-lived, named `T24-service-v1`, and main always deploys.
6. The standup is 15 minutes at a fixed time: what I finished, what I do today, what blocks me. Anything longer than two minutes becomes a side conversation after the standup.

The repository, board and labels are created by Ahmed on Day 1 (task T01).

## C. Shared interface and contract checklist

Each item is agreed in writing in docs/contracts.md on Day 1 before anyone builds against it. The owner writes the first draft, and all five approve the pull request.

- [ ] **Task record** (owner Ram): fields taskId, ticketText, status (NEW, RUNNING, DONE, FAILED), ownerRegion, iteration, version, leaseOwner, leaseExpiresAt, createdAt, updatedAt.
- [ ] **DynamoDB keys** (Ram): partition key and sort key for each item type (task, checkpoint, intent, effect, lease, outbox), with the item type as a prefix, and which attributes are conditional-write guards.
- [ ] **Intent and effect records** (Ram): key `taskId#iteration`, written once with a condition that the key does not exist.
- [ ] **Checkpoint record** (Ram and Ahmed): history (list of thought, action, observation), last result, version. A write is valid only if the stored version equals the expected one.
- [ ] **`StateStore` interface** (Ram): methods and exceptions (VersionConflict, LeaseHeld, AlreadyExists).
- [ ] **Lease rules** (Ram): lease length, renewal interval, takeover safety margin, and the rule that the owner checks its lease before each tool call.
- [ ] **`call_model()`** (Ahmed): input (history, tools), output (Action or Final), stub seeding, timeout and retry rules.
- [ ] **Action and Final schema** (Ahmed): JSON shape with tool name and arguments.
- [ ] **Tool contract** for the four payment tools (Ahmed): request JSON with an idempotency key built as taskId#iteration#tool (never from model output), response JSON with a `replayed` flag, error codes, and which tools change money (issue\_refund, notify\_customer).
- [ ] **Outbox record** (Ahmed and Ram): key is the idempotency key, written once.
- [ ] **HTTP API** (Mazen): POST /tasks, GET /tasks/{id}, GET /health, GET /status, GET /outbox with example request and response.
- [ ] **Queue message** (Mazen): body is `{taskId, iteration}`, visibility timeout, DLQ after N receives.
- [ ] **Packaging and deployment** (Mazen and Kamel): zip layout, S3 key, bootstrap steps, systemd unit name, environment variables.
- [ ] **Resource names** (Kamel): naming scheme and region suffix for tables, queues, buckets, parameters and Lambdas.
- [ ] **SSM parameters** (Kamel and Ahmed): `/agents/crash-point` values none, before\_intent, after\_intent, after\_tool, before\_checkpoint, and the slow-down parameter.
- [ ] **IAM permissions** (Kamel): what the instance role may do, listed.
- [ ] **Failure scripts** (Kamel and Mohamed): names, arguments and what state they leave behind.
- [ ] **Event log schema** (Mohamed): timestamp, runId, region, taskId, iteration, event type, details. Every component logs through the same helper.
- [ ] **Metric definitions** (Mohamed): failover time, task recovery time, work lost, completion rate, duplicates, divergence, cost per task, each with its formula and the events used.
- [ ] **Experiment config** (Mohamed): YAML for scenario, setup, run count and dataset.
- [ ] **Dataset format** (Ahmed): ticket text, expected tool sequence, expected outcome.
- [ ] **Code conventions** (Ahmed): language versions, formatter, test command, branch and review rules.

A contract is frozen at the end of Day 1. Later changes go through a `contract-change` issue and a team message the same day.

## D. Biggest technical risks and the tasks that address them

| # | Risk | What could go wrong | Tasks that address it | Fallback |
| --- | --- | --- | --- | --- |
| 1 | Global Tables replication lag | Region B reads a checkpoint that is one or more steps old and redoes work or skips an effect | T26 measures lag, T33 stale-read test, T25 version-conditional writes, T39 safety margin | Report the measured lag and the redo as a finding; the design is built to redo, not skip |
| 2 | Cross-region idempotency | The effect record or outbox row written in A has not replicated when B takes over, so the refund runs twice | T19 idempotency key at the Lambda, T39 analysis and mitigation, T50 audits | Count duplicates honestly; call it a known window and show how large it was |
| 3 | Leases are not atomic across regions | Both regions believe they hold the lease because conditional writes are only atomic inside one region | T25 lease design, T33 failover rules with margin, T43 owner check before each tool call | Document the limit; setup D (strong consistency) is the stretch that removes it |
| 4 | Split-brain with a slow region A | A is slow but alive, B takes over, A wakes and acts | T43 guard, T45 slow script, T44 S3 runs | Report S3 as partial if unstable |
| 5 | SQS queue is lost when A dies | In-flight messages are unreachable and queues are regional | T36 table-driven recovery, T40 queue recovery note | Recovery never depends on the queue contents |
| 6 | DNS and health-check detection time | Failover takes longer than expected, or Route 53 behaves differently than assumed | T30 setup, measured not assumed, T35 and T41 record the real time | Report the measured time and show the probe timeline |
| 7 | Clock skew between instances | Lease expiry is judged wrongly | T25 uses margin larger than expected skew; leases compare server-side timestamps stored in the table, not local clocks where possible | Margin and chrony on instances; note in limits |
| 8 | Standby boot is slow (cold) | Cold standby takes minutes to serve | T40 measured, T42 warm standby | The result is itself an experiment finding (B vs C) |
| 9 | Bedrock access, quota or region availability | Model unavailable in a region or throttled | T06 on Day 1, T07 stub mode, T27 and T51 sampled | Run experiments on the stub; report Bedrock as a sample |
| 10 | AWS budget | Instances and ALBs left running burn credits | T03 alerts, T49 monitoring, T60 teardown, ASG in B at 0 | Stop the grid early, report fewer runs |
| 11 | Integration slips | Parts work alone and fail together | Day 3 thin end-to-end, five checkpoints, one owner per issue | Cut list in Section A |
| 12 | Infrastructure as code or bootstrap surprises | First EC2 boot breaks | T21 early hand-launched instance | Debug on one instance before touching the ASG |
| 13 | Dependence on one person | Kamel's infrastructure blocks everyone on Days 2 and 3 | Mazen starts with a hand-launched instance; Ram and Ahmed develop against local stores | Kamel prioritises T13 and T14 first, others support |
| 14 | Unverified AWS assumptions | Prices, intervals and credit pooling are wrong | Read each value from the console or pricing page and write the source in docs | Do not state any such value in the report unless checked |

## E. What NOT to attempt

- **CloudPilot** (policy gate, approvals, red-team tests, AI recovery agent). It stays out of the core plan and out of the report except as one line of future work.
- **Setup D** (DynamoDB strong multi-region consistency). It needs a third region or a witness and its own tests. Only discuss it as the design that would remove the lease limitation.
- **Lambda as the main compute, Lambda durable functions, Step Functions, EventBridge, API Gateway.** EC2 behind the ALB is the compute, and Lambda stays for the four payment tools only.
- **Kubernetes, ECS, EKS, containers orchestration.** No new compute platform.
- **A third region, a global accelerator, multi-account setups.**
- **A real payment provider, real money or real customer data.** Payments are simulated, the outbox is the record of what "happened".
- **Fine-tuning or hosting a model, a vector database, retrieval, multi-agent designs.** The agent is one ReAct loop.
- **A real region outage.** We simulate it by stopping instances and blocking traffic, and we say so.
- **A polished front end.** The dashboard is a plain page that reads the status API.
- **Authentication, user accounts, rate limiting.**
- **Optimising cost or performance beyond the measurements.** We measure and report, we do not tune.
- **Claiming numbers we did not measure** (failover time, prices, replication guarantees). Anything from AWS documentation is cited, anything from our runs comes from a saved file.
- **New features after the Day 6 freeze.** Bugs only.
- **Large experiment grids.** The grid in Day 7 is the maximum; extra runs only if everything else is done.

## F. Final submission checklist

**Code and repository**

- [ ] Repository is clean, the main branch is tagged v1.0, and a fresh clone builds.
- [ ] README explains purpose, architecture, setup, deploy, run, test and teardown.
- [ ] `make test` passes from a clean checkout.
- [ ] No secrets, keys or account IDs committed (scan before the final push).
- [ ] Terraform applies from the documented steps, and the order is written down.

**AWS**

- [ ] Both regions deployed as documented, with the standby state the demo needs.
- [ ] Route 53 failover records and health checks work and the measured time is recorded.
- [ ] Budget alarm active, and the teardown script has been tested or dry-run reviewed.
- [ ] Spend recorded from Cost Explorer.

**Experiments and results**

- [ ] Every number in the report comes from a saved file, with the run log.
- [ ] Tables show medians, ranges and run counts, and invalid or missing runs are listed.
- [ ] Duplicate executions and divergence are reported, including the cases that did not go well.
- [ ] The report says the outage is simulated.
- [ ] Unverified AWS values are either checked against documentation with a citation or removed.

**Documents**

- [ ] Report is complete: problem, payments scenario, architecture, ReAct loop, design decisions, failure scenarios, setups, results, limits, cost, future work.
- [ ] Diagrams match the final design (EC2, ALB, ASG, Global Table, small payment Lambdas).
- [ ] Contracts document matches the code.
- [ ] Roles and contributions are listed per person.

**Presentation**

- [ ] Deck is updated to the payments and EC2 design and has no CloudPilot content beyond future work.
- [ ] Presentation fits the time limit and has been rehearsed twice.
- [ ] Demo runs from the checklist; a recorded video and a static dashboard exist as a backup.
- [ ] The question and answer sheet is read by everyone.

**Submission**

- [ ] Files named as required, uploaded, confirmation received, and a copy saved offline.
- [ ] Every team member has checked their own part.

## G. What Ahmed should personally do first, in exact order

1. **Create the GitHub repo and board** with the folders, Makefile skeleton, labels from Section B and the 62 backlog issues (30 minutes; paste the IDs and owners from Section A). Invite the four others.
2. **Request Bedrock model access in both regions** (T06) before anything else technical, because approval can take time. Do not wait for the answer.
3. **Send the team the plan and the contracts checklist (Section C)** and book the Day 1 contracts meeting, 90 minutes, with a fixed daily standup time for the 10 days.
4. **Ask Kamel to confirm the account question first**: one shared account or five, and whether credits can be pooled. This blocks all AWS work and should be answered in the first hour.
5. **Write the first draft of the contracts for your own parts**: `call_model()`, the Action and Final schema, the tool contract with the idempotency key, the outbox record and the dataset format.
6. **Run the contracts meeting**: go through Section C line by line, record decisions, merge the pull request and freeze.
7. **Build the stub `call_model()`** with a seeded policy and a demo that prints the same action sequence twice. Share it so Mazen, Ram and Mohamed can use it.
8. **Write dataset v0** (20 tickets) and the four Lambda handlers against Ram's item design.
9. **Write the standup note** at the end of Day 1: done, blocked, tomorrow's first task per person.
10. **Check the five Day 1 definitions of done**, then plan Day 2 with Kamel, because his is the heaviest day.

**Assumptions to confirm on Day 1 (they change the plan if wrong):** the real deadline and presentation date; whether the account is shared or per person; the two regions (the plan assumes two, one is the primary); that Terraform is the infrastructure tool; the actual daily hours each person has. This plan does not state AWS prices, Route 53 check intervals or credit pooling as facts, because they were not verified; each is marked to be read from the console or pricing page when needed.

## H. Design corrections (agreed after review)

These were found after the plan was written. The edits above already apply the first, second, fifth, sixth and seventh. The third and fourth are rules for the code and the report.

1. **The stub must replay.** Derive the random generator from (seed, taskId, iteration), not from one running stream, so a resumed iteration picks the same action after a crash.
2. **The idempotency key never comes from the model.** Build it as `taskId#iteration#tool`. With Bedrock a redone iteration can choose different arguments, so a key built from arguments would not stop a second refund.
3. **A lease check does not prevent cross-region duplicates.** There is always a gap between the check and the tool call. The outbox is in the Global Table, so region B's conditional write cannot see A's write until it replicates. The outbox key is the real guard, and it is only atomic inside one region. The report must say this plainly (risk 2) and report the measured duplicates.
4. **Failover with a cold standby.** B's ALB fails its health check until an instance boots, and Route 53 keeps answering with the primary when both regions are unhealthy. Measure failover from the first successful response served by B, not from the DNS change. The probe definition in metrics.md already does this and must not change.
5. **A done-when is never an experiment result.** Setup C is done when it completes S1. Whether it fails over faster than B is reported afterwards.
6. **No NAT gateway.** Instances in public subnets need public IPs, or VPC endpoints, to reach DynamoDB, SQS, SSM and Bedrock. Kamel sets this in the launch template.
7. **Recovery uses an index.** The 30-second recovery query reads a global secondary index on status, not a full table scan. Ram adds the index to the table design in the contracts (Day 1), and Kamel creates it with the table (Day 2).
