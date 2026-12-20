# DrishtiAI AI service: FastAPI (server.py) + pipeline package + FFprobe.
# Secrets are supplied at run time (ECS task secrets or --env-file), never baked into the image.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    ANALYSIS_ROOT=/data/analysis LESSON_ROOT=/data/review LESSON_DB=/data/lessons.sqlite

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10001 --home /app app \
 && mkdir -p /data && chown app /data

WORKDIR /app
COPY requirements.txt requirements-service.txt ./
RUN pip install -r requirements-service.txt

COPY --chown=app:app pipeline ./pipeline
COPY --chown=app:app video_service ./video_service
COPY --chown=app:app contracts ./contracts
COPY --chown=app:app examples ./examples
COPY --chown=app:app server.py live_bridge.py ./

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://127.0.0.1:8000/health || exit 1
# One worker: analyses are bounded by MAX_CONCURRENT_ANALYSES inside the process and the lesson
# service keeps per-lesson state in memory (see docs/LESSON_DEPLOYMENT.md).
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "30"]
