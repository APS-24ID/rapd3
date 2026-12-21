"""Signing in to the hub through an OpenID Connect provider (ADR 0010), switched on
by `rapd3 start --sign-in FILE`.

The hub is the provider's client, with the authorization code flow and PKCE
(S256): confidential if it has a client secret, else public. It checks the ID
token's signature against the provider's published keys, and its issuer,
audience, times and nonce. It then keeps nothing of the provider's tokens: rapd3
takes only who the person is, so it makes a session of its own, kept in the
database by the hash of a random key that the browser holds in an HttpOnly
cookie. Every request looks the session up again and checks the person is still
let in, so taking someone off the list takes effect at once.

Until M2's user records exist, who may sign in is a list of the provider's
subjects (`sub`) in the settings file:

    issuer = "https://id.example.org"
    client_id = "rapd3"
    allow = ["subject-1", "subject-2"]
    public_url = "https://rapd3.example.org:8730"  # where people reach the hub
    # scopes = ["openid", "profile", "email"]
    # session_hours = 12

The client secret is never in that file: it is `$RAPD3_OIDC_CLIENT_SECRET`, or
`~/.config/rapd3/oidc-<client_id>.secret`, readable by its owner alone. Without
one the hub signs in as a public client, with PKCE.
"""

import base64
import hashlib
import hmac
import os
import re
import secrets
import stat
import time
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

import httpx
import jwt

from rapd3.hub.store import CREDENTIALS

API = "/api/v1"
CALLBACK = f"{API}/sign-in/callback"
SESSIONS = "sessions"
PENDING = "sign_in_pending"
PENDING_S = 600  # from leaving for the provider to coming back
LEEWAY_S = 60  # for clocks that disagree
KEYS_REFRESH_S = 60  # at most this often, when a token names a key not yet seen
# Asymmetric signatures only: never `none`, nor a shared secret (HS*), which would
# let anyone holding the client secret make tokens.
SAFE_ALGS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
FIELDS = frozenset({"issuer", "client_id", "allow", "public_url", "scopes", "session_hours"})


class BadSignInSettings(ValueError):
    """The settings file cannot be used; the message says why."""


class SignInRefused(Exception):
    """This sign-in failed; the message is fit to show the person."""


class NotAllowed(SignInRefused):
    """The provider knows the person, but this hub does not let them in."""

    def __init__(self, sub: str, name: str):
        super().__init__(f"{name} ({sub}) is not on this rapd3's list of people who may sign in")
        self.sub = sub


class ProviderUnreachable(Exception):
    """The provider could not be asked, or its answer made no sense."""


def _https_or_local(url: str, what: str) -> str:
    parts = urlsplit(url)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS):
        if parts.query or parts.fragment:
            raise BadSignInSettings(f"{what} {url!r} must not have a query or fragment")
        return url.rstrip("/")
    raise BadSignInSettings(f"{what} {url!r} must be https:// (http:// only on this machine)")


def client_secret(client_id: str, path: Path | None = None) -> str | None:
    """The client secret: from `$RAPD3_OIDC_CLIENT_SECRET`, else from a file readable
    by its owner alone, `~/.config/rapd3/oidc-<client_id>.secret` unless named."""
    if os.environ.get("RAPD3_OIDC_CLIENT_SECRET"):
        return os.environ["RAPD3_OIDC_CLIENT_SECRET"]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", client_id)
    path = path or (CREDENTIALS / f"oidc-{safe}.secret")
    if not path.exists():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise PermissionError(f"{path} must be readable by its owner alone (chmod 600)")
    return path.read_text().strip() or None


@dataclass(frozen=True)
class Settings:
    issuer: str
    client_id: str
    allow: frozenset[str]
    public_url: str
    scopes: tuple[str, ...] = ("openid", "profile", "email")
    session_hours: float = 12.0
    client_secret: str | None = field(default=None, repr=False)  # never in a log

    @property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def redirect_uri(self) -> str:
        return self.public_url + CALLBACK

    @property
    def origin(self) -> str:
        parts = urlsplit(self.public_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def cookie(self) -> str:
        # `__Host-`: the browser keeps it only if it is Secure, for this host alone
        return "__Host-rapd3-session" if self.secure else "rapd3-session"


def load_settings(path: Path, *, port: int, secret: str | None = None) -> Settings:
    """The settings in a TOML file; `public_url` defaults to this machine's address."""
    try:
        given = tomllib.loads(Path(path).read_text())
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise BadSignInSettings(f"{path}: {error}") from None
    unknown = set(given) - FIELDS
    if unknown:
        raise BadSignInSettings(f"{path}: unknown settings {', '.join(sorted(unknown))}")
    for name in ("issuer", "client_id"):
        if not isinstance(given.get(name), str) or not given[name].strip():
            raise BadSignInSettings(f"{path}: {name} is needed")
    allow = given.get("allow", [])
    if not isinstance(allow, list) or not all(isinstance(s, str) and s for s in allow):
        raise BadSignInSettings(f"{path}: allow must be a list of the provider's subjects")
    if not allow:
        raise BadSignInSettings(f"{path}: allow is empty, so nobody could sign in")
    scopes = given.get("scopes", list(Settings.scopes))
    if not isinstance(scopes, list) or "openid" not in scopes:
        raise BadSignInSettings(f"{path}: scopes must be a list that includes openid")
    hours = given.get("session_hours", Settings.session_hours)
    if not isinstance(hours, int | float) or not 0 < hours <= 24 * 30:
        raise BadSignInSettings(f"{path}: session_hours must be above 0 and at most 720")
    public_url = given.get("public_url", f"http://127.0.0.1:{port}")
    return Settings(
        issuer=_https_or_local(given["issuer"], "issuer"),
        client_id=given["client_id"],
        allow=frozenset(allow),
        public_url=_https_or_local(public_url, "public_url"),
        scopes=tuple(scopes),
        session_hours=float(hours),
        client_secret=secret if secret is not None else client_secret(given["client_id"]),
    )


class Provider:
    """What the provider publishes: its endpoints (discovery) and its signing keys.
    Asked the first time they are needed, so a hub starts while its provider is
    away; asked again after a failure."""

    def __init__(self, issuer: str, http: httpx.Client, *, clock=time.monotonic):
        self.issuer = issuer
        self.http = http
        self.clock = clock
        self._config: dict | None = None
        self._keys: jwt.PyJWKSet | None = None
        self._keys_at = float("-inf")

    def _get(self, url: str) -> dict:
        try:
            response = self.http.get(url)
            response.raise_for_status()
            found = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderUnreachable(f"{url}: {error}") from None
        if not isinstance(found, dict):
            raise ProviderUnreachable(f"{url}: not a JSON object")
        return found

    @property
    def config(self) -> dict:
        if self._config is None:
            found = self._get(self.issuer + "/.well-known/openid-configuration")
            if found.get("issuer", "").rstrip("/") != self.issuer:
                raise ProviderUnreachable(
                    f"the provider calls itself {found.get('issuer')!r}, not {self.issuer!r}"
                )
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                if not isinstance(found.get(name), str):
                    raise ProviderUnreachable(f"the provider gives no {name}")
                if self.issuer.startswith("https://") and not found[name].startswith("https://"):
                    raise ProviderUnreachable(f"the provider's {name} is not https://")
            methods = found.get("code_challenge_methods_supported")
            if methods is not None and "S256" not in methods:
                raise ProviderUnreachable("the provider does not take PKCE with S256")
            if not self.algorithms_of(found):
                raise ProviderUnreachable("the provider signs ID tokens with no safe algorithm")
            self._config = found
        return self._config

    @staticmethod
    def algorithms_of(config: dict) -> frozenset[str]:
        return frozenset(config.get("id_token_signing_alg_values_supported", ["RS256"])) & (
            SAFE_ALGS
        )

    @property
    def algorithms(self) -> frozenset[str]:
        return self.algorithms_of(self.config)

    def _load_keys(self) -> None:
        found = self._get(self.config["jwks_uri"])
        keys = [k for k in found.get("keys", []) if k.get("use", "sig") == "sig"]
        try:
            self._keys = jwt.PyJWKSet.from_dict({"keys": keys})
        except jwt.PyJWKSetError as error:
            raise ProviderUnreachable(f"the provider's keys: {error}") from None
        self._keys_at = self.clock()

    def key(self, kid: str | None):
        """The signing key a token names; the keys are fetched again, not too often,
        when it names one not yet seen, as after the provider changes keys."""
        for attempt in range(2):
            if self._keys is None or (attempt and self.clock() - self._keys_at > KEYS_REFRESH_S):
                self._load_keys()
            keys = self._keys.keys if self._keys else []
            if kid is None and len(keys) == 1:
                return keys[0]
            for key in keys:
                if key.key_id == kid:
                    return key
        raise SignInRefused("the ID token is signed with a key the provider does not publish")


def _now() -> datetime:
    # the store's client is not tz-aware: times are kept as naive UTC
    return datetime.now(UTC).replace(tzinfo=None)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def safe_next(given: str | None) -> str:
    """Where to go after signing in: a path on this site, never another site."""
    if not given or not given.startswith("/") or given.startswith(("//", "/\\")):
        return "/"
    if any(c in given for c in "\r\n\t"):
        return "/"
    return given


class SignIn:
    """Signing in, and the sessions that follow, on the hub's database."""

    def __init__(self, settings: Settings, db, *, http: httpx.Client | None = None):
        self.settings = settings
        self.sessions = db[SESSIONS]
        self.pending = db[PENDING]
        self.http = http or httpx.Client(timeout=10.0, follow_redirects=False)
        self.provider = Provider(settings.issuer, self.http)

    def prepare(self) -> None:
        """Both collections forget their documents by themselves, through TTL indexes."""
        self.sessions.create_index("expires", expireAfterSeconds=0)
        self.pending.create_index("created", expireAfterSeconds=PENDING_S)

    # Leaving for the provider

    def begin(self, next_path: str | None) -> str:
        """Where to send the browser to sign in. What the way back must match (state,
        nonce, the PKCE verifier) stays here, used once."""
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        endpoint = self.provider.config["authorization_endpoint"]
        self.pending.insert_one(
            {
                "_id": _hash(state),
                "nonce": nonce,
                "verifier": verifier,
                "next": safe_next(next_path),
                "created": _now(),
            }
        )
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.settings.client_id,
                "redirect_uri": self.settings.redirect_uri,
                "scope": " ".join(self.settings.scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"

    # Coming back

    def finish(self, code: str, state: str) -> tuple[str, dict, str]:
        """The session key, the person, and where to go next."""
        pending = self.pending.find_one_and_delete({"_id": _hash(state)})
        if pending is None or _now() - pending["created"] > timedelta(seconds=PENDING_S):
            raise SignInRefused("this sign-in has expired or was already used: start again")
        id_token = self._exchange(code, pending["verifier"])
        claims = self.check(id_token, pending["nonce"])
        person = {
            "sub": claims["sub"],
            "name": claims.get("name") or claims.get("preferred_username") or claims["sub"],
            "email": claims.get("email"),
        }
        if claims["sub"] not in self.settings.allow:
            raise NotAllowed(claims["sub"], person["name"])
        key = secrets.token_urlsafe(32)
        now = _now()
        self.sessions.insert_one(
            {
                "_id": _hash(key),
                **person,
                "created": now,
                "expires": now + timedelta(hours=self.settings.session_hours),
            }
        )
        return key, person, pending["next"]

    def _exchange(self, code: str, verifier: str) -> str:
        config = self.provider.config
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.settings.redirect_uri,
            "code_verifier": verifier,
        }
        auth = None
        secret = self.settings.client_secret
        methods = config.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
        if secret is None:
            form["client_id"] = self.settings.client_id
        elif "client_secret_basic" in methods:
            # RFC 6749 2.3.1: each part form-encoded before Basic
            auth = (quote(self.settings.client_id, safe=""), quote(secret, safe=""))
        else:
            form |= {"client_id": self.settings.client_id, "client_secret": secret}
        try:
            response = self.http.post(
                config["token_endpoint"],
                data=form,
                auth=auth,
                headers={"Accept": "application/json"},
            )
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderUnreachable(f"the token endpoint: {error}") from None
        if response.is_error or not isinstance(body, dict):
            said = (
                body.get("error_description") or body.get("error") if isinstance(body, dict) else ""
            )
            raise SignInRefused(
                f"the provider would not finish the sign-in: {said or response.status_code}"
            )
        if not isinstance(body.get("id_token"), str):
            raise SignInRefused("the provider gave no ID token")
        return body["id_token"]  # the access and refresh tokens are not kept

    def check(self, id_token: str, nonce: str) -> dict:
        """The ID token's claims, once its signature and claims are right (OIDC Core
        3.1.3.7)."""
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as error:
            raise SignInRefused(f"the ID token cannot be read: {error}") from None
        alg = header.get("alg")
        if alg not in self.provider.algorithms:
            raise SignInRefused(f"the ID token is signed with {alg!r}, which is not accepted")
        key = self.provider.key(header.get("kid"))
        try:
            claims = jwt.decode(
                id_token,
                key=key,
                algorithms=[alg],
                audience=self.settings.client_id,
                issuer=self.settings.issuer,
                leeway=LEEWAY_S,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            )
        except jwt.PyJWTError as error:
            raise SignInRefused(f"the ID token is not good: {error}") from None
        audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if len(audiences) > 1 and claims.get("azp") != self.settings.client_id:
            raise SignInRefused("the ID token was given to another client")
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise SignInRefused("the ID token is not the one this sign-in asked for")
        return claims

    # Sessions

    def person(self, key: str | None) -> dict | None:
        """Who holds this session key, if it is current and they are still let in."""
        if not key:
            return None
        found = self.sessions.find_one({"_id": _hash(key), "expires": {"$gt": _now()}})
        if found is None or found["sub"] not in self.settings.allow:
            return None
        return {"sub": found["sub"], "name": found["name"], "email": found.get("email")}

    def end(self, key: str | None) -> None:
        if key:
            self.sessions.delete_one({"_id": _hash(key)})


def new_local_key(path: Path) -> str:
    """A fresh key for this machine's own command line, in a file only the hub's
    user can read; written again at every start, so an old copy stops working."""
    key = secrets.token_urlsafe(32)
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    return key


def read_local_key(path: Path) -> str | None:
    if not path.exists():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return None
    try:
        return path.read_text().strip() or None
    except PermissionError:
        return None
