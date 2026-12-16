"""Matching rules. Each rule is a pure function of (company, call, today, eur_pln_rate).

A rule answers one question and returns a RuleResult, or None when the question does not apply
(for example no preference was given). Outcomes:

- PASS: the condition is met.
- FAIL: the condition is not met. `strictness` says whether it excludes (hard) or only warns (soft).
- UNKNOWN: one side lacks the data. Never treated as PASS.
- INFO: worth knowing, does not change eligibility.

`fit` (0..1) is the rule's contribution to the relevance score; None means it does not score.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.companies.activity import ACTIVITY_PROFILES
from app.matching.facts import CallFacts, CompanyFacts, Criterion
from app.matching.taxonomy import BENEFICIARY_TYPES, COST_TYPES, SPECIALISATIONS


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    INFO = "INFO"


HARD = "hard"
SOFT = "soft"


@dataclass(frozen=True)
class RuleResult:
    code: str
    outcome: Outcome
    message: str
    strictness: str = SOFT
    fit: float | None = None
    # Where the call's side of the answer is written: a quote the loader's model found, and its document
    evidence: str | None = None
    document_url: str | None = None


Rule = Callable[[CompanyFacts, CallFacts, date, float], RuleResult | None]

# Facts a language model read from the call's text (confidence 'llm' in gold) may be wrong: they warn, never exclude.
# 'inferred' is weaker still: the model guessed them from who may apply, the text does not state them.
LLM = "llm"
INFERRED = "inferred"
READ_FROM_TEXT = " (odczytane z opisu naboru)"
GUESSED_FROM_TEXT = " (oszacowane z opisu naboru)"


DOCUMENT = "document"
FROM_DOCUMENT = " (z regulaminu naboru)"
FROM_PORTAL = " (wg kategorii wnioskodawców na portalu)"
# Confidences of a set (beneficiaries, areas) that may exclude. The portal's categories alone ('source_filter') do not:
# the loader found calls the portal filed under the wrong applicants, and confirms a list only against the call's page.
BINDING_SETS = ("column", DOCUMENT, "correction")


def _strictness_of(confidence: str | None) -> str:
    return SOFT if confidence in (LLM, INFERRED) else HARD


def _set_strictness(confidence: str | None) -> str:
    return HARD if confidence in BINDING_SETS else SOFT


def _origin(confidence: str | None) -> str:
    """How the call's side is known, for the message; nothing when a source states it outright."""
    if confidence == DOCUMENT:
        return FROM_DOCUMENT
    if confidence == "source_filter":
        return FROM_PORTAL
    if confidence == INFERRED:
        return GUESSED_FROM_TEXT
    if confidence == LLM:
        return READ_FROM_TEXT
    return ""


def _said(criteria) -> str:
    confidences = {c.confidence for c in criteria}
    for confidence in (DOCUMENT, LLM, INFERRED):
        if confidence in confidences:
            return _origin(confidence)
    return ""


def _labels(codes) -> str:
    return ", ".join(ACTIVITY_PROFILES.get(code, code) for code in codes)

SIZE_CODES = {"MICRO": "micro", "SMALL": "small", "MEDIUM": "medium", "LARGE": "large"}
SIZE_LABELS = {"micro": "mikro", "small": "małe", "medium": "średnie", "large": "duże"}
SIZE_FOR = {"micro": "mikrofirmy", "small": "małej firmy", "medium": "średniej firmy", "large": "dużej firmy"}
ENTERPRISE_GROUPS = {"sme", "micro", "small", "medium", "large"}
NON_ENTERPRISE_LABELS = {"research_body": "jednostek naukowych", "local_authority": "samorządów"}
SUPPORT_LABELS = {
    "GRANT": "dotacja",
    "LUMP_SUM": "dotacja ryczałtowa",
    "CASCADE_GRANT": "grant kaskadowy",
    "LOAN": "pożyczka",
    "VOUCHER": "bon",
    "OTHER": "inna forma",
}
THEME_LABELS = {
    "DIGITALISATION": "cyfryzacja",
    "R_AND_D": "B+R",
    "ENERGY_EFFICIENCY": "efektywność energetyczna",
    "RENEWABLES": "OZE",
    "EXPORT": "eksport",
    "TRAINING": "szkolenia",
    "INVESTMENT": "inwestycje",
    "STARTUP": "startupy",
    "OTHER": "inne",
}

# Startups in Polish and EU programmes are usually companies up to 5 years old
STARTUP_MAX_AGE_YEARS = 5
# De minimis ceiling from 2024: 300 000 EUR over three rolling years (Regulation 2023/2831)
DE_MINIMIS_LIMIT_EUR = 300_000
DE_MINIMIS_WARN_SHARE = 0.8
DEADLINE_SOON_DAYS = 14


def _money(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ") + " zł"


def _range(low: float | None, high: float | None) -> str:
    if low is not None and high is not None:
        return f"{_money(low)}–{_money(high)}"
    if low is not None:
        return f"od {_money(low)}"
    if high is not None:
        return f"do {_money(high)}"
    return "bez limitu"


def _years_between(start: date, end: date) -> int:
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def _pkd_key(code: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", code.upper())


def _strictest(criteria) -> str:
    return HARD if any(c.strictness == HARD for c in criteria) else SOFT


# --- eligibility -------------------------------------------------------------------------------


def status_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult:
    if call.status == "closed" or (call.closes_at is not None and call.closes_at < today):
        return RuleResult("STATUS", Outcome.FAIL, "Nabór jest już zamknięty.", HARD)
    if call.status == "announced" or (call.opens_at is not None and call.opens_at > today):
        when = ""
        if call.opens_at is not None:
            when = f" od {'około ' if call.approximate_deadline else ''}{call.opens_at.isoformat()}"
        return RuleResult("STATUS", Outcome.INFO, f"Nabór planowany{when}.", HARD)
    if call.status == "unknown" and call.opens_at is None and call.closes_at is None:
        return RuleResult("STATUS", Outcome.UNKNOWN, "Źródło nie podaje terminów naboru.", HARD)
    return RuleResult("STATUS", Outcome.PASS, "Nabór trwa.", HARD)


def audience_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """May a company like this one apply at all? Answers from the call's list of applicant types."""
    if not call.beneficiaries:
        return None  # SIZE says what the sources know about companies
    strictness = _set_strictness(call.beneficiaries_confidence)
    said = _origin(call.beneficiaries_confidence)
    labels = ", ".join(BENEFICIARY_TYPES.get(code, (code, "maybe"))[0] for code in call.beneficiaries)
    business = {BENEFICIARY_TYPES.get(code, (code, "maybe"))[1] for code in call.beneficiaries}
    if "yes" in business or set(call.beneficiaries) & set(company.applicant_types):
        return RuleResult("AUDIENCE", Outcome.PASS, f"Wnioskodawcy: {labels}{said}.", strictness)
    if "maybe" in business:
        return RuleResult(
            "AUDIENCE",
            Outcome.UNKNOWN,
            f"Wnioskodawcy: {labels}{said}. Sprawdź, czy Twoja firma do nich należy.",
            strictness,
        )
    return RuleResult(
        "AUDIENCE", Outcome.FAIL, f"Nabór dla: {labels}{said}; firmy nie składają wniosków.", strictness
    )


def selection_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """A non-competitive call names its applicant in advance: a company applies only if it is that applicant, or gets
    support from it as a final recipient (grants, vouchers)."""
    designated = call.criteria_for("DESIGNATED_APPLICANT")
    if designated:
        said = _said(designated)
        if any(c.value_text == "with_final_recipients" for c in designated):
            return RuleResult(
                "SELECTION",
                Outcome.INFO,
                f"Wnioskodawca jest wskazany z góry, a firmy dostają wsparcie od niego jako grantobiorcy{said}.",
            )
        return RuleResult(
            "SELECTION",
            Outcome.FAIL,
            f"Nabór niekonkurencyjny: wnioskodawca jest wskazany z góry{said}.",
            _strictest(designated),
        )
    if call.selection_mode == "non_competitive":
        if call.support_form == "CASCADE_GRANT":
            return RuleResult(
                "SELECTION", Outcome.INFO, "Nabór niekonkurencyjny operatora: firmy dostają od niego granty."
            )
        return RuleResult(
            "SELECTION",
            Outcome.FAIL,
            "Nabór niekonkurencyjny: wnioskodawca jest zwykle wskazany z góry. Sprawdź w regulaminie, kto składa wniosek.",
            SOFT,
        )
    if call.selection_mode == "rolling":
        return RuleResult("SELECTION", Outcome.INFO, "Nabór ciągły: wnioski są oceniane w kolejności wpływu.")
    return None


def size_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult:
    criteria = call.criteria_for("SIZE")
    if not criteria and "any_entity" in call.beneficiaries:
        strictness = _set_strictness(call.beneficiaries_confidence)
        said = _origin(call.beneficiaries_confidence)
        return RuleResult("SIZE", Outcome.PASS, f"Nabór dla każdego podmiotu, bez względu na wielkość{said}.", strictness)
    if not criteria:
        return RuleResult("SIZE", Outcome.UNKNOWN, "Źródło nie podaje, dla jakiej wielkości firm jest nabór.", HARD)
    strictness = _strictest(criteria)
    if any(c.operator == "flag" and c.value_text == "no" for c in criteria):
        return RuleResult("SIZE", Outcome.FAIL, "Nabór nie jest skierowany do przedsiębiorców.", strictness)
    allowed = sorted({c.value_text for c in criteria if c.operator == "in" and c.value_text}, key=list(SIZE_LABELS).index)
    size = SIZE_CODES.get((company.size or "").upper())
    if size is None:
        return RuleResult("SIZE", Outcome.UNKNOWN, "Nie znamy wielkości firmy: uzupełnij zatrudnienie i obroty.", strictness)
    labels = ", ".join(SIZE_LABELS[s] for s in allowed)
    if size not in allowed:
        return RuleResult(
            "SIZE", Outcome.FAIL, f"Nabór dla firm: {labels}; Twoja firma jest {SIZE_LABELS[size]}.", strictness
        )
    if company.has_linked_enterprises:
        return RuleResult(
            "SIZE",
            Outcome.UNKNOWN,
            "Wielkość pasuje, ale firmy powiązane mogą zmienić status MŚP: policz ją razem z nimi.",
            strictness,
        )
    if strictness == SOFT:
        return RuleResult("SIZE", Outcome.PASS, f"Wielkość firmy pasuje (z opisu grupy docelowej: {labels}).", SOFT)
    return RuleResult("SIZE", Outcome.PASS, f"Wielkość firmy pasuje ({labels}).", strictness)


def region_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult:
    regions = set(call.regions)
    voivodeship = company.target_voivodeship
    if not regions:
        return RuleResult("REGION", Outcome.UNKNOWN, "Źródło nie podaje obszaru naboru.", HARD, fit=0.3)
    strictness = _strictness_of(call.regions_confidence)
    read = READ_FROM_TEXT if strictness == SOFT else ""
    if voivodeship is None:
        return RuleResult("REGION", Outcome.UNKNOWN, "Nie znamy województwa projektu.", strictness, fit=0.3)
    if voivodeship in regions:
        return RuleResult(
            "REGION", Outcome.PASS, f"Nabór regionalny dla woj. {voivodeship}{read}.", strictness, fit=1.0
        )
    if "country" in regions:
        return RuleResult("REGION", Outcome.PASS, f"Nabór ogólnopolski{read}.", strictness, fit=0.7)
    if "eu" in regions:
        return RuleResult(
            "REGION", Outcome.PASS, f"Nabór unijny, otwarty dla firm z całej UE{read}.", strictness, fit=0.5
        )
    listed = ", ".join(sorted(regions))
    return RuleResult(
        "REGION", Outcome.FAIL, f"Nabór dla woj. {listed}{read}; projekt jest w woj. {voivodeship}.", strictness, fit=0.0
    )


def area_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """Places narrower than a voivodeship (counties, municipalities, subregions, Eastern Poland) where the project must
    be. The loader resolves them to TERYT code prefixes; a place it could not resolve is never assumed to match."""
    if not call.areas:
        return None
    strictness = _set_strictness(call.areas_confidence)
    said = _origin(call.areas_confidence)
    names = ", ".join(area.name for area in call.areas)
    teryt = company.target_teryt
    if teryt is None:
        return RuleResult(
            "AREA", Outcome.UNKNOWN, f"Projekt musi być na obszarze: {names}{said}. Wskaż gminę projektu.", SOFT
        )
    inside = [area.name for area in call.areas if any(teryt.startswith(unit) for unit in area.units)]
    if inside:
        return RuleResult("AREA", Outcome.PASS, f"Projekt jest na obszarze naboru: {', '.join(inside)}{said}.", strictness)
    if any(not area.units for area in call.areas):
        return RuleResult(
            "AREA",
            Outcome.UNKNOWN,
            f"Projekt musi być na obszarze: {names}{said}. Sprawdź, czy Twoja gmina do niego należy.",
            SOFT,
        )
    return RuleResult("AREA", Outcome.FAIL, f"Nabór tylko dla obszaru: {names}{said}; projekt jest poza nim.", strictness)


def pkd_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """The call's PKD mean the project's activity: the project's code when the company gave one, else its own codes."""
    if not call.pkd and not call.pkd_excluded:
        return None  # few sources publish PKD: say nothing rather than add noise to every call
    codes = company.target_pkd
    whose = "projekt ma" if company.project is not None and company.project.pkd else "firma ma"
    if call.pkd_excluded:
        excluded = _excluded_pkd(company, call, codes, whose)
        if excluded is not None:
            return excluded
    if not call.pkd:
        strictness = _strictness_of(call.pkd_excluded_confidence)
        said = _origin(call.pkd_excluded_confidence)
        return RuleResult("PKD", Outcome.PASS, f"PKD nie jest wyłączone z naboru{said}.", strictness)
    strictness = _strictness_of(call.pkd_confidence)
    if not codes:
        return RuleResult("PKD", Outcome.UNKNOWN, "Nie znamy kodów PKD firmy.", strictness)
    if call.pkd_confidence == INFERRED:
        return _guessed_pkd(codes, call, whose)
    read = _origin(call.pkd_confidence) if strictness == SOFT or call.pkd_confidence == DOCUMENT else ""
    allowed = [_pkd_key(code) for code in call.pkd]
    for own in codes:
        key = _pkd_key(own)
        if any(key.startswith(prefix) for prefix in allowed if prefix):
            return RuleResult("PKD", Outcome.PASS, f"PKD {own} mieści się w zakresie naboru{read}.", strictness)
    return RuleResult(
        "PKD",
        Outcome.FAIL,
        f"Nabór dla PKD {', '.join(call.pkd)}{read}; {whose} {', '.join(codes)}.",
        strictness,
    )


def _excluded_pkd(company: CompanyFacts, call: CallFacts, codes: tuple[str, ...], whose: str) -> RuleResult | None:
    """A code the call rules out excludes the project when it is the project's code, or every code the company has;
    when only some of the company's codes are out, the project may still be in another one."""
    if not codes:
        return RuleResult("PKD", Outcome.UNKNOWN, "Nie znamy kodów PKD firmy.", SOFT)
    strictness = _strictness_of(call.pkd_excluded_confidence)
    said = _origin(call.pkd_excluded_confidence)
    excluded = [_pkd_key(code) for code in call.pkd_excluded]
    hit = [own for own in codes if any(_pkd_key(own).startswith(prefix) for prefix in excluded if prefix)]
    if not hit:
        return None
    if len(hit) == len(codes):
        return RuleResult(
            "PKD", Outcome.FAIL, f"Nabór wyklucza PKD {', '.join(call.pkd_excluded)}{said}; {whose} {', '.join(hit)}.",
            strictness,
        )
    return RuleResult(
        "PKD",
        Outcome.UNKNOWN,
        f"Nabór wyklucza PKD {', '.join(hit)}{said}: projekt musi dotyczyć innej działalności firmy.",
        SOFT,
    )


def _guessed_pkd(codes: tuple[str, ...], call: CallFacts, whose: str) -> RuleResult:
    """A guessed code is only as good as its division: "03.12.Z" means "fishing", not that subclass.
    No match only informs, since the line of business is the ACTIVITY rule's question."""
    divisions = {_pkd_key(code)[:2] for code in call.pkd}
    for own in codes:
        if _pkd_key(own)[:2] in divisions:
            return RuleResult("PKD", Outcome.PASS, f"PKD {own} pasuje do branży naboru{GUESSED_FROM_TEXT}.", SOFT)
    return RuleResult(
        "PKD",
        Outcome.INFO,
        f"Nabór prawdopodobnie dla PKD {', '.join(call.pkd)}{GUESSED_FROM_TEXT}; {whose} {', '.join(codes)}.",
        SOFT,
    )


def activity_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """Does the company work in the line of business the call is for? Soft: the call's side is a guess."""
    if not call.activity_profiles:
        return None  # open to any line of business, or nobody could tell
    guessed = GUESSED_FROM_TEXT if call.activity_confidence == INFERRED else ""
    if not company.activity_profiles:
        return RuleResult("ACTIVITY", Outcome.UNKNOWN, "Nie znamy profilu działalności firmy.", SOFT)
    common = [code for code in company.activity_profiles if code in call.activity_profiles]
    if not common:
        return RuleResult(
            "ACTIVITY",
            Outcome.FAIL,
            f"Nabór dla: {_labels(call.activity_profiles)}{guessed}; firma: {_labels(company.activity_profiles)}.",
            SOFT,
            fit=0.0,
        )
    fit = 0.6 + 0.4 * len(common) / len(call.activity_profiles)
    return RuleResult("ACTIVITY", Outcome.PASS, f"Branża pasuje: {_labels(common)}{guessed}.", SOFT, fit=fit)


def group_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    groups = set(call.groups)
    non_enterprise = groups & set(NON_ENTERPRISE_LABELS)
    if non_enterprise and not groups & ENTERPRISE_GROUPS and "consortium" not in groups:
        who = " i ".join(NON_ENTERPRISE_LABELS[g] for g in sorted(non_enterprise))
        return RuleResult("GROUP", Outcome.FAIL, f"Nabór jest dla {who}, nie dla firm.", HARD)
    if "startup" in groups and not call.criteria_for("COMPANY_AGE"):
        # COMPANY_AGE carries the call's own limit; the 5 years here are only the usual one
        if company.started_on is None:
            return RuleResult("GROUP", Outcome.UNKNOWN, "Nabór dla startupów: podaj datę założenia firmy.", SOFT)
        age = _years_between(company.started_on, today)
        if age > STARTUP_MAX_AGE_YEARS:
            return RuleResult(
                "GROUP", Outcome.FAIL, f"Nabór dla startupów, a firma działa {age} lat.", SOFT
            )
        return RuleResult("GROUP", Outcome.PASS, "Nabór dla startupów: firma jest młoda.", SOFT)
    if "consortium" in groups:
        return RuleResult("GROUP", Outcome.INFO, "Nabór dla konsorcjów: potrzebny partner.", SOFT)
    return None


def exclusions_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None:
        return None
    hard = {
        "in_difficulty": "firma w trudnej sytuacji",
        "recovery_order_pending": "niezwrócona pomoc publiczna",
        "sanctions_links": "powiązania objęte sankcjami",
    }
    found = [label for name, label in hard.items() if getattr(project, name) == "YES"]
    if found:
        return RuleResult("EXCLUSIONS", Outcome.FAIL, f"Wykluczenie z pomocy publicznej: {', '.join(found)}.", HARD)
    if project.tax_or_zus_arrears == "YES":
        return RuleResult(
            "EXCLUSIONS", Outcome.FAIL, "Zaległości w podatkach lub ZUS: spłać je przed złożeniem wniosku.", SOFT
        )
    unknown = [name for name in (*hard, "tax_or_zus_arrears") if getattr(project, name) == "UNKNOWN"]
    if unknown:
        return RuleResult("EXCLUSIONS", Outcome.UNKNOWN, "Nie wszystkie oświadczenia o wykluczeniach są wypełnione.", SOFT)
    return RuleResult("EXCLUSIONS", Outcome.PASS, "Brak przesłanek wykluczenia.", HARD)


def incentive_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """Incentive effect: state aid pays only for work started after the application. The regulamin's own rule
    (PROJECT_START) may exclude; without it the usual rule only warns."""
    project = company.project
    if project is None:
        return None
    stated = call.criteria_for("PROJECT_START")
    said = _said(stated)
    if project.already_started == "YES":
        if stated:
            return RuleResult(
                "INCENTIVE",
                Outcome.FAIL,
                f"Prace mogą się zacząć dopiero po złożeniu wniosku{said}, a projekt już się zaczął.",
                _strictest(stated),
            )
        return RuleResult(
            "INCENTIVE",
            Outcome.FAIL,
            "Projekt już się zaczął: większość naborów finansuje tylko prace rozpoczęte po złożeniu wniosku.",
            SOFT,
        )
    if project.planned_start is None or call.status == "closed":
        return None
    # The earliest day an application can go in
    first_day = max(today, call.opens_at) if call.opens_at else today
    if project.planned_start >= first_day:
        return None
    message = (
        f"Planujesz start {project.planned_start.isoformat()}, a wniosek można złożyć najwcześniej "
        f"{first_day.isoformat()}"
    )
    if stated:
        return RuleResult(
            "INCENTIVE", Outcome.FAIL, f"{message}; prace muszą się zacząć po złożeniu wniosku{said}.", SOFT
        )
    return RuleResult(
        "INCENTIVE", Outcome.INFO, f"{message}: prace rozpoczęte wcześniej zwykle nie są finansowane.", SOFT
    )


def de_minimis_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or project.de_minimis_last_3_years_eur is None:
        return None
    if set(call.regions) == {"eu"}:
        return None  # grants paid directly by the Commission are not state aid
    bases = call.criteria_for("AID_BASIS")
    named = {c.value_text for c in bases}
    if named and "de_minimis" not in named:
        return None  # the regulamin names another legal basis: the de minimis limit does not apply
    used = project.de_minimis_last_3_years_eur
    if used >= DE_MINIMIS_LIMIT_EUR:
        if named == {"de_minimis"}:
            return RuleResult(
                "DE_MINIMIS",
                Outcome.FAIL,
                f"Nabór udziela pomocy de minimis{_said(bases)}, a limit 300 000 EUR jest wyczerpany.",
                _strictest(bases),
            )
        return RuleResult("DE_MINIMIS", Outcome.FAIL, "Limit pomocy de minimis (300 000 EUR) jest wyczerpany.", SOFT)
    if used >= DE_MINIMIS_LIMIT_EUR * DE_MINIMIS_WARN_SHARE:
        left = DE_MINIMIS_LIMIT_EUR - used
        return RuleResult("DE_MINIMIS", Outcome.INFO, f"Z limitu de minimis zostało {left:,.0f} EUR.".replace(",", " "))
    return None


def own_contribution_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    required = [c.value_num for c in call.criteria_for("OWN_CONTRIBUTION") if c.value_num is not None]
    if not required:
        return None
    need = max(required)
    project = company.project
    if project is None or project.own_contribution_percent is None:
        return RuleResult("OWN_CONTRIBUTION", Outcome.UNKNOWN, f"Nabór wymaga wkładu własnego od {need:.0f}%.", SOFT)
    if project.own_contribution_percent >= need:
        return RuleResult("OWN_CONTRIBUTION", Outcome.PASS, f"Wkład własny {project.own_contribution_percent:.0f}% wystarcza.")
    return RuleResult(
        "OWN_CONTRIBUTION",
        Outcome.FAIL,
        f"Nabór wymaga wkładu od {need:.0f}%, deklarujesz {project.own_contribution_percent:.0f}%.",
        SOFT,
    )


def _bounds(criteria) -> tuple[float | None, float | None]:
    """The narrowest range the criteria allow: gte/lte/between rows of one code."""
    lows = [c.value_num for c in criteria if c.operator in ("gte", "between") and c.value_num is not None]
    highs = [c.value_num for c in criteria if c.operator == "lte" and c.value_num is not None]
    highs += [c.value_num_to for c in criteria if c.operator == "between" and c.value_num_to is not None]
    return (max(lows) if lows else None, min(highs) if highs else None)


def _months(months: float) -> str:
    months = int(months)
    if months % 12 == 0:
        years = months // 12
        return f"{years} {'rok' if years == 1 else 'lata' if 2 <= years % 10 <= 4 and not 12 <= years % 100 <= 14 else 'lat'}"
    return f"{months} mies."


def _months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)


def company_age_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    criteria = call.criteria_for("COMPANY_AGE")
    if not criteria:
        return None
    low, high = _bounds(criteria)
    said = _said(criteria)
    strictness = _strictest(criteria)
    limit = " i ".join(
        part
        for part in (f"co najmniej {_months(low)}" if low else "", f"najwyżej {_months(high)}" if high else "")
        if part
    )
    if company.started_on is None:
        return RuleResult(
            "COMPANY_AGE", Outcome.UNKNOWN, f"Firma musi działać {limit}{said}: podaj datę rozpoczęcia działalności.", SOFT
        )
    age = _months_between(company.started_on, today)
    if low is not None and age < low:
        return RuleResult(
            "COMPANY_AGE", Outcome.FAIL, f"Firma musi działać {limit}{said}; Twoja działa {_months(age)}.", strictness
        )
    if high is not None and age > high:
        return RuleResult(
            "COMPANY_AGE", Outcome.FAIL, f"Firma może działać {limit}{said}; Twoja działa {_months(age)}.", strictness
        )
    return RuleResult("COMPANY_AGE", Outcome.PASS, f"Wiek firmy pasuje ({limit}{said}).", strictness)


def fiscal_years_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    criteria = call.criteria_for("FISCAL_YEARS")
    need = max((c.value_num for c in criteria if c.value_num is not None), default=None)
    if need is None:
        return None
    need = int(need)
    said = _said(criteria)
    if company.started_on is None:
        return RuleResult(
            "FISCAL_YEARS", Outcome.UNKNOWN, f"Nabór wymaga {need} zamkniętych lat obrotowych{said}.", SOFT
        )
    # Calendar fiscal years that ended before today. A business started in the second half of a year may join its
    # first fiscal year with the next one, so a count that just reaches the need is not proof.
    closed = max(0, today.year - company.started_on.year)
    if closed < need:
        return RuleResult(
            "FISCAL_YEARS",
            Outcome.FAIL,
            f"Nabór wymaga {need} zamkniętych lat obrotowych{said}; firma ma najwyżej {closed}.",
            _strictest(criteria),
        )
    if closed == need and company.started_on.month >= 7:
        return RuleResult(
            "FISCAL_YEARS",
            Outcome.UNKNOWN,
            f"Nabór wymaga {need} zamkniętych lat obrotowych{said}: sprawdź, czy pierwszy rok nie był wydłużony.",
            SOFT,
        )
    return RuleResult(
        "FISCAL_YEARS",
        Outcome.PASS,
        f"Firma ma wymagane zamknięte lata obrotowe (co najmniej {need}){said}.",
        _strictest(criteria),
    )


def project_value_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    criteria = call.criteria_for("PROJECT_VALUE")
    if not criteria:
        return None
    factor = rate if any(c.value_text == "EUR" for c in criteria) else 1.0
    low, high = _bounds(criteria)
    low = None if low is None else low * factor
    high = None if high is None else high * factor
    said = _said(criteria)
    wanted = f"Koszty kwalifikowalne projektu: {_range(low, high)}{said}"
    cost = None if company.project is None else company.project.total_cost_pln
    if cost is None:
        return RuleResult("PROJECT_VALUE", Outcome.UNKNOWN, f"{wanted}. Podaj wartość projektu.", SOFT)
    if (low is not None and cost < low) or (high is not None and cost > high):
        return RuleResult(
            "PROJECT_VALUE", Outcome.FAIL, f"{wanted}; Twój projekt: {_money(cost)}.", _strictest(criteria)
        )
    return RuleResult("PROJECT_VALUE", Outcome.PASS, f"{wanted}; Twój projekt się mieści.", _strictest(criteria))


def consortium_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """Partners are the company's choice, so a missing one only warns: it can still find them before applying."""
    criteria = call.criteria_for("CONSORTIUM")
    if not criteria:
        return None
    kinds = {c.value_text for c in call.criteria_for("CONSORTIUM_PARTNER")}
    least = max((c.value_num for c in criteria if c.value_num is not None), default=None)
    need = "Nabór wymaga konsorcjum"
    if least:
        need += f" (co najmniej {int(least)} podmioty z liderem)"
    if "research_body" in kinds:
        need += ", z uczelnią lub instytutem badawczym"
    if "foreign" in kinds:
        need += ", z partnerem zagranicznym"
    need += _said(criteria)
    project = company.project
    if project is None or project.partners is None:
        return RuleResult("CONSORTIUM", Outcome.UNKNOWN, f"{need}. Zaznacz, czy masz partnerów.", SOFT)
    if project.partners == "NO":
        return RuleResult("CONSORTIUM", Outcome.FAIL, f"{need}; nie planujesz partnerów.", SOFT)
    if "foreign" in kinds and project.partners != "INTERNATIONAL":
        return RuleResult("CONSORTIUM", Outcome.FAIL, f"{need}; planujesz tylko partnerów z Polski.", SOFT)
    if "research_body" in kinds and project.research_partner != "YES":
        outcome = Outcome.FAIL if project.research_partner == "NO" else Outcome.UNKNOWN
        return RuleResult("CONSORTIUM", outcome, f"{need}; nie masz jeszcze partnera naukowego.", SOFT)
    return RuleResult("CONSORTIUM", Outcome.PASS, f"{need}; planujesz partnerów.", SOFT)


RD_LABELS = {"RD_WORKS": "prace B+R", "RD_IMPLEMENTATION": "wdrożenie wyników B+R", "NONE": "bez B+R"}


def rd_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """The project is the company's to shape: a call for R&D work it does not plan only warns."""
    criteria = call.criteria_for("RD")
    if not criteria:
        return None
    least = max((c.value_num for c in criteria if c.value_num is not None), default=None)
    need = "Projekt musi obejmować prace B+R"
    if least:
        need += f", od TRL {int(least)}"
    need += _said(criteria)
    project = company.project
    if project is None or project.rd_scope is None:
        return RuleResult("RD", Outcome.UNKNOWN, f"{need}. Zaznacz, czy projekt je obejmuje.", SOFT)
    if project.rd_scope != "RD_WORKS":
        return RuleResult("RD", Outcome.FAIL, f"{need}; Twój projekt: {RD_LABELS[project.rd_scope]}.", SOFT)
    if least and project.trl is not None and project.trl < least:
        return RuleResult("RD", Outcome.FAIL, f"{need}; deklarujesz TRL {project.trl}.", SOFT)
    return RuleResult("RD", Outcome.PASS, f"{need}; projekt obejmuje prace B+R.", SOFT)


def specialisation_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    criteria = call.criteria_for("SPECIALISATION")
    schemes = {c.value_text for c in criteria}
    if not schemes:
        return None
    said = _said(criteria)
    project = company.project
    results: list[RuleResult] = []
    if "KIS" in schemes:
        chosen = () if project is None else project.specialisations
        if chosen:
            names = ", ".join(SPECIALISATIONS.get(code, code) for code in chosen)
            results.append(RuleResult("SPECIALISATION", Outcome.PASS, f"Projekt wpisuje się w KIS: {names}{said}.", SOFT))
        else:
            results.append(
                RuleResult(
                    "SPECIALISATION",
                    Outcome.UNKNOWN,
                    f"Projekt musi wpisywać się w krajową inteligentną specjalizację{said}: wskaż ją.",
                    SOFT,
                )
            )
    if "RIS" in schemes:
        fit = "UNKNOWN" if project is None else project.ris_fit
        outcome = {"YES": Outcome.PASS, "NO": Outcome.FAIL}.get(fit, Outcome.UNKNOWN)
        message = {
            Outcome.PASS: f"Projekt wpisuje się w regionalną specjalizację{said}.",
            Outcome.FAIL: f"Projekt musi wpisywać się w regionalną specjalizację{said}; deklarujesz, że się nie wpisuje.",
            Outcome.UNKNOWN: f"Projekt musi wpisywać się w regionalną specjalizację województwa{said}.",
        }[outcome]
        results.append(RuleResult("SPECIALISATION", outcome, message, SOFT))
    order = (Outcome.FAIL, Outcome.UNKNOWN, Outcome.PASS)
    return min(results, key=lambda r: order.index(r.outcome))


def project_end_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    ends = sorted(c.value_text for c in call.criteria_for("PROJECT_END") if c.value_text)
    if not ends:
        return None
    said = _said(call.criteria_for("PROJECT_END"))
    return RuleResult("PROJECT_END", Outcome.INFO, f"Projekt musi się zakończyć do {ends[0]}{said}.")


# --- relevance ---------------------------------------------------------------------------------


def _intensity(company: CompanyFacts, call: CallFacts) -> tuple[float, str] | None:
    """The highest aid intensity, in %, the call allows this company, with where it comes from."""
    size = SIZE_CODES.get((company.size or "").upper())
    by_size = [c for c in call.criteria_for("AID_INTENSITY_SIZE") if c.value_text == size and c.value_num is not None]
    if by_size:
        return min(c.value_num for c in by_size), f"dla {SIZE_FOR[size]}{_said(by_size)}"
    _, high = _bounds(call.criteria_for("AID_INTENSITY"))
    if high is not None:
        return high, f"dla naboru{_said(call.criteria_for('AID_INTENSITY'))}"
    bases = {c.value_text for c in call.criteria_for("AID_BASIS")}
    if bases == {"gber_regional"} and company.regional_aid_percent is not None:
        return company.regional_aid_percent, "wg mapy pomocy regionalnej dla miejsca projektu"
    return None


def funding_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    """How much the call could pay for the declared project: intensity × eligible cost, capped by the call's maximum."""
    project = company.project
    if project is None or project.total_cost_pln is None:
        return None
    intensity = _intensity(company, call)
    if intensity is None:
        return None
    percent, source = intensity
    grant = project.total_cost_pln * percent / 100
    factor = rate if call.currency == "EUR" else 1.0
    cap = ""
    if call.amount_max is not None and grant > call.amount_max * factor:
        grant = call.amount_max * factor
        cap = ", tyle wynosi limit naboru"
    return RuleResult(
        "FUNDING",
        Outcome.INFO,
        f"Przy kosztach {_money(project.total_cost_pln)} i dofinansowaniu do {percent:.0f}% ({source}): "
        f"do {_money(grant)}{cap}.",
    )


def cost_type_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or not project.cost_types or not call.cost_types:
        return None
    said = _origin(call.cost_types_confidence)
    common = [code for code in project.cost_types if code in call.cost_types]
    missing = [code for code in project.cost_types if code not in call.cost_types]
    if not common:
        return RuleResult(
            "COST_TYPE", Outcome.INFO, f"Nabór nie finansuje wydatków, które planujesz{said}.", SOFT, fit=0.0
        )
    fit = len(common) / len(project.cost_types)
    if missing:
        labels = ", ".join(COST_TYPES.get(code, code).lower() for code in missing)
        return RuleResult(
            "COST_TYPE", Outcome.PASS, f"Nabór sfinansuje część wydatków; nie: {labels}{said}.", SOFT, fit=fit
        )
    return RuleResult("COST_TYPE", Outcome.PASS, f"Nabór finansuje wszystkie planowane wydatki{said}.", SOFT, fit=fit)


def amount_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or (project.amount_min_pln is None and project.amount_max_pln is None):
        return None
    if call.amount_min is None and call.amount_max is None:
        return RuleResult("AMOUNT", Outcome.UNKNOWN, "Nabór nie podaje kwot dofinansowania.", SOFT, fit=0.5)
    factor = rate if call.currency == "EUR" else 1.0
    low = None if call.amount_min is None else call.amount_min * factor
    high = None if call.amount_max is None else call.amount_max * factor
    want_low = project.amount_min_pln or 0.0
    want_high = project.amount_max_pln if project.amount_max_pln is not None else float("inf")
    if (low or 0.0) <= want_high and want_low <= (high if high is not None else float("inf")):
        return RuleResult("AMOUNT", Outcome.PASS, f"Kwota naboru {_range(low, high)} pasuje do potrzeb.", SOFT, fit=1.0)
    return RuleResult(
        "AMOUNT",
        Outcome.FAIL,
        f"Nabór daje {_range(low, high)}, szukasz {_range(project.amount_min_pln, project.amount_max_pln)}.",
        SOFT,
        fit=0.0,
    )


def support_form_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or not project.support_forms:
        return None
    if call.support_form in (None, "", "OTHER"):
        return RuleResult("SUPPORT_FORM", Outcome.UNKNOWN, "Źródło nie podaje formy wsparcia.", SOFT, fit=0.5)
    label = SUPPORT_LABELS.get(call.support_form, call.support_form)
    if call.support_form in project.support_forms:
        return RuleResult("SUPPORT_FORM", Outcome.PASS, f"Forma wsparcia: {label}.", SOFT, fit=1.0)
    wanted = ", ".join(SUPPORT_LABELS.get(f, f) for f in project.support_forms)
    return RuleResult("SUPPORT_FORM", Outcome.FAIL, f"Nabór oferuje: {label}; szukasz: {wanted}.", SOFT, fit=0.0)


def theme_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or not project.themes:
        return None
    if not call.themes:
        return RuleResult("THEME", Outcome.UNKNOWN, "Nie rozpoznaliśmy tematyki naboru.", SOFT, fit=0.3)
    common = [t for t in project.themes if t in call.themes]
    if not common:
        labels = ", ".join(THEME_LABELS.get(t, t) for t in call.themes)
        return RuleResult("THEME", Outcome.INFO, f"Tematyka naboru ({labels}) nie pokrywa się z projektem.", SOFT, fit=0.0)
    fit = 0.6 + 0.4 * len(common) / len(project.themes)
    labels = ", ".join(THEME_LABELS.get(t, t) for t in common)
    return RuleResult("THEME", Outcome.PASS, f"Tematyka pasuje: {labels}.", SOFT, fit=fit)


def deadline_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    if call.closes_at is None:
        return RuleResult("DEADLINE", Outcome.UNKNOWN, "Brak daty zakończenia naboru.", SOFT, fit=0.5)
    if call.closes_at < today:
        return None  # STATUS already says it is closed
    start = max(today, call.opens_at) if call.opens_at else today
    days = (call.closes_at - start).days
    approx = "około " if call.approximate_deadline else ""
    if call.opens_at is not None and call.opens_at > today:
        return RuleResult("DEADLINE", Outcome.PASS, f"Termin {approx}{call.closes_at.isoformat()}.", SOFT, fit=0.8)
    if days <= DEADLINE_SOON_DAYS:
        return RuleResult(
            "DEADLINE", Outcome.INFO, f"Zostało tylko {days} dni (do {call.closes_at.isoformat()}).", SOFT, fit=0.4
        )
    fit = 1.0 if days >= 30 else 0.7
    return RuleResult("DEADLINE", Outcome.PASS, f"Termin {approx}{call.closes_at.isoformat()} ({days} dni).", SOFT, fit=fit)


RULES: tuple[Rule, ...] = (
    status_rule,
    audience_rule,
    selection_rule,
    size_rule,
    region_rule,
    area_rule,
    pkd_rule,
    activity_rule,
    group_rule,
    company_age_rule,
    fiscal_years_rule,
    project_value_rule,
    consortium_rule,
    rd_rule,
    specialisation_rule,
    exclusions_rule,
    incentive_rule,
    de_minimis_rule,
    own_contribution_rule,
    project_end_rule,
    amount_rule,
    funding_rule,
    support_form_rule,
    theme_rule,
    cost_type_rule,
    deadline_rule,
)
