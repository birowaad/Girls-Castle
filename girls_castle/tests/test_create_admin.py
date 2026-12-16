from app.models import User


def _run(app, monkeypatch, email, password, reset=None):
    monkeypatch.setenv("ADMIN_EMAIL", email)
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    if reset:
        monkeypatch.setenv("ADMIN_RESET_PASSWORD", reset)
    else:
        monkeypatch.delenv("ADMIN_RESET_PASSWORD", raising=False)
    result = app.test_cli_runner().invoke(args=["create-admin"])
    assert result.exit_code == 0, result.output
    return result.output


def test_new_admin_email_with_stray_spaces_can_log_in(app, client, monkeypatch):
    out = _run(app, monkeypatch, "  New.Admin@T.dev \n", " Secret123pass\n")
    assert "new account" in out
    u = User.query.filter_by(email="new.admin@t.dev").first()
    assert u and u.role.name == "super_admin" and u.check_password("Secret123pass")
    r = client.post("/auth/login", data={"email": "new.admin@t.dev", "password": "Secret123pass"})
    assert r.status_code == 302


def test_existing_password_kept_unless_reset_flag(app, monkeypatch):
    _run(app, monkeypatch, "boss@t.dev", "FirstPass123")
    assert "password unchanged" in _run(app, monkeypatch, "boss@t.dev", "OtherPass456")
    u = User.query.filter_by(email="boss@t.dev").first()
    assert u.check_password("FirstPass123")
    assert "password reset" in _run(app, monkeypatch, "boss@t.dev", "OtherPass456", reset="1")
    assert u.check_password("OtherPass456")
