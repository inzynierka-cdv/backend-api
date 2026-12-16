import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.calls.dependencies import get_call_repository
from app.calls.repository import CallQuery, CallRepository, CallSourceUnavailable
from app.companies.dependencies import get_profile_repo
from app.companies.profile import CompanyProfileOut
from app.core.config import settings
from app.matching.engine import NOT_ELIGIBLE, MatchResult, evaluate, rank
from app.matching.facts import CallFacts, CompanyFacts, company_facts
from app.matching.rules import RuleResult
from app.preferences.router import get_preferences_repo
from app.preferences.store import PreferencesIn
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/calls", tags=["Calls"])
logger = logging.getLogger(__name__)


class ReasonOut(BaseModel):
    code: str
    outcome: str
    strictness: str
    message: str
    # The words of the call the answer rests on, as the loader's model quoted them, and the document they are in
    evidence: str | None = None
    documentUrl: str | None = None


class AreaOut(BaseModel):
    name: str
    kind: str
    # TERYT code prefixes the place covers; empty when the name did not resolve
    units: list[str] = []


class DocumentOut(BaseModel):
    role: str
    title: str | None
    url: str


class RuleOut(ReasonOut):
    fit: float | None


AiField = Literal[
    "institution", "supportForm", "budgetPln", "amount", "regions", "pkd", "activityProfiles", "themes", "groups",
    "beneficiaries", "costTypes", "areas",
]
# The loader's field names; 'amount' covers amountMin, amountMax and currency
_AI_FIELDS: dict[str, AiField] = {
    "institution": "institution",
    "support_form": "supportForm",
    "budget_pln": "budgetPln",
    "amount": "amount",
    "regions": "regions",
    "pkd": "pkd",
    "activity_profiles": "activityProfiles",
    "themes": "themes",
    "groups": "groups",
    "beneficiaries": "beneficiaries",
    "cost_types": "costTypes",
    "areas": "areas",
}


class CallOut(BaseModel):
    id: str
    title: str
    institution: str
    supportForm: str
    # Funding for one company's project, in `currency`
    amountMin: float | None
    amountMax: float | None
    currency: str
    # Total allocation of the call for all projects, in PLN; null when the source does not say
    budgetPln: float | None = None
    deadline: str
    importedAt: datetime | None = None
    regions: list[str] | None
    pkd: list[str] | None
    url: str
    eligibility: str
    # Present when the user has a company profile; null means the list is not personalised
    score: int | None = None
    reasons: list[ReasonOut] = []
    # Fields whose value AI extracted: 'document' quoted it from the regulamin or the criteria, 'llm' read it in the
    # call's text, 'inferred' guessed it from the description. A field missing here came from the source itself.
    aiFields: dict[AiField, Literal["document", "llm", "inferred"]] = {}


class CallDetailOut(CallOut):
    program: str | None
    measure: str | None
    description: str | None
    # Text of the call's page on the institution's site, as fetched by the data pipeline
    pageText: str | None = None
    pageUrl: str | None = None
    status: str
    opensAt: str | None
    closesAt: str | None
    approximateDeadline: bool
    themes: list[str]
    # How sure the pipeline is of `pkd`: 'inferred' means the model guessed them from the call's description
    pkdConfidence: str | None = None
    # Lines of business the call is for (app.companies.activity), guessed from its description
    activityProfiles: list[str] = []
    groups: list[str]
    sources: list[str]
    forSme: bool | None
    # The official call number, when a source states it
    callCode: str | None = None
    # competitive | non_competitive | rolling
    selectionMode: str | None = None
    # Who may apply (beneficiary type codes) and what the money may be spent on (cost type codes)
    beneficiaries: list[str] = []
    costTypes: list[str] = []
    # Places narrower than a voivodeship where the project must be
    areas: list[AreaOut] = []
    # The regulamin and criteria the pipeline read
    documents: list[DocumentOut] = []
    # Every rule of the matching model; empty when the user has no company profile
    rules: list[RuleOut] = []


class MatchDetailOut(BaseModel):
    call: CallOut
    eligibility: str
    score: int
    rules: list[RuleOut]


def get_today() -> date:
    return date.today()


def _optional(dependency: Callable) -> Callable:
    """Resolve a repository dependency, or None when its database is not configured (503)."""

    def resolve(request: Request):
        provider = request.app.dependency_overrides.get(dependency, dependency)
        try:
            return provider()
        except HTTPException:
            return None

    return resolve


def _company(
    user: User = Depends(get_current_user),
    profiles=Depends(_optional(get_profile_repo)),
    preferences=Depends(_optional(get_preferences_repo)),
    calls_repo: CallRepository = Depends(get_call_repository),
    today: date = Depends(get_today),
) -> CompanyFacts | None:
    if profiles is None:
        return None
    profile: CompanyProfileOut | None = profiles.get(user.id)
    if profile is None:
        return None
    prefs: PreferencesIn | None = None if preferences is None else preferences.get(user.id)
    company = company_facts(profile, prefs)
    return replace(company, regional_aid_percent=_regional_aid(company, calls_repo, today))


def _regional_aid(company: CompanyFacts, calls_repo: CallRepository, today: date) -> float | None:
    """The aid map's ceiling where the project is, for the company's size; None when the loader cannot say."""
    size = (company.size or "").lower()
    if company.target_teryt is None or not size:
        return None
    try:
        aid = calls_repo.regional_aid(company.target_teryt, today)
    except CallSourceUnavailable:
        logger.warning("Regional aid for %s is unavailable", company.target_teryt)
        return None
    return None if aid is None else aid.get(size)


def _require(company: CompanyFacts | None) -> CompanyFacts:
    if company is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "company_profile_missing", "message": "Uzupełnij profil firmy, żeby dopasować nabory"},
        )
    return company


def _fallback_eligibility(for_sme: bool | None) -> str:
    if for_sme is True:
        return "ELIGIBLE"
    if for_sme is False:
        return "NOT_ELIGIBLE"
    return "MAYBE"


def _reason(result: RuleResult) -> ReasonOut:
    return ReasonOut(
        code=result.code,
        outcome=str(result.outcome),
        strictness=result.strictness,
        message=result.message,
        evidence=result.evidence,
        documentUrl=result.document_url,
    )


def _call_out(call: CallFacts, match: MatchResult | None = None) -> CallOut:
    return CallOut(
        id=call.id,
        title=call.title,
        institution=call.institution,
        supportForm=call.support_form,
        amountMin=call.amount_min,
        amountMax=call.amount_max,
        currency=call.currency,
        budgetPln=call.budget_pln,
        deadline=call.closes_at.isoformat() if call.closes_at else "",
        importedAt=call.imported_at.astimezone(timezone.utc) if call.imported_at else None,
        regions=list(call.regions) or None,
        pkd=list(call.pkd) or None,
        url=call.url,
        eligibility=match.eligibility if match else _fallback_eligibility(call.for_sme),
        score=match.score if match else None,
        reasons=[_reason(r) for r in match.reasons] if match else [],
        aiFields={_AI_FIELDS[name]: kind for name, kind in call.ai_fields if name in _AI_FIELDS},
    )


class CallList(BaseModel):
    data: list[CallOut]
    page: int
    perPage: int
    total: int
    lastPage: int


SupportForm = Literal["GRANT", "LUMP_SUM", "CASCADE_GRANT", "LOAN", "VOUCHER", "OTHER"]
Eligibility = Literal["ELIGIBLE", "MAYBE", "NOT_ELIGIBLE"]


@router.get("", response_model=CallList)
def list_calls(
    q: str | None = Query(None, description="Część tytułu, bez rozróżniania wielkości liter"),
    region: str | None = Query(None, description="Województwo; nabory ogólnopolskie zawsze pasują"),
    pkd: str | None = Query(None, description="Kod PKD albo jego początek, z kropkami lub bez"),
    support_form: SupportForm | None = Query(None, alias="supportForm"),
    eligibility: Eligibility | None = Query(None),
    company: CompanyFacts | None = Depends(_company),
    calls_repo: CallRepository = Depends(get_call_repository),
    today: date = Depends(get_today),
    page: int = Query(1, ge=1, description="Numer strony, od 1; strona za ostatnią jest pusta"),
    per_page: int = Query(20, ge=1, le=100, alias="perPage", description="Liczba naborów na stronie"),
) -> CallList:
    calls = calls_repo.search(CallQuery(q=q, region=region, pkd=pkd, support_form=support_form))
    if company is None:
        calls.sort(key=lambda c: (c.closes_at is None, c.closes_at or date.max, c.id))
        found = [_call_out(call) for call in calls]
    else:
        found = [_call_out(match.call, match) for match in rank(company, calls, today, settings.eur_pln_rate)]
    # Eligibility depends on the company, so it is filtered after matching, not in the repository
    kept = [call for call in found if eligibility is None or call.eligibility == eligibility]
    # Matching orders the whole list, so it can only be paged here, after ranking and filtering
    start = (page - 1) * per_page
    total = len(kept)
    return CallList(
        data=kept[start : start + per_page], page=page, perPage=per_page, total=total, lastPage=max(1, -(-total // per_page))
    )


@router.get("/matches", response_model=list[CallOut])
def list_matches(
    include_not_eligible: bool = Query(False, alias="includeNotEligible"),
    limit: int = Query(50, ge=1, le=500),
    company: CompanyFacts | None = Depends(_company),
    calls_repo: CallRepository = Depends(get_call_repository),
    today: date = Depends(get_today),
) -> list[CallOut]:
    matches = rank(_require(company), calls_repo.search(CallQuery()), today, settings.eur_pln_rate)
    if not include_not_eligible:
        matches = [m for m in matches if m.eligibility != NOT_ELIGIBLE]
    return [_call_out(m.call, m) for m in matches[:limit]]


def _find(calls_repo: CallRepository, call_id: str) -> CallFacts:
    call = calls_repo.get(call_id)
    if call is None:
        raise HTTPException(status_code=404, detail={"code": "call_not_found", "message": "Nie ma takiego naboru"})
    return call


def _rules(match: MatchResult) -> list[RuleOut]:
    return [RuleOut(**_reason(r).model_dump(), fit=r.fit) for r in match.reasons]


@router.get("/{call_id}", response_model=CallDetailOut)
def call_detail(
    call_id: str,
    company: CompanyFacts | None = Depends(_company),
    calls_repo: CallRepository = Depends(get_call_repository),
    today: date = Depends(get_today),
) -> CallDetailOut:
    call = _find(calls_repo, call_id)
    match = None if company is None else evaluate(company, call, today, settings.eur_pln_rate)
    return CallDetailOut(
        **_call_out(call, match).model_dump(),
        program=call.program,
        measure=call.measure,
        description=call.description,
        pageText=call.page_text,
        pageUrl=call.page_url,
        status=call.status,
        opensAt=call.opens_at.isoformat() if call.opens_at else None,
        closesAt=call.closes_at.isoformat() if call.closes_at else None,
        approximateDeadline=call.approximate_deadline,
        themes=list(call.themes),
        pkdConfidence=call.pkd_confidence,
        activityProfiles=list(call.activity_profiles),
        groups=list(call.groups),
        sources=list(call.sources),
        forSme=call.for_sme,
        callCode=call.call_code,
        selectionMode=call.selection_mode,
        beneficiaries=list(call.beneficiaries),
        costTypes=list(call.cost_types),
        areas=[AreaOut(name=a.name, kind=a.kind, units=list(a.units)) for a in call.areas],
        documents=[DocumentOut(role=d.role, title=d.title, url=d.url) for d in call.documents],
        rules=[] if match is None else _rules(match),
    )


@router.get("/{call_id}/match", response_model=MatchDetailOut)
def call_match(
    call_id: str,
    company: CompanyFacts | None = Depends(_company),
    calls_repo: CallRepository = Depends(get_call_repository),
    today: date = Depends(get_today),
) -> MatchDetailOut:
    company = _require(company)
    call = _find(calls_repo, call_id)
    match = evaluate(company, call, today, settings.eur_pln_rate)
    return MatchDetailOut(
        call=_call_out(call, match),
        eligibility=match.eligibility,
        score=match.score,
        rules=_rules(match),
    )
