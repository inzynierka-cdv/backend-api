from datetime import datetime, timezone
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.users.exceptions import EmailAlreadyExists
from app.users.models import Role, User
from app.users.repository import InMemoryUserRepository


class AuthService:
    def __init__(self, repo: InMemoryUserRepository) -> None:
        self._repo = repo
        self._hasher = PasswordHasher()
        # falszywy hash, zeby czas odpowiedzi nie zdradzal, czy konto istnieje
        self._dummy_hash = self._hasher.hash("dummy-password")

    @staticmethod
    def _normalize(email: str) -> str:
        return email.strip().lower()

    def register(self, email: str, password: str) -> User:
        email = self._normalize(email)
        if self._repo.get_by_email(email):
            raise EmailAlreadyExists

        now = datetime.now(timezone.utc)
        # id, created_at i updated_at ustawiamy recznie, bo nie ma jeszcze bazy;
        # po jej podpieciu mozna je usunac, uzupelnia sie same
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
        hash_to_check = user.password_hash if user else self._dummy_hash
        try:
            self._hasher.verify(hash_to_check, password)
        except (VerifyMismatchError, InvalidHashError):
            return None
        return user