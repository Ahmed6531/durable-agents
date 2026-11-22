"""HTTP API of the agent service (contract: docs/contracts-service.md).

Run locally:  uvicorn service.app:app --port 8000
"""

import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from service.queue import make_queue
from service.store import make_store, StateStoreView
from service.worker import Worker

REGION = os.environ.get("REGION", "local")
INSTANCE_ID = os.environ.get("INSTANCE_ID", "laptop")


class TaskIn(BaseModel):
    ticketText: str = Field(min_length=1)


def create_app(store=None, queue=None, start_worker=True, step=None, session_step=None):
    store = store if store is not None else make_store()
    if not isinstance(store, StateStoreView):
        store = StateStoreView(store)
    queue = queue or make_queue()  # SQS on EC2 (QUEUE_URL set), local queue on a laptop
    options = {'session_step': session_step}
    if step is not None:
        options['step'] = step
    worker = Worker(store, queue, **options)

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            worker.start()
        yield
        worker.stop()

    app = FastAPI(title="Durable agent service", lifespan=lifespan)
    app.state.store, app.state.queue, app.state.worker = store, queue, worker

    @app.get("/health")
    def health():
        # Shallow on purpose: liveness only, no database call. Route 53 and the
        # ALB use this to decide failover.
        return {"ok": True, "region": REGION}

    @app.post("/tasks", status_code=202)
    def create_task(body: TaskIn):
        now = time.time()
        task = {
            "taskId": "t-" + uuid.uuid4().hex[:12],
            "ticketText": body.ticketText,
            "status": "NEW",
            "ownerRegion": REGION,
            "iteration": 0,
            "createdAt": now,
            "updatedAt": now,
        }
        store.create_task(task)
        queue.send({"taskId": task["taskId"], "iteration": 0})
        return {"taskId": task["taskId"], "status": "NEW"}

    @app.get("/tasks/{task_id}")
    def get_task(task_id: str):
        task = store.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="unknown task")
        return task

    @app.get("/status")
    def status():
        return {"region": REGION, "instanceId": INSTANCE_ID, "counts": store.count_by_status()}

    return app


app = create_app()
