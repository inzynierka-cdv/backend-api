from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

_sessions: sessionmaker | None = None
_ready = False

# Columns user_preferences got after it was first created (the app has no migrations: create_all skips a table that
# exists). Each has a default, so rows saved before keep loading.
_PREFERENCE_COLUMNS = (
    "project_teryt VARCHAR(7) NOT NULL DEFAULT ''",
    "project_pkd VARCHAR(10) NOT NULL DEFAULT ''",
    "cost_types JSON NOT NULL DEFAULT '[]'",
    "project_total_cost_pln NUMERIC(16, 2)",
    "rd_scope VARCHAR(20) NOT NULL DEFAULT ''",
    "trl INTEGER",
    "partners VARCHAR(20) NOT NULL DEFAULT ''",
    "research_partner VARCHAR(10) NOT NULL DEFAULT 'UNKNOWN'",
    "specialisations JSON NOT NULL DEFAULT '[]'",
    "ris_fit VARCHAR(10) NOT NULL DEFAULT 'UNKNOWN'",
    "farmer VARCHAR(10) NOT NULL DEFAULT 'UNKNOWN'",
)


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
        connection.exec_driver_sql(
            "ALTER TABLE user_details ADD COLUMN IF NOT EXISTS seat_teryt VARCHAR(7) NOT NULL DEFAULT ''"
        )
    UserPreferences.__table__.create(bind=engine, checkfirst=True)
    with engine.begin() as connection:
        for column in _PREFERENCE_COLUMNS:
            connection.exec_driver_sql(f"ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS {column}")
    ShortlistItem.__table__.create(bind=engine, checkfirst=True)
    _sessions = sessionmaker(bind=engine, expire_on_commit=False)
    return _sessions
