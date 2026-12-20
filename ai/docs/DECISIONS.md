# Engineering decisions

| Decision at audit | Rationale | Follow-up |
|---|---|---|
| Use existing `pipeline` branch | User requested it and remote tip matches local branch; historical design names differ | Normal pushes, verify remote hashes after each phase |
| Preserve prepared mode as regression baseline | Current public API and exact fixtures already run | Explicit separate live ports and validation in Phase 1 |
| Keep pypdfium2 initially | Installed pinned local dependency, supports existing regression, no GPU runtime required for text | Verify geometry, rotation and render limits in Phase 5 |
| SQLite initial graph store | Local standard-library support avoids service or GPU requirement; transactions support atomic revisions | Assess scoped indices, FTS availability and contention in Phase 2 |
| Allowlisted symbolic plans | Deterministic results and bounded execution with approved operations | Compare rational/decimal representation in Phase 3 |
| OCR, vision, video, ASR and TTS via adapters | Provider choices remain replaceable and failure handling explicit | Evaluate real provider capability, cost, privacy, licensing and availability before live integration |
| Typed voice turns and optional TTS | Application can handle microphone/playback; cancellation must invalidate late results | Implement frame and lifecycle contracts in Phase 4 |
| Measure before adding embeddings or GPU models | RTX 2050 has 4 GB VRAM; the first release can use local graph and symbolic execution | Benchmark lexical/graph retrieval before selecting semantic retrieval |

Provider candidates in the design (Textract, Bedrock, Gemini, Transcribe, Polly) are proposals. No external package/model/data was downloaded during Phase 00. Future dependency decisions must compare download size, hardware requirements, licensing, accuracy, cost and integration alternatives before installation or live use.

## Phase 1 decisions

| Decision | Rationale and integration follow-up |
|---|---|
| Frozen standard-library dataclasses with explicit validators | No additional runtime dependency. JSON-ready dictionaries preserve the prepared API, while live shape validation is explicit. |
| Explicit `Pipeline.live` and `LivePorts` | Missing adapters fail on construction; prepared provider injection remains compatible with its original methods and arbitrary non-live test mode labels. |
| Caller-supplied context and generated ingestion ID | New source analysis is explicitly scoped. The authorised caller must grant read permission to the returned lesson ID in later contexts. |
| Validate manifest after adapter call | Validate source, identity and limits before return. The service checks the completed graph and source evidence before saving a ready lesson. |
| Structured Python logging | Stage, source type, duration and failure class only. Consumer callbacks remain independently callable. |
| No automatic source adapter retry | An adapter may have partially published state. Establish atomic revision/idempotency semantics before retries. |
| Preserve compatibility of optional navigation fields | Schema 2.1 omits unresolved optional visual fields instead of emitting null visual references. |

No additional package or model was downloaded in Phase 1. Concrete model IDs, provider credentials, deadline enforcement, licensing, cost and retention are adapter-selection responsibilities for later implementation phases.

## Phase 2 decisions

| Decision | Rationale and integration follow-up |
|---|---|
| Scoped SQLite composite keys and FK constraints | Local transaction safety, isolation, replaceable GraphStore interface; future alternate stores can implement the same protocol. |
| Cache by complete source and version fingerprint | Reuse only completed content. Store active predecessor and generation to reject stale reports/builds; old pinned revisions remain readable. |
| Separate evidence insertion and validation | Adapters supply proposed evidence. Claim validation depends on accepted source support and contradictory facts are quarantined. |
| Stable scoped ID and independent aliases | Preserve symbol meaning within parent/source revision and treat plausible candidate ties as ambiguous. |
| Manifest and intact search groups published together | Keep source row/header/condition context. Scope validation and atomic index/graph activation prevent partial retrieval. |
| Scoped lexical ranking and bounded traversal | No embedding/GPU package required. Benchmark large revision scans and FTS before introducing semantic retrieval. |
| Opaque crop references and transactional deletion receipt | Prevent arbitrary file-path access. Physical crop storage and cleanup are responsibilities of the future source artifact adapter. |
| Prepared fixture review provenance | Real worksheet logical anchors without measured geometry; explicit prepared mode rejected by live graph access. |

No external dependencies were added. A persistent incomplete build requires an explicit failure transition; crash-lease recovery and persistent conversational turn state are later work.

## Phase 3 decisions

| Decision | Rationale and integration follow-up |
|---|---|
| Injectable intent interpretation with strict candidate validation | Local rule grammar and mocked provider tests verify the boundary. Real neural parsing and quality require actual provider configuration and evaluation. |
| Reviewed vertex form plus independent coefficient claims | Validate agreement through a restricted full-match grammar and exact Decimal arithmetic; no arbitrary expression execution. |
| Allowlisted plan compiler and independent recomputation | Fixed operations, checked operands, graph/evidence scope, units and domain prevent model-generated numeric answers. |
| Separate validated mathematical-domain and plotted-range claims | Reject computations outside mathematical domain, render algebraic extrapolation explicitly. |
| Direct source statements and deterministic rendering | Retain source qualifications, verified signs and citations without inventing external causes. |
| Scoped five-minute in-memory turn semantics | Retains exact prior operands/x, separate pending clarification and bounded terminal cache; does not add learner questions to the persistent graph. |
| Explicit cancellation lease invalidation | Prevent late results from replacing successful memory; real asynchronous speech/network cancellation follows Phase 4. |
| Live facade citation cross-check | Preserve actual evidence locations and IDs, validate accepted review state and temporal constraints against the graph boundary. |

No additional runtime dependency or external inference was used. A persistent conversational memory store is not required for the short-lived initial question flow; restart loses transient turn state. Real model provider and supported arithmetic coverage are future integration/evaluation work.

## Phase 4 voice interaction

| Decision | Rationale |
|---|---|
| Raw 16 kHz PCM, bounded async queue | Agreed deterministic transport, sequence validation and predictable 960,000-byte maximum capture. |
| Manual stop default, optional local energy endpoint | The application can use M to start/finish; RMS is a configurable heuristic with sample-based timeout and trailing silence. |
| Final-only ASR and explicit math clarification | Preserve alternatives, signs and numbers; do not use an arbitrary confidence threshold or dispatch partial text. |
| Turn identity, selection epoch and cancellation tombstone | Reject stale responses and prevent cancelled reasoning from affecting successful conversation state. |
| Independent checked answer and optional TTS | Keep one source-grounded reasoning path and support client speech when synthesis is unavailable. |
| Intent and speech adapters injected | Deterministic tests exercise streaming behavior without external inference or credentials. Actual provider choice and calibration await integration. |

## Phases 5 and 6 live processing

| Decision | Rationale |
|---|---|
| Caller-authorised lesson ID | Graph publication and follow-up reads must share the same scope. The explicit keyword preserves the older prepared and mock entry points. |
| Typed lesson and graph published together | Recover the exact navigation and narration manifest after reopen and avoid repeating inference for matching revisions. |
| Local PDFium geometry and replaceable OCR/vision validation | Native extraction retains source spelling and measured regions. Geometry, schema and consistency checks determine evidence eligibility. |
| Bounded public YouTube window analysis | Canonical IDs, explicit permission metadata, clipping capability and overlap-aware budgets constrain provider work. |
| Conservative timing and separate silence verification | Estimated intervals are never frame-exact. A state becomes navigable after its evidence completes; narration defaults to pause, and automatic timing needs verified margins. |
| Independent source graph revisions | No cross-lesson relationship or data access is inferred from a shared equation, visual or topic. |

## Phase 7 learning and retrieval

| Decision | Rationale |
|---|---|
| Optional bounded semantic reranking | Lexical and graph retrieval remain available. Send only authorized eligible candidates and validate scores, then use validated evidence for reasoning. |
| Explicit source pairing | PDF and video graph identities stay independent. An authorized learner pairs exact pinned selections, and either source must meet its own evidence/time checks. |
| Checked evaluator generates private rubrics | Practice variations use accepted source equations, table values or source text. Public practice has an opaque version without the expected response. |
| Exact numeric grading and explicit unit/tolerance handling | Accept equivalent rational forms and supported spoken numbers without executing learner input. |
| Separate clarification result | Competing final transcript alternatives do not count as incorrect and do not expose the solution. |
| Bounded session learning memory | Idempotent attempt IDs, concept counts, preferences and pair registration remain owner/session scoped, with expiry and no raw learner response retained. |
| Personalized feedback from checked evidence | Learner-selected explanation style overrides automatic guidance and revisits the pinned source. |

## 2026-12-20 — Equations printed without a unit are plain numbers

Owner decision (Gargi). When no validated unit claim exists for an equation or its curve, the reasoner treats its values as plain numbers ("unitless") instead of refusing. Two different validated units remain a conflict and are refused. Trade-off accepted: an equation whose unit appears only in surrounding prose (not in the equation, axis, legend or table header) is answered without that unit. Implemented in `pipeline/reasoning/grounding.py`; tests in `tests/test_pdf_graph_naming.py::PlainNumberEquationTests`.

## 2026-12-20 — Narration in estimated speech pauses (YouTube)

- Owner probe (`scripts/probe_pause.py`, video RC5VdTvAdVI, clip 01:30–03:30): Gemini placed the owner's 02:08–02:33 pause at 02:07.0–02:31.8 (start −1.0 s, end −1.2 s, overlap 23.8 s, IoU 0.92) without being told where it was. Evidence: `docs/evidence/probe_pause_RC5VdTvAdVI.json`. One sample only.
- Owner decision: read the on-screen description (Gemini's `on_screen` text) aloud in the pause, rather than a shortened summary.
- Implemented as a separate, optional gap finder (`GeminiGapFinder`) so existing observations and evidence are untouched. Timings are labelled estimates (`policy="estimated_gap"`), never "verified silence". Scheduling validates the time bounds of each cue. 1 s margins; the player lowers the video volume while narrating and pauses the video if the narration would run past the estimated end.
- Not yet measured: accuracy over many pauses; short (under 2.5 s) pauses are not narrated.
