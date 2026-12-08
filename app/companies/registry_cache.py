import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, DateTime, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, Session, mapped_column, sessionmaker

from app.db.base import Base

CACHE_TTL = timedelta(hours=24)
ABSENT = object()


class RegistryCacheEntry(Base):
    __tablename__ = "registry_cache"
    __table_args__ = (UniqueConstraint("source", "cache_key", name="registry_cache_source_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict | list | None] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MemoryRegistryCache:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], tuple[datetime, object]] = {}

    def get(self, source: str, key: str):
        entry = self._rows.get((source, key))
        if entry is None:
            return ABSENT
        fetched_at, payload = entry
        if fetched_at < datetime.now(timezone.utc) - CACHE_TTL:
            return ABSENT
        return payload

    def put(self, source: str, key: str, payload) -> None:
        self._rows[(source, key)] = (datetime.now(timezone.utc), payload)


class SqlRegistryCache:
    def __init__(self, sessions: sessionmaker[Session] | None) -> None:
        self._sessions = sessions

    def get(self, source: str, key: str):
        if self._sessions is None:
            return ABSENT
        with self._sessions() as session:
            row = (
                session.query(RegistryCacheEntry)
                .filter(RegistryCacheEntry.source == source, RegistryCacheEntry.cache_key == key)
                .one_or_none()
            )
            if row is None or row.fetched_at < datetime.now(timezone.utc) - CACHE_TTL:
                return ABSENT
            return row.payload

    def put(self, source: str, key: str, payload) -> None:
        if self._sessions is None:
            return
        with self._sessions() as session:
            row = (
                session.query(RegistryCacheEntry)
                .filter(RegistryCacheEntry.source == source, RegistryCacheEntry.cache_key == key)
                .one_or_none()
            )
            if row is None:
                row = RegistryCacheEntry(source=source, cache_key=key, payload=payload)
                session.add(row)
            else:
                row.payload = payload
            row.fetched_at = datetime.now(timezone.utc)
            session.commit()
