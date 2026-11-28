# T55 independent review and delivery

Software implementation and this review are complete. Offline functionality and real
browser rendering are verified. Final grid integration, live demonstration validation
and final T55 acceptance remain pending; issues #41, #53 and #55 remain open.

## Authority and dependency

Issue #55 delegates its definition of done to the execution plan: Day 8 requires the
saved/scripted results page, Day 9 the offline fallback. The Session 5 request adds
readable architecture/tasks/probes/outbox, all seven classified metrics, genuine S1
replay and safe mode transitions. Existing T29/T35/T41/T47 behavior remains supported.

Fetched main is `4ff579a`. PR #131 remains **open and approved**, head `5d74cb6`.
Mazen's [approval](https://github.com/Ahmed6531/durable-agents/pull/131#pullrequestreview-6098670538)
confirms the stricter regional rule, preserved S0 recovery and explicit R skips;
his Python 3.11/no-R run passed 664 tests with 75 skips. T55 is stacked on
`mi-day8-t53`, so its PR contains only T55 changes. After #131 merges, retarget T55
to main; synchronize only T55 commits if needed. Neither PR is merged by this work.

## Findings and corrections

| Finding | Consequence | Correction and regression |
| --- | --- | --- |
| Probe measurement text outlived results replacement or a rejected upload | A previously matched duration could appear beside unrelated/missing evidence | Keep the loaded probe's run/hash separately; re-evaluate matching on every results transition, invalidate on errors/mode changes, read the CSV once and guard late loads. Disable old filter handlers while replacement loads. Tests replace, mismatch and reject inputs. |
| Replay and CSV validation was too permissive | Extra CSV fields, empty latency or contradictory duplicate/audit counters could appear credible | Validate row width/numerics, replay manifest/outbox/audit counts, nullable coverage, checkpoint fields and producer-qualified recovery shape. Unknown correctness remains supported. Malformed/null API outbox rows are rejected before rendering. |
| Every endpoint warning marked health stale | A fresh 503/degraded health response looked like cached health | Retain and mark only actually unavailable fields. Current 503 worker failure remains current; successful endpoints remain visible. |
| Page exit and pending manifest reads were insufficiently invalidated | A late read could restart polling or change a different mode | Advance generations on exit/mode changes, abort requests and stop replay timers. Tests cover pending reads, late completion and repeated/end-of-replay playback. |
| Builder ignored `checkpoint_saved.details.version` and assumed packet identity | Real checkpoint progress was absent; mixed-run inputs could be mislabeled | Preserve the actual version; require context/event/manifest/checker identity. Reject traversal in run IDs. Tests exercise the real shared calculator for genuine A→B qualification, same-region exclusion and legitimate S0 recovery. |
| Worker readiness was styled as active execution; S0 failure could look regional | A running standby thread or one instance crash could overstate regional activity/outage | Separate ready worker, observed RUNNING owner, recorded recovery, unknown, routing failure and restored-ALB states. A shallow responder never establishes worker health. S0 routing remains unknown. |
| Full outcome JSON and four small chart tiles were poor projector material | Tall task rows and dense small chart labels | Compact expandable outcome summaries, human-readable recovery/classification labels, section anchors, full-width charts and full-resolution links. Five replay tasks fit together at 1280×720. |
| A missing fixed static asset raised an unhandled read exception | Broken connection instead of an actionable unavailable result | Return a clear 404 while preserving the fixed whitelist and proxy restrictions. |

No new framework, runtime package, independent scientific calculator, task submission
or infrastructure control was added. The small optional browser script uses an
existing Playwright/browser installation and is outside the default dependency set.

## Independent evidence checks

- Re-read actual API/store/worker contracts and Terraform regional compute, queues,
  Global Table, DNS failover and regional tools; unknown second-region health is explicit.
- Verified N4/N5, all statuses, completion versus checker correctness, real recorded
  iteration/checkpoint versions, partial errors and A/B/unknown/degraded/restored states.
- Checked all **13 supplied statistical strata** against T53 CSV median/min/max/n/runCount.
  All seven families/components remain schema-validated; absent observations stay
  unavailable. A/S2 stays N/A. Bounds, inference, censoring, partial evidence and
  estimated/billed costs retain their classifications. All schema classifications
  are exercised by replacement fixtures. No JavaScript scientific aggregation occurs.
- Verified all **six replay source hashes** against the original archive, and every
  recorded event against the source trace. Five resumes independently pass the shared
  `regional_resume` predicate. Terminal outcomes and observation times match the
  snapshot/checker; they are not fabricated exact `task_done` events. Recorded span
  is **10:09.331760** including restoration. Both regenerations are byte-identical.
- No genuine historical probe exists for C/S1 r4; contractual failover remains unknown.
  Independent/official probe labels are operator-selected, not grid-validity verdicts.
  Source-hash matching additionally requires the same run ID. Snapshot duplicates,
  logged attempts, physical effects and retrospective partial money-key audit remain
  distinct. An observed zero does not establish exactly-once execution.
- Preliminary T53 measurements, tables and charts are unchanged. Only replay
  presentation metadata now includes actual saved checkpoint versions.

## Tests and browser evidence

| Check | Result |
| --- | --- |
| Full Python, existing pinned environment with Moto | **696 passed, 47 skipped** |
| Full JavaScript | **41 passed** |
| Dashboard/proxy/security/replay builder | **13 passed** |
| T53/T41/T47/shared calculator compatibility | **187 passed** |
| T53 with Rscript excluded from PATH | **46 passed, 4 explicit chart skips** |
| Replay regeneration | Two byte-identical outputs matching bundled replay |
| Protected files | **472 unchanged**; original/T53 worktrees clean |

Actual installed Chrome **158.0.8127.38** was exercised with cached Playwright at
1440×900, 1280×720 and 1920×1080. The CUA browser host was unavailable; installed
Chrome provided actual rendering without installation. Tested mock, genuine replay,
controlled live A→B/degraded/recovered health, play/pause/restart/speed/navigation/end,
mode cleanup, result/CSV replacement, outcome expansion, all metric selectors,
unsupported scenarios, chart asset loading and full-resolution chart links.
No page/console errors, missing assets, external page requests, or page/table
horizontal overflow were reported. Dense scientific charts still benefit from
opening the full-resolution image/zoom; no physical room/projector calibration is claimed.

Representative screenshots (real rendering):

- [Recorded replay, 1280×720](t55-screenshots/replay-1280x720.png): genuine archived task/outcome/checkpoint evidence.
- [Preliminary results, 1280×720](t55-screenshots/results-1280x720.png): actual bundled T53 JSON.
- [Controlled live fixture, 1920×1080](t55-screenshots/controlled-live-1920x1080.png): **synthetic local API fixture**, not AWS evidence.

All viewport screenshots, browser JSON and test logs are retained locally under
`results/t55-review/` (ignored). Temporary failed test-fixture construction logs are
superseded by `python-final.log`, `dashboard-final.log`, `javascript.log` and
`browser-final.log`; they are not delivered as validation evidence.

## Security and Session 6

Existing loopback/Host/Origin/GET-route/credential-stripping/redirect/TLS restrictions
remain. New assets are explicit literal routes, not arbitrary local file access.
Traversal, write methods, malformed API bodies and missing assets are tested. No AWS
login, deployed application request, live experiment, failure/reset/restoration,
ledger/frozen deployment/raw evidence change, merge or issue closure occurred.

The exact regeneration, final JSON/chart replacement, replay contract, audit
reconciliation, live/offline launch and fallback procedure is in [T55 handoff](t55.md).
Session 6 needs accepted copied grid evidence and audit coverage; it must not silently
promote this archived cutoff to final results. T55 software/review/offline/browser
checks are complete. Final experimental integration, real live rehearsal and acceptance
remain outstanding.
