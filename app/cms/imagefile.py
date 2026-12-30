"""Checking and storing images uploaded through the website-content screens.

The type is read from the file's first bytes, never from its name or the
browser's guess, and the stored copy carries that detected content type, so
a renamed script can't be served from the bucket as an image.
"""
import io
import struct
import uuid

from werkzeug.datastructures import FileStorage

from ..storage import get_storage

_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"GIF87a", "gif", "image/gif"),
    (b"GIF89a", "gif", "image/gif"),
    (b"\x00\x00\x01\x00", "ico", "image/x-icon"),
)
TYPE_NAMES = {"png": "PNG", "jpg": "JPG", "webp": "WebP", "gif": "GIF", "ico": "ICO"}


def sniff(data: bytes):
    """(ext, mime) from the file's magic bytes, or (None, None)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    for sig, ext, mime in _SIGNATURES:
        if data.startswith(sig):
            return ext, mime
    return None, None


def png_size(data: bytes):
    """Width and height from a PNG's IHDR chunk (always the first chunk)."""
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def ico_size(data: bytes):
    """Largest image in an .ico directory (0 in a dimension byte means 256)."""
    if len(data) < 6:
        return None
    count = struct.unpack("<H", data[4:6])[0]
    best = 0
    for i in range(min(count, 64)):
        entry = data[6 + i * 16: 6 + i * 16 + 16]
        if len(entry) < 16:
            break
        best = max(best, entry[0] or 256)
    return (best, best) if best else None


def read_image(fs: FileStorage, *, max_bytes: int, allowed: set):
    """Read and check an upload. Returns (bytes, ext, mime); raises ValueError."""
    data = fs.read()
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"That file is {len(data) / 1048576:.1f} MB. Keep it under {max_bytes / 1048576:g} MB.")
    ext, mime = sniff(data)
    if ext not in allowed:
        names = [TYPE_NAMES[e] for e in ("png", "webp", "jpg", "gif", "ico") if e in allowed]
        raise ValueError("Use a " + (", ".join(names[:-1]) + " or " + names[-1] if len(names) > 1 else names[0]) + " file.")
    return data, ext, mime


def store_image(data: bytes, ext: str, mime: str, subdir: str) -> str:
    """Save through the active storage backend; returns the stored path."""
    clean = FileStorage(stream=io.BytesIO(data), filename=f"{uuid.uuid4().hex}.{ext}", content_type=mime)
    return get_storage().save(clean, subdir, clean.filename)
