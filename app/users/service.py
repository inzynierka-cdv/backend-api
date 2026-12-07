from datetime import datetime, timezone
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.users.exceptions import (
    EmailAlreadyExists,
    GoogleAccountConflict,
    GoogleEmailNotVerified,
)
from app.users.models import Role, User
from app.users.repository import InMemoryUserRepository, SqlUserRepository


class AuthService:
    def __init__(self, repo: InMemoryUserRepository | SqlUserRepository) -> None:
        self._repo = repo
        self._hasher = PasswordHasher()
        self._dummy_hash = self._hasher.hash("dummy-password")

    @staticmethod
    def _normalize(email: str) -> str:
        return email.strip().lower()

    def register(self, email: str, password: str) -> User:
        email = self._normalize(email)
        if self._repo.get_by_email(email):
            raise EmailAlreadyExists

        now = datetime.now(timezone.utc)
        user = User(
            id=uuid4(),
            email=email,
            password_hash=self._hasher.hash(password),
            role=Role.USER,
            created_at=now,
            updated_at=now,
        )
        return self._repo.add(user)

    def authenticate(self, email: str, password: str) -> User | None:
        user = self._repo.get_by_email(self._normalize(email))
        stored_hash = user.password_hash if user else None
        hash_to_check = stored_hash or self._dummy_hash
        try:
            self._hasher.verify(hash_to_check, password)
        except (VerifyMismatchError, InvalidHashError):
            return None
        return user if stored_hash else None

    def login_with_google(
        self, google_id: str, email: str, email_verified: bool
    ) -> User:
        user = self._repo.get_by_google_id(google_id)
        if user:
            return user

        if not email_verified:
            raise GoogleEmailNotVerified

        email = self._normalize(email)
        user = self._repo.get_by_email(email)
        if user:
            if user.google_id and user.google_id != google_id:
                raise GoogleAccountConflict
            return self._repo.link_google(user, google_id)

        now = datetime.now(timezone.utc)
        user = User(
            id=uuid4(),
            email=email,
            password_hash=None,
            google_id=google_id,
            role=Role.USER,
            created_at=now,
            updated_at=now,
        )
        return self._repo.add(user)