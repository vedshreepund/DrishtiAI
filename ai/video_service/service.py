"""Analysis job runner: download, inspect, analyse with the pipeline, normalise, cache by jobId, clean up."""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from pipeline.errors import ConfigurationError, OutputValidationError, PipelineError, ProviderError

from .contracts import VideoAnalysisInput, VideoAnalysisOutput
from .errors import ServiceError
from .media import probe
from .storage import ObjectStorage
from .uploaded_video import (GeminiUploadedVideoObserver, UploadedVideoMetadata, UploadedVideoRef, analyse,
                             delete_from_gemini, file_version, policy_for, upload_to_gemini)

logger = logging.getLogger("drishtiai.video_service")
EXTENSIONS = {"video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}


class AnalysisService:
    """One instance per process. Analyses are serialised per job and bounded across jobs."""

    def __init__(self, *, env: dict[str, str] | None = None, storage: ObjectStorage | None = None,
                 observer_factory=None) -> None:
        self.env = dict(os.environ if env is None else env)
        root = Path(self.env.get("ANALYSIS_ROOT", Path(__file__).resolve().parents[1] / "analysis_data"))
        self.results = root / "results"
        self.cache = root / "provider_cache"
        self.results.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.max_duration_ms = int(self.env.get("MAX_VIDEO_DURATION_SECONDS", "900")) * 1000
        self.max_analysis_ms = int(self.env.get("MAX_ANALYSIS_SECONDS", "900")) * 1000
        self.model = (self.env.get("DRISHTIAI_VIDEO_MODEL") or self.env.get("DRISHTIAI_INTENT_MODEL") or "").strip()
        self._storage = storage
        self._observer_factory = observer_factory or self._gemini_observer
        self._slots = threading.BoundedSemaphore(max(1, int(self.env.get("MAX_CONCURRENT_ANALYSES", "1"))))
        self._job_locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        # Derived text stays on this host only long enough to make retries free (retention policy).
        self.retention_seconds = float(self.env.get("ANALYSIS_CACHE_DAYS", "7")) * 86400

    def prune(self, now: float | None = None) -> int:
        """Delete cached results and provider observations older than ANALYSIS_CACHE_DAYS."""
        cutoff = (now or time.time()) - self.retention_seconds
        removed = 0
        for folder in (self.results, self.cache):
            for path in folder.glob("*.json"):
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink()
                        removed += 1
                except FileNotFoundError:
                    pass
        return removed

    @property
    def storage(self) -> ObjectStorage:
        if self._storage is None:
            self._storage = ObjectStorage(self.env)
        return self._storage

    def _gemini_observer(self):
        if not self.model:
            raise ServiceError("AI_NOT_CONFIGURED", "Set DRISHTIAI_VIDEO_MODEL (or DRISHTIAI_INTENT_MODEL).", 503)
        return GeminiUploadedVideoObserver(self.model, cache_dir=self.cache,
                                           max_calls=int(self.env.get("MAX_MODEL_CALLS_PER_VIDEO", "20")))

    def readiness(self) -> dict:
        checks = {"ffprobe": bool(shutil.which("ffprobe")), "videoModel": self.model.lower() not in ("", "set-me"),
                  "geminiKey": self.env.get("GEMINI_API_KEY", "").strip().lower() not in ("", "set-me"),
                  "internalKey": len(self.env.get("AI_SERVICE_API_KEY", "")) >= 16}
        try:
            self.storage
            checks["storage"] = True
        except ServiceError:
            checks["storage"] = False
        return checks

    def _lock_for(self, job_id: str) -> threading.Lock:
        with self._guard:
            return self._job_locks.setdefault(job_id, threading.Lock())

    def _result_path(self, job_id: str) -> Path:
        safe = "".join(ch for ch in job_id if ch.isalnum() or ch in "_-")[:100]
        return self.results / f"{safe}.json"

    def analyse(self, request: VideoAnalysisInput) -> VideoAnalysisOutput:
        self.prune()
        with self._lock_for(request.jobId):
            cached = self._result_path(request.jobId)
            if cached.is_file():
                stored = VideoAnalysisOutput.model_validate_json(cached.read_text(encoding="utf-8"))
                if stored.videoId == request.videoId:
                    logger.info("analysis cache hit job=%s", request.jobId)
                    return stored
            if not self._slots.acquire(timeout=float(self.env.get("ANALYSIS_QUEUE_WAIT_SECONDS", "600"))):
                raise ServiceError("AI_BUSY", "The AI service is busy with other videos. Retry later.", 503)
            try:
                output = self._run(request)
            finally:
                self._slots.release()
            if output.status != "failed":
                cached.write_text(output.model_dump_json(), encoding="utf-8")
            return output

    def _run(self, request: VideoAnalysisInput) -> VideoAnalysisOutput:
        started = time.monotonic()
        config = request.analysisConfig
        workdir = Path(tempfile.mkdtemp(prefix="drishtiai-analysis-"))
        observer, remote = None, None
        try:
            local = workdir / ("source" + EXTENSIONS[request.source.contentType])
            self.storage.download(request.source.objectKey, local)
            info = probe(local)
            if info.duration_ms > self.max_duration_ms:
                raise ServiceError("VIDEO_TOO_LONG", "The video is longer than the configured limit.", 422,
                                   retryable=False)
            transcript = self.storage.read_json(request.transcriptObjectKey)
            segments = [s for s in transcript.get("segments", []) if isinstance(s, dict)
                        and {"startTime", "endTime", "text"} <= s.keys()]
            if not (config.generateDescriptions and config.detectVisualGaps):
                return self._output(request, [], "completed", 0, 0, 0, 0, started)

            observer = self._observer_factory()
            remote_name, uri = upload_to_gemini(observer.client, local, request.source.contentType)
            remote = remote_name
            ref = UploadedVideoRef(UploadedVideoMetadata(request.videoId, info.duration_ms, file_version(local)),
                                   uri, request.source.contentType)
            result = analyse(ref, observer, segments=segments, frames=[f.model_dump() for f in request.frames],
                             verbosity=config.verbosity, max_descriptions=config.maxDescriptions,
                             policy=policy_for(info.duration_ms, self.max_analysis_ms))
            frames_sampled = int(result.analysed_ms / 1000 * observer.fps)
            return self._output(request, result.descriptions, result.status, frames_sampled, result.gaps,
                                result.rejected, len(request.frames), started)
        except ProviderError as exc:
            raise ServiceError("AI_PROVIDER_ERROR", "The AI provider rejected or failed the request.", 502) from exc
        except ConfigurationError as exc:
            raise ServiceError("AI_NOT_CONFIGURED", "The AI provider is not configured on the AI service.", 503,
                               retryable=False) from exc
        except OutputValidationError as exc:
            raise ServiceError("AI_INVALID_OUTPUT", "The AI provider returned output that failed validation.", 502) \
                from exc
        except PipelineError as exc:
            logger.warning("pipeline rejected job=%s: %s: %s", request.jobId, type(exc).__name__, exc)
            raise ServiceError("PIPELINE_ERROR", "The video could not be analysed.", 422, retryable=False) from exc
        finally:
            if remote and observer is not None:
                delete_from_gemini(observer.client, remote)
            shutil.rmtree(workdir, ignore_errors=True)
            logger.info("analysis job=%s finished in %.1fs", request.jobId, time.monotonic() - started)

    def _output(self, request, descriptions, status, frames_sampled, gaps, rejected, total_frames, started):
        model = self.model or "unconfigured"
        return VideoAnalysisOutput.model_validate({
            "schemaVersion": "1.1", "jobId": request.jobId, "videoId": request.videoId, "status": status,
            "descriptions": descriptions,
            "statistics": {"totalFrames": total_frames, "framesAnalyzed": frames_sampled, "gapsDetected": gaps,
                           "descriptionsGenerated": sum(d["requiresDescription"] for d in descriptions),
                           "descriptionsRejected": rejected,
                           "processingTimeMs": round((time.monotonic() - started) * 1000)},
            "provider": {"name": "gemini", "model": model, "review": "automatic"},
        })


def dump(output: VideoAnalysisOutput) -> dict:
    return json.loads(output.model_dump_json(exclude_none=False))
