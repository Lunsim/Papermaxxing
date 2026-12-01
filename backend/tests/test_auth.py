from app.services import memory


def signup(client, username="alex", password="pass"):
    return client.post("/api/auth/signup", json={"username": username, "password": password})


def test_signup_logs_in_and_creates_defaults(client):
    r = signup(client, "Alex")
    assert r.status_code == 201
    user = r.json()
    assert user["username"] == "alex"  # normalized
    assert user["onboarded"] is False

    me = client.get("/api/me")
    assert me.status_code == 200 and me.json()["id"] == user["id"]

    prefs = client.get("/api/me/prefs").json()
    assert prefs["version"] == 1
    assert prefs["data"]["presentation"]["mode"] == "original"
    assert memory.user_memory_path(user["id"]).exists()


def test_signup_validation(client):
    assert signup(client, "ab").status_code == 400  # too short
    assert signup(client, "bad name").status_code == 400
    assert signup(client, "alex", "123").status_code == 400  # password too short
    assert signup(client, "alex").status_code == 201
    assert signup(client, "ALEX").status_code == 409  # taken, case-insensitive


def test_login_logout_flow(client):
    signup(client)
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401

    assert client.post("/api/auth/login", json={"username": "alex", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ALEX", "password": "pass"}).status_code == 200
    assert client.get("/api/me").status_code == 200


def test_password_is_hashed(client):
    from app.core.db import SessionLocal
    from app.models import User

    signup(client, "alex", "secret-pass")
    with SessionLocal() as db:
        stored = db.query(User).one().password_hash
    assert "secret-pass" not in stored and stored.startswith("$2")


def test_prefs_are_versioned(client):
    signup(client)
    prefs = client.get("/api/me/prefs").json()["data"]
    prefs["ai"]["answer_length"] = "long"
    r = client.put("/api/me/prefs", json=prefs)
    assert r.json()["version"] == 2
    assert client.get("/api/me/prefs").json()["data"]["ai"]["answer_length"] == "long"


def test_onboarded_and_memory(client):
    signup(client)
    assert client.post("/api/me/onboarded").json()["onboarded"] is True
    client.put("/api/me/memory", json={"text": "## Profile\n- likes examples\n"})
    assert "likes examples" in client.get("/api/me/memory").json()["text"]
    client.delete("/api/me/memory")
    assert "likes examples" not in client.get("/api/me/memory").json()["text"]


def test_protected_routes_need_login(client):
    for path in ["/api/me", "/api/me/prefs", "/api/me/memory"]:
        assert client.get(path).status_code == 401
