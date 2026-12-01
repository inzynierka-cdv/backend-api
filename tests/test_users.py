CREDENTIALS = {"email": "jan@example.com", "password": "supersecret"}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_register_duplicate_email(client):
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/register", json=CREDENTIALS).status_code == 409


def test_login_wrong_password(client):
    client.post("/users/register", json=CREDENTIALS)
    response = client.post(
        "/users/login", json={**CREDENTIALS, "password": "wrong-password"}
    )
    assert response.status_code == 401


def test_session_flow(client):
    client.post("/users/register", json=CREDENTIALS)

    assert client.get("/users/me").status_code == 401

    assert client.post("/users/login", json=CREDENTIALS).status_code == 200
    me = client.get("/users/me")
    assert me.status_code == 200
    assert me.json()["email"] == CREDENTIALS["email"]

    token = client.cookies.get("access_token")
    assert client.post("/users/logout").status_code == 204

    client.cookies.set("access_token", token)
    assert client.get("/users/me").status_code == 401
