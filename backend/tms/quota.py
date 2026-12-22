"""One rolling window per credential shared by all processes."""

import time
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session

from backend.database import transaction
from backend.models import Credential, Reservation


def db_time(db: Session) -> datetime:
    return db.scalar(select(func.clock_timestamp()))


class Quota:
    def __init__(self, engine: Engine, tenant: UUID):
        self.engine = engine
        self.tenant = tenant

    def pause(self, seconds: float) -> None:
        with transaction(self.engine, self.tenant) as db:
            row = db.get_one(Credential, self.tenant, with_for_update=True)
            until = db_time(db) + timedelta(seconds=seconds)
            if row.paused_until is None or row.paused_until < until:
                row.paused_until = until

    def reserve(self) -> float:
        """Return zero if granted, otherwise seconds until the next possible grant."""
        with transaction(self.engine, self.tenant) as db:
            row = db.get_one(Credential, self.tenant, with_for_update=True)
            now = db_time(db)
            if row.paused_until and row.paused_until > now:
                return (row.paused_until - now).total_seconds()

            window = timedelta(seconds=60, milliseconds=100)
            scope = Reservation.tenant_id == self.tenant
            db.execute(delete(Reservation).where(scope, Reservation.reserved_at <= now - window))
            count, oldest = db.execute(
                select(func.count(), func.min(Reservation.reserved_at)).where(scope)
            ).one()
            if count >= 30:
                return (oldest + window - now).total_seconds()
            db.add(Reservation(tenant_id=self.tenant, reserved_at=now))
            return 0

    def acquire(self, deadline: float) -> bool:
        while time.monotonic() < deadline:
            delay = self.reserve()
            if not delay:
                return True
            if time.monotonic() + delay >= deadline:
                break
            time.sleep(delay)
        return False
