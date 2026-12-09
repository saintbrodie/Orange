from base64 import urlsafe_b64encode
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import json
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
import httpx
import jwt

from app.api import team as team_api
from app.core import access, oidc, team
from app.main import app


ORIGIN = "https://orange.example"
ISSUER = "https://identity.example/tenant"
PASSWORD = "orange-test-password"


class OidcTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        cls.jwks = {"keys": [{**public, "kid": "example", "use": "sig", "alg": "RS256"}]}

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.patch = stack.enter_context
        directory = Path(self.patch(tempfile.TemporaryDirectory()))
        self.patch(patch.object(access, "JOB_ACCESS_PATH", directory / "access.db"))
        self.patch(patch.dict("os.environ", {
            "ORANGE_ACCESS_MODE": "team", "ORANGE_RUNNING_ACCESS_MODE": "team", "ORANGE_TEAM_ORIGIN": ORIGIN,
            "ORANGE_OIDC_ISSUER": ISSUER, "ORANGE_OIDC_CLIENT_ID": "orange", "ORANGE_OIDC_CLIENT_SECRET": "fixture-secret",
            "ORANGE_OIDC_TOKEN_AUTH_METHOD": "",
        }))
        team.init_team()
        team.bootstrap_owner("owner", PASSWORD)
        team_api._AUTH_LIMIT.reset()
        self.provider_subject = "provider-subject"
        self.provider_params = {}
        self.exchanges = 0
        self.patch(patch.object(oidc, "_client", side_effect=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(self.provider),
        )))

    def client(self):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.10.2", 45000)), base_url=ORIGIN)

    def claims(self, nonce, **overrides):
        return {"iss": ISSUER, "aud": "orange", "sub": self.provider_subject, "nonce": nonce,
                "iat": int(time.time()), "exp": int(time.time()) + 300, "preferred_username": "owner", **overrides}

    def provider(self, request):
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize", "token_endpoint": ISSUER + "/token",
                "jwks_uri": ISSUER + "/jwks", "id_token_signing_alg_values_supported": ["RS256"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["client_secret_post"],
            })
        if request.url.path.endswith("/token"):
            self.exchanges += 1
            form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
            self.assertEqual(form["redirect_uri"], ORIGIN + oidc.CALLBACK_PATH)
            self.assertEqual(form["client_id"], "orange")
            self.assertEqual(form["client_secret"], "fixture-secret")
            self.assertEqual(form["code"], "code")
            challenge = urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            self.assertEqual(challenge, self.provider_params["code_challenge"])
            token = jwt.encode(self.claims(self.provider_params["nonce"]), self.key, algorithm="RS256", headers={"kid": "example"})
            return httpx.Response(200, json={"id_token": token})
        self.assertTrue(request.url.path.endswith("/jwks"))
        return httpx.Response(200, json=self.jwks)

    def authorize(self, url):
        self.provider_params = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        self.assertEqual(self.provider_params["response_type"], "code")
        self.assertEqual(self.provider_params["scope"], "openid")
        self.assertEqual(self.provider_params["code_challenge_method"], "S256")
        return {"state": self.provider_params["state"], "code": "code", "iss": ISSUER}

    async def issue_invite(self, actor, role="member"):
        response = await actor.post("/api/team/invitations", json={
            "role": role, "expires": int(time.time()) + 3600, "oidc_only": True,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["token"]

    async def start_invite(self, recipient, token, handle=None):
        response = await recipient.post("/api/team/oidc/invite", json={"token": token, "handle": handle})
        self.assertEqual(response.status_code, 200, response.text)
        url = response.json()["authorization_url"]
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params["prompt"], ["select_account"])
        self.assertNotIn(token, url)
        if handle:
            self.assertNotIn(handle, url)
        return url

    async def test_invitation_creates_passwordless_account_and_can_only_be_redeemed_once(self):
        async with self.client() as owner, self.client() as recipient, self.client() as second:
            await owner.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
            token = await self.issue_invite(owner, "operator")
            payload = {"token": token, "handle": "invitee", "password": PASSWORD}
            self.assertEqual((await recipient.post("/api/team/accept-invitation", json=payload)).status_code, 403)
            self.assertEqual((await recipient.post("/api/team/oidc/invite", json=payload,
                                                 headers={"Origin": "https://other.example"})).status_code, 403)
            url = await self.start_invite(recipient, token, "invitee")
            second_url = await self.start_invite(second, token, "second-user")
            params = self.authorize(url)
            self.assertEqual((await owner.get(oidc.CALLBACK_PATH, params=params)).headers["location"], "/team?oidc=failed")
            self.assertEqual(self.exchanges, 0)
            completed = await recipient.get(oidc.CALLBACK_PATH, params=params)
            self.assertEqual(completed.headers["location"], "/team?oidc=signed-in")
            user = (await recipient.get("/api/team/session")).json()["user"]
            self.assertEqual((user["handle"], user["role"]), ("invitee", "operator"))
            self.assertEqual((await recipient.get("/api/team/oidc/status")).json(),
                             {"enabled": True, "linked": True, "password_available": False})
            self.assertEqual((await recipient.post("/api/team/oidc/unlink", json={"password": PASSWORD})).status_code, 403)
            accounts = (await owner.get("/api/team/accounts", params={"status": "active"})).json()["accounts"]
            self.assertIn(user["id"], {account["id"] for account in accounts})

            self.provider_subject = "second-subject"
            rejected = await second.get(oidc.CALLBACK_PATH, params=self.authorize(second_url))
            self.assertEqual(rejected.headers["location"], "/team?oidc=invite-failed")
            self.assertIsNone((await second.get("/api/team/session")).json()["user"])
            self.assertEqual((await second.post("/api/team/oidc/invite", json=payload)).status_code, 400)

            await recipient.post("/api/team/logout")
            self.assertEqual((await recipient.post("/api/team/login", json={"handle": "invitee", "password": PASSWORD})).status_code, 401)
            self.provider_subject = "provider-subject"
            start = await recipient.get("/api/team/oidc/start")
            signed = await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start.headers["location"]))
            self.assertEqual(signed.headers["location"], "/team?oidc=signed-in")
            self.assertEqual((await recipient.get("/api/team/session")).json()["user"], user)

    async def test_invite_rejects_existing_identity_and_checks_expiry_after_authorization(self):
        async with self.client() as owner, self.client() as recipient:
            await owner.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
            link = await owner.post("/api/team/oidc/link", json={"password": PASSWORD})
            await owner.get(oidc.CALLBACK_PATH, params=self.authorize(link.json()["authorization_url"]))
            token = await self.issue_invite(owner)
            start = await self.start_invite(recipient, token, "invitee")
            denied = await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start))
            self.assertEqual(denied.headers["location"], "/team?oidc=invite-linked")
            self.assertIsNone((await recipient.get("/api/team/session")).json()["user"])

            # Rejecting an already-linked identity leaves the invitation available.
            start = await self.start_invite(recipient, token, "invitee")
            with access.job_db() as connection:
                connection.execute("UPDATE team_shared_invites SET expires=0 WHERE digest=?", (team._digest(token),))
            self.provider_subject = "different-subject"
            denied = await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start))
            self.assertEqual(denied.headers["location"], "/team?oidc=invite-failed")
            with access.job_db() as connection:
                self.assertEqual(connection.execute("SELECT handle, role FROM team_users").fetchall()[0][:], ("owner", "owner"))
                self.assertEqual(connection.execute("SELECT count(*) FROM team_users").fetchone()[0], 1)

    async def test_organization_account_reset_preserves_role_and_requires_oidc(self):
        async with self.client() as owner, self.client() as recipient:
            await owner.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
            token = await self.issue_invite(owner)
            start = await self.start_invite(recipient, token, "invitee")
            await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start))
            user = (await recipient.get("/api/team/session")).json()["user"]
            endpoint = f"/api/team/users/{user['id']}"
            promoted = await owner.patch(endpoint, json={"role": "operator"})
            self.assertEqual(promoted.status_code, 200, promoted.text)
            self.assertIsNone((await recipient.get("/api/team/session")).json()["user"])
            token = promoted.json()["invitation"]["token"]
            denied = await recipient.post("/api/team/accept-invitation", json={"token": token, "password": PASSWORD})
            self.assertEqual(denied.status_code, 403)
            start = await self.start_invite(recipient, token)
            done = await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start))
            self.assertEqual(done.headers["location"], "/team?oidc=signed-in")
            self.assertEqual((await recipient.get("/api/team/session")).json()["user"], {**user, "role": "operator"})
            denied = await recipient.post("/api/team/invitations", json={
                "role": "owner", "expires": int(time.time()) + 3600, "oidc_only": True,
            })
            self.assertEqual(denied.status_code, 403)

            await owner.patch(endpoint, json={"enabled": False})
            self.assertIsNone((await recipient.get("/api/team/session")).json()["user"])
            start = await recipient.get("/api/team/oidc/start")
            denied = await recipient.get(oidc.CALLBACK_PATH, params=self.authorize(start.headers["location"]))
            self.assertNotEqual(denied.headers["location"], "/team?oidc=signed-in")

    async def test_link_login_replay_and_unlink(self):
        async with self.client() as existing, self.client() as browser, self.client() as other:
            self.assertEqual((await other.get("/api/team/oidc/status")).json(), {"enabled": True, "linked": False})
            self.assertEqual((await other.post("/api/team/oidc/link", json={"password": PASSWORD})).status_code, 401)
            await existing.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
            denied = await existing.post("/api/team/oidc/link", json={"password": "wrong-password"})
            self.assertEqual(denied.status_code, 403)
            link = await existing.post("/api/team/oidc/link", json={"password": PASSWORD})
            self.assertEqual(link.status_code, 200, link.text)
            self.assertIn("SameSite=lax", link.headers["set-cookie"])
            params = self.authorize(link.json()["authorization_url"])
            wrong_browser = await other.get(oidc.CALLBACK_PATH, params=params)
            self.assertEqual(wrong_browser.headers["location"], "/team?oidc=failed")
            self.assertEqual(self.exchanges, 0)

            # The first callback arrives cross-site, with the Lax proof cookie only.
            proof = existing.cookies[oidc.BROWSER_COOKIE]
            linked = await existing.get(oidc.CALLBACK_PATH, params=params, headers={"Cookie": f"{oidc.BROWSER_COOKIE}={proof}"})
            self.assertEqual(linked.headers["location"], "/team?oidc=linked")
            self.assertTrue((await existing.get("/api/team/oidc/status")).json()["linked"])
            replay = await other.get(oidc.CALLBACK_PATH, params=params, headers={"Cookie": f"{oidc.BROWSER_COOKIE}={proof}"})
            self.assertEqual(replay.headers["location"], "/team?oidc=failed")
            self.assertEqual(self.exchanges, 1)

            start = await browser.get("/api/team/oidc/start")
            signed = await browser.get(oidc.CALLBACK_PATH, params=self.authorize(start.headers["location"]))
            self.assertEqual(signed.headers["location"], "/team?oidc=signed-in")
            self.assertIn("__Host-orange_team=", signed.headers["set-cookie"])
            self.assertEqual((await browser.get("/api/team/session")).json()["user"]["role"], "owner")

            removed = await existing.post("/api/team/oidc/unlink", json={"password": PASSWORD})
            self.assertEqual(removed.json(), {"linked": False})
            self.assertIsNone((await browser.get("/api/team/session")).json()["user"])
            start = await browser.get("/api/team/oidc/start")
            denied = await browser.get(oidc.CALLBACK_PATH, params=self.authorize(start.headers["location"]))
            self.assertEqual(denied.headers["location"], "/team?oidc=link-required")

    async def test_link_requires_the_original_orange_session(self):
        async with self.client() as browser:
            await browser.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
            cross_site = await browser.post("/api/team/oidc/link", json={"password": PASSWORD},
                                            headers={"Origin": "https://other.example"})
            self.assertEqual(cross_site.status_code, 403)
            link = await browser.post("/api/team/oidc/link", json={"password": PASSWORD})
            self.assertEqual(link.status_code, 200, link.text)
            params = self.authorize(link.json()["authorization_url"])
            await browser.post("/api/team/logout")
            callback = await browser.get(oidc.CALLBACK_PATH, params=params)
            self.assertEqual(callback.headers["location"], "/team?oidc=link-failed")
            with access.job_db() as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM team_oidc_identities").fetchone()[0], 0)

    def test_token_requires_trusted_signature_and_claims(self):
        config = oidc.Config(ISSUER, "orange", "fixture-secret", ORIGIN)
        for claims in (
            self.claims("wrong"), self.claims("nonce", aud="another-app"), self.claims("nonce", azp="another-app"),
            self.claims("nonce", iss="https://another.example"), self.claims("nonce", exp=int(time.time()) - 300),
        ):
            token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "example"})
            with self.assertRaises(HTTPException):
                oidc._subject(token, self.jwks, config, "nonce")
        unsigned = jwt.encode(self.claims("nonce"), None, algorithm="none")
        with self.assertRaises(HTTPException):
            oidc._subject(unsigned, self.jwks, config, "nonce")

    async def test_password_sign_in_works_without_oidc(self):
        with patch.dict("os.environ", {"ORANGE_OIDC_ISSUER": ""}):
            async with self.client() as browser:
                self.assertEqual((await browser.get("/api/team/oidc/status")).json(), {"enabled": False, "linked": False})
                self.assertEqual((await browser.get("/api/team/oidc/start")).status_code, 404)
                response = await browser.post("/api/team/login", json={"handle": "owner", "password": PASSWORD})
                self.assertEqual(response.status_code, 200)
