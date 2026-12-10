from dataclasses import replace
from datetime import date

import pytest

from app.matching.engine import (
    ELIGIBLE,
    MAYBE,
    NOT_ELIGIBLE,
    NOT_ELIGIBLE_MAX_SCORE,
    confidence_fit,
    evaluate,
    rank,
    verdict,
)
from app.matching.facts import CallFacts, CompanyFacts, Criterion, ProjectFacts
from app.matching.rules import (
    HARD,
    SOFT,
    Outcome,
    RuleResult,
    activity_rule,
    amount_rule,
    de_minimis_rule,
    deadline_rule,
    exclusions_rule,
    group_rule,
    incentive_rule,
    own_contribution_rule,
    pkd_rule,
    region_rule,
    size_rule,
    status_rule,
    support_form_rule,
    theme_rule,
)

TODAY = date(2026, 12, 8)
RATE = 4.30
SME = tuple(Criterion("SIZE", "in", size) for size in ("micro", "small", "medium"))

PROJECT = ProjectFacts(
    themes=("DIGITALISATION",),
    voivodeship="mazowieckie",
    amount_min_pln=50_000,
    amount_max_pln=250_000,
    support_forms=("GRANT",),
    already_started="NO",
    own_contribution_percent=15,
    de_minimis_last_3_years_eur=1000,
    in_difficulty="NO",
    recovery_order_pending="NO",
    tax_or_zus_arrears="NO",
    sanctions_links="NO",
)
COMPANY = CompanyFacts(
    size="SMALL",
    voivodeship="mazowieckie",
    pkd=("62.01.Z",),
    started_on=date(2018, 3, 1),
    project=PROJECT,
)
CALL = CallFacts(
    id="1",
    title="Cyfryzacja MŚP",
    status="open",
    opens_at=date(2026, 11, 1),
    closes_at=date(2027, 2, 28),
    support_form="GRANT",
    amount_min=100_000,
    amount_max=500_000,
    regions=("mazowieckie",),
    themes=("DIGITALISATION",),
    for_sme=True,
    for_sme_origin="column",
    criteria=SME,
)


def run(rule, company=COMPANY, call=CALL):
    return rule(company, call, TODAY, RATE)


class TestStatus:
    def test_open(self):
        assert run(status_rule).outcome == Outcome.PASS

    def test_closed_by_date_excludes(self):
        result = run(status_rule, call=replace(CALL, closes_at=date(2026, 12, 1)))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)

    def test_planned_is_information(self):
        result = run(status_rule, call=replace(CALL, status="announced", opens_at=date(2027, 1, 15)))
        assert result.outcome == Outcome.INFO
        assert "2027-01-15" in result.message

    def test_no_dates_is_unknown(self):
        result = run(status_rule, call=replace(CALL, status="unknown", opens_at=None, closes_at=None))
        assert result.outcome == Outcome.UNKNOWN


class TestSize:
    def test_size_in_the_list(self):
        assert run(size_rule).outcome == Outcome.PASS

    def test_size_outside_the_list_follows_the_criterion_strictness(self):
        micro_only = (Criterion("SIZE", "in", "micro", strictness=SOFT),)
        result = run(size_rule, call=replace(CALL, criteria=micro_only))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)

    def test_not_for_companies(self):
        result = run(size_rule, call=replace(CALL, criteria=(Criterion("SIZE", "flag", "no"),)))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)

    def test_no_criterion_is_unknown_not_passed(self):
        assert run(size_rule, call=replace(CALL, criteria=())).outcome == Outcome.UNKNOWN

    def test_linked_enterprises_make_a_pass_uncertain(self):
        result = run(size_rule, company=replace(COMPANY, has_linked_enterprises=True))
        assert result.outcome == Outcome.UNKNOWN

    def test_large_company_and_sme_call(self):
        assert run(size_rule, company=replace(COMPANY, size="LARGE")).outcome == Outcome.FAIL


class TestRegion:
    @pytest.mark.parametrize(
        ("regions", "outcome", "fit"),
        [
            (("mazowieckie",), Outcome.PASS, 1.0),
            (("country",), Outcome.PASS, 0.7),
            (("eu",), Outcome.PASS, 0.5),
            (("lubelskie", "podlaskie"), Outcome.FAIL, 0.0),
            ((), Outcome.UNKNOWN, 0.3),
        ],
    )
    def test_regions(self, regions, outcome, fit):
        result = run(region_rule, call=replace(CALL, regions=regions))
        assert (result.outcome, result.fit) == (outcome, fit)

    def test_project_voivodeship_wins_over_the_seat(self):
        company = replace(COMPANY, project=replace(PROJECT, voivodeship="lubelskie"))
        assert run(region_rule, company=company, call=replace(CALL, regions=("lubelskie",))).outcome == Outcome.PASS

    def test_seat_is_the_fallback(self):
        company = replace(COMPANY, project=None)
        assert run(region_rule, company=company).outcome == Outcome.PASS

    def test_a_region_read_by_the_model_only_warns(self):
        call = replace(CALL, regions=("lubelskie",), regions_confidence="llm")
        result = run(region_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)
        assert "odczytane z opisu naboru" in result.message
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility != NOT_ELIGIBLE


class TestPkd:
    def test_silent_when_the_call_has_no_pkd(self):
        assert run(pkd_rule) is None

    def test_prefix_match_ignores_dots(self):
        assert run(pkd_rule, call=replace(CALL, pkd=("62",))).outcome == Outcome.PASS
        assert run(pkd_rule, call=replace(CALL, pkd=("6201Z",))).outcome == Outcome.PASS

    def test_other_pkd_excludes(self):
        result = run(pkd_rule, call=replace(CALL, pkd=("10.71",)))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)

    def test_pkd_read_by_the_model_only_warns(self):
        result = run(pkd_rule, call=replace(CALL, pkd=("10.71",), pkd_confidence="llm"))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)

    def test_guessed_pkd_matches_by_division(self):
        result = run(pkd_rule, call=replace(CALL, pkd=("62.02.Z",), pkd_confidence="inferred"))
        assert (result.outcome, result.strictness) == (Outcome.PASS, SOFT)
        assert "oszacowane" in result.message

    def test_guessed_pkd_of_another_division_only_informs(self):
        result = run(pkd_rule, call=replace(CALL, pkd=("03.12.Z",), pkd_confidence="inferred"))
        assert (result.outcome, result.strictness) == (Outcome.INFO, SOFT)


FISHING_CALL = replace(CALL, activity_profiles=("FISHING", "AQUACULTURE"), activity_confidence="inferred")


class TestActivity:
    def test_silent_when_the_call_is_for_any_line_of_business(self):
        assert run(activity_rule) is None

    def test_unknown_when_the_company_has_no_profile(self):
        result = run(activity_rule, company=replace(COMPANY, activity_profiles=()), call=FISHING_CALL)
        assert (result.outcome, result.strictness) == (Outcome.UNKNOWN, SOFT)

    def test_shared_line_of_business_passes_and_scores(self):
        fish_farm = replace(COMPANY, activity_profiles=("AQUACULTURE",))
        result = run(activity_rule, company=fish_farm, call=FISHING_CALL)
        assert (result.outcome, result.fit) == (Outcome.PASS, pytest.approx(0.8))
        assert "Akwakultura" in result.message

    def test_another_line_of_business_warns_but_never_excludes(self):
        software_house = replace(COMPANY, activity_profiles=("IT",))
        result = run(activity_rule, company=software_house, call=FISHING_CALL)
        assert (result.outcome, result.strictness, result.fit) == (Outcome.FAIL, SOFT, 0.0)
        assert "oszacowane z opisu naboru" in result.message
        match = evaluate(software_house, FISHING_CALL, TODAY, RATE)
        assert match.eligibility == MAYBE

    def test_the_right_line_of_business_ranks_higher(self):
        it_call = replace(CALL, id="it", activity_profiles=("IT",), activity_confidence="inferred")
        fish = replace(FISHING_CALL, id="fish")
        software_house = replace(COMPANY, activity_profiles=("IT",))
        assert [m.call.id for m in rank(software_house, [fish, it_call], TODAY, RATE)] == ["it", "fish"]


class TestConfidence:
    def test_size_read_by_the_model_costs_less_than_a_regex_guess(self):
        llm_sizes = tuple(replace(c, strictness=SOFT, confidence="llm") for c in SME)
        stated = confidence_fit(CALL, [RuleResult("SIZE", Outcome.PASS, ""), RuleResult("REGION", Outcome.PASS, "")])
        by_llm = confidence_fit(
            replace(CALL, criteria=llm_sizes, for_sme_origin="heuristic"),
            [RuleResult("SIZE", Outcome.PASS, ""), RuleResult("REGION", Outcome.PASS, "")],
        )
        by_regex = confidence_fit(
            replace(CALL, for_sme_origin="heuristic"),
            [RuleResult("SIZE", Outcome.PASS, ""), RuleResult("REGION", Outcome.PASS, "")],
        )
        assert stated > by_llm > by_regex


class TestGroup:
    def test_research_bodies_only(self):
        result = run(group_rule, call=replace(CALL, groups=("research_body",)))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)

    def test_research_bodies_with_companies_is_fine(self):
        assert run(group_rule, call=replace(CALL, groups=("research_body", "sme"))) is None

    def test_startup_and_old_company(self):
        result = run(group_rule, call=replace(CALL, groups=("startup",)))
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)

    def test_startup_and_young_company(self):
        company = replace(COMPANY, started_on=date(2024, 1, 1))
        assert run(group_rule, company=company, call=replace(CALL, groups=("startup",))).outcome == Outcome.PASS

    def test_consortium_is_information(self):
        assert run(group_rule, call=replace(CALL, groups=("consortium",))).outcome == Outcome.INFO


class TestDeclarations:
    def test_no_preferences_no_declaration_rules(self):
        company = replace(COMPANY, project=None)
        assert all(run(rule, company=company) is None for rule in (exclusions_rule, incentive_rule, de_minimis_rule))

    @pytest.mark.parametrize("field", ["in_difficulty", "recovery_order_pending", "sanctions_links"])
    def test_hard_exclusions(self, field):
        company = replace(COMPANY, project=replace(PROJECT, **{field: "YES"}))
        result = run(exclusions_rule, company=company)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)

    def test_arrears_are_soft(self):
        company = replace(COMPANY, project=replace(PROJECT, tax_or_zus_arrears="YES"))
        assert run(exclusions_rule, company=company).strictness == SOFT

    def test_unknown_declaration(self):
        company = replace(COMPANY, project=replace(PROJECT, recovery_order_pending="UNKNOWN"))
        assert run(exclusions_rule, company=company).outcome == Outcome.UNKNOWN

    def test_started_project(self):
        company = replace(COMPANY, project=replace(PROJECT, already_started="YES"))
        assert run(incentive_rule, company=company).outcome == Outcome.FAIL

    def test_de_minimis_exhausted(self):
        company = replace(COMPANY, project=replace(PROJECT, de_minimis_last_3_years_eur=300_000))
        assert run(de_minimis_rule, company=company).outcome == Outcome.FAIL

    def test_de_minimis_near_the_limit(self):
        company = replace(COMPANY, project=replace(PROJECT, de_minimis_last_3_years_eur=250_000))
        assert run(de_minimis_rule, company=company).outcome == Outcome.INFO

    def test_de_minimis_does_not_apply_to_eu_grants(self):
        company = replace(COMPANY, project=replace(PROJECT, de_minimis_last_3_years_eur=300_000))
        assert run(de_minimis_rule, company=company, call=replace(CALL, regions=("eu",))) is None

    def test_own_contribution(self):
        need_30 = replace(CALL, criteria=SME + (Criterion("OWN_CONTRIBUTION", "gte", value_num=30),))
        need_10 = replace(CALL, criteria=SME + (Criterion("OWN_CONTRIBUTION", "gte", value_num=10),))
        assert run(own_contribution_rule, call=need_30).outcome == Outcome.FAIL
        assert run(own_contribution_rule, call=need_10).outcome == Outcome.PASS
        assert run(own_contribution_rule) is None


class TestRelevance:
    def test_amount_overlap(self):
        assert run(amount_rule).outcome == Outcome.PASS

    def test_amount_outside(self):
        result = run(amount_rule, call=replace(CALL, amount_min=1_000_000, amount_max=5_000_000))
        assert (result.outcome, result.strictness, result.fit) == (Outcome.FAIL, SOFT, 0.0)

    def test_amount_in_euro_is_converted(self):
        # 100 000 EUR = 430 000 PLN, above the 250 000 PLN the project needs at most
        call = replace(CALL, currency="EUR", amount_min=100_000, amount_max=200_000)
        assert run(amount_rule, call=call).outcome == Outcome.FAIL
        call = replace(CALL, currency="EUR", amount_min=10_000, amount_max=50_000)
        assert run(amount_rule, call=call).outcome == Outcome.PASS

    def test_support_form(self):
        assert run(support_form_rule).outcome == Outcome.PASS
        assert run(support_form_rule, call=replace(CALL, support_form="LOAN")).outcome == Outcome.FAIL
        assert run(support_form_rule, call=replace(CALL, support_form="OTHER")).outcome == Outcome.UNKNOWN

    def test_theme(self):
        assert run(theme_rule).fit == 1.0
        assert run(theme_rule, call=replace(CALL, themes=("EXPORT",))).outcome == Outcome.INFO
        assert run(theme_rule, call=replace(CALL, themes=())).outcome == Outcome.UNKNOWN

    def test_deadline_soon(self):
        result = run(deadline_rule, call=replace(CALL, closes_at=date(2026, 12, 15)))
        assert (result.outcome, result.fit) == (Outcome.INFO, 0.4)


class TestEngine:
    def test_verdict(self):
        hard = RuleResult("X", Outcome.FAIL, "", HARD)
        soft = RuleResult("X", Outcome.FAIL, "", SOFT)
        unknown_region = RuleResult("REGION", Outcome.UNKNOWN, "", HARD)
        unknown_theme = RuleResult("THEME", Outcome.UNKNOWN, "", SOFT)
        assert verdict([hard, soft]) == NOT_ELIGIBLE
        assert verdict([soft]) == MAYBE
        assert verdict([unknown_region]) == MAYBE
        assert verdict([unknown_theme]) == ELIGIBLE

    def test_perfect_call_is_eligible_and_scores_high(self):
        match = evaluate(COMPANY, CALL, TODAY, RATE)
        assert match.eligibility == ELIGIBLE
        assert match.score >= 90

    def test_excluded_call_is_capped(self):
        match = evaluate(COMPANY, replace(CALL, regions=("lubelskie",)), TODAY, RATE)
        assert match.eligibility == NOT_ELIGIBLE
        assert match.score <= NOT_ELIGIBLE_MAX_SCORE
        assert match.reasons[0].code == "REGION"

    def test_reasons_put_failures_first(self):
        call = replace(CALL, support_form="LOAN", regions=("lubelskie",))
        outcomes = [(r.outcome, r.strictness) for r in evaluate(COMPANY, call, TODAY, RATE).reasons]
        assert outcomes[:2] == [(Outcome.FAIL, HARD), (Outcome.FAIL, SOFT)]

    def test_without_preferences_only_the_profile_counts(self):
        match = evaluate(replace(COMPANY, project=None), CALL, TODAY, RATE)
        assert match.eligibility == ELIGIBLE
        assert {r.code for r in match.reasons} <= {"STATUS", "SIZE", "REGION", "DEADLINE"}

    def test_ranking_is_deterministic(self):
        calls = [
            replace(CALL, id="a", themes=("EXPORT",)),
            replace(CALL, id="b"),
            replace(CALL, id="c", regions=("lubelskie",)),
            replace(CALL, id="d", criteria=()),
            replace(CALL, id="e"),
        ]
        first = rank(COMPANY, calls, TODAY, RATE)
        second = rank(COMPANY, list(reversed(calls)), TODAY, RATE)
        assert [m.call.id for m in first] == [m.call.id for m in second]
        assert [(m.eligibility, m.score, m.reasons) for m in first] == [
            (m.eligibility, m.score, m.reasons) for m in second
        ]
        ids = [m.call.id for m in first]
        assert ids[:2] == ["b", "e"]  # same score: the id breaks the tie
        assert ids[-1] == "c"
        assert [m.eligibility for m in first] == [ELIGIBLE, ELIGIBLE, ELIGIBLE, MAYBE, NOT_ELIGIBLE]
