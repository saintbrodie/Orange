"""Retention and deletion of Team history stored by Orange."""

import asyncio
import logging
import sqlite3
import time

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.core import access, comfy_archive, database, media_jobs, team

log = logging.getLogger(__name__)
_REVOKE_HISTORY = """UPDATE generation_access SET purge_at=0, settings=NULL, output_manifest=NULL, archive_manifest=NULL
    WHERE owner_id=? AND (purge_at IS NULL OR purge_at<>0)"""


def preferences(user_id, enabled=None):
    with access.job_db() as connection:
        if enabled is not None:
            connection.execute("BEGIN IMMEDIATE")
        team.require_active(connection, user_id)
        if enabled is not None:
            connection.execute("UPDATE team_users SET save_history=? WHERE id=?", (enabled, user_id))
        saved = connection.execute("SELECT save_history FROM team_users WHERE id=?", (user_id,)).fetchone()[0]
    return {"enabled": bool(saved), "temporary_result_hours": access.TEMPORARY_RESULT_SECONDS // 3600}


def clear(user_id):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user = team.require_active(connection, user_id)
        if user["role"] != "owner" and not team.generation_deletion_allowed(connection, user_id):
            raise HTTPException(403, "Generation history deletion is disabled for your account.")
        changed = connection.execute(_REVOKE_HISTORY, (user_id,)).rowcount
        # This includes older failures logged before an access record existed.
        # New logs take the access lock, so a generation started after clear is unaffected.
        with database._connect() as usage:
            usage.execute("PRAGMA secure_delete = ON")
            usage.execute("DELETE FROM usage WHERE user_id=?", (user_id,))
    sweep(user_id)
    with access.job_db() as connection:
        pending = connection.execute("SELECT COUNT(*) FROM generation_access WHERE owner_id=? AND purge_at=0", (user_id,)).fetchone()[0]
    return {"cleared": changed, "cleanup_pending": pending}


def delete_generation(user_id, job_id):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        team.require_active(connection, user_id)
        if not team.generation_deletion_allowed(connection, user_id):
            raise HTTPException(403, "Generation history deletion is disabled for your account.")
        row = connection.execute("SELECT prompt_id, provider FROM generation_access WHERE owner_id=? AND id=?",
                                 (user_id, job_id)).fetchone()
        if row is None:
            raise HTTPException(404, "Generation was not found.")
        connection.execute(_REVOKE_HISTORY + " AND id=?", (user_id, job_id))
        with database._connect() as usage:
            usage.execute("PRAGMA secure_delete = ON")
            usage.execute("""DELETE FROM usage WHERE user_id=? AND (generation_id=? OR
                (generation_id IS NULL AND prompt_id=? AND COALESCE(provider, 'comfyui')=?))""",
                (user_id, job_id, row["prompt_id"] or job_id, row["provider"]))
    _try_purge(job_id, int(time.time()))
    with access.job_db() as connection:
        pending = connection.execute("SELECT 1 FROM generation_access WHERE id=? AND owner_id=? AND purge_at=0",
                                     (job_id, user_id)).fetchone()
    return {"cleanup_pending": bool(pending)}


def _purge(job_id, now):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        record = connection.execute("""SELECT provider FROM generation_access
            WHERE id=? AND owner_id IS NOT NULL AND purge_at<=?""", (job_id, now)).fetchone()
        if record is None:
            return
        if record["provider"] == "comfyui":
            comfy_archive.delete_outputs(job_id)
        else:
            job = media_jobs.get_job(job_id)
            if job and job["status"] not in media_jobs.TERMINAL:
                return  # The worker still needs to settle any provider charges.
            if job:
                media_jobs.delete_job(job_id)
        if connection.execute("SELECT 1 FROM team_spend WHERE job_id=?", (job_id,)).fetchone():
            # Keep the foreign-key anchor for the billing ledger, with the history fields removed.
            connection.execute("""UPDATE generation_access SET owner_id=NULL, tool_id='', provider='', client_id=NULL,
                prompt_id=NULL, backend_url=NULL, created=NULL, output_type=NULL, status=NULL, settings=NULL,
                output_manifest=NULL, archive_manifest=NULL, purge_at=NULL WHERE id=?""", (job_id,))
        else:
            connection.execute("DELETE FROM generation_access WHERE id=?", (job_id,))


def sweep(user_id=None):
    now = int(time.time())
    with access.job_db() as connection:
        if user_id is None:
            rows = connection.execute("""SELECT id FROM generation_access
                WHERE purge_at<=? AND owner_id IS NOT NULL""", (now,)).fetchall()
        else:
            rows = connection.execute("""SELECT id FROM generation_access
                WHERE purge_at<=? AND owner_id=?""", (now, user_id)).fetchall()
    for row in rows:
        _try_purge(row["id"], now)


def _try_purge(job_id, now):
    try:
        _purge(job_id, now)
    except (OSError, sqlite3.Error, ValueError):
        log.warning("Orange will retry cleaning up a deleted generation.")


async def maintain():
    while True:
        try:
            await run_in_threadpool(sweep)
        except sqlite3.Error:
            log.warning("Orange could not check for expired generation history. Cleanup will retry.")
        await asyncio.sleep(60)
