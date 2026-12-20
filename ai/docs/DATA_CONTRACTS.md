# Data contracts

## Existing schema 2.0

`contracts/runtime_pdf.json` and `contracts/runtime_youtube.json` are output examples. `contracts/pdf.json` and `contracts/youtube.json` provide prepared visual parameters. Lesson IDs are random per run. The CLI and `Pipeline` facade return JSON-serializable dictionaries.

| API / record | Current shape |
|---|---|
| `pdf(path or bytes)` | Lesson dict with schema/analysis version, language, mode, lesson_id, source_type, page_count, pages, visuals, notice |
| `youtube(url)` | Lesson dict with shared metadata, video_id, duration_ms (currently null), moments, skipped, visuals, notice |
| `ask(lesson, item_id, question)` | `{answer: str or null, uncertain: bool, citations: list}` |
| `practice(lesson, item_id)` | `{prompt, answer_key, citation}` or null; protect private key in consuming application |
| PDF location | `{page: 1-based int, block_id: str}` |
| Video location | `{time_ms: int}` |

## Implemented live extension 2.1

| Record | Contract and validation |
|---|---|
| RequestContext | owner_scope, session_id, allowed_lesson_ids, language, request_id from authorised caller |
| Lesson | Existing metadata plus revision, graph_revision, capabilities, warnings, coverage; immutable source revision |
| Focus | lesson_id, revision, item_id, location, optional visual_id/cursor_x, selection_epoch; validate against pinned scope; x=0 valid |
| Location | Exactly one PDF page/block/optional normalized upright bbox or video time_ms/optional end_ms |
| Evidence | id, source_revision, location, raw text or crop, extraction method, model version, review state; video modality/timing basis |
| Claim | subject/predicate/object, evidence IDs, qualifiers and proposed/accepted/disputed/rejected state |
| Answer | turn_id, status, answer, spoken_text, uncertain, citations, derivation, optional clarification, revision; only answered is certain |
| AudioSpec | pcm_s16le, mono, 16 kHz, 100 ms frames (3,200 bytes) |
| TurnMemory | session/lesson/revision, resolved entities/operation, last_x, expiration; verified successful semantics only |

Validated immutable dataclasses are in `pipeline/contracts.py`. `record_dict` returns a JSON-ready dictionary, while `Lesson.to_dict()` emits schema `2.1`, mode `live`, and a source-specific payload. Typed nested objects are used when constructing records; the graph's location decoder validates mutually exclusive source locations. The live lesson manifest includes scope, source-specific locations and normalized coverage. Graph-level evidence existence and automated validation checks are implemented in Phase 2; prepared runtime examples are unchanged. Live visuals use `review_status=automatic` or `unclear`. Historical and prepared records may contain `verified`. The persisted `review_state` records evidence eligibility. The graph’s legacy `reviewer` column holds validator versions on new writes.

`PipelineConfig` validates positive limits, mode and model/analysis IDs. `SourceRequest` carries the configuration, caller identity and newly generated lesson ID. The live manifest must match owner, language, lesson ID, source and analysis version. Subsequent authorised reads require the lesson ID in the caller's `allowed_lesson_ids`. See the [function and contract catalogue](implementation/phase_01_core_architecture.md#e-inputoutput-contracts) for examples and current restrictions.

## Phase 2 graph contracts

| Record | Important fields and invariants |
|---|---|
| RevisionScope / GraphRef | Composite owner_scope, lesson_id, revision; GraphRef points to the pinned completed revision for reads |
| RevisionSpec / BuildHandle | SHA-256 source digest, source kind/bounds, mode, language and version tuple; build scope + token + reuse flag |
| Node / Alias | Stable ID from scope, kind, parent and local anchor; canonical attributes JSON, optional navigation and visual anchors; alias is separate from identity |
| Edge / ClaimEvidence | Subject, predicate, exactly one node or typed literal target, polarity, qualifiers, condition IDs, extraction version and proposed/accepted/disputed/rejected state; support/contradict links |
| Evidence | Existing typed source location, pinned revision, method/model, original raw text or opaque `crop:<id>`, trusted review state |
| GraphManifest / SearchChunk | Ordered typed items, coverage and warnings; intact source group text, heading path and scoped node/item/evidence IDs |
| GraphSnapshot / ValidationReport | Consistent scoped records, spec, generation; errors block transactional publication and warnings remain explicit |
| RetrievalConstraints / EvidenceBundle | Allowed predicates and default depth 2/40 nodes/80 claims/160 evidence/8 chunks; ranked anchors, chunks, validated support, rejected claim reasons and warnings |
| DeletionReceipt | Scoped ref, deleted flag, opaque crop refs for future external storage cleanup |

`Pipeline.get_evidence(lesson_id, revision, evidence_ids)` returns an ordered tuple of typed Evidence for an explicitly configured live graph. `GraphRetriever.retrieve` returns the full scoped evidence bundle for Phase 3 reasoning. Prepared graph mode is accessible through the deterministic fixture and direct graph store, while `LiveGraphAccess` rejects prepared revisions. See [Phase 2 contract example](implementation/phase_02_knowledge_graph.md#e-inputoutput-contracts).

## Phase 3 reasoning contracts

| Record / interface | Important fields and invariant |
|---|---|
| IntentCandidate | operation, original entity mentions/spans, independently normalized exact x, requested unit, extremum/predicate/direction, missing slots; closed operation and field allowlist |
| BoundIntent | pinned Focus, ordered scoped entity IDs, exact Decimal x, operation, binding claim IDs and unresolved slots; only fully bound meaning can compile |
| QuadraticOperand | validated equation identity, exact a/h/k, output unit, optional mathematical-domain and plotted-range bounds, support IDs |
| PlanStep / Plan | allowlisted action, scoped entities, bounded Decimal literal and references to earlier steps; pinned graph and bound meaning |
| CheckedPlan / AnswerDraft | validated operand support, deterministic result text/speech, calculation trace, claims and evidence IDs; independently revalidated and recomputed |
| Answer | existing Phase 1 typed result; `answered` has accepted citations and uncertainty false; clarify/insufficient/cancelled/failed have uncertainty true |
| TurnStateStore | scope owner/session, question/focus hash, previous successful bound meaning, separate pending clarification, terminal answer cache; default 300 s TTL, maximum 512 cached turns |
| ReasoningPort | `ask_detailed(focus, text, session_id, turn_id, context) -> Answer` |

`Pipeline.ask_detailed(focus, text, session_id, turn_id)` uses injected live reasoning and evidence ports and verifies returned citations against accepted source records. `Pipeline.ask` preserves prepared output and projects richer live citations as physical location plus evidence ID and source revision. Actual voice transcript integration follows Phase 4. The detailed [Phase 3 contract example](implementation/phase_03_neurosymbolic_reasoning.md#e-inputoutput-contracts) contains the checked comparison and evidence links.

## Phase 4 voice records

| Record / interface | Invariant |
|---|---|
| AudioSpec / FrameState | PCM signed 16-bit little endian, mono, 16,000 Hz, 100 ms, 3,200 bytes per full frame; zero-based consecutive sequences, one short even-byte final frame |
| VoicePolicy / TurnHandle | At most 30 seconds; optional RMS endpoint, capture deadline, session/turn IDs and frozen selection epoch |
| TranscriptSegment / TranscriptAlternative / UncertainSpan | Provider result ID and bounded millisecond interval, partial/final flag, original text and alternatives with optional confidence, uncertainty offsets |
| Transcript / MathSpeechResult | Ordered final segments only, assembled text and offsets; preserved question or explicit ambiguity clarification |
| VoiceEvent | session_id, turn_id, sequence, selection_epoch, kind and typed segment/transcript/answer or machine-readable reason |
| SpeechPreferences / SpeechOutput | Explicit derivation preference, speech-ready text and optional audio bytes or fallback reason |
| VoiceReasoningPort | prepare_focus and cancel_turn in addition to checked ask_detailed; cancellation receives the frozen focus |

Events include speech_started, partial_transcript, endpoint, final_transcript, answer, cancelled, failed and no_speech. Event sequences increase per turn; they may skip when transient partials are coalesced or superseded. A terminal batch is replayable for up to five minutes, bounded to 32 completed turns. Use the same event sequence to deduplicate across polling and finish retries. Audio remains binary transport. SpeechOutput.audio is bytes and requires a separate binary transport from record_dict JSON event serialization.

## Phases 5 and 6 source revisions

| Record / interface | Invariant |
|---|---|
| SourceRequest | Explicit authorised lesson ID, context and live config for graph publication |
| DocumentRef / PageMeta / Glyph / Span | Source bytes and digest, physical page, dimensions, rotation and measured glyph/text boxes, offsets, native/OCR provenance and review state |
| Region / CropRef | Upright normalized page rectangle, ordered region type, bounded bitmap dimensions/stride and crop-to-page mapping |
| EquationCandidate / TableCell / FigureCandidate | Raw and normalized restricted expression, checked geometry, table row/column/merged extents, units and labels, validated visual relationships |
| VideoMetadata / VideoRef / Window | Canonical YouTube ID, permission and playback flags, duration, provider source version, clip capability and bounded non-empty interval |
| WindowObservation / Observation / ValidatedFact | Relative or absolute integer interval, track/state, visible/spoken facts, uncertainty, timing basis estimate and separate review state |
| GapDecision / SilenceInterval / DescriptionCue | Explicit missing-fact decision or skip reason, trusted silence bounds and scheduled text with duration and margins |
| VideoMoment schedule | pause_video or on_demand at observation; verified_silence requires a later/equal start, positive estimated duration, a gap end with margin, and video-bound timing |
| GraphManifest.lesson | Optional immutable typed Lesson persisted in the same graph revision; must match owner, lesson/revision, source type, physical bounds, coverage and navigation |

The public `Pipeline.pdf(source, lesson_id=...)` and `Pipeline.youtube(url, lesson_id=...)` accept a caller-authorised lesson identity. The existing prepared and mock calls remain compatible. Real graph-publishing adapters require a lesson ID in RequestContext.allowed_lesson_ids. Published source manifests store raw typed records for exact round-trip reuse. The JSON-facing Lesson.to_dict keeps schema 2.1 and the existing pause schedule by default.

## Phase 7 learning records

| Record / interface | Invariant |
|---|---|
| SemanticScorer | Optional relevance scores for the bounded eligible SearchChunks, finite values in [0, 1] keyed by submitted IDs |
| ConceptSelection | Pinned Focus, scoped node ID, label and kind |
| PracticeItem | Opaque item/version, concept, public prompt and validated EvidenceLinks; private rubric resides in LearningState |
| AttemptResult | Attempt ID, item ID, version, correct/incorrect/clarify; clarification only for unresolved response |
| LearningProgress | Concept-scoped graded and correct attempt counts and last graded status |
| Feedback | Attempt, grounded correction, optional derivation, validated citations and revisit Focus, brief/guided style; clarification does not reveal rubric |
| SourcePair | Explicit same-session pairing of distinct PDF and YouTube lesson selections |
| PairedRetrieval / SourceReading / PairedComparison | Separate pinned source bundles and citations, status, literal shared facts or compatible checked numerical comparison |

The live Pipeline.practice projection contains public PracticeItem fields and no answer key. The typed create_practice API reports unsupported evidence explicitly. The existing prepared practice result remains compatible. Grade accepts typed text or the existing finalized Transcript, preserves alternatives and returns clarify when plausible answers differ. Exact numeric evaluation supports decimals, signed English numbers and rational equivalents with an explicit nonnegative tolerance. Source-specific identifiers and video horizons remain checked on retrieval and feedback.
