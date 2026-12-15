"""Plain, immutable inputs of the matching model. No I/O here: the rules see only these objects."""

from dataclasses import dataclass, field
from datetime import date

from app.companies.activity import profiles_for_pkd
from app.companies.profile import CompanyProfileOut
from app.preferences.store import PreferencesIn


@dataclass(frozen=True)
class Criterion:
    """One row of gold.mart_criterion. Absence of a code means unknown, never passed."""

    code: str
    operator: str
    value_text: str | None = None
    value_num: float | None = None
    value_num_to: float | None = None
    strictness: str = "hard"
    confidence: str = "column"


@dataclass(frozen=True)
class CallFacts:
    id: str
    title: str
    institution: str = ""
    program: str | None = None
    measure: str | None = None
    description: str | None = None
    # Readable text of the call's own page; read only for one call, the list leaves it out
    page_text: str | None = None
    page_url: str | None = None
    sources: tuple[str, ...] = ()
    # Total allocation of the call (all projects together), always in PLN
    budget_pln: float | None = None
    status: str = "unknown"  # announced | open | closed | unknown, computed from the dates in gold
    opens_at: date | None = None
    closes_at: date | None = None
    approximate_deadline: bool = False
    support_form: str = "OTHER"  # GRANT | LUMP_SUM | CASCADE_GRANT | LOAN | VOUCHER | OTHER
    # Funding per project (one company), in `currency`
    amount_min: float | None = None
    amount_max: float | None = None
    currency: str = "PLN"
    regions: tuple[str, ...] = ()
    # 'llm' when a language model read the value from the call's text: its rule only warns, never excludes
    regions_confidence: str | None = None
    # 'inferred' when the model guessed the codes from who may apply: compared by division, never excludes
    pkd: tuple[str, ...] = ()
    pkd_confidence: str | None = None
    # Lines of business the call is for (app.companies.activity); today always the model's guess ('inferred')
    activity_profiles: tuple[str, ...] = ()
    activity_confidence: str | None = None
    themes: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    url: str = ""
    for_sme: bool | None = None
    for_sme_origin: str | None = None
    criteria: tuple[Criterion, ...] = ()
    # Fields a language model quoted from the regulamin ('document'), read from the call's text ('llm') or guessed
    # from it ('inferred'), as (field, kind) pairs keyed by the loader's names: institution, support_form,
    # budget_pln, amount, regions, pkd, activity_profiles, themes, groups, beneficiaries, cost_types, areas.
    # The app marks these values as extracted by AI.
    ai_fields: tuple[tuple[str, str], ...] = ()

    def criteria_for(self, code: str) -> tuple[Criterion, ...]:
        return tuple(c for c in self.criteria if c.code == code)


@dataclass(frozen=True)
class ProjectFacts:
    """What the company declared about the project it wants funded (user_preferences)."""

    themes: tuple[str, ...] = ()
    voivodeship: str | None = None
    amount_min_pln: float | None = None
    amount_max_pln: float | None = None
    support_forms: tuple[str, ...] = ()
    already_started: str = "UNKNOWN"
    own_contribution_percent: float | None = None
    de_minimis_last_3_years_eur: float | None = None
    in_difficulty: str = "UNKNOWN"
    recovery_order_pending: str = "UNKNOWN"
    tax_or_zus_arrears: str = "UNKNOWN"
    sanctions_links: str = "UNKNOWN"


@dataclass(frozen=True)
class CompanyFacts:
    size: str | None  # MICRO | SMALL | MEDIUM | LARGE
    voivodeship: str | None
    pkd: tuple[str, ...] = ()
    # Chosen by the company, or derived from its PKD when it chose none
    activity_profiles: tuple[str, ...] = ()
    started_on: date | None = None
    has_linked_enterprises: bool = False
    project: ProjectFacts | None = field(default=None)

    @property
    def target_voivodeship(self) -> str | None:
        """Where the project is carried out decides regional eligibility, the seat only as a fallback."""
        if self.project is not None and self.project.voivodeship:
            return self.project.voivodeship
        return self.voivodeship


def _norm(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().lower()
    return value or None


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def project_facts(preferences: PreferencesIn) -> ProjectFacts:
    return ProjectFacts(
        themes=tuple(sorted({theme.upper() for theme in preferences.themes})),
        voivodeship=_norm(preferences.projectVoivodeship),
        amount_min_pln=preferences.amountMinPln,
        amount_max_pln=preferences.amountMaxPln,
        support_forms=tuple(sorted({form.upper() for form in preferences.supportForms})),
        already_started=preferences.alreadyStarted,
        own_contribution_percent=preferences.ownContributionPercent,
        de_minimis_last_3_years_eur=preferences.deMinimisLast3YearsEur,
        in_difficulty=preferences.inDifficulty,
        recovery_order_pending=preferences.recoveryOrderPending,
        tax_or_zus_arrears=preferences.taxOrZusArrears,
        sanctions_links=preferences.sanctionsLinks,
    )


def company_facts(profile: CompanyProfileOut, preferences: PreferencesIn | None = None) -> CompanyFacts:
    codes = [profile.pkdMain, *profile.pkd]
    pkd = tuple(dict.fromkeys(code.strip().upper() for code in codes if code and code.strip()))
    return CompanyFacts(
        size=profile.sizeCategory or None,
        voivodeship=_norm(profile.voivodeship),
        pkd=pkd,
        activity_profiles=tuple(profile.activityProfiles or profiles_for_pkd(pkd)),
        started_on=_date(profile.startedOn),
        has_linked_enterprises=profile.hasLinkedEnterprises,
        project=None if preferences is None else project_facts(preferences),
    )
