# Architecture

The [Phase 3 architecture](implementation/phase_03_neurosymbolic_reasoning.md#b-architecture) implements checked symbolic reasoning on the scoped SQLite graph behind the Phase 1 facade and adapter interfaces. The existing prepared provider, native PDF extraction and CLI remain usable with schema 2.0. Explicit `Pipeline.live` produces schema 2.1 only when caller-injected adapters return a matching validated manifest.

Target dependency flow:

```mermaid
flowchart TD
    API[Python facade and typed contracts] --> ORCH[Pipeline orchestration]
    ORCH --> PDF[PDF adapters]
    ORCH --> VIDEO[YouTube adapter]
    ORCH --> GRAPH[Scoped graph and retrieval]
    ORCH --> REASON[Intent and symbolic reasoning]
    ORCH --> VOICE[Voice sessions and transcription]
    PDF --> GRAPH
    VIDEO --> GRAPH
    VOICE --> REASON
    REASON --> GRAPH
    REASON --> OUT[Verified Answer and speech text]
```

Provider-specific I/O is behind `LivePorts`; `SourceRequest` carries the generated lesson ID, authorised caller context and config. `SQLiteGraphStore` stores graph records under the composite owner/lesson/revision key and publishes the graph, index and navigation manifest transactionally. `GraphRetriever` resolves exact aliases and follows validated claims under explicit caps. `ReasoningEngine` validates the injected IntentPort output, binds selected entities and exact parameters, compiles a restricted plan, revalidates and executes it against accepted graph evidence, then independently recomputes the answer. `TurnStateStore` retains bounded scoped semantics and idempotent terminal answers, and cancels stale work without changing prior successful memory. `LiveGraphAccess` and `Pipeline.ask_detailed` verify actual source citations. The prepared worksheet reasoner is exercised directly on prepared graph revisions; live-mode tests use synthetic graphs and mock intent candidates. Voice capture, playback, authentication and deployment belong to the application engineer.

## Phase 4 voice orchestration

A live Pipeline owns one asynchronous VoiceSessionManager for its authorised application session. The manager validates the frozen Focus through ReasoningEngine before opening ASR. Accepted PCM travels through a bounded async queue to the injected SpeechRecognitionPort. The assembler discards partial text from final reasoning, retains alternatives, and forwards one final question through Pipeline.ask_detailed. The checked Answer and final transcript form an idempotent terminal batch. Cancellation invalidates the voice token before cleanup and reserves cancellation in TurnStateStore even when reasoning dispatch has not started. Optional SpeechSynthesisPort consumes grounded spoken text and supplies audio or a text fallback. See [Phase 4 architecture](implementation/phase_04_voice_pipeline.md#b-architecture).

## Phases 5 and 6 live source adapters

PDF and YouTube processing run independently through the existing live source ports. Both construct scoped evidence, graph nodes, validated/proposed claims and lexical chunks before atomic publication of the full typed Lesson in GraphManifest. A repeated matching source/version build can recover that exact lesson from SQLite without repeating observation or visual extraction.

PDF uses PDFium for bounded glyph geometry and raster rendering. OCR and figure/table interpretation use injected ports with structural and consistency checks. Uncertain geometry or conflicting text remains traceable in proposed/disputed evidence. YouTube uses injected permitted public metadata and multimodal window observations. Relative intervals become absolute estimates, identical overlaps are deduplicated, and separately validated states retain timed evidence and directionally linked changes. A question reads only accepted completed evidence for the selected moment. The two sources are independent unless a future phase explicitly pairs them.

## Phase 7 unified retrieval and learning

GraphRetriever uses the existing local lexical and graph path. An optional SemanticScorer reranks bounded accepted chunks after authorization and temporal filtering. Its scores influence candidate order, while graph validation and actual validated evidence govern support. LiveGraphAccess exposes the full EvidenceBundle and the existing evidence-only retrieval port.

LearningEngine shares the immutable graph store and checked symbolic plan functions. An explicit concept choice or scoped focus yields a versioned practice prompt. The private rubric stays in bounded LearningState. Grading handles finalized transcript alternatives and exact numeric equivalents, and progress and style preferences remain scoped to the session. Feedback cites verified source locations. An explicit SourcePair binds a PDF focus and a YouTube focus. Paired retrieval and comparison keep each graph revision and evidence horizon independent. See the [Phase 7 report](implementation/phase_07_learning_intelligence.md).
