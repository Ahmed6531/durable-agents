"""HTTP API of the agent service (contract: docs/contracts-service.md).

Run locally:  uvicorn service.app:app --port 8000
"""

import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from agent.loop import make_step, make_tool_client
from agent.outcome import actual_outcome
from service.queue import make_queue
from service.recovery import RecoveryJob
from service.store import make_store, StateStoreView
from service.worker import Worker
from state import DONE, AlreadyExists

REGION = os.environ.get("REGION", "local")
INSTANCE_ID = os.environ.get("INSTANCE_ID", "laptop")
APP_VERSION = os.environ.get("APP_VERSION", "dev")


class TaskIn(BaseModel):
    ticketText: str = Field(min_length=1)
    taskId: str | None = Field(default=None, min_length=1, pattern=r"^[A-Za-z0-9_-]+$")


def create_app(store=None, queue=None, start_worker=True, step=None, session_step=None,
               start_recovery=None):
    store = store if store is not None else make_store()
    if not isinstance(store, StateStoreView):
        store = StateStoreView(store)
    queue = queue or make_queue()  # SQS on EC2 (QUEUE_URL set), local queue on a laptop
    if step is None and session_step is None and os.environ.get("TOOL_CLIENT"):
        session_step = make_step(make_tool_client(store.state))
    options = {'session_step': session_step}
    if step is not None:
        options['step'] = step
    worker = Worker(store, queue, **options)
    # Recovery runs wherever a worker runs, unless RECOVERY_ENABLED=0.
    if start_recovery is None:
        start_recovery = start_worker and os.environ.get("RECOVERY_ENABLED", "1") != "0"
    recovery = RecoveryJob(store.state, queue, worker.worker_state.region, INSTANCE_ID)

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            worker.start()
        if start_recovery:
            recovery.start()
        yield
        recovery.stop()
        worker.stop()

    app = FastAPI(title="Durable agent service", lifespan=lifespan)
    app.state.store, app.state.queue, app.state.worker = store, queue, worker
    app.state.recovery = recovery

    @app.get("/health")
    def health():
        # Shallow on purpose: liveness only, no database call. Route 53 and the
        # ALB use this to decide failover.
        return {"ok": True, "region": REGION}

    @app.get("/region-health")
    def region_health(response: Response):
        # Deeper than /health but still cheap: no database call per request (the
        # probe polls every second). It reports whether this region is doing
        # work: worker thread alive, recovery job scanning, last scan succeeded.
        # Not used by the ALB or Route 53, so a 503 here never triggers failover.
        rec = recovery.health()
        worker_alive = worker.alive
        ok = worker_alive and rec["ok"]
        if not ok:
            response.status_code = 503
        return {"ok": ok, "region": REGION, "instanceId": INSTANCE_ID,
                "appVersion": APP_VERSION, "time": time.time(),
                "worker": {"running": worker_alive}, "recovery": rec}

    @app.post("/tasks", status_code=202)
    def create_task(body: TaskIn):
        now = time.time()
        task = {
            "taskId": body.taskId or "t-" + uuid.uuid4().hex[:12],
            "ticketText": body.ticketText,
            "status": "NEW",
            "ownerRegion": REGION,
            "iteration": 0,
            "createdAt": now,
            "updatedAt": now,
        }
        try:
            store.create_task(task)
        except AlreadyExists:
            raise HTTPException(status_code=409, detail="task ID already exists") from None
        queue.send({"taskId": task["taskId"], "iteration": 0})
        return {"taskId": task["taskId"], "status": "NEW"}

    @app.get("/tasks/{task_id}")
    def get_task(task_id: str):
        task = store.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="unknown task")
        if task["status"] == DONE:
            outcome = actual_outcome(store.state, task_id)
            task["actualOutcome"] = outcome
            task["outcomeEvidenceComplete"] = outcome is not None
        return task

    @app.get("/status")
    def status():
        return {"region": REGION, "instanceId": INSTANCE_ID, "counts": store.count_by_status()}

    @app.get("/outbox")
    def outbox(taskId: str | None = None):
        items = store.state.list_outbox()
        if taskId is not None:
            items = [item for item in items if item.get("taskId") == taskId]
        return {"count": len(items), "items": items}

    return app


app = create_app()
