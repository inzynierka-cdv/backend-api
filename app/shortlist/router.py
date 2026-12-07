from fastapi import APIRouter, Depends, HTTPException, Response

from app.shortlist.store import ShortlistOut, ShortlistUpdate, SqlShortlistRepository
from app.users.dependencies import get_current_user

router = APIRouter(prefix="/shortlist", tags=["Shortlist"])

_repo: SqlShortlistRepository | None = None


def get_shortlist_repo() -> SqlShortlistRepository:
    global _repo
    if _repo is None:
        from app.db.session import get_sessionmaker

        sessions = get_sessionmaker()
        if sessions is None:
            raise HTTPException(status_code=503, detail="Baza shortlisty nie jest skonfigurowana")
        _repo = SqlShortlistRepository(sessions)
    return _repo


@router.get("", response_model=list[ShortlistOut])
def list_shortlist(
    user=Depends(get_current_user),
    repo=Depends(get_shortlist_repo),
):
    return repo.list(user.id)


@router.put("/{call_id}", response_model=ShortlistOut)
def save_shortlist_item(
    call_id: str,
    body: ShortlistUpdate,
    user=Depends(get_current_user),
    repo=Depends(get_shortlist_repo),
):
    if body.status is not None and body.status not in {"SAVED", "LATER"}:
        raise HTTPException(status_code=422, detail="Nieznany status shortlisty")
    return repo.upsert(user.id, call_id, body)


@router.delete("/{call_id}", status_code=204)
def remove_shortlist_item(
    call_id: str,
    user=Depends(get_current_user),
    repo=Depends(get_shortlist_repo),
) -> Response:
    repo.remove(user.id, call_id)
    return Response(status_code=204)
