# Python integration guide

**Live providers:** the concrete adapters are `GeminiIntentProvider` (`pipeline.adapters.gemini_intent`), `WhisperStreamingASR` (`pipeline.adapters.whisper_asr`), `GeminiPdfVision` (`pipeline.adapters.gemini_vision`), `YouTubeDataMetadata` and `GeminiVideoObserver` (`pipeline.adapters.youtube_metadata`, `pipeline.adapters.gemini_video`). `scripts/live_pdf.py`, `scripts/live_video.py` and the `tests_live/` modules show them wired end to end. Every public function with its inputs and outputs is in the [API reference](API_REFERENCE.md). Docker commands, environment variables and the analysis workflow are in the [Phase 9 handoff](implementation/phase_09_handoff.md). Where a section below says "injected adapter", these are the ones to inject.

Current mode requires Python 3.11+ and the pinned `pypdfium2` dependency for PDF sources. No server, browser, credentials or cloud infrastructure is required for the prepared fixture tests.

```python
from pipeline import Pipeline

worker = Pipeline(progress=print)
lesson = worker.pdf("examples/curves.pdf")
answer = worker.ask(lesson, "p1_curve_1", "vertex")
practice = worker.practice(lesson, "p1_curve_1")
assert answer["uncertain"] is False
```

Use IDs from `pages[].blocks` or `moments`. The public answer dictionary contains `answer`, `uncertain` and `citations`. An unknown item raises `ValueError`; unsupported questions return null answers and uncertainty. Practice results contain private rubrics and must be protected by the consuming application. The sample PDF and prepared video are the only sources with fixed visual inference. Other PDFs get native text where available and other valid YouTube IDs get empty timelines. CLI progress goes to stderr.

## Explicit live source integration

```python
from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import RequestContext
from pipeline.ports import LivePorts

def make_live_pipeline(pdf_adapter, video_adapter, owner_scope, session_id, request_id):
    config = PipelineConfig(mode="live")
    context = RequestContext(owner_scope, session_id, (), "en", request_id)
    return Pipeline.live(config, context, LivePorts(pdf_adapter, video_adapter))
```

The application supplies authorised identity and concrete source adapters implementing `analyze_pdf(data, request, progress)` and `analyze_video(video_id, request, progress)`. Both return a typed `Lesson` with compatible scope and metadata and are checked before serialization. The adapter interfaces are ready, and their wiring has been mock-tested in `tests/test_pipeline_live.py`. Concrete real-analysis adapters are scheduled for Phases 5 and 6. Configuration can be loaded explicitly from `PipelineConfig.from_env()` with the `.env.example` key names. Preserve a lesson's returned revision and grant permission for the returned lesson ID in subsequent authorised contexts. Catch `PipelineError` subclasses for recoverable input/configuration/output/provider failures; filesystem access may raise `OSError`.

Future application integration will freeze the selected `Focus` before audio capture and use `open_turn`, `push_audio`, `finish_turn`, and `cancel_turn`. The UI owns M/Escape handling, device permission, PCM conversion and playback. The Python side will validate sequences and handle final-only question dispatch, cancellation and late events. `AudioSpec` currently validates 16 kHz mono signed PCM with 100 ms, 3200-byte frames. Phase 3 implements typed questions through `ask_detailed` with the frozen focus. Voice events should carry session, turn sequence and selection epoch; streaming voice and practice remain pending their phases.

## Phase 2 scoped graph integration

```python
from pipeline.contracts import Focus, PdfLocation, RequestContext
from pipeline.graph.fixtures import build_prepared_worksheet
from pipeline.graph.search import GraphRetriever
from pipeline.graph.store import SQLiteGraphStore

ctx = RequestContext("owner", "session", ("worksheet",), "en", "request")
store = SQLiteGraphStore()
try:
    ref = build_prepared_worksheet(store, ctx, "worksheet")
    focus = Focus("worksheet", ref.scope.revision, "p1_curve_5", PdfLocation(1, "p1_curve_5"), 0, "curve_5", 3)
    bundle = GraphRetriever(store).retrieve(ctx, ref, "solid curve and dashed curve", focus)
    print([e.raw_text for e in bundle.graph.evidence if e.id.startswith("equation_")])
finally:
    store.close()
```

This is deterministic prepared graph retrieval. For persistent local use, select a private filesystem database path and inject `SQLiteGraphStore(path)`. The caller supplies a `RequestContext` authorising the lesson for graph build and any later read. The graph store publishes a `GraphRef`; keep that exact revision in Focus. `GraphRetriever` returns candidates and evidence for reasoning. A live source adapter can use `LiveGraphAccess(store)` for the `retrieval` and `evidence` fields of `LivePorts`, enabling `Pipeline.get_evidence(lesson_id, revision, (evidence_id, ...))`. `LiveGraphAccess` refuses prepared graph revisions. Phase 3 integrates symbolic reasoning as shown below; actual live source processing remains a future phase. See the [Phase 2 report](implementation/phase_02_knowledge_graph.md) for the graph function contracts and limitations.

## Phase 3 typed questions and follow-ups

```python
from pipeline.config import PipelineConfig
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider

# Use the open store, ctx and pinned prepared focus from the graph example.
engine = ReasoningEngine(store, RuleIntentProvider(), PipelineConfig())
answer = engine.ask_detailed(focus, "How much higher is this one than the solid one?",
                             "session", "turn-1", ctx)
followup = engine.ask_detailed(focus, "And at one?", "session", "turn-2", ctx)
```

This is a prepared local reasoning example. Both answers are verified four-unit comparisons with actual evidence IDs. Preserve the same engine/session and focus epoch for implicit follow-ups. Use unique turn IDs, replay the same ID only for an identical request, and render `Answer.status` and `spoken_text` as provided. A changed or cancelled question cannot overwrite previous successful semantics. `ReasoningEngine.cancel_turn(ctx, session_id, turn_id)` invalidates active typed work.

For a real live graph, configure the source adapters and `PipelineConfig(mode="live")`, construct `ReasoningEngine(store, intent_adapter, config)` and `LiveGraphAccess(store)`, then pass them as the `reasoning`, `retrieval` and `evidence` fields of `LivePorts`. Call `Pipeline.ask_detailed(focus, text, session_id, turn_id)`. The live path verifies citation IDs and locations against the graph. The legacy `ask` projection stays compatible, but it has no explicit cursor x or actual selection epoch. Use detailed Focus for the accessible learning flow. Real neural and speech adapters are pending; see [Phase 3 report](implementation/phase_03_neurosymbolic_reasoning.md).

## Phase 4 asynchronous voice integration

Create and reuse one live Pipeline per authorised application session and event loop. Inject a stream-capable speech adapter into LivePorts.speech along with the checked ReasoningEngine and LiveGraphAccess. The application requests microphone permission, freezes the current Focus (including epoch and revision), converts captured audio to raw PCM and owns keyboard events, network transport and playback.

```python
from pipeline.contracts import AudioSpec
from pipeline.voice.contracts import VoicePolicy

# In one async application session after permission and selection:
turn = await ai.open_turn(focus, AudioSpec(), ctx.session_id, VoicePolicy())
for sequence, pcm in enumerate(raw_pcm_frames):
    for event in await ai.push_audio(turn.turn_id, sequence, pcm):
        display(event)
# Poll ai.poll_turn_events(turn.turn_id) for asynchronous notifications.
for event in await ai.finish_turn(turn.turn_id):
    display(event)
```

On Escape or invalidated selection call await ai.cancel_turn(turn.turn_id, "escape"). Use the event's session_id, turn_id and selection_epoch to match the visible selection, and deduplicate by sequence. Finish retries replay the same result; cancel after the terminal result returns that existing terminal event. On disconnect await ai.close_voice(). Cancellation drops late ASR/reasoning responses. For an answer event, await ai.synthesise_answer(event.answer, "default") provides optional provider audio or speech-ready text for client synthesis. Stop any existing client playback when selection changes or Escape is pressed. The speech providers are caller-injected; no cloud provider has been exercised.

## Phases 5 and 6 live PDF and YouTube integration

The application creates an authenticated RequestContext containing the intended lesson IDs. Reuse the same private graph store through the source adapters, LiveGraphAccess and ReasoningEngine.

```python
from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import RequestContext
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.pdf import LivePdfAnalysis
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.ports import LivePorts
from pipeline.reasoning.engine import ReasoningEngine

ctx = RequestContext("owner", "session", ("worksheet", "video"), "en", "request")
config = PipelineConfig(mode="live")
store = SQLiteGraphStore("private_graph.sqlite")
access = LiveGraphAccess(store)
pdf = LivePdfAnalysis(store, ocr=ocr_adapter, vision=vision_adapter,
                      provider_version="ocr-vision-version")
video = LiveVideoAnalyzer(store, observation_adapter, model_version="video-model-version")
engine = ReasoningEngine(store, intent_adapter, config)
ai = Pipeline.live(config, ctx, LivePorts(pdf, video, evidence=access,
                   retrieval=access, reasoning=engine))

worksheet = ai.pdf("worksheet.pdf", lesson_id="worksheet")
timeline = ai.youtube("https://www.youtube.com/watch?v=AbCdEfGhI_j", lesson_id="video")
```

The adapter variables refer to application-injected providers. A PDF can also use LivePdfAnalysis(store) for native extraction, geometry and explicit unreadable visual fallback. For a partial PDF analysis, recreate the adapter with a distinct retry_tag such as "attempt-2" and reuse the same authorised lesson ID. The prior revision remains queryable. Use an authorised pinned lesson revision and exact navigation item from the returned manifest when constructing a Focus. Both source analyzers keep a typed published lesson alongside validated graph evidence, and matching revisions are replayable across process reopen.

For video, the injected metadata/observation adapter confirms public permission, source version, duration and clipping support; it returns relative estimates for the requested window. Automatic validation withholds uncertain or irrelevant observations. A separate SilenceVerificationPort is optional. The application renders on-demand/pause hints or a verified-gap schedule and retains ownership of playback. Real providers and network timing remain to be integrated.

## Phase 7 learning and paired source integration

Inject LearningEngine with the same store and config as ReasoningEngine. Optionally configure a SemanticScorer on both LiveGraphAccess and LearningEngine for detailed and paired retrieval. A scorer implements score(query, candidates, context) and returns a dictionary of candidate IDs to finite scores in [0, 1]. The local retrieval layer filters candidates before invoking it.

```python
from pipeline.learning.engine import LearningEngine
from pipeline.graph.access import LiveGraphAccess
from pipeline.ports import LivePorts

learning = LearningEngine(store, config)
access = LiveGraphAccess(store)
ai = Pipeline.live(config, ctx, LivePorts(pdf, video, retrieval=access, evidence=access,
                                        reasoning=engine, learning=learning))
concept = ai.select_concept(focus, learner_choice="dashed curve")
item = ai.create_practice(focus, learner_choice="dashed curve", seed=1)
result = ai.grade_attempt(item.item_id, item.version, "four", attempt_id="response-1")
feedback = ai.explain_feedback(result.attempt_id)
progress = ai.get_learning_progress(concept)
ai.set_explanation_style("brief")  # auto, brief or guided
```

The example response is illustrative. The expected answer depends on the generated seed and verified source equation. Keep the private LearningEngine state server-side and return only the public item to the application. Store item_id, version and a unique attempt ID for retry. A clarify result requests confirmation without updating graded progress. Reuse a finalized Transcript from the speech boundary for spoken practice responses. On graded feedback, navigate to feedback.revisit and display the checked citations. Private rubrics, pairing and preference state have a default 30-minute TTL and are process-local.

Use ai.retrieve_detailed(focus, query) for bounded validated lexical/semantic and graph evidence. Explicitly pair two authorized independent source selections with ai.pair_sources(pdf_focus, video_focus), then call ai.retrieve_pair(pair.pair_id, query) or ai.compare_pair(pair.pair_id). The optional x argument compares two independently verified quadratic values when compatible units exist. Each result identifies its own pinned source and restrictions. On unpairing, ai.unpair_sources(pair.pair_id) revokes that session pairing. No automatic access or graph cross-link arises from shared wording.
