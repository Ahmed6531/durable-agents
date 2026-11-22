"""In-memory task store.

Temporary stand-in for Ram's StateStore (DynamoDB). It exposes the method
names the service needs so that swapping in the real store does not change
the endpoints or the worker. Everything here is lost if the process dies,
which is exactly the problem the durable store solves.
"""

import threading
import time

STATUSES = ("NEW", "RUNNING", "DONE", "FAILED")


class MemoryStore:
    def __init__(self):
        self._tasks = {}
        self._lock = threading.Lock()  # the API thread and the worker thread both write

    def create_task(self, task):
        with self._lock:
            if task["taskId"] in self._tasks:
                raise ValueError(f"task {task['taskId']} already exists")
            self._tasks[task["taskId"]] = dict(task)

    def get_task(self, task_id):
        with self._lock:
            task = self._tasks.get(task_id)
            return dict(task) if task else None

    def update_task(self, task_id, **fields):
        if "status" in fields and fields["status"] not in STATUSES:
            raise ValueError(f"unknown status {fields['status']}")
        with self._lock:
            task = self._tasks[task_id]
            task.update(fields)
            task["updatedAt"] = time.time()
            return dict(task)

    def count_by_status(self):
        counts = {s: 0 for s in STATUSES}
        with self._lock:
            for task in self._tasks.values():
                counts[task["status"]] += 1
        return counts
