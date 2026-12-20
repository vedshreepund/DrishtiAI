import hashlib
from concurrent.futures import ThreadPoolExecutor, wait
import json
import os
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from typing import Annotated

import httpx
from fastapi import FastAPI, Depends, Header, HTTPException, UploadFile, Form, Query
from fastapi.responses import Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from uuid import uuid4
import live_bridge as live
from pipeline import Pipeline
from pipeline.validation import validate_prepared_lesson
from pipeline.errors import OutputValidationError
from pipeline.adapters.youtube_metadata import YouTubeAccessError, YouTubeConfigurationError
from pipeline.sources import LIMIT, video_id
from pipeline.errors import ProviderError, ConfigurationError, PipelineError
from fastapi.responses import JSONResponse
from video_service.api import router as video_router

app = FastAPI(title="DrishtiAI AI service", docs_url=None, redoc_url=None, openapi_url=None)
# Internal, key-protected routes used by Express for uploaded videos: /ready, /analyze, /tutor/ask
app.include_router(video_router)
app.add_middleware(CORSMiddleware, allow_origins=[os.getenv("WEB_ORIGIN", "http://localhost:3000")],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
ai = Pipeline()


def provider_detail(exc):
    if isinstance(exc, (YouTubeAccessError, YouTubeConfigurationError)):
        return "YouTube access is unavailable. Ask the administrator to check YouTube API credentials and quota."
    return "AI provider unavailable. Check model, credentials and quota."


@app.exception_handler(ProviderError)
@app.exception_handler(ConfigurationError)
async def provider_failure(request, exc):
    return JSONResponse({"detail": provider_detail(exc)}, status_code=503)


@app.exception_handler(PipelineError)
async def pipeline_failure(request, exc):
    return JSONResponse({"detail": "Unable to process this selection. Refresh the lesson or try another source."},
                        status_code=422)


@app.get("/health")
def health():
    return {"mode": live.MODE, "schema": "2.1" if live.MODE == "live" else "2.0"}


def identity(authorization: str = Header("")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401)
    try:
        response = httpx.get(os.getenv("PROFILE_URL", "http://localhost:4000/api/users/me"),
                             headers={"Authorization": authorization}, timeout=10)
    except httpx.HTTPError:
        raise HTTPException(503, "Profile service unavailable")
    if response.status_code != 200:
        raise HTTPException(401 if response.status_code == 401 else 503)
    return response.json()["data"]["user"]


User = Annotated[dict, Depends(identity)]


def database():
    with closing(sqlite3.connect(os.getenv("LESSON_DB", "lessons.sqlite"), check_same_thread=False)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS lessons(
            id TEXT PRIMARY KEY, owner TEXT, digest TEXT, title TEXT,
            content TEXT, original BLOB, status TEXT, UNIQUE(owner,digest))""")
        # Existing databases retain all original columns and source bytes.
        if "status" not in {col[1] for col in db.execute("PRAGMA table_info(lessons)")}:
            with live.LOCK, db:
                if "status" not in {col[1] for col in db.execute("PRAGMA table_info(lessons)")}:
                    db.execute("ALTER TABLE lessons ADD COLUMN status TEXT")
        yield db


DB = Annotated[sqlite3.Connection, Depends(database)]


def validate_result(lesson, key):
    if lesson["lesson_id"] != key or lesson.get("status", "ready") != "ready" or lesson.get("error"):
        raise OutputValidationError("Invalid lesson result.")
    if lesson["mode"] == "prepared":
        validate_prepared_lesson(lesson)
    elif lesson["mode"] == "live":
        live.check_graph(key, lesson)
    else:
        raise OutputValidationError("Unknown lesson mode.")
    if lesson["source_type"] == "youtube" and not lesson.get("moments"):
        raise OutputValidationError("No usable video evidence.")


def ensure_ready(db, key, owner):
    row = db.execute("SELECT status,content FROM lessons WHERE id=? AND owner=?", (key, owner)).fetchone()
    if row is None:
        raise HTTPException(404)
    status, content = row
    if status is None:
        # Upgrade only legacy rows, serializing against simultaneous uploads and reads.
        with live.LOCK:
            status, content = db.execute("SELECT status,content FROM lessons WHERE id=? AND owner=?",
                                         (key, owner)).fetchone()
            if status is None:
                try:
                    lesson = json.loads(content)
                    if lesson.get("mode") == "live" and lesson.get("lesson_id") == key:
                        original = db.execute("SELECT original FROM lessons WHERE id=? AND owner=?",
                                              (key, owner)).fetchone()[0]
                        lesson = live.restore(key, lesson, original)
                    validate_result(lesson, key)
                    content = json.dumps(lesson, allow_nan=False)
                except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, sqlite3.Error):
                    # Leave the original untouched so a missing mount or provider can recover.
                    raise HTTPException(409, "Lesson analysis is incomplete.")
                with db:
                    db.execute("UPDATE lessons SET content=?, status='ready' WHERE id=? AND owner=? AND status IS NULL",
                               (content, key, owner))
                status = "ready"
    if status != "ready":
        raise HTTPException(409, "Lesson is unavailable.")
    return content


@app.get("/lessons")
def library(user: User, db: DB):
    owner = user["userId"]
    entries = []
    for key, title, status in db.execute(
            "SELECT id,title,status FROM lessons WHERE owner=? ORDER BY rowid DESC", (owner,)).fetchall():
        if status is None:
            try:
                ensure_ready(db, key, owner)
                status = "ready"
            except HTTPException:
                status = "failed"
        entries.append(dict(id=key, title=title, status=status))
    return entries


def lesson_response(operation, stream):
    if not stream:
        return operation()

    # Opt-in for the browser behind CloudFront. JSON permits leading whitespace.
    # Keep request-scoped files and SQLite open until the operation finishes.
    def chunks():
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(operation)
            while not wait([future], timeout=20).done:
                yield b" " * 1024
            try:
                result = future.result()
            except HTTPException as exc:
                result = {"detail": exc.detail}
            except (ConfigurationError, ProviderError) as exc:
                result = {"detail": provider_detail(exc)}
            except PipelineError:
                result = {"detail": "Unable to process this lesson. Try another source."}
            yield json.dumps(result)

    return StreamingResponse(chunks(), media_type="application/json", headers={"X-Accel-Buffering": "no"})


@app.post("/lessons")
def create(user: User, db: DB, file: UploadFile | None = None, url: str = Form(""), stream: bool = False):
    return lesson_response(lambda: create_lesson(user, db, file, url), stream)


def create_lesson(user, db, file, url):
    if bool(file) == bool(url.strip()):
        raise HTTPException(422, "Choose one PDF or one YouTube link.")
    try:
        data = file.file.read(LIMIT+1) if file else video_id(url).encode()
        if len(data) > LIMIT:
            raise HTTPException(413, "PDF exceeds 20 MiB.")
        prefix = f"{live.MODE}:pipeline-2:{'pdf' if file else 'youtube'}:"
        digest = hashlib.sha256(prefix.encode() + data).hexdigest()
        args = (user["userId"], digest)
        lookup = "SELECT id FROM lessons WHERE owner=? AND digest=?"
        with live.LOCK:
            row = db.execute(lookup, args).fetchone()
            if not row:
                if live.MODE == "live":
                    key = uuid4().hex
                    lesson = live.analyze(key, data if file else None, url)
                elif live.MODE == "prepared":
                    lesson = ai.pdf(data) if file else ai.youtube(url)
                    key = lesson["lesson_id"]
                else:
                    raise HTTPException(503, "Invalid pipeline mode.")
                if (lesson.get("mode") != live.MODE or lesson.get("source_type") != ("pdf" if file else "youtube")
                        or (not file and lesson.get("video_id") != data.decode())):
                    raise OutputValidationError("Unexpected analysis result.")
                validate_result(lesson, key)
                title = (file.filename or "Worksheet") if file else "YouTube " + lesson["video_id"]
                with db:
                    db.execute("""INSERT OR IGNORE INTO lessons(id,owner,digest,title,content,original,status)
                                  VALUES(?,?,?,?,?,?,'ready')""",
                               (lesson["lesson_id"], *args, title, json.dumps(lesson), data if file else None))
                row = db.execute(lookup, args).fetchone()
            ensure_ready(db, row[0], args[0])
            return {"id": row[0], "status": "ready"}
    except (ProviderError, ConfigurationError):
        raise
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def read(key, user, db, ms):
    lesson = json.loads(ensure_ready(db, key, user["userId"]))
    lesson["status"] = "ready"
    lesson["provenance"] = "ai-generated" if lesson["mode"] == "live" else "fixture"
    if "moments" in lesson:
        lesson["gap_cues"] = [c for c in lesson.get("gap_cues", []) if c["gap_end_ms"] <= ms]
        lesson["moments"] = [m for m in lesson["moments"] if m["observed_ms"] <= ms]
        ids = {m.get("visual_id") for m in lesson["moments"]}
        lesson["visuals"] = [v for v in lesson["visuals"] if v["id"] in ids]
        lesson.pop("skipped", None)
    return lesson


@app.get("/lessons/{key}")
def view(key: str, user: User, db: DB, ms: int = Query(0, ge=0)):
    return read(key, user, db, ms)


@app.get("/lessons/{key}/pdf")
def worksheet(key: str, user: User, db: DB):
    lesson = read(key, user, db, 0)
    if lesson["source_type"] != "pdf":
        raise HTTPException(404)
    data = db.execute("SELECT original FROM lessons WHERE id=?", (key,)).fetchone()[0]
    return Response(data, media_type="application/pdf", headers={"Cache-Control": "private, no-store"})


class Request(BaseModel):
    item: str
    epoch: int = Field(1, ge=0)
    cursor_x: float | None = Field(None, allow_inf_nan=False)
    choice: str | None = Field(None, max_length=200)
    practice_id: str | None = None
    version: str | None = None
    ms: int = Field(0, ge=0)
    question: str | None = Field(None, max_length=1000)
    answer: str | None = Field(None, max_length=100)


@app.post("/lessons/{key}/tutor")
def tutor(key: str, body: Request, user: User, db: DB):
    lesson = read(key, user, db, body.ms)
    try:
        if lesson["mode"] == "live":
            with live.LOCK:
                return live.respond(lesson, body, user["userId"])
        if body.question is not None:
            return ai.ask(lesson, body.item, body.question)
        pair = ai.practice(lesson, body.item)
    except (ProviderError, ConfigurationError):
        raise
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not pair:
        raise HTTPException(422, "No practice available for this selection.")
    expected = pair.pop("answer_key")
    if body.answer is not None:
        value = body.answer.lower().strip().replace("minus ", "-").replace("point ", ".")
        for i, word in enumerate("zero one two three four five six seven eight nine".split()):
            value = value.replace(word, str(i))
        try:
            pair["correct"] = Decimal(value) == Decimal(expected)
        except InvalidOperation:
            pair["correct"] = False
        if not pair["correct"]:
            pair["hint"] = "Find the lowest point and read its horizontal coordinate, not its height."
    return pair

