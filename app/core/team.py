import asyncio
import hashlib
import re
import secrets
import time
import uuid
from functools import lru_cache
from threading import BoundedSemaphore
from typing import NamedTuple

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.core import access

SESSION_COOKIE = "orange_team"
SESSION_MAX_AGE = 12 * 3600
SESSION_IDLE = 3600
INVITE_MAX_AGE = 24 * 3600
MEMBER_INVITE_PREFIX = "member."
SHARED_INVITE_PREFIX = "team."
OIDC_INVITE_PREFIX = "oidc."
OIDC_ACCOUNT_INVITE_PREFIX = "oidc-account."
STREAM_SESSION_CHECK_SECONDS = 5
ROLES = {"owner", "operator", "member"}
_HANDLE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_PASSWORDS = PasswordHasher()
_HASH_SLOTS = BoundedSemaphore(4)
_INVITE_TABLES = {"": "team_invitations", MEMBER_INVITE_PREFIX: "team_member_invites",
                  SHARED_INVITE_PREFIX: "team_shared_invites", OIDC_INVITE_PREFIX: "team_shared_invites",
                  OIDC_ACCOUNT_INVITE_PREFIX: "team_invitations"}
_OIDC_INVITE_PREFIXES = {OIDC_INVITE_PREFIX, OIDC_ACCOUNT_INVITE_PREFIX}


class Invitation(NamedTuple):
    prefix: str
    digest: str
    handle: str | None


def accepted_account_sql(alias="team_users"):
    return f"({alias}.password_hash IS NOT NULL OR EXISTS (SELECT 1 FROM team_oidc_identities WHERE user_id={alias}.id))"


_USER_FIELDS = f"id, handle, role, enabled, created_at, {accepted_account_sql()} AS accepted"


def init_team():
    access.init_job_access()
    with access.job_db() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS team_users (
                id TEXT PRIMARY KEY, handle TEXT NOT NULL UNIQUE, password_hash TEXT,
                role TEXT NOT NULL CHECK(role IN ('owner', 'operator', 'member')),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)), created_at INTEGER
            );
            CREATE TABLE IF NOT EXISTS team_sessions (
                digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES team_users(id),
                expires INTEGER NOT NULL, last_seen INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_team_sessions_user ON team_sessions(user_id);
            CREATE TABLE IF NOT EXISTS team_oidc_identities (
                issuer TEXT NOT NULL, subject TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES team_users(id),
                PRIMARY KEY(issuer, subject), UNIQUE(issuer, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_team_oidc_user ON team_oidc_identities(user_id);
            CREATE TABLE IF NOT EXISTS team_oidc_flows (
                state_digest TEXT PRIMARY KEY, browser_digest TEXT NOT NULL, nonce TEXT NOT NULL,
                verifier TEXT NOT NULL, issuer TEXT NOT NULL, client_id TEXT NOT NULL, expires INTEGER NOT NULL,
                session_digest TEXT, user_id TEXT REFERENCES team_users(id)
            );
            CREATE INDEX IF NOT EXISTS idx_team_oidc_expires ON team_oidc_flows(expires);
            CREATE TABLE IF NOT EXISTS team_invitations (
                digest TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE REFERENCES team_users(id),
                expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS team_member_invites (
                digest TEXT PRIMARY KEY, expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS team_shared_invites (
                digest TEXT PRIMARY KEY, expires INTEGER NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('owner', 'operator', 'member'))
            );
            CREATE TABLE IF NOT EXISTS team_hidden_tools (tool_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS team_groups (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
                restricted INTEGER NOT NULL CHECK(restricted IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS team_group_members (
                group_id TEXT NOT NULL REFERENCES team_groups(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL REFERENCES team_users(id), PRIMARY KEY(group_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_team_group_member ON team_group_members(user_id);
            CREATE TABLE IF NOT EXISTS team_group_tools (
                group_id TEXT NOT NULL REFERENCES team_groups(id) ON DELETE CASCADE,
                tool_id TEXT NOT NULL, PRIMARY KEY(group_id, tool_id)
            );
            CREATE TABLE IF NOT EXISTS team_user_tools (
                user_id TEXT NOT NULL REFERENCES team_users(id),
                tool_id TEXT NOT NULL, allowed INTEGER NOT NULL CHECK(allowed IN (0, 1)), PRIMARY KEY(user_id, tool_id)
            );
        """)
        connection.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(team_users)")}
        if "removed" not in columns:
            connection.execute("ALTER TABLE team_users ADD COLUMN removed INTEGER NOT NULL DEFAULT 0 CHECK(removed IN (0, 1))")
        if "created_at" not in columns:
            connection.execute("ALTER TABLE team_users ADD COLUMN created_at INTEGER")
        if "save_history" not in columns:
            connection.execute("ALTER TABLE team_users ADD COLUMN save_history INTEGER NOT NULL DEFAULT 1 CHECK(save_history IN (0, 1))")
        if "can_delete_generations" not in columns:
            connection.execute("ALTER TABLE team_users ADD COLUMN can_delete_generations INTEGER NOT NULL DEFAULT 0 CHECK(can_delete_generations IN (0, 1))")
        if "oidc_only" not in columns:
            connection.execute("ALTER TABLE team_users ADD COLUMN oidc_only INTEGER NOT NULL DEFAULT 0 CHECK(oidc_only IN (0, 1))")
        flow_columns = {row["name"] for row in connection.execute("PRAGMA table_info(team_oidc_flows)")}
        for column in ("invite_prefix", "invite_digest", "invite_handle"):
            if column not in flow_columns:
                connection.execute(f"ALTER TABLE team_oidc_flows ADD COLUMN {column} TEXT")


def normalize_handle(handle):
    value = handle.strip().lower()
    if not _HANDLE.fullmatch(value):
        raise HTTPException(400, "Use a username with 3–64 letters, digits, periods, underscores, or hyphens. Start with a letter or digit.")
    return value


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def validate_password(password):
    if not 12 <= len(password) <= 256:
        raise HTTPException(400, "Use a password between 12 and 256 characters.")


def _password_hash(password):
    validate_password(password)
    with _HASH_SLOTS:
        return _PASSWORDS.hash(password)


@lru_cache(maxsize=1)
def _dummy_hash():
    return _password_hash(secrets.token_urlsafe(32))


def _owner_count(connection):
    return connection.execute(f"""SELECT COUNT(*) FROM team_users
        WHERE role='owner' AND enabled=1 AND {accepted_account_sql()}""").fetchone()[0]


def is_last_active_owner(connection, user):
    return bool(user["role"] == "owner" and user["enabled"] and user["accepted"] and _owner_count(connection) == 1)


def has_active_owner():
    if not access.JOB_ACCESS_PATH.is_file():
        return False
    with access.job_db() as connection:
        schema = {row[0] for row in connection.execute("""SELECT name FROM sqlite_master WHERE type='table'
            AND name IN ('team_users', 'team_oidc_identities')""")}
        if "team_oidc_identities" in schema:
            return bool(_owner_count(connection))
        return bool("team_users" in schema and connection.execute("""SELECT 1 FROM team_users
            WHERE role='owner' AND enabled=1 AND password_hash IS NOT NULL LIMIT 1""").fetchone())


def bootstrap_owner(handle, password, *, recover=False):
    handle = normalize_handle(handle)
    password_hash = _password_hash(password)
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if recover:
            owner = connection.execute("SELECT id FROM team_users WHERE handle=? AND role='owner'", (handle,)).fetchone()
            if not owner:
                raise HTTPException(404, "That Team owner does not exist.")
            connection.execute("UPDATE team_users SET password_hash=?, enabled=1, oidc_only=0 WHERE id=?", (password_hash, owner["id"]))
            _revoke_user(connection, owner["id"])
        else:
            if _owner_count(connection):
                raise HTTPException(409, "A Team owner already exists. Sign in to invite users or use host recovery.")
            _insert_user(connection, handle, password_hash, "owner")


def _insert_user(connection, handle, password_hash, role):
    if connection.execute("SELECT 1 FROM team_users WHERE handle=?", (handle,)).fetchone():
        raise HTTPException(409, "That username is already in use.")
    user_id = uuid.uuid4().hex
    connection.execute("INSERT INTO team_users (id, handle, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                       (user_id, handle, password_hash, role, int(time.time())))
    return user_id


def _revoke_user(connection, user_id):
    connection.execute("DELETE FROM team_sessions WHERE user_id=?", (user_id,))
    connection.execute("DELETE FROM team_invitations WHERE user_id=?", (user_id,))
    connection.execute("DELETE FROM team_oidc_flows WHERE user_id=?", (user_id,))


def get_user(connection, user_id):
    return connection.execute(f"SELECT {_USER_FIELDS}, oidc_only FROM team_users WHERE id=? AND removed=0", (user_id,)).fetchone()


def require_active(connection, user_id, *roles):
    row = get_user(connection, user_id)
    if not row or not row["enabled"] or not row["accepted"]:
        raise HTTPException(401, "Sign in to continue.")
    if roles and row["role"] not in roles:
        raise HTTPException(403, "Your role does not have access to this action.")
    return row


def generation_deletion_allowed(connection, user_id):
    row = connection.execute("SELECT can_delete_generations FROM team_users WHERE id=? AND removed=0", (user_id,)).fetchone()
    return bool(row and row[0])


def set_generation_deletion(actor_id, user_id, enabled):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        actor = require_active(connection, actor_id, "owner", "operator")
        target = get_user(connection, user_id)
        if target is None:
            raise HTTPException(404, "Team user was not found.")
        if actor["role"] == "operator" and target["role"] != "member":
            raise HTTPException(403, "Operators can only change this permission for Members.")
        connection.execute("UPDATE team_users SET can_delete_generations=? WHERE id=?", (enabled, user_id))


def _new_session(connection, user_id):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    connection.execute("DELETE FROM team_sessions WHERE expires<=? OR last_seen<=?", (now, now - SESSION_IDLE))
    connection.execute("INSERT INTO team_sessions (digest, user_id, expires, last_seen) VALUES (?, ?, ?, ?)",
                       (_digest(token), user_id, now + SESSION_MAX_AGE, now))
    return token


def login(handle, password):
    with access.job_db() as connection:
        user = connection.execute("SELECT * FROM team_users WHERE handle=?", (handle.strip().lower(),)).fetchone()
    password_hash = user["password_hash"] if user and user["password_hash"] else _dummy_hash()
    try:
        with _HASH_SLOTS:
            _PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        raise HTTPException(401, "The username or password is incorrect.") from None
    if not user or not user["enabled"] or not user["password_hash"]:
        raise HTTPException(401, "The username or password is incorrect.")
    replacement = _password_hash(password) if _PASSWORDS.check_needs_rehash(password_hash) else password_hash
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        updated = connection.execute("UPDATE team_users SET password_hash=? WHERE id=? AND enabled=1 AND password_hash=?",
                                     (replacement, user["id"], password_hash))
        if not updated.rowcount:
            raise HTTPException(401, "The username or password is incorrect.")
        return _new_session(connection, user["id"])


def has_password(connection, user_id):
    return connection.execute("SELECT 1 FROM team_users WHERE id=? AND password_hash IS NOT NULL", (user_id,)).fetchone() is not None


def confirm_password(user_id, password):
    with access.job_db() as connection:
        require_active(connection, user_id)
        password_hash = connection.execute("SELECT password_hash FROM team_users WHERE id=?", (user_id,)).fetchone()[0]
    if password_hash is None:
        raise HTTPException(403, "This account uses organization sign-in.")
    try:
        with _HASH_SLOTS:
            _PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        raise HTTPException(403, "The password is incorrect.") from None


def current_user(token, *, touch=True):
    if not token or not _TOKEN.fullmatch(token):
        return None
    now = int(time.time())
    digest = _digest(token)
    with access.job_db() as connection:
        row = connection.execute(f"""SELECT u.id, u.handle, u.role, s.last_seen FROM team_sessions s
            JOIN team_users u ON u.id=s.user_id
            WHERE s.digest=? AND s.expires>? AND s.last_seen>? AND u.enabled=1 AND {accepted_account_sql('u')}""",
            (digest, now, now - SESSION_IDLE),
        ).fetchone()
        if row is None:
            return None
        if touch and now - row["last_seen"] >= 60:
            connection.execute("UPDATE team_sessions SET last_seen=? WHERE digest=? AND last_seen<?", (now, digest, now))
        return {key: row[key] for key in ("id", "handle", "role")}


def logout(token):
    if token and _TOKEN.fullmatch(token):
        with access.job_db() as connection:
            connection.execute("DELETE FROM team_sessions WHERE digest=?", (_digest(token),))


def session_cookie(request):
    return f"__Host-{SESSION_COOKIE}" if request.url.scheme == "https" else SESSION_COOKIE


def session_token(request):
    return request.cookies.get(session_cookie(request))


def request_user(request, *roles):
    user = getattr(request.state, "team_user", None) if request else None
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    if roles and user["role"] not in roles:
        raise HTTPException(403, "Your role does not have access to this action.")
    return user


async def guard_events(request, events):
    token = session_token(request)
    next_check = 0.0
    event = asyncio.create_task(anext(events))
    try:
        while True:
            done, _ = await asyncio.wait((event,), timeout=STREAM_SESSION_CHECK_SECONDS)
            now = time.monotonic()
            if now >= next_check:
                if not await run_in_threadpool(current_user, token, touch=False):
                    return
                next_check = now + STREAM_SESSION_CHECK_SECONDS
            if done:
                yield event.result()
                event = asyncio.create_task(anext(events))
    except StopAsyncIteration:
        return
    finally:
        if not event.done():
            event.cancel()
        await asyncio.gather(event, return_exceptions=True)
        await events.aclose()


def _create_invitation(connection, user_id, *, oidc_only=False):
    token = (OIDC_ACCOUNT_INVITE_PREFIX if oidc_only else "") + secrets.token_urlsafe(32)
    expires = int(time.time()) + INVITE_MAX_AGE
    connection.execute("INSERT INTO team_invitations (digest, user_id, expires) VALUES (?, ?, ?)",
                       (_digest(token), user_id, expires))
    return {"token": token, "expires": expires}


def _require_user_creator(connection, actor, role):
    if role not in ROLES:
        raise HTTPException(400, "Choose a valid Team role.")
    user = require_active(connection, actor, "owner", "operator")
    if user["role"] == "operator" and role != "member":
        raise HTTPException(403, "Operators can only create Member accounts.")


def create_user(actor, handle, password, role):
    handle = normalize_handle(handle)
    with access.job_db() as connection:
        _require_user_creator(connection, actor, role)
    password_hash = _password_hash(password)
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_user_creator(connection, actor, role)
        user_id = _insert_user(connection, handle, password_hash, role)
        return {"id": user_id, "handle": handle, "role": role}


def invite(actor, role, expires, *, oidc_only=False):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_user_creator(connection, actor, role)
        now = int(time.time())
        if expires <= now:
            raise HTTPException(400, "Choose an expiration time in the future.")
        token = (OIDC_INVITE_PREFIX if oidc_only else SHARED_INVITE_PREFIX) + secrets.token_urlsafe(32)
        connection.execute("DELETE FROM team_shared_invites WHERE expires<=?", (now,))
        connection.execute("INSERT INTO team_shared_invites (digest, expires, role) VALUES (?, ?, ?)",
                           (_digest(token), expires, role))
        return {"token": token, "expires": expires}


def prepare_invitation(token, handle, *, via_oidc=False):
    prefix, separator, secret = token.rpartition(".")
    prefix += separator
    table = _INVITE_TABLES.get(prefix)
    if table is None or not _TOKEN.fullmatch(secret):
        raise HTTPException(400, "This invitation is invalid or has expired.")
    _require_invitation_method(prefix, via_oidc)
    invitation = Invitation(prefix, _digest(token), None)
    with access.job_db() as connection:
        _available_invitation(connection, invitation)
        if table != "team_invitations":
            if handle is None:
                raise HTTPException(400, "Choose a username to accept this invitation.")
            handle = normalize_handle(handle)
            if via_oidc and connection.execute("SELECT 1 FROM team_users WHERE handle=?", (handle,)).fetchone():
                raise HTTPException(409, "That username is already taken. Choose another one.")
            invitation = Invitation(prefix, invitation.digest, handle)
    return invitation


def _require_invitation_method(prefix, via_oidc):
    if prefix in _OIDC_INVITE_PREFIXES and not via_oidc:
        raise HTTPException(403, "Use organization sign-in to accept this invitation.")
    if via_oidc and prefix not in _OIDC_INVITE_PREFIXES:
        raise HTTPException(403, "Ask your Orange manager for an organization sign-in invitation.")


def _available_invitation(connection, invitation):
    table = _INVITE_TABLES[invitation.prefix]
    params = (invitation.digest, int(time.time()))
    if table == "team_invitations":
        row = connection.execute(f"""SELECT i.user_id FROM team_invitations i JOIN team_users u ON u.id=i.user_id
            WHERE i.digest=? AND i.expires>? AND u.enabled=1 AND u.removed=0 AND NOT {accepted_account_sql('u')}""",
            params).fetchone()
    else:
        role = "'member' AS role" if table == "team_member_invites" else "role"
        row = connection.execute(f"SELECT {role} FROM {table} WHERE digest=? AND expires>?", params).fetchone()
    if not row:
        raise HTTPException(400, "This invitation is invalid or has expired.")
    return row


def redeem_invitation(connection, invitation, password_hash=None):
    _require_invitation_method(invitation.prefix, via_oidc=password_hash is None)
    row = _available_invitation(connection, invitation)
    table = _INVITE_TABLES[invitation.prefix]
    if table == "team_invitations":
        user_id = row["user_id"]
        if password_hash is not None:
            connection.execute("UPDATE team_users SET password_hash=? WHERE id=?", (password_hash, user_id))
    else:
        user_id = _insert_user(connection, invitation.handle, password_hash, row["role"])
    if password_hash is None:
        connection.execute("UPDATE team_users SET oidc_only=1 WHERE id=?", (user_id,))
    if invitation.prefix != SHARED_INVITE_PREFIX:
        connection.execute(f"DELETE FROM {table} WHERE digest=?", (invitation.digest,))
    return user_id


def accept_invitation(token, password, handle=None):
    invitation = prepare_invitation(token, handle)
    password_hash = _password_hash(password)
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        return _new_session(connection, redeem_invitation(connection, invitation, password_hash))


def change_user(actor, user_id, *, role=None, enabled=None, reset=False, oidc_available=False):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        caller = require_active(connection, actor, "owner", "operator")
        user = get_user(connection, user_id)
        if not user:
            raise HTTPException(404, "Team user was not found.")
        if caller["role"] == "operator" and (user["role"] != "member" or not reset or role is not None or enabled is not None):
            raise HTTPException(403, "Operators can reset Member passwords.")
        new_role = role if role is not None else user["role"]
        new_enabled = enabled if enabled is not None else bool(user["enabled"])
        demoting = new_role != "owner" or not new_enabled or reset
        if demoting and is_last_active_owner(connection, user):
            raise HTTPException(409, "Keep at least one active owner. Use the host recovery command to reset the last owner's password.")
        if reset and not new_enabled:
            raise HTTPException(409, "Enable the account before resetting its password.")
        role_changed = new_role != user["role"]
        # A promoted Member must activate their new role with the Owner's invitation.
        replace_credentials = reset or (role_changed and user["role"] == "member")
        needs_invitation = new_enabled and (replace_credentials or (role_changed and not user["accepted"]))
        if user["oidc_only"] and needs_invitation and not oidc_available:
            raise HTTPException(409, "Open Orange at its organization sign-in address to issue a new invitation.")
        connection.execute("UPDATE team_users SET role=?, enabled=? WHERE id=?", (new_role, new_enabled, user_id))
        if reset or not new_enabled or role_changed:
            _revoke_user(connection, user_id)
        if replace_credentials:
            connection.execute("UPDATE team_users SET password_hash=NULL WHERE id=?", (user_id,))
            connection.execute("DELETE FROM team_oidc_identities WHERE user_id=?", (user_id,))
        if needs_invitation:
            return _create_invitation(connection, user_id, oidc_only=bool(user["oidc_only"]))
        return None


def remove_user(actor, user_id):
    from app.core import database, history_privacy

    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        caller = require_active(connection, actor, "owner", "operator")
        user = get_user(connection, user_id)
        if not user:
            raise HTTPException(404, "Team user was not found.")
        if caller["role"] == "operator" and user["role"] != "member":
            raise HTTPException(403, "Operators can only remove Member accounts.")
        if is_last_active_owner(connection, user):
            raise HTTPException(409, "Keep at least one active owner.")
        _revoke_user(connection, user_id)
        connection.execute("DELETE FROM team_oidc_identities WHERE user_id=?", (user_id,))
        connection.execute("DELETE FROM team_group_members WHERE user_id=?", (user_id,))
        connection.execute("DELETE FROM team_user_tools WHERE user_id=?", (user_id,))
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_member_budgets'").fetchone():
            connection.execute("DELETE FROM team_member_budgets WHERE user_id=?", (user_id,))
        connection.execute(
            "UPDATE generation_access SET purge_at=0, settings=NULL, output_manifest=NULL, archive_manifest=NULL "
            "WHERE owner_id=? AND (purge_at IS NULL OR purge_at<>0)",
            (user_id,),
        )
        with database._connect() as usage:
            usage.execute("PRAGMA secure_delete = ON")
            usage.execute("DELETE FROM usage WHERE user_id=?", (user_id,))
        # Keep the ID for existing usage records and release the original username.
        connection.execute("""UPDATE team_users SET handle=':' || id, enabled=0, password_hash=NULL, removed=1
            WHERE id=?""", (user_id,))
    history_privacy.sweep(user_id)


def list_users(connection):
    return [dict(row) for row in connection.execute(f"""SELECT {_USER_FIELDS},
        (SELECT COUNT(*) FROM generation_access WHERE owner_id=team_users.id AND purge_at IS NULL) AS generation_count
        FROM team_users WHERE removed=0 ORDER BY handle""")]


_HISTORY_FIELDS = """g.id, g.tool_id, g.provider, g.created, g.output_type, g.status,
    ((g.provider <> 'comfyui' AND g.status <> 'submission_failed') OR g.prompt_id IS NOT NULL) AS trackable"""
_IN_PROGRESS = """g.status IN ('queued', 'running', 'processing', 'dispatched', 'pending',
    'submitting', 'downloading', 'scrubbing', 'delivering')"""
_HISTORY_STATUS = {"completed": "g.status='completed'", "active": _IN_PROGRESS,
                   "failed": f"g.status<>'completed' AND NOT ({_IN_PROGRESS})"}
_PERSONAL_HISTORY_SCOPE = "FROM generation_access g WHERE g.owner_id=? AND g.purge_at IS NULL"
_STAFF_ACTIVITY_SCOPE = """FROM generation_access g JOIN team_users u ON g.owner_id=u.id
    WHERE g.purge_at IS NULL AND u.removed=0 AND (?='owner' OR u.role='member' OR u.id=?)"""


def history(connection, user_id):
    return [dict(row) for row in connection.execute(f"""SELECT {_HISTORY_FIELDS}
        {_PERSONAL_HISTORY_SCOPE} ORDER BY g.created DESC, g.rowid DESC LIMIT 100""", (user_id,))]


def history_page(connection, user_id, *, page, page_size, tool, output_type, status, period, order,
                 gallery=False, person=""):
    scope, scope_params = _PERSONAL_HISTORY_SCOPE, (user_id,)
    fields = _HISTORY_FIELDS
    if gallery:
        staff = require_active(connection, user_id, "owner", "operator")
        scope, scope_params = _STAFF_ACTIVITY_SCOPE, (staff["role"], user_id)
        fields += ", u.id AS user_id, u.handle"
    conditions = []
    params = list(scope_params)
    if gallery and person:
        conditions.append("u.id=?")
        params.append(person)
    for column, value in (("tool_id", tool), ("output_type", output_type)):
        if value:
            conditions.append(f"g.{column}=?")
            params.append(value)
    if status:
        conditions.append(_HISTORY_STATUS[status])
    if period:
        days = 7 if period == "week" else 30
        conditions.append("g.created>=?")
        params.append(int(time.time()) - days * 86400)
    filters = " AND " + " AND ".join(conditions) if conditions else ""
    total = connection.execute(f"SELECT COUNT(*) {scope}{filters}", params).fetchone()[0]
    page = min(page, max(1, (total + page_size - 1) // page_size))
    direction = "ASC" if order == "oldest" else "DESC"
    jobs = connection.execute(f"""SELECT {fields} {scope}{filters}
        ORDER BY g.created {direction}, g.rowid {direction} LIMIT ? OFFSET ?""",
        (*params, page_size, (page - 1) * page_size)).fetchall()
    tools = [row[0] for row in connection.execute(f"SELECT DISTINCT g.tool_id {scope}", scope_params)]
    result = {"jobs": [dict(row) for row in jobs], "page": page, "page_size": page_size, "total": total, "tools": tools,
              "can_delete_generations": generation_deletion_allowed(connection, user_id)}
    if gallery:
        result["people"] = [dict(row) for row in connection.execute(
            f"SELECT DISTINCT u.id, u.handle {scope} ORDER BY u.handle", scope_params,
        )]
    return result


_GALLERY_IMAGE = """g.output_type='image' AND g.status='completed'
    AND (g.provider<>'comfyui' OR g.prompt_id IS NOT NULL)"""


def staff_gallery(connection, user_id, *, query, page):
    staff = require_active(connection, user_id, "owner", "operator")
    page_size = 24
    jobs = connection.execute(f"""SELECT g.id, g.tool_id, g.provider, g.created, g.output_type, g.status,
        u.handle, u.id AS user_id
        {_STAFF_ACTIVITY_SCOPE} AND {_GALLERY_IMAGE} AND instr(u.handle, ?) > 0
        ORDER BY g.created DESC, g.rowid DESC LIMIT ? OFFSET ?""",
        (staff["role"], user_id, query.strip().lower(), page_size + 1, (page - 1) * page_size)).fetchall()
    return {"jobs": [dict(row) for row in jobs[:page_size]], "has_more": len(jobs) > page_size}


def staff_gallery_image(connection, user_id, job_id):
    staff = require_active(connection, user_id, "owner", "operator")
    job = connection.execute(f"""SELECT g.* {_STAFF_ACTIVITY_SCOPE}
        AND {_GALLERY_IMAGE} AND g.id=?""", (staff["role"], user_id, job_id)).fetchone()
    if job is None:
        raise HTTPException(404, "Gallery image was not found.")
    return job
