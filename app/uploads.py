import uuid

from .storage import get_storage

ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
# mp4 first because it is the only container every browser plays; webm is
# accepted for anyone who already has one. No .mov - Safari will play it but
# Chrome and Firefox will not, and a banner film that works on the uploader's
# laptop and nowhere else is worse than a rejected upload.
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "webm"}
VIDEO_CONTENT_TYPES = {"mp4": "video/mp4", "webm": "video/webm"}

# Ceiling for a direct-to-bucket film upload. A muted banner loop should be a
# few MB; this only stops someone uploading the raw camera file.
MAX_VIDEO_BYTES = 200 * 1024 * 1024


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def save_image(file_storage, subdir: str) -> str:
    """Save an uploaded image via the active storage backend, return its URL.

    Local dev writes to disk under UPLOAD_FOLDER; in production (STORAGE_BACKEND=s3)
    this instead uploads to the configured bucket. Callers never need to care which.
    """
    ext = _extension(file_storage.filename or "")
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Unsupported image type.")

    filename = f"{uuid.uuid4().hex}.{ext}"
    return get_storage().save(file_storage, subdir, filename)


def delete_upload(url: str) -> None:
    """Remove a previously uploaded file, wherever the active backend put it.

    A no-op for any URL the current backend doesn't recognize as its own
    (e.g. an external path an admin typed into the URL field by hand).
    """
    if not url:
        return
    get_storage().delete(url)


def save_video(file_storage, subdir: str) -> str:
    """Save an uploaded banner film via the active storage backend.

    Same contract as `save_image`, different allow-list. Kept separate rather
    than widening `save_image` so an image field cannot be handed a 40MB mp4
    by accident.
    """
    ext = _extension(file_storage.filename or "")
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video type. Use MP4 or WebM.")

    filename = f"{uuid.uuid4().hex}.{ext}"
    return get_storage().save(file_storage, subdir, filename)


def start_video_upload(filename: str, size: int, origin: str, subdir: str) -> dict:
    """Begin a direct browser -> storage upload of a banner film.

    Returns {"upload_url", "path"}. `upload_url` is None on local disk, where
    the browser sends the file back to this app instead. `path` is what gets
    stored on the slide once the upload has finished.
    """
    ext = _extension(filename or "")
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video type. Use MP4 or WebM.")
    if not size or size <= 0:
        raise ValueError("The file is empty.")
    if size > MAX_VIDEO_BYTES:
        raise ValueError(f"Video is over {MAX_VIDEO_BYTES // (1024 * 1024)} MB. Compress it first.")
    name = f"{uuid.uuid4().hex}.{ext}"
    url, path = get_storage().start_upload(subdir, name, VIDEO_CONTENT_TYPES[ext], size, origin)
    return {"upload_url": url, "path": path}


def upload_exists(url: str) -> bool:
    """True once a file the active backend owns is actually stored."""
    return bool(url) and get_storage().exists(url)
