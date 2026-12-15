"""POST /preferences/suggest: the model reads the project's description and suggests the form's codes.

Nothing is saved here: the form shows the suggestions and the user saves the preferences they accept.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.suggest.client import GeminiSuggester, Suggester, SuggestionUnavailable
from app.suggest.schema import ProjectSuggestion
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/preferences", tags=["Preferences"])
logger = logging.getLogger(__name__)

_suggester: Suggester | None = None


def get_suggester() -> Suggester | None:
    """The configured model, or None while SUGGEST_ENABLED is off (each call is billed)."""
    global _suggester
    if not settings.suggest_enabled:
        return None
    if _suggester is None:
        _suggester = GeminiSuggester.from_settings()
    return _suggester


class SuggestIn(BaseModel):
    description: str = Field(min_length=30, max_length=2000)


_UNAVAILABLE = {"code": "suggest_unavailable", "message": "Podpowiedzi są teraz niedostępne"}


@router.post("/suggest", response_model=ProjectSuggestion)
def suggest(
    data: SuggestIn,
    user: User = Depends(get_current_user),
    suggester: Suggester | None = Depends(get_suggester),
) -> ProjectSuggestion:
    if suggester is None:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    try:
        return suggester.suggest(data.description.strip())
    except SuggestionUnavailable as error:
        logger.warning("Project suggestion failed: %s", error)
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from error
