import gzip
import io
import json

import pytest

from app import create_app
from app.backup import export_data, import_data
from app.extensions import db
from app.models import User, UserAvatar
from config import TestConfig
from tests.conftest import login


def _backup(app):
    buf = io.BytesIO()
    with app.app_context():
        counts = export_data(buf)
    buf.seek(0)
    return buf, counts


def test_export_then_restore_into_new_database(app, data):
    member = User.query.filter_by(email="member@t.dev").first()
    db.session.add(UserAvatar(user_id=member.id, data=b"\x00\x01binary\xff", mime="image/webp"))
    db.session.commit()
    pw_hash, joined = member.password_hash, member.created_at
    buf, counts = _backup(app)
    assert counts["users"] == 5 and counts["user_avatars"] == 1

    other = create_app(TestConfig)
    with other.app_context():
        db.create_all()
        restored = import_data(buf)
        assert restored == {k: v for k, v in counts.items() if v}
        u = User.query.filter_by(email="member@t.dev").first()
        assert u.password_hash == pw_hash and u.created_at == joined
        assert db.session.get(UserAvatar, u.id).data == b"\x00\x01binary\xff"
        assert u.check_password("Password123")
        # new rows get fresh ids after a restore
        new = User(email="new@t.dev", full_name="New", role=u.role)
        new.set_password("Password123")
        db.session.add(new)
        db.session.commit()
        assert new.id > max(x.id for x in User.query.filter(User.id != new.id))
        db.session.remove()
        db.drop_all()


def test_restore_refuses_non_empty_database_unless_wipe(app, data):
    buf, counts = _backup(app)
    with pytest.raises(ValueError, match="not empty"):
        import_data(buf)
    buf.seek(0)
    User.query.filter_by(email="member2@t.dev").delete()
    db.session.commit()
    assert import_data(buf, wipe=True)["users"] == 5
    assert User.query.filter_by(email="member2@t.dev").count() == 1


def test_restore_rejects_cut_off_file(app, data):
    buf, _ = _backup(app)
    lines = gzip.decompress(buf.getvalue()).splitlines()[:-3]
    with pytest.raises(ValueError, match="incomplete"):
        import_data(io.BytesIO(gzip.compress(b"\n".join(lines) + b"\n")), wipe=True)
    assert User.query.count() == 5  # nothing changed


def test_only_super_admin_can_download(client, data):
    login(client, "member@t.dev")
    assert client.post("/admin/backup").status_code == 403
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    r = client.post("/admin/backup")
    assert r.status_code == 200
    assert r.headers["Content-Disposition"].startswith("attachment; filename=girls-castle-backup-")
    header = json.loads(gzip.decompress(r.data).splitlines()[0])
    assert header["format"] == "girls-castle-backup"
