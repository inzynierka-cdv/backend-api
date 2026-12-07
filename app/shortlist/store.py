import uuid
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.shortlist.models import ShortlistItem


class ShortlistUpdate(BaseModel):
    status: str | None = None
    starred: bool | None = None


class ShortlistOut(BaseModel):
    callId: str
    status: str
    starred: bool
    updatedAt: datetime


def to_out(row: ShortlistItem) -> ShortlistOut:
    return ShortlistOut(
        callId=row.call_id,
        status=row.status,
        starred=row.starred,
        updatedAt=row.updated_at,
    )


def apply_update(row: ShortlistItem, update: ShortlistUpdate) -> None:
    row.status = update.status or row.status or "SAVED"
    if update.starred is not None:
        row.starred = update.starred
    row.updated_at = datetime.now(timezone.utc)


class MemoryShortlistRepository:
    def __init__(self) -> None:
        self._rows: dict[tuple[uuid.UUID, str], ShortlistItem] = {}

    def list(self, user_id: uuid.UUID) -> list[ShortlistOut]:
        rows = [row for (owner, _), row in self._rows.items() if owner == user_id]
        return [to_out(row) for row in rows]

    def upsert(self, user_id: uuid.UUID, call_id: str, update: ShortlistUpdate) -> ShortlistOut:
        key = (user_id, call_id)
        row = self._rows.get(key)
        if row is None:
            row = ShortlistItem(
                user_id=user_id,
                call_id=call_id,
                status="SAVED",
                starred=False,
                updated_at=datetime.now(timezone.utc),
            )
            self._rows[key] = row
        apply_update(row, update)
        return to_out(row)

    def remove(self, user_id: uuid.UUID, call_id: str) -> None:
        self._rows.pop((user_id, call_id), None)


class SqlShortlistRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list(self, user_id: uuid.UUID) -> list[ShortlistOut]:
        with self._sessions() as session:
            rows = session.query(ShortlistItem).filter(ShortlistItem.user_id == user_id).all()
            return [to_out(row) for row in rows]

    def upsert(self, user_id: uuid.UUID, call_id: str, update: ShortlistUpdate) -> ShortlistOut:
        with self._sessions() as session:
            row = (
                session.query(ShortlistItem)
                .filter(ShortlistItem.user_id == user_id, ShortlistItem.call_id == call_id)
                .one_or_none()
            )
            if row is None:
                row = ShortlistItem(
                    user_id=user_id,
                    call_id=call_id,
                    status="SAVED",
                    starred=False,
                    updated_at=datetime.now(timezone.utc),
                )
                session.add(row)
            apply_update(row, update)
            session.commit()
            session.refresh(row)
            return to_out(row)

    def remove(self, user_id: uuid.UUID, call_id: str) -> None:
        with self._sessions() as session:
            session.query(ShortlistItem).filter(
                ShortlistItem.user_id == user_id,
                ShortlistItem.call_id == call_id,
            ).delete()
            session.commit()
