from __future__ import annotations

from copy import deepcopy

from sqlalchemy import delete, select

from ..entities import Checkpoint


class Checkpointer:
    def __init__(self, repository):
        self.repository = repository

    async def load_latest(self, session_id: str, db=None):
        if db is None:
            async with self.repository.sessions() as db:
                return await self.load_latest(session_id, db)
        return await db.scalar(
            select(Checkpoint)
            .where(Checkpoint.session_id == session_id)
            .order_by(Checkpoint.id.desc())
            .limit(1)
        )

    async def save(self, session_id: str, state: dict, db=None):
        if db is None:
            async with self.repository.sessions.begin() as db:
                return await self.save(session_id, state, db)
        previous = await self.load_latest(session_id, db)
        checkpoint = Checkpoint(
            session_id=session_id,
            parent_id=previous.id if previous else None,
            state=deepcopy(state),
        )
        db.add(checkpoint)
        await db.flush()
        return checkpoint

    async def clear(self, session_id: str) -> None:
        async with self.repository.sessions.begin() as db:
            await db.execute(delete(Checkpoint).where(Checkpoint.session_id == session_id))

    load_latest_checkpoint = load_latest
    save_checkpoint = save
