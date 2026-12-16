import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.calls.dependencies import get_call_repository
from app.calls.repository import CallRepository, CallSourceUnavailable
from app.shortlist.store import ShortlistOut, ShortlistUpdate, SqlShortlistRepository
from app.users.dependencies import get_current_user

logger = logging.getLogger(__name__)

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


def get_optional_call_repository(request: Request) -> CallRepository | None:
    """The call repository, or None when it is not configured: the shortlist then reads as stored."""
    provider = request.app.dependency_overrides.get(get_call_repository, get_call_repository)
    try:
        return provider()
    except CallSourceUnavailable:
        return None


def _merged(calls: CallRepository | None, call_ids: list[str]) -> dict[str, str]:
    if calls is None or not call_ids:
        return {}
    try:
        return calls.aliases(call_ids)
    except CallSourceUnavailable as error:
        # Only merged calls are affected, and they are fixed on the next read
        logger.warning("Could not check saved calls for merges: %s", error)
        return {}


@router.get("", response_model=list[ShortlistOut])
def list_shortlist(
    user=Depends(get_current_user),
    repo=Depends(get_shortlist_repo),
    calls=Depends(get_optional_call_repository),
):
    """Saved calls. A call merged into another (one call listed by two sources) moves to the id it has now."""
    items = repo.list(user.id)
    new_ids = _merged(calls, [item.callId for item in items])
    if not new_ids:
        return items
    repo.rename(user.id, new_ids)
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
