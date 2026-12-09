import asyncio
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import secrets
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from PIL import Image, PngImagePlugin
from sse_starlette.sse import AppStatus

from app.api import generation_v2, media_providers, outputs, status, workflows
from app.api import team as team_api
from app.core import access, budgets, comfy_archive, database, history_privacy, media_jobs, team
from app.core.media_aggregators import raster_result
from app.core.media_providers import Media, ProviderResult
from app.main import app

PASSWORD = "a-long-test-password"
CLOUD_TOOL = {"id": "cloud", "name": "Cloud", "provider": "openai", "model": "image", "api": {
    "ratios": ["1:1"], "resolutions": ["1k"], "defaultResolution": "1k",
}}
COMFY_TOOL = {"id": "comfy", "name": "Comfy", "workflowFile": "test.json", "nodeMapping": {}}


class TeamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.patch = stack.enter_context
        directory = Path(self.patch(tempfile.TemporaryDirectory()))
        self.patch(patch.dict("os.environ", {"ORANGE_ACCESS_MODE": "team", "ORANGE_TEAM_ORIGIN": "https://team.example",
                                              "ORANGE_RUNNING_LAN_HTTP": "0"}))
        self.patch(patch.object(access, "JOB_ACCESS_PATH", directory / "access.db"))
        self.patch(patch.object(database, "DB_PATH", str(directory / "usage.db")))
        self.patch(patch.object(media_jobs, "OUTPUT_DIR", directory))
        self.patch(patch("app.main.setup_required", return_value=False))
        self.patch(patch.object(AppStatus, "should_exit_event", None))
        self.patch(patch.object(team_api, "load_config", return_value={"tools": [CLOUD_TOOL, COMFY_TOOL]}))
        tools = {tool["id"]: tool for tool in (CLOUD_TOOL, COMFY_TOOL)}
        for router in (team_api, generation_v2):
            self.patch(patch.object(router, "get_tool_settings", side_effect=tools.get))
        self.patch(patch.object(workflows, "load_config", return_value={"tools": [COMFY_TOOL]}))
        team_api._AUTH_LIMIT.reset()
        team.init_team()
        budgets.init_budgets()
        database.init_db()
        team.bootstrap_owner("owner", PASSWORD)
        self.invite_expiry = int(time.time()) + 3600
        with access.job_db() as connection:
            self.owner_id = team.list_users(connection)[0]["id"]

    def client(self, address="https://team.example", peer="192.168.40.12"):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(peer, 45000)), base_url=address)

    async def login(self, client, handle="owner"):
        response = await client.post("/api/team/login", json={"handle": handle, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])
        self.assertIn("__Host-orange_team", response.headers["set-cookie"])
        return response

    async def add_user(self, owner, client, handle, role="member"):
        invitation = await owner.post("/api/team/invitations", json={"role": role, "expires": self.invite_expiry})
        self.assertEqual(invitation.status_code, 201, invitation.text)
        token = invitation.json()["token"]
        response = await client.post("/api/team/accept-invitation", json={"token": token, "password": PASSWORD, "handle": handle})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["role"], role)
        return (await client.get("/api/team/session")).json()["user"]["id"]

    async def test_invites_roles_logout_and_disablement(self):
        async with self.client() as owner, self.client() as operator, self.client() as member, \
                self.client("http://team.example") as insecure:
            self.assertEqual((await insecure.get("/team")).status_code, 403)
            self.assertEqual((await member.get("/")).headers["location"], "/team")
            self.assertEqual((await member.get("/api/workflows")).status_code, 401)
            self.assertEqual((await member.get("/team")).status_code, 200)
            self.assertEqual((await member.get("/team", params={"embedded": 1})).headers["location"], "/team")
            self.assertEqual((await member.get("/api/admin/config", headers={"Authorization": "Bearer orangeadmin"})).status_code, 401)
            await self.login(owner)
            await self.add_user(owner, operator, "operator", "operator")
            member_id = await self.add_user(owner, member, "member")
            owner_admin = (await owner.get("/admin", params={"view": "team"})).text
            self.assertIn('data-orange-mode="team"', owner_admin)
            self.assertIn('id="tab-team"', owner_admin)
            self.assertIn('id="team-management"', owner_admin)
            self.assertNotIn('<iframe', owner_admin)
            self.assertIn('href="/admin?view=team"', (await owner.get("/")).text)
            self.assertEqual((await owner.get("/team", params={"embedded": 1})).headers["location"], "/admin?view=team")
            self.assertIn('href="/team"', (await member.get("/")).text)
            self.assertEqual((await operator.get("/admin")).headers["location"], "/team")
            self.assertEqual((await operator.get("/team", params={"embedded": 1})).headers["location"], "/team")
            self.assertEqual((await owner.get("/api/admin/media")).status_code, 403)
            self.assertEqual((await operator.get("/api/admin/config")).status_code, 403)
            self.assertEqual((await member.get("/api/admin/usage")).status_code, 403)
            database.log_usage("127.0.0.1", "comfy", "private", prompt_id="legacy")
            self.assertEqual((await operator.get("/api/admin/usage")).json()["logs"], [])
            self.assertEqual((await operator.get("/api/admin/usage?export=true")).status_code, 403)
            self.assertEqual((await operator.post("/api/team/invitations", json={"role": "operator", "expires": self.invite_expiry})).status_code, 403)
            self.assertEqual((await operator.put("/api/team/tools/comfy", json={"enabled": False})).status_code, 403)
            self.assertEqual((await owner.put("/api/team/tools/comfy", json={"enabled": False})).status_code, 200)
            self.assertEqual((await member.get("/api/workflows")).json()["tools"], [])
            self.assertEqual((await member.post("/api/generate", data={"tool_id": "comfy"})).status_code, 403)
            self.assertNotIn("members", (await member.get("/api/team/spend")).json())

            owner_path = f"/api/team/users/{self.owner_id}"
            self.assertEqual((await owner.patch(owner_path, json={"enabled": False})).status_code, 409)
            self.assertEqual((await owner.patch(owner_path, json={"role": "member"})).status_code, 409)
            self.assertEqual((await owner.patch(owner_path, json={"reset": True})).status_code, 409)
            self.assertEqual((await owner.delete(owner_path)).status_code, 409)
            self.assertEqual((await owner.patch(f"/api/team/users/{member_id}", json={"enabled": False})).status_code, 200)
            self.assertEqual((await member.get("/api/team/generations")).status_code, 401)
            self.assertEqual((await member.post("/api/team/login", json={"handle": "member", "password": PASSWORD})).status_code, 401)

            self.assertEqual((await operator.post("/api/team/logout", headers={"Origin": "https://elsewhere.example"})).status_code, 403)
            token = operator.cookies["__Host-orange_team"]
            self.assertEqual((await operator.post("/api/team/logout")).status_code, 200)
            self.assertIsNone(team.current_user(token))
            self.assertEqual((await operator.get("/api/team/session")).json(), {"user": None})

    async def test_operator_can_invite_and_reset_members(self):
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            operator_id = await self.add_user(owner, operator, "operator", "operator")
            member_id = await self.add_user(operator, member, "new-member")
            account = f"/api/team/users/{member_id}"
            for change in ({"role": "operator", "reset": True}, {"enabled": False}, {"role": "owner"}):
                self.assertEqual((await operator.patch(account, json=change)).status_code, 403)
            for protected_id in (self.owner_id, operator_id):
                self.assertEqual((await operator.patch(f"/api/team/users/{protected_id}", json={"reset": True})).status_code, 403)
            self.assertEqual((await member.post("/api/team/invitations", json={"expires": self.invite_expiry})).status_code, 403)
            self.assertEqual((await member.patch(account, json={"reset": True})).status_code, 403)

            reset = await operator.patch(account, json={"reset": True})
            self.assertEqual(reset.status_code, 200, reset.text)
            self.assertIsNone((await member.get("/api/team/session")).json()["user"])
            old = await member.post("/api/team/login", json={"handle": "new-member", "password": PASSWORD})
            self.assertEqual(old.status_code, 401)
            invite = reset.json()["invitation"]["token"]
            new_password = PASSWORD + "-new"
            accepted = await member.post("/api/team/accept-invitation", json={"token": invite, "password": new_password})
            self.assertEqual(accepted.status_code, 200, accepted.text)
            replay = await member.post("/api/team/accept-invitation", json={"token": invite, "password": new_password})
            self.assertEqual(replay.status_code, 400)
            self.assertEqual((await member.get("/api/team/session")).json()["user"]["id"], member_id)

            promoted = await owner.patch(account, json={"role": "operator"})
            self.assertTrue(promoted.json()["invitation"]["token"])
            old_login = await member.post("/api/team/login", json={"handle": "new-member", "password": new_password})
            self.assertEqual(old_login.status_code, 401)
            privileged_reset = await owner.patch(f"/api/team/users/{operator_id}", json={"reset": True})
            self.assertEqual(privileged_reset.status_code, 200, privileged_reset.text)
            self.assertTrue(privileged_reset.json()["invitation"]["token"])

    async def test_group_and_account_tool_policies_apply_to_catalog_and_generation(self):
        cloud = {**CLOUD_TOOL, "model": "gpt-image-1.5", "outputType": "image",
                 "api": {"ratios": ["1:1"], "resolutions": ["standard"], "defaultResolution": "standard"}}
        config = {"tools": [cloud, COMFY_TOOL]}
        self.patch(patch.object(workflows, "load_config", return_value=config))
        self.patch(patch.object(team_api, "load_config", return_value=config))
        self.patch(patch.object(status, "get_tool_settings", return_value=cloud))
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            await self.add_user(owner, operator, "operator", "operator")
            member_id = await self.add_user(owner, member, "designer")
            user_tools = f"/api/team/users/{member_id}/tools"
            groups = "/api/team/groups"

            async def visible():
                response = await member.get("/api/workflows")
                return {tool["id"] for tool in response.json()["tools"]}

            self.assertEqual(await visible(), {"comfy", "cloud"})
            graphics = {"name": "Graphics", "restricted": True, "tool_ids": ["comfy"]}
            self.assertEqual((await operator.post(groups, json=graphics)).status_code, 403)
            graphics_response = await owner.post(groups, json=graphics)
            self.assertEqual(graphics_response.status_code, 201, graphics_response.text)
            graphics_url = f"{groups}/{graphics_response.json()['id']}"
            assigned = await owner.put("/api/team/memberships", json={
                "action": "add", "team_id": graphics_response.json()["id"], "user_ids": [member_id],
            })
            self.assertEqual(assigned.json(), {"updated": 1})
            self.assertEqual(await visible(), {"comfy"})
            self.assertEqual((await member.post("/api/generate", data={"tool_id": "cloud"})).status_code, 403)
            self.assertEqual((await member.get("/api/health", params={"tool_id": "cloud"})).status_code, 403)
            self.assertEqual((await member.post("/api/enhance-prompt", data={"tool_id": "unknown", "prompt": "hello"})).status_code, 403)
            with self.assertRaises(HTTPException) as denied:
                budgets.reserve_cloud_job("api-denied", member_id, cloud, "image")
            self.assertIn("unavailable for your account", denied.exception.detail)

            social = {**graphics, "name": "Social Media", "tool_ids": ["cloud"]}
            social_response = await owner.post(groups, json=social)
            self.assertEqual(social_response.status_code, 201, social_response.text)
            social_url = f"{groups}/{social_response.json()['id']}"
            assigned = await owner.put("/api/team/memberships", json={
                "action": "add", "team_id": social_response.json()["id"], "user_ids": [member_id],
            })
            self.assertEqual(assigned.json(), {"updated": 1})
            self.assertEqual(await visible(), {"comfy", "cloud"})
            settings = {"overrides": {"comfy": "deny", "cloud": "allow"}}
            self.assertEqual((await operator.put(user_tools, json=settings)).status_code, 403)
            self.assertEqual((await owner.put(user_tools, json=settings)).status_code, 200)
            self.assertEqual((await owner.delete(social_url)).status_code, 204)
            self.assertEqual(await visible(), {"cloud"})
            self.assertEqual((await member.post("/api/generate", data={"tool_id": "comfy"})).status_code, 403)
            self.assertEqual((await owner.put("/api/team/tools/cloud", json={"enabled": False})).status_code, 200)
            self.assertEqual(await visible(), set())

            details = (await owner.get(f"/api/team/users/{member_id}")).json()
            self.assertEqual([group["name"] for group in details["teams"]], ["Graphics"])
            self.assertEqual({tool["id"]: tool["override"] for tool in details["tools"]}, settings["overrides"])
            self.assertFalse(any(tool["available"] for tool in details["tools"]))
            self.assertEqual((await owner.put(graphics_url, json={**graphics, "restricted": False})).status_code, 200)
            self.assertEqual((await owner.put(user_tools, json={"overrides": {}})).status_code, 200)
            self.assertEqual(await visible(), {"comfy"})

    async def test_directory_pages_and_moves_memberships_across_200_accounts(self):
        async with self.client() as owner, self.client() as operator:
            await self.login(owner)
            await self.add_user(owner, operator, "operator", "operator")
            seeded = [(f"{index + 1000:032x}", f"staff-{index:03}") for index in range(200)]
            with access.job_db() as connection:
                connection.executemany("""INSERT INTO team_users (id, handle, role, password_hash, enabled, created_at)
                    VALUES (?, ?, 'member', 'fixture', ?, ?)""", (
                    (user_id, handle, index != 199, 1700000000 + index if index else None)
                    for index, (user_id, handle) in enumerate(seeded)
                ))

            async def create_group(name):
                result = await owner.post("/api/team/groups", json={"name": name, "restricted": False, "tool_ids": []})
                self.assertEqual(result.status_code, 201, result.text)
                return result.json()["id"]

            graphics, social, print_team = [await create_group(name) for name in ("Graphics", "Social", "Print")]
            accounts = "/api/team/accounts"
            matches = {"query": "STAFF-", "role": "member"}
            result = (await owner.get(accounts, params={**matches, "page": 8})).json()
            self.assertEqual((result["total"], result["page"], len(result["accounts"])), (200, 8, 25))
            self.assertEqual(result["accounts"][0]["handle"], "staff-175")
            dated = (await owner.get(accounts, params={**matches, "sort": "date", "descending": True, "page": 8})).json()
            self.assertEqual(dated["accounts"][-1]["handle"], "staff-000")
            self.assertIsNone(dated["accounts"][-1]["created_at"])
            disabled = (await owner.get(accounts, params={**matches, "status": "disabled"})).json()
            self.assertEqual([user["handle"] for user in disabled["accounts"]], ["staff-199"])
            operator_first = (await operator.get(accounts, params={**matches, "page_size": 50})).json()
            self.assertEqual(len(operator_first["accounts"]), 50)
            self.assertEqual((await operator.get(accounts, params={**matches, "selection": True})).status_code, 403)
            selection = (await owner.get(accounts, params={**matches, "selection": True})).json()["ids"]
            self.assertEqual(set(selection), {user_id for user_id, _ in seeded})

            endpoint = "/api/team/memberships"
            payload = {"action": "add", "team_id": graphics, "user_ids": selection}
            self.assertEqual((await operator.put(endpoint, json=payload)).status_code, 403)
            self.assertEqual((await owner.put(endpoint, json=payload)).json(), {"updated": 200})
            member = seeded[25][0]
            self.assertEqual((await owner.put(endpoint, json={"action": "add", "team_id": print_team, "user_ids": [member]})).json(), {"updated": 1})
            moved = await owner.put(endpoint, json={
                "action": "move", "source_team_id": graphics, "team_id": social, "user_ids": [user_id for user_id, _ in seeded[25:35]],
            })
            self.assertEqual(moved.json(), {"updated": 10})
            page = (await owner.get(accounts, params={"team": social, "sort": "team"})).json()
            self.assertEqual(page["total"], 10)
            self.assertEqual([group["name"] for group in page["accounts"][0]["teams"]], ["Print", "Social"])
            self.assertEqual((await owner.get(accounts, params={**matches, "team": "unassigned"})).json()["total"], 0)
            edit = await owner.put(f"/api/team/groups/{graphics}", json={"name": "Graphics", "restricted": True, "tool_ids": ["comfy"]})
            self.assertEqual(edit.status_code, 200, edit.text)
            groups = (await owner.get("/api/team/groups")).json()["groups"]
            self.assertEqual({group["name"]: group["member_count"] for group in groups}, {"Graphics": 190, "Print": 1, "Social": 10})
            self.assertTrue(all("member_ids" not in group for group in groups))
            await owner.put(endpoint, json={"action": "remove", "team_id": social, "user_ids": [member]})
            details = (await owner.get(f"/api/team/users/{member}")).json()
            self.assertEqual([group["name"] for group in details["teams"]], ["Print"])

    async def test_shared_invite_lets_multiple_members_join_until_expiry(self):
        async with self.client() as owner, self.client() as operator, self.client() as first, self.client() as second:
            await self.login(owner)
            await self.add_user(owner, operator, "operator", "operator")
            invite_path = "/api/team/invitations"
            accept_path = "/api/team/accept-invitation"
            expired = await owner.post(invite_path, json={"expires": int(time.time()) - 1})
            self.assertEqual(expired.status_code, 400)
            named = await owner.post(invite_path, json={"expires": self.invite_expiry, "handle": "reserved"})
            self.assertEqual(named.status_code, 422)
            issued = await operator.post(invite_path, json={"expires": self.invite_expiry})
            self.assertEqual(issued.status_code, 201, issued.text)
            self.assertEqual(issued.json()["expires"], self.invite_expiry)
            token = issued.json()["token"]
            self.assertTrue(token.startswith(team.SHARED_INVITE_PREFIX))
            payload = {"token": token, "password": PASSWORD}
            self.assertEqual((await first.post(accept_path, json=payload)).status_code, 400)
            self.assertEqual((await first.post(accept_path, json={**payload, "handle": "OWNER"})).status_code, 409)
            responses = await asyncio.gather(
                first.post(accept_path, json={**payload, "handle": "First.User"}),
                second.post(accept_path, json={**payload, "handle": "Second.User"}),
            )
            self.assertEqual([response.status_code for response in responses], [200, 200])
            for client, name in ((first, "first.user"), (second, "second.user")):
                account = (await client.get("/api/team/session")).json()["user"]
                self.assertEqual((account["handle"], account["role"]), (name, "member"))
            with patch.object(team, "time", wraps=time) as clock:
                clock.time.return_value = self.invite_expiry
                expired = await second.post(accept_path, json={**payload, "handle": "too-late"})
                self.assertEqual(expired.status_code, 400)

    async def test_direct_accounts_can_sign_in_and_staff_can_remove_them(self):
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            create = "/api/team/users"
            credentials = {"handle": "operator", "password": PASSWORD, "role": "operator"}
            operator_account = await owner.post(create, json=credentials)
            self.assertEqual(operator_account.status_code, 201, operator_account.text)
            operator_path = f"{create}/{operator_account.json()['id']}"
            await self.login(operator, "operator")
            elevated = await operator.post(create, json={**credentials, "handle": "another-operator"})
            self.assertEqual(elevated.status_code, 403)
            self.assertEqual((await operator.delete(operator_path)).status_code, 403)
            self.assertEqual((await operator.delete(f"{create}/{self.owner_id}")).status_code, 403)

            credentials = {"handle": "New.Member", "password": PASSWORD}
            short_password = await operator.post(create, json={**credentials, "password": "short"})
            self.assertEqual(short_password.status_code, 400)
            created = await operator.post(create, json=credentials)
            self.assertEqual(created.status_code, 201, created.text)
            member_id = created.json()["id"]
            member_path = f"{create}/{member_id}"
            self.assertEqual(created.json(), {"id": member_id, "handle": "new.member", "role": "member"})
            self.assertEqual((await operator.post(create, json=credentials)).status_code, 409)
            signed_in = await self.login(member, "new.member")
            self.assertEqual(signed_in.json()["role"], "member")
            self.assertEqual((await member.post(create, json=credentials)).status_code, 403)
            self.assertEqual((await member.delete(member_path)).status_code, 403)

            budgets.set_workspace_limit(self.owner_id, 500_000)
            budgets.set_tool_price(self.owner_id, CLOUD_TOOL, 300_000)
            job_id = f"api-{'1' * 32}"
            budgets.reserve_cloud_job(job_id, member_id, CLOUD_TOOL, "image")
            budgets.mark_dispatched(job_id)
            self.assertEqual((await operator.delete(member_path)).status_code, 204)
            self.assertEqual((await member.get("/api/team/session")).json(), {"user": None})
            old_login = await member.post("/api/team/login", json=credentials)
            self.assertEqual(old_login.status_code, 401)
            self.assertEqual((await owner.patch(member_path, json={"enabled": True})).status_code, 404)
            self.assertEqual((await owner.delete(member_path)).status_code, 404)

            budgets.record_job_status(job_id, "completed", terminal=True, reported_micros=150_000)
            report = (await owner.get("/api/team/spend")).json()
            self.assertEqual(report["workspace"]["reported_micros"], 150_000)
            self.assertNotIn(member_id, {account["id"] for account in report["members"]})
            replacement = await operator.post(create, json=credentials)
            self.assertEqual(replacement.status_code, 201, replacement.text)
            self.assertNotEqual(replacement.json()["id"], member_id)
            await self.login(member, "new.member")
            self.assertEqual((await member.get("/api/team/generations")).json(), {"jobs": []})

            replacement_path = f"{create}/{replacement.json()['id']}"
            reset = await owner.patch(replacement_path, json={"reset": True})
            self.assertEqual(reset.status_code, 200, reset.text)
            self.assertEqual((await owner.delete(replacement_path)).status_code, 204)
            accepted = await member.post("/api/team/accept-invitation", json={
                "token": reset.json()["invitation"]["token"], "password": PASSWORD,
            })
            self.assertEqual(accepted.status_code, 400)
            self.assertEqual((await owner.delete(operator_path)).status_code, 204)
            self.assertEqual((await operator.get("/api/team/session")).json(), {"user": None})

    async def test_legacy_general_invite_still_works_once(self):
        token = team.MEMBER_INVITE_PREFIX + secrets.token_urlsafe(32)
        with access.job_db() as connection:
            connection.execute("INSERT INTO team_member_invites (digest, expires) VALUES (?, ?)",
                               (team._digest(token), self.invite_expiry))
        async with self.client() as member:
            payload = {"token": token, "password": PASSWORD}
            accepted = await member.post("/api/team/accept-invitation", json={**payload, "handle": "legacy"})
            self.assertEqual(accepted.status_code, 200, accepted.text)
            replay = await member.post("/api/team/accept-invitation", json={**payload, "handle": "second"})
            self.assertEqual(replay.status_code, 400)

    async def test_comfy_job_history_and_status_are_member_scoped(self):
        backend_url = "http://comfy.example"
        backend = AsyncMock()
        workflow = {"1": {"class_type": "SaveImage", "inputs": {"filename_prefix": "configured-prefix"}}}
        for name, value in {
            "get_base_workflow": workflow, "get_best_backend": backend_url, "get_backend_client": backend,
            "get_comfy_servers": [], "backend_inventory": {}, "resolve_models": {"workflow": workflow, "models": [], "errors": []},
        }.items():
            self.patch(patch.object(generation_v2, name, return_value=value))
        submit = self.patch(patch.object(generation_v2, "submit_prompt", return_value={"prompt_id": "comfy-id"}))
        self.patch(patch.object(outputs, "get_backend_client", return_value=backend))
        self.patch(patch.object(status, "get_backend_client", return_value=backend))

        async with self.client() as owner, self.client() as alice, self.client() as bob, self.client() as operator:
            await self.login(owner)
            alice_id = await self.add_user(owner, alice, "alice")
            bob_id = await self.add_user(owner, bob, "bob")
            operator_id = await self.add_user(owner, operator, "staff", "operator")
            with patch("app.main.emit_terminal_event") as terminal_event:
                generated = await alice.post("/api/generate", data={"tool_id": "comfy", "prompt": "Original prompt"})
            terminal_event.assert_any_call("generation", "queued", "alice queued a generation")
            self.assertEqual(generated.status_code, 200, generated.text)
            job_id = generated.json()["prompt_id"]
            self.assertNotEqual(job_id, "comfy-id")
            output_folder = f"Orange/{job_id}"
            submitted = submit.await_args.args[2]["prompt"]
            self.assertEqual(submitted["1"]["inputs"]["filename_prefix"], f"{output_folder}/output-0")
            backend.get.return_value = httpx.Response(200, json={"comfy-id": {"outputs": {"1": {"images": [
                {"filename": "unscoped.png"}, {"filename": "result.png", "subfolder": output_folder},
            ]}}}})
            self.assertEqual(database.get_generation_record("comfy-id")["user_id"], alice_id)
            params = {"prompt_id": job_id, "client_id": "ignored"}
            self.assertIn('"completed"', (await alice.get("/api/status", params=params)).text)
            backend.get.assert_awaited_once_with(f"{backend_url}/history/comfy-id", timeout=5.0)
            backend.get.reset_mock()
            backend.get.return_value = httpx.Response(200, json={})
            self.assertIn('"completed"', (await alice.get("/api/status", params=params)).text)
            outputs_list = (await alice.get("/api/outputs", params=params)).json()
            self.assertEqual([(item["index"], item["filename"]) for item in outputs_list["items"]], [(0, "result.png")])
            backend.get.assert_not_awaited()
            history = (await alice.get("/api/team/generations")).json()["jobs"]
            self.assertEqual([(item["id"], item["status"]) for item in history], [(job_id, "completed")])
            settings_url = f"/api/team/generations/{job_id}/settings"
            thumbnail_url = f"/api/team/generations/{job_id}/thumbnail"
            self.assertEqual((await alice.get(settings_url)).json()["prompt"], "Original prompt")
            for other in (bob, owner, operator):
                self.assertEqual((await other.get("/api/status", params=params)).status_code, 404)
                self.assertEqual((await other.get("/api/outputs", params=params)).status_code, 404)
                self.assertEqual((await other.get("/api/team/generations")).json()["jobs"], [])
                self.assertEqual((await other.get(settings_url)).status_code, 404)
                self.assertEqual((await other.get(thumbnail_url)).status_code, 404)

            png = BytesIO()
            Image.new("RGB", (512, 256), "orange").save(png, "PNG")
            png_response = httpx.Response(200, content=png.getvalue(), headers={"content-type": "image/png"})
            backend.get.side_effect = lambda url, **_: png_response if url.endswith("/view") else httpx.Response(200, json={})
            thumbnail = await alice.get(thumbnail_url)
            self.assertEqual(thumbnail.status_code, 200, thumbnail.text if thumbnail.is_error else "")
            self.assertEqual(thumbnail.headers["content-type"], "image/webp")
            with Image.open(BytesIO(thumbnail.content)) as image:
                self.assertEqual(image.size, (256, 128))
            backend.get.assert_awaited_once_with(f"{backend_url}/view", params={
                "filename": "result.png", "subfolder": output_folder, "type": "output",
            }, timeout=30.0)
            result = await alice.get("/api/media", params=params)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["content-type"], "image/png")
            self.assertEqual((await bob.get("/api/media", params=params)).status_code, 404)

            with access.job_db() as connection:
                connection.execute("UPDATE generation_access SET settings=NULL WHERE id=?", (job_id,))
            self.assertEqual((await alice.get(settings_url)).json(), {"prompt": "Original prompt", "legacy": True})

            profile_url = f"/api/team/users/{alice_id}"
            budget_url = f"/api/team/budgets/members/{alice_id}"
            self.assertEqual((await owner.put("/api/team/budgets/workspace", json={"usd": "5"})).status_code, 200)
            self.assertEqual((await operator.put(budget_url, json={"usd": "3.25"})).status_code, 200)
            for staff in (owner, operator):
                profile = await staff.get(profile_url)
                self.assertEqual(profile.status_code, 200, profile.text)
                details = profile.json()
                self.assertEqual(details["user"]["handle"], "alice")
                self.assertEqual(details["usage"]["limit_micros"], 3_250_000)
                self.assertEqual(details["configured_limit_micros"], 3_250_000)
                self.assertEqual(details["jobs"], [{key: history[0][key] for key in (
                    "tool_id", "provider", "created", "output_type", "status",
                )}])
                self.assertTrue(details["permissions"]["reset"])
                self.assertEqual(details["permissions"]["role"], staff is owner)
            self.assertEqual((await owner.get(f"/api/team/users/{bob_id}")).json()["jobs"], [])
            accounts = (await owner.get("/api/team/spend")).json()["members"]
            self.assertEqual({account["handle"]: account["generation_count"] for account in accounts},
                             {"alice": 1, "bob": 0, "owner": 0, "staff": 0})
            self.assertEqual((await owner.get(f"/api/team/users/{self.owner_id}")).json()["permissions"],
                             {"budget": True, "role": False, "enable": False, "reset": False, "remove": False})
            self.assertEqual((await operator.get(f"/api/team/users/{self.owner_id}")).status_code, 403)
            self.assertEqual((await operator.get(f"/api/team/users/{operator_id}")).status_code, 200)
            self.assertEqual((await alice.get(profile_url)).status_code, 403)
            self.assertEqual((await bob.get(profile_url)).status_code, 403)

    async def test_completed_comfy_job_missing_history_reports_lost_output_link(self):
        async with self.client() as owner:
            await self.login(owner)
            with access.job_db() as connection:
                access.insert_owned_generation(connection, "old-job", self.owner_id, "comfy", "comfyui", "image")
                connection.execute("UPDATE generation_access SET status='completed' WHERE id='old-job'")
            access.attach_comfy_generation("old-job", "old-prompt", "http://comfy.example")
            backend = AsyncMock()
            backend.get.return_value = httpx.Response(200, json={})
            with patch.object(outputs, "get_backend_client", return_value=backend):
                response = await owner.get("/api/media", params={"prompt_id": "old-job"})
            self.assertEqual(response.status_code, 404)
            self.assertIn("no longer has the record", response.json()["detail"])

    async def test_individual_generation_deletion_is_granted_and_owner_scoped(self):
        archive_dir = media_jobs.OUTPUT_DIR / "comfy-archive"
        self.patch(patch.object(comfy_archive, "ARCHIVE_DIR", archive_dir))
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            operator_id = await self.add_user(owner, operator, "manager", "operator")
            member_id = await self.add_user(owner, member, "artist")
            with access.job_db() as connection:
                for job_id, account_id in (("delete-me", member_id), ("keep-me", member_id), ("other", self.owner_id)):
                    access.insert_owned_generation(connection, job_id, account_id, "comfy", "comfyui", "image",
                                                   settings={"prompt": "private details"})
                    connection.execute("UPDATE generation_access SET status='completed' WHERE id=?", (job_id,))
            for job_id, account_id in (("delete-me", member_id), ("keep-me", member_id), ("other", self.owner_id)):
                access.attach_comfy_generation(job_id, f"prompt-{job_id}", "http://comfy.example")
                database.log_usage("127.0.0.1", "comfy", "private details", prompt_id=f"prompt-{job_id}", user_id=account_id)
                saved = archive_dir / job_id / "0"
                saved.parent.mkdir(parents=True)
                saved.write_bytes(b"orange-owned file")

            def permission_url(user_id):
                return f"/api/team/users/{user_id}/generation-deletion"

            history_url = "/api/team/generations"
            delete_url = f"{history_url}/delete-me"
            enabled = {"enabled": True}
            self.assertFalse((await member.get(history_url, params={"page": 1})).json()["can_delete_generations"])
            self.assertEqual((await member.delete(delete_url)).status_code, 403)
            self.assertEqual((await member.put(permission_url(member_id), json=enabled)).status_code, 403)
            self.assertEqual((await operator.put(permission_url(self.owner_id), json=enabled)).status_code, 403)
            self.assertEqual((await operator.put(permission_url(operator_id), json=enabled)).status_code, 403)
            denied_profile = (await operator.get(f"/api/team/users/{operator_id}")).json()
            self.assertEqual(denied_profile["generation_deletion"], {"enabled": False, "can_manage": False})

            self.assertEqual((await operator.put(permission_url(member_id), json=enabled)).json(), enabled)
            self.assertTrue((await member.get(history_url, params={"page": 1})).json()["can_delete_generations"])
            member_profile = (await owner.get(f"/api/team/users/{member_id}")).json()
            self.assertEqual(member_profile["generation_deletion"], {"enabled": True, "can_manage": True})
            self.assertEqual((await member.delete(f"{history_url}/other")).status_code, 404)
            self.assertEqual((await member.delete(delete_url)).json(), {"cleanup_pending": False})
            self.assertEqual((await member.get(f"{delete_url}/settings")).status_code, 404)
            self.assertFalse((archive_dir / "delete-me" / "0").exists())
            self.assertIsNone(database.get_generation_record("prompt-delete-me"))
            self.assertEqual([job["id"] for job in (await member.get(history_url)).json()["jobs"]], ["keep-me"])
            for job_id in ("keep-me", "other"):
                self.assertTrue((archive_dir / job_id / "0").exists())
                self.assertIsNotNone(database.get_generation_record(f"prompt-{job_id}"))

            revoked = await owner.put(permission_url(member_id), json={"enabled": False})
            self.assertEqual(revoked.json(), {"enabled": False})
            self.assertEqual((await member.delete(f"{history_url}/keep-me")).status_code, 403)
            self.assertEqual((await owner.put(permission_url(self.owner_id), json=enabled)).status_code, 200)
            self.assertTrue((await owner.get("/api/team/gallery/generations")).json()["can_delete_generations"])

    async def test_comfy_archive_works_offline_and_respects_storage_and_history_privacy(self):
        backend_url = "http://comfy.example"
        archive_dir = media_jobs.OUTPUT_DIR / "comfy-archive"
        self.patch(patch.object(comfy_archive, "ARCHIVE_DIR", archive_dir))
        self.patch(patch.object(comfy_archive, "get_comfy_servers", return_value=[{"url": backend_url}]))
        self.patch(patch.object(comfy_archive, "metadata_scrubbing_enabled", return_value=True))
        png = BytesIO()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("prompt", "private metadata")
        Image.new("RGB", (12, 8), "orange").save(png, "PNG", pnginfo=metadata)

        def upstream(request):
            if request.url.path.startswith("/history/"):
                prompt_id = request.url.path.rsplit("/", 1)[1]
                job_id = "archive-job" if prompt_id == "prompt-id" else "reference-job"
                return httpx.Response(200, json={prompt_id: {"status": {"completed": True}, "outputs": {
                    "1": {"images": [{"filename": "result.png", "subfolder": f"Orange/{job_id}"}]},
                    "2": {"text": ["Generated text"]},
                }}})
            self.assertEqual(request.url.path, "/view")
            return httpx.Response(200, content=png.getvalue(), headers={"content-type": "image/png"})

        async with self.client() as owner, self.client() as member:
            await self.login(owner)
            member_id = await self.add_user(owner, member, "archive-member")
            self.assertEqual((await member.get("/api/team/storage")).status_code, 403)
            self.assertEqual((await member.put("/api/team/storage/backend", json={"url": backend_url, "save": False})).status_code, 403)
            with access.job_db() as connection:
                access.insert_owned_generation(connection, "archive-job", member_id, "comfy", "comfyui", "image")
            access.attach_comfy_generation("archive-job", "prompt-id", backend_url)
            async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
                with patch.object(comfy_archive, "get_backend_client", return_value=client):
                    await comfy_archive.archive_one(comfy_archive._due_jobs()[0])
            self.assertEqual(comfy_archive._due_jobs(), [])

            unavailable = AsyncMock(side_effect=AssertionError("An offline archive must not contact ComfyUI"))
            with patch.object(outputs, "get_backend_client", unavailable), patch.object(status, "get_backend_client", unavailable):
                params = {"prompt_id": "archive-job"}
                media = await member.get("/api/media", params=params)
                self.assertEqual(media.status_code, 200)
                self.assertNotIn(b"private metadata", media.content)
                self.assertEqual((await owner.get("/api/media", params=params)).status_code, 404)
                self.assertEqual((await owner.get("/api/team/gallery/thumbnail", params=params)).status_code, 200)
                thumbnail = await member.get("/api/team/generations/archive-job/thumbnail")
                self.assertEqual(thumbnail.headers["content-type"], "image/webp")
                text = await member.get("/api/media", params={**params, "type": "text"})
                self.assertEqual(text.json(), {"text": "Generated text"})
                self.assertIn('"completed"', (await member.get("/api/status", params={**params, "client_id": "ignored"})).text)

            path = archive_dir / "archive-job" / "0"
            storage = (await owner.get("/api/team/storage")).json()
            self.assertEqual(storage["comfy_bytes"], path.stat().st_size)
            self.assertTrue(storage["backends"][0]["save"])
            changed = await owner.put("/api/team/storage/backend", json={"url": backend_url, "save": False})
            self.assertEqual(changed.json(), {"saved": False})
            with access.job_db() as connection:
                access.insert_owned_generation(connection, "reference-job", member_id, "comfy", "comfyui", "image")
            access.attach_comfy_generation("reference-job", "reference-prompt", backend_url)

            def history_only(request):
                self.assertEqual(request.url.path, "/history/reference-prompt")
                return upstream(request)

            async with httpx.AsyncClient(transport=httpx.MockTransport(history_only)) as client:
                with patch.object(comfy_archive, "get_backend_client", return_value=client):
                    row, = comfy_archive._due_jobs()
                    self.assertEqual(row["id"], "reference-job")
                    await comfy_archive.archive_one(row)
            self.assertEqual(comfy_archive._due_jobs(), [])
            self.assertTrue(path.exists())
            self.assertFalse((archive_dir / "reference-job").exists())
            completed = await member.get("/api/team/generations", params={"page": 1, "status": "completed"})
            self.assertEqual({job["id"] for job in completed.json()["jobs"]}, {"archive-job", "reference-job"})
            await owner.put("/api/team/storage/backend", json={"url": backend_url, "save": True})
            self.assertEqual((await member.put("/api/team/history/preferences", json={"enabled": False})).status_code, 403)
            await owner.put("/api/team/history/preferences", json={"enabled": False})
            with access.job_db() as connection:
                access.insert_owned_generation(connection, "private-job", self.owner_id, "comfy", "comfyui", "image")
            access.attach_comfy_generation("private-job", "private-prompt", backend_url)
            self.assertEqual([row["id"] for row in comfy_archive._due_jobs()], ["reference-job"])
            self.assertEqual((await member.delete("/api/team/history")).status_code, 403)
            await owner.put(f"/api/team/users/{member_id}/generation-deletion", json={"enabled": True})
            cleared = await member.delete("/api/team/history")
            self.assertEqual(cleared.json(), {"cleared": 2, "cleanup_pending": 0})
            self.assertFalse(path.exists())
            self.assertEqual((await member.get("/api/media", params={"prompt_id": "archive-job"})).status_code, 404)

    async def test_personal_history_pages_and_filters_two_thousand_jobs(self):
        async with self.client() as owner, self.client() as member:
            await self.login(owner)
            member_id = await self.add_user(owner, member, "history-user")
            with access.job_db() as connection:
                connection.executemany("""INSERT INTO generation_access
                    (id, guest_digest, tool_id, provider, owner_id, created, output_type, status)
                    VALUES (?, '', ?, 'comfyui', ?, ?, ?, ?)""", (
                    (f"job-{index}", "comfy" if index % 2 else "old-tool", member_id,
                     1700000000 + index, "image" if index % 2 else "video",
                     "completed" if index % 2 else "submission_failed")
                    for index in range(2000)
                ))
                access.insert_owned_generation(connection, "owner-job", self.owner_id, "owner-tool", "comfyui", "image")
            endpoint = "/api/team/generations"
            response = await member.get(endpoint, params={"page": 1})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["total"], 2000)
            self.assertEqual(len(result["jobs"]), 24)
            self.assertEqual(result["jobs"][0]["id"], "job-1999")
            self.assertEqual({tool["id"] for tool in result["tools"]}, {"comfy", "old-tool"})
            last = (await member.get(endpoint, params={"page": 999})).json()
            self.assertEqual((last["page"], len(last["jobs"]), last["jobs"][-1]["id"]), (84, 8, "job-0"))
            filtered = (await member.get(endpoint, params={
                "page": 1, "tool": "comfy", "output_type": "image", "status": "completed", "order": "oldest", "page_size": 12,
            })).json()
            self.assertEqual((filtered["total"], len(filtered["jobs"]), filtered["jobs"][0]["id"]), (1000, 12, "job-1"))
            self.assertEqual((await member.get(endpoint, params={"page": 1, "period": "week"})).json()["total"], 0)
            self.assertEqual(len((await member.get(endpoint)).json()["jobs"]), 100)

    async def test_activity_and_gallery_respect_staff_visibility_and_leave_personal_outputs_private(self):
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            operator_id = await self.add_user(owner, operator, "staff", "operator")
            member_id = await self.add_user(owner, member, "alice")
            with access.job_db() as connection:
                for job_id, user_id, output_type in (
                    ("alice-image", member_id, "image"), ("alice-video", member_id, "video"),
                    ("staff-image", operator_id, "image"), ("owner-image", self.owner_id, "image"),
                ):
                    access.insert_owned_generation(connection, job_id, user_id, "comfy", "comfyui", output_type)
                connection.execute("""UPDATE generation_access
                    SET status='completed', prompt_id=id, backend_url='http://comfy.example'""")
            activity = "/api/team/activity"
            gallery = "/api/team/gallery"
            image_params = {"prompt_id": "alice-image"}
            self.assertEqual((await member.get("/api/team/account")).json(), {"teams": []})
            self.assertEqual((await member.get(activity)).status_code, 403)
            self.assertEqual((await member.get(f"{gallery}/outputs", params=image_params)).status_code, 403)
            self.assertEqual((await member.get(f"{gallery}/output", params=image_params)).status_code, 403)
            self.assertEqual((await operator.get("/api/outputs", params=image_params)).status_code, 404)
            self.assertEqual((await operator.get(f"{gallery}/output", params={"prompt_id": "owner-image"})).status_code, 404)
            self.assertEqual((await owner.get(f"{gallery}/outputs", params={"prompt_id": "alice-video"})).status_code, 404)
            jobs = (await owner.get(activity)).json()["jobs"]
            self.assertEqual({job["handle"] for job in jobs}, {"owner", "staff", "alice"})
            jobs = (await operator.get(activity, params={"images": True})).json()["jobs"]
            self.assertEqual({job["id"] for job in jobs}, {"staff-image", "alice-image"})
            jobs = (await operator.get(activity, params={"query": "ALI"})).json()["jobs"]
            self.assertEqual({job["id"] for job in jobs}, {"alice-image", "alice-video"})
            generations = f"{gallery}/generations"
            self.assertEqual((await member.get(generations)).status_code, 403)
            self.assertEqual((await member.get(f"{gallery}/thumbnail", params=image_params)).status_code, 403)
            self.assertEqual((await operator.get(f"{gallery}/thumbnail", params={"prompt_id": "owner-image"})).status_code, 404)
            self.assertEqual((await operator.get(generations, params={"person": self.owner_id})).json()["total"], 0)
            overview = (await operator.get(generations)).json()
            self.assertEqual({person["handle"] for person in overview["people"]}, {"alice", "staff"})
            self.assertEqual({job["id"] for job in overview["jobs"]}, {"staff-image", "alice-image", "alice-video"})
            self.assertEqual({person["handle"] for person in (await owner.get(generations)).json()["people"]},
                             {"alice", "owner", "staff"})

            now = int(time.time())
            with access.job_db() as connection:
                for job_id, created, status_value, purge_at in (
                    ("alice-older", now - 300, "completed", None),
                    ("alice-outside-period", now - 40 * 86400, "completed", None),
                    ("alice-opted-out", now - 500, "completed", now + 3600),
                    ("alice-failed", now - 400, "submission_failed", None),
                ):
                    access.insert_owned_generation(connection, job_id, member_id, "comfy", "comfyui", "image")
                    connection.execute("UPDATE generation_access SET created=?, status=?, purge_at=? WHERE id=?",
                                       (created, status_value, purge_at, job_id))
            filters = {"person": member_id, "tool": "comfy", "output_type": "image", "status": "completed",
                       "period": "week", "order": "oldest", "page_size": 1}
            first = (await operator.get(generations, params=filters)).json()
            self.assertEqual((first["total"], first["jobs"][0]["id"], first["jobs"][0]["handle"]), (2, "alice-older", "alice"))
            second = (await operator.get(generations, params={**filters, "page": 2})).json()
            self.assertEqual((second["page"], second["jobs"][0]["id"]), (2, "alice-image"))
            failed = (await operator.get(generations, params={**filters, "status": "failed"})).json()
            self.assertEqual([job["id"] for job in failed["jobs"]], ["alice-failed"])
            png = BytesIO()
            Image.new("RGB", (4, 4), "orange").save(png, "PNG")
            backend = AsyncMock()
            backend.get.side_effect = [
                httpx.Response(200, json={"alice-image": {"outputs": {"1": {"images": [
                    {"filename": "result.png", "subfolder": "Orange/alice-image"},
                ]}}}}),
                httpx.Response(200, content=png.getvalue(), headers={"content-type": "image/png"}),
                httpx.Response(200, content=png.getvalue(), headers={"content-type": "image/png"}),
                httpx.Response(404),
            ]
            with patch.object(outputs, "get_backend_client", return_value=backend):
                listing = await operator.get(f"{gallery}/outputs", params=image_params)
                self.assertEqual(listing.json()["count"], 1)
                thumbnail = await operator.get(f"{gallery}/thumbnail", params=image_params)
                self.assertEqual((thumbnail.status_code, thumbnail.headers["content-type"]), (200, "image/webp"))
                image = await operator.get(f"{gallery}/output", params=image_params)
                self.assertEqual(image.status_code, 200)
                self.assertEqual(image.headers["content-type"], "image/png")
                missing = await operator.get(f"{gallery}/output", params=image_params)
                self.assertEqual(missing.status_code, 404)
                self.assertIn("output file is missing", missing.json()["detail"])
                self.assertEqual([call.args[0].rsplit("/", 1)[1] for call in backend.get.await_args_list],
                                 ["alice-image", "view", "view", "view"])

    async def test_activity_combines_linked_generation_and_usage_records(self):
        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            await self.add_user(owner, operator, "staff", "operator")
            member_id = await self.add_user(owner, member, "alice")
            with access.job_db() as connection:
                for job_id in ("completed-job", "failed-job", "pending-job"):
                    access.insert_owned_generation(connection, job_id, member_id, "comfy", "comfyui", "image")
                connection.execute("UPDATE generation_access SET status='completed', prompt_id='backend-id' WHERE id='completed-job'")
                connection.execute("UPDATE generation_access SET status='submission_unconfirmed' WHERE id='failed-job'")
                connection.execute("UPDATE generation_access SET created=1000 WHERE id='pending-job'")
            database.log_usage("127.0.0.1", "comfy", prompt_id="backend-id", user_id=member_id)
            database.log_usage("127.0.0.1", "comfy", prompt_id="backend-id", user_id=member_id, status="completed")
            database.log_usage("127.0.0.1", "comfy", user_id=member_id, generation_id="failed-job", status="submission_failed")
            database.log_usage("127.0.0.1", "older-tool", status="completed")
            with database._connect() as connection:
                connection.execute("UPDATE usage SET model='example-model' WHERE id=(SELECT MAX(id) FROM usage WHERE prompt_id='backend-id')")
                connection.execute("UPDATE usage SET timestamp='2000-01-01 00:00:00' WHERE tool_id='older-tool'")

            endpoint = "/api/team/activity"
            response = await owner.get(endpoint)
            self.assertEqual(response.status_code, 200, response.text)
            jobs = response.json()["jobs"]
            self.assertEqual(len(jobs), 4)
            by_id = {job["id"]: job for job in jobs}
            self.assertEqual(by_id["completed-job"]["model"], "example-model")
            self.assertEqual(by_id["failed-job"]["status"], "submission_unconfirmed")
            self.assertIsNotNone(by_id["failed-job"]["log_id"])
            self.assertIsNone(by_id["pending-job"]["log_id"])
            self.assertEqual(by_id[None]["tool_id"], "older-tool")
            self.assertIsNone(by_id[None]["handle"])

            today = (await owner.get(endpoint, params={"period": "today", "query": "ALI"})).json()["jobs"]
            self.assertEqual({job["id"] for job in today}, {"completed-job", "failed-job"})
            scoped = (await operator.get(endpoint)).json()["jobs"]
            self.assertEqual({job["id"] for job in scoped}, {"completed-job", "failed-job", "pending-job"})
            self.assertEqual((await owner.get(endpoint, params={"period": "unknown"})).status_code, 400)
            summary = (await owner.get("/api/admin/usage", params={"summary_only": True})).json()
            self.assertEqual(summary["logs"], [])
            self.assertEqual(summary["total"], 3)

    async def test_team_lan_http_sign_in_requires_opt_in_and_a_private_connection(self):
        self.patch(patch.object(access, "_machine_hostnames", return_value={"team.example"}))
        address = "http://team.example"
        async with self.client(address) as owner:
            self.assertEqual((await owner.get("/team")).status_code, 403)
            with patch.dict("os.environ", {"ORANGE_RUNNING_LAN_HTTP": "1"}):
                self.assertEqual((await owner.get("/team")).status_code, 200)
                self.assertEqual((await owner.get("/api/admin/usage")).status_code, 401)
                credentials = {"handle": "owner", "password": PASSWORD}
                cross_site = await owner.post("/api/team/login", json=credentials, headers={"Origin": "http://other.example"})
                self.assertEqual(cross_site.status_code, 403)
                login = await owner.post("/api/team/login", json=credentials)
                self.assertEqual(login.status_code, 200, login.text)
                self.assertIn("orange_team", login.headers["set-cookie"])
                self.assertNotIn("Secure", login.headers["set-cookie"])
                self.assertEqual((await owner.get("/admin")).status_code, 200)
                self.assertEqual((await owner.get("/api/admin/usage")).status_code, 200)
                async with self.client(address, peer="198.51.100.25") as public, self.client("http://other.example") as unknown:
                    self.assertEqual((await public.get("/team")).status_code, 403)
                    self.assertEqual((await unknown.get("/team")).status_code, 403)
            self.assertEqual((await owner.get("/admin")).status_code, 403)

    async def test_team_cloud_budget_reserves_before_dispatch_and_reconciles(self):
        self.patch(patch.object(media_providers, "validate_api_tool", return_value=SimpleNamespace(id="image", output="image", prompt_limit=1000)))
        self.patch(patch.object(media_providers.config, "ready", return_value=True))
        schedule = self.patch(patch.object(media_jobs.job_manager, "_schedule"))
        self.patch(patch.object(media_jobs, "credential", return_value="fake-provider-key"))
        self.patch(patch.object(media_jobs.job_manager, "slots", asyncio.Semaphore(2)))
        png = BytesIO()
        Image.new("RGB", (4, 4), "orange").save(png, "PNG")
        adapter = SimpleNamespace(managed_jobs=True, submit=AsyncMock(return_value=ProviderResult(
            media=[Media(png.getvalue(), "image/png")], reported_cost_micros=250_000,
        )))
        self.patch(patch.dict(media_jobs.ADAPTERS, {"openai": adapter}))

        async with self.client() as owner, self.client() as operator, self.client() as member:
            await self.login(owner)
            operator_id = await self.add_user(owner, operator, "operator", "operator")
            member_id = await self.add_user(owner, member, "member")
            request = {"tool_id": "cloud", "prompt": "private text"}
            self.assertEqual((await member.post("/api/generate", data=request)).status_code, 403)
            schedule.assert_not_called()
            self.assertEqual((await owner.put("/api/team/budgets/tools/cloud", json={"usd": "0.40"})).status_code, 200)
            self.assertEqual((await member.post("/api/generate", data=request)).status_code, 402)
            self.assertEqual((await operator.put("/api/team/budgets/workspace", json={"usd": "2"})).status_code, 403)
            self.assertEqual((await owner.put("/api/team/budgets/workspace", json={"usd": "1"})).status_code, 200)
            self.assertEqual((await operator.put(f"/api/team/budgets/members/{operator_id}", json={"usd": "1"})).status_code, 403)
            member_limit = f"/api/team/budgets/members/{member_id}"
            self.assertEqual((await operator.put(member_limit, json={"usd": "1.01"})).status_code, 400)
            self.assertEqual((await operator.put(member_limit, json={"usd": "0.60"})).status_code, 200)
            created, blocked = await asyncio.gather(*(member.post("/api/generate", data=request) for _ in range(2)))
            if created.status_code != 200:
                created, blocked = blocked, created
            self.assertEqual(created.status_code, 200, created.text)
            self.assertEqual(blocked.status_code, 402, blocked.text)
            job_id = created.json()["prompt_id"]
            schedule.assert_called_once()
            adapter.submit.assert_not_called()
            reserved = (await member.get("/api/team/spend")).json()["own"]
            self.assertEqual(reserved["reserved_micros"], 400_000)
            self.assertEqual(reserved["remaining_micros"], 200_000)

            job_args = schedule.call_args.args
            await media_jobs.job_manager._execute(media_jobs.get_job(job_args[0]), job_args[1])
            adapter.submit.assert_awaited_once()
            settled = (await member.get("/api/team/spend")).json()["own"]
            self.assertEqual(settled["reported_micros"], 250_000)
            self.assertEqual(settled["reserved_micros"], 0)
            self.assertEqual(settled["remaining_micros"], 350_000)
            self.assertEqual(settled["blocked"], 2)
            self.assertEqual(database.get_generation_record(job_id)["user_id"], member_id)
            self.assertEqual((await member.get(f"/api/output?prompt_id={job_id}")).status_code, 200)
            settings = await member.get(f"/api/team/generations/{job_id}/settings")
            self.assertEqual(settings.json(), {"prompt": "private text", "model": "image", "aspect_ratio": "1:1", "resolution": "1k",
                                               "duration": None, "had_image": False, "had_image2": False})
            self.assertEqual((await member.get(f"/api/team/generations/{job_id}/thumbnail")).status_code, 200)
            self.assertEqual((await operator.get(f"/api/media?prompt_id={job_id}")).status_code, 404)
            self.assertEqual((await operator.post(f"/api/jobs/{job_id}/retry-download")).status_code, 404)

    async def test_history_opt_out_expires_results_and_clear_preserves_only_billing(self):
        self.patch(patch.object(media_providers, "validate_api_tool", return_value=SimpleNamespace(
            id="image", output="image", prompt_limit=1000,
        )))
        self.patch(patch.object(media_providers.config, "ready", return_value=True))
        self.patch(patch.object(media_jobs, "credential", return_value="test-key"))
        self.patch(patch.object(media_jobs.job_manager, "slots", asyncio.Semaphore(2)))
        schedule = self.patch(patch.object(media_jobs.job_manager, "_schedule"))
        png = BytesIO()
        Image.new("RGB", (4, 4), "orange").save(png, "PNG")
        adapter = SimpleNamespace(managed_jobs=True, submit=AsyncMock(return_value=ProviderResult(
            media=[Media(png.getvalue(), "image/png")], reported_cost_micros=100_000,
        )))
        self.patch(patch.dict(media_jobs.ADAPTERS, {"openai": adapter}))
        budgets.set_workspace_limit(self.owner_id, 1_000_000)
        budgets.set_tool_price(self.owner_id, CLOUD_TOOL, 200_000)

        async with self.client() as owner, self.client() as member, self.client() as anonymous:
            await self.login(owner)
            member_id = await self.add_user(owner, member, "privacy-member")
            preferences = "/api/team/history/preferences"
            generations = "/api/team/generations"
            self.assertEqual((await anonymous.delete("/api/team/history")).status_code, 401)
            self.assertEqual((await member.get(preferences)).status_code, 403)
            self.assertEqual((await member.put(preferences, json={"enabled": False})).status_code, 403)
            self.assertTrue((await owner.get(preferences)).json()["enabled"])

            async def generate(client, prompt):
                response = await client.post("/api/generate", data={"tool_id": "cloud", "prompt": prompt})
                self.assertEqual(response.status_code, 200, response.text)
                job_id = response.json()["prompt_id"]
                await media_jobs.job_manager._execute(media_jobs.get_job(job_id), schedule.call_args.args[1])
                return job_id

            with access.job_db() as connection:
                connection.execute("UPDATE team_users SET save_history=0 WHERE id=?", (member_id,))
            member_saved = await generate(member, "member always saves")
            with access.job_db() as connection:
                row = connection.execute("SELECT settings,purge_at FROM generation_access WHERE id=?", (member_saved,)).fetchone()
                self.assertIsNotNone(row["settings"])
                self.assertIsNone(row["purge_at"])
            self.assertEqual((await member.delete("/api/team/history")).status_code, 403)
            await owner.put(f"/api/team/users/{member_id}/generation-deletion", json={"enabled": True})
            member_cleared = await member.delete("/api/team/history")
            self.assertEqual(member_cleared.json(), {"cleared": 1, "cleanup_pending": 0})
            self.assertIsNone(media_jobs.get_job(member_saved))
            self.assertEqual((await member.get("/api/team/spend")).json()["own"]["reported_micros"], 100_000)

            saved = await generate(owner, "saved details")
            self.assertFalse((await owner.put(preferences, json={"enabled": False})).json()["enabled"])
            temporary = await generate(owner, "opted out details")
            self.assertIsNone(database.get_generation_record(temporary))
            self.assertEqual((await owner.get(f"{generations}/{temporary}/settings")).json(), {"legacy": True})
            self.assertEqual((await owner.get("/api/media", params={"prompt_id": temporary})).status_code, 200)
            self.assertEqual([job["id"] for job in (await owner.get(generations)).json()["jobs"]], [saved])
            self.assertNotIn(temporary, (await owner.get("/api/team/activity", params={"images": True})).text)
            with access.job_db() as connection:
                row = connection.execute("SELECT settings,purge_at FROM generation_access WHERE id=?", (temporary,)).fetchone()
                self.assertIsNone(row["settings"])
                self.assertGreater(row["purge_at"], time.time())
                connection.execute("UPDATE generation_access SET purge_at=? WHERE id=?", (int(time.time()) - 1, temporary))
                access.insert_owned_generation(connection, "other-member-job", member_id, "comfy", "comfyui", "image")
            temporary_path = media_jobs.output_path(json.loads(media_jobs.get_job(temporary)["outputs"])[0]["filename"])
            self.assertEqual((await owner.get("/api/media", params={"prompt_id": temporary})).status_code, 404)
            history_privacy.sweep()
            self.assertFalse(temporary_path.exists())

            saved_path = media_jobs.output_path(json.loads(media_jobs.get_job(saved)["outputs"])[0]["filename"])
            cleared = await owner.delete("/api/team/history")
            self.assertEqual(cleared.json(), {"cleared": 1, "cleanup_pending": 0})
            self.assertFalse(saved_path.exists())
            self.assertIsNone(media_jobs.get_job(saved))
            self.assertIsNone(database.get_generation_record(saved))
            self.assertFalse((await owner.get(preferences)).json()["enabled"])
            self.assertEqual((await owner.get(generations)).json()["jobs"], [])
            self.assertEqual((await owner.get(f"{generations}/{saved}/settings")).status_code, 404)
            self.assertEqual((await member.get(generations)).json()["jobs"][0]["id"], "other-member-job")
            self.assertEqual((await owner.get("/api/team/spend")).json()["own"]["reported_micros"], 200_000)
            with access.job_db() as connection:
                self.assertIsNone(connection.execute("SELECT owner_id FROM generation_access WHERE id=?", (saved,)).fetchone()[0])

            queued = await owner.post("/api/generate", data={"tool_id": "cloud", "prompt": "clear during delivery"})
            self.assertEqual(queued.status_code, 200, queued.text)
            active = queued.json()["prompt_id"]
            self.assertEqual((await owner.delete("/api/team/history")).json()["cleanup_pending"], 1)
            await media_jobs.job_manager._execute(media_jobs.get_job(active), schedule.call_args.args[1])
            self.assertEqual((await owner.get("/api/media", params={"prompt_id": active})).status_code, 404)
            history_privacy.sweep()
            self.assertIsNone(media_jobs.get_job(active))
            self.assertEqual((await owner.get("/api/team/spend")).json()["own"]["reported_micros"], 300_000)

    async def test_ledger_serializes_workspace_reservations_and_recovers_unqueued(self):
        invite = team.invite(self.owner_id, "member", self.invite_expiry)
        ids = [team.current_user(team.accept_invitation(invite["token"], PASSWORD, handle))["id"]
               for handle in ("first", "second")]
        budgets.set_workspace_limit(self.owner_id, 500_000)
        budgets.set_tool_price(self.owner_id, CLOUD_TOOL, 300_000)

        async def reserve(index, user_id):
            job_id = f"api-{index:032x}"
            try:
                await asyncio.to_thread(budgets.reserve_cloud_job, job_id, user_id, CLOUD_TOOL, "image")
                return job_id
            except HTTPException as error:
                self.assertEqual(error.status_code, 402)
                return None

        jobs = [value for value in await asyncio.gather(*(reserve(i, user) for i, user in enumerate(ids))) if value]
        self.assertEqual(len(jobs), 1)
        report = budgets.report({"id": self.owner_id, "role": "owner"}, [])
        self.assertEqual(report["workspace"]["reserved_micros"], 300_000)
        await media_jobs.MediaJobManager().start()
        report = budgets.report({"id": self.owner_id, "role": "owner"}, [])
        self.assertEqual(report["workspace"]["remaining_micros"], 500_000)
        job_id = await reserve(3, ids[0])
        budgets.mark_dispatched(job_id)
        budgets.record_job_status(job_id, "delivery_failed", terminal=True)
        budgets.record_job_status(job_id, "processing")
        budgets.record_job_status(job_id, "completed", terminal=True)
        report = budgets.report({"id": self.owner_id, "role": "owner"}, [])
        self.assertEqual(report["workspace"]["estimated_micros"], 300_000)
        self.assertEqual(report["workspace"]["remaining_micros"], 200_000)

    async def test_operator_spend_hides_owners_and_other_operators_and_remove_user_purges_history(self):
        async with self.client() as owner, self.client() as op1, self.client() as op2, self.client() as member:
            await self.login(owner)
            op1_id = await self.add_user(owner, op1, "op-one", "operator")
            op2_id = await self.add_user(owner, op2, "op-two", "operator")
            member_id = await self.add_user(owner, member, "del-member")
            budgets.set_workspace_limit(self.owner_id, 5_000_000)
            budgets.set_member_limit(self.owner_id, member_id, 1_000_000)

            op_spend = (await op1.get("/api/team/spend")).json()
            member_ids = {item["id"] for item in op_spend["members"]}
            self.assertEqual(member_ids, {op1_id, member_id})
            self.assertNotIn(self.owner_id, member_ids)
            self.assertNotIn(op2_id, member_ids)

            with access.job_db() as connection:
                access.insert_owned_generation(connection, "member-gen", member_id, "comfy", "comfyui", "image",
                                               settings={"prompt": "secret"})
            team.remove_user(self.owner_id, member_id)
            with access.job_db() as connection:
                self.assertIsNone(connection.execute("SELECT 1 FROM generation_access WHERE id='member-gen'").fetchone())
                self.assertIsNone(connection.execute("SELECT 1 FROM team_member_budgets WHERE user_id=?", (member_id,)).fetchone())

    async def test_open_status_stream_stops_when_the_session_is_revoked(self):
        token = team.login("owner", PASSWORD)
        request = SimpleNamespace(url=SimpleNamespace(scheme="http"), cookies={team.SESSION_COOKIE: token})
        closed = asyncio.Event()

        async def job_events():
            try:
                yield "first update"
                await asyncio.Event().wait()
            finally:
                closed.set()

        with patch.object(team, "STREAM_SESSION_CHECK_SECONDS", 0.02):
            stream = team.guard_events(request, job_events())
            self.assertEqual(await anext(stream), "first update")
            team.logout(token)
            with self.assertRaises(StopAsyncIteration):
                await asyncio.wait_for(anext(stream), timeout=1)
            self.assertTrue(closed.is_set())

    def test_provider_cost_ingestion_ignores_unrecognized_fields(self):
        payload = {"data": [{"b64_json": "aGVsbG8="}], "usage": {"cost": 0.01234512, "total_tokens": 1, "other": "private"}}
        result = raster_result(payload)
        self.assertEqual(result.reported_cost_micros, 12_346)
        self.assertEqual(result.usage, {"total_tokens": 1})
