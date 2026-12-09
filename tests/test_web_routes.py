"""Integration checks for the separate public, sign-in and console pages."""

def test_public_page_and_login_are_independent(client):
    landing = client.get("/")
    assert landing.status_code == 200
    assert b'id="landing-view"' in landing.data
    assert b'id="app-shell"' not in landing.data
    assert b'id="login-form"' not in landing.data
    login = client.get("/login")
    assert login.status_code == 200
    assert b'id="login-form"' in login.data
    assert b'id="app-shell"' not in login.data
    assert client.get("/dashboard").status_code == 302
    assert client.get("/dashboard/twin").headers["Location"].endswith("/login?view=twin")


def test_console_routes_respect_session_and_role(client):
    assert client.post("/api/auth/login", json={"username":"resident","password":"resident123"}).status_code == 200
    for route, view in [("/dashboard", "monitoring"),("/dashboard/twin","twin"),("/dashboard/alerts","alerts"),("/dashboard/maintenance","maintenance"),("/dashboard/config","config"),("/dashboard/audit","audit")]:
        res = client.get(route)
        assert res.status_code == 200
        assert f'data-initial-view="{view}"'.encode() in res.data
        assert b'id="app-shell"' in res.data
        assert b'id="landing-view"' not in res.data
        assert b'id="login-form"' not in res.data
    assert client.get("/").status_code == 200
    assert client.get("/dashboard/not-a-page").status_code == 404
    assert client.get("/login").status_code == 302
    client.post("/api/auth/logout")
    assert client.get("/dashboard/alerts").status_code == 302
    assert client.post("/api/auth/login", json={"username":"technician","password":"tech123"}).status_code == 200
    assert client.get("/dashboard/twin").status_code == 200
    assert client.get("/dashboard/config").status_code == 302
