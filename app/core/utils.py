import io
import subprocess
import tempfile
from pathlib import Path
from typing import Tuple

from PIL import Image, ImageOps


def _clean_png(data: bytes) -> bytes:
    # Preserve the pixel data, transparency and APNG frame control verbatim.
    keep = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"acTL", b"fcTL", b"fdAT"}
    offset = 8
    result = bytearray(data[:offset])
    while offset + 12 <= len(data):
        kind = data[offset+4:offset+8]
        end = offset + 12 + int.from_bytes(data[offset:offset+4], "big")
        if end > len(data):
            break
        if kind in keep:
            result.extend(data[offset:end])
        if kind == b"IEND":
            return bytes(result)
        offset = end
    raise ValueError("Invalid PNG output.")


def _webp_chunks(data: bytes, offset: int, size: int, *, frame=False) -> bytearray:
    keep = {b"VP8 ", b"VP8L", b"ALPH"}
    if not frame:
        keep.update((b"VP8X", b"ANIM", b"ANMF"))
    body = bytearray()
    while offset + 8 <= size:
        kind = data[offset:offset+4]
        length = int.from_bytes(data[offset+4:offset+8], "little")
        end = offset + 8 + length + length % 2
        if end > size:
            raise ValueError("Invalid WebP output.")
        if kind in keep:
            payload = bytearray(data[offset+8:offset+8+length])
            if kind == b"VP8X":
                if length != 10:
                    raise ValueError("Invalid WebP header.")
                payload[0] &= ~0x2C  # ICC, EXIF and XMP flags.
            if kind == b"ANMF":
                if length < 16:
                    raise ValueError("Invalid WebP frame.")
                payload = payload[:16] + _webp_chunks(data, offset + 24, offset + 8 + length, frame=True)
            body.extend(kind + len(payload).to_bytes(4, "little") + payload)
            if len(payload) % 2:
                body.append(0)
        offset = end
    if offset != size:
        raise ValueError("Invalid WebP output.")
    return body


def _clean_webp(data: bytes) -> bytes:
    size = int.from_bytes(data[4:8], "little") + 8
    if size > len(data) or size < 12:
        raise ValueError("Invalid WebP output.")
    body = b"WEBP" + _webp_chunks(data, 12, size)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def _gif_subblocks_end(data: bytes, offset: int) -> int:
    while offset < len(data):
        size = data[offset]
        offset += size + 1
        if size == 0:
            return offset
    raise ValueError("Invalid GIF output.")


def _clean_gif(data: bytes) -> bytes:
    def palette_size(flags):
        return 3 * (2 << (flags & 7)) if flags & 0x80 else 0

    if len(data) < 13:
        raise ValueError("Invalid GIF output.")
    offset = 13 + palette_size(data[10])
    result = bytearray(data[:offset])
    while offset < len(data):
        marker = data[offset]
        if marker == 0x3B:
            return bytes(result) + b";"
        if marker == 0x2C and offset + 10 < len(data):
            end = _gif_subblocks_end(data, offset + 11 + palette_size(data[offset+9]))
            result.extend(data[offset:end])
        elif marker == 0x21 and offset + 2 < len(data):
            label = data[offset+1]
            end = _gif_subblocks_end(data, offset + 2)
            if label == 0x01 or (label == 0xF9 and end == offset + 8 and data[offset+2] == 4):
                result.extend(data[offset:end])
            elif label == 0xFF and end == offset + 19 and data[offset+2] == 11:
                if data[offset+3:offset+14] in {b"NETSCAPE2.0", b"ANIMEXTS1.0"} and data[offset+14:offset+16] == b"\x03\x01":
                    result.extend(data[offset:end])
        else:
            break
        offset = end
    raise ValueError("Invalid GIF output.")


def strip_metadata(image_bytes: bytes) -> Tuple[bytes, str]:
    """Strip metadata while preserving the source image format where practical.

    Returns a tuple of (clean_bytes, media_type).
    """
    with Image.open(io.BytesIO(image_bytes)) as img:
        source_format = (img.format or "PNG").upper()

        if source_format == "GIF":
            return _clean_gif(image_bytes), "image/gif"
        animated = getattr(img, "is_animated", False)
        orientation = img.getexif().get(274, 1)
        if source_format == "PNG" and (animated or orientation == 1):
            return _clean_png(image_bytes), "image/png"
        if source_format == "WEBP" and (animated or orientation == 1):
            return _clean_webp(image_bytes), "image/webp"

        out_io = io.BytesIO()
        clean = ImageOps.exif_transpose(img)
        # Construct encoder inputs without inherited EXIF, comments or profiles.
        transparency = "transparency" in clean.info or "A" in clean.getbands()
        if clean.mode == "P" or transparency:
            clean = clean.convert("RGBA" if transparency else "RGB")
        clean.info.clear()

        if source_format == "JPEG":
            clean.convert("RGB").save(out_io, format="JPEG", quality=95, optimize=True)
            return out_io.getvalue(), "image/jpeg"

        if source_format == "WEBP":
            clean.save(out_io, format="WEBP", lossless=True)
            return out_io.getvalue(), "image/webp"

        # Default to PNG so transparency and lossless pixel data are retained.
        clean.save(out_io, format="PNG")
        return out_io.getvalue(), "image/png"


_REMUX_FORMATS = {
    ".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".ogg": "ogg", ".oga": "ogg",
    ".opus": "ogg", ".aac": "aac", ".m4a": "mov", ".webm": "matroska", ".mkv": "matroska",
    ".mov": "mov", ".avi": "avi",
}


def scrub_audio_video(data: bytes, filename: str) -> bytes:
    """Remove container/stream tags and attachments while keeping encoded media."""
    suffix = Path(filename).suffix.lower()
    if suffix not in _REMUX_FORMATS:
        raise ValueError("Orange cannot remove metadata from this media format.")
    with tempfile.TemporaryDirectory(prefix="orange-scrub-") as directory:
        source = Path(directory) / f"source{suffix}"
        target = Path(directory) / f"clean{suffix}"
        source.write_bytes(data)
        subprocess.run([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file,pipe",
            "-f", _REMUX_FORMATS[suffix], "-i", str(source), "-map", "0:V?", "-map", "0:a?", "-map", "0:s?", "-c", "copy",
            "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", str(target),
        ], check=True, capture_output=True, timeout=60)
        return target.read_bytes()


def metadata_scrubbing_enabled() -> bool:
    from app.core.config import load_config
    return load_config().get("scrubMetadata", True) is not False


def scrub_output(data: bytes, filename: str, media_type: str) -> Tuple[bytes, str]:
    if media_type.startswith("image/"):
        return strip_metadata(data)
    if media_type == "video/mp4":
        from app.core.media_jobs import _scrub_mp4
        from app.core.media_providers import ProviderError
        try:
            return _scrub_mp4(data), media_type
        except ProviderError as exc:
            raise ValueError(str(exc)) from None
    if media_type.startswith(("audio/", "video/")):
        return scrub_audio_video(data, filename), media_type
    raise ValueError("Unsupported media format.")
