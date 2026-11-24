"""Background worker: takes messages from the queue and runs one iteration each.

One message = one agent iteration: {"taskId", "iteration"}.
After an iteration the worker either enqueues the next iteration or marks the
task DONE. The message is deleted only after the iteration's work is saved,
so a crash in the middle leaves the message to reappear after the visibility
timeout.

On Day 1 the step function is a placeholder. Ahmed's run_iteration replaces it
later with the same signature: step(task, iteration) -> "continue" | "final".
"""

import logging
import os
import threading
import time
import uuid
from agent.events import log_event
from service.state_runtime import WorkerState
from service.store import StateStoreView

log = logging.getLogger("worker")


def placeholder_step(task, iteration):
    """Pretend to do one agent iteration."""
    time.sleep(float(os.environ.get("PLACEHOLDER_STEP_SECONDS", "0.2")))
    steps = int(os.environ.get("PLACEHOLDER_STEPS", "1"))
    return "final" if iteration + 1 >= steps else "continue"


class _KeepHidden:
    """While a step runs, tell the queue every half visibility timeout that the
    message is still being worked on, so no second worker picks it up.
    If the process dies, the extensions stop and the message reappears."""

    def __init__(self, queue, handle):
        self.queue, self.handle = queue, handle
        self.timeout = float(getattr(queue, "visibility_timeout", 60.0))
        self.extensions = 0
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._done.wait(self.timeout / 2):
            self.queue.extend(self.handle, self.timeout)
            self.extensions += 1

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        self._thread.join(timeout=5)


class Worker:
    def __init__(self, store, queue, step=placeholder_step, poll_wait=None, session_step=None):
        self.store = store if isinstance(store, StateStoreView) else StateStoreView(store)
        self.worker_state = WorkerState(self.store.state,
            os.environ.get('AWS_REGION', os.environ.get('REGION', 'local')), uuid.uuid4().hex)
        self.session_step = session_step
        self.queue = queue
        self.step = step
        self.poll_wait = poll_wait if poll_wait is not None else getattr(queue, "default_wait", 1.0)
        self._stop = threading.Event()
        self._thread = None
        self._resumed = {}

    def process(self, handle, message):
        try:
            task_id, iteration = message['taskId'], message['iteration']
            task = self.store.get_task(task_id)
            if task is None or task['status'] in ('DONE','FAILED'):
                self._resumed.pop(task_id, None)
                self.queue.delete(handle)
                return
            task_before_epoch = task.get('leaseEpoch', 0)
            previous_region = task.get('ownerRegion')
            with self.worker_state.task(task_id) as session:
                if session is None:
                    self.queue.delete(handle)
                    return
                cp = session.begin_iteration()
                task = self.store.get_task(task_id)
                if cp and cp.last_result == {'workerOutcome':'final'}:
                    session.finish()
                elif iteration < task['iteration']:
                    # Stale duplicate (the task already moved past it): drop it, do not
                    # re-send. Re-sending started a second message chain per task. If the
                    # next message really was lost, the recovery job re-enqueues it.
                    log.info('dropping stale message %s (task at iteration %s)',
                             message, task['iteration'])
                else:
                    if iteration != task['iteration']:
                        raise ValueError('message is ahead of saved checkpoint')
                    with _KeepHidden(self.queue, handle):
                        session.assert_lease()
                        recovery = message.get('recovery') or {}
                        takeover = session.lease.epoch > task_before_epoch
                        if recovery.get('previousStatus') == 'RUNNING' or takeover:
                            resume_id = f"{recovery.get('recoveryId', task_id)}:{session.lease.epoch}:{iteration}"
                            if resume_id not in self._resumed.get(task_id, ()):
                                self._resumed.setdefault(task_id, set()).add(resume_id)
                                try:
                                    log_event(os.environ.get('RUN_ID', 'local'), self.worker_state.region,
                                              task_id, iteration, 'task_resumed', failureId=recovery.get('failureId'),
                                              resumeId=resume_id, leaseEpoch=session.lease.epoch,
                                              checkpointVersion=session.version if cp else None,
                                              checkpointIteration=cp.iteration if cp else 0,
                                              resumeIteration=iteration,
                                              previousRegion=recovery.get('previousRegion', previous_region),
                                              setup=os.environ.get('SETUP', 'B').upper())
                                except Exception:
                                    log.exception('task_resumed event for %s not written', task_id)
                        result = (self.session_step(task, iteration, session) if self.session_step
                                  else self.step(task, iteration))
                    if result not in ('continue','final'):
                        raise ValueError('step must return continue or final')
                    session.assert_lease()
                    if not self.session_step:  # the agent step writes its own checkpoint
                        history = list(cp.history) if cp else []
                        history.append({'workerIteration':iteration,'outcome':result})
                        session.checkpoint(iteration+1,history,{'workerOutcome':result})
                    if result == 'final':
                        session.finish()
                        self._resumed.pop(task_id, None)
                    else:
                        self.queue.send({'taskId':task_id,'iteration':iteration+1})
                self.queue.delete(handle)
        except Exception:
            log.exception('delivery failed; leaving it for retry: %s', message)
            return

    def run_forever(self):
        while not self._stop.is_set():
            try:
                messages = self.queue.receive(max_messages=1, wait_seconds=self.poll_wait)
            except Exception:
                log.exception("queue receive failed; retrying")
                self._stop.wait(1)
                continue
            for handle, message in messages:
                self.process(handle, message)

    def start(self):
        self._thread = threading.Thread(target=self.run_forever, name="worker", daemon=True)
        self._thread.start()

    @property
    def alive(self):
        return bool(self._thread and self._thread.is_alive())

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
