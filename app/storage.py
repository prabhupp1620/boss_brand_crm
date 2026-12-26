"""Pluggable file storage — local disk in development, a Google Cloud
Storage bucket in production (an S3-compatible backend is also available). Selected by the STORAGE_BACKEND config value; both
backends expose the same save()/delete()/owns() so app/uploads.py (and
everything above it) never needs to know which one is active.
"""
import os

from flask import current_app


class LocalStorage:
    """Saves under UPLOAD_FOLDER, served back out by the /uploads/<subdir>/<file> route."""

    def save(self, file_storage, subdir: str, filename: str) -> str:
        folder = os.path.join(current_app.config["UPLOAD_FOLDER"], subdir)
        os.makedirs(folder, exist_ok=True)
        file_storage.save(os.path.join(folder, filename))
        return f"/uploads/{subdir}/{filename}"

    def start_upload(self, subdir: str, filename: str, content_type: str, size: int, origin: str):
        """No bucket to hand the browser to: it PUTs the file back to this app
        (hero_slides.local_video_put), which calls write_stream()."""
        return None, f"/uploads/{subdir}/{filename}"

    def write_stream(self, subdir: str, filename: str, stream) -> None:
        folder = os.path.join(current_app.config["UPLOAD_FOLDER"], subdir)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, filename), "wb") as fh:
            while chunk := stream.read(1024 * 1024):
                fh.write(chunk)

    def _path(self, url: str) -> str:
        subdir, _, filename = url.split("/uploads/", 1)[-1].rpartition("/")
        return os.path.join(current_app.config["UPLOAD_FOLDER"], subdir, filename)

    def exists(self, url: str) -> bool:
        return self.owns(url) and os.path.isfile(self._path(url))

    def owns(self, url: str) -> bool:
        return bool(url) and url.startswith("/uploads/")

    def delete(self, url: str) -> None:
        if not self.owns(url):
            return
        path = self._path(url)
        try:
            os.remove(path)
        except OSError:
            pass


class S3Storage:
    """Saves to an S3-compatible bucket — AWS S3, DigitalOcean Spaces, MinIO, etc.

    Configure via S3_BUCKET, S3_REGION, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY.
    S3_ENDPOINT_URL is only needed for non-AWS S3-compatible services.
    S3_PUBLIC_BASE_URL overrides the returned URL's domain (e.g. a CDN in
    front of the bucket) — leave blank to use the bucket's own URL.
    """

    def _client(self):
        import boto3  # lazy: local dev never needs boto3 installed

        return boto3.client(
            "s3",
            region_name=current_app.config.get("S3_REGION") or None,
            endpoint_url=current_app.config.get("S3_ENDPOINT_URL") or None,
            aws_access_key_id=current_app.config.get("S3_ACCESS_KEY_ID") or None,
            aws_secret_access_key=current_app.config.get("S3_SECRET_ACCESS_KEY") or None,
        )

    def _base_url(self) -> str:
        base = current_app.config.get("S3_PUBLIC_BASE_URL")
        if base:
            return base.rstrip("/")
        bucket = current_app.config["S3_BUCKET"]
        endpoint = current_app.config.get("S3_ENDPOINT_URL")
        if endpoint:
            return f"{endpoint.rstrip('/')}/{bucket}"
        return f"https://{bucket}.s3.{current_app.config.get('S3_REGION')}.amazonaws.com"

    def save(self, file_storage, subdir: str, filename: str) -> str:
        bucket = current_app.config["S3_BUCKET"]
        key = f"{subdir}/{filename}"
        self._client().upload_fileobj(
            file_storage.stream,
            bucket,
            key,
            ExtraArgs={
                "ContentType": file_storage.mimetype or "application/octet-stream",
                "ACL": "public-read",
            },
        )
        return f"{self._base_url()}/{key}"

    def start_upload(self, subdir: str, filename: str, content_type: str, size: int, origin: str):
        raise ValueError("Direct video upload needs the GCS or local backend.")

    def exists(self, url: str) -> bool:
        return self.owns(url)

    def owns(self, url: str) -> bool:
        return bool(url) and url.startswith(self._base_url() + "/")

    def delete(self, url: str) -> None:
        if not self.owns(url):
            return
        key = url[len(self._base_url()) + 1:]
        try:
            self._client().delete_object(Bucket=current_app.config["S3_BUCKET"], Key=key)
        except Exception:
            pass




class GCSStorage:
    """Writes to a Google Cloud Storage bucket, alongside the API.

    Deliberately mirrors boss_brand_api/app/core/storage.py: objects use the
    key `uploads/<subdir>/<filename>` and the value stored in the database is
    the *relative* path `/uploads/<subdir>/<filename>`. Both services share
    one bucket and one database, so the layout has to match — and because the
    stored value is relative, switching between local disk and the bucket
    needs no data migration.

    Configure GCS_BUCKET, optionally GCS_PUBLIC_BASE_URL (a CDN or custom
    domain in front of it) and GCS_CREDENTIALS_FILE (blank falls back to
    GOOGLE_APPLICATION_CREDENTIALS or workload identity).
    """

    def _bucket(self):
        from google.cloud import storage  # lazy: local dev needs no SDK

        credentials_file = current_app.config.get("GCS_CREDENTIALS_FILE")
        if credentials_file:
            client = storage.Client.from_service_account_json(credentials_file)
        else:
            client = storage.Client()
        return client.bucket(current_app.config["GCS_BUCKET"])

    def save(self, file_storage, subdir: str, filename: str) -> str:
        key = f"uploads/{subdir}/{filename}"
        blob = self._bucket().blob(key)
        # Set the type explicitly: without it the browser gets a download
        # rather than an inline image. No predefined ACL — new buckets use
        # uniform bucket-level access, where public reads are granted once on
        # the bucket instead of per object.
        blob.upload_from_file(
            file_storage.stream,
            content_type=file_storage.mimetype or "application/octet-stream",
        )
        return f"/{key}"

    def start_upload(self, subdir: str, filename: str, content_type: str, size: int, origin: str):
        """Open a resumable upload session the browser can PUT the file to.

        Large files (banner films) cannot come through the app: Cloud Run caps
        a request body at 32 MB. The session URL is a one-object, one-size,
        time-limited grant, and passing `origin` makes GCS answer the
        browser's CORS preflight for it - so the bucket needs no CORS config.
        """
        key = f"uploads/{subdir}/{filename}"
        url = self._bucket().blob(key).create_resumable_upload_session(
            content_type=content_type, size=size, origin=origin
        )
        return url, f"/{key}"

    def exists(self, url: str) -> bool:
        return self.owns(url) and self._bucket().blob(url.lstrip("/")).exists()

    def owns(self, url: str) -> bool:
        return bool(url) and url.startswith("/uploads/")

    def delete(self, url: str) -> None:
        if not self.owns(url):
            return
        try:
            self._bucket().blob(url.lstrip("/")).delete()
        except Exception:  # noqa: BLE001 — a missing object is not an error
            pass


def media_url(path: str | None) -> str | None:
    """Resolve a stored image path to something a browser can load.

    Stored values are relative (`/uploads/collections/x.png`). On local disk
    this app's own /uploads route serves them, so the path is already right.
    With the bucket active they have to be prefixed with the bucket or CDN
    origin — the same job `absolute()` does on the API side.

    Anything already absolute is returned untouched. Every relative path is
    resolved against the bucket — it mirrors all three prefixes the database
    uses (/uploads/ for CRM uploads, /products/ and /categories/ for the
    artwork that ships with the website), which is the same rule the API's
    images.absolute() applies.
    """
    if not path:
        return path
    if path.startswith(("http://", "https://", "//")):
        return path
    if current_app.config.get("STORAGE_BACKEND") != "gcs":
        return path
    if not path.startswith("/"):
        path = f"/{path}"

    base = current_app.config.get("GCS_PUBLIC_BASE_URL")
    if not base:
        base = f"https://storage.googleapis.com/{current_app.config.get('GCS_BUCKET')}"
    return f"{base.rstrip('/')}{path}"


def get_storage():
    backend = current_app.config.get("STORAGE_BACKEND", "local")
    if backend == "gcs":
        return GCSStorage()
    if backend == "s3":
        return S3Storage()
    return LocalStorage()
