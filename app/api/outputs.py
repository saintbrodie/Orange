import json
import subprocess
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image
from starlette.concurrency import run_in_threadpool

from app.core import comfy_archive
from app.core.access import authorize_generation, save_owned_comfy_outputs
from app.core.backends import get_backend_client
from app.core.database import get_backend_for_prompt
from app.core.outputs import guess_media_type, snapshot_comfy_outputs, team_comfy_outputs
from app.core.utils import metadata_scrubbing_enabled, scrub_output

router = APIRouter()

ALLOWED_OUTPUT_TYPES = {"image", "video", "audio", "text"}


def _local_outputs(prompt_id, output_type, record=None):
    if record is not None and record["provider"] == "comfyui":
        return None
    from app.core.media_jobs import get_job
    job = get_job(prompt_id)
    if job is None:
        if record is not None:
            raise HTTPException(404, "Generation was not found.")
        return None
    if job["status"] != "completed":
        raise HTTPException(404, "Generation is not complete or did not produce output.")
    return json.loads(job["outputs"]) if job["output_type"] == output_type else []


def _archived(record):
    return json.loads(record["archive_manifest"]) if record is not None and record["archive_manifest"] else {}


async def _load_comfy_outputs(prompt_id: str, record):
    if record is not None:
        prompt_id, target_url = record["prompt_id"], record["backend_url"]
    else:
        target_url = get_backend_for_prompt(prompt_id)
    if not target_url:
        raise HTTPException(status_code=404, detail="Generation backend is unknown for this prompt.")
    target_url = target_url.rstrip("/")
    owned = record is not None and record["owner_id"] is not None
    if owned and record["output_manifest"]:
        return target_url, team_comfy_outputs(json.loads(record["output_manifest"]), record["id"])
    completed = owned and record["status"] == "completed"

    client = await get_backend_client()
    try:
        response = await client.get(f"{target_url}/history/{quote(str(prompt_id), safe='')}", timeout=30.0)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Could not reach the generation backend.")
    if response.status_code not in (200, 404):
        raise HTTPException(status_code=502, detail="Could not retrieve generation history from ComfyUI.")

    try:
        payload = response.json() if response.status_code == 200 else {}
    except ValueError:
        raise HTTPException(status_code=502, detail="Generation backend returned invalid history data.")

    history = payload.get(prompt_id) if isinstance(payload, dict) else None
    if not isinstance(history, dict):
        if completed:
            raise HTTPException(404, "ComfyUI no longer has the record linking this generation to its output.")
        raise HTTPException(status_code=404, detail="Generation is not complete or did not produce output.")
    outputs = snapshot_comfy_outputs(history.get("outputs"))
    if owned:
        outputs = team_comfy_outputs(outputs, record["id"])
    if completed and outputs and record["purge_at"] is None:
        await run_in_threadpool(save_owned_comfy_outputs, record["id"], outputs)
    return target_url, outputs


@router.get("/api/outputs")
async def list_outputs(prompt_id: str, type: str = Query("image"), request: Request = None):
    record = authorize_generation(request, prompt_id, gallery=True)
    return await describe_outputs(prompt_id, type.lower(), record)


async def describe_outputs(prompt_id, output_type, record):
    if output_type not in ALLOWED_OUTPUT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported output type.")

    local = _local_outputs(prompt_id, output_type, record)
    if local is not None:
        return {"count": len(local), "type": output_type, "items": local}
    outputs = _archived(record)
    if not outputs:
        _, outputs = await _load_comfy_outputs(prompt_id, record)
    if output_type == "text":
        text = outputs.get("text")
        return {"count": 1 if text is not None else 0, "text": text}

    items = [{key: value for key, value in item.items() if key not in {"local_file", "scrubbed"}}
             for item in outputs.get(output_type, [])]
    return {"count": len(items), "type": output_type, "items": items}


@router.get("/api/output")
@router.get("/api/media")
async def get_media(prompt_id: str, type: str = Query("image"), index: int = Query(0, ge=0), request: Request = None):
    record = authorize_generation(request, prompt_id, gallery=True)
    return await read_media(prompt_id, type.lower(), index, record)


async def read_media(prompt_id, output_type, index, record):
    if output_type not in ALLOWED_OUTPUT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported output type.")

    local = _local_outputs(prompt_id, output_type, record)
    if local is not None:
        from app.core.media_jobs import output_path
        if index >= len(local):
            raise HTTPException(404, "Output was not found.")
        item = local[index]
        try:
            path = output_path(item["filename"])
        except ValueError:
            raise HTTPException(404, "Output was not found.") from None
        if not path.is_file():
            raise HTTPException(404, "Local output file is missing.")
        return await _serve_saved_file(path, item)
    archive = _archived(record)
    if output_type == "text" and "text" in archive:
        return {"text": archive["text"]}
    items = archive.get(output_type, [])
    if index < len(items):
        item = items[index]
        try:
            path = comfy_archive.output_path(record["id"], item)
        except ValueError:
            raise HTTPException(404, "Output was not found.") from None
        if path.is_file():
            return await _serve_saved_file(path, item)
    target_url, outputs = await _load_comfy_outputs(prompt_id, record)
    if output_type == "text":
        text = outputs.get("text")
        if text is None:
            raise HTTPException(status_code=404, detail="No text output found for this generation.")
        return {"text": text}

    items = outputs.get(output_type, [])
    if index >= len(items):
        raise HTTPException(status_code=404, detail=f"Output {index + 1} was not found.")
    item = items[index]

    client = await get_backend_client()
    try:
        response = await client.get(
            f"{target_url}/view",
            params={
                "filename": item["filename"],
                "subfolder": item.get("subfolder", ""),
                "type": item.get("type", "output"),
            },
            timeout=30.0,
        )
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Could not fetch output from the generation backend.")
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="The output file is missing from the generation backend.")
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Generation backend could not return this output.")

    return await media_response(response.content, item["filename"], response.headers.get("content-type"))


_MEDIA_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


async def _serve_saved_file(path, item):
    if item.get("scrubbed") or not metadata_scrubbing_enabled():
        return FileResponse(
            path, media_type=item["media_type"], filename=item["filename"],
            content_disposition_type="inline", headers=_MEDIA_SECURITY_HEADERS,
        )
    data = await run_in_threadpool(path.read_bytes)
    return await media_response(data, item["filename"], item["media_type"])


async def media_response(data, filename, content_type):
    media_type = guess_media_type(filename, content_type)
    if metadata_scrubbing_enabled():
        try:
            data, media_type = await run_in_threadpool(scrub_output, data, filename, media_type)
        except FileNotFoundError:
            raise HTTPException(503, "Orange needs FFmpeg on the host to remove metadata from this format.") from None
        except (OSError, ValueError, RuntimeError, Image.DecompressionBombError, subprocess.SubprocessError):
            raise HTTPException(502, "Orange could not remove metadata from this output.") from None

    safe_filename = quote(filename, safe="")
    headers = {**_MEDIA_SECURITY_HEADERS, "Content-Disposition": f"inline; filename*=UTF-8''{safe_filename}"}
    return Response(content=data, media_type=media_type, headers=headers)


@router.get("/api/image")
async def get_image(prompt_id: str, index: int = Query(0, ge=0), request: Request = None):
    return await get_media(prompt_id=prompt_id, type="image", index=index, request=request)
