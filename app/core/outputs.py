import json
import mimetypes
import os
from typing import Any, Dict, Iterable, List, Optional


MIME_OVERRIDES = {
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
}

MEDIA_KEYS = ("images", "gifs", "video", "videos", "audio")
ALLOWED_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
ALLOWED_VIDEO_ANIMATION_MIMES = {"image/gif", "image/webp"}


def guess_media_type(filename: str, fallback: Optional[str] = None) -> str:
    suffix = os.path.splitext(str(filename or ""))[1].lower()
    if suffix in MIME_OVERRIDES:
        return MIME_OVERRIDES[suffix]
    guessed, _ = mimetypes.guess_type(str(filename or ""))
    if guessed:
        return guessed
    clean_fallback = str(fallback or "").split(";", 1)[0].strip()
    return clean_fallback or "application/octet-stream"


def _dedupe_key(item: Dict[str, Any]) -> tuple:
    return (
        item.get("filename", ""),
        item.get("subfolder", ""),
        item.get("type", "output"),
    )


def _iter_items(outputs: Dict[str, Any], keys: Iterable[str]):
    for node_id, output_data in outputs.items():
        if not isinstance(output_data, dict):
            continue
        for source_key in keys:
            values = output_data.get(source_key, [])
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, dict) or not value.get("filename"):
                    continue
                yield str(node_id), source_key, value


def collect_media_outputs(outputs: Dict[str, Any], output_type: str) -> List[Dict[str, Any]]:
    """Flatten Comfy outputs into stable media entries for one Orange output type."""
    requested = str(output_type or "image").lower()
    if requested == "image":
        keys = ("images", "gifs")
    elif requested == "video":
        # GIF/WebP animation nodes commonly publish under `gifs`. Do not treat an
        # ordinary static image as a video fallback merely because a video tool was used.
        keys = ("video", "videos", "gifs", "images")
    elif requested == "audio":
        keys = ("audio",)
    else:
        return []

    seen = set()
    result: List[Dict[str, Any]] = []
    for node_id, source_key, item in _iter_items(outputs, keys):
        media_type = guess_media_type(item.get("filename", ""))
        if requested == "video" and source_key == "images" and not media_type.startswith("video/"):
            continue
        if requested == "video" and not (media_type.startswith("video/") or media_type in ALLOWED_VIDEO_ANIMATION_MIMES):
            continue
        if requested == "audio" and not media_type.startswith("audio/"):
            continue
        if requested == "image" and media_type not in ALLOWED_IMAGE_MIMES:
            continue

        key = _dedupe_key(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            {
                "index": len(result),
                "node_id": node_id,
                "source_key": source_key,
                "filename": item["filename"],
                "subfolder": item.get("subfolder", ""),
                "type": item.get("type", "output"),
                "media_type": media_type,
            }
        )
    return result


def extract_text_output(outputs: Dict[str, Any]) -> Optional[str]:
    for output_data in outputs.values():
        if not isinstance(output_data, dict):
            continue
        for key in ("text", "string", "messages"):
            value = output_data.get(key)
            if value in (None, "", []):
                continue
            if isinstance(value, list):
                value = value[0] if value else ""
            if isinstance(value, dict):
                for candidate in ("text", "content", "message"):
                    if value.get(candidate):
                        value = value[candidate]
                        break
            if isinstance(value, (str, int, float, bool)):
                return str(value)
    return None


def snapshot_comfy_outputs(outputs: Any) -> Dict[str, Any]:
    """Keep the output references Orange can serve after ComfyUI forgets a job."""
    if not isinstance(outputs, dict):
        return {}

    snapshot = {}
    for output_type in ("image", "video", "audio"):
        items = collect_media_outputs(outputs, output_type)
        if items:
            snapshot[output_type] = items
    text = extract_text_output(outputs)
    if text is not None:
        snapshot["text"] = text
    return snapshot


def team_comfy_output_folder(job_id: str) -> str:
    return f"Orange/{job_id}"


def team_comfy_outputs(snapshot: dict, job_id: str) -> dict:
    """Keep only files in this job's output folder and inline text."""
    folder = team_comfy_output_folder(job_id)
    scoped = {"text": snapshot["text"]} if "text" in snapshot else {}
    for output_type in ("image", "video", "audio"):
        items = []
        for item in snapshot.get(output_type, []):
            subfolder, filename = item["subfolder"], item["filename"]
            if (isinstance(subfolder, str) and subfolder.replace("\\", "/") == folder
                    and isinstance(filename, str) and not any(char in filename for char in "/\\:\x00")
                    and filename not in {"", ".", ".."}
                    and item["type"] in ("output", "temp")):
                items.append({**item, "index": len(items)})
        if items:
            scoped[output_type] = items
    return scoped


def technical_execution_error(event_data: dict) -> str:
    details = {
        "node_id": event_data.get("node_id"),
        "node_type": event_data.get("node_type"),
        "exception_type": event_data.get("exception_type"),
        "exception_message": event_data.get("exception_message"),
        "traceback": event_data.get("traceback"),
    }
    return json.dumps({key: value for key, value in details.items() if value}, ensure_ascii=False, default=str)[:8000]


def history_record_state(record: dict):
    """Return (state, technical_error) for a ComfyUI history record."""
    if not isinstance(record, dict):
        return None, None

    status = record.get("status") if isinstance(record.get("status"), dict) else {}
    messages = status.get("messages", []) if isinstance(status, dict) else []

    if isinstance(messages, list):
        for item in reversed(messages):
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            event_type = item[0]
            event_data = item[1] if isinstance(item[1], dict) else {}
            if event_type == "execution_error":
                return "error", technical_execution_error(event_data)
            if event_type == "execution_interrupted":
                return "interrupted", json.dumps(event_data, ensure_ascii=False, default=str)[:8000]

    if status.get("status_str") == "error":
        return "error", json.dumps(status, ensure_ascii=False, default=str)[:8000]
    if status.get("completed") is True:
        return "completed", None
    if record.get("outputs"):
        return "completed", None
    return None, None
