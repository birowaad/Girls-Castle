"""Relay (TURN) logins handed to the voice rooms."""
import base64
import hashlib
import hmac
import time
from unittest import mock

import pytest

from app.voice import ice


@pytest.fixture(autouse=True)
def _no_cache():
    ice._cache.update(until=0, servers=None)
    yield
    ice._cache.update(until=0, servers=None)


URLS = "turn:192.0.2.1:3478?transport=udp, turns:castle.test:5349?transport=tcp"


def _set(app, monkeypatch, **kw):
    for k in ("TURN_KEY_ID", "TURN_KEY_API_TOKEN", "TURN_URLS", "TURN_SECRET", "TURN_USERNAME", "TURN_CREDENTIAL"):
        monkeypatch.setitem(app.config, k, kw.get(k))


def test_no_relay_configured_is_stun_only(app, monkeypatch):
    _set(app, monkeypatch, TURN_URLS="", TURN_SECRET="")
    assert ice.ice_servers() == [ice.STUN]


def test_own_relay_gets_a_signed_login_that_expires(app, monkeypatch):
    _set(app, monkeypatch, TURN_URLS=URLS, TURN_SECRET="s3cret")
    stun, relay = ice.ice_servers()
    assert relay["urls"] == ["turn:192.0.2.1:3478?transport=udp", "turns:castle.test:5349?transport=tcp"]
    assert 23 * 3600 < int(relay["username"].split(":")[0]) - time.time() <= 86400
    want = base64.b64encode(hmac.new(b"s3cret", relay["username"].encode(), hashlib.sha1).digest()).decode()
    assert relay["credential"] == want
    assert ice.ice_servers()[1]["username"] != relay["username"]


def test_own_relay_is_used_while_cloudflare_fails(app, monkeypatch):
    _set(app, monkeypatch, TURN_URLS=URLS, TURN_SECRET="s3cret", TURN_KEY_ID="k", TURN_KEY_API_TOKEN="t")
    with mock.patch.object(ice, "_cloudflare", side_effect=OSError("down")) as cf:
        assert ice.ice_servers()[1]["urls"][0].startswith("turn:192.0.2.1")
        assert len(ice.ice_servers()) == 2 and cf.call_count == 1    # not asked again for two minutes


def test_cloudflare_key_is_used_first_and_cached(app, monkeypatch):
    _set(app, monkeypatch, TURN_URLS=URLS, TURN_SECRET="s3cret", TURN_KEY_ID="k", TURN_KEY_API_TOKEN="t")
    cf_servers = [{"urls": ["turn:turn.cloudflare.com:3478"], "username": "u", "credential": "c"}]
    with mock.patch.object(ice, "_cloudflare", return_value=cf_servers) as cf:
        assert ice.ice_servers() == cf_servers and ice.ice_servers() == cf_servers
        assert cf.call_count == 1


def test_fixed_credentials_still_work(app, monkeypatch):
    _set(app, monkeypatch, TURN_URLS=URLS, TURN_USERNAME="u", TURN_CREDENTIAL="c")
    relay = ice.ice_servers()[1]
    assert (relay["username"], relay["credential"]) == ("u", "c")
