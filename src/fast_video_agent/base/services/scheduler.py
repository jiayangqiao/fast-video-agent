"""Persisted delayed jobs with at-least-once delivery and explicit idempotency IDs.

Handlers must be idempotent: a process may stop after their side effect but before
the completion transaction. Media submissions use the stricter operation ledger.
"""

from __future__ import annotations

import inspect
import json
import time
import uuid
from collections.abc import Callable

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..entities import DelayedJob
from ..types.runtime import RuntimeNotFound, RuntimeValidationError


def job_view(job: DelayedJob) -> dict:
    return {
        "id": job.id,
        "task_id": job.id,
        "name": job.name,
        "payload": job.payload,
        "status": job.status,
        "due_at": job.due_at,
        "attempts": job.attempts,
        "result": job.result,
        "error": job.error,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


class DurableScheduler:
    def __init__(self, repository, lease, *, max_retries=2):
        self.repository = repository
        self.lease = lease
        self.handlers: dict[str, Callable] = {}
        self.max_retries = max_retries

    def register(self, name: str, handler: Callable) -> None:
        if not name or not callable(handler):
            raise RuntimeValidationError("A job name and callable handler are required")
        self.handlers[name] = handler

    async def submit(
        self, name: str, payload: dict, *, task_id=None, delay_seconds=0, replace_pending=True
    ) -> dict:
        if name not in self.handlers:
            raise RuntimeValidationError(f"Unregistered scheduled task: {name}")
        if not isinstance(payload, dict) or delay_seconds < 0:
            raise RuntimeValidationError(
                "payload must be an object; delay_seconds must be nonnegative"
            )
        json.dumps(payload, allow_nan=False)
        task_id = str(task_id or uuid.uuid4().hex)
        try:
            async with self.repository.sessions.begin() as db:
                existing = await db.get(DelayedJob, task_id)
                if existing:
                    if replace_pending and existing.status == "delayed":
                        existing.name, existing.payload = name, payload
                        existing.due_at, existing.updated_at = (
                            time.time() + delay_seconds,
                            time.time(),
                        )
                        return job_view(existing)
                    if existing.name != name or existing.payload != payload:
                        raise RuntimeValidationError(
                            "task_id already belongs to a different scheduled operation"
                        )
                    return job_view(existing)
                job = DelayedJob(
                    id=task_id, name=name, payload=payload, due_at=time.time() + delay_seconds
                )
                db.add(job)
                await db.flush()
                return job_view(job)
        except IntegrityError:
            return await self.status(task_id)

    async def status(self, task_id: str) -> dict:
        async with self.repository.sessions() as db:
            job = await db.get(DelayedJob, str(task_id))
            if not job:
                raise RuntimeNotFound(f"Scheduled task not found: {task_id}")
            return job_view(job)

    async def cancel(self, task_id: str) -> dict:
        async with self.repository.sessions.begin() as db:
            job = await db.get(DelayedJob, str(task_id))
            if not job:
                raise RuntimeNotFound(f"Scheduled task not found: {task_id}")
            if job.status not in {"completed", "failed", "cancelled"}:
                job.status, job.updated_at = "cancelled", time.time()
            return job_view(job)

    async def recover(self) -> None:
        if not await self.lease.held():
            return
        async with self.repository.sessions.begin() as db:
            await db.execute(
                update(DelayedJob)
                .where(DelayedJob.status == "running")
                .values(status="delayed", due_at=time.time(), updated_at=time.time())
            )

    async def tick(self) -> bool:
        if not await self.lease.held():
            return False
        async with self.repository.sessions.begin() as db:
            job = await db.scalar(
                select(DelayedJob)
                .where(
                    DelayedJob.status == "delayed",
                    DelayedJob.due_at <= time.time(),
                    DelayedJob.name.in_(list(self.handlers)),
                )
                .order_by(DelayedJob.due_at, DelayedJob.id)
                .limit(1)
            )
            if not job:
                return False
            job.status, job.updated_at = "running", time.time()
            job.attempts += 1
            job_id, name, payload = job.id, job.name, job.payload
        try:
            result = self.handlers[name](payload)
            if inspect.isawaitable(result):
                result = await result
            serialized = json.loads(
                json.dumps(result if isinstance(result, dict) else {"value": result}, default=str)
            )
            if not await self.lease.held():
                return False
            async with self.repository.sessions.begin() as db:
                await db.execute(
                    update(DelayedJob)
                    .where(DelayedJob.id == job_id, DelayedJob.status == "running")
                    .values(
                        status="completed", result=serialized, error=None, updated_at=time.time()
                    )
                )
        except Exception as exc:
            if not await self.lease.held():
                return False
            async with self.repository.sessions.begin() as db:
                job = await db.get(DelayedJob, job_id)
                if job and job.status == "running":
                    job.error, job.updated_at = str(exc)[:2000], time.time()
                    job.status = "delayed" if job.attempts <= self.max_retries else "failed"
                    job.due_at = time.time() + min(2**job.attempts, 60)
        return True


Scheduler = DurableScheduler
