import os
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key")

    # Public website, for "view on site" links from Website content screens.
    WEBSITE_URL = os.getenv("WEBSITE_URL", "https://bossbrand.in").rstrip("/")

    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "3306")
    DB_NAME = os.getenv("DB_NAME", "boss_brand")
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")

    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Pools are small on purpose: every Cloud Run instance opens its own, and
    # db-f1-micro allows only ~25 connections in total. Raise these together
    # with the instance size, not before.
    DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "2"))
    DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "1"))

    # Cloud SQL with sslMode=ENCRYPTED_ONLY sets require_secure_transport=ON,
    # and PyMySQL does not negotiate TLS unless it is handed an ssl argument.
    # Set DB_SSL=false against a local MySQL that speaks plaintext.
    DB_SSL = os.getenv("DB_SSL", "false").lower() in ("1", "true", "yes")

    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,   # drop stale connections instead of erroring
        "pool_recycle": 280,     # under MySQL's default wait_timeout
        "pool_size": DB_POOL_SIZE,
        "max_overflow": DB_MAX_OVERFLOW,
        # The private VPC address has no hostname to verify and no public CA
        # chain, so the transport is encrypted without certificate checks.
        "connect_args": ({"ssl": {"check_hostname": False}} if DB_SSL else {}),
    }

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DURATION = 60 * 60 * 24 * 14  # 14 days

    # Bootstrap admin, used by the `flask seed` command
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@bossbrand.ai")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin@123")
    ADMIN_NAME = os.getenv("ADMIN_NAME", "Boss Brand Admin")

    # File storage for uploaded collection/product images — local disk here in
    # development; set STORAGE_BACKEND=gcs (+ the GCS_* values) in production to
    # write to the shared bucket instead. See app/storage.py.
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB request body cap

    # Google Cloud Storage (production). Same variable names as the API's
    # .env so one bucket and one set of credentials serves both services.
    GCS_BUCKET = os.getenv("GCS_BUCKET", "")
    GCS_PUBLIC_BASE_URL = os.getenv("GCS_PUBLIC_BASE_URL", "")  # CDN/custom domain; blank = bucket URL
    GCS_CREDENTIALS_FILE = os.getenv("GCS_CREDENTIALS_FILE", "")  # blank = GOOGLE_APPLICATION_CREDENTIALS

    S3_BUCKET = os.getenv("S3_BUCKET", "")
    S3_REGION = os.getenv("S3_REGION", "us-east-1")
    S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL", "")  # only for non-AWS S3-compatible services
    S3_ACCESS_KEY_ID = os.getenv("S3_ACCESS_KEY_ID", "")
    S3_SECRET_ACCESS_KEY = os.getenv("S3_SECRET_ACCESS_KEY", "")
    S3_PUBLIC_BASE_URL = os.getenv("S3_PUBLIC_BASE_URL", "")  # e.g. a CDN in front of the bucket
