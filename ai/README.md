# DrishtiAI live lesson service

The Python implementation comes from the pipeline branch at fc73caa. The web integration lives in server.py and live_bridge.py. Follow [the deployment guide](../docs/LESSON_DEPLOYMENT.md) for installation and [the Python reference](../docs/PIPELINE_LIBRARY_REFERENCE.md) for underlying library methods.

Use one Uvicorn worker. Run commands from this directory. The server reads environment variables first, then the repository root .env and env files. Never commit either file. Keep credentials out of frontend configuration.

The HTTP API uses the Express bearer token. Submit one PDF or YouTube URL to POST /lessons. A successful response includes the ready lesson ID. GET /lessons lists only your submissions. GET /lessons/{id}?ms=0 returns a time-filtered manifest. GET /lessons/{id}/pdf returns the original worksheet.

POST /lessons/{id}/tutor accepts item, epoch, optional cursor_x and playback ms. Include question to ask, omit question and answer to request practice, or send answer with practice_id and version from the prompt to grade. Practice state and follow-up context are held in memory. Request a new exercise after expiry, eviction or restart.

Run python -m unittest discover -s tests for provider-independent tests. The tests_live suite has separate opt-ins for paid inference and cached source data. Keep those disabled in ordinary CI.

## Pipeline library

The section below is the pipeline branch README (commit fc73caa). Its links point into [docs/](docs/).


> The live service validates source evidence and graph integrity automatically. See [deployment and migration](../docs/LESSON_DEPLOYMENT.md).

AI development branch `pipeline`. Python 3.11+ with a command line and importable functions. Prepared-mode PDF processing requires pypdfium2. Phase 1 adds an explicit live provider boundary with typed data contracts; real live adapters are scheduled for later phases.

### Run from the extracted folder

```bash
python -m pipeline youtube "https://youtu.be/OU3XJsNX6HI" --verbose
python -m pip install -r requirements.txt
python -m pipeline pdf examples/curves.pdf --out lesson.json
python -m unittest discover -s tests -v
```

The CLI prints UTF-8 JSON by default. Progress goes to stderr. Choose a new file for each --out run.

### Python interface

```python
from pipeline import Pipeline

ai = Pipeline(progress=print)
video = ai.youtube("https://youtu.be/OU3XJsNX6HI")
document = ai.pdf("examples/curves.pdf")  # also accepts bytes
print(ai.ask(video, "plot", "Where is the minimum?"))
print(ai.practice(document, "p1_curve_1"))
```

Pass an ID from moments or pages[].blocks. The internal practice result includes the private answer key. Unknown questions return uncertain=true. Missing practice returns None. Invalid selections raise ValueError.

### Replace the prepared model

Inject your own Provider with `Pipeline(provider=your_provider)`. See tests/test_pipeline.py for a minimal replacement. Keep pipeline/worker.py responsible for assembling the output. The JSON examples in contracts/runtime_*.json are regression targets excluding the random lesson_id. The other two JSON files supply prepared numeric parameters.

| Function in pipeline/providers.py | Demo behaviour | Live integration |
|---|---|---|
| observe | Recognise the DowMath ID and supply four chapter candidates | Analyse the canonical URL and return id, ms, timing_basis and visual and speech evidence |
| describe | Skip one example cue and describe three | Compare speech and visuals, return skip with reason or on_demand with description and evidence |
| inspect_page | Match the bundled practice sheet by bytes and supply two figure blocks | Render pages, OCR missing text and describe figures with unique block IDs |
| tutor | Match sample questions on a selected visual | Ground answers in the selected item or return None |
| practice | Return a fixed prompt and answer | Generate a supported prompt and answer pair |

The demo never downloads a video. Other valid YouTube IDs produce an empty timeline. Other PDFs get native text in extraction order. Scanned pages without text are flagged for OCR. Limits are 20 MiB, 20 pages and 50,000 characters per page. Use trusted local PDFs. The sample PDF is included. Regenerating it with examples/build.py separately requires ReportLab.

The worker attaches only verified visuals. Live visuals carry automatic or unclear provenance. The current renderer-independent contract carries graph coefficients, source references and narration hints. It does not play audio.

### Phase 1 live foundation

`Pipeline()` still selects prepared mode. Applications can configure an explicit `Pipeline.live(config, context, LivePorts(pdf_adapter, video_adapter))` instance with a `PipelineConfig(mode="live")`, an authorised `RequestContext`, and concrete live source adapters. Phase 1 tests exercise this interface with local mocks. Missing or invalid ports, malformed source inputs and incompatible output manifests raise typed pipeline errors. Schema 2.1 adds scoped revisions, capabilities, warnings and coverage while retaining the legacy navigable output fields. Real graph, source extraction and voice question implementations are subsequent phases.

Use `.env.example` as a configuration reference and `PipelineConfig.from_env()` to read process environment values explicitly. See the [integration guide](docs/INTEGRATION_GUIDE.md), [data contracts](docs/DATA_CONTRACTS.md) and [Phase 1 report](docs/implementation/phase_01_core_architecture.md) for contract examples, tests and current limits.

### Phase 2 graph foundation

`SQLiteGraphStore` provides scoped persistent revisions, typed nodes and claims, source evidence, evidence validation, graph/index validation and transactional publication. `build_prepared_worksheet` creates the explicitly prepared sample graph, and `GraphRetriever` returns bounded validated evidence for the pinned learner focus. `LiveGraphAccess` connects an authorised live revision to the evidence and retrieval ports. See the [integration example](docs/INTEGRATION_GUIDE.md#phase-2-scoped-graph-integration) and [Phase 2 report](docs/implementation/phase_02_knowledge_graph.md) for local checks and the current boundary between graph retrieval and Phase 3 reasoning.

### Phase 3 checked reasoning

`ReasoningEngine` accepts an injected structured intent adapter, resolves the frozen focus against the validated graph, validates a restricted symbolic plan, calculates bounded exact results and verifies actual source citations. The prepared worksheet comparison and follow-up are working with the deterministic local adapter, while synthetic live-mode tests use mock model candidates. Wire a live reasoner and `LiveGraphAccess` through `LivePorts` to use `Pipeline.ask_detailed(focus, text, session_id, turn_id)`. See the [Phase 3 walkthrough](docs/implementation/phase_03_neurosymbolic_reasoning.md#f-execution-walkthrough) and [integration guide](docs/INTEGRATION_GUIDE.md) for running the prepared reasoning example. Real neural, voice and live source adapters require later phases.

### Phase 4 voice interaction

The async live Pipeline supports open_turn, push_audio, poll_turn_events, finish_turn, cancel_turn and close_voice with a scoped frozen focus. It validates bounded PCM, handles optional silence endpoint detection, assembles final streaming ASR results, clarifies uncertain math, routes one final question through checked reasoning, and supports optional speech synthesis with text fallback. Tests use local controlled speech adapters and validated synthetic graph evidence. See the [voice integration example](docs/INTEGRATION_GUIDE.md#phase-4-asynchronous-voice-integration) and [Phase 4 report](docs/implementation/phase_04_voice_pipeline.md). Real ASR/TTS and application microphone/playback integration remain pending.

### Phases 5 and 6 live source processing

LivePdfAnalysis performs bounded PDFium extraction, measured glyph/crop geometry, OCR and figure/table routing, automated validation and atomic graph publication. Native-only mode uses the existing PDF dependency. LiveVideoAnalyzer processes authorised public YouTube IDs through injected metadata, multimodal observation, automated validation and optional silence verification adapters. It preserves estimated intervals, distinct visual states, validated evidence, gap decisions and question anchors.

Both source adapters publish their typed navigation manifest with their scoped graph and support matching-revision reuse. The public live entry points accept an explicit authorised lesson_id. See the [integration guide](docs/INTEGRATION_GUIDE.md#phases-5-and-6-live-pdf-and-youtube-integration), [Phase 5 report](docs/implementation/phase_05_live_pdf.md) and [Phase 6 report](docs/implementation/phase_06_live_youtube.md). Real OCR, vision and video inference providers remain unverified.

### Phase 7 learning intelligence

LearningEngine adds scoped concept selection, private versioned practice rubrics, checked numeric and text grading, uncertain transcript clarification, feedback and session progress. The graph retrieval port supports optional semantic scoring of already eligible validated chunks. Explicit PDF/YouTube pairing permits independent source retrieval and comparison without merging graph scope. The live Pipeline exposes these functions through an optional LearningPort. See the [integration guide](docs/INTEGRATION_GUIDE.md#phase-7-learning-and-paired-source-integration) and [Phase 7 report](docs/implementation/phase_07_learning_intelligence.md). Real external model verification remains pending.
