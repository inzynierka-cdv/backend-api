from app.main import app
from app.preferences.router import get_preferences_repo
from app.preferences.store import MemoryPreferencesRepository

CREDENTIALS = {"email": "pref@example.com", "password": "supersecret"}

PREFERENCES = {
    "projectDescription": "Nowa linia produkcyjna",
    "themes": ["DIGITALISATION"],
    "projectVoivodeship": "mazowieckie",
    "amountMinPln": 50000,
    "amountMaxPln": 250000,
    "supportForms": ["GRANT"],
    "alreadyStarted": "NO",
    "plannedStartDate": "2026-06-01",
    "ownContributionPercent": 15,
    "vatRecoverable": "YES",
    "otherPublicAidSameCosts": "NO",
    "deMinimisLast3YearsEur": 1000,
    "inDifficulty": "NO",
    "recoveryOrderPending": "UNKNOWN",
    "taxOrZusArrears": "NO",
    "sanctionsLinks": "NO",
}


def login(client):
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/login", json=CREDENTIALS).status_code == 200


def test_preferences_require_a_session(client):
    assert client.get("/preferences/me").status_code == 401
    assert client.put("/preferences/me", json=PREFERENCES).status_code == 401


def test_second_save_replaces_preferences(client):
    repo = MemoryPreferencesRepository()
    app.dependency_overrides[get_preferences_repo] = lambda: repo
    login(client)

    assert client.get("/preferences/me").status_code == 404

    created = client.put("/preferences/me", json=PREFERENCES)
    assert created.status_code == 200
    assert created.json()["themes"] == ["DIGITALISATION"]

    updated = client.put("/preferences/me", json={**PREFERENCES, "projectVoivodeship": "pomorskie"})
    assert updated.status_code == 200

    loaded = client.get("/preferences/me")
    assert loaded.status_code == 200
    assert loaded.json()["projectVoivodeship"] == "pomorskie"
    assert len(repo._rows) == 1
