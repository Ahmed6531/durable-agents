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
    def __init__(self, store, queue, step=placeholder_step, poll_wait=None):
        self.store = store
        self.queue = queue
        self.step = step
        self.poll_wait = poll_wait if poll_wait is not None else getattr(queue, "default_wait", 1.0)
        self._stop = threading.Event()
        self._thread = None

    def process(self, handle, message):
        task_id, iteration = message["taskId"], message["iteration"]
        task = self.store.get_task(task_id)
        if task is None or task["status"] in ("DONE", "FAILED"):
            # unknown or already finished (e.g. a duplicate delivery): just drop it
            self.queue.delete(handle)
            return
        self.store.update_task(task_id, status="RUNNING", iteration=iteration)
        try:
            with _KeepHidden(self.queue, handle):
                result = self.step(task, iteration)
        except Exception:
            log.exception("iteration failed: %s #%s", task_id, iteration)
            return  # not deleted: the message comes back after the visibility timeout
        if result == "final":
            self.store.update_task(task_id, status="DONE", iteration=iteration + 1)
        else:
            self.store.update_task(task_id, iteration=iteration + 1)
            self.queue.send({"taskId": task_id, "iteration": iteration + 1})
        self.queue.delete(handle)

    def run_forever(self):
        while not self._stop.is_set():
            for handle, message in self.queue.receive(max_messages=1, wait_seconds=self.poll_wait):
                self.process(handle, message)

    def start(self):
        self._thread = threading.Thread(target=self.run_forever, name="worker", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
