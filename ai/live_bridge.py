"""Bind each lesson to its own graph and provider cache."""
import os
from contextlib import closing
from hashlib import sha256
from re import fullmatch
from functools import lru_cache
from pathlib import Path
from threading import RLock
from uuid import uuid4
from weakref import finalize

from dotenv import load_dotenv
from fastapi import HTTPException
from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, PdfLocation, RequestContext, VideoLocation, record_dict
from pipeline.errors import OutputValidationError
from pipeline.graph.integrity import validate_graph
from pipeline.graph.schema import GraphRef, RevisionScope
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.learning.engine import LearningEngine
from pipeline.live.pdf import LivePdfAnalysis
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.live.video_records import VideoPolicy
from pipeline.ports import LivePorts, SourceRequest
from pipeline.reasoning.engine import ReasoningEngine

ROOT = Path(__file__).resolve().parent
for name in (".env", "env"):
    load_dotenv(ROOT.parent / name, override=False)

MODE = os.getenv("DRISHTIAI_MODE", "live")
LOCK = RLock()

# Cover the full 30-minute input limit, including five seconds of overlap per clip.
# This remains within the observer's existing 40-call limit.
VIDEO_POLICY = VideoPolicy(max_windows=33, max_analysis_ms=33 * 60_000)


def require_complete(snapshot):
    lesson = snapshot.manifest.lesson if snapshot.manifest else None
    if (not lesson or lesson.coverage != 1 or not snapshot.chunks
            or not any(e.review_state == "accepted" for e in snapshot.evidence)):
        raise OutputValidationError("Incomplete lesson or insufficient source evidence.")
    if lesson.source_type == "pdf" and (lesson.warnings or len(lesson.pages) != snapshot.spec.page_count):
        raise OutputValidationError("PDF extraction is incomplete. Check the source and retry.")
    if lesson.source_type == "youtube" and not lesson.moments:
        raise OutputValidationError("No usable video evidence.")


class LessonStore(SQLiteGraphStore):
    """The web app only activates complete lessons, including during cache replay."""

    def validate_graph(self, context, build):
        snapshot = self.inspect_build(context, build)
        require_complete(snapshot)
        return validate_graph(snapshot)


def settings():
    values = dict(os.environ, DRISHTIAI_MODE="live")
    for kind in ("PDF", "VIDEO"):
        values.setdefault(f"DRISHTIAI_{kind}_MODEL", values.get("DRISHTIAI_INTENT_MODEL", ""))
    return PipelineConfig.from_env(values)


def directory(key):
    return Path(os.getenv("LESSON_ROOT", ROOT / "review_data")) / key


@lru_cache(maxsize=16)
def runtime(key, session):
    from pipeline.adapters.gemini_intent import GeminiIntentProvider
    from pipeline.adapters.gemini_video import GeminiVideoObserver
    from pipeline.adapters.gemini_vision import GeminiPdfVision
    from pipeline.adapters.youtube_metadata import YouTubeDataMetadata

    cfg = settings()
    root = directory(key)
    root.mkdir(parents=True, exist_ok=True)
    store = LessonStore(root / "graph.sqlite")
    access = LiveGraphAccess(store)
    cache = root / "vision_cache"
    vision = GeminiPdfVision(cfg.pdf_model, cache_dir=cache)
    observer = GeminiVideoObserver(cfg.video_model, YouTubeDataMetadata(), cache_dir=cache)
    intent = GeminiIntentProvider.from_config(cfg)
    pdf = LivePdfAnalysis(store, ocr=vision, vision=vision, provider_version=vision.version)
    video = LiveVideoAnalyzer(store, observer, model_version=observer.version, policy=VIDEO_POLICY)
    ctx = RequestContext(key, session, (key,), "en", uuid4().hex)
    ports = LivePorts(pdf, video, retrieval=access, evidence=access, intent=intent,
                      reasoning=ReasoningEngine(store, intent, cfg), learning=LearningEngine(store, cfg))
    engine = Pipeline.live(cfg, ctx, ports)
    finalize(engine, store.close)
    return engine


def analyze(key, data, url):
    with LOCK:
        engine = runtime(key, key)
        return engine.pdf(data, lesson_id=key) if data is not None else engine.youtube(url, lesson_id=key)


def snapshot_for(key, lesson):
    if not fullmatch(r"[0-9a-f]{32}", key):
        raise OutputValidationError("Invalid lesson key.")
    path = directory(key) / "graph.sqlite"
    if not path.is_file():
        raise OutputValidationError("Missing lesson graph.")
    ctx = RequestContext(key, key, (key,), "en", uuid4().hex)
    with closing(SQLiteGraphStore(path)) as store:
        snapshot = store.snapshot(ctx, GraphRef(RevisionScope(key, key, lesson["revision"])))
    if (not validate_graph(snapshot).valid or not snapshot.manifest.lesson
            or snapshot.manifest.lesson.to_dict() != lesson):
        raise OutputValidationError("Lesson does not match its published graph.")
    return snapshot


def check_graph(key, lesson):
    require_complete(snapshot_for(key, lesson))


def restore(key, lesson, original):
    """Reuse an immutable revision or reconstruct withheld facts from source-specific caches."""
    snapshot = snapshot_for(key, lesson)
    pdf = lesson["source_type"] == "pdf"
    if pdf and (not original or sha256(original).hexdigest() != snapshot.spec.source_digest):
        raise OutputValidationError("Missing or mismatched PDF.")
    if not any(e.review_state == "proposed" for e in snapshot.evidence):
        return lesson
    if any(e.review_state == "rejected" for e in snapshot.evidence):
        raise OutputValidationError("Conflicting historical evidence.")
    # Replay can recover old parser errors. Every reading must be cached and
    # the rebuilt revision must pass the same completeness checks as a new upload.
    return replay_cached(key, original, snapshot)


def replay_cached(key, original, snapshot):
    """Never issue a paid inference from a library read, even after model configuration changes."""
    from pipeline.adapters.gemini_video import GeminiVideoObserver
    from pipeline.adapters.gemini_vision import GeminiPdfVision
    from pipeline.adapters.youtube_metadata import YouTubeDataMetadata

    spec = snapshot.spec
    root = directory(key)
    cache = root / "vision_cache"
    ctx = RequestContext(key, key, (key,), "en", uuid4().hex)
    _, _, model = spec.model_version.partition(":")
    if spec.source_type == "pdf":
        model = model.rsplit(":", 1)[0]
    config = PipelineConfig(mode="live", pdf_model=model, video_model=model)
    request = SourceRequest(key, ctx, config)
    with closing(LessonStore(root / "graph.sqlite")) as store:
        if spec.source_type == "pdf":
            vision = GeminiPdfVision(model, cache_dir=cache, cache_only=True)
            adapter = LivePdfAnalysis(store, ocr=vision, vision=vision, provider_version=vision.version)
            return adapter.analyze_pdf(original, request, lambda stage: None).to_dict()
        observer = GeminiVideoObserver(model, YouTubeDataMetadata(), cache_dir=cache, cache_only=True)
        adapter = LiveVideoAnalyzer(store, observer, model_version=observer.version, policy=VIDEO_POLICY)
        return adapter.analyze_video(snapshot.manifest.lesson.video_id, request, lambda stage: None).to_dict()


def respond(lesson, body, actor):
    key = lesson["lesson_id"]
    session = actor + "-" + key
    engine = runtime(key, session)
    if "pages" in lesson:
        choices = [(b, PdfLocation(p["page"], b["id"])) for p in lesson["pages"] for b in p["blocks"]]
    else:
        choices = [(m, VideoLocation(time_ms=body.ms)) for m in lesson["moments"]]
    selected = next(((item, loc) for item, loc in choices if item["id"] == body.item), None)
    if not selected:
        raise HTTPException(422, "Select a visible source first.")
    item, location = selected
    focus = Focus(key, lesson["revision"], body.item, location, body.epoch, item.get("visual_id"), body.cursor_x)
    if body.question is not None:
        answer = engine.ask_detailed(focus, body.question, session, uuid4().hex)
        return {"answer": answer.answer, "uncertain": answer.uncertain,
                "status": answer.status, "clarification": answer.clarification,
                "citations": [record_dict(c.location) for c in answer.citations]}
    if body.answer is None:
        task = engine.create_practice(focus, learner_choice=body.choice, seed=body.epoch)
        return {"prompt": task.prompt, "item_id": task.item_id, "version": task.version}
    if not body.practice_id or not body.version:
        raise HTTPException(422, "Create a practice question first.")
    result = engine.grade_attempt(body.practice_id, body.version, body.answer)
    hint = result.clarification or engine.explain_feedback(result.attempt_id).explanation
    return {"correct": result.status == "correct", "status": result.status, "hint": hint}
