def test_healthz_reports_ok_without_cookie(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.get_json() == {"status": "ok"}
    assert "Set-Cookie" not in r.headers
    assert r.headers["Cache-Control"] == "no-store"


def test_healthz_reports_the_live_version(client, monkeypatch):
    from app.main import routes
    monkeypatch.setattr(routes, "LIVE_VERSION", "a" * 40)
    assert client.get("/healthz").get_json() == {"status": "ok", "version": "a" * 40}
