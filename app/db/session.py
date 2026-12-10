from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

_sessions: sessionmaker | None = None
_ready = False


def get_sessionmaker() -> sessionmaker | None:
    """One engine for the app database. None when DATABASE_URL is not set."""
    global _sessions, _ready
    if _ready:
        return _sessions
    _ready = True
    if not settings.database_url:
        return None

    from app.companies.models import UserDetails
    from app.companies.registry_cache import RegistryCacheEntry
    from app.preferences.models import UserPreferences
    from app.shortlist.models import ShortlistItem
    from app.users.models import User

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    User.__table__.create(bind=engine, checkfirst=True)
    UserDetails.__table__.create(bind=engine, checkfirst=True)
    RegistryCacheEntry.__table__.create(bind=engine, checkfirst=True)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE user_details ADD COLUMN IF NOT EXISTS started_on VARCHAR(10)"
        )
        connection.exec_driver_sql(
            "ALTER TABLE user_details ADD COLUMN IF NOT EXISTS activity_profiles JSON NOT NULL DEFAULT '[]'"
        )
    UserPreferences.__table__.create(bind=engine, checkfirst=True)
    ShortlistItem.__table__.create(bind=engine, checkfirst=True)
    _sessions = sessionmaker(bind=engine, expire_on_commit=False)
    return _sessions
