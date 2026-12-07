from fastapi import APIRouter, Depends, HTTPException

from app.preferences.store import PreferencesIn, SqlPreferencesRepository
from app.users.dependencies import get_current_user

router = APIRouter(prefix="/preferences", tags=["Preferences"])

_repo: SqlPreferencesRepository | None = None


def get_preferences_repo() -> SqlPreferencesRepository:
    global _repo
    if _repo is None:
        from app.db.session import get_sessionmaker

        sessions = get_sessionmaker()
        if sessions is None:
            raise HTTPException(status_code=503, detail="Baza preferencji nie jest skonfigurowana")
        _repo = SqlPreferencesRepository(sessions)
    return _repo


def _missing() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "preferences_not_found", "message": "Nie zapisano jeszcze preferencji"},
    )


@router.get("/me", response_model=PreferencesIn)
def get_my_preferences(
    user=Depends(get_current_user),
    repo=Depends(get_preferences_repo),
):
    row = repo.get(user.id)
    if row is None:
        raise _missing()
    return row


@router.put("/me", response_model=PreferencesIn)
def save_my_preferences(
    body: PreferencesIn,
    user=Depends(get_current_user),
    repo=Depends(get_preferences_repo),
):
    return repo.upsert(user.id, body)
