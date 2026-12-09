from io import BytesIO
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.api.outputs import describe_outputs, read_media
from app.core import access, analytics, budgets, comfy_archive, database, history_privacy, oidc, team, team_directory, team_tools
from app.core.config import get_tool_settings, load_config
from app.core.rate_limit import SlidingWindowRateLimiter

router = APIRouter(prefix="/api/team")
_AUTH_LIMIT = SlidingWindowRateLimiter()
Role = Literal["owner", "operator", "member"]


class SignIn(BaseModel):
    handle: str = Field(max_length=64)
    password: str = Field(max_length=256)


class PasswordConfirmation(BaseModel):
    password: str = Field(max_length=256)


class NewUser(SignIn):
    role: Role = "member"


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expires: int = Field(strict=True, gt=0, le=253402300799)
    role: Role = "member"
    oidc_only: bool = Field(default=False, strict=True)


class InvitationRecipient(BaseModel):
    token: str = Field(max_length=100)
    handle: str | None = Field(default=None, max_length=64)


class AcceptInvitation(InvitationRecipient):
    password: str = Field(max_length=256)


class UserChange(BaseModel):
    role: Role | None = None
    enabled: bool | None = None
    reset: bool = False


class Amount(BaseModel):
    usd: str | None = Field(max_length=32)


class Availability(BaseModel):
    enabled: bool


class BackendStorage(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    save: bool


class GroupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    restricted: bool
    tool_ids: set[str]


class UserToolSettings(BaseModel):
    overrides: dict[str, Literal["allow", "deny"]]


class AccountFilters(BaseModel):
    query: str = Field(default="", max_length=64)
    team: str = Field(default="", max_length=64)
    role: Role | None = None
    status: Literal["active", "disabled", "pending"] | None = None
    sort: Literal["user", "role", "status", "team", "date", "generations"] = "user"
    descending: bool = False
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    selection: bool = False


class MembershipChange(BaseModel):
    action: Literal["add", "remove", "move"]
    team_id: str
    user_ids: set[str] = Field(min_length=1)
    source_team_id: str | None = None


def _require_team():
    if not access.is_team():
        raise HTTPException(404, "Team mode is unavailable.")


def _limit_auth(request):
    peer = request.client.host if request.client else "unknown"
    if not _AUTH_LIMIT.allow(f"peer:{peer}", 15) or not _AUTH_LIMIT.allow("all", 100):
        raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.")


def _set_session(request, response, token):
    team.logout(team.session_token(request))
    response.set_cookie(team.session_cookie(request), token, max_age=team.SESSION_MAX_AGE, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")
    user = team.current_user(token, touch=False)
    return {"status": "ok", "role": user["role"] if user else None}


def _micros(amount):
    try:
        return budgets.usd_micros(amount.usd) if amount.usd is not None else None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


def _catalog(connection):
    hidden = team_tools.hidden_tools(connection)
    return [{"id": tool["id"], "name": tool.get("name") or tool["id"], "provider": tool.get("provider", "comfyui"),
             "enabled": tool["id"] not in hidden}
            for tool in load_config().get("tools", [])]


def _validate_tools(tool_ids):
    if set(tool_ids) - {tool["id"] for tool in load_config().get("tools", [])}:
        raise HTTPException(400, "One or more selected tools are no longer configured.")


@router.get("/session")
def session(request: Request):
    _require_team()
    return {"user": getattr(request.state, "team_user", None)}


@router.post("/login")
def login(payload: SignIn, request: Request, response: Response):
    _require_team()
    _limit_auth(request)
    return _set_session(request, response, team.login(payload.handle, payload.password))


def _oidc_config(request):
    _require_team()
    config = oidc.config_for(request)
    if not config:
        raise HTTPException(404, "Organization sign-in is unavailable at this address.")
    return config


def _oidc_cookie(response, browser):
    response.set_cookie(oidc.BROWSER_COOKIE, browser, max_age=oidc.FLOW_SECONDS, httponly=True,
                        secure=True, samesite="lax")
    response.headers["Referrer-Policy"] = "no-referrer"


@router.get("/oidc/status")
def oidc_status(request: Request):
    _require_team()
    config = oidc.config_for(request)
    user = getattr(request.state, "team_user", None)
    status = {"enabled": bool(config), "linked": bool(config and user and oidc.linked(config.issuer, user["id"]))}
    if config and user:
        with access.job_db() as connection:
            status["password_available"] = team.has_password(connection, user["id"])
    return status


@router.get("/oidc/start")
async def oidc_login(request: Request):
    config = _oidc_config(request)
    _limit_auth(request)
    try:
        url, browser = await oidc.start(config)
    except HTTPException:
        return RedirectResponse("/team?oidc=unavailable", status_code=303, headers={"Referrer-Policy": "no-referrer"})
    response = RedirectResponse(url, status_code=303)
    _oidc_cookie(response, browser)
    return response


@router.post("/oidc/invite")
async def oidc_invite(payload: InvitationRecipient, request: Request, response: Response):
    config = _oidc_config(request)
    _limit_auth(request)
    invitation = await run_in_threadpool(team.prepare_invitation, payload.token, payload.handle, via_oidc=True)
    url, browser = await oidc.start(config, invitation=invitation)
    _oidc_cookie(response, browser)
    return {"authorization_url": url}


@router.post("/oidc/link")
async def oidc_link(payload: PasswordConfirmation, request: Request, response: Response):
    config = _oidc_config(request)
    user = team.request_user(request)
    _limit_auth(request)
    await run_in_threadpool(team.confirm_password, user["id"], payload.password)
    url, browser = await oidc.start(config, user_id=user["id"], session_token=team.session_token(request))
    _oidc_cookie(response, browser)
    return {"authorization_url": url}


@router.post("/oidc/unlink")
def oidc_unlink(payload: PasswordConfirmation, request: Request, response: Response):
    config = _oidc_config(request)
    user = team.request_user(request)
    _limit_auth(request)
    team.confirm_password(user["id"], payload.password)
    token = oidc.unlink(config.issuer, user["id"], team.session_token(request))
    _set_session(request, response, token)
    return {"linked": False}


@router.get("/oidc/callback")
async def oidc_callback(request: Request):
    config = _oidc_config(request)
    query = request.query_params
    flow = await run_in_threadpool(oidc.take_flow, config, query.get("state"), request.cookies.get(oidc.BROWSER_COOKIE))
    token = None
    result = "failed"
    if flow:
        inviting = bool(flow["invite_digest"])
        linking = bool(flow["user_id"])
        if inviting:
            result = "invite-failed"
        elif linking:
            result = "link-failed"
        code = query.get("code", "")
        if "error" not in query and 0 < len(code) <= 4096 and query.get("iss", config.issuer) == config.issuer:
            try:
                subject = await oidc.exchange(config, flow, code)
                token = await run_in_threadpool(oidc.complete, config.issuer, subject, flow)
                result = "signed-in" if token else "linked"
            except oidc.IdentityInUse:
                result = "invite-linked"
            except HTTPException as exc:
                if not inviting and not linking and exc.status_code == 403:
                    result = "link-required"
                elif not inviting and not linking and exc.status_code == 502:
                    result = "unavailable"
    response = RedirectResponse(f"/team?oidc={result}", status_code=303, headers={"Referrer-Policy": "no-referrer"})
    if flow:
        response.delete_cookie(oidc.BROWSER_COOKIE, secure=True, httponly=True, samesite="lax")
    if token:
        await run_in_threadpool(_set_session, request, response, token)
    return response


@router.post("/logout")
def logout(request: Request, response: Response):
    _require_team()
    team.logout(team.session_token(request))
    response.delete_cookie(team.session_cookie(request), secure=request.url.scheme == "https", httponly=True, samesite="strict")
    return {"status": "ok"}


@router.post("/accept-invitation")
def accept_invitation(payload: AcceptInvitation, request: Request, response: Response):
    _require_team()
    _limit_auth(request)
    return _set_session(request, response, team.accept_invitation(payload.token, payload.password, payload.handle))


@router.post("/invitations", status_code=201)
def invite(payload: Invitation, request: Request):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    if payload.oidc_only:
        _oidc_config(request)
    return team.invite(user["id"], payload.role, payload.expires, oidc_only=payload.oidc_only)


@router.post("/users", status_code=201)
def create_user(payload: NewUser, request: Request):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    return team.create_user(user["id"], payload.handle, payload.password, payload.role)


@router.get("/accounts")
def list_accounts(request: Request, filters: AccountFilters = Depends()):
    _require_team()
    roles = ("owner",) if filters.selection else ("owner", "operator")
    actor = team.request_user(request, *roles)
    with access.job_db() as connection:
        connection.execute("BEGIN")
        team.require_active(connection, actor["id"], *roles)
        return team_directory.find_accounts(connection, filters)


@router.put("/memberships")
def update_memberships(payload: MembershipChange, request: Request):
    _require_team()
    actor = team.request_user(request, "owner")
    updated = team_tools.change_memberships(actor["id"], payload.action, payload.team_id, payload.user_ids, payload.source_team_id)
    return {"updated": updated}


@router.get("/users/{user_id}")
def user_details(user_id: str, request: Request):
    _require_team()
    actor = team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        connection.execute("BEGIN")
        staff = team.require_active(connection, actor["id"], "owner", "operator")
        user = team.get_user(connection, user_id)
        if not user:
            raise HTTPException(404, "Team user was not found.")
        owner = staff["role"] == "owner"
        can_manage = owner or user["role"] == "member"
        if not can_manage and user_id != staff["id"]:
            raise HTTPException(403, "Operators can view Member accounts and their own account.")
        protected = team.is_last_active_owner(connection, user)
        month = budgets.month_key()
        usage, limit = budgets.account_usage(connection, month, user_id)
        fields = ("tool_id", "provider", "created", "output_type", "status")
        jobs = [{key: job[key] for key in fields} for job in team.history(connection, user_id)]
        catalog = _catalog(connection)
        available = team_tools.available_tools(connection, user_id, {tool["id"] for tool in catalog})
        overrides = team_tools.user_overrides(connection, user_id)
        for tool in catalog:
            tool["available"] = tool["id"] in available
            grant = overrides.get(tool["id"])
            tool["override"] = "inherit" if grant is None else "allow" if grant else "deny"
        return {"user": dict(user), "month": month, "usage": usage, "configured_limit_micros": limit, "jobs": jobs,
                "teams": team_tools.user_groups(connection, user_id), "tools": catalog, "can_edit_tools": owner,
                "generation_deletion": {"enabled": team.generation_deletion_allowed(connection, user_id), "can_manage": can_manage},
                "permissions": {"budget": can_manage, "role": owner and not protected, "enable": owner and not protected,
                                "reset": can_manage and bool(user["enabled"]) and not protected,
                                "remove": can_manage and not protected}}


@router.put("/users/{user_id}/tools")
def set_user_tools(user_id: str, payload: UserToolSettings, request: Request):
    _require_team()
    actor = team.request_user(request, "owner")
    _validate_tools(payload.overrides)
    team_tools.set_user_overrides(actor["id"], user_id, {key: value == "allow" for key, value in payload.overrides.items()})
    return {"status": "ok"}


@router.put("/users/{user_id}/generation-deletion")
def update_generation_deletion(user_id: str, payload: Availability, request: Request):
    _require_team()
    actor = team.request_user(request, "owner", "operator")
    team.set_generation_deletion(actor["id"], user_id, payload.enabled)
    return {"enabled": payload.enabled}


@router.patch("/users/{user_id}")
def change_user(user_id: str, payload: UserChange, request: Request):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    invite = team.change_user(user["id"], user_id, role=payload.role, enabled=payload.enabled, reset=payload.reset,
                              oidc_available=bool(oidc.config_for(request)))
    return {"invitation": invite}


@router.delete("/users/{user_id}", status_code=204)
def remove_user(user_id: str, request: Request):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    team.remove_user(user["id"], user_id)
    return Response(status_code=204)


@router.get("/generations")
def generations(request: Request, page: int | None = Query(None, ge=1), page_size: int = Query(24, ge=1, le=100),
                tool: str = Query("", max_length=120), output_type: Literal["", "image", "video", "audio", "text"] = "",
                status: Literal["", "completed", "active", "failed"] = "", period: Literal["", "week", "month"] = "",
                order: Literal["newest", "oldest"] = "newest"):
    _require_team()
    user = team.request_user(request)
    with access.job_db() as connection:
        if page is None:
            return {"jobs": team.history(connection, user["id"])}
        connection.execute("BEGIN")
        result = team.history_page(connection, user["id"], page=page, page_size=page_size, tool=tool,
                                   output_type=output_type, status=status, period=period, order=order)
    return _name_history_tools(result)


@router.get("/gallery/generations")
def gallery_generations(request: Request, page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=100),
                        person: str = Query("", max_length=64), tool: str = Query("", max_length=120),
                        output_type: Literal["", "image", "video", "audio", "text"] = "",
                        status: Literal["", "completed", "active", "failed"] = "",
                        period: Literal["", "week", "month"] = "", order: Literal["newest", "oldest"] = "newest"):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        connection.execute("BEGIN")
        result = team.history_page(connection, user["id"], page=page, page_size=page_size, tool=tool,
                                   output_type=output_type, status=status, period=period, order=order,
                                   gallery=True, person=person)
    return _name_history_tools(result)


def _name_history_tools(result):
    names = {entry["id"]: entry.get("name") or entry["id"] for entry in load_config().get("tools", [])}
    result["tools"] = [{"id": tool_id, "name": names.get(tool_id, tool_id)} for tool_id in result["tools"]]
    return result


@router.get("/generations/{job_id}/settings")
def generation_settings(job_id: str, request: Request, response: Response):
    _require_team()
    user = team.request_user(request)
    record = access.authorize_generation(request, job_id)
    response.headers["Cache-Control"] = "no-store"
    if record["purge_at"] is not None:
        return {"legacy": True}
    if record["settings"]:
        return json.loads(record["settings"])
    if record["provider"] == "comfyui":
        usage = database.get_generation_record(record["prompt_id"])
        if usage and usage["user_id"] == user["id"]:
            return {"prompt": usage["prompt"], "legacy": True}
    return {"legacy": True}


@router.delete("/generations/{job_id}")
def delete_own_generation(job_id: str, request: Request):
    _require_team()
    return history_privacy.delete_generation(team.request_user(request)["id"], job_id)


@router.get("/history/preferences")
def own_history_preferences(request: Request):
    _require_team()
    return history_privacy.preferences(team.request_user(request, "owner")["id"])


@router.get("/storage")
def storage(request: Request):
    _require_team()
    team.request_user(request, "owner")
    return comfy_archive.storage_report()


@router.put("/storage/backend")
def save_backend_storage(payload: BackendStorage, request: Request):
    _require_team()
    team.request_user(request, "owner")
    if not comfy_archive.set_backend_policy(payload.url, payload.save):
        raise HTTPException(404, "This ComfyUI backend is no longer configured.")
    return {"saved": payload.save}


@router.put("/history/preferences")
def update_history_preferences(payload: Availability, request: Request):
    _require_team()
    return history_privacy.preferences(team.request_user(request, "owner")["id"], payload.enabled)


@router.delete("/history")
def clear_own_history(request: Request):
    _require_team()
    return history_privacy.clear(team.request_user(request)["id"])


def _image_thumbnail(source):
    try:
        with Image.open(source) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("Image exceeds the thumbnail size limit.")
            image.thumbnail((256, 256))
            thumbnail = ImageOps.exif_transpose(image).convert("RGBA")
            buffer = BytesIO()
            thumbnail.save(buffer, "WEBP", quality=78)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(404, "Thumbnail is unavailable.") from None
    return Response(buffer.getvalue(), media_type="image/webp", headers={"Cache-Control": "no-store"})


@router.get("/generations/{job_id}/thumbnail")
async def generation_thumbnail(job_id: str, request: Request):
    _require_team()
    record = await run_in_threadpool(access.authorize_generation, request, job_id)
    return await _generation_thumbnail(job_id, record)


async def _generation_thumbnail(job_id, record):
    if record["status"] != "completed" or record["output_type"] != "image":
        raise HTTPException(404, "Thumbnail is unavailable.")
    response = await read_media(job_id, "image", 0, record)
    source = response.path if isinstance(response, FileResponse) else BytesIO(response.body)
    return await run_in_threadpool(_image_thumbnail, source)


@router.get("/account")
def own_account(request: Request):
    _require_team()
    user = team.request_user(request)
    with access.job_db() as connection:
        return {"teams": team_tools.user_groups(connection, user["id"])}


@router.get("/activity")
def activity(request: Request, images: bool = False, query: str = Query("", max_length=64),
             page: int = Query(1, ge=1, le=100_000_000), period: str = "all"):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        if not images:
            return analytics.team_activity(connection, user["id"], query=query, period=period, page=page)
        connection.execute("BEGIN")
        return team.staff_gallery(connection, user["id"], query=query, page=page)


@router.get("/gallery/outputs")
async def gallery_outputs(prompt_id: str, request: Request):
    record = await run_in_threadpool(_gallery_record, request, prompt_id)
    return await describe_outputs(prompt_id, "image", record)


@router.get("/gallery/output")
async def gallery_output(prompt_id: str, request: Request, index: int = Query(0, ge=0)):
    record = await run_in_threadpool(_gallery_record, request, prompt_id)
    return await read_media(prompt_id, "image", index, record)


@router.get("/gallery/thumbnail")
async def gallery_thumbnail(prompt_id: str, request: Request):
    record = await run_in_threadpool(_gallery_record, request, prompt_id)
    return await _generation_thumbnail(prompt_id, record)


def _gallery_record(request, prompt_id):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        connection.execute("BEGIN")
        return team.staff_gallery_image(connection, user["id"], prompt_id)


@router.get("/spend")
def spend(request: Request, include_members: bool = True):
    _require_team()
    user = team.request_user(request)
    tools = load_config().get("tools", []) if user["role"] == "owner" else []
    return budgets.report(user, tools, include_members=include_members)


@router.put("/budgets/workspace")
def workspace_budget(payload: Amount, request: Request):
    _require_team()
    user = team.request_user(request, "owner")
    micros = _micros(payload)
    if micros is None:
        raise HTTPException(400, "Set a workspace budget in USD. Use zero to pause paid generation.")
    budgets.set_workspace_limit(user["id"], micros)
    return {"status": "ok"}


@router.put("/budgets/members/{user_id}")
def member_budget(user_id: str, payload: Amount, request: Request):
    _require_team()
    user = team.request_user(request, "owner", "operator")
    budgets.set_member_limit(user["id"], user_id, _micros(payload))
    return {"status": "ok"}


@router.put("/budgets/tools/{tool_id}")
def tool_price(tool_id: str, payload: Amount, request: Request):
    _require_team()
    user = team.request_user(request, "owner")
    tool = get_tool_settings(tool_id)
    if not tool or tool.get("provider", "comfyui") == "comfyui":
        raise HTTPException(404, "Cloud generation tool was not found.")
    budgets.set_tool_price(user["id"], tool, _micros(payload))
    return {"status": "ok"}


@router.get("/tools")
def list_tools(request: Request):
    _require_team()
    team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        return {"tools": _catalog(connection)}


@router.put("/tools/{tool_id}")
def set_tool_availability(tool_id: str, payload: Availability, request: Request):
    _require_team()
    user = team.request_user(request, "owner")
    if not get_tool_settings(tool_id):
        raise HTTPException(404, "Generation tool was not found.")
    team_tools.set_tool_enabled(user["id"], tool_id, payload.enabled)
    return {"status": "ok"}


@router.get("/groups")
def list_groups(request: Request):
    _require_team()
    actor = team.request_user(request, "owner", "operator")
    with access.job_db() as connection:
        connection.execute("BEGIN")
        user = team.require_active(connection, actor["id"], "owner", "operator")
        owner = user["role"] == "owner"
        return {"groups": team_tools.list_groups(connection, editable=owner), "tools": _catalog(connection) if owner else []}


def _save_group(request, group_id, payload):
    _require_team()
    user = team.request_user(request, "owner")
    if payload.restricted:
        _validate_tools(payload.tool_ids)
    return team_tools.save_group(user["id"], group_id, payload.name, payload.restricted, payload.tool_ids)


@router.post("/groups", status_code=201)
def create_group(payload: GroupSettings, request: Request):
    return _save_group(request, None, payload)


@router.put("/groups/{group_id}")
def change_group(group_id: str, payload: GroupSettings, request: Request):
    return _save_group(request, group_id, payload)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: str, request: Request):
    _require_team()
    user = team.request_user(request, "owner")
    team_tools.remove_group(user["id"], group_id)
    return Response(status_code=204)
