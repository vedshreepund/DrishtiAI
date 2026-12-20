"""REAL-INFERENCE Phase 6 runner: analyse public YouTube videos using Gemini and automatic validation.

  python scripts/live_video.py analyze URL [URL ...] [--gaps]

--gaps also asks Gemini, once per window, where the speech pauses and what is on screen then.

Billable (Gemini video tokens; YouTube Data API uses free quota). Needs GEMINI_API_KEY, YOUTUBE_API_KEY and DRISHTIAI_VIDEO_MODEL (defaults to DRISHTIAI_INTENT_MODEL).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import Pipeline  # noqa: E402
from pipeline.adapters.credentials import read_env_file  # noqa: E402
from pipeline.adapters.gemini_pauses import GeminiGapFinder  # noqa: E402
from pipeline.adapters.gemini_video import GeminiVideoObserver  # noqa: E402
from pipeline.adapters.youtube_metadata import YouTubeDataMetadata  # noqa: E402
from pipeline.config import PipelineConfig  # noqa: E402
from pipeline.contracts import RequestContext  # noqa: E402
from pipeline.graph.access import LiveGraphAccess  # noqa: E402
from pipeline.graph.store import SQLiteGraphStore  # noqa: E402
from pipeline.live.video_graph import LiveVideoAnalyzer  # noqa: E402
from pipeline.live.video_records import VideoPolicy  # noqa: E402
from pipeline.ports import LivePorts  # noqa: E402
from pipeline.sources import video_id as parse_video_id  # noqa: E402

POLICY = VideoPolicy(window_ms=120_000, overlap_ms=5_000, max_windows=8, max_analysis_ms=720_000)


def lesson_id(video: str) -> str:
    return "yt_" + video.replace("-", "_")


def analyze(urls: list[str], lesson_root: Path, gaps: bool = False) -> int:
    env = {**read_env_file(), **os.environ}
    model = env.get("DRISHTIAI_VIDEO_MODEL") or env.get("DRISHTIAI_INTENT_MODEL")
    config = PipelineConfig(mode="live", video_model=model or None)
    observer = GeminiVideoObserver(model or "", YouTubeDataMetadata(), cache_dir=lesson_root / "vision_cache")
    finder = GeminiGapFinder(model or "", cache_dir=lesson_root / "vision_cache") if gaps else None
    lesson_root.mkdir(parents=True, exist_ok=True)
    store = SQLiteGraphStore(lesson_root / "graph.sqlite")
    failures = 0
    try:
        for url in urls:
            vid = parse_video_id(url)
            lid = lesson_id(vid)
            ctx = RequestContext("owner", "video-runner", (lid,), "en", f"analyze-{lid}")
            analyzer = LiveVideoAnalyzer(store, observer, model_version=observer.version, policy=POLICY, gap_finder=finder,
                                         gap_version=finder.version if finder else "no-gap-estimation")
            access = LiveGraphAccess(store)
            ai = Pipeline.live(config, ctx, LivePorts(Mock(), analyzer, retrieval=access, evidence=access))
            calls_before, errors_before = len(observer.calls), len(observer.errors)
            gap_calls_before = len(finder.calls) if finder else 0
            started = time.monotonic()
            try:
                lesson, error = ai.youtube(url, lesson_id=lid), None
            except Exception as exc:  # recorded, never hidden
                lesson, error = None, f"{type(exc).__name__}: {exc}"
                failures += 1
            calls = observer.calls[calls_before:] + (finder.calls[gap_calls_before:] if finder else [])
            record = {"url": url, "video_id": vid, "lesson_id": lid, "model": observer.model,
                      "provider_version": observer.version, "error": error,
                      "elapsed_ms": int((time.monotonic() - started) * 1000),
                      "windows": [{"start_ms": c.window_start_ms, "end_ms": c.window_end_ms, "latency_ms": c.latency_ms,
                                   "observations": c.observations, "dropped": c.dropped, "cached": c.cached,
                                   "input_tokens": c.input_tokens, "output_tokens": c.output_tokens} for c in calls],
                      "errors": sorted(set(observer.errors[errors_before:])),
                      }
            if lesson is not None:
                record.update({"revision": lesson.get("revision"), "duration_ms": lesson.get("duration_ms"),
                               "coverage": lesson.get("coverage"), "warnings": lesson.get("warnings"),
                               "moments": [{"id": m.get("id"), "observed_ms": m.get("observed_ms"), "description": m.get("description"),
                                            "schedule_policy": m.get("schedule_policy")} for m in lesson.get("moments", [])],
                               "skipped": len(lesson.get("skipped", [])),
                               "gap_cues": lesson.get("gap_cues", [])})
            out = ROOT / "docs" / "evidence" / f"phase6_{vid}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
            fresh = sum(not c.cached for c in calls)
            print(f"{vid}: {'ERROR ' + error if error else 'ok'} | {fresh} model calls, {len(calls) - fresh} cached | "
                  f"{len(record.get('moments', []))} published moments | "
                  f"{len(record.get('gap_cues', []))} gap narrations -> {out.relative_to(ROOT)}")
    finally:
        store.close()
    return 1 if failures else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("analyze",))
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--lesson-root", default=str(ROOT / "review_data"))
    parser.add_argument("--gaps", action="store_true", help="also estimate speech pauses and narrate them (billable)")
    args = parser.parse_args(argv)
    return analyze(args.urls, Path(args.lesson_root), args.gaps)


if __name__ == "__main__":
    sys.exit(main())
