from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.calls.dependencies import get_call_repository
from app.calls.loader_repository import CRITERIA_CODES, LoaderApiCallRepository
from app.calls.repository import CallQuery, CallSourceUnavailable, InMemoryCallRepository
from app.core.config import settings
from app.main import app
from app.matching.facts import CallFacts, Criterion
from tests.test_matching_api import CREDENTIALS

OFFER = {
    "offer_id": "42",
    "title": "  Bon na cyfryzację ",
    "institution": "PARP",
    "program": "FENG",
    "measure": "2.29",
    "description": "Opis",
    "sources": ["portal", "xlsx"],
    "budget_pln": "50000000.00",
    "status": "open",
    "opens_on": "2026-11-01",
    "closes_on": "2027-03-31",
    "imported_at": "2026-11-03T06:15:00+01:00",
    "approximate_deadline": None,
    "support_form": "voucher",
    "amount_min": None,
    "amount_max": 10000,
    "currency": "pln",
    "regions": ["mazowieckie"],
    "pkd": ["62.01.Z"],
    "themes": ["DIGITALISATION"],
    "groups": ["sme"],
    "url": None,
    "for_sme": True,
    "for_sme_origin": "column",
    "criteria": [
        {"code": "SIZE", "operator": "in", "value_text": "micro", "value_num": None, "value_num_to": None,
         "strictness": None, "confidence": "column"},
    ],
}


def loader(handler) -> LoaderApiCallRepository:
    return LoaderApiCallRepository(httpx.Client(base_url="http://loader.test", transport=httpx.MockTransport(handler)))


class TestLoaderApiCallRepository:
    def test_search_sends_the_filters_and_maps_the_offer(self):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=[OFFER])

        query = CallQuery(q=" bon ", region="mazowieckie", pkd="62.01", support_form="VOUCHER")
        [call] = loader(handler).search(query)

        assert seen[0].url.path == "/offers"
        params = seen[0].url.params
        assert (params["q"], params["region"], params["pkd"], params["support_form"]) == (
            "bon", "mazowieckie", "62.01", "voucher"
        )
        assert params.get_list("criteria") == list(CRITERIA_CODES)

        assert (call.id, call.title, call.support_form, call.currency) == ("42", "Bon na cyfryzację", "VOUCHER", "PLN")
        assert (call.opens_at, call.closes_at) == (date(2026, 11, 1), date(2027, 3, 31))
        assert (call.budget_pln, call.amount_max, call.url) == (50_000_000.0, 10_000.0, "")
        assert call.regions == ("mazowieckie",) and call.groups == ("sme",)
        assert call.criteria == (Criterion("SIZE", "in", "micro", strictness="hard", confidence="column"),)
        assert call.imported_at == datetime(2026, 11, 3, 6, 15, tzinfo=timezone(timedelta(hours=1)))

    def test_blank_filters_are_not_sent(self):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=[])

        assert loader(handler).search(CallQuery(q="  ", region="")) == []
        assert set(seen[0].url.params.keys()) == {"criteria"}

    def test_detail_carries_the_page_and_the_model_facts(self):
        detail = OFFER | {
            "page_text": "Tekst strony",
            "page_url": "https://example.test/strona",
            "regions_confidence": "llm",
            "pkd": ["03.12.Z"],
            "pkd_confidence": "inferred",
            "activity_profiles": ["FISHING", "AQUACULTURE"],
            "activity_confidence": "inferred",
            "ai_fields": {"pkd": "inferred", "budget_pln": "llm", "regions": "guessed?", "beneficiaries": "document"},
        }
        call = loader(lambda request: httpx.Response(200, json=detail)).get("42")
        assert (call.page_text, call.page_url) == ("Tekst strony", "https://example.test/strona")
        assert (call.regions_confidence, call.pkd_confidence) == ("llm", "inferred")
        assert (call.activity_profiles, call.activity_confidence) == (("FISHING", "AQUACULTURE"), "inferred")
        # An unknown kind is dropped rather than shown as if AI had extracted the value
        assert call.ai_fields == (("pkd", "inferred"), ("budget_pln", "llm"), ("beneficiaries", "document"))

    def test_regulamin_facts_warn_until_the_gate_is_passed(self, monkeypatch):
        document = OFFER | {
            "regions_confidence": "document",
            "pkd_confidence": "document",
            "criteria": [
                {"code": "SIZE", "operator": "flag", "value_text": "no", "strictness": "hard", "confidence": "document",
                 "evidence": "Wnioskodawcą może być wyłącznie JST", "document_url": "https://example.test/r.pdf"},
                {"code": "GROUP", "operator": "in", "value_text": "startup", "strictness": "hard",
                 "confidence": "column"},
            ],
        }

        def call():
            return loader(lambda request: httpx.Response(200, json=document)).get("42")

        monkeypatch.setattr(settings, "document_facts_hard", False)
        gated = call()
        assert (gated.regions_confidence, gated.pkd_confidence) == ("llm", "llm")
        assert [(c.strictness, c.confidence) for c in gated.criteria] == [("soft", "document"), ("hard", "column")]

        monkeypatch.setattr(settings, "document_facts_hard", True)
        bound = call()
        assert (bound.regions_confidence, bound.pkd_confidence) == ("document", "document")
        assert [(c.strictness, c.confidence) for c in bound.criteria] == [("hard", "document"), ("hard", "column")]

    def test_offer_from_a_loader_without_the_import_time_has_none(self):
        offer = {key: value for key, value in OFFER.items() if key != "imported_at"}
        [call] = loader(lambda request: httpx.Response(200, json=[offer])).search(CallQuery())
        assert call.imported_at is None

    def test_unknown_support_form_becomes_other(self):
        offer = {**OFFER, "support_form": None, "currency": "USD", "title": None}
        [call] = loader(lambda request: httpx.Response(200, json=[offer])).search(CallQuery())
        assert (call.support_form, call.currency, call.title) == ("OTHER", "PLN", "Nabór bez tytułu")

    def test_get_maps_404_to_none(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=OFFER) if request.url.path == "/offers/42" else httpx.Response(404)

        repo = loader(handler)
        assert repo.get("42").id == "42"
        assert repo.get("7") is None

    def test_aliases_send_the_saved_ids_and_map_them_to_the_new_ones(self):
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=[{"alias_id": "263", "offer_id": "94"}])

        assert loader(handler).aliases(["263", "7"]) == {"263": "94"}
        assert requests[0].url.path == "/offers/aliases"
        assert requests[0].url.params.get_list("ids") == ["263", "7"]

    def test_aliases_from_a_loader_without_them_are_unavailable(self):
        # An older loader takes "aliases" for an offer id and answers 404
        with pytest.raises(CallSourceUnavailable):
            loader(lambda request: httpx.Response(404)).aliases(["263"])

    @pytest.mark.parametrize(
        "handler",
        [
            lambda request: httpx.Response(500),
            lambda request: httpx.Response(200, content=b"not json"),
            lambda request: (_ for _ in ()).throw(httpx.ConnectError("refused")),
        ],
    )
    def test_failures_become_unavailable(self, handler):
        with pytest.raises(CallSourceUnavailable):
            loader(handler).search(CallQuery())


BASE = CallFacts(id="0", title="Nabór", status="open", support_form="GRANT")
CALLS = [
    replace(BASE, id="1", title="Bon na CYFRYZACJĘ", regions=("mazowieckie",), pkd=("62.01.Z",), support_form="VOUCHER"),
    replace(BASE, id="2", title="Pożyczka na OZE", regions=("lubelskie",), pkd=("10.11.Z",), support_form="LOAN"),
    replace(BASE, id="3", title="Ogólnopolski", regions=("country",)),
    replace(BASE, id="4", title="Bez danych"),
    replace(BASE, id="5", title="Zamknięty bon", status="closed"),
]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (CallQuery(), ["1", "2", "3", "4"]),
        (CallQuery(q=" cyfryzację "), ["1"]),
        (CallQuery(region="mazowieckie"), ["1", "3", "4"]),
        (CallQuery(pkd="6201"), ["1", "3", "4"]),
        (CallQuery(pkd="62.01.z"), ["1", "3", "4"]),
        (CallQuery(support_form="LOAN"), ["2"]),
        (CallQuery(q="bon", region="lubelskie"), []),
    ],
)
def test_in_memory_filters(query, expected):
    assert [call.id for call in InMemoryCallRepository(CALLS).search(query)] == expected


@pytest.fixture
def logged_in(client):
    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(CALLS)
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/login", json=CREDENTIALS).status_code == 200
    return client


def ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return sorted(call["id"] for call in response.json()["data"])


def test_calls_endpoint_applies_the_panel_filters(logged_in):
    assert ids(logged_in.get("/calls", params={"q": "bon"})) == ["1"]
    assert ids(logged_in.get("/calls", params={"region": "lubelskie"})) == ["2", "3", "4"]
    assert ids(logged_in.get("/calls", params={"supportForm": "LOAN"})) == ["2"]
    # Without a profile eligibility falls back to for_sme, unknown everywhere here
    assert ids(logged_in.get("/calls", params={"eligibility": "MAYBE"})) == ["1", "2", "3", "4"]
    assert ids(logged_in.get("/calls", params={"eligibility": "ELIGIBLE"})) == []
    assert logged_in.get("/calls", params={"supportForm": "lottery"}).status_code == 422


def test_calls_endpoint_pages(logged_in):
    body = logged_in.get("/calls", params={"page": 2, "perPage": 3}).json()
    assert [c["id"] for c in body["data"]] == ["4"]
    assert (body["page"], body["perPage"], body["total"], body["lastPage"]) == (2, 3, 4, 2)
    # The eligibility filter runs after the search, and the page is cut after it
    body = logged_in.get("/calls", params={"eligibility": "MAYBE", "perPage": 3}).json()
    assert ([c["id"] for c in body["data"]], body["total"]) == (["1", "2", "3"], 4)
    assert logged_in.get("/calls", params={"page": 0}).status_code == 422
    assert logged_in.get("/calls", params={"perPage": 101}).status_code == 422


def test_unavailable_source_is_a_503(logged_in):
    class Down:
        def search(self, query):
            raise CallSourceUnavailable("down")

        def get(self, call_id):
            raise CallSourceUnavailable("down")

    app.dependency_overrides[get_call_repository] = Down
    for path in ("/calls", "/calls/1"):
        response = logged_in.get(path)
        assert response.status_code == 503
        assert response.json() == {"detail": "Nie udało się odczytać naborów"}
