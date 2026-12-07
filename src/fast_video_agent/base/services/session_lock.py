from __future__ import annotations

import time
import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from ..entities import Lease


class DatabaseLease:
    """CAS lease. All consumers must share the same database and namespace."""

    def __init__(self, repository, *, name="agent-runtime-consumer", ttl=30.0):
        self.repository = repository
        self.name = name
        self.owner = uuid.uuid4().hex
        self.ttl = max(float(ttl), 1.0)

    async def acquire(self) -> bool:
        timestamp = time.time()
        async with self.repository.sessions.begin() as db:
            result = await db.execute(
                update(Lease)
                .where(
                    Lease.name == self.name,
                    (Lease.owner == self.owner) | (Lease.expires_at < timestamp),
                )
                .values(owner=self.owner, expires_at=timestamp + self.ttl)
            )
            if result.rowcount:
                return True
            if await db.get(Lease, self.name):
                return False
        try:
            async with self.repository.sessions.begin() as db:
                db.add(Lease(name=self.name, owner=self.owner, expires_at=timestamp + self.ttl))
            return True
        except IntegrityError:
            return False

    async def renew(self) -> bool:
        timestamp = time.time()
        async with self.repository.sessions.begin() as db:
            result = await db.execute(
                update(Lease)
                .where(
                    Lease.name == self.name, Lease.owner == self.owner, Lease.expires_at > timestamp
                )
                .values(expires_at=timestamp + self.ttl)
            )
            return bool(result.rowcount)

    async def held(self) -> bool:
        async with self.repository.sessions() as db:
            row = await db.scalar(
                select(Lease).where(
                    Lease.name == self.name,
                    Lease.owner == self.owner,
                    Lease.expires_at > time.time(),
                )
            )
            return row is not None

    async def release(self) -> None:
        async with self.repository.sessions.begin() as db:
            await db.execute(
                delete(Lease).where(Lease.name == self.name, Lease.owner == self.owner)
            )


SessionLock = DatabaseLease
