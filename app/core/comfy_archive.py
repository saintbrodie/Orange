"""Keep Team ComfyUI results available independently of the generation server."""

import asyncio
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from urllib.parse import quote

import httpx
from PIL import Image
from starlette.concurrency import run_in_threadpool

from app.core import access, database, media_jobs
from app.core.backends import get_backend_client
from app.core.config import PROJECT_ROOT, get_comfy_servers
from app.core.outputs import guess_media_type, history_record_state, snapshot_comfy_outputs, team_comfy_outputs
from app.core.utils import metadata_scrubbing_enabled, scrub_output

ARCHIVE_DIR = Path(PROJECT_ROOT) / "runtime" / "comfy-media"
_JOB_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_FILE_ID = re.compile(r"[0-9]{1,4}")
log = logging.getLogger(__name__)


def _job_dir(job_id):
    if not _JOB_ID.fullmatch(job_id):
        raise ValueError("Invalid ComfyUI archive ID.")
    root = ARCHIVE_DIR.resolve()
    path = root / job_id
    if path.resolve() != path:
        raise ValueError("Invalid ComfyUI archive path.")
    return path


def output_path(job_id, item):
    file_id = item["local_file"]
    if not _FILE_ID.fullmatch(file_id):
        raise ValueError("Invalid ComfyUI archive filename.")
    path = _job_dir(job_id) / file_id
    if path.resolve() != path:
        raise ValueError("Invalid ComfyUI archive path.")
    return path


def delete_outputs(job_id):
    path = _job_dir(job_id)
    _delete_directory(path)
    for stage in path.parent.glob(f"{_stage_prefix(job_id)}*"):
        _delete_directory(stage)


def _delete_directory(path):
    if path.resolve() != path:
        raise ValueError("Invalid ComfyUI archive path.")
    if path.is_dir():
        shutil.rmtree(path)


def _stage_prefix(job_id):
    return f".stage-{sha256(job_id.encode()).hexdigest()}-"


def _configured_backends():
    return {server["url"].rstrip("/"): server for server in get_comfy_servers() if server.get("url")}


def _disk_bytes(root):
    total = 0
    for path in root.rglob("*"):
        try:
            if not path.is_symlink() and path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            continue
    return total


def storage_report():
    servers = _configured_backends()
    with access.job_db() as connection:
        policies = dict(connection.execute("SELECT backend_url, save FROM comfy_archive_policies"))
    return {
        "comfy_bytes": _disk_bytes(ARCHIVE_DIR), "cloud_bytes": _disk_bytes(media_jobs.OUTPUT_DIR),
        "backends": [{"url": url, "name": server.get("name") or url, "save": bool(policies.get(url, True))}
                     for url, server in servers.items()],
    }


def set_backend_policy(url, save):
    url = url.rstrip("/")
    if url not in _configured_backends():
        return False
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""INSERT INTO comfy_archive_policies (backend_url, save) VALUES (?, ?)
            ON CONFLICT(backend_url) DO UPDATE SET save=excluded.save""", (url, save))
        if save:
            connection.execute("UPDATE generation_access SET archive_retry_at=0 WHERE provider='comfyui' AND rtrim(backend_url, '/')=? AND archive_manifest IS NULL", (url,))
    return True


def _due_jobs():
    backends = tuple(_configured_backends())
    if not backends:
        return []
    placeholders = ",".join("?" for _ in backends)
    with access.job_db() as connection:
        return connection.execute(f"""SELECT g.*, COALESCE(p.save, 1) AS save_archive FROM generation_access g
            JOIN team_users u ON u.id=g.owner_id AND u.removed=0
            LEFT JOIN comfy_archive_policies p ON p.backend_url=rtrim(g.backend_url, '/')
            WHERE g.provider='comfyui' AND g.owner_id IS NOT NULL AND g.purge_at IS NULL
              AND g.prompt_id IS NOT NULL AND g.backend_url IS NOT NULL AND g.archive_manifest IS NULL
              AND rtrim(g.backend_url, '/') IN ({placeholders})
              AND (g.status IN ('queued', 'running', 'monitor_timeout') OR (g.status='completed' AND COALESCE(p.save, 1)=1))
              AND g.archive_retry_at<=?
            ORDER BY g.archive_retry_at, g.created DESC LIMIT 4""", (*backends, int(time.time()))).fetchall()


def _defer(row, seconds):
    with access.job_db() as connection:
        connection.execute("UPDATE generation_access SET archive_retry_at=? WHERE id=? AND purge_at IS NULL AND archive_manifest IS NULL",
                           (int(time.time()) + seconds, row["id"]))


async def _references(client, row, url):
    # Verify that the backend still associates the paths with this job before
    # copying them. An old filename alone could have been reused by another job.
    prompt_id = row["prompt_id"]
    response = await client.get(f"{url}/history/{quote(prompt_id, safe='')}", timeout=8.0)
    response.raise_for_status()
    payload = response.json()
    history = payload.get(prompt_id) if isinstance(payload, dict) else None
    state, error = history_record_state(history)
    if state:
        manifest = team_comfy_outputs(snapshot_comfy_outputs(history.get("outputs")), row["id"]) if state == "completed" else None
        await run_in_threadpool(access.update_owned_comfy_status, prompt_id, row["backend_url"], state,
                                output_manifest=manifest)
        await run_in_threadpool(database.update_usage_status, prompt_id, state, error)
        return manifest
    return None


async def _download(client, url, item):
    params = {"filename": item["filename"], "subfolder": item.get("subfolder", ""), "type": item.get("type", "output")}
    async with client.stream("GET", f"{url}/view", params=params, timeout=30.0) as response:
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > media_jobs.MAX_OUTPUT_BYTES:
                raise ValueError("ComfyUI archive file exceeds the media limit.")
            data.extend(chunk)
        if not data:
            raise ValueError("ComfyUI returned an empty file.")
        return bytes(data), guess_media_type(item["filename"], response.headers.get("content-type"))


async def _stage(client, url, manifest, directory):
    archive = {}
    if "text" in manifest:
        archive["text"] = manifest["text"]
    scrub = metadata_scrubbing_enabled()
    files = {}
    for output_type in ("image", "audio", "video"):
        for item in manifest.get(output_type, []):
            key = (item["filename"], item.get("subfolder"), item.get("type"))
            if key not in files:
                file_id = str(len(files))
                if not _FILE_ID.fullmatch(file_id):
                    raise ValueError("Too many ComfyUI archive files.")
                data, media_type = await _download(client, url, item)
                if scrub:
                    data, media_type = await run_in_threadpool(scrub_output, data, item["filename"], media_type)
                await run_in_threadpool((directory / file_id).write_bytes, data)
                files[key] = {"local_file": file_id, "media_type": media_type, "scrubbed": scrub}
            archive.setdefault(output_type, []).append({**item, **files[key]})
    return archive


def _allowed(connection, job_id):
    return connection.execute("""SELECT 1 FROM generation_access g LEFT JOIN comfy_archive_policies p
        ON p.backend_url=rtrim(g.backend_url, '/') WHERE g.id=? AND g.owner_id IS NOT NULL
        AND g.purge_at IS NULL AND g.archive_manifest IS NULL AND COALESCE(p.save, 1)=1
        AND EXISTS (SELECT 1 FROM team_users WHERE id=g.owner_id AND removed=0)""", (job_id,)).fetchone() is not None


def _can_stage(job_id):
    with access.job_db() as connection:
        return _allowed(connection, job_id)


def _commit(row, directory, archive):
    with access.job_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if not _allowed(connection, row["id"]):
            return
        destination = _job_dir(row["id"])
        _delete_directory(destination)
        directory.replace(destination)
        connection.execute("UPDATE generation_access SET archive_manifest=? WHERE id=?", (json.dumps(archive), row["id"]))


async def archive_one(row):
    url = row["backend_url"].rstrip("/")
    client = await get_backend_client()
    try:
        manifest = await _references(client, row, url)
        if not manifest:
            await run_in_threadpool(_defer, row, 30 if row["status"] in {"queued", "running"} else 900)
            return
        if not row["save_archive"] or not await run_in_threadpool(_can_stage, row["id"]):
            return
        await run_in_threadpool(ARCHIVE_DIR.mkdir, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=_stage_prefix(row["id"]), dir=ARCHIVE_DIR) as stage:
            directory = Path(stage)
            archive = await _stage(client, url, manifest, directory)
            if archive:
                await run_in_threadpool(_commit, row, directory, archive)
            else:
                await run_in_threadpool(_defer, row, 900)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.warning("Orange will retry archiving a ComfyUI generation.", exc_info=True)
        await run_in_threadpool(_defer, row, 120)


async def maintain():
    while True:
        try:
            jobs = await run_in_threadpool(_due_jobs)
            for offset in range(0, len(jobs), 2):
                await asyncio.gather(*(archive_one(row) for row in jobs[offset:offset + 2]))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("Orange could not process the ComfyUI archive queue. It will retry.", exc_info=True)
        await asyncio.sleep(5)
