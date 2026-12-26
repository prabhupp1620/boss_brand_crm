# Boss Brand CRM — Flask admin panel.
# Built for Cloud Run: listens on $PORT, runs as a non-root user, and holds no
# credentials. In production the GCS backend authenticates through the service
# account attached to the revision, so GCS_CREDENTIALS_FILE stays unset.
FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Build deps for cryptography/PyMySQL wheels; dropped from the final image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

# Dependencies first: this layer is cached until requirements.txt changes,
# so ordinary code edits rebuild in seconds.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && apt-get purge -y build-essential \
 && apt-get autoremove -y

COPY . .

# Run unprivileged — a container escape should not land on root.
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

# Cloud Run injects PORT (8080); the default keeps `docker run` working locally.
ENV PORT=8080
EXPOSE 8080

# 2 workers x 4 threads suits an admin panel: plenty for a handful of staff,
# small enough for a 512Mi revision. Timeout covers slow image uploads.
CMD exec gunicorn \
      --bind "0.0.0.0:${PORT}" \
      --workers 2 \
      --threads 4 \
      --timeout 120 \
      --access-logfile - \
      --error-logfile - \
      run:app
