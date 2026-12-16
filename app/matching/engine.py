"""Deterministic company-to-call matching: the same inputs and `today` always give the same output.

Two separate answers per call:

- eligibility (ELIGIBLE / MAYBE / NOT_ELIGIBLE) comes only from the rules' outcomes;
- score (0-100) ranks calls of the same eligibility by how well they fit the declared project.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from app.matching.facts import CallFacts, CompanyFacts
from app.matching.rules import HARD, LLM, RULES, Outcome, Rule, RuleResult

ELIGIBLE = "ELIGIBLE"
MAYBE = "MAYBE"
NOT_ELIGIBLE = "NOT_ELIGIBLE"

# Rules whose UNKNOWN keeps a call from being ELIGIBLE: without them we cannot say the company may apply.
# AUDIENCE answers only when the call lists its applicants, so its UNKNOWN means "only types a company may be".
KEY_RULES = ("AUDIENCE", "SIZE", "REGION")
# The key questions every call is asked: how much of them we could answer is the CONFIDENCE fit
CONFIDENCE_RULES = ("SIZE", "REGION")

# Relevance weights. Only rules that returned a fit take part; the rest of the weight is spread over them.
WEIGHTS: dict[str, float] = {
    "THEME": 35,
    "ACTIVITY": 20,
    "SUPPORT_FORM": 15,
    "AMOUNT": 15,
    "COST_TYPE": 15,
    "REGION": 10,
    "DEADLINE": 10,
    "CONFIDENCE": 15,
}

# A call the company cannot apply for never outranks one it can, whatever its theme.
NOT_ELIGIBLE_MAX_SCORE = 20
HEURISTIC_SIZE_PENALTY = 0.25
# A model reading the call's text is wrong less often than a regex, so it costs less certainty
LLM_SIZE_PENALTY = 0.1

CODE_ORDER = (
    "STATUS",
    "AUDIENCE",
    "SELECTION",
    "SIZE",
    "REGION",
    "AREA",
    "PKD",
    "ACTIVITY",
    "GROUP",
    "COMPANY_AGE",
    "FISCAL_YEARS",
    "PROJECT_VALUE",
    "CONSORTIUM",
    "RD",
    "SPECIALISATION",
    "EXCLUSIONS",
    "INCENTIVE",
    "DE_MINIMIS",
    "OWN_CONTRIBUTION",
    "PROJECT_END",
    "THEME",
    "COST_TYPE",
    "SUPPORT_FORM",
    "AMOUNT",
    "FUNDING",
    "DEADLINE",
)

_ELIGIBILITY_ORDER = {ELIGIBLE: 0, MAYBE: 1, NOT_ELIGIBLE: 2}
_REASON_ORDER = {
    (Outcome.FAIL, HARD): 0,
    (Outcome.FAIL, "soft"): 1,
    (Outcome.UNKNOWN, HARD): 2,
    (Outcome.UNKNOWN, "soft"): 3,
    (Outcome.INFO, HARD): 4,
    (Outcome.INFO, "soft"): 4,
    (Outcome.PASS, HARD): 5,
    (Outcome.PASS, "soft"): 5,
}


@dataclass(frozen=True)
class MatchResult:
    call: CallFacts
    eligibility: str
    score: int
    reasons: tuple[RuleResult, ...]


def verdict(results: Iterable[RuleResult]) -> str:
    results = list(results)
    if any(r.outcome == Outcome.FAIL and r.strictness == HARD for r in results):
        return NOT_ELIGIBLE
    if any(r.outcome == Outcome.FAIL for r in results):
        return MAYBE
    if any(r.outcome == Outcome.UNKNOWN and r.code in KEY_RULES for r in results):
        return MAYBE
    return ELIGIBLE


def confidence_fit(call: CallFacts, results: Iterable[RuleResult]) -> float:
    """Share of the key questions we could actually answer, lowered when the size was not stated outright."""
    by_code = {r.code: r for r in results}
    answered = sum(1 for code in CONFIDENCE_RULES if code in by_code and by_code[code].outcome != Outcome.UNKNOWN)
    fit = answered / len(CONFIDENCE_RULES)
    size_confidences = {c.confidence for c in call.criteria_for("SIZE")}
    if size_confidences == {LLM}:
        # gold keeps one confidence per code: these sizes come from the model, whatever the SME flag says
        fit -= LLM_SIZE_PENALTY
    elif call.for_sme_origin == "heuristic":
        fit -= HEURISTIC_SIZE_PENALTY
    return min(1.0, max(0.0, fit))


def score(call: CallFacts, results: Iterable[RuleResult], eligibility: str) -> int:
    results = list(results)
    fits = {r.code: r.fit for r in results if r.fit is not None and r.code in WEIGHTS}
    fits["CONFIDENCE"] = confidence_fit(call, results)
    total_weight = sum(WEIGHTS[code] for code in fits)
    value = sum(WEIGHTS[code] * fit for code, fit in fits.items()) / total_weight
    points = int(round(100 * value))
    if eligibility == NOT_ELIGIBLE:
        points = min(points, NOT_ELIGIBLE_MAX_SCORE)
    return points


def ordered_reasons(results: Iterable[RuleResult]) -> tuple[RuleResult, ...]:
    """Most important first: what excludes, what is uncertain, what is informative, what passed."""
    return tuple(
        sorted(
            results,
            key=lambda r: (
                _REASON_ORDER[(r.outcome, r.strictness)],
                CODE_ORDER.index(r.code) if r.code in CODE_ORDER else len(CODE_ORDER),
                r.code,
            ),
        )
    )


# The criteria each rule reads: a rule's answer shows the quote behind the first of them that has one
EVIDENCE_CODES: dict[str, tuple[str, ...]] = {
    "SIZE": ("SIZE",),
    "SELECTION": ("DESIGNATED_APPLICANT",),
    "COMPANY_AGE": ("COMPANY_AGE",),
    "FISCAL_YEARS": ("FISCAL_YEARS",),
    "PROJECT_VALUE": ("PROJECT_VALUE",),
    "CONSORTIUM": ("CONSORTIUM", "CONSORTIUM_PARTNER"),
    "RD": ("RD",),
    "SPECIALISATION": ("SPECIALISATION",),
    "INCENTIVE": ("PROJECT_START",),
    "DE_MINIMIS": ("AID_BASIS",),
    "OWN_CONTRIBUTION": ("OWN_CONTRIBUTION",),
    "PROJECT_END": ("PROJECT_END",),
    "FUNDING": ("AID_INTENSITY_SIZE", "AID_INTENSITY"),
}


def with_evidence(call: CallFacts, result: RuleResult) -> RuleResult:
    for code in EVIDENCE_CODES.get(result.code, ()):
        for criterion in call.criteria_for(code):
            if criterion.evidence:
                return replace(result, evidence=criterion.evidence, document_url=criterion.document_url)
    return result


def evaluate(
    company: CompanyFacts,
    call: CallFacts,
    today: date,
    eur_pln_rate: float,
    rules: tuple[Rule, ...] = RULES,
) -> MatchResult:
    results = [
        with_evidence(call, result)
        for rule in rules
        if (result := rule(company, call, today, eur_pln_rate)) is not None
    ]
    eligibility = verdict(results)
    return MatchResult(
        call=call,
        eligibility=eligibility,
        score=score(call, results, eligibility),
        reasons=ordered_reasons(results),
    )


def sort_key(match: MatchResult) -> tuple:
    closes = match.call.closes_at or date.max
    return (_ELIGIBILITY_ORDER[match.eligibility], -match.score, closes, match.call.id)


def rank(company: CompanyFacts, calls: Iterable[CallFacts], today: date, eur_pln_rate: float) -> list[MatchResult]:
    return sorted((evaluate(company, call, today, eur_pln_rate) for call in calls), key=sort_key)
