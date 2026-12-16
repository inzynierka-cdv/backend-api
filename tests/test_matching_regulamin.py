"""Rules that read the facts the loader takes from a call's regulamin, criteria and page (extraction v6, the page
readers, the aid map), and the company's new answers that they compare with."""

from dataclasses import replace
from datetime import date

from app.matching.engine import ELIGIBLE, KEY_RULES, MAYBE, NOT_ELIGIBLE, evaluate
from app.matching.facts import Area, CallFacts, CompanyFacts, Criterion, ProjectFacts
from app.matching.rules import (
    HARD,
    SOFT,
    Outcome,
    area_rule,
    audience_rule,
    company_age_rule,
    consortium_rule,
    cost_type_rule,
    de_minimis_rule,
    fiscal_years_rule,
    funding_rule,
    group_rule,
    incentive_rule,
    pkd_rule,
    project_end_rule,
    project_value_rule,
    rd_rule,
    selection_rule,
    size_rule,
    specialisation_rule,
)

TODAY = date(2026, 12, 15)
RATE = 4.30
SME = tuple(Criterion("SIZE", "in", size) for size in ("micro", "small", "medium"))
QUOTE = "§ 4 ust. 1. O dofinansowanie mogą ubiegać się przedsiębiorcy prowadzący działalność co najmniej 24 miesiące."
REGULAMIN = "https://example.test/regulamin.pdf"


def doc(code: str, operator: str, value_text=None, value_num=None, value_num_to=None, strictness=HARD) -> Criterion:
    """A fact the model quoted from the regulamin. Behind the gate the repository makes it soft (see _bound)."""
    return Criterion(code, operator, value_text, value_num, value_num_to, strictness, "document", QUOTE, REGULAMIN)


PROJECT = ProjectFacts(
    themes=("INVESTMENT",),
    voivodeship="małopolskie",
    already_started="NO",
    in_difficulty="NO",
    recovery_order_pending="NO",
    tax_or_zus_arrears="NO",
    sanctions_links="NO",
)
COMPANY = CompanyFacts(
    size="SMALL",
    voivodeship="małopolskie",
    pkd=("25.62.Z", "28.41.Z"),
    started_on=date(2020, 3, 1),
    project=PROJECT,
    seat_teryt="1261011",  # Kraków
)
CALL = CallFacts(
    id="1",
    title="Inwestycje MŚP",
    status="open",
    opens_at=date(2026, 12, 1),
    closes_at=date(2027, 2, 26),
    support_form="GRANT",
    regions=("małopolskie",),
    criteria=SME,
)


def run(rule, company=COMPANY, call=CALL):
    return rule(company, call, TODAY, RATE)


def with_project(**changes) -> CompanyFacts:
    return replace(COMPANY, project=replace(PROJECT, **changes))


class TestAudience:
    def test_no_list_says_nothing(self):
        assert run(audience_rule) is None

    def test_a_list_with_companies_passes(self):
        call = replace(CALL, beneficiaries=("enterprise", "ngo"), beneficiaries_confidence="source_filter")
        result = run(audience_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.PASS, SOFT)
        assert "przedsiębiorstwa, organizacje pozarządowe" in result.message
        assert "portalu" in result.message

    def test_portal_categories_alone_never_exclude(self):
        # The portal filed InnoLab under government administration while its page says SMEs
        call = replace(CALL, beneficiaries=("public_body",), beneficiaries_confidence="source_filter")
        result = run(audience_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility == MAYBE

    def test_a_regulamin_that_names_only_local_authorities_excludes(self):
        call = replace(CALL, beneficiaries=("local_authority",), beneficiaries_confidence="document")
        result = run(audience_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)
        assert "z regulaminu" in result.message
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility == NOT_ELIGIBLE

    def test_types_some_companies_belong_to_are_a_key_unknown(self):
        call = replace(CALL, beneficiaries=("health_care",), beneficiaries_confidence="column")
        assert run(audience_rule, call=call).outcome == Outcome.UNKNOWN
        assert "AUDIENCE" in KEY_RULES
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility == MAYBE

    def test_a_farmer_may_apply_where_only_farmers_may(self):
        call = replace(CALL, beneficiaries=("farmer",), beneficiaries_confidence="column")
        farmer = replace(COMPANY, applicant_types=("enterprise", "farmer"))
        assert run(audience_rule, company=farmer, call=call).outcome == Outcome.PASS
        assert run(audience_rule, call=call).outcome == Outcome.UNKNOWN

    def test_open_to_anyone_answers_the_size_question(self):
        call = replace(CALL, criteria=(), beneficiaries=("any_entity",), beneficiaries_confidence="column")
        assert run(size_rule, call=call).outcome == Outcome.PASS
        assert run(size_rule, call=replace(call, beneficiaries=())).outcome == Outcome.UNKNOWN


class TestSelection:
    def test_competitive_calls_say_nothing(self):
        assert run(selection_rule, call=replace(CALL, selection_mode="competitive")) is None

    def test_non_competitive_without_a_regulamin_only_warns(self):
        call = replace(CALL, selection_mode="non_competitive")
        result = run(selection_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility == MAYBE

    def test_cascade_grants_of_an_operator_stay_open_to_companies(self):
        call = replace(CALL, selection_mode="non_competitive", support_form="CASCADE_GRANT")
        assert run(selection_rule, call=call).outcome == Outcome.INFO

    def test_a_designated_applicant_from_the_regulamin_excludes(self):
        call = replace(CALL, selection_mode="non_competitive", criteria=SME + (doc("DESIGNATED_APPLICANT", "flag", "designated"),))
        match = evaluate(COMPANY, call, TODAY, RATE)
        assert match.eligibility == NOT_ELIGIBLE
        (reason,) = [r for r in match.reasons if r.code == "SELECTION"]
        assert (reason.evidence, reason.document_url) == (QUOTE, REGULAMIN)

    def test_firms_as_final_recipients_keep_the_call(self):
        # HORIZON BRIDGE: non-competitive, yet PARP passes the grants on to SMEs
        designated = doc("DESIGNATED_APPLICANT", "flag", "with_final_recipients")
        call = replace(CALL, selection_mode="non_competitive", criteria=SME + (designated,))
        assert run(selection_rule, call=call).outcome == Outcome.INFO
        assert evaluate(COMPANY, call, TODAY, RATE).eligibility == ELIGIBLE

    def test_rolling_calls_inform(self):
        assert run(selection_rule, call=replace(CALL, selection_mode="rolling")).outcome == Outcome.INFO


class TestArea:
    BIESZCZADY = Area("powiat bieszczadzki", "county", ("1801",))

    def test_inside_passes(self):
        call = replace(CALL, areas=(Area("Kraków", "municipality", ("1261011",)),), areas_confidence="document")
        result = run(area_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.PASS, HARD)

    def test_outside_fails_as_hard_as_the_fact(self):
        call = replace(CALL, areas=(self.BIESZCZADY,), areas_confidence="document")
        assert (run(area_rule, call=call).outcome, run(area_rule, call=call).strictness) == (Outcome.FAIL, HARD)
        soft = replace(call, areas_confidence="llm")
        assert run(area_rule, call=soft).strictness == SOFT

    def test_the_project_place_beats_the_seat(self):
        call = replace(CALL, areas=(self.BIESZCZADY,), areas_confidence="document")
        in_bieszczady = with_project(teryt="1801052")
        assert run(area_rule, company=in_bieszczady, call=call).outcome == Outcome.PASS

    def test_an_unresolved_place_is_never_assumed(self):
        call = replace(CALL, areas=(self.BIESZCZADY, Area("obszary wiejskie", "rural")), areas_confidence="document")
        result = run(area_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.UNKNOWN, SOFT)

    def test_no_place_known(self):
        call = replace(CALL, areas=(self.BIESZCZADY,), areas_confidence="document")
        assert run(area_rule, company=replace(COMPANY, seat_teryt=None), call=call).outcome == Outcome.UNKNOWN


class TestPkd:
    def test_the_project_code_is_compared_first(self):
        call = replace(CALL, pkd=("62",), pkd_confidence="column")
        assert run(pkd_rule, call=call).outcome == Outcome.FAIL
        result = run(pkd_rule, company=with_project(pkd=("62.01.Z",)), call=call)
        assert result.outcome == Outcome.PASS

    def test_an_excluded_project_code_fails(self):
        call = replace(CALL, pkd_excluded=("25.62",), pkd_excluded_confidence="column")
        result = run(pkd_rule, company=with_project(pkd=("25.62.Z",)), call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)
        assert "projekt ma 25.62.Z" in result.message

    def test_one_excluded_company_code_of_several_only_warns(self):
        call = replace(CALL, pkd_excluded=("25.62",), pkd_excluded_confidence="column")
        result = run(pkd_rule, call=call)
        assert (result.outcome, result.strictness) == (Outcome.UNKNOWN, SOFT)

    def test_no_excluded_code_of_the_company_passes(self):
        call = replace(CALL, pkd_excluded=("01",), pkd_excluded_confidence="column")
        assert run(pkd_rule, call=call).outcome == Outcome.PASS


class TestCompanyAge:
    def test_too_young(self):
        call = replace(CALL, criteria=SME + (doc("COMPANY_AGE", "gte", "months", 24),))
        young = replace(COMPANY, started_on=date(2025, 6, 1))
        result = run(company_age_rule, company=young, call=call)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)
        assert "co najmniej 2 lata" in result.message and "18 mies." in result.message

    def test_old_enough(self):
        call = replace(CALL, criteria=SME + (doc("COMPANY_AGE", "gte", "months", 24),))
        assert run(company_age_rule, call=call).outcome == Outcome.PASS

    def test_a_startup_limit_from_the_regulamin_replaces_the_usual_five_years(self):
        call = replace(CALL, groups=("startup",), criteria=SME + (doc("COMPANY_AGE", "lte", "months", 84),))
        assert run(company_age_rule, call=call).outcome == Outcome.PASS  # 6 years, under 7
        assert run(group_rule, call=call) is None
        assert run(group_rule, call=replace(call, criteria=SME)).outcome == Outcome.FAIL

    def test_no_start_date(self):
        call = replace(CALL, criteria=SME + (doc("COMPANY_AGE", "gte", "months", 12),))
        assert run(company_age_rule, company=replace(COMPANY, started_on=None), call=call).outcome == Outcome.UNKNOWN


class TestFiscalYears:
    CALL = replace(CALL, criteria=SME + (doc("FISCAL_YEARS", "gte", value_num=2),))

    def test_counts_calendar_years_that_ended(self):
        assert run(fiscal_years_rule, call=self.CALL).outcome == Outcome.PASS  # 2020-2025
        late = replace(COMPANY, started_on=date(2026, 2, 1))
        assert run(fiscal_years_rule, company=late, call=self.CALL).outcome == Outcome.FAIL

    def test_a_first_year_that_may_have_been_extended_is_not_proof(self):
        company = replace(COMPANY, started_on=date(2024, 9, 1))  # 2024 and 2025 ended, but 2024 may join 2025
        assert run(fiscal_years_rule, company=company, call=self.CALL).outcome == Outcome.UNKNOWN
        spring = replace(COMPANY, started_on=date(2024, 3, 1))
        assert run(fiscal_years_rule, company=spring, call=self.CALL).outcome == Outcome.PASS


class TestProjectValue:
    CALL = replace(CALL, criteria=SME + (doc("PROJECT_VALUE", "gte", "PLN", 500_000),))

    def test_below_the_minimum(self):
        result = run(project_value_rule, company=with_project(total_cost_pln=300_000), call=self.CALL)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)
        assert "od 500 000 zł" in result.message

    def test_within(self):
        assert run(project_value_rule, company=with_project(total_cost_pln=800_000), call=self.CALL).outcome == Outcome.PASS

    def test_euro_limits_are_converted(self):
        call = replace(CALL, criteria=SME + (doc("PROJECT_VALUE", "lte", "EUR", 100_000),))
        assert run(project_value_rule, company=with_project(total_cost_pln=420_000), call=call).outcome == Outcome.PASS
        assert run(project_value_rule, company=with_project(total_cost_pln=440_000), call=call).outcome == Outcome.FAIL

    def test_no_cost_declared(self):
        assert run(project_value_rule, call=self.CALL).outcome == Outcome.UNKNOWN


class TestFunding:
    def test_intensity_for_the_company_size_times_cost(self):
        call = replace(
            CALL,
            amount_max=1_000_000,
            criteria=SME + (doc("AID_INTENSITY_SIZE", "lte", "small", 60), doc("AID_INTENSITY_SIZE", "lte", "medium", 50)),
        )
        result = run(funding_rule, company=with_project(total_cost_pln=1_000_000), call=call)
        assert result.outcome == Outcome.INFO
        assert "do 60%" in result.message and "do 600 000 zł" in result.message

    def test_capped_by_the_call_maximum(self):
        call = replace(CALL, amount_max=200_000, criteria=SME + (doc("AID_INTENSITY", "lte", value_num=70),))
        result = run(funding_rule, company=with_project(total_cost_pln=1_000_000), call=call)
        assert "do 200 000 zł, tyle wynosi limit naboru" in result.message

    def test_regional_aid_from_the_aid_map(self):
        call = replace(CALL, criteria=SME + (doc("AID_BASIS", "in", "gber_regional"),))
        company = replace(with_project(total_cost_pln=1_000_000), regional_aid_percent=60)
        assert "mapy pomocy regionalnej" in run(funding_rule, company=company, call=call).message
        # Another basis next to it: the map is not the call's limit
        both = replace(call, criteria=call.criteria + (doc("AID_BASIS", "in", "de_minimis"),))
        assert run(funding_rule, company=company, call=both) is None

    def test_says_nothing_without_cost_or_intensity(self):
        assert run(funding_rule, company=with_project(total_cost_pln=1_000_000)) is None
        call = replace(CALL, criteria=SME + (doc("AID_INTENSITY", "lte", value_num=70),))
        assert run(funding_rule, call=call) is None


class TestPartnersAndResearch:
    CONSORTIUM = replace(
        CALL,
        criteria=SME
        + (doc("CONSORTIUM", "flag", "required", 3), doc("CONSORTIUM_PARTNER", "in", "foreign")),
    )

    def test_consortium(self):
        assert run(consortium_rule, call=self.CONSORTIUM).outcome == Outcome.UNKNOWN
        result = run(consortium_rule, company=with_project(partners="NO"), call=self.CONSORTIUM)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, SOFT)
        assert "co najmniej 3" in result.message and "zagranicznym" in result.message
        assert run(consortium_rule, company=with_project(partners="DOMESTIC"), call=self.CONSORTIUM).outcome == Outcome.FAIL
        assert run(consortium_rule, company=with_project(partners="INTERNATIONAL"), call=self.CONSORTIUM).outcome == Outcome.PASS

    def test_research_partner(self):
        call = replace(CALL, criteria=SME + (doc("CONSORTIUM", "flag", "required"), doc("CONSORTIUM_PARTNER", "in", "research_body")))
        company = with_project(partners="DOMESTIC")
        assert run(consortium_rule, company=company, call=call).outcome == Outcome.UNKNOWN
        no = with_project(partners="DOMESTIC", research_partner="NO")
        assert run(consortium_rule, company=no, call=call).outcome == Outcome.FAIL
        yes = with_project(partners="DOMESTIC", research_partner="YES")
        assert run(consortium_rule, company=yes, call=call).outcome == Outcome.PASS

    def test_rd(self):
        call = replace(CALL, criteria=SME + (doc("RD", "flag", "required", 4),))
        assert run(rd_rule, call=call).outcome == Outcome.UNKNOWN
        assert run(rd_rule, company=with_project(rd_scope="RD_IMPLEMENTATION"), call=call).outcome == Outcome.FAIL
        assert run(rd_rule, company=with_project(rd_scope="RD_WORKS", trl=3), call=call).outcome == Outcome.FAIL
        result = run(rd_rule, company=with_project(rd_scope="RD_WORKS", trl=5), call=call)
        assert (result.outcome, result.strictness) == (Outcome.PASS, SOFT)

    def test_specialisation(self):
        call = replace(CALL, criteria=SME + (doc("SPECIALISATION", "in", "KIS"), doc("SPECIALISATION", "in", "RIS")))
        assert run(specialisation_rule, call=call).outcome == Outcome.UNKNOWN
        kis = with_project(specialisations=("KIS11",), ris_fit="NO")
        assert run(specialisation_rule, company=kis, call=call).outcome == Outcome.FAIL
        both = with_project(specialisations=("KIS11",), ris_fit="YES")
        result = run(specialisation_rule, company=both, call=call)
        assert result.outcome == Outcome.PASS and "Automatyzacja i robotyka" in result.message


class TestAidAndTiming:
    def test_de_minimis_only_where_the_call_grants_it(self):
        exhausted = with_project(de_minimis_last_3_years_eur=300_000)
        regional = replace(CALL, criteria=SME + (doc("AID_BASIS", "in", "gber_regional"),))
        assert run(de_minimis_rule, company=exhausted, call=regional) is None
        de_minimis = replace(CALL, criteria=SME + (doc("AID_BASIS", "in", "de_minimis"),))
        result = run(de_minimis_rule, company=exhausted, call=de_minimis)
        assert (result.outcome, result.strictness) == (Outcome.FAIL, HARD)
        unknown_basis = run(de_minimis_rule, company=exhausted)
        assert (unknown_basis.outcome, unknown_basis.strictness) == (Outcome.FAIL, SOFT)

    def test_incentive_effect_from_the_regulamin(self):
        call = replace(CALL, criteria=SME + (doc("PROJECT_START", "flag", "after_application"),))
        started = with_project(already_started="YES")
        assert run(incentive_rule, company=started, call=call).strictness == HARD
        assert run(incentive_rule, company=started).strictness == SOFT

    def test_a_planned_start_before_the_call_opens(self):
        announced = replace(CALL, status="announced", opens_at=date(2027, 3, 1), closes_at=date(2027, 5, 1))
        early = with_project(planned_start=date(2027, 1, 15))
        assert run(incentive_rule, company=early, call=announced).outcome == Outcome.INFO
        stated = replace(announced, criteria=SME + (doc("PROJECT_START", "flag", "after_application"),))
        assert run(incentive_rule, company=early, call=stated).outcome == Outcome.FAIL
        later = with_project(planned_start=date(2027, 6, 1))
        assert run(incentive_rule, company=later, call=stated) is None

    def test_project_end(self):
        call = replace(CALL, criteria=SME + (doc("PROJECT_END", "lte", "2029-06-30"),))
        assert "do 2029-06-30" in run(project_end_rule, call=call).message


class TestCostTypes:
    def test_share_of_planned_costs_the_call_covers(self):
        call = replace(CALL, cost_types=("EQUIPMENT", "SOFTWARE"), cost_types_confidence="document")
        company = with_project(cost_types=("EQUIPMENT", "CONSTRUCTION"))
        result = run(cost_type_rule, company=company, call=call)
        assert (result.outcome, result.fit) == (Outcome.PASS, 0.5)
        assert "roboty budowlane" in result.message
        none = run(cost_type_rule, company=with_project(cost_types=("STAFF",)), call=call)
        assert (none.outcome, none.fit) == (Outcome.INFO, 0.0)

    def test_ranks_the_call_that_pays_for_the_project_higher(self):
        company = with_project(cost_types=("EQUIPMENT",))
        pays = replace(CALL, id="a", cost_types=("EQUIPMENT",))
        does_not = replace(CALL, id="b", cost_types=("TRAINING",))
        assert evaluate(company, pays, TODAY, RATE).score > evaluate(company, does_not, TODAY, RATE).score
