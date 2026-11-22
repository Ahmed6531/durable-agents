# Hand-calculated Day 2 references

These are synthetic evidence, not AWS results. The expected numbers below were
specified separately from the calculator. Times are seconds after 12:00 UTC.

| Metric | normal.jsonl | recovery.jsonl + recovery-probe.csv |
| --- | --- | --- |
| Failover | Not applicable: no failure | Failure injected at 10; first failed probe starts 11; B response completes 14.2: **3.2 s** |
| Task recovery | Not applicable | t1 DONE at 20 minus 10 = **10 s**; t2 25 minus 10 = **15 s**; t3 missing DONE, censored with **20 s** bound at 30 |
| Work lost | Complete iteration audit, no replays: **0 iterations, 0 s** | t1 iteration 1 and t2 iteration 0 repeat after resume: **2 iterations**; durations 2000 + 3000 ms = **5 s** |
| DONE completion | 2/2 = **100%** | 2/3 = **66⅔%** |
| Verified correct completion | 1/2 = **50%**, one unverified task | 1/3 = **33⅓%**, one incorrect and one unfinished task |
| Duplicate tool attempts | **0** with complete audit | Two keys have two distinct attempts each: **2** duplicates |
| Duplicate outbox records | **0** with complete audit | One key has effect-a and effect-b: **1**; replicated effect-a and duplicate delivery count once |
| Confirmed duplicate effects | **0** with complete audit | One key has two physical application IDs: **1** |
| Divergence | **Unknown**, zero comparable decisions | One changed action / two comparable decisions = **50%**; JSON object key order does not matter |
| Cost per accepted task | **Unknown**, no cost evidence | $0.90 / 3 = **$0.30** |
| Cost per verified correct task | **Unknown** | $0.90 / 1 = **$0.90** |

The recovery event file is deliberately reversed and contains repeated deliveries.
`dataset.jsonl` supplies the synthetic expected outcomes; verification events
carry its SHA-256 hash. Both fixtures explicitly declare complete per-kind audit coverage. The local runner
does not declare worker or side-effect coverage, so it cannot report these zeros.
