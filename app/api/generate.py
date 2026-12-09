import io
import os

from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

MAX_UPLOAD_MB = int(os.environ.get("ORANGE_MAX_UPLOAD_MB", "50"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_PROMPT_CHARS = int(os.environ.get("ORANGE_MAX_PROMPT_CHARS", "10000"))
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_IMAGE_PIXELS = 40_000_000


async def _read_validated_image(upload_file: UploadFile) -> tuple[str, bytes, str]:
    """Read an uploaded image with size/type validation and a safe filename."""
    if upload_file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported image format. Use JPEG, PNG, WebP, or GIF.")

    await upload_file.seek(0)
    data = bytearray()
    while True:
        chunk = await upload_file.read(1024 * 1024)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"Image exceeds the {MAX_UPLOAD_MB} MB upload limit.")

    if not data:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")

    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(status_code=400, detail="Unsupported image format. Use JPEG, PNG, WebP, or GIF.")
            if img.width * img.height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=400, detail="Uploaded image dimensions exceed the pixel limit.")
            img.verify()
    except HTTPException:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid image.")

    raw_name = str(upload_file.filename or "upload.png").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not raw_name or raw_name in {".", ".."}:
        raw_name = "upload.png"
    return raw_name, bytes(data), upload_file.content_type
