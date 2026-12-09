"""OpenID Connect for accounts provisioned in Orange Team."""

from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from hashlib import sha256
import hmac
import os
import re
import secrets
import time
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException
import httpx
import jwt

from app.core import access, team

BROWSER_COOKIE = "__Host-orange_oidc"
FLOW_SECONDS = 600
CALLBACK_PATH = "/api/team/oidc/callback"
_FLOW_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_TOKEN_AUTH_METHODS = ("client_secret_basic", "client_secret_post")


@dataclass(frozen=True)
class Config:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    origin: str
    token_auth_method: str = ""

    @property
    def redirect_uri(self):
        return self.origin + CALLBACK_PATH


def _https_url(value, *, allow_query=False):
    if not isinstance(value, str) or not value or "\\" in value or any(ord(char) <= 32 or char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None
                and not parsed.fragment and (allow_query or not parsed.query) and parsed.port != 0)
    except ValueError:
        return False


def config_for(request):
    issuer = os.environ.get("ORANGE_OIDC_ISSUER", "").strip()
    client_id = os.environ.get("ORANGE_OIDC_CLIENT_ID", "").strip()
    secret = os.environ.get("ORANGE_OIDC_CLIENT_SECRET", "").strip()
    origin = os.environ.get("ORANGE_TEAM_ORIGIN", "").strip().rstrip("/")
    method = os.environ.get("ORANGE_OIDC_TOKEN_AUTH_METHOD", "").strip()
    if (access.is_team() and client_id and secret and _https_url(issuer) and _https_url(origin)
            and origin == f"{request.url.scheme}://{request.url.netloc}"
            and (not method or method in _TOKEN_AUTH_METHODS)):
        return Config(issuer, client_id, secret, origin, method)
    return None


def enterprise_status(request=None):
    """Return non-secret Team HTTPS proxy and OIDC configuration state."""
    origin = os.environ.get("ORANGE_TEAM_ORIGIN", "").strip().rstrip("/")
    proxy_ips = os.environ.get("ORANGE_TEAM_PROXY_IPS", "").strip()
    issuer = os.environ.get("ORANGE_OIDC_ISSUER", "").strip()
    client_id = os.environ.get("ORANGE_OIDC_CLIENT_ID", "").strip()
    secret_set = bool(os.environ.get("ORANGE_OIDC_CLIENT_SECRET", "").strip())
    method = os.environ.get("ORANGE_OIDC_TOKEN_AUTH_METHOD", "").strip()

    valid_origin = _https_url(origin)
    valid_issuer = _https_url(issuer)
    valid_method = not method or method in _TOKEN_AUTH_METHODS
    proxy_wildcard = "*" in proxy_ips

    issues = []
    if origin and not valid_origin:
        issues.append("ORANGE_TEAM_ORIGIN must be an https:// URL without a query or fragment.")
    if proxy_wildcard:
        issues.append("ORANGE_TEAM_PROXY_IPS cannot contain wildcard '*'; set explicit proxy IP addresses.")
    if issuer and not valid_issuer:
        issues.append("ORANGE_OIDC_ISSUER must be an https:// URL.")
    if not valid_method:
        issues.append("ORANGE_OIDC_TOKEN_AUTH_METHOD must be client_secret_basic or client_secret_post.")
    if (issuer or client_id or secret_set) and not (origin and issuer and client_id and secret_set):
        issues.append("Set ORANGE_TEAM_ORIGIN, ORANGE_OIDC_ISSUER, ORANGE_OIDC_CLIENT_ID, and ORANGE_OIDC_CLIENT_SECRET together.")

    configured = bool(client_id and secret_set and valid_issuer and valid_origin and valid_method)
    active = bool(request is not None and config_for(request))
    return {
        "https_origin": origin if valid_origin else "",
        "proxy_ips_configured": bool(proxy_ips and not proxy_wildcard),
        "oidc_configured": configured,
        "oidc_active": active,
        "oidc_issuer": issuer if valid_issuer else "",
        "oidc_client_id": client_id,
        "oidc_client_secret_set": secret_set,
        "oidc_token_auth_method": method if method and valid_method else "auto",
        "oidc_redirect_uri": (origin + CALLBACK_PATH) if valid_origin else "",
        "issues": issues,
    }


def _digest(value):
    return sha256(value.encode()).hexdigest()


async def _json(client, method, url, **options):
    try:
        response = await client.request(method, url, headers={"Accept": "application/json"}, **options)
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except (httpx.HTTPError, ValueError):
        pass
    raise HTTPException(502, "The organization sign-in provider did not return a usable response.")


def _client():
    return httpx.AsyncClient(timeout=8, follow_redirects=False)


async def _discover(client, config):
    metadata = await _json(client, "GET", config.issuer.rstrip("/") + "/.well-known/openid-configuration")
    endpoints = ("authorization_endpoint", "token_endpoint", "jwks_uri")
    algorithms = metadata.get("id_token_signing_alg_values_supported", [])
    pkce = metadata.get("code_challenge_methods_supported", ["S256"])
    auth = metadata.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
    methods = [method for method in _TOKEN_AUTH_METHODS if isinstance(auth, list) and method in auth]
    if (metadata.get("issuer") != config.issuer or not all(_https_url(metadata.get(key), allow_query=True) for key in endpoints)
            or not isinstance(algorithms, list) or "RS256" not in algorithms
            or not isinstance(pkce, list) or "S256" not in pkce or not methods
            or (config.token_auth_method and config.token_auth_method not in methods)):
        raise HTTPException(502, "The provider's OIDC configuration is incompatible with Orange.")
    return metadata, config.token_auth_method or methods[0]


async def start(config, *, user_id=None, session_token=None, invitation=None):
    async with _client() as client:
        metadata, _ = await _discover(client, config)
    state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    now = int(time.time())
    invite_prefix, invite_digest, invite_handle = invitation or (None, None, None)
    with access.job_db() as connection:
        connection.execute("DELETE FROM team_oidc_flows WHERE expires<=?", (now,))
        connection.execute("""INSERT INTO team_oidc_flows
            (state_digest,browser_digest,nonce,verifier,issuer,client_id,expires,session_digest,user_id,
             invite_prefix,invite_digest,invite_handle) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (_digest(state), _digest(browser), nonce, verifier, config.issuer, config.client_id, now + FLOW_SECONDS,
             _digest(session_token) if session_token else None, user_id, invite_prefix, invite_digest, invite_handle))
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode("ascii")
    endpoint = urlsplit(metadata["authorization_endpoint"])
    query = dict(parse_qsl(endpoint.query, keep_blank_values=True))
    query.update(response_type="code", scope="openid", client_id=config.client_id, redirect_uri=config.redirect_uri,
                 state=state, nonce=nonce, code_challenge=challenge, code_challenge_method="S256", response_mode="query")
    if user_id or invitation:
        query["prompt"] = "select_account"
    return urlunsplit(endpoint._replace(query=urlencode(query))), browser


def take_flow(config, state, browser):
    if not state or not browser or not _FLOW_TOKEN.fullmatch(state) or not _FLOW_TOKEN.fullmatch(browser):
        return None
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        flow = connection.execute("""SELECT * FROM team_oidc_flows WHERE state_digest=? AND browser_digest=?
            AND issuer=? AND client_id=? AND expires>?""", (_digest(state), _digest(browser), config.issuer,
                                                            config.client_id, int(time.time()))).fetchone()
        if flow:
            connection.execute("DELETE FROM team_oidc_flows WHERE state_digest=?", (flow["state_digest"],))
        return flow


def _subject(token, jwks, config, nonce):
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or header.get("crit"):
            raise ValueError
        kid = header.get("kid")
        if kid is not None and not isinstance(kid, str):
            raise ValueError
        keys = [key for key in jwks.get("keys", []) if isinstance(key, dict) and key.get("kty") == "RSA"
                and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"
                and ("key_ops" not in key or isinstance(key["key_ops"], list) and "verify" in key["key_ops"])
                and (kid is None or key.get("kid") == kid)]
        if len(keys) != 1:
            raise ValueError
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        if key.key_size < 2048:
            raise ValueError
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=config.client_id, issuer=config.issuer,
                            options={"require": ["exp", "iat", "sub", "iss", "aud", "nonce"]}, leeway=30)
        # Orange trusts tokens issued for this client alone.
        if claims["aud"] not in (config.client_id, [config.client_id]) or claims.get("azp", config.client_id) != config.client_id:
            raise ValueError
        if type(claims["exp"]) not in (int, float) or type(claims["iat"]) not in (int, float):
            raise ValueError
        subject = claims["sub"]
        if (not isinstance(subject, str) or not 1 <= len(subject) <= 255 or not subject.isascii()
                or not isinstance(claims["nonce"], str)
                or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode())):
            raise ValueError
        return subject
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, OverflowError):
        raise HTTPException(401, "The organization identity could not be verified.") from None


async def exchange(config, flow, code):
    async with _client() as client:
        metadata, method = await _discover(client, config)
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": config.redirect_uri,
                "code_verifier": flow["verifier"]}
        auth = None
        if method == "client_secret_basic":
            auth = httpx.BasicAuth(quote_plus(config.client_id), quote_plus(config.client_secret))
        else:
            data.update(client_id=config.client_id, client_secret=config.client_secret)
        tokens = await _json(client, "POST", metadata["token_endpoint"], data=data, auth=auth)
        token = tokens.get("id_token")
        if not isinstance(token, str) or not 1 <= len(token) <= 32768:
            raise HTTPException(401, "The organization provider did not issue an ID token.")
        jwks = await _json(client, "GET", metadata["jwks_uri"])
    return _subject(token, jwks, config, flow["nonce"])


def linked(issuer, user_id):
    with access.job_db() as connection:
        return connection.execute("SELECT 1 FROM team_oidc_identities WHERE issuer=? AND user_id=?", (issuer, user_id)).fetchone() is not None


def _require_session(connection, digest, user_id):
    now = int(time.time())
    session = connection.execute("""SELECT 1 FROM team_sessions WHERE digest=? AND user_id=?
        AND expires>? AND last_seen>?""", (digest, user_id, now, now - team.SESSION_IDLE)).fetchone()
    if not session:
        raise HTTPException(401, "Sign in to Orange again to manage your organization identity.")
    team.require_active(connection, user_id)


class IdentityInUse(HTTPException):
    def __init__(self):
        super().__init__(409, "This organization account already has an Orange login.")


def complete(issuer, subject, flow):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        identity = connection.execute("SELECT user_id FROM team_oidc_identities WHERE issuer=? AND subject=?", (issuer, subject)).fetchone()
        if flow["invite_digest"]:
            if identity:
                raise IdentityInUse()
            invitation = team.Invitation(flow["invite_prefix"], flow["invite_digest"], flow["invite_handle"])
            user_id = team.redeem_invitation(connection, invitation)
            _link_identity(connection, issuer, subject, user_id)
            return team._new_session(connection, user_id)
        if not flow["user_id"]:
            if not identity:
                raise HTTPException(403, "Link this identity from your Orange account before using organization sign-in.")
            user = team.require_active(connection, identity["user_id"])
            return team._new_session(connection, user["id"])

        user_id = flow["user_id"]
        # The browser proof survives the IdP redirect. The Strict Team cookie may not.
        _require_session(connection, flow["session_digest"], user_id)
        existing = connection.execute("SELECT subject FROM team_oidc_identities WHERE issuer=? AND user_id=?", (issuer, user_id)).fetchone()
        if (identity and identity["user_id"] != user_id) or (existing and existing["subject"] != subject):
            raise HTTPException(409, "This organization identity could not be linked to your account.")
        if not existing:
            _link_identity(connection, issuer, subject, user_id)
        return None


def _link_identity(connection, issuer, subject, user_id):
    connection.execute("INSERT INTO team_oidc_identities (issuer, subject, user_id) VALUES (?,?,?)", (issuer, subject, user_id))


def unlink(issuer, user_id, session_token):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_session(connection, _digest(session_token), user_id)
        connection.execute("DELETE FROM team_oidc_identities WHERE issuer=? AND user_id=?", (issuer, user_id))
        connection.execute("DELETE FROM team_oidc_flows WHERE issuer=? AND user_id=?", (issuer, user_id))
        connection.execute("DELETE FROM team_sessions WHERE user_id=?", (user_id,))
        return team._new_session(connection, user_id)
