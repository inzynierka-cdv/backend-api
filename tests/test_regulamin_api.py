"""The way in for the regulamin facts: the loader's offer fields, the company's new answers, the code lists for the
forms, the model's suggestions from the project's description, and what the call's page shows."""

from dataclasses import replace
from datetime import date

import httpx
import pytest

from app.calls.dependencies import get_call_repository
from app.calls.loader_repository import CRITERIA_CODES
from app.calls.repository import CallSourceUnavailable, InMemoryCallRepository
from app.companies.mappers import map_ceidg_firm, map_krs_extract
from app.main import app
from app.matching.facts import Area, CallDocument, CallFacts, Criterion
from app.matching.taxonomy import COST_TYPES, SPECIALISATIONS
from app.preferences.store import PreferencesIn
from app.suggest.client import SuggestionUnavailable
from app.suggest.router import get_suggester
from app.suggest.schema import ProjectSuggestion
from tests.test_call_repository import OFFER, loader
from tests.test_matching_api import BASE, repos, with_profile  # noqa: F401  (fixture)
from tests.test_company_profile import PROFILE
from tests.test_preferences import PREFERENCES

QUOTE = "Wnioskodawcą mogą być wyłącznie przedsiębiorcy z powiatu bieszczadzkiego"
REGULAMIN = "https://example.test/regulamin.pdf"


class TestOfferFields:
    def test_the_new_fields_and_codes_are_read(self):
        offer = OFFER | {
            "call_code": "FEMP.01.05-IP.01-001/26",
            "selection_mode": "non_competitive",
            "beneficiaries": ["enterprise", "ngo"],
            "beneficiaries_confidence": "source_filter",
            "pkd_excluded": ["01", "03"],
            "pkd_excluded_confidence": "column",
            "cost_types": ["EQUIPMENT"],
            "cost_types_confidence": "llm",
            "areas": [
                {"name": "powiat bieszczadzki", "kind": "county", "units": ["1801"]},
                {"name": "obszary wiejskie", "kind": "rural", "units": None},
                {"kind": "county"},  # no name: dropped
            ],
            "areas_confidence": "document",
            "documents": [{"role": "regulation", "title": "Regulamin", "url": REGULAMIN}, {"role": "criteria"}],
            "criteria": [
                {"code": "COMPANY_AGE", "operator": "gte", "value_text": "months", "value_num": 24,
                 "value_num_to": None, "strictness": "hard", "confidence": "column", "evidence": QUOTE,
                 "document_url": REGULAMIN},
            ],
        }
        seen: list[httpx.Request] = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=offer)

        call = loader(handler).get("42")
        assert {"DESIGNATED_APPLICANT", "COMPANY_AGE", "PROJECT_VALUE", "AID_BASIS", "RD"} <= set(CRITERIA_CODES)
        assert seen[0].url.params.get_list("criteria") == list(CRITERIA_CODES)
        assert (call.call_code, call.selection_mode) == ("FEMP.01.05-IP.01-001/26", "non_competitive")
        assert (call.beneficiaries, call.beneficiaries_confidence) == (("enterprise", "ngo"), "source_filter")
        assert (call.pkd_excluded, call.pkd_excluded_confidence) == (("01", "03"), "column")
        assert call.cost_types == ("EQUIPMENT",)
        assert call.areas == (Area("powiat bieszczadzki", "county", ("1801",)), Area("obszary wiejskie", "rural"))
        assert call.documents == (CallDocument("regulation", "Regulamin", REGULAMIN),)
        (criterion,) = call.criteria
        assert (criterion.evidence, criterion.document_url) == (QUOTE, REGULAMIN)

    def test_an_older_loader_without_the_fields_still_maps(self):
        call = loader(lambda request: httpx.Response(200, json=OFFER)).get("42")
        assert (call.beneficiaries, call.areas, call.documents, call.selection_mode) == ((), (), (), None)

    def test_area_and_beneficiary_facts_from_the_regulamin_warn_until_the_gate(self, monkeypatch):
        from app.core.config import settings

        offer = OFFER | {"areas": [{"name": "x", "kind": "county", "units": ["1801"]}], "areas_confidence": "document",
                         "beneficiaries": ["local_authority"], "beneficiaries_confidence": "document"}
        monkeypatch.setattr(settings, "document_facts_hard", False)
        call = loader(lambda request: httpx.Response(200, json=offer)).get("42")
        assert (call.areas_confidence, call.beneficiaries_confidence) == ("llm", "llm")

    def test_regional_aid_is_asked_once_per_municipality_and_day(self):
        seen: list[httpx.Request] = []

        def handler(request):
            seen.append(request)
            if request.url.path == "/dictionaries/teryt/1261011":
                aid = {"on": "2026-12-15", "micro": 60.0, "small": 60.0, "medium": 50.0, "large": 40.0}
                return httpx.Response(200, json={"code": "1261011", "aid": aid})
            return httpx.Response(404)

        repo = loader(handler)
        day = date(2026, 12, 15)
        assert repo.regional_aid("1261011", day) == {"micro": 60.0, "small": 60.0, "medium": 50.0, "large": 40.0}
        assert repo.regional_aid("1261011", day)["medium"] == 50.0
        assert repo.regional_aid("1465011", day) is None  # a code the loader does not know
        assert [r.url.path for r in seen] == ["/dictionaries/teryt/1261011", "/dictionaries/teryt/1465011"]
        assert seen[0].url.params["on"] == "2026-12-15"

    def test_one_teryt_unit_is_read_by_its_code(self):
        def handler(request):
            if request.url.path == "/dictionaries/teryt/1261011":
                unit = {"code": "1261011", "name": "Kraków", "level": "municipality", "aid": None}
                return httpx.Response(200, json=unit)
            return httpx.Response(404)

        assert loader(handler).teryt_unit("1261011")["name"] == "Kraków"
        assert loader(handler).teryt_unit("1465011") is None

    def test_teryt_search_is_passed_on(self):
        seen: list[httpx.Request] = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=[{"code": "1261011", "name": "Kraków", "level": "municipality"}])

        assert loader(handler).teryt_units("Krak", ["municipality"], "małopolskie", 5)[0]["code"] == "1261011"
        params = seen[0].url.params
        assert (params["q"], params.get_list("level"), params["voivodeship"], params["limit"]) == (
            "Krak", ["municipality"], "małopolskie", "5"
        )


class TestInMemoryTerytSearch:
    def test_names_are_matched_as_people_type_them(self):
        units = [{"code": "1261011", "name": "Kraków", "level": "municipality", "voivodeship": "małopolskie"}]
        repo = InMemoryCallRepository(units=units)
        for typed in ("Krak", "krakow", "KRAKÓW", "Gmina Krakow", "miasto Kraków"):
            assert [u["code"] for u in repo.teryt_units(typed, ["municipality"], None, 10)] == ["1261011"], typed
        assert repo.teryt_units("Gdansk", [], None, 10) == []


class TestPreferences:
    def test_new_fields_are_optional(self):
        assert PreferencesIn(**PREFERENCES).projectTeryt == ""

    def test_new_fields_are_validated_and_normalised(self):
        prefs = PreferencesIn(
            **PREFERENCES,
            projectTeryt="1261011",
            projectPkd="2562z",
            costTypes=["equipment", "EQUIPMENT", "SOFTWARE"],
            specialisations=["kis11"],
            rdScope="RD_WORKS",
            trl=4,
            partners="DOMESTIC",
        )
        assert (prefs.projectPkd, prefs.costTypes, prefs.specialisations) == ("25.62.Z", ["EQUIPMENT", "SOFTWARE"], ["KIS11"])

    @pytest.mark.parametrize(
        "bad",
        [
            {"projectTeryt": "126101"},
            {"projectPkd": "62"},
            {"costTypes": ["CARS"]},
            {"specialisations": ["KIS14"]},
            {"rdScope": "MAYBE"},
            {"trl": 10},
            {"partners": "ABROAD"},
            {"farmer": "SOMETIMES"},
        ],
    )
    def test_bad_values_are_refused(self, bad):
        with pytest.raises(ValueError):
            PreferencesIn(**PREFERENCES | bad)

    def test_saved_and_read_back(self, client, repos):  # noqa: F811
        with_profile(client, preferences=False)
        data = PREFERENCES | {
            "recoveryOrderPending": "NO",
            "projectTeryt": "1261011",
            "projectTotalCostPln": 800000,
            "costTypes": ["EQUIPMENT"],
            "partners": "NO",
            "researchPartner": "NO",
            "risFit": "YES",
            "farmer": "NO",
        }
        assert client.put("/preferences/me", json=data).status_code == 200
        body = client.get("/preferences/me").json()
        assert {key: body[key] for key in ("projectTeryt", "projectTotalCostPln", "costTypes", "partners", "risFit")} == {
            "projectTeryt": "1261011",
            "projectTotalCostPln": 800000,
            "costTypes": ["EQUIPMENT"],
            "partners": "NO",
            "risFit": "YES",
        }


class TestCompany:
    def test_seat_teryt_is_kept(self, client, repos):  # noqa: F811
        assert client.put("/companies/me", json=PROFILE | {"seatTeryt": "1465011"}).status_code == 200
        assert client.get("/companies/me").json()["seatTeryt"] == "1465011"
        assert client.put("/companies/me", json=PROFILE | {"seatTeryt": "14650"}).status_code == 422

    def test_ceidg_gives_the_municipality_code_krs_only_names(self):
        firm = {"adresDzialalnosci": {"miasto": "Kraków", "gmina": "Kraków", "powiat": "Kraków", "terc": "1261011"}}
        address = map_ceidg_firm(firm)["address"]
        assert (address["municipality"], address["county"], address["teryt"]) == ("Kraków", "Kraków", "1261011")
        assert map_ceidg_firm({"adresDzialalnosci": {"terc": "12610"}})["address"]["teryt"] is None
        extract = {"odpis": {"dane": {"dzial1": {"siedzibaIAdres": {"siedziba": {
            "wojewodztwo": "MAŁOPOLSKIE", "powiat": "KRAKÓW", "gmina": "KRAKÓW"}}}}}}
        address = map_krs_extract(extract)["address"]
        assert (address["voivodeship"], address["county"], address["municipality"]) == ("małopolskie", "KRAKÓW", "KRAKÓW")
        assert "teryt" not in address


AREA_CALL = replace(
    BASE,
    id="20",
    title="Tylko powiat bieszczadzki",
    regions=("podkarpackie",),
    areas=(Area("powiat bieszczadzki", "county", ("1801",)),),
    areas_confidence="column",
    selection_mode="competitive",
    call_code="FEPK.01.01-IP.01-001/26",
    beneficiaries=("enterprise",),
    documents=(CallDocument("regulation", "Regulamin", REGULAMIN),),
    criteria=BASE.criteria
    + (
        Criterion("AID_BASIS", "in", "gber_regional"),
        Criterion("COMPANY_AGE", "gte", "months", 120, strictness="hard", confidence="column", evidence=QUOTE,
                  document_url=REGULAMIN),
    ),
)


class TestCallsApi:
    def test_the_detail_shows_the_new_facts_and_the_quote(self, client, repos):  # noqa: F811
        app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository([AREA_CALL])
        with_profile(client)
        body = client.get("/calls/20").json()
        assert (body["callCode"], body["selectionMode"], body["beneficiaries"]) == (
            "FEPK.01.01-IP.01-001/26", "competitive", ["enterprise"]
        )
        assert body["areas"] == [{"name": "powiat bieszczadzki", "kind": "county", "units": ["1801"]}]
        assert body["documents"] == [{"role": "regulation", "title": "Regulamin", "url": REGULAMIN}]
        rules = {rule["code"]: rule for rule in body["rules"]}
        assert rules["AREA"]["outcome"] == "UNKNOWN"  # no place of the project yet
        assert (rules["COMPANY_AGE"]["evidence"], rules["COMPANY_AGE"]["documentUrl"]) == (QUOTE, REGULAMIN)
        assert rules["COMPANY_AGE"]["outcome"] == "UNKNOWN"  # the profile gives no start date
        assert rules["REGION"]["outcome"] == "FAIL"  # the project is in mazowieckie
        assert body["eligibility"] == "NOT_ELIGIBLE"

    def test_the_place_of_the_project_decides_the_area_and_the_aid(self, client, repos):  # noqa: F811
        aid = {"1801052": {"micro": 70.0, "small": 70.0, "medium": 60.0, "large": 50.0}}
        call = replace(AREA_CALL, criteria=BASE.criteria + (Criterion("AID_BASIS", "in", "gber_regional"),))
        app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository([call], aid=aid)
        with_profile(client, preferences=False)
        prefs = PREFERENCES | {"recoveryOrderPending": "NO", "projectTeryt": "1801052", "projectTotalCostPln": 100000}
        assert client.put("/preferences/me", json=prefs).status_code == 200
        rules = {rule["code"]: rule for rule in client.get("/calls/20/match").json()["rules"]}
        assert rules["AREA"]["outcome"] == "PASS"
        assert "do 70%" in rules["FUNDING"]["message"]  # the profile's company is small

    def test_an_unavailable_aid_map_does_not_break_the_list(self, client, repos):  # noqa: F811
        class NoDictionaries(InMemoryCallRepository):
            def regional_aid(self, teryt, on):
                raise CallSourceUnavailable("down")

        app.dependency_overrides[get_call_repository] = lambda: NoDictionaries([AREA_CALL])
        assert client.put("/companies/me", json=PROFILE | {"seatTeryt": "1801052"}).status_code == 200
        assert client.get("/calls").status_code == 200


class TestDictionaries:
    def test_lists_and_the_picker(self, client, repos):  # noqa: F811
        units = [
            {"code": "1261011", "name": "Kraków", "kind_name": "gmina miejska", "level": "municipality",
             "voivodeship": "małopolskie", "county": "Kraków"},
            {"code": "1261", "name": "Kraków", "kind_name": "miasto na prawach powiatu", "level": "county",
             "voivodeship": "małopolskie", "county": "Kraków"},
        ]
        app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(units=units)
        found = client.get("/dictionaries/teryt", params={"q": "krak"}).json()
        assert [unit["code"] for unit in found] == ["1261011"]  # gminy and their parts by default
        assert found[0]["kindName"] == "gmina miejska"
        assert client.get("/dictionaries/teryt/1261011").json()["name"] == "Kraków"
        assert client.get("/dictionaries/teryt/1465011").status_code == 404
        assert client.get("/dictionaries/teryt/12x").status_code == 422
        assert len(client.get("/dictionaries/specialisations").json()) == len(SPECIALISATIONS) == 13
        assert [c["code"] for c in client.get("/dictionaries/cost-types").json()] == list(COST_TYPES)

    def test_need_a_session(self, client):
        assert client.get("/dictionaries/cost-types").status_code == 401


class TestSuggest:
    DESCRIPTION = "Zakup robota spawalniczego i oprogramowania do planowania produkcji w zakładzie w Gliwicach."

    def test_off_by_default(self, client, repos):  # noqa: F811
        response = client.post("/preferences/suggest", json={"description": self.DESCRIPTION})
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "suggest_unavailable"

    def test_returns_the_model_suggestion(self, client, repos):  # noqa: F811
        class Fake:
            def __init__(self):
                self.seen = []

            def suggest(self, description):
                self.seen.append(description)
                return ProjectSuggestion(
                    themes=["INVESTMENT"], costTypes=["EQUIPMENT", "SOFTWARE"], specialisations=["KIS11"], rdScope="NONE"
                )

        fake = Fake()
        app.dependency_overrides[get_suggester] = lambda: fake
        body = client.post("/preferences/suggest", json={"description": f"  {self.DESCRIPTION} "}).json()
        assert body == {"themes": ["INVESTMENT"], "costTypes": ["EQUIPMENT", "SOFTWARE"], "specialisations": ["KIS11"],
                        "rdScope": "NONE"}
        assert fake.seen == [self.DESCRIPTION]
        assert client.post("/preferences/suggest", json={"description": "za krótki"}).status_code == 422

    def test_a_failed_call_is_a_503(self, client, repos):  # noqa: F811
        class Down:
            def suggest(self, description):
                raise SuggestionUnavailable("429")

        app.dependency_overrides[get_suggester] = Down
        assert client.post("/preferences/suggest", json={"description": self.DESCRIPTION}).status_code == 503

    def test_the_schema_holds_only_the_forms_codes(self):
        fields = ProjectSuggestion.model_json_schema()["properties"]
        assert fields["costTypes"]["items"]["enum"] == list(COST_TYPES)
        assert fields["specialisations"]["items"]["enum"] == list(SPECIALISATIONS)
