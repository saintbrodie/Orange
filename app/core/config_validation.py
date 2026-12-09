import json
import os
import re
from typing import Any
from urllib.parse import urlparse

from app.core.preflight import validate_mappings, validate_workflow_structure

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WORKFLOWS_DIR = os.path.join(PROJECT_ROOT, "workflows")
DEFAULT_WORKFLOWS_DIR = os.path.join(WORKFLOWS_DIR, "defaults")

TOOL_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
ALLOWED_MAPPING_KEYS = {"prompt", "image", "image2", "width", "height", "seed", "outputText", "duration"}
ALLOWED_OUTPUT_TYPES = {"image", "video", "audio", "text"}
ALLOWED_LLM_PROVIDERS = {"managed", "openai", "openai-cloud", "openai-compatible", "openrouter", "venice", "xai", "ollama", "gemini", "anthropic"}


def _issue(path: str, code: str, message: str) -> dict:
    return {"path": path, "code": code, "message": message}


def _accepts_image(tool):
    mapping = tool.get("nodeMapping") if isinstance(tool.get("nodeMapping"), dict) else {}
    inputs = tool.get("api") if isinstance(tool.get("api"), dict) else {}
    references = inputs.get("references")
    return bool(mapping.get("image") or (tool.get("provider", "comfyui") != "comfyui" and type(references) is int and references > 0))


def _is_http_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw or any(ord(ch) <= 32 for ch in raw):
        return False
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
    )


def _resolve_workflow_file(filename: str) -> str | None:
    for directory in (WORKFLOWS_DIR, DEFAULT_WORKFLOWS_DIR):
        candidate = os.path.join(directory, filename)
        if os.path.isfile(candidate):
            return candidate
    return None


def _validate_aspect_ratios(value: Any, path: str, errors: list[dict]) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append(_issue(path, "aspect_ratios_invalid", "Aspect ratios must be an object."))
        return

    for ratio_name, dimensions in value.items():
        ratio_path = f"{path}.{ratio_name}"
        if not isinstance(ratio_name, str) or not ratio_name.strip():
            errors.append(_issue(path, "aspect_ratio_name_invalid", "Aspect ratio names must be non-empty strings."))
            continue
        if not isinstance(dimensions, dict):
            errors.append(_issue(ratio_path, "aspect_ratio_invalid", "Aspect ratio dimensions must be an object."))
            continue
        for dimension in ("width", "height"):
            raw = dimensions.get(dimension)
            if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
                errors.append(
                    _issue(
                        f"{ratio_path}.{dimension}",
                        "dimension_invalid",
                        f"{dimension.capitalize()} must be a positive integer.",
                    )
                )


def validate_config(config: Any) -> dict:
    """Validate Orange's small semantic configuration contract.

    This intentionally validates only decisions Orange owns. ComfyUI-specific model,
    sampler, node implementation, and dependency checks remain the job of preflight.
    """
    errors: list[dict] = []
    warnings: list[dict] = []

    if not isinstance(config, dict):
        return {
            "errors": [_issue("config", "config_invalid", "Configuration must be a JSON object.")],
            "warnings": warnings,
        }

    if "scrubMetadata" in config and type(config["scrubMetadata"]) is not bool:
        errors.append(_issue("scrubMetadata", "metadata_setting_invalid", "Metadata removal must be true or false."))
    admin_key = config.get("adminKey")
    if "apiOnly" in config and type(config["apiOnly"]) is not bool:
        errors.append(_issue("apiOnly", "api_only_invalid", "API-only mode must be true or false."))
    if admin_key is not None and (not isinstance(admin_key, str) or not admin_key):
        errors.append(_issue("adminKey", "admin_key_invalid", "Admin key must be a non-empty string."))

    servers = config.get("comfyServers", [])
    if not isinstance(servers, list):
        errors.append(_issue("comfyServers", "servers_invalid", "comfyServers must be a list."))
        servers = []
    elif not servers and not config.get("apiOnly"):
        warnings.append(
            _issue(
                "comfyServers",
                "servers_empty",
                "No explicit ComfyUI servers are configured; Orange will use its legacy localhost fallback.",
            )
        )

    seen_urls = set()
    for index, server in enumerate(servers):
        path = f"comfyServers[{index}]"
        if not isinstance(server, dict):
            errors.append(_issue(path, "server_invalid", "Each ComfyUI server must be an object."))
            continue
        url = server.get("url")
        if not _is_http_url(url):
            errors.append(_issue(f"{path}.url", "server_url_invalid", "Server URL must be a valid http:// or https:// URL."))
        else:
            normalized = url.strip().rstrip("/")
            if normalized in seen_urls:
                errors.append(_issue(f"{path}.url", "server_url_duplicate", "Duplicate ComfyUI server URL."))
            seen_urls.add(normalized)

        priority = server.get("priority", 1)
        if isinstance(priority, bool):
            errors.append(_issue(f"{path}.priority", "priority_invalid", "Priority must be a positive integer."))
        else:
            try:
                parsed_priority = int(priority)
            except (TypeError, ValueError):
                parsed_priority = 0
            if parsed_priority < 1:
                errors.append(_issue(f"{path}.priority", "priority_invalid", "Priority must be a positive integer."))

    legacy_url = config.get("comfyServerUrl")
    if legacy_url is not None and not _is_http_url(legacy_url):
        errors.append(_issue("comfyServerUrl", "server_url_invalid", "Legacy server URL must be a valid http:// or https:// URL."))

    _validate_aspect_ratios(config.get("aspectRatios"), "aspectRatios", errors)

    target_mp = config.get("targetMegapixels")
    if target_mp is not None:
        try:
            if float(target_mp) <= 0:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(_issue("targetMegapixels", "target_mp_invalid", "Target megapixels must be greater than zero."))

    llm = config.get("llm")
    if llm is not None:
        if not isinstance(llm, dict):
            errors.append(_issue("llm", "llm_invalid", "LLM settings must be an object."))
        else:
            if "allowShared" in llm and type(llm["allowShared"]) is not bool:
                errors.append(
                    _issue(
                        "llm.allowShared",
                        "llm_allow_shared_invalid",
                        "Shared-mode cloud prompt enhancement must be true or false.",
                    )
                )
            provider = llm.get("provider")
            if provider and provider not in ALLOWED_LLM_PROVIDERS:
                errors.append(
                    _issue(
                        "llm.provider",
                        "llm_provider_invalid",
                        f"LLM provider must be one of: {', '.join(sorted(ALLOWED_LLM_PROVIDERS))}.",
                    )
                )
            base_url = llm.get("baseUrl")
            if base_url and not _is_http_url(base_url):
                errors.append(_issue("llm.baseUrl", "llm_url_invalid", "LLM base URL must be a valid http:// or https:// URL."))
            if llm.get("enabled") and not str(llm.get("model", "")).strip():
                warnings.append(_issue("llm.model", "llm_model_missing", "Prompt enhancement is enabled but no model is selected."))

    tools = config.get("tools", [])
    if not isinstance(tools, list):
        errors.append(_issue("tools", "tools_invalid", "tools must be a list."))
        tools = []

    seen_tool_ids = set()
    tools_by_id = {}

    for index, tool in enumerate(tools):
        path = f"tools[{index}]"
        if not isinstance(tool, dict):
            errors.append(_issue(path, "tool_invalid", "Each tool must be an object."))
            continue

        tool_id = tool.get("id")
        if not isinstance(tool_id, str) or not TOOL_ID_RE.fullmatch(tool_id):
            errors.append(
                _issue(
                    f"{path}.id",
                    "tool_id_invalid",
                    "Tool ID must contain only letters, numbers, underscores, or hyphens.",
                )
            )
        elif tool_id in seen_tool_ids:
            errors.append(_issue(f"{path}.id", "tool_id_duplicate", f"Duplicate tool ID '{tool_id}'."))
        else:
            seen_tool_ids.add(tool_id)
            tools_by_id[tool_id] = tool

        name = tool.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(_issue(f"{path}.name", "tool_name_invalid", "Tool display name must be a non-empty string."))

        output_type = tool.get("outputType", "image")
        if output_type not in ALLOWED_OUTPUT_TYPES:
            errors.append(
                _issue(
                    f"{path}.outputType",
                    "output_type_invalid",
                    f"Output type must be one of: {', '.join(sorted(ALLOWED_OUTPUT_TYPES))}.",
                )
            )

        if tool.get("provider", "comfyui") != "comfyui":
            from app.core.media_providers import validate_api_tool
            try:
                validate_api_tool(tool)
            except (ValueError, TypeError) as exc:
                errors.append(_issue(path, "api_tool_invalid", str(exc)))
            continue

        workflow_file = tool.get("workflowFile")
        workflow_path = None
        if not isinstance(workflow_file, str) or not workflow_file.lower().endswith(".json"):
            errors.append(_issue(f"{path}.workflowFile", "workflow_file_invalid", "Workflow file must be a .json filename."))
        elif os.path.basename(workflow_file) != workflow_file:
            errors.append(_issue(f"{path}.workflowFile", "workflow_path_invalid", "Workflow files must live directly inside Orange's workflows folder."))
        else:
            workflow_path = _resolve_workflow_file(workflow_file)
            if workflow_path is None:
                errors.append(_issue(f"{path}.workflowFile", "workflow_file_missing", f"Workflow file '{workflow_file}' was not found."))

        mapping = tool.get("nodeMapping", {})
        if not isinstance(mapping, dict):
            errors.append(_issue(f"{path}.nodeMapping", "mapping_invalid", "nodeMapping must be an object."))
            mapping = {}
        else:
            unknown_mapping_keys = sorted(set(mapping) - ALLOWED_MAPPING_KEYS)
            for key in unknown_mapping_keys:
                errors.append(
                    _issue(
                        f"{path}.nodeMapping.{key}",
                        "mapping_type_unknown",
                        f"'{key}' is not a supported Orange mapping type.",
                    )
                )

            if ("width" in mapping) != ("height" in mapping):
                errors.append(
                    _issue(
                        f"{path}.nodeMapping",
                        "resolution_mapping_incomplete",
                        "Width and height mappings must be configured together.",
                    )
                )

            for mapping_name, mapping_value in mapping.items():
                mapping_path = f"{path}.nodeMapping.{mapping_name}"
                if not isinstance(mapping_value, dict):
                    errors.append(_issue(mapping_path, "mapping_invalid", "Mapping must be an object."))
                    continue
                node_id = mapping_value.get("nodeId")
                field = mapping_value.get("field")
                if not isinstance(node_id, str) or not node_id.strip():
                    errors.append(_issue(f"{mapping_path}.nodeId", "mapping_node_invalid", "Mapping nodeId must be a non-empty string."))
                if not isinstance(field, str) or not field.strip():
                    errors.append(_issue(f"{mapping_path}.field", "mapping_field_invalid", "Mapping field must be a non-empty string."))
                if mapping_name == "seed" and "generateRandom" in mapping_value and not isinstance(mapping_value.get("generateRandom"), bool):
                    errors.append(_issue(f"{mapping_path}.generateRandom", "seed_random_invalid", "generateRandom must be true or false."))

        _validate_aspect_ratios(tool.get("aspectRatios"), f"{path}.aspectRatios", errors)

        if workflow_path and isinstance(mapping, dict):
            try:
                with open(workflow_path, "r", encoding="utf-8") as handle:
                    workflow = json.load(handle)
                structure = validate_workflow_structure(workflow)
                local_mapping = validate_mappings(workflow, mapping)
                for issue in structure["errors"] + local_mapping["errors"]:
                    errors.append(
                        _issue(
                            f"{path}.nodeMapping",
                            issue.get("code", "workflow_invalid"),
                            issue.get("message", "Workflow validation failed."),
                        )
                    )
                for issue in structure["warnings"] + local_mapping["warnings"]:
                    warnings.append(
                        _issue(
                            f"{path}.nodeMapping",
                            issue.get("code", "workflow_warning"),
                            issue.get("message", "Workflow validation warning."),
                        )
                    )
            except (OSError, ValueError) as exc:
                errors.append(_issue(f"{path}.workflowFile", "workflow_json_invalid", f"Could not read workflow JSON: {exc}"))

    for index, tool in enumerate(tools):
        if not isinstance(tool, dict):
            continue
        if tool.get("provider", "comfyui") != "comfyui":
            continue
        path = f"tools[{index}]"
        duration = tool.get("duration")
        control_mapping = tool.get("nodeMapping") if isinstance(tool.get("nodeMapping"), dict) else {}
        if duration is not None:
            valid = isinstance(duration, dict)
            choices = duration.get("options") if valid else None
            valid = valid and isinstance(choices, list) and bool(choices)
            valid = valid and all(isinstance(value, int) and not isinstance(value, bool) and value > 0 for value in choices)
            valid = valid and isinstance(duration.get("default"), int) and not isinstance(duration.get("default"), bool) and duration.get("default") in choices
            valid = valid and all(isinstance(duration.get(key), int) and not isinstance(duration.get(key), bool) and duration[key] > 0 for key in ("frameRate", "frameMultiple"))
            valid = valid and bool(control_mapping.get("duration")) and tool.get("outputType") == "video"
            if not valid:
                errors.append(_issue(f"{path}.duration", "duration_invalid", "Video duration needs positive integer options, a matching default, frameRate, frameMultiple, and a duration mapping."))
        variant_keys = ("imageVariant", "referenceVariant")
        if all(tool.get(key) is not None for key in variant_keys):
            errors.append(_issue(path, "input_variants_conflict", "A tool may have one optional input variant."))
        for variant_key in variant_keys:
            variant = tool.get(variant_key)
            if variant is None:
                continue
            if not isinstance(variant, dict) or any(key in variant for key in variant_keys):
                errors.append(_issue(f"{path}.{variant_key}", "image_variant_invalid", "Optional input configuration must be a single workflow variant."))
                continue
            variant_tool = {**tool, **variant}
            for key in variant_keys:
                variant_tool.pop(key, None)
            variant_mapping = variant_tool.get("nodeMapping") if isinstance(variant_tool.get("nodeMapping"), dict) else {}
            if not variant_mapping.get("image"):
                errors.append(_issue(f"{path}.{variant_key}", "image_variant_no_image", "Alternate workflow must expose an image mapping."))
            if variant_key == "referenceVariant":
                if not control_mapping.get("image") or control_mapping.get("image2") or not variant_mapping.get("image2"):
                    errors.append(_issue(f"{path}.{variant_key}", "reference_variant_invalid", "Optional reference needs a single-image base and a two-image alternate workflow."))
            checked = validate_config({"tools": [variant_tool]})
            for issue in checked["errors"]:
                errors.append({**issue, "path": issue["path"].replace("tools[0]", f"{path}.{variant_key}", 1)})

    modify_tool = config.get("modifyTool")
    if modify_tool:
        if modify_tool not in tools_by_id:
            errors.append(_issue("modifyTool", "modify_tool_missing", f"Modify tool '{modify_tool}' does not exist."))
        elif not _accepts_image(tools_by_id[modify_tool]):
            errors.append(_issue("modifyTool", "modify_tool_no_image", "Modify tool must expose Orange's image mapping."))

    return {"errors": errors, "warnings": warnings}
