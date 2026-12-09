import asyncio
import copy
import mimetypes
import os
import random
import sqlite3
import uuid
import httpx
from app.core.model_bindings import backend_inventory, invalidate_inventory, resolve_models

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from app.api.generate import MAX_PROMPT_CHARS, MAX_UPLOAD_BYTES, MAX_UPLOAD_MB, _read_validated_image
from app.core import access, team, team_tools
from app.core.backends import (
    decrement_active,
    get_backend_client,
    get_best_backend,
    increment_active,
    report_backend_failure,
    report_backend_success,
    workflow_compatibility_key,
)
from app.core.config import get_base_workflow, get_comfy_servers, get_tool_settings, load_config
from app.core.database import log_usage
from app.core.outputs import team_comfy_output_folder
from app.core.submission import SubmissionFailure, submit_prompt, upload_image_bytes
from app.core.workflow_assets import find_managed_asset_references
from app.core.video_controls import apply_duration, select_input_variant

router = APIRouter()


def _prepare_asset_payloads(base_workflow: dict, mapping: dict, workflow_file: str):
    references = find_managed_asset_references(base_workflow, mapping, workflow_file)
    payloads = {}
    for _node_id, _field, asset_name, asset_path in references:
        if asset_name in payloads:
            continue
        if os.path.getsize(asset_path) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Workflow asset '{asset_name}' exceeds the {MAX_UPLOAD_MB} MB upload limit.",
            )
        with open(asset_path, "rb") as handle:
            image_bytes = handle.read()
        content_type = mimetypes.guess_type(asset_name)[0] or "application/octet-stream"
        payloads[asset_name] = (image_bytes, content_type)
    return references, payloads


async def _stage_assets(
    workflow: dict,
    references: list,
    payloads: dict,
    target_url: str,
    client,
):
    uploaded_names = {}
    for node_id, field, asset_name, _asset_path in references:
        uploaded_name = uploaded_names.get(asset_name)
        if uploaded_name is None:
            image_bytes, content_type = payloads[asset_name]
            uploaded_name = await upload_image_bytes(
                client,
                target_url,
                asset_name,
                image_bytes,
                content_type,
            )
            uploaded_names[asset_name] = uploaded_name
        workflow[node_id]["inputs"][field] = uploaded_name


@router.post("/api/generate")
async def generate_v2(
    request: Request,
    tool_id: str = Form(...),
    prompt: str = Form(None),
    aspect_ratio: str = Form(None),
    image: UploadFile = File(None),
    image2: UploadFile = File(None),
    duration: float | None = Form(None),
    resolution: str | None = Form(None),
):
    from app.core.media_providers import adapter_for
    from app.api.media_providers import submit_api_tool
    tool = get_tool_settings(tool_id)
    if not tool:
        raise HTTPException(status_code=400, detail="Invalid tool ID")
    if not access.tool_allowed(tool, request):
        raise HTTPException(403, "This tool is unavailable in the current access mode.")
    if prompt and len(prompt) > MAX_PROMPT_CHARS:
        raise HTTPException(status_code=413, detail=f"Prompt exceeds the {MAX_PROMPT_CHARS} character limit.")
    try:
        adapter = adapter_for(tool)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if adapter.managed_jobs:
        return await submit_api_tool(request, tool, prompt, aspect_ratio, resolution, duration, image, image2)
    return await adapter.submit_tool(request=request, tool_id=tool_id, prompt=prompt, aspect_ratio=aspect_ratio, image=image, image2=image2, duration=duration)


async def generate_comfy(
    request: Request,
    tool_id: str,
    prompt=None,
    aspect_ratio=None,
    image=None,
    image2=None,
    duration=None,
):
    client_ip = request.client.host if request.client else "unknown"
    member_id = team.request_user(request)["id"] if access.is_team() else None

    def record_usage(*, job_id=None, **details):
        with access.history_write(job_id, member_id) as kept:
            if kept:
                log_usage(client_ip, tool_id, prompt, user_id=member_id, generation_id=job_id, **details)

    if prompt and len(prompt) > MAX_PROMPT_CHARS:
        raise HTTPException(status_code=413, detail=f"Prompt exceeds the {MAX_PROMPT_CHARS} character limit.")

    tool = get_tool_settings(tool_id)
    if not tool:
        raise HTTPException(status_code=400, detail="Invalid tool ID")

    tool = select_input_variant(tool, bool(image), bool(image2))
    mapping = tool.get("nodeMapping", {})
    workflow_file = tool.get("workflowFile")
    try:
        base_workflow = get_base_workflow(workflow_file)
    except Exception as exc:
        record_usage(
            status="submission_failed",
            error=f"Workflow load failure: {type(exc).__name__}: {exc}",
        )
        raise HTTPException(status_code=500, detail="This tool's workflow could not be loaded. Check it in the admin dashboard.")

    duration_value = duration if isinstance(duration, (int, float)) else None
    try:
        duration_check = copy.deepcopy(base_workflow)
        apply_duration(duration_check, tool, duration_value)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    compatibility_key = workflow_compatibility_key(workflow_file, base_workflow, mapping)

    if mapping.get("prompt") and not prompt:
        raise HTTPException(status_code=400, detail="Prompt is required for this tool")
    if mapping.get("image") and not image:
        raise HTTPException(status_code=400, detail="Image is required for this tool")
    if mapping.get("image2") and not image2:
        raise HTTPException(status_code=400, detail="Second image is required for this tool")

    # Validate and read user media once. Retries can then safely upload the exact
    # same bytes to another backend without depending on a consumed UploadFile.
    image_payload = await _read_validated_image(image) if image and mapping.get("image") else None
    image2_payload = await _read_validated_image(image2) if image2 and mapping.get("image2") else None
    try:
        asset_references, asset_payloads = _prepare_asset_payloads(base_workflow, mapping, workflow_file)
    except HTTPException:
        raise
    except Exception as exc:
        record_usage(
            status="submission_failed",
            error=f"Workflow asset preparation failure: {type(exc).__name__}: {exc}",
        )
        raise HTTPException(status_code=500, detail="This tool's fixed workflow assets could not be prepared.")

    config = load_config()
    ratio_values = None
    if aspect_ratio and mapping.get("width") and mapping.get("height"):
        ratio_values = tool.get("aspectRatios", config.get("aspectRatios", {})).get(aspect_ratio)

    # One Orange generation has one seed. Safe backend failover must not silently
    # turn the retry into a different creative request.
    generated_seed = None
    if mapping.get("seed") and mapping["seed"].get("generateRandom"):
        generated_seed = random.randint(1, 1125899906)

    client_id = str(uuid.uuid4())
    guest = access.submitting_guest(request)
    job_id = str(uuid.uuid4()) if guest or member_id else None
    exclude_urls = []
    last_failure = None
    retry_target = None
    refreshed_rejections = set()
    if member_id:
        with access.job_db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            team.require_active(connection, member_id)
            team_tools.require_tool_enabled(connection, member_id, tool_id)
            access.insert_owned_generation(
                connection, job_id, member_id, tool_id, "comfyui", tool.get("outputType", "image"), client_id=client_id,
                settings={"prompt": prompt, "aspect_ratio": aspect_ratio, "duration": duration_value, "seed": generated_seed,
                          "had_image": bool(image_payload), "had_image2": bool(image2_payload)},
            )
    elif guest:
        access.reserve_generation(job_id, guest, tool_id, "comfyui", client_id=client_id)

    while True:
        target_url = retry_target or await get_best_backend(
            exclude_urls=exclude_urls,
            compatibility_key=compatibility_key,
        )
        retry_target = None
        if not target_url:
            technical = str(last_failure) if last_failure else "No healthy compatible backend was available."
            record_usage(
                backend_url=exclude_urls[-1] if exclude_urls else None,
                status="submission_failed",
                error=technical,
                job_id=job_id if member_id else None,
            )
            if member_id:
                access.fail_unconfirmed_generation(job_id, "submission_failed")
            detail = (
                last_failure.public_message
                if last_failure
                else "No healthy compatible ComfyUI servers are available."
            )
            raise HTTPException(status_code=503, detail=detail)

        increment_active(target_url)
        queued = False
        client = await get_backend_client()
        try:
            try:
                inventory = await backend_inventory(client, target_url)
                resolution = resolve_models(base_workflow, inventory, target_url, mapping)
                if resolution["errors"]:
                    # A model may have been installed or moved since the last scan.
                    inventory = await backend_inventory(client, target_url, refresh=True)
                    resolution = resolve_models(base_workflow, inventory, target_url, mapping)
            except (httpx.HTTPError, ValueError) as exc:
                raise SubmissionFailure(
                    public_message="Could not read this backend's model inventory.",
                    technical_message=f"Model inventory unavailable: {exc}",
                    retryable=True, mark_backend_failed=True,
                ) from exc
            if resolution["errors"]:
                raise SubmissionFailure(
                    public_message="Model bindings need attention. Run Workflow Preflight in the tool editor.",
                    technical_message="; ".join(e["message"] for e in resolution["errors"]),
                    status_code=422, retryable=True,
                )
            workflow = resolution["workflow"]
            apply_duration(workflow, tool, duration_value)
            await _stage_assets(workflow, asset_references, asset_payloads, target_url, client)

            uploaded_image_name = None
            if image_payload:
                filename, image_bytes, content_type = image_payload
                uploaded_image_name = await upload_image_bytes(
                    client, target_url, filename, image_bytes, content_type
                )

            uploaded_image2_name = None
            if image2_payload:
                filename, image_bytes, content_type = image2_payload
                uploaded_image2_name = await upload_image_bytes(
                    client, target_url, filename, image_bytes, content_type
                )

            if prompt and mapping.get("prompt"):
                p_map = mapping["prompt"]
                workflow[p_map["nodeId"]]["inputs"][p_map["field"]] = prompt

            if uploaded_image_name and mapping.get("image"):
                i_map = mapping["image"]
                workflow[i_map["nodeId"]]["inputs"][i_map["field"]] = uploaded_image_name

            if uploaded_image2_name and mapping.get("image2"):
                i2_map = mapping["image2"]
                workflow[i2_map["nodeId"]]["inputs"][i2_map["field"]] = uploaded_image2_name

            if ratio_values:
                w_map = mapping["width"]
                h_map = mapping["height"]
                workflow[w_map["nodeId"]]["inputs"][w_map["field"]] = ratio_values["width"]
                workflow[h_map["nodeId"]]["inputs"][h_map["field"]] = ratio_values["height"]

            if generated_seed is not None:
                s_map = mapping["seed"]
                workflow[s_map["nodeId"]]["inputs"][s_map["field"]] = generated_seed

            if member_id:
                folder = team_comfy_output_folder(job_id)
                for index, node in enumerate(workflow.values()):
                    inputs = node.get("inputs", {})
                    if "filename_prefix" in inputs:
                        inputs["filename_prefix"] = f"{folder}/output-{index}"

            data = await submit_prompt(
                client,
                target_url,
                {"prompt": workflow, "client_id": client_id},
            )
            queued = True
            report_backend_success(target_url)

        except SubmissionFailure as exc:
            last_failure = exc
            invalidate_inventory(target_url)
            if exc.technical_message.startswith("ComfyUI rejected /prompt with HTTP 4") and target_url not in refreshed_rejections:
                # An explicit rejection confirms nothing was queued. Retry this
                # backend once only when a fresh scan changes the model paths.
                refreshed_rejections.add(target_url)
                try:
                    fresh_info = await backend_inventory(client, target_url, refresh=True)
                    fresh = resolve_models(base_workflow, fresh_info, target_url, mapping)
                    old_paths = [m["resolved"] for m in resolution["models"]]
                    if not fresh["errors"] and [m["resolved"] for m in fresh["models"]] != old_paths:
                        retry_target = target_url
                        continue
                except (httpx.HTTPError, ValueError):
                    pass
            if exc.mark_backend_failed:
                report_backend_failure(target_url, exc.technical_message)

            if exc.retryable:
                exclude_urls.append(target_url)
                continue

            record_usage(
                backend_url=target_url,
                status="submission_failed",
                error=exc.technical_message,
                job_id=job_id if member_id else None,
            )
            if member_id:
                access.fail_unconfirmed_generation(job_id, "submission_unconfirmed")
            raise HTTPException(status_code=exc.status_code, detail=exc.public_message)
        except asyncio.CancelledError:
            if member_id:
                access.fail_unconfirmed_generation(job_id, "submission_unconfirmed")
            raise
        except Exception as exc:
            technical = f"Local workflow preparation failure: {type(exc).__name__}: {exc}"
            record_usage(
                backend_url=target_url,
                status="submission_failed",
                error=technical,
                job_id=job_id if member_id else None,
            )
            if member_id:
                access.fail_unconfirmed_generation(job_id, "submission_failed")
            raise HTTPException(
                status_code=422,
                detail="Orange could not prepare this workflow. Run Workflow Preflight or check the tool mappings.",
            )
        finally:
            if not queued:
                decrement_active(target_url)

        break

    # Keep the short routing reservation after queue acknowledgement so another
    # simultaneous request does not select the same backend before /queue catches up.
    asyncio.get_running_loop().call_later(2.0, decrement_active, target_url)

    server_priority = next(
        (s.get("priority", 1) for s in get_comfy_servers() if str(s.get("url", "")).rstrip("/") == target_url),
        1,
    )
    prompt_id = data.get("prompt_id")
    record_usage(job_id=job_id if member_id else None, prompt_id=prompt_id, backend_url=target_url)
    if job_id:
        try:
            access.attach_comfy_generation(job_id, prompt_id, target_url)
        except (sqlite3.Error, RuntimeError) as exc:
            raise HTTPException(
                503, "The backend accepted the generation, but Orange could not save its access record. Check the backend before trying again.",
            ) from exc

    return {
        "prompt_id": job_id or prompt_id,
        "client_id": job_id or client_id,
        "server_priority": server_priority,
    }
