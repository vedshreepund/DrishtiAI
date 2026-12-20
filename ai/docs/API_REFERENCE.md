# DrishtiAI — API reference (live pipeline)

Branch `pipeline`, 2026-12-20. Signatures are taken from the code. The setup block in section 0 was checked by building it with stub clients (no network); every call below it is covered by `tests/` or `tests_live/`. See the [Phase 9 handoff](implementation/phase_09_handoff.md) for Docker commands and the [Phase 8 evaluation](implementation/phase_08_evaluation.md) for measured accuracy.

All live calls go through one `Pipeline` object, built once per app process.

## 0. Setup

Environment (in `.env`, never in code):

```
DRISHTIAI_MODE=live
GEMINI_API_KEY=...
YOUTUBE_API_KEY=...
DRISHTIAI_INTENT_MODEL=gemini-3.8-flash
DRISHTIAI_PDF_MODEL=gemini-3.8-flash
DRISHTIAI_VIDEO_MODEL=gemini-3.8-flash
DRISHTIAI_SPEECH_MODEL=small
DRISHTIAI_INTENT_THINKING=low      # recommended: same accuracy, ~1 s faster; "minimal" is rejected by the API
DRISHTIAI_TTS_MODEL=...            # Gemini TTS model ID; scripts/probe_tts.py lists the ones your key has
```

```python
from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import RequestContext, Focus, PdfLocation, VideoLocation, AudioSpec
from pipeline.ports import LivePorts
from pipeline.graph.store import SQLiteGraphStore
from pipeline.graph.access import LiveGraphAccess
from pipeline.adapters.gemini_intent import GeminiIntentProvider
from pipeline.adapters.whisper_asr import WhisperStreamingASR
from pipeline.adapters.gemini_vision import GeminiPdfVision
from pipeline.adapters.youtube_metadata import YouTubeDataMetadata
from pipeline.adapters.gemini_video import GeminiVideoObserver
from pipeline.live.pdf import LivePdfAnalysis
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.learning.engine import LearningEngine
from pipeline.adapters.gemini_tts import GeminiSpeechSynthesis

config = PipelineConfig.from_env()          # must be from_env: the adapters read model names from it
ctx = RequestContext(owner_scope="school-1", session_id="s-42",
                     allowed_lesson_ids=("maths-ws", "video-1"), language="en", request_id="r-1")

store = SQLiteGraphStore("review_data/graph.sqlite")   # one writer process at a time
access = LiveGraphAccess(store)

vision = GeminiPdfVision(config.pdf_model, cache_dir="review_data/vision_cache")
pdf = LivePdfAnalysis(store, ocr=vision, vision=vision,
                      provider_version=vision.version)

observer = GeminiVideoObserver(config.video_model, YouTubeDataMetadata(),
                               cache_dir="review_data/vision_cache")
video = LiveVideoAnalyzer(store, observer, model_version=observer.version)

intent = GeminiIntentProvider.from_config(config)      # reads GEMINI_API_KEY and DRISHTIAI_INTENT_THINKING
speech = WhisperStreamingASR.from_config(config)       # local faster-whisper; audio never leaves the machine
reasoning = ReasoningEngine(store, intent, config)
learning = LearningEngine(store, config)
voice = GeminiSpeechSynthesis.from_config(config, cache_dir="review_data/tts_cache")   # optional

ai = Pipeline.live(config, ctx, LivePorts(pdf, video, retrieval=access, evidence=access,
                                          intent=intent, speech=speech, synthesis=voice,
                                          reasoning=reasoning, learning=learning))
```

Constructor options worth knowing:

| Class | Signature |
|---|---|
| `GeminiIntentProvider` | `(model, *, api_key=None, client=None, timeout_seconds=30, max_calls=500, thinking_level=None)` |
| `WhisperStreamingASR` | `(model, *, device="cpu", compute_type="int8", partial_interval_ms=2000, beam_size=5, whisper_model=None, download_root=None)` |
| `GeminiPdfVision` | `(model, *, api_key=None, client=None, timeout_seconds=60, max_calls=200, cache_dir=None)` |
| `GeminiVideoObserver` | `(model, metadata, *, api_key=None, client=None, fps=1.0, cache_dir=None, max_calls=40, timeout_seconds=300)` |
| `YouTubeDataMetadata` | `(*, api_key=None, fetch=None, timeout_seconds=20)` |
| `LivePdfAnalysis` | `(store, *, ocr=None, vision=None, provider_version="none", retry_tag="")` |
| `LiveVideoAnalyzer` | `(store, provider, *, model_version, silence_verifier=None, timing_version="no-silence-verification", policy=VideoPolicy())` |
| `LearningEngine` / `LiveGraphAccess` | optional `semantic=` scorer (none configured) |

`max_calls` caps spend per adapter instance. The default `VideoPolicy` analyses up to 6 one-minute windows (6 minutes); `scripts/live_video.py` uses 120 s windows, up to 8 windows / 12 minutes.

## 1. Source ingestion

| Function | Input | Output |
|---|---|---|
| `ai.pdf(source, *, lesson_id)` | file path or `bytes`; authorised lesson id | lesson manifest `dict`: pages → blocks (ids, bbox, kind) |
| `ai.youtube(url, *, lesson_id)` | public YouTube URL | lesson manifest `dict`: moments (`time_ms`), descriptions, schedule policy (`on_demand`) |

Only supported facts are eligible for answers. Typed extraction, consistency checks and graph validation run automatically.

Current published revision: `ref = store.active_ref(ctx, lesson_id)`.

### 1a. Narration in natural pauses (YouTube, optional)

Pass a gap finder to the video analyser:

```python
from pipeline.adapters.gemini_pauses import GeminiGapFinder
finder = GeminiGapFinder(config.video_model, cache_dir="review_data/vision_cache")
video = LiveVideoAnalyzer(store, observer, model_version=observer.version,
                          gap_finder=finder, gap_version=finder.version)
```

or `python scripts/live_video.py analyze <url> --gaps`. Gemini (one extra call per window) estimates where speech
pauses and what is on screen during each pause. Validated descriptions appear in `lesson["gap_cues"]`:

| Field | Meaning |
|---|---|
| `gap_start_ms`, `gap_end_ms` | Gemini's estimate of the pause (owner probe: about 1 s off at each end) |
| `play_at_ms` | start speaking here (gap start + 1 s margin) |
| `pause_at_ms` | if still speaking here (gap end − 1 s), pause the video until the narration ends |
| `text` | what to read aloud (the generated on-screen description) |
| `estimated_speech_ms`, `fits` | speaking time at 160 words/min, and whether it fits before `pause_at_ms` |
| `audio` | what fills the pause ("music", "silence", ...) |
| `timing_basis`, `policy` | always `"estimate"`, `"estimated_gap"` |

Player algorithm (frontend; the YouTube iframe gives time and volume control, not the audio itself):

1. Every ~250 ms read `player.getCurrentTime()`.
2. When time ≥ `play_at_ms` and the cue has not played (and playback rate is 1×): lower the video volume
   (`setVolume(20)`), speak `text` with the device's speech synthesis.
3. If time reaches `pause_at_ms` while still speaking: `pauseVideo()`; resume when speech ends.
4. When speech ends: restore the volume.
5. If the learner seeks past `pause_at_ms`, or the rate is not 1×, skip the cue (it stays available as an on-demand hint).

Lowering the volume covers small timing errors; pausing guarantees the narration is never cut off.

## 2. Focus — what the learner has selected

Every question and practice call takes a `Focus`, built from the manifest:

```python
focus = Focus(lesson_id="maths-ws", revision=ref.revision, item_id="p1_b7",
              location=PdfLocation(page=1, block_id="p1_b7"),   # or VideoLocation(time_ms=95_000)
              selection_epoch=3)                                 # increment whenever the selection changes
```

`Focus(lesson_id, revision, item_id, location, selection_epoch, visual_id=None, cursor_x=None)`. When `selection_epoch` changes, any in-flight answer for the old selection is dropped. For video, only facts up to `time_ms` are used.

## 3. Typed question

| Function | Input | Output |
|---|---|---|
| `ai.ask_detailed(focus, text, session_id, turn_id)` | focus, question, session id, unique turn id | `Answer` |
| `ai.get_evidence(lesson_id, revision, evidence_ids)` | ids from `answer.citations` | `Evidence` records (page and bbox, or time range; source text) |

`Answer(turn_id, status, answer, spoken_text, uncertain, citations, derivation, revision, clarification=None)`; `status` is `answered | clarify | insufficient | cancelled | failed`. Reuse the same `session_id` for follow-ups ("and at negative two?"). On `clarify`, show `clarification` and send the learner's reply as the next turn.

## 4. Voice question (async, streaming)

```python
turn = ai.open_turn(focus, AudioSpec(encoding="pcm_s16le", channels=1,
                                     sample_rate_hz=16000, frame_ms=100), session_id)
ai.push_audio(turn.turn_id, sequence=n, pcm=frame_bytes)   # one call per 100 ms frame → VoiceEvents
ai.poll_turn_events(turn.turn_id)                          # partial_transcript, endpoint, ...
events = ai.finish_turn(turn.turn_id)                      # final_transcript + answer
ai.cancel_turn(turn.turn_id, reason="user_tapped_stop")
ai.close_voice()                                           # at shutdown
```

`open_turn(focus, audio_spec, session_id, policy=None) -> TurnHandle(session_id, turn_id, selection_epoch, deadline_at, audio_spec)`.
`VoiceEvent(session_id, turn_id, sequence, selection_epoch, kind, segment=None, transcript=None, answer=None, reason=None)`, with `kind` one of `speech_started | partial_transcript | endpoint | final_transcript | answer | cancelled | failed | no_speech`. The `answer` event carries the same `Answer` as section 3.

## 4a. Reading aloud (Gemini TTS)

| Function | Input | Output |
|---|---|---|
| `await ai.synthesise_answer(answer, voice, preferences=SpeechPreferences(include_derivation=False))` | an `Answer`; a Gemini voice name (e.g. `"Kore"`) | `SpeechOutput(text, audio, fallback_reason)` or `None` for a cancelled answer |
| `await ai.speak(text, voice)` | pipeline-produced text: `gap_cue["text"]`, `practice.prompt`, `feedback.explanation` | `SpeechOutput` |

`audio` is a complete WAV file (24 kHz mono) ready to play. Maths is spelled out before synthesis
("p(x) = -5" → "p of x equals negative 5"). Only that text is sent to Google, never the student's voice.
If the provider fails or times out, `audio` is `None`, `fallback_reason` says why, and `text` is still there:
speak it with the device voice. Audio is cached by model, voice and text, so repeated narrations and prompts are free.
For pause narration, request the audio a few seconds before `play_at_ms` (a call takes about 1–3 s).

## 5. Practice and grading

| Function | Input | Output |
|---|---|---|
| `ai.select_concept(focus, learner_choice=None)` | focus; optional node id or label ("dashed curve") | `ConceptSelection` |
| `ai.create_practice(focus, *, learner_choice=None, seed=0, tolerance=Decimal(0))` | focus; optional curve/cell choice | `PracticeItem(item_id, version, concept, prompt, citations)` — the key stays server-side |
| `ai.grade_attempt(item_id, version, response, *, attempt_id=None)` | text (`"1/2"`, `"0.5"`, `"negative two"`) or the `Transcript` from a voice turn | `AttemptResult(attempt_id, item_id, version, status, clarification=None)`; `status`: `correct | incorrect | clarify` |
| `ai.explain_feedback(attempt_id)` | attempt id | `Feedback(result, explanation, derivation, citations, revisit: Focus, style)` |
| `ai.get_learning_progress(concept)` | `ConceptSelection` | `LearningProgress` |
| `ai.set_explanation_style(style)` | `"auto" | "brief" | "guided"` | — |

Blank and footnote-qualified table cells are refused as practice. Rubrics and progress live in process memory with a 30-minute TTL; persist progress in the app if needed. Navigate to `feedback.revisit` to show the learner where to look.

## 6. Retrieval and PDF ↔ video pairing (mock-tested only)

| Function | Input | Output |
|---|---|---|
| `ai.retrieve_detailed(focus, query, constraints=RetrievalConstraints())` | focus, query | `EvidenceBundle` |
| `ai.pair_sources(pdf_focus, video_focus)` | two foci | `SourcePair` (with `pair_id`) |
| `ai.retrieve_pair(pair_id, query, constraints=...)` | pair id, query | `PairedRetrieval` |
| `ai.compare_pair(pair_id, *, x=None)` | pair id; optional x | `PairedComparison` |
| `ai.unpair_sources(pair_id)` | pair id | — |

## 7. Prepared (demo) mode

`Pipeline()` with no arguments runs the original offline demo: `ai.pdf(...)`, `ai.youtube(...)`, `ai.ask(lesson, item_id, question)`, `ai.practice(lesson, item_id)`. The command line (`python -m pipeline pdf|youtube ...`) uses this mode only.

## 8. Errors

Calls raise typed errors from `pipeline.errors` / `pipeline.reasoning.errors`, for example `ConfigurationError` (missing key or model), `InputValidationError` (bad focus or input), `AccessDeniedError` (lesson not in the `RequestContext`), `ProviderError` / `ProviderTimeoutError`, `FeatureUnavailableError` (port not configured), `InsufficientEvidenceError` (nothing validated supports it), `OutputValidationError` (model output rejected). Provider failures inside a question return `Answer(status="failed")` instead of raising.
