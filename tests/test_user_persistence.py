from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.users.models import User
from app.users.repository import SqlUserRepository
from app.users.service import AuthService


def test_registered_user_survives_a_new_connection():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    User.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    first = AuthService(SqlUserRepository(sessions))
    created = first.register("jan@example.com", "supersecret")

    second = AuthService(SqlUserRepository(sessions))
    found = second.authenticate("jan@example.com", "supersecret")

    assert found is not None
    assert found.id == created.id
    assert found.email == "jan@example.com"
