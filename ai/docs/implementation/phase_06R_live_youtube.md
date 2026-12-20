> Historical evaluation of an earlier pipeline. For current operation use the [lesson deployment guide](../../../docs/LESSON_DEPLOYMENT.md).

# Phase 6R — Live YouTube intelligence (reopened)

Status: **LIVE_INTEGRATED and pipeline LIVE_VERIFIED** on three unseen public videos: 173 moments published, 26/26 live questions grounded with no future leakage. **Fact accuracy is NOT verified**: the owner bulk-approved all 684 video facts without per-item inspection (recorded as such). A sampled accuracy check is scheduled for Phase 8.

## 1. Objective

Integrate a real multimodal video model for public YouTube lessons, publish timestamped observations through the existing temporal graph, and guarantee that answers about a moment never use later content.

## 2. Requirements (design §5; reopening brief Phase 6)

Spoken content; visible text and maths; graphs and diagrams; visual state changes; timestamped observations; visuals not covered by narration; source evidence and uncertainty; connection to the temporal graph; no future states in answers about a moment; validation on unseen educational videos; no hardcoded IDs, descriptions or simulated timestamps as evidence.

## 3. Previous gaps

`VideoObservationPort`, `VideoReviewPort` and metadata had no implementations; only mock observations had been processed.

## 4. Architecture

```
URL ─► video_id ─► YouTube Data API (public, embeddable, not age-restricted, duration, etag)
     ─► plan_windows (120 s, 5 s overlap, ≤ 12 min analysed)
     ─► Gemini clip call per window (public URL + start/end offsets, 1 fps) ─► cache per version/video/window
     ─► full-video MM:SS → clip-relative ms (outside-clip items dropped and counted)
     ─► align_observations ─► per-fact human review (FileReviewQueue.review_fact; pending = "proposed")
     ─► build_timeline: visual states, SUPERSEDES links, moments at evidence end, narration gaps (pause default)
question at moment t ─► Gemini intent ─► resolver/grounding restricted to evidence ending ≤ t ─► answer + citations
```

## 5. Files

| File | Change |
|---|---|
| pipeline/adapters/youtube_metadata.py | `YouTubeDataMetadata`, `iso_duration_ms`, `metadata_from_item` (standard library HTTPS) |
| pipeline/adapters/gemini_video.py | `GeminiVideoObserver` (VideoObservationPort), `timestamp_ms`, versioned cache |
| pipeline/live/video.py | Reviewer may return "proposed" (not decided) |
| pipeline/review/queue.py, html.py, __main__.py | Video fact review items with timestamp links; one card per observation; `--only video|pdf` |
| pipeline/adapters/gemini_intent.py | Explicit FLOWS_TO and SUPERSEDES directions |
| scripts/live_video.py | Live runner with evidence |
| tests/test_gemini_video.py | Provider-independent tests |
| tests_live/test_live_video_questions.py | Live questions with citation-time and line-level future-leak checks |
| .env.example | `YOUTUBE_API_KEY`, `DRISHTIAI_VIDEO_MODEL` documented |

## 6. Function report

| Function | Requirement | Mechanism | Validation and errors | Tests |
|---|---|---|---|---|
| `YouTubeDataMetadata.resolve` | resolve_video | videos.list (contentDetails, status), API key, 1 quota unit | Unlisted/private → not public; non-embeddable or age-restricted → not permitted; missing → unavailable; 400/403 → ProviderError | unit + live |
| `GeminiVideoObserver.observe_window` | observe_window | Gemini with `file_data` YouTube URL, `video_metadata` start/end offsets, fps 1, JSON schema | Timestamps parsed; converted once; ±3 s tolerance then dropped and counted; empty observations dropped; identifiers sanitised | unit + live |
| `GeminiVideoObserver._payload` | design §10 | Cache keyed by prompt/schema hash, video ID, YouTube etag and window | Failures not cached; call budget counts only fresh calls | unit + live |
| `FileReviewQueue.review_fact` | No self-approval | Key over video, version, track, state, interval, modality and text | Undecided → "proposed", never published | unit + live |
| `_video_cards` | Practical review | One card per observation with whole-observation buttons | Decisions remain per fact | live (owner) |

Model output fields: start, end, track_id, state_id, visible[], spoken[], uncertain, relevance. Only the public URL and clip offsets are sent to Gemini; only the video ID to YouTube.

## 7. Models

| Role | Model / service | Where |
|---|---|---|
| Video observation | `gemini-3.8-flash`, adapter `gemini-video-<hash>` | Gemini API with public YouTube URL |
| Metadata | YouTube Data API v3 | Google API (video ID only) |
| Question interpretation | `gemini-3.8-flash` | Gemini API |

## 8–11. Real inputs and observed results

Owner-selected unseen public videos:

| Video | Length | Analysed | Clip calls | Observations | Facts | Published moments |
|---|---|---|---|---|---|---|
| 2BcOv0VYHkY (physics: distance, speed, velocity) | 10:00 | 100% | 6 | 65 | 262 | 64 |
| 4NlrfOl0l8U (maths guest video) | 13:31 | 86% (12-minute budget) | 6 | 62 | 266 | 62 |
| Da-2h2B4faU (science overview) | 8:00 | 100% | 5 | 48 | 156 | 47 |

0 provider errors, 0 dropped observations, 11–20 s per clip call, about 11.3k input tokens per 2-minute clip; about 200k tokens in total.

Review: all 684 facts bulk-approved by the owner without per-item inspection. A visible error passed: speech at 0:03 of 2BcOv0VYHkY reads "Hello gets a flyers Gaurav again here." (a likely mishearing). Phase 8 will measure accuracy on a random sample.

Live questions (up to 8 moments per video, plus "What changed here?" where a state replaced another):

| Run | Result | Notes |
|---|---|---|
| 1 | 23/26 | 3 failures were test false positives: the leak check matched short later facts as substrings ("50" inside "500 DAYS AFTER"). Re-checked line by line: 0/26 contained a later fact; all lines present by the moment. |
| 2 (line-level check) | 26/26 | Median 5.1 s, max 6.9 s per turn |

Example: at 1:10 of Da-2h2B4faU, "What changed here?" → "The selected state replaces Microscopic creatures, single-cell organisms, molecular models, and rotating atomic models."

## 12. Commands

```powershell
docker run --rm --env-file .env -e DRISHTIAI_VIDEO_MODEL=gemini-3.8-flash -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live sh -c "python scripts/live_video.py analyze <url> ..."
docker run --rm --env-file .env -e DRISHTIAI_LIVE=1 -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live python -m unittest tests_live.test_live_video_questions -v
```

## 13–15. Tests

| Suite | Result |
|---|---|
| Provider-independent | 265 passed (fake Gemini and fake metadata: mocks, not inference evidence) |
| Live video questions | 23/26 → 26/26 after the test fix |
| Regression after intent prompt change | Phase 3 intent 10/10; PDF questions 13/13 |

## 16. Performance and cost

Clip calls 4–20 s; full analysis of three videos 17 calls; question turns median 5.1 s. Video analysis cost estimated at about $0.20–0.30 from token counts at current Flash pricing (verify against billing; prices rise on 1 January 2027).

## 17. Known limitations

- Fact accuracy unverified (bulk approval); speech is Gemini's summary, not a verbatim transcript or captions.
- Timestamps are model estimates (labelled `timing_basis="estimate"`); automatic narration in verified silence is therefore not enabled (pause-video default).
- Official captions cannot be downloaded for videos the owner does not edit; caption scraping or audio download was not adopted (terms of service).
- Video facts are descriptive; maths visible in videos is not yet turned into computable equations.
- 12-minute analysis budget per video by default.
- Aster (github.com/AuvroIslam/Aster) was evaluated: no licence found and it downloads videos via yt-dlp, so it was not ported. Its "speak only when the learner cannot follow without seeing it" rule is a candidate for the narration step.

## 18. Blockers

None for the pipeline. Sandbox egress still requires Docker Desktop for live runs.

## 19. Commits

`5812c65` adapters · `483947e` video review · `144f3a7` tests and runner · `a399e40` live questions · `dfa1699` intent directions · `86c5f88`, `abf2d65` review page · `3e55c4c`, `1b693f2` evidence · `cab4376` line-level leak check · this report.

## 20. Acceptance gate

| Requirement | Function | Status | Real input | Actual output | Evidence | Result |
|---|---|---|---|---|---|---|
| Real multimodal provider | GeminiVideoObserver | LIVE_VERIFIED | 3 public videos | 175 observations | phase6_*.json | Pass |
| Spoken content | spoken facts | LIVE_INTEGRATED | 217 spoken facts | Summaries, one visible mishearing | evidence | Pass (accuracy unmeasured) |
| Visible text and maths | visible facts | LIVE_INTEGRATED | 467 visible facts | e.g. "VELOCITY = DISTANCE / TIME + DIRECTION" | evidence | Pass (accuracy unmeasured) |
| Graphs and diagrams | visible facts | LIVE_INTEGRATED | diagrams and models | descriptive facts | evidence | Pass (accuracy unmeasured) |
| Visual state changes | SUPERSEDES | LIVE_VERIFIED | 2 change questions | Earlier state named | live questions | Pass |
| Timestamped observations | timing conversion | LIVE_VERIFIED | 17 clips | 0 dropped | evidence | Pass (estimates) |
| Visual not covered by narration | classify_gap | LIVE_INTEGRATED | 173 moments | gap decisions recorded | lesson | Pass (not scored) |
| Evidence and uncertainty | review states, flags | LIVE_VERIFIED | 684 facts | relevance and uncertainty flags kept | evidence | Pass |
| Temporal graph connection | build_timeline | LIVE_VERIFIED | 3 videos | 173 moments | evidence | Pass |
| No future states in answers | grounding + checks | LIVE_VERIFIED | 26 questions | 0 late citations, 0 future lines | phase6_live_questions.json | Pass |
| Unseen educational videos | — | LIVE_VERIFIED | 3 owner-chosen | — | — | Pass |
| No hardcoded IDs or simulated timestamps | — | Verified by code review | — | — | — | Pass |
| Human verification of facts | review queue | BULK-APPROVED, UNINSPECTED | 684 facts | — | decisions.json reviewer label | **Open** (Phase 8 sample) |

**Gate decision:** the Phase 6 pipeline passes its functional and temporal-safety criteria; fact accuracy remains open until a sampled human check in Phase 8.
