"""Code lists for the forms: the municipality picker (the loader's TERYT register), the national smart
specialisations and the cost types. The last two are the backend's copies (app.matching.taxonomy)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel

from app.calls.dependencies import get_call_repository
from app.calls.repository import CallRepository
from app.matching.taxonomy import COST_TYPES, SPECIALISATIONS
from app.users.dependencies import get_current_user

router = APIRouter(prefix="/dictionaries", tags=["Dictionaries"], dependencies=[Depends(get_current_user)])

Level = Literal["voivodeship", "county", "municipality", "part"]


class TerytUnitOut(BaseModel):
    code: str
    name: str
    # As GUS writes it: gmina miejska, gmina wiejska, miasto na prawach powiatu...
    kindName: str | None
    level: Level
    voivodeship: str | None
    county: str | None


def _unit_out(unit: dict) -> TerytUnitOut:
    return TerytUnitOut(
        code=unit["code"],
        name=unit["name"],
        kindName=unit.get("kind_name"),
        level=unit["level"],
        voivodeship=unit.get("voivodeship"),
        county=unit.get("county"),
    )


class CodeOut(BaseModel):
    code: str
    name: str


@router.get("/teryt", response_model=list[TerytUnitOut])
def teryt(
    q: str = Query(min_length=2, max_length=100, description="Początek nazwy jednostki"),
    level: list[Level] = Query(default=["municipality", "part"]),
    voivodeship: str | None = Query(None, description="Województwo, np. mazowieckie"),
    limit: int = Query(20, ge=1, le=100),
    calls_repo: CallRepository = Depends(get_call_repository),
) -> list[TerytUnitOut]:
    units = calls_repo.teryt_units(q.strip(), list(level), voivodeship, limit)
    return [_unit_out(unit) for unit in units]


@router.get("/teryt/{code}", response_model=TerytUnitOut)
def teryt_unit(
    code: str = Path(pattern=r"^\d{2}(\d{2}(\d{3})?)?$", description="Kod TERC: województwo, powiat albo gmina"),
    calls_repo: CallRepository = Depends(get_call_repository),
) -> TerytUnitOut:
    """The unit a saved code stands for, so a form can show its name."""
    unit = calls_repo.teryt_unit(code)
    if unit is None:
        raise HTTPException(status_code=404, detail="Nie ma takiej jednostki TERYT")
    return _unit_out(unit)


@router.get("/specialisations", response_model=list[CodeOut])
def specialisations() -> list[CodeOut]:
    return [CodeOut(code=code, name=name) for code, name in SPECIALISATIONS.items()]


@router.get("/cost-types", response_model=list[CodeOut])
def cost_types() -> list[CodeOut]:
    return [CodeOut(code=code, name=name) for code, name in COST_TYPES.items()]
