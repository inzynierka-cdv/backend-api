from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.users.models import User


class InMemoryUserRepository:
    def __init__(self) -> None:
        self._by_id: dict[UUID, User] = {}
        self._by_email: dict[str, User] = {}
        self._by_google_id: dict[str, User] = {}

    def get_by_id(self, user_id: UUID) -> User | None:
        return self._by_id.get(user_id)

    def get_by_email(self, email: str) -> User | None:
        return self._by_email.get(email)

    def get_by_google_id(self, google_id: str) -> User | None:
        return self._by_google_id.get(google_id)

    def add(self, user: User) -> User:
        self._by_id[user.id] = user
        self._by_email[user.email] = user
        if user.google_id:
            self._by_google_id[user.google_id] = user
        return user

    def link_google(self, user: User, google_id: str) -> User:
        user.google_id = google_id
        user.password_hash = None
        user.updated_at = datetime.now(timezone.utc)
        self._by_google_id[google_id] = user
        return user


class SqlUserRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get_by_id(self, user_id: UUID) -> User | None:
        with self._sessions() as session:
            return session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        with self._sessions() as session:
            return session.scalar(select(User).where(User.email == email))

    def get_by_google_id(self, google_id: str) -> User | None:
        with self._sessions() as session:
            return session.scalar(select(User).where(User.google_id == google_id))

    def add(self, user: User) -> User:
        with self._sessions() as session:
            session.add(user)
            session.commit()
            session.refresh(user)
            return user

    def link_google(self, user: User, google_id: str) -> User:
        with self._sessions() as session:
            stored = session.get(User, user.id)
            if stored is None:
                stored = user
                session.add(stored)
            stored.google_id = google_id
            stored.password_hash = None
            stored.updated_at = datetime.now(timezone.utc)
            session.commit()
            session.refresh(stored)
            return stored


class InMemoryTokenDenylist:
    """Uniewaznione tokeny (po wylogowaniu), trzymane do czasu ich wygasniecia."""

    def __init__(self) -> None:
        self._revoked: dict[str, datetime] = {}

    def revoke(self, jti: str, expires_at: datetime) -> None:
        self._purge()
        self._revoked[jti] = expires_at

    def is_revoked(self, jti: str) -> bool:
        return jti in self._revoked

    def _purge(self) -> None:
        now = datetime.now(timezone.utc)
        self._revoked = {j: e for j, e in self._revoked.items() if e > now}