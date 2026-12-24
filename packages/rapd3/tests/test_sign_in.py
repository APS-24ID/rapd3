"""Signing in through an OpenID Connect provider: a fake provider, here in the
test, that signs real tokens, and the hub's app in front of it."""

import argparse
import base64
import hashlib
import json
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient

from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.command import _sign_in_settings
from rapd3.hub.sign_in import (
    SESSIONS,
    BadSignInSettings,
    Settings,
    SignIn,
    _now,
    client_secret,
    load_settings,
    new_local_key,
    read_local_key,
    safe_next,
)
from rapd3.hub.store import remember

ISSUER = "https://id.example.org"
CLIENT = "rapd3"
SECRET = "client-secret-for-tests"
PUBLIC = "http://127.0.0.1:8730"
PROJECT = "6b1f80000000000000000aaa"


def _rsa():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeProvider:
    """Discovery, keys, and a token endpoint that checks what a real one would."""

    def __init__(self):
        self.keys = {"k1": _rsa()}
        self.codes: dict[str, dict] = {}
        self.token_requests: list[httpx.Request] = []
        self.jwks_fetches = 0
        self.claims: dict = {}  # added to, or replacing, the ID token's
        self.sign = None  # (key, alg, kid) to sign with instead

    def config(self) -> dict:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/jwks",
            "id_token_signing_alg_values_supported": ["RS256", "ES256", "HS256", "none"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        }

    def jwks(self) -> dict:
        keys = []
        for kid, key in self.keys.items():
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
            keys.append(jwk | {"kid": kid, "use": "sig", "alg": "RS256"})
        return {"keys": keys}

    def authorize(self, location: str, sub: str = "person-1") -> tuple[str, str]:
        """What the provider does with the browser: the person signs in, and is sent
        back with a code."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
        assert location.startswith(f"{ISSUER}/authorize?")
        code = f"code-{len(self.codes)}"
        self.codes[code] = query | {"sub": sub}
        return code, query["state"]

    def id_token(self, asked: dict) -> str:
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "sub": asked["sub"],
            "aud": CLIENT,
            "iat": now,
            "exp": now + 300,
            "nonce": asked["nonce"],
            "name": "Ada Example",
            "email": "ada@example.org",
        } | self.claims
        claims = {k: v for k, v in claims.items() if v is not None}
        key, alg, kid = self.sign or (self.keys["k1"], "RS256", "k1")
        return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid} if kid else None)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json=self.config())
        if path == "/jwks":
            self.jwks_fetches += 1
            return httpx.Response(200, json=self.jwks())
        if path == "/token":
            self.token_requests.append(request)
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            given = request.headers.get("authorization", "")
            if given != "Basic " + base64.b64encode(f"{CLIENT}:{SECRET}".encode()).decode():
                return httpx.Response(401, json={"error": "invalid_client"})
            asked = self.codes.pop(form.get("code"), None)
            if asked is None or form["redirect_uri"] != asked["redirect_uri"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
                .rstrip(b"=")
                .decode()
            )
            if challenge != asked["code_challenge"]:
                return httpx.Response(
                    400, json={"error": "invalid_grant", "error_description": "PKCE"}
                )
            return httpx.Response(
                200,
                json={
                    "id_token": self.id_token(asked),
                    "access_token": "not-kept",
                    "refresh_token": "not-kept",
                    "token_type": "Bearer",
                },
            )
        return httpx.Response(404)


def settings(**changed) -> Settings:
    given = {
        "issuer": ISSUER,
        "client_id": CLIENT,
        "allow": frozenset({"person-1"}),
        "public_url": PUBLIC,
        "client_secret": SECRET,
    }
    return Settings(**(given | changed))


@pytest.fixture
def hub(tmp_path):
    hub = Hub(open_store(*remember(tmp_path, None, None)), project_id=PROJECT)
    yield hub
    hub.store.close()


@pytest.fixture
def provider():
    return FakeProvider()


def _app(hub, provider, tmp_path, *, on=True, local_key="local-key-for-tests", **changed):
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text("<!doctype html><title>rapd3</title>")
    sign_in = None
    if on:
        sign_in = SignIn(
            settings(**changed),
            hub.store.db,
            http=httpx.Client(transport=httpx.MockTransport(provider.handle)),
        )
        sign_in.prepare()
    app = make_app(hub, site=site, sign_in=sign_in, local_key=local_key if on else None)
    return TestClient(app, base_url=PUBLIC)


@pytest.fixture
def client(hub, provider, tmp_path):
    return _app(hub, provider, tmp_path)


def sign_in(client, provider, sub="person-1", next_path="/datasets/abc"):
    left = client.get("/api/v1/sign-in", params={"next": next_path}, follow_redirects=False)
    assert left.status_code == 302, left.text
    code, state = provider.authorize(left.headers["location"], sub)
    return client.get(
        "/api/v1/sign-in/callback", params={"code": code, "state": state}, follow_redirects=False
    )


def test_without_sign_in_the_api_is_open_and_says_so(hub, provider, tmp_path):
    client = _app(hub, provider, tmp_path, on=False)
    assert client.get("/api/v1/me").json() == {
        "sign_in": False,
        "person": None,
        "view_as": False,
        "sharing": False,
    }
    assert client.get("/api/v1/datasets").status_code == 200
    assert client.get("/api/v1/sign-in", follow_redirects=False).status_code == 404


def test_with_sign_in_the_api_needs_a_session(client):
    refused = client.get("/api/v1/datasets")
    assert refused.status_code == 401
    assert refused.json() == {"detail": "sign in first"}
    assert refused.headers["www-authenticate"].startswith("Bearer")
    for path in ("/api/v1/openapi.json", "/api/v1/docs", "/api/v1/events/stream", "/api/v1/nope"):
        assert client.get(path).status_code == 401, path
    # open: health, who is signed in, and the website's own files, which hold no data
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/me").json() == {
        "sign_in": True,
        "person": None,
        "view_as": False,
        "sharing": False,
    }
    assert client.get("/datasets/abc").status_code == 200


def test_signing_in_makes_a_session_and_keeps_none_of_the_providers_tokens(client, provider, hub):
    left = client.get("/api/v1/sign-in", params={"next": "/datasets/abc"}, follow_redirects=False)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(left.headers["location"]).query).items()}
    assert asked["response_type"] == "code"
    assert asked["client_id"] == CLIENT
    assert asked["redirect_uri"] == f"{PUBLIC}/api/v1/sign-in/callback"
    assert asked["scope"].split() == ["openid", "profile", "email"]
    assert asked["code_challenge_method"] == "S256"
    assert len(asked["state"]) >= 40 and len(asked["nonce"]) >= 40

    code, state = provider.authorize(left.headers["location"])
    back = client.get(
        "/api/v1/sign-in/callback", params={"code": code, "state": state}, follow_redirects=False
    )
    assert back.status_code == 303, back.text
    assert back.headers["location"] == "/datasets/abc"
    cookie = back.headers["set-cookie"]
    assert cookie.startswith("rapd3-session=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie

    assert client.get("/api/v1/me").json() == {
        "sign_in": True,
        "person": {
            "sub": "person-1",
            "name": "Ada Example",
            "email": "ada@example.org",
            "staff": True,
            "groups": [],
        },
        "view_as": False,
        "sharing": True,
    }
    assert client.get("/api/v1/datasets").status_code == 200
    # the session is kept by the key's hash, and nothing of the provider's
    (kept,) = hub.store.db[SESSIONS].find()
    assert kept["_id"] != client.cookies["rapd3-session"]
    assert "not-kept" not in json.dumps(kept, default=str)
    assert client.cookies["rapd3-session"] not in json.dumps(kept, default=str)


def test_a_session_ends_when_it_expires_or_the_person_signs_out(client, provider, hub):
    sign_in(client, provider)
    assert client.get("/api/v1/datasets").status_code == 200
    hub.store.db[SESSIONS].update_many({}, {"$set": {"expires": _now() - timedelta(seconds=1)}})
    assert client.get("/api/v1/datasets").status_code == 401

    sign_in(client, provider)
    assert client.post("/api/v1/sign-out").status_code == 204
    # the expired one stays until the database's TTL pass takes it
    assert hub.store.db[SESSIONS].count_documents({"expires": {"$gt": _now()}}) == 0
    assert client.get("/api/v1/datasets").status_code == 401


def test_taking_someone_off_the_list_ends_their_session_at_once(hub, provider, tmp_path):
    client = _app(hub, provider, tmp_path)
    sign_in(client, provider)
    later = _app(hub, provider, tmp_path, allow=frozenset({"someone-else"}))
    later.cookies = client.cookies
    assert later.get("/api/v1/datasets").status_code == 401


def test_someone_not_on_the_list_is_not_let_in(client, provider, hub):
    back = sign_in(client, provider, sub="stranger")
    assert back.status_code == 403
    assert "stranger" in back.text and "set-cookie" not in back.headers
    assert hub.store.db[SESSIONS].count_documents({}) == 0


def test_the_way_back_works_once(client, provider):
    left = client.get("/api/v1/sign-in", follow_redirects=False)
    code, state = provider.authorize(left.headers["location"])
    first = client.get("/api/v1/sign-in/callback", params={"code": code, "state": state})
    assert first.status_code == 200  # followed to the page
    again = client.get(
        "/api/v1/sign-in/callback", params={"code": code, "state": state}, follow_redirects=False
    )
    assert again.status_code == 400
    assert "expired or was already used" in again.text
    unknown = client.get("/api/v1/sign-in/callback", params={"code": "x", "state": "made-up"})
    assert unknown.status_code == 400


def _other_signers():
    stranger = _rsa()
    ec_key = ec.generate_private_key(ec.SECP256R1())
    return {
        "a key the provider does not publish": (stranger, "RS256", "k1"),
        "an unknown key id": (stranger, "RS256", "k9"),
        "the client secret (HS256)": (SECRET, "HS256", "k1"),
        "an EC key not published": (ec_key, "ES256", "k1"),
    }


@pytest.mark.parametrize("signer", list(_other_signers()))
def test_a_token_not_signed_by_the_provider_is_refused(client, provider, signer, hub):
    provider.sign = _other_signers()[signer]
    back = sign_in(client, provider)
    assert back.status_code == 400, back.text
    assert hub.store.db[SESSIONS].count_documents({}) == 0


def test_an_unsigned_token_is_refused(client, provider, hub, monkeypatch):
    real = provider.id_token

    def unsigned(asked):
        header, body, _ = real(asked).split(".")
        none = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
        return f"{none}.{body}."

    monkeypatch.setattr(provider, "id_token", unsigned)
    back = sign_in(client, provider)
    assert back.status_code == 400
    assert "&#x27;none&#x27;" in back.text
    assert hub.store.db[SESSIONS].count_documents({}) == 0


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://other.example.org"},
        {"aud": "another-client"},
        {"aud": [CLIENT, "another-client"]},  # more than one audience, and no azp
        {"exp": int(time.time()) - 600},
        {"iat": None},
        {"nonce": "not-the-one-asked-for"},
        {"nonce": None},
    ],
    ids=["issuer", "audience", "audiences-without-azp", "expired", "no-iat", "nonce", "no-nonce"],
)
def test_a_token_with_wrong_claims_is_refused(client, provider, claims, hub):
    provider.claims = claims
    back = sign_in(client, provider)
    assert back.status_code == 400, back.text
    assert hub.store.db[SESSIONS].count_documents({}) == 0


def test_a_token_for_several_audiences_with_azp_is_taken(client, provider):
    provider.claims = {"aud": [CLIENT, "another-client"], "azp": CLIENT}
    assert sign_in(client, provider).status_code == 303


def test_new_provider_keys_are_fetched_when_a_token_names_one(client, provider, monkeypatch):
    assert sign_in(client, provider).status_code == 303
    fetched = provider.jwks_fetches
    provider.keys["k2"] = _rsa()
    provider.sign = (provider.keys["k2"], "RS256", "k2")
    # not fetched again so soon: a stream of made-up key ids cannot hammer the provider
    assert sign_in(client, provider).status_code == 400
    assert provider.jwks_fetches == fetched
    monkeypatch.setattr("rapd3.hub.sign_in.KEYS_REFRESH_S", -1)  # as if a minute had passed
    assert sign_in(client, provider).status_code == 303
    assert provider.jwks_fetches == fetched + 1


def test_what_the_provider_says_is_shown_but_not_as_html(client):
    back = client.get(
        "/api/v1/sign-in/callback",
        params={"error": "access_denied", "error_description": "<script>x</script>"},
    )
    assert back.status_code == 400
    assert "<script>" not in back.text and "&lt;script&gt;" in back.text


def test_an_unreachable_provider_is_said_plainly(hub, tmp_path):
    def down(request):
        raise httpx.ConnectError("refused")

    app = make_app(
        hub,
        site=None,
        sign_in=SignIn(
            settings(), hub.store.db, http=httpx.Client(transport=httpx.MockTransport(down))
        ),
    )
    left = TestClient(app, base_url=PUBLIC).get("/api/v1/sign-in", follow_redirects=False)
    assert left.status_code == 503
    assert "cannot be reached" in left.text


@pytest.mark.parametrize(
    ("given", "goes"),
    [
        ("/datasets/abc?x=1", "/datasets/abc?x=1"),
        ("//evil.example/x", "/"),
        ("/\\evil.example", "/"),
        ("https://evil.example/", "/"),
        ("/a\r\nSet-Cookie: x", "/"),
        (None, "/"),
    ],
)
def test_signing_in_returns_only_to_this_site(given, goes):
    assert safe_next(given) == goes


def test_this_machines_key_reaches_the_api_and_nothing_else_does(client, hub):
    good = {"Authorization": "Bearer local-key-for-tests"}
    assert client.get("/api/v1/datasets", headers=good).status_code == 200
    assert client.get("/api/v1/me", headers=good).json()["person"]["sub"] == "local"
    for bad in (
        "Bearer local-key-for-test",
        "Bearer ",
        "Basic local-key-for-tests",
        "Bearer é".encode("latin-1"),
    ):
        assert client.get("/api/v1/datasets", headers={"Authorization": bad}).status_code == 401
    # a worker's token is good on a worker's addresses alone
    hub.add_worker("w1")
    token = hub.issue_token("w1")
    worker = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/datasets", headers=worker).status_code == 401
    held = client.get("/api/v1/jobs/nope/inputs/x", headers=worker)
    assert held.json()["detail"] != "sign in first"


def test_a_signed_in_browser_cannot_be_made_to_write_by_another_site(client, provider):
    sign_in(client, provider)
    new = {"storage": "local", "key": "/data/x_master.h5"}
    foreign = client.post("/api/v1/datasets", json=new, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    sideways = client.post("/api/v1/datasets", json=new, headers={"Sec-Fetch-Site": "same-site"})
    assert sideways.status_code == 403
    own = client.post("/api/v1/datasets", json=new, headers={"Origin": PUBLIC})
    assert own.status_code == 201, own.text
    # this machine's key is not sent by a browser by itself, so it needs no such check
    keyed = client.post(
        "/api/v1/datasets",
        json=new | {"key": "/data/y_master.h5"},
        headers={"Authorization": "Bearer local-key-for-tests", "Origin": "https://evil.example"},
    )
    assert keyed.status_code == 201


# Settings


def _settings_file(tmp_path, text):
    path = tmp_path / "sign-in.toml"
    path.write_text(text)
    return path


def test_settings_are_read_from_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("RAPD3_OIDC_CLIENT_SECRET", "from-env")
    read = load_settings(
        _settings_file(tmp_path, f'issuer = "{ISSUER}/"\nclient_id = "rapd3"\nallow = ["p1"]\n'),
        port=8730,
    )
    assert read.issuer == ISSUER
    assert read.public_url == "http://127.0.0.1:8730"
    assert read.client_secret == "from-env"
    assert read.cookie == "rapd3-session" and not read.secure
    assert "from-env" not in repr(read)
    secure = load_settings(
        _settings_file(
            tmp_path,
            f'issuer = "{ISSUER}"\nclient_id = "rapd3"\nallow = ["p1"]\n'
            'public_url = "https://rapd3.example.org:8443"\nsession_hours = 2\n',
        ),
        port=8730,
    )
    assert secure.cookie == "__Host-rapd3-session"
    assert secure.redirect_uri == "https://rapd3.example.org:8443/api/v1/sign-in/callback"
    assert secure.origin == "https://rapd3.example.org:8443"


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ('issuer = "http://id.example.org"\nclient_id = "r"\nallow = ["p"]', "https://"),
        (f'issuer = "{ISSUER}"\nclient_id = "r"\nallow = []', "nobody"),
        (f'issuer = "{ISSUER}"\nallow = ["p"]', "client_id"),
        (f'issuer = "{ISSUER}"\nclient_id = "r"\nallow = ["p"]\nsecret = "x"', "unknown"),
        (f'issuer = "{ISSUER}"\nclient_id = "r"\nallow = ["p"]\nscopes = ["email"]', "openid"),
        (f'issuer = "{ISSUER}"\nclient_id = "r"\nallow = ["p"]\nsession_hours = 0', "session"),
        (f'issuer = "{ISSUER}?x=1"\nclient_id = "r"\nallow = ["p"]', "query"),
    ],
)
def test_settings_that_cannot_be_used_are_refused(tmp_path, text, says):
    with pytest.raises(BadSignInSettings, match=says):
        load_settings(_settings_file(tmp_path, text), port=8730, secret="")


def test_the_client_secret_file_must_be_its_owners_alone(tmp_path, monkeypatch):
    monkeypatch.delenv("RAPD3_OIDC_CLIENT_SECRET", raising=False)
    path = tmp_path / "oidc-rapd3.secret"
    path.write_text("s3cret\n")
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        client_secret("rapd3", path)
    path.chmod(0o600)
    assert client_secret("rapd3", path) == "s3cret"
    assert client_secret("rapd3", tmp_path / "missing") is None


def test_this_machines_key_is_new_at_each_start_and_its_owners_alone(tmp_path):
    path = tmp_path / "hub.key"
    first = new_local_key(path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_local_key(path) == first
    assert new_local_key(path) != first
    path.chmod(0o644)
    assert read_local_key(path) is None


def _start_args(tmp_path, **given):
    args = {
        "sign_in": None,
        "listen": None,
        "workers_listen": None,
        "tls_cert": None,
        "tls_key": None,
        "port": 8730,
    }
    return argparse.Namespace(**(args | given))


def test_the_hub_leaves_this_machine_only_with_sign_in_and_https(tmp_path, monkeypatch):
    monkeypatch.setenv("RAPD3_OIDC_CLIENT_SECRET", "x")
    tls = {"tls_cert": tmp_path / "c.pem", "tls_key": tmp_path / "k.pem"}
    local = _settings_file(tmp_path, f'issuer = "{ISSUER}"\nclient_id = "r"\nallow = ["p"]\n')
    _, why = _sign_in_settings(_start_args(tmp_path, listen="0.0.0.0:8443", **tls))
    assert "needs --sign-in" in why
    _, why = _sign_in_settings(_start_args(tmp_path, listen="0.0.0.0:8443", sign_in=local))
    assert "HTTPS only" in why
    _, why = _sign_in_settings(_start_args(tmp_path, listen="0.0.0.0:8443", sign_in=local, **tls))
    assert "public_url" in why
    public = tmp_path / "public.toml"
    public.write_text(local.read_text() + 'public_url = "https://rapd3.example.org:8443"\n')
    got, why = _sign_in_settings(
        _start_args(tmp_path, listen="0.0.0.0:8443", sign_in=public, **tls)
    )
    assert why is None and got.secure
    got, why = _sign_in_settings(_start_args(tmp_path, sign_in=local))
    assert why is None and got.public_url == "http://127.0.0.1:8730"
    assert _sign_in_settings(_start_args(tmp_path)) == (None, None)
