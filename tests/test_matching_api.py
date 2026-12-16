from dataclasses import replace
from datetime import date, datetime, timezone

import pytest

from app.calls.router import get_today
from app.companies.dependencies import get_profile_repo
from app.companies.profile import MemoryProfileRepository
from app.main import app
from app.matching.facts import CallFacts, Criterion
from app.calls.dependencies import get_call_repository
from app.calls.repository import InMemoryCallRepository
from app.preferences.router import get_preferences_repo
from app.preferences.store import MemoryPreferencesRepository
from tests.test_company_profile import PROFILE
from tests.test_preferences import PREFERENCES

CREDENTIALS = {"email": "matching@example.com", "password": "supersecret"}
SME = tuple(Criterion("SIZE", "in", size) for size in ("micro", "small", "medium"))
BASE = CallFacts(
    id="0",
    title="Nabór",
    institution="PARP",
    status="open",
    opens_at=date(2026, 11, 1),
    closes_at=date(2027, 3, 31),
    imported_at=datetime(2026, 11, 3, 5, 15, tzinfo=timezone.utc),
    support_form="GRANT",
    amount_min=100_000,
    amount_max=200_000,
    regions=("country",),
    themes=("DIGITALISATION",),
    for_sme=True,
    for_sme_origin="column",
    url="https://example.test/0",
    criteria=SME,
    program="FENG",
    measure="2.29",
    description="Wsparcie cyfryzacji",
    page_text="Bony na cyfryzację\n\n• mikroprzedsiębiorstwa",
    page_url="https://example.test/0/strona",
    sources=("portal", "xlsx"),
    budget_pln=50_000_000,
)
CALLS = [
    replace(BASE, id="10", title="Regionalny lubelski", regions=("lubelskie",)),
    replace(BASE, id="11", title="Cyfryzacja na Mazowszu", regions=("mazowieckie",)),
    replace(BASE, id="12", title="Eksport ogólnopolski", themes=("EXPORT",)),
    replace(BASE, id="13", title="Bez danych o wielkości", criteria=(), for_sme=None),
    replace(BASE, id="14", title="Zamknięty", status="closed", closes_at=date(2026, 10, 1)),
]


@pytest.fixture
def repos(client):
    profiles = MemoryProfileRepository()
    preferences = MemoryPreferencesRepository()
    app.dependency_overrides[get_profile_repo] = lambda: profiles
    app.dependency_overrides[get_preferences_repo] = lambda: preferences
    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(CALLS)
    app.dependency_overrides[get_today] = lambda: date(2026, 12, 8)
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/login", json=CREDENTIALS).status_code == 200
    return profiles, preferences


def with_profile(client, preferences=True):
    assert client.put("/companies/me", json=PROFILE).status_code == 200
    if preferences:
        assert client.put("/preferences/me", json={**PREFERENCES, "recoveryOrderPending": "NO"}).status_code == 200


def test_calls_require_a_session(client):
    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(CALLS)
    assert client.get("/calls").status_code == 401


def test_without_a_profile_the_list_is_not_personalised(client, repos):
    body = client.get("/calls").json()["data"]
    assert [c["id"] for c in body] == ["10", "11", "12", "13"]  # closed calls are left out
    assert {c["score"] for c in body} == {None}
    assert {c["id"]: c["eligibility"] for c in body}["13"] == "MAYBE"


def test_profile_ranks_the_list(client, repos):
    with_profile(client)
    body = client.get("/calls").json()["data"]
    assert [c["id"] for c in body] == ["11", "12", "13", "10"]
    assert [c["eligibility"] for c in body] == ["ELIGIBLE", "ELIGIBLE", "MAYBE", "NOT_ELIGIBLE"]
    assert body[0]["score"] > body[1]["score"]
    assert body[-1]["reasons"][0]["code"] == "REGION"
    assert body[-1]["reasons"][0]["outcome"] == "FAIL"


def test_profile_ranks_all_calls_before_paging(client, repos):
    with_profile(client)
    first = client.get("/calls", params={"perPage": 2}).json()
    second = client.get("/calls", params={"page": 2, "perPage": 2}).json()
    assert [c["id"] for c in first["data"] + second["data"]] == ["11", "12", "13", "10"]
    assert first["total"] == 4 and first["lastPage"] == 2


def test_matches_hide_excluded_calls_by_default(client, repos):
    with_profile(client)
    assert [c["id"] for c in client.get("/calls/matches").json()] == ["11", "12", "13"]
    every = client.get("/calls/matches", params={"includeNotEligible": "true", "limit": 2}).json()
    assert [c["id"] for c in every] == ["11", "12"]


def test_matches_need_a_profile(client, repos):
    response = client.get("/calls/matches")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "company_profile_missing"


def test_profile_alone_is_enough(client, repos):
    with_profile(client, preferences=False)
    body = client.get("/calls/matches").json()
    # Without project preferences theme, amount and form do not count: both national calls tie
    assert [c["id"] for c in body] == ["11", "12", "13"]


def test_match_detail_lists_every_rule(client, repos):
    with_profile(client)
    body = client.get("/calls/12/match").json()
    assert body["eligibility"] == "ELIGIBLE"
    codes = {rule["code"] for rule in body["rules"]}
    assert {"STATUS", "SIZE", "REGION", "THEME", "AMOUNT", "SUPPORT_FORM", "DEADLINE", "EXCLUSIONS"} <= codes
    theme = next(rule for rule in body["rules"] if rule["code"] == "THEME")
    assert (theme["outcome"], theme["fit"]) == ("INFO", 0.0)
    assert client.get("/calls/999/match").status_code == 404


def test_response_is_stable(client, repos):
    with_profile(client)
    assert client.get("/calls").json() == client.get("/calls").json()


def test_list_carries_the_total_budget(client, repos):
    body = client.get("/calls").json()["data"]
    assert {c["budgetPln"] for c in body} == {50_000_000}


def test_list_and_detail_say_when_the_call_was_imported(client, repos):
    assert {c["importedAt"] for c in client.get("/calls").json()["data"]} == {"2026-11-03T05:15:00Z"}
    assert client.get("/calls/11").json()["importedAt"] == "2026-11-03T05:15:00Z"


def test_detail_without_a_profile_has_no_rules(client, repos):
    body = client.get("/calls/11").json()
    assert body["title"] == "Cyfryzacja na Mazowszu"
    assert (body["program"], body["measure"], body["budgetPln"]) == ("FENG", "2.29", 50_000_000)
    assert (body["opensAt"], body["closesAt"], body["status"]) == ("2026-11-01", "2027-03-31", "open")
    assert body["sources"] == ["portal", "xlsx"]
    assert body["pageText"] == "Bony na cyfryzację\n\n• mikroprzedsiębiorstwa"
    assert body["pageUrl"] == "https://example.test/0/strona"
    assert (body["score"], body["rules"]) == (None, [])


def test_the_list_leaves_the_page_text_out(client, repos):
    body = client.get("/calls").json()
    assert all("pageText" not in call for call in body)


def test_detail_with_a_profile_explains_the_match(client, repos):
    with_profile(client)
    body = client.get("/calls/10").json()
    assert body["eligibility"] == "NOT_ELIGIBLE"
    assert body["rules"][0]["code"] == "REGION"
    assert body["score"] is not None


def test_detail_opens_a_closed_call_and_404s_an_unknown_one(client, repos):
    assert client.get("/calls/14").json()["status"] == "closed"
    assert client.get("/calls/999").status_code == 404


def test_detail_shows_the_guessed_line_of_business(client, repos):
    fishing = replace(
        BASE,
        id="20",
        pkd=("03.12.Z",),
        pkd_confidence="inferred",
        activity_profiles=("FISHING", "AQUACULTURE"),
        activity_confidence="inferred",
        ai_fields=(
            ("pkd", "inferred"),
            ("activity_profiles", "inferred"),
            ("budget_pln", "llm"),
            ("cost_types", "document"),
            ("new", "llm"),
        ),
    )
    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository([fishing])
    body = client.get("/calls/20").json()
    assert (body["activityProfiles"], body["pkdConfidence"]) == (["FISHING", "AQUACULTURE"], "inferred")
    # The app's own field names; a field this backend does not know is left out
    assert body["aiFields"] == {
        "pkd": "inferred",
        "activityProfiles": "inferred",
        "budgetPln": "llm",
        "costTypes": "document",
    }

    with_profile(client)  # PKD 62.01.Z: the matcher derives IT
    body = client.get("/calls/20").json()
    rules = {rule["code"]: rule for rule in body["rules"]}
    assert (rules["ACTIVITY"]["outcome"], rules["ACTIVITY"]["strictness"]) == ("FAIL", "soft")
    assert rules["PKD"]["outcome"] == "INFO"
    assert body["eligibility"] == "MAYBE"
