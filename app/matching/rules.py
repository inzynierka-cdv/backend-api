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
from app.matching.facts import CallFacts, CompanyFacts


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


Rule = Callable[[CompanyFacts, CallFacts, date, float], RuleResult | None]

# Facts a language model read from the call's text (confidence 'llm' in gold) may be wrong: they warn, never exclude.
# 'inferred' is weaker still: the model guessed them from who may apply, the text does not state them.
LLM = "llm"
INFERRED = "inferred"
READ_FROM_TEXT = " (odczytane z opisu naboru)"
GUESSED_FROM_TEXT = " (oszacowane z opisu naboru)"


def _strictness_of(confidence: str | None) -> str:
    return SOFT if confidence in (LLM, INFERRED) else HARD


def _labels(codes) -> str:
    return ", ".join(ACTIVITY_PROFILES.get(code, code) for code in codes)

SIZE_CODES = {"MICRO": "micro", "SMALL": "small", "MEDIUM": "medium", "LARGE": "large"}
SIZE_LABELS = {"micro": "mikro", "small": "małe", "medium": "średnie", "large": "duże"}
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


def size_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult:
    criteria = call.criteria_for("SIZE")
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


def pkd_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    if not call.pkd:
        return None  # no source publishes PKD yet: say nothing rather than add noise to every call
    strictness = _strictness_of(call.pkd_confidence)
    if not company.pkd:
        return RuleResult("PKD", Outcome.UNKNOWN, "Nie znamy kodów PKD firmy.", strictness)
    if call.pkd_confidence == INFERRED:
        return _guessed_pkd(company, call)
    read = READ_FROM_TEXT if strictness == SOFT else ""
    allowed = [_pkd_key(code) for code in call.pkd]
    for own in company.pkd:
        key = _pkd_key(own)
        if any(key.startswith(prefix) for prefix in allowed if prefix):
            return RuleResult("PKD", Outcome.PASS, f"PKD {own} mieści się w zakresie naboru{read}.", strictness)
    return RuleResult(
        "PKD",
        Outcome.FAIL,
        f"Nabór dla PKD {', '.join(call.pkd)}{read}; firma ma {', '.join(company.pkd)}.",
        strictness,
    )


def _guessed_pkd(company: CompanyFacts, call: CallFacts) -> RuleResult:
    """A guessed code is only as good as its division: "03.12.Z" means "fishing", not that subclass.
    No match only informs, since the line of business is the ACTIVITY rule's question."""
    divisions = {_pkd_key(code)[:2] for code in call.pkd}
    for own in company.pkd:
        if _pkd_key(own)[:2] in divisions:
            return RuleResult("PKD", Outcome.PASS, f"PKD {own} pasuje do branży naboru{GUESSED_FROM_TEXT}.", SOFT)
    return RuleResult(
        "PKD",
        Outcome.INFO,
        f"Nabór prawdopodobnie dla PKD {', '.join(call.pkd)}{GUESSED_FROM_TEXT}; firma ma {', '.join(company.pkd)}.",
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
    if "startup" in groups:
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
    project = company.project
    if project is None or project.already_started != "YES":
        return None
    return RuleResult(
        "INCENTIVE",
        Outcome.FAIL,
        "Projekt już się zaczął: większość naborów finansuje tylko prace rozpoczęte po złożeniu wniosku.",
        SOFT,
    )


def de_minimis_rule(company: CompanyFacts, call: CallFacts, today: date, rate: float) -> RuleResult | None:
    project = company.project
    if project is None or project.de_minimis_last_3_years_eur is None:
        return None
    if set(call.regions) == {"eu"}:
        return None  # grants paid directly by the Commission are not state aid
    used = project.de_minimis_last_3_years_eur
    if used >= DE_MINIMIS_LIMIT_EUR:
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


# --- relevance ---------------------------------------------------------------------------------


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
    size_rule,
    region_rule,
    pkd_rule,
    activity_rule,
    group_rule,
    exclusions_rule,
    incentive_rule,
    de_minimis_rule,
    own_contribution_rule,
    amount_rule,
    support_form_rule,
    theme_rule,
    deadline_rule,
)
