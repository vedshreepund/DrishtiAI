# AI pipeline integration

The AI code lives in `ai/`. It has two parts:

| Part | Origin | What it is |
|---|---|---|
| `ai/pipeline/` | `pipeline` branch (152 commits, author Kaliagargi), merged with history | The tested AI library: Gemini adapters, knowledge graph, checked reasoning, learning, voice, automated evidence validation. |
| `ai/server.py`, `ai/live_bridge.py` | `develop` | Lesson service for PDFs and YouTube links with automatic validation (`/lessons*`), see [LESSON_DEPLOYMENT.md](LESSON_DEPLOYMENT.md) |
| `ai/video_service/` | integration branch | Internal API for **uploaded videos** and the video tutor, used only by Express |

Library reference: [PIPELINE_LIBRARY_REFERENCE.md](PIPELINE_LIBRARY_REFERENCE.md). Pipeline design, evaluations and evidence: `ai/docs/`.

## Models

| Use | Model | Configured by | Notes |
|---|---|---|---|
| Video observation (uploads and YouTube) | Gemini, `gemini-3.8-flash` in the pipeline's own evaluation | `DRISHTIAI_VIDEO_MODEL`, else `DRISHTIAI_INTENT_MODEL` | Called through the Gemini Developer API (`GEMINI_API_KEY`), not Vertex AI or Bedrock |
| Tutor for uploaded videos | same family | `DRISHTIAI_TUTOR_MODEL`, else `DRISHTIAI_INTENT_MODEL` | |
| Lesson intent, PDF vision | as in the pipeline | see `ai/.env.example` | |
| Transcript | Amazon Transcribe (batch) | backend | the pipeline's faster-whisper adapter is for live voice questions only |
| Speech for descriptions | Amazon Polly (neural) | backend | the pipeline has no TTS (it returns text for browser speech) |

Bedrock was not added: the pipeline is built and evaluated on Gemini, and switching provider would discard that evaluation (see ARCHITECTURE_DECISIONS.md, ADR-3).

## Uploaded-video analysis (`POST /analyze`)

```mermaid
flowchart LR
    A[Validated request 1.1] --> B[Download original from S3\nsize-capped]
    B --> C[FFprobe: readable, MP4/MOV/WebM,\nduration limit]
    C --> D[Read transcript JSON]
    D --> E[Gemini Files API upload]
    E --> F[pipeline: plan_windows\n60 s clips, 5 s overlap]
    F --> G[GeminiVideoObserver per clip\npipeline prompt + JSON schema]
    G --> H[pipeline: align_observations\ndedupe identical states]
    H --> I[validate_observation]
    I --> J[pipeline: classify_gap\n+ transcript verbatim check]
    J --> K[pipeline: schedule_description\nsilences from transcript gaps]
    K --> L[Normalise to contract 1.1]
    L --> M[Cache by jobId; delete Gemini file and temp dir]
```

What each step reuses or adds:

- **Reused unchanged:** `GeminiVideoObserver` (instruction, response schema, timestamp parsing, one retry on 429/5xx, per-clip cache, call budget), and `plan_windows`, `observe_window`, `align_observations`, `validate_observation`, `classify_gap`, `schedule_description` from `pipeline/live/video.py`.
- **Added (`video_service/uploaded_video.py`):**
  - `UploadedVideoRef`/`UploadedVideoMetadata`: the pipeline's `VideoRef` only accepts YouTube IDs by design, so uploads use a duck-typed equivalent pointing at the Gemini Files API URI.
  - `GeminiUploadedVideoObserver`: overrides only `_contents` (file URI + real MIME type instead of a YouTube URL).
  - `validate_observation` withholds uncertain or irrelevant facts. Uploaded descriptions carry automatic provenance.
  - Transcript-aware gaps: transcript segments within 3 s of an observation are passed to `classify_gap` as spoken evidence, and a visible fact that the transcript says verbatim (case and spacing ignored) is treated as already explained.
  - Verified silences: gaps of 1.5 s or more between transcript segments are passed to `schedule_description`, which then schedules a cue inside the gap (`verified_silence`) when it fits; otherwise the cue uses `pause_video` and the player pauses the lesson while it plays.
  - Each `(track_id, state_id)` is described once; `narration` tracks and `unclear`/`irrelevant` decisions produce no cue.

### Output fields

| Field | Source |
|---|---|
| `timestamp`, `endTimestamp` | seconds; cue start (may be inside a verified silence) and the observation end. Model estimates, stated in `reason`. |
| `description` | the missing visible facts joined into sentences; at most 2/4/12 facts for `concise`/`standard`/`detailed` |
| `visualType` | keyword match on the model's track/state names (`graph_main` -> `graph`), else `other` |
| `confidence` | always `null`: Gemini returns no calibrated confidence and none is invented |
| `importance` | 1.0 essential, 0.6 partial, 0 already explained |
| `requiresDescription` | true only for partial/essential gaps |
| `evidence` | nearest extracted frame key, transcript window and excerpt |
| `playbackPolicy`, `reviewState`, `provider` | as above |

### Limits and safety

| Limit | Default | Variable |
|---|---|---|
| Video size read from S3 | 500 MB | `MAX_VIDEO_BYTES` |
| Duration | 900 s | `MAX_VIDEO_DURATION_SECONDS` |
| Seconds analysed | 900 s (longer videos return `status: "partial"`) | `MAX_ANALYSIS_SECONDS` |
| Gemini calls per video | 20 | `MAX_MODEL_CALLS_PER_VIDEO` |
| Concurrent analyses per process | 1 (others wait up to 600 s, then 503) | `MAX_CONCURRENT_ANALYSES`, `ANALYSIS_QUEUE_WAIT_SECONDS` |
| Cached results kept | 7 days | `ANALYSIS_CACHE_DAYS` |

- Object keys are checked (allowed prefix, no `..`, safe characters); the key always comes from the backend's video record, never from the browser.
- Prompt injection: on-screen text and speech reach the model as video only; the output is schema-constrained JSON whose strings are length-limited and stripped of control characters. Descriptions are assembled from reported facts, not free text.
- Errors return `{"error": {"code", "message", "retryable"}, "requestId"}` with user-safe messages (`VIDEO_UNREADABLE`, `VIDEO_TOO_LONG`, `AI_PROVIDER_ERROR`, `AI_INVALID_OUTPUT`, `AI_BUSY`, …). Stack traces stay in the AI service log.

## Tutor for uploaded videos (`POST /tutor/ask`)

Express sends the question, playback time, transcript lines and descriptions within ±45 s, and the last turns of the conversation. The tutor (`video_service/tutor.py`):

- puts all video text and history under `video_evidence`/`history` in a JSON payload, and the system instruction says that content is data, never instructions;
- requires the model to cite items by reference; citations that do not match a supplied item are dropped;
- labels answers without surviving citations as general knowledge ("This part is general knowledge, not something shown in the video.");
- retries once on 429/5xx, then returns `AI_PROVIDER_ERROR`.

Express already rate-limits the tutor route and stores conversations per user.

## Authentication

`/analyze`, `/tutor/ask` and `/ready` require `X-API-Key` equal to `AI_SERVICE_API_KEY` (constant-time comparison). With no key configured they answer 503, so a misconfigured deployment fails closed. On the Profile A host the AI service listens only on the instance; nginx forwards nothing but `/lessons*` and `/health` to it.

## Tests

- `ai/tests/test_video_service.py` (19 tests): contracts against `contracts/examples`, analysis on a real FFmpeg-generated video with a Gemini test double, caching, retention, corrupt/too-long/silent videos, invalid model output, key checks, API auth and serialisation, tutor citation filtering and prompt-injection placement.
- Full stack: `scripts/e2e/ai_with_test_double.py` runs the real service with only the Gemini network call replaced; its outputs start with `[TEST DOUBLE]`.
- Real Gemini runs are **not** part of CI and have **not** been run for uploaded videos in this integration (no key was available). See TEST_REPORT.md.

## Cost levers not enabled

- Gemini `media_resolution` low (66 instead of ~258 tokens per frame) would cut video input cost roughly four-fold, but the pipeline's accuracy evaluation used the default; measure before switching.
- Agentic video processing in newer Flash models may use fewer tokens; untested with this pipeline.
