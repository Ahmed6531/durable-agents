"""Recovery job (#32): puts abandoned RUNNING tasks back on the queue.

A task is abandoned when its worker died mid-iteration (lease expired past the
takeover margin) or its next message was lost (no lease and no update for a
while). The job:

  1. finds candidates with Ram's find_recoverable() (status index, no table scan),
  2. claims the lease with claim_lease(), a conditional write. Taking over from
     another owner bumps the lease epoch, so a late write by the dead worker is
     rejected,
  3. releases the lease again so the worker that receives the message can claim
     it under its own per-delivery owner,
  4. enqueues {taskId, iteration} with the iteration saved in the table, which is
     the next one to run (0 if the task crashed before its first checkpoint).

It runs once at startup (a freshly booted standby recovers at once) and then
every RECOVERY_INTERVAL_SECONDS (default 30). Because the table is a global
table, a region B instance also sees tasks owned by region A and takes them
over the same way; claim_lease records the new ownerRegion.

Table-driven recovery in region B (#36): the job never reads another region's
queue. It lists RUNNING tasks (with the caller's region, so a task owned by A
waits for the cross-region margin) and NEW tasks untouched for the quiet period
(their first message died with A's queue), both from the status index, and
enqueues them into the queue of the region it runs in. Each recovery prints a
recovery_started event (previousRegion, resumeIteration, leaseEpoch) so the
takeover shows in CloudWatch.

Duplicate messages are possible (the old SQS message may also come back). They
are safe: the lease, the version check and the outbox key stop a second
effect. The quiet period keeps the job away from tasks that are simply waiting
in the queue between two iterations (no lease, but recently updated).
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid

from agent.events import log_event
from state import NEW, RUNNING, LeaseHeld, TaskNotFound

log = logging.getLogger("recovery")

INTERVAL_SECONDS = 30.0
QUIET_MS = 90_000  # > SQS visibility timeout (60 s): let a normal redelivery win first


class RecoveryJob:
    def __init__(self, state, queue, region, instance_id="local", *,
                 interval=None, quiet_ms=None):
        self.state, self.queue, self.region = state, queue, region
        self.instance_id = instance_id
        self.interval = float(interval if interval is not None
                              else os.environ.get("RECOVERY_INTERVAL_SECONDS", INTERVAL_SECONDS))
        self.quiet_ms = int(quiet_ms if quiet_ms is not None
                            else os.environ.get("RECOVERY_QUIET_MS", QUIET_MS))
        self._stop = threading.Event()
        self._thread = None
        # What /region-health reports.
        self.last_scan_at = None      # epoch seconds of the last finished scan
        self.last_scan_ok = None
        self.last_error = None
        self.last_new_error = None    # NEW-task discovery only; does not fail the scan
        self.last_recovered = []
        self.total_recovered = 0
        self.scans = 0

    # ---------- one scan ----------
    def _is_candidate(self, task, now_ms):
        if task.status == NEW:  # first message lost (find_stale_new already checked age)
            # A NEW task can still hold a lease if its claimer died between claim_lease and
            # set_status(RUNNING), or a recovery job died before its release: take it over
            # under the same margin rules as RUNNING tasks.
            return (self.state._takeover_allowed(task, "\0recovery", now_ms, self.region)
                    and now_ms - (task.updated_at or 0) >= self.quiet_ms)
        if task.status != RUNNING:
            return False
        if task.lease_owner is not None:
            return True  # find_recoverable already checked expiry + margin
        # No lease: normal between iterations. Only act when nothing has happened
        # for longer than the quiet period, i.e. the next message is lost.
        return now_ms - (task.updated_at or 0) >= self.quiet_ms

    def recover(self, task):
        """Claim, release and re-enqueue one task. Returns True if enqueued."""
        owner = f"recovery:{self.instance_id}:{uuid.uuid4().hex}"
        try:
            self.state.claim_lease(task.task_id, owner, self.region)
        except (LeaseHeld, TaskNotFound) as e:
            log.info("recovery skipped %s: %s", task.task_id, e)
            return False
        try:
            fresh = self.state.get_task(task.task_id)
        finally:
            released = self._release(task.task_id, owner)
        if not released or fresh is None or fresh.status not in (NEW, RUNNING):
            return False  # someone newer owns it, or it finished while we looked
        # "recovered" is optional (older workers ignore it): the worker that runs this message
        # emits task_resumed, the metrics' marker for "work after takeover" (work lost).
        self.queue.send({"taskId": fresh.task_id, "iteration": fresh.iteration,
                         "recovered": {"previousRegion": task.owner_region,
                                       "previousStatus": task.status,
                                       "recoveredBy": self.instance_id}})
        log.info("recovered %s at iteration %s (was %s in %s, status %s)", fresh.task_id,
                 fresh.iteration, task.lease_owner, task.owner_region, fresh.status)
        self._event(fresh, task)
        return True

    def _event(self, fresh, before):
        # Discovery event for the metrics (docs/metrics.md). failureId is unknown here: the
        # failure script owns it, so the runner correlates by time. Never fail a recovery on it.
        try:
            log_event(os.environ.get("RUN_ID", "local"), self.region, fresh.task_id, fresh.iteration,
                      "recovery_started", failureId=None, leaseEpoch=fresh.lease_epoch,
                      checkpointVersion=fresh.version if fresh.iteration else None,
                      resumeIteration=fresh.iteration, previousRegion=before.owner_region,
                      previousStatus=before.status, instanceId=self.instance_id)
        except Exception:
            log.exception("recovery_started event for %s not written", fresh.task_id)

    def _release(self, task_id, owner):
        try:
            self.state.release_lease(task_id, owner)
            return True
        except LeaseHeld:
            return False

    def _stale_new(self):
        """NEW-task discovery, isolated: if it fails, RUNNING recovery still runs this scan."""
        try:
            tasks = self.state.find_stale_new(self.quiet_ms)
            self.last_new_error = None
            return tasks
        except Exception as e:
            log.exception("NEW-task discovery failed; RUNNING recovery continues")
            self.last_new_error = f"{type(e).__name__}: {e}"
            return []

    def scan_once(self):
        """Run one recovery pass. Returns the task IDs that were re-enqueued."""
        recovered = []
        try:
            now_ms = self.state.clock()
            # The caller's region makes A's tasks wait for the cross-region margin (T33).
            candidates = self.state.find_recoverable(region=self.region)
            candidates += self._stale_new()
            for task in candidates:
                if self._stop.is_set():
                    break
                if not self._is_candidate(task, now_ms):
                    continue
                try:
                    if self.recover(task):
                        recovered.append(task.task_id)
                except Exception:
                    log.exception("recovery of %s failed; next scan retries", task.task_id)
            self.last_scan_ok, self.last_error = True, None
        except Exception as e:
            log.exception("recovery scan failed")
            self.last_scan_ok, self.last_error = False, f"{type(e).__name__}: {e}"
        self.scans += 1
        self.last_scan_at = time.time()
        self.last_recovered = recovered
        self.total_recovered += len(recovered)
        return recovered

    # ---------- background loop ----------
    def run_forever(self):
        self.scan_once()  # startup scan: a fresh standby recovers right away
        while not self._stop.wait(self.interval):
            self.scan_once()

    def start(self):
        self._thread = threading.Thread(target=self.run_forever, name="recovery", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    @property
    def alive(self):
        return bool(self._thread and self._thread.is_alive())

    def health(self):
        stale_after = 2 * self.interval + 5
        fresh = self.last_scan_at is not None and time.time() - self.last_scan_at <= stale_after
        return {
            "running": self.alive,
            "intervalSeconds": self.interval,
            "scans": self.scans,
            "lastScanAt": self.last_scan_at,
            "lastScanOk": self.last_scan_ok,
            "lastError": self.last_error,
            "lastRecovered": self.last_recovered,
            "totalRecovered": self.total_recovered,
            "newTasksError": self.last_new_error,
            "ok": bool(self.alive and fresh and self.last_scan_ok),
        }
