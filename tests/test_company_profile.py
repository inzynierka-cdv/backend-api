import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.companies.models import UserDetails
from app.companies.profile import CompanyProfileIn, MemoryProfileRepository, SqlProfileRepository
from app.main import app
from app.companies.dependencies import get_profile_repo

CREDENTIALS = {"email": "firma@example.com", "password": "supersecret"}

PROFILE = {
    "name": "Przykładowa Firma",
    "nip": "1234563218",
    "regon": "123456785",
    "krs": "",
    "legalForm": "SP_ZOO",
    "street": "ul. Testowa 12",
    "postalCode": "00-950",
    "city": "Warszawa",
    "voivodeship": "mazowieckie",
    "pkdMain": "62.01.Z",
    "employees": 12,
    "turnoverEur": 1_500_000,
    "balanceSheetEur": 900_000,
    "turnoverPrevEur": 1_200_000,
    "balancePrevEur": 800_000,
    "hasLinkedEnterprises": False,
    "linkedEnterprisesNote": "",
}


def login(client):
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/login", json=CREDENTIALS).status_code == 200


def test_profile_requires_session(client):
    assert client.get("/companies/me").status_code == 401
    assert client.put("/companies/me", json=PROFILE).status_code == 401


def test_second_save_replaces_the_same_profile(client):
    repo = MemoryProfileRepository()
    app.dependency_overrides[get_profile_repo] = lambda: repo
    login(client)

    assert client.get("/companies/me").status_code == 404

    created = client.put("/companies/me", json=PROFILE)
    assert created.status_code == 200
    assert created.json()["sizeCategory"] == "SMALL"
    assert created.json()["name"] == PROFILE["name"]

    updated = client.put("/companies/me", json={**PROFILE, "name": "Nowa nazwa", "employees": 3})
    assert updated.status_code == 200
    body = updated.json()
    assert body["name"] == "Nowa nazwa"
    assert body["sizeCategory"] == "MICRO"

    loaded = client.get("/companies/me")
    assert loaded.status_code == 200
    assert loaded.json()["name"] == "Nowa nazwa"
    assert len(repo._rows) == 1

    assert client.delete("/companies/me").status_code == 204
    assert client.get("/companies/me").status_code == 404
    assert repo._rows == {}


def test_sql_repository_keeps_one_row_per_user():
    engine = create_engine("sqlite://")
    UserDetails.__table__.create(engine)
    repo = SqlProfileRepository(sessionmaker(bind=engine, expire_on_commit=False))
    user_id = uuid.uuid4()
    data = CompanyProfileIn(**PROFILE)

    repo.upsert(user_id, data)
    repo.upsert(user_id, data.model_copy(update={"name": "Po zmianie"}))

    stored = repo.get(user_id)
    assert stored is not None
    assert stored.name == "Po zmianie"
    assert stored.sizeCategory == "SMALL"

    with sessionmaker(bind=engine)() as session:
        assert session.query(UserDetails).count() == 1


def test_profile_keeps_every_pkd_with_the_main_one_first(client):
    repo = MemoryProfileRepository()
    app.dependency_overrides[get_profile_repo] = lambda: repo
    login(client)

    saved = client.put("/companies/me", json={**PROFILE, "pkd": ["62.02.z", "62.01.Z", " 63.11.Z "]})
    assert saved.status_code == 200
    assert saved.json()["pkd"] == ["62.01.Z", "62.02.Z", "63.11.Z"]
    assert client.get("/companies/me").json()["pkd"] == ["62.01.Z", "62.02.Z", "63.11.Z"]


def test_profile_drops_a_malformed_pkd_instead_of_failing(client):
    app.dependency_overrides[get_profile_repo] = lambda: MemoryProfileRepository()
    login(client)
    saved = client.put("/companies/me", json={**PROFILE, "pkd": ["informatyka", "6202Z"]})
    assert saved.status_code == 200
    assert saved.json()["pkd"] == ["62.01.Z", "6202Z"]


def test_profile_keeps_the_chosen_activity_profiles(client):
    repo = MemoryProfileRepository()
    app.dependency_overrides[get_profile_repo] = lambda: repo
    login(client)
    saved = client.put("/companies/me", json={**PROFILE, "activityProfiles": ["IT", "RESEARCH", "IT"]})
    assert saved.status_code == 200
    assert saved.json()["activityProfiles"] == ["IT", "RESEARCH"]
    assert client.get("/companies/me").json()["activityProfiles"] == ["IT", "RESEARCH"]


def test_unknown_activity_profile_is_rejected(client):
    app.dependency_overrides[get_profile_repo] = lambda: MemoryProfileRepository()
    login(client)
    assert client.put("/companies/me", json={**PROFILE, "activityProfiles": ["SPACE_MINING"]}).status_code == 422


def test_sql_repository_stores_activity_profiles():
    engine = create_engine("sqlite://")
    UserDetails.__table__.create(engine)
    repo = SqlProfileRepository(sessionmaker(bind=engine, expire_on_commit=False))
    user_id = uuid.uuid4()
    repo.upsert(user_id, CompanyProfileIn(**PROFILE, activityProfiles=["AQUACULTURE", "FISHING"]))
    assert repo.get(user_id).activityProfiles == ["AQUACULTURE", "FISHING"]
