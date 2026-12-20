# Function registry

Phase 7 registry updated after local implementation. `IMPLEMENTED` describes working deterministic or local functions, `MOCK_TESTED` identifies interfaces exercised with local test adapters, and `NOT_STARTED` describes future implementation. The commit column identifies the latest relevant local change or the audited baseline. No external AI provider has been verified.

| Function | Module | Phase | Status | Input → output | Dependencies | Tests / planned test | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `Pipeline.__init__` | `pipeline` | 1 | IMPLEMENTED | provider, callback → instance | get_provider | test_swap, test_video, test_construction_is_explicit | d2608a1 | pending live |
| `Pipeline.pdf` | `pipeline` | 1/5 | MOCK_TESTED | path or bytes → lesson | extract_pdf, run | test_pdf, test_invalid, test_pdf_input, test_pipeline_live | 9295a81 | mock live; deterministic prepared |
| `Pipeline.youtube` | `pipeline` | 1/6 | MOCK_TESTED | URL → lesson | video_id, run | test_video_id, test_pipeline_live | a159a86 | mock live; deterministic prepared |
| `Pipeline._resolve` | `pipeline` | 1/2 | IMPLEMENTED | lesson, item ID → item and location | items | test_selection, test_video, test_pdf | 7b81bac | prepared only |
| `Pipeline.ask` | `pipeline` | 3/7 | MOCK_TESTED | lesson, ID, text → answer dict | prepared tutor or live reasoning/evidence | test_ask, test_reasoning_pipeline | 82332ea | prepared and synthetic live graph |
| `Pipeline.practice` | `pipeline` | 7 | IMPLEMENTED | lesson, ID → prompt/key or None | _resolve, practice | test_practice, test_pdf, test_video | 42abe76 | prepared only |
| `video_id` | `pipeline.sources` | 6 | IMPLEMENTED | HTTPS URL → ID | urllib, regex | test_video_id | 295709f | deterministic |
| `extract_pdf` | `pipeline.sources` | 5 | IMPLEMENTED | PDF bytes → page text dicts | PDFium | test_pdf_input, test_pdf, test_invalid | 9295a81 | local baseline |
| `fixture` | `pipeline.providers` | 1 | IMPLEMENTED | fixture name → dict | JSON, Path | test_contracts | afdf130 | prepared only |
| `Prepared.observe` | `pipeline.providers` | 6 | IMPLEMENTED | video ID → observations | DEMO_ID | test_video, test_unknown_sources | afdf130 | prepared only |
| `Prepared.describe` | `pipeline.providers` | 6 | IMPLEMENTED | observation → decision | fixture | test_contracts | afdf130 | prepared only |
| `Prepared.inspect_page` | `pipeline.providers` | 5 | IMPLEMENTED | bytes, page → blocks | fixture, sample PDF | test_unknown_sources | afdf130 | prepared only |
| `Prepared.tutor` | `pipeline.providers` | 3 | IMPLEMENTED | lesson, item, question → str or None | fixed templates | test_video | afdf130 | prepared only |
| `Prepared.practice` | `pipeline.providers` | 7 | IMPLEMENTED | lesson, item → pair or None | fixed template | test_pdf | afdf130 | prepared only |
| `get_provider` | `pipeline.providers` | 1 | IMPLEMENTED | none → Prepared | Prepared | test_contracts | afdf130 | prepared only |
| `attach` | `pipeline.worker` | 1/2 | IMPLEMENTED | record/map/location → modified record/map | provider | test_attach, test_contracts | 2a2f0ac | deterministic |
| `timeline` | `pipeline.worker` | 6 | IMPLEMENTED | ID/provider/stage → payload | observe, describe, attach | test_timeline, test_swap, test_contracts | 150ffb9 | prepared only |
| `document` | `pipeline.worker` | 5 | IMPLEMENTED | bytes/provider/stage → payload | extract_pdf, attach | test_document, test_pdf_input, test_contracts | 9295a81 | native text only |
| `items` | `pipeline.worker` | 1 | IMPLEMENTED | lesson → records | source_type | test_contracts | afdf130 | deterministic |
| `run` | `pipeline.worker` | 1/2 | IMPLEMENTED | ID/source/provider/stage → lesson | document, timeline, items | test_output_validation, test_contracts | ec53612 | prepared only |
| `main` | `pipeline.__main__` | 9 | IMPLEMENTED | CLI args → JSON/exit | argparse, Pipeline | manual smoke; CLI tests needed | afdf130 | prepared only |
| `Pipeline.live` | `pipeline` | 1 | MOCK_TESTED | config/context/ports → Pipeline | typed records and ports | test_pipeline_live, test_ports | a159a86 | mock live; real pending |
| `Pipeline.get_evidence` | `pipeline` | 2 | MOCK_TESTED | lesson/revision/evidence IDs → ordered Evidence tuple | EvidenceAccessPort, RequestContext | test_graph_access | 3a60f63 | local synthetic graph; live provider pending |
| `SQLiteGraphStore.begin_revision` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, lesson ID, RevisionSpec → BuildHandle | SQLite, version fingerprint | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `mint_node` | `pipeline.graph.build` | 2 | IMPLEMENTED | scope, kind, anchor, attrs → Node | schema.stable_id | test_graph_build, test_graph_nodes | 3a1021e | deterministic |
| `SQLiteGraphStore.add_claim` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, proposed Edge → Edge | typed rules, scoped evidence | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore.validate_graph` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build → ValidationReport | integrity.validate_graph | test_graph_integrity, test_graph_publication | 72cc376 | deterministic/local SQLite |
| `SQLiteGraphStore.index_chunks` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, grouped chunks → None | manifest and scoped refs | test_graph_index | 0f5b17f | local SQLite |
| `SQLiteGraphStore.publish_revision` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, report → GraphRef | graph validation, SQLite transaction | test_graph_publication | 4cefa79 | local SQLite |
| `anchor_candidates` | `pipeline.graph.search` | 2 | IMPLEMENTED | snapshot, focus, mention → AnchorResult | scope, aliases, selected item | test_graph_search | 2017cda | prepared and synthetic |
| `traverse` | `pipeline.graph.search` | 2 | IMPLEMENTED | snapshot, seeds, constraints/direction → TraversalResult | accepted edges and evidence | test_graph_search | 2017cda | prepared and synthetic |
| `retrieve` | `pipeline.graph.search` | 2 | IMPLEMENTED | snapshot, query, focus, limits → EvidenceBundle | lexical scoring and traversal | test_graph_search | 2017cda | prepared and synthetic |
| `SQLiteGraphStore.delete_revision` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, ref → DeletionReceipt | scoped SQLite cascades | test_graph_reads | b7b6ed2 | local SQLite |
| `Pipeline.ask_detailed` | `pipeline` | 3 | MOCK_TESTED | focus/text/session/turn → Answer | ReasoningPort, EvidenceAccessPort | test_reasoning_pipeline | 97846b8 | local synthetic graph; real model pending |
| `parse_intent` | `pipeline.reasoning.intent` | 3 | MOCK_TESTED | text/glossary/memory/context/config/port → typed candidates | IntentPort, candidate validation | test_reasoning_intent | 5a09c4e | local and mock |
| `resolve_entities` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | intent/focus/graph → BoundIntent | scoped anchors and validated style claims | test_reasoning_resolution | ba56e44 | deterministic |
| `resolve_followup` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | candidate/focus/graph/prior meaning → BoundIntent | topic and exact slot binding | test_reasoning_resolution, test_reasoning_engine | f1481e2 | deterministic |
| `fetch_support` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bound intent/snapshot → EvidenceBundle | bounded graph traversal and review | test_reasoning_grounding | 8feac4a | deterministic |
| `compile_plan` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | bound intent/support → Plan | allowlisted steps | test_reasoning_plans | 910755f | deterministic |
| `validate_plan` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | plan/support/budget → CheckedPlan | formula, units, domain and references | test_reasoning_plans | 910755f | deterministic |
| `evaluate_quadratic` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | Quadratic/exact x → Quantity | checked Decimal arithmetic | test_reasoning_rules | 5d506c8 | deterministic |
| `compare_values` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | lhs/rhs/unit → Comparison | typed quantities | test_reasoning_rules | 5d506c8 | deterministic |
| `follow_relation` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle/node/predicate/direction → Statement | validated graph relations | test_reasoning_grounding | 74ca995 | deterministic |
| `explain_claims` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle/bound → Statement | validated source facts and qualifications | test_reasoning_grounding | 74ca995 | deterministic |
| `verify_answer` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | checked plan/draft/support/turn → Answer | independent recomputation and accepted citations | test_reasoning_plans | 910755f | deterministic |
| `choose_clarification` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | unresolved slots → one question | candidate binding issues | test_reasoning_resolution | f1481e2 | deterministic |
| `TurnStateStore.commit_turn` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | lease/answer/bound → terminal Answer | TTL, successful semantics | test_reasoning_memory, test_reasoning_engine | 9667262 | deterministic |

Additional Phase 1 functions are catalogued below. Phase 8 evaluation tooling will receive concrete names during implementation. No application-level browser functions are included in the AI engineering registry.

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `PipelineConfig.__post_init__` | config | 1 | IMPLEMENTED | configuration fields → valid config | stdlib/errors | test_config | 49e9706 | deterministic |
| `PipelineConfig.from_env` | config | 1 | IMPLEMENTED | environment mapping → config | os | test_config | 49e9706 | deterministic |
| `require_text` | contracts | 1 | IMPLEMENTED | value/name → validation | errors | test_contracts | a1856de | deterministic |
| `require_integer` | contracts | 1 | IMPLEMENTED | value/name/minimum → validation | errors | test_contracts | a1856de | deterministic |
| `require_number` | contracts | 1 | IMPLEMENTED | numeric value/name → validation | math | test_contracts | a1856de | deterministic |
| `require_text_tuple` | contracts | 1 | IMPLEMENTED | tuple/name/uniqueness → validation | require_text | test_contracts | a1856de | deterministic |
| `record_dict` | contracts | 1 | IMPLEMENTED | typed instance → JSON-ready dict | dataclasses/json | test_contracts | a1856de | deterministic |
| `PdfLocation.__post_init__` | contracts | 1 | IMPLEMENTED | page/block/bbox → validated location | numeric validation | test_contracts | a1856de | deterministic |
| `VideoLocation.__post_init__` | contracts | 1 | IMPLEMENTED | time/end → validated location | numeric validation | test_contracts | a1856de | deterministic |
| `RequestContext.__post_init__` | contracts | 1 | IMPLEMENTED | owner/session/allowed IDs/language/request → context | text validation | test_contracts | a1856de | deterministic |
| `RequestContext.require_lesson` | contracts | 1 | IMPLEMENTED | lesson ID/owner → access check | context allowlist | test_contracts | a1856de | deterministic |
| `Focus.__post_init__` | contracts | 1 | IMPLEMENTED | lesson/revision/item/location/epoch/x → focus | Location | test_contracts | a1856de | deterministic |
| `Evidence.__post_init__` | contracts | 1 | IMPLEMENTED | source region/method/version/state/content → evidence | Location | test_contracts | a1856de | shape tested |
| `Claim.__post_init__` | contracts | 1 | IMPLEMENTED | typed relation/evidence/state → claim | primitive validators | test_contracts | a1856de | shape tested |
| `EvidenceLink.__post_init__` | contracts | 1 | IMPLEMENTED | evidence ID/location/revision → link | Location | test_contracts | a1856de | shape tested |
| `Answer.__post_init__` | contracts | 1 | IMPLEMENTED | status/text/citations/trace → answer shape | EvidenceLink | test_contracts | a1856de | shape tested |
| `AudioSpec.__post_init__` | contracts | 1 | IMPLEMENTED | encoding/rate/channels/frame → spec | integer validation | test_contracts | a1856de | deterministic |
| `AudioSpec.frame_bytes` | contracts | 1 | IMPLEMENTED | valid spec → byte count | PCM config | test_contracts | a1856de | deterministic |
| `TurnMemory.__post_init__` | contracts | 1 | IMPLEMENTED | scoped semantics/expiry → memory shape | primitive validators | test_contracts | a1856de | shape tested |
| `QuadraticCoefficients.__post_init__` | contracts | 1 | IMPLEMENTED | a,h,k → valid parameters | require_number | test_lesson_contracts | 5e5828a | deterministic |
| `Visual.__post_init__` | contracts | 1 | IMPLEMENTED | ID/kind/state/evidence/curve params → visual | validators, coefficients | test_lesson_contracts | 5e5828a | shape tested |
| `PdfBlock.__post_init__` | contracts | 1 | IMPLEMENTED | text/description/ID/links → block | validators | test_lesson_contracts | 5e5828a | shape tested |
| `PdfPage.__post_init__` | contracts | 1 | IMPLEMENTED | physical page and blocks → page | PdfBlock | test_lesson_contracts | 5e5828a | shape tested |
| `VideoMoment.__post_init__` | contracts | 1 | IMPLEMENTED | observation time/description/evidence → moment | VideoLocation | test_lesson_contracts | 5e5828a | shape tested |
| `SkippedObservation.__post_init__` | contracts | 1 | IMPLEMENTED | ID and reason → skipped item | require_text | test_lesson_contracts | 5e5828a | shape tested |
| `Lesson.__post_init__` | contracts | 1 | IMPLEMENTED | scoped metadata and pages/timeline → validated manifest | source records | test_lesson_contracts | c830d1e | shape tested |
| `Lesson.to_dict` | contracts | 1 | IMPLEMENTED | manifest → schema 2.1 dictionary | record_dict | test_lesson_contracts | c830d1e | deterministic |
| `SourceRequest.__post_init__` | ports | 1 | IMPLEMENTED | ID/context/config → checked request | RequestContext/Config | test_ports | c70a5bf | deterministic |
| `LivePorts.__post_init__` | `pipeline.ports` | 1/3 | MOCK_TESTED | required/optional adapters → registry | callable interfaces | test_ports, test_reasoning_pipeline | 82332ea | real pending |
| `PdfAnalysisPort.analyze_pdf` | ports | 5 | MOCK_TESTED | bounded PDF bytes/request/progress → Lesson | injected adapter | test_live_worker, test_pipeline_live | c70a5bf | concrete pending |
| `VideoAnalysisPort.analyze_video` | ports | 6 | MOCK_TESTED | canonical ID/request/progress → Lesson | injected adapter | test_live_worker, test_pipeline_live | c70a5bf | concrete pending |
| `VisualAnalysisPort.inspect_visual` | ports | 5 | NOT_STARTED | crop/context/config → evidence | injected vision port | interface declared, actual provider pending | c70a5bf | pending |
| `RetrievalPort.retrieve` | `pipeline.ports` | 2 | MOCK_TESTED | focus, query, context → accepted Evidence tuple | LiveGraphAccess | test_graph_access, test_ports | 3a60f63 | local synthetic graph; real provider pending |
| `IntentPort.parse_intent` | `pipeline.ports` | 3 | MOCK_TESTED | text/glossary/memory/context/config → candidate dictionaries | injected intent port | test_reasoning_intent, test_reasoning_engine | 5a09c4e | mock neural candidates; real provider pending |
| `StageReporter.__init__` | progress | 1 | IMPLEMENTED | callback → reporter | callable validation | test_progress | b4b2e17 | deterministic |
| `StageReporter.__call__` | progress | 1 | IMPLEMENTED | stage → callback and structured log | logging/re | test_progress | b4b2e17 | deterministic |
| `read_pdf_source` | sources | 1 | IMPLEMENTED | path/bytes/limit → bounded PDF bytes | Path/config | test_pdf_input | d3f9de4 | local input |
| `validate_prepared_lesson` | validation | 1 | IMPLEMENTED | schema 2.0 dictionary → structure validation | JSON and primitive validators | test_output_validation | 130ab4c | deterministic |
| `validate_live_lesson` | validation | 1 | MOCK_TESTED | manifest/request/source → scope/limit validation | Lesson/SourceRequest | test_live_validation | cd27c88 | real pending |
| `run_live` | worker | 1 | MOCK_TESTED | canonical source/request/ports/stage → 2.1 lesson dict | live adapters and validation | test_live_worker | e3721c0 | real pending |

See [Phase 1 function catalogue](implementation/phase_01_core_architecture.md#d-function-implementation-catalogue) for individual processing algorithms, examples, error conditions and performance considerations.

## Additional Phase 2 concrete functions

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `LiveGraphAccess.__init__` | `pipeline.graph.access` | 2 | MOCK_TESTED | store → None | GraphStore, RequestContext | test_graph_access | 3a60f63 | local synthetic graph; real pending |
| `LiveGraphAccess._live_snapshot` | `pipeline.graph.access` | 2 | MOCK_TESTED | context, lesson_id, revision → GraphSnapshot | GraphStore, RequestContext | test_graph_access | 3a60f63 | local synthetic graph; real pending |
| `LiveGraphAccess.get_evidence` | `pipeline.graph.access` | 2 | MOCK_TESTED | lesson_id, revision, evidence_ids, context → tuple[Evidence, ...] | GraphStore, RequestContext | test_graph_access | 3a60f63 | local synthetic graph; real pending |
| `LiveGraphAccess.retrieve` | `pipeline.graph.access` | 2 | MOCK_TESTED | focus, query, context → tuple[Evidence, ...] | GraphStore, RequestContext | test_graph_access | 3a60f63 | local synthetic graph; real pending |
| `relation_rule` | `pipeline.graph.build` | 2/3 | IMPLEMENTED | predicate → RelationRule | typed relation allowlist | test_graph_build | d919941 | deterministic |
| `validate_relation` | `pipeline.graph.build` | 2 | IMPLEMENTED | subject_kind, predicate, object_kind, literal → None | scoped graph records | test_graph_build | 3a1021e | deterministic |
| `make_edge` | `pipeline.graph.build` | 2 | IMPLEMENTED | scope, subject, predicate, object_node, literal, polarity, qualifiers, condition_ids, evidence, extraction_version → Edge | scoped graph records | test_graph_build | 3a1021e | deterministic |
| `claims_conflict` | `pipeline.graph.build` | 2 | IMPLEMENTED | left, right → bool | scoped graph records | test_graph_claims | 566f81c | deterministic |
| `manifest_from_lesson` | `pipeline.graph.build` | 2 | IMPLEMENTED | lesson, coverage, warnings → GraphManifest | scoped graph records | test_graph_index | 0f5b17f | deterministic |
| `build_prepared_worksheet` | `pipeline.graph.fixtures` | 2/3 | IMPLEMENTED | store/context/lesson ID → prepared GraphRef | versioned fixture, graph store | test_graph_fixture, test_reasoning_engine | d919941 | prepared fixture |
| `has_cycle` | `pipeline.graph.integrity` | 2 | IMPLEMENTED | arcs → bool | GraphSnapshot, predicate rules | test_graph_integrity, test_graph_publication | 684395b | deterministic |
| `_applies_to` | `pipeline.graph.integrity` | 2 | IMPLEMENTED | relation, fact → bool | GraphSnapshot, predicate rules | test_graph_integrity, test_graph_publication | 30860b1 | deterministic |
| `validate_graph` | `pipeline.graph.integrity` | 2 | IMPLEMENTED | snapshot → ValidationReport | GraphSnapshot, predicate rules | test_graph_integrity, test_graph_publication | 30860b1 | deterministic |
| `canonical_json` | `pipeline.graph.schema` | 2 | IMPLEMENTED | value → str | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `stable_id` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → str | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `normalize_label` | `pipeline.graph.schema` | 2 | IMPLEMENTED | value → str | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `location_from_dict` | `pipeline.graph.schema` | 2 | IMPLEMENTED | value → Location | stdlib, typed core records | test_graph_evidence | 78324af | deterministic |
| `RevisionScope.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `RevisionScope.key` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → tuple[str, str, str] | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `RevisionSpec.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `RevisionSpec.fingerprint` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → str | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `validate_location` | `pipeline.graph.schema` | 2 | IMPLEMENTED | spec, location → None | stdlib, typed core records | test_graph_evidence | 78324af | deterministic |
| `GraphRef.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `BuildHandle.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `Node.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | 3a1021e | deterministic |
| `Node.attributes` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → dict | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `Alias.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `ClaimEvidence.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `Edge.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `ManifestItem.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `GraphManifest.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `SearchChunk.__post_init__` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → None | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `ValidationReport.valid` | `pipeline.graph.schema` | 2 | IMPLEMENTED | record state → bool | stdlib, typed core records | test_graph_schema | a3b4a38 | deterministic |
| `RetrievalConstraints.__post_init__` | `pipeline.graph.search` | 2 | IMPLEMENTED | record state → None | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `validate_focus` | `pipeline.graph.search` | 2 | IMPLEMENTED | snapshot, focus → None | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `evidence_available` | `pipeline.graph.search` | 2 | IMPLEMENTED | evidence, max_time_ms → bool | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `visible_node_ids` | `pipeline.graph.search` | 2 | IMPLEMENTED | snapshot, max_time_ms → set[str] | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `_tokens` | `pipeline.graph.search` | 2 | IMPLEMENTED | text → set[str] | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `GraphRetriever.__init__` | `pipeline.graph.search` | 2 | IMPLEMENTED | store → None | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `GraphRetriever.anchor_candidates` | `pipeline.graph.search` | 2 | IMPLEMENTED | context, ref, focus, mention → AnchorResult | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `GraphRetriever.traverse` | `pipeline.graph.search` | 2 | IMPLEMENTED | context, ref, seeds, constraints, direction → TraversalResult | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `GraphRetriever.retrieve` | `pipeline.graph.search` | 2 | IMPLEMENTED | context, ref, query, focus, constraints → EvidenceBundle | scoped snapshot, aliases, evidence | test_graph_search | 2017cda | prepared and synthetic |
| `SQLiteGraphStore.__init__` | `pipeline.graph.store` | 2 | IMPLEMENTED | database → None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore.close` | `pipeline.graph.store` | 2 | IMPLEMENTED | record state → None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._transaction` | `pipeline.graph.store` | 2 | IMPLEMENTED | write → Iterator[sqlite3.Connection] | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._authorize` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, scope → None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._revision_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope → sqlite3.Row | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._require_build` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, context, build → sqlite3.Row | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._touch` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope → None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore.active_ref` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, lesson_id → GraphRef or None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore.fail_revision` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build → None | SQLite, scoped graph records | test_graph_store, test_graph_publication | e3e40c2 | local SQLite |
| `SQLiteGraphStore._node_from_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | scope, row → Node | SQLite, scoped graph records | test_graph_nodes | acf4156 | local SQLite |
| `SQLiteGraphStore._node` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, node_id → Node | SQLite, scoped graph records | test_graph_nodes | acf4156 | local SQLite |
| `SQLiteGraphStore.add_node` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, node → Node | SQLite, scoped graph records | test_graph_nodes | acf4156 | local SQLite |
| `SQLiteGraphStore.add_alias` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, alias → Alias | SQLite, scoped graph records | test_graph_nodes | acf4156 | local SQLite |
| `SQLiteGraphStore._evidence_from_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | row → Evidence | SQLite, scoped graph records | test_graph_evidence, test_graph_claims | 78324af | local SQLite |
| `SQLiteGraphStore._evidence` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, evidence_id → Evidence | SQLite, scoped graph records | test_graph_evidence, test_graph_claims | 78324af | local SQLite |
| `SQLiteGraphStore.add_evidence` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, evidence → Evidence | SQLite, scoped graph records | test_graph_evidence, test_graph_claims | 78324af | local SQLite |
| `SQLiteGraphStore.set_evidence_state` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, evidence_id, state, validator → Evidence | SQLite, scoped graph records | test_graph_evidence, test_graph_claims | 78324af | local SQLite |
| `SQLiteGraphStore._edge_from_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, row → Edge | SQLite, scoped graph records | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore._edge` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, edge_id → Edge | SQLite, scoped graph records | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore._merge_claim_evidence` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, edge, links → bool | SQLite, scoped graph records | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore.attach_evidence` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, edge_id, links → Edge | SQLite, scoped graph records | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore.set_claim_state` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, edge_id, state, validator → Edge | SQLite, scoped graph records | test_graph_claims | 566f81c | local SQLite |
| `SQLiteGraphStore._manifest_from_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | row → GraphManifest or None | SQLite, scoped graph records | test_graph_index | 0f5b17f | local SQLite |
| `SQLiteGraphStore.set_manifest` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build, manifest → None | SQLite, scoped graph records | test_graph_index, test_graph_publication | 4cefa79 | local SQLite |
| `SQLiteGraphStore._chunk_from_row` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, row → SearchChunk | SQLite, scoped graph records | test_graph_index | 0f5b17f | local SQLite |
| `SQLiteGraphStore._snapshot` | `pipeline.graph.store` | 2 | IMPLEMENTED | db, scope, row → GraphSnapshot | SQLite, scoped graph records | test_graph_integrity, test_graph_fixture | 684395b | local SQLite |
| `SQLiteGraphStore.inspect_build` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, build → GraphSnapshot | SQLite, scoped graph records | test_graph_integrity, test_graph_fixture | 684395b | local SQLite |
| `SQLiteGraphStore.snapshot` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, ref → GraphSnapshot | SQLite, scoped graph records | test_graph_integrity, test_graph_fixture | 684395b | local SQLite |
| `SQLiteGraphStore.get_evidence` | `pipeline.graph.store` | 2 | IMPLEMENTED | context, ref, evidence_ids → tuple[Evidence, ...] | SQLite, scoped graph records | test_graph_reads | b7b6ed2 | local SQLite |
| `EvidenceAccessPort.get_evidence` | `pipeline.ports` | 2 | MOCK_TESTED | lesson/revision/IDs/context → Evidence tuple | LiveGraphAccess | test_graph_access | 3a60f63 | local synthetic graph |

The detailed [Phase 2 function catalogue](implementation/phase_02_knowledge_graph.md#d-function-implementation-catalogue) contains processing, example, failure and performance details for every graph function, including private storage helpers and local fixture helpers. GraphStore abstract method signatures correspond to the tested concrete SQLite methods.

## Additional Phase 3 concrete functions

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `ReasoningEngine.__init__` | `pipeline.reasoning.engine` | 3 | MOCK_TESTED | store, intent, config, state → None | GraphStore, intent, plan and memory | test_reasoning_engine | f70578d | prepared and synthetic mock |
| `ReasoningEngine.ask_detailed` | `pipeline.reasoning.engine` | 3 | MOCK_TESTED | focus, text, session_id, turn_id, context → Answer | GraphStore, intent, plan and memory | test_reasoning_engine | f70578d | prepared and synthetic mock |
| `ReasoningEngine.cancel_turn` | `pipeline.reasoning.engine` | 3 | MOCK_TESTED | context, session_id, turn_id → bool | GraphStore, intent, plan and memory | test_reasoning_engine | f70578d | prepared and synthetic mock |
| `support_ids` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, claims → tuple[str, ...] | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `_claims` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, subject, predicate → tuple[Edge, ...] | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `_single` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, subject, predicate, optional → Edge or None | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `_unconditional` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | claim → None | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `quadratic_operand` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, entity_id → QuadraticOperand | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `_qualifications` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, claim → str | accepted graph support | test_reasoning_grounding | 74ca995 | deterministic |
| `read_source` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, bound → Statement | accepted graph support | test_reasoning_grounding | 8feac4a | deterministic |
| `table_lookup` | `pipeline.reasoning.grounding` | 3 | IMPLEMENTED | bundle, entities, requested_unit → Statement | accepted graph support | test_reasoning_grounding | 74ca995 | deterministic |
| `_whole_number` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | words → int | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `normalize_math_number` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | text → Decimal | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `extract_x` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | text → MathParameter | IntentPort, number checks | test_reasoning_intent | ba56e44 | deterministic |
| `IntentCandidate.__post_init__` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | record state → None | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `_occurs` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | text, phrase → bool | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `decode_candidate` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | raw, text, parameter → IntentCandidate | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `_find_mentions` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | text, glossary → tuple[str, ...] | IntentPort, number checks | test_reasoning_intent | 5a09c4e | deterministic |
| `RuleIntentProvider.parse_intent` | `pipeline.reasoning.intent` | 3 | IMPLEMENTED | text, glossary, memory, context, config → tuple[dict, ...] | IntentPort, number checks | test_reasoning_intent | ba56e44 | deterministic |
| `cancelled_answer` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | turn_id, revision → Answer | bounded turn state and lock | test_reasoning_memory | 9667262 | deterministic |
| `TurnStateStore.__init__` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | ttl_seconds, max_turns, clock → None | bounded turn state and lock | test_reasoning_memory | 9667262 | deterministic |
| `TurnStateStore._prune` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | now → None | bounded turn state and lock | test_reasoning_memory | 9667262 | deterministic |
| `TurnStateStore.begin_turn` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | context, focus, turn_id, text → TurnLease | bounded turn state and lock | test_reasoning_memory | 9667262 | deterministic |
| `TurnStateStore.cancel_turn` | `pipeline.reasoning.memory` | 3 | IMPLEMENTED | context, turn_id → bool | bounded turn state and lock | test_reasoning_memory | 9667262 | deterministic |
| `PlanStep.__post_init__` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | record state → None | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_requested_unit` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | unit, actual → str or None | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `spoken_number` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | value → str | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_text_unit` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | unit, magnitude → str | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_spoken_source` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | text → str | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_value_answer` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | operand, quantity, x → tuple[str, str] | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_comparison_answer` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | lhs, rhs, first, second, result, x → tuple[str, str] | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `_extremum_answer` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | operand, result → tuple[str, str] | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `execute_plan` | `pipeline.reasoning.plans` | 3 | IMPLEMENTED | checked → AnswerDraft | checked plan and exact symbolic operations | test_reasoning_plans | 910755f | deterministic |
| `BoundIntent.ready` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | record state → bool | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `build_glossary` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, focus → tuple[str, ...] | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `supported_relation` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, edge, focus → bool | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `_display_choices` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, ids → tuple[str, ...] | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `_rank_style` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, focus, mention → tuple[tuple[str, ...], tuple[str, ...]] or None | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `_other_curve` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, focus, relative_to → tuple[tuple[str, ...], tuple[str, ...]] | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `resolve_mention` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, focus, mention, kinds, relative_to → tuple[tuple[str, ...], tuple[str, ...]] | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `_table_parent` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | snapshot, node_id → str or None | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `same_topic` | `pipeline.reasoning.resolution` | 3 | IMPLEMENTED | previous, current → bool | scoped graph and anchors | test_reasoning_resolution | f1481e2 | deterministic |
| `parse_decimal` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | value → Decimal | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `decimal_text` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | value → str | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `parse_vertex_expression` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | expression → tuple[Decimal, Decimal, Decimal] | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `Quadratic.__post_init__` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | record state → None | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `Quantity.__post_init__` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | record state → None | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `evaluate_extremum` | `pipeline.reasoning.rules` | 3 | IMPLEMENTED | coefficients, kind → Extremum | Decimal and restricted grammar | test_reasoning_rules | 5d506c8 | deterministic |
| `Pipeline._live_focus` | `pipeline` | 3 | IMPLEMENTED | lesson/item ID → Focus | typed source location | test_reasoning_pipeline | 82332ea | deterministic |
| `ReasoningPort.ask_detailed` | `pipeline.ports` | 3 | MOCK_TESTED | focus/text/session/turn/context → Answer | injected ReasoningEngine | test_reasoning_pipeline | 82332ea | synthetic live graph; real provider pending |

See the [Phase 3 function catalogue](implementation/phase_03_neurosymbolic_reasoning.md#d-function-implementation-catalogue) for detailed examples, algorithm, error, performance and test coverage. Local nested binding, bound extraction and table parent checks are described there. Phase 4 voice functions and their tested lifecycle are listed below.

## Phase 4 voice functions

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `FrameState.__post_init__` | `pipeline.voice.audio` | 4 | IMPLEMENTED | sequence/bytes/short flag → validated cursor | typed records / PCM | test_voice_audio | e10ad6d | local deterministic |
| `validate_frame` | `pipeline.voice.audio` | 4 | IMPLEMENTED | spec/sequence/PCM/state/policy → FrameDecision | typed records / PCM | test_voice_audio | e10ad6d | local deterministic |
| `SpeechState.__post_init__` | `pipeline.voice.audio` | 4 | IMPLEMENTED | sample counters → validated detector state | typed records / PCM | test_voice_audio | e10ad6d | local deterministic |
| `detect_speech` | `pipeline.voice.audio` | 4 | IMPLEMENTED | PCM/spec/state/policy → SpeechDetection | typed records / PCM | test_voice_audio | e10ad6d | local deterministic |
| `VoicePolicy.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | capture/endpoint limits → validated policy | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `TurnHandle.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | session/turn/epoch/deadline/spec → validated handle | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `VoiceSession.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | handle/context/focus/policy → validated scoped session | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `TranscriptAlternative.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | text/confidence → validated alternative | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `UncertainSpan.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | offsets/choices → validated span | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `TranscriptSegment.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | ID/times/text/final/alternatives → validated segment | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `Transcript.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | final segments/text/spans → validated transcript | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `MathSpeechResult.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | text/clarification → validated normalization | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `VoiceEvent.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | identity/sequence/payload → validated event | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `SpeechOutput.__post_init__` | `pipeline.voice.contracts` | 4 | IMPLEMENTED | text/audio/fallback → validated output | typed records / PCM | test_voice_audio, test_voice_asr, test_voice_session, test_voice_speech | e10ad6d | local deterministic |
| `decode_segment` | `pipeline.voice.asr` | 4 | IMPLEMENTED | provider dict/time budget → validated segment | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `TranscriptAssembler.__init__` | `pipeline.voice.asr` | 4 | IMPLEMENTED | event/segment/character limits → assembler | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `TranscriptAssembler._size` | `pipeline.voice.asr` | 4 | IMPLEMENTED | segment → retained character count | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `TranscriptAssembler.add` | `pipeline.voice.asr` | 4 | IMPLEMENTED | segment → accepted flag; deduplicate result ID | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `TranscriptAssembler.final` | `pipeline.voice.asr` | 4 | IMPLEMENTED | buffer → ordered final transcript | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `TranscriptAssembler.clear` | `pipeline.voice.asr` | 4 | IMPLEMENTED | buffer → released intermediate state | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `assemble_final` | `pipeline.voice.asr` | 4 | IMPLEMENTED | segments → final transcript | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `_math_signature` | `pipeline.voice.asr` | 4 | IMPLEMENTED | text/glossary → numeric, operator and alias signature | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `normalise_math_speech` | `pipeline.voice.asr` | 4 | IMPLEMENTED | transcript/glossary → MathSpeechResult with clarification | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local deterministic |
| `transcribe_stream` | `pipeline.voice.asr` | 4 | MOCK_TESTED | async PCM/spec/glossary/context/config/port → typed segments | ASR contracts and math parsing | test_voice_asr, test_voice_session | 56af3b0 | local controlled adapters; real provider pending |
| `SpeechPreferences.__post_init__` | `pipeline.voice.speech` | 4 | IMPLEMENTED | derivation flag → validated preferences | grounded Answer / synthesis port | test_voice_speech | 4336875 | local deterministic |
| `render_spoken` | `pipeline.voice.speech` | 4 | IMPLEMENTED | Answer/preferences → optional speech-ready text | grounded Answer / synthesis port | test_voice_speech | 4336875 | local deterministic |
| `synthesise` | `pipeline.voice.speech` | 4 | MOCK_TESTED | text/voice/context/config/port → SpeechOutput | grounded Answer / synthesis port | test_voice_speech, test_voice_session | 4336875 | local controlled adapters; real provider pending |
| `create_session` | `pipeline.voice.session` | 4 | MOCK_TESTED | context/focus/spec/policy → VoiceSession | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.__init__` | `pipeline.voice.session` | 4 | MOCK_TESTED | context/config/speech/reasoner/ask → bounded manager | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._prune` | `pipeline.voice.session` | 4 | MOCK_TESTED | completed turns → bounded replay cache | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._runtime` | `pipeline.voice.session` | 4 | MOCK_TESTED | turn ID → owned runtime | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._emit` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime/kind/payload → numbered event | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._drain` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime → pending events | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.open_turn` | `pipeline.voice.session` | 4 | MOCK_TESTED | focus/spec/session/policy → TurnHandle | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._frames` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime queue → PCM async iterator | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._consume` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime → validated partial/final assembly | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._deadline` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime → cancellation at wall deadline | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._start_finish` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime → closed input and finalization task | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.push_audio` | `pipeline.voice.session` | 4 | MOCK_TESTED | turn/sequence/PCM → ready events | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.poll_events` | `pipeline.voice.session` | 4 | MOCK_TESTED | turn ID → pending events | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.finish_turn` | `pipeline.voice.session` | 4 | MOCK_TESTED | turn ID → terminal batch | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._terminal` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime/status/payload → one terminal batch | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._ask_final` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime/final text → checked Answer | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager._finalise` | `pipeline.voice.session` | 4 | MOCK_TESTED | runtime → transcript and terminal event | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.cancel_turn` | `pipeline.voice.session` | 4 | MOCK_TESTED | turn ID/reason → terminal event | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceSessionManager.aclose` | `pipeline.voice.session` | 4 | MOCK_TESTED | manager → cancelled, cleared session | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline._voice_manager` | `pipeline` | 4 | MOCK_TESTED | live dependencies → session manager | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.open_turn` | `pipeline` | 4 | MOCK_TESTED | focus/spec/session/policy → handle | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.push_audio` | `pipeline` | 4 | MOCK_TESTED | turn/seq/PCM → ready events | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.poll_turn_events` | `pipeline` | 4 | MOCK_TESTED | turn ID → pending events | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.finish_turn` | `pipeline` | 4 | MOCK_TESTED | turn ID → immutable terminal batch | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.cancel_turn` | `pipeline` | 4 | MOCK_TESTED | turn/reason → terminal event | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.close_voice` | `pipeline` | 4 | MOCK_TESTED | session manager → released resources | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `Pipeline.synthesise_answer` | `pipeline` | 4 | MOCK_TESTED | Answer/voice/preferences → optional SpeechOutput | voice lifecycle, checked reasoning | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `ReasoningEngine._snapshot_for_focus` | `pipeline.reasoning.engine` | 4 | IMPLEMENTED | focus/context → authorised graph snapshot | scoped graph and turn state | test_reasoning_engine, test_voice_session | 91e4945 | local deterministic |
| `ReasoningEngine.prepare_focus` | `pipeline.reasoning.engine` | 4 | IMPLEMENTED | focus/context → bounded glossary | scoped graph and turn state | test_reasoning_engine, test_voice_session | 91e4945 | local deterministic |
| `ReasoningEngine.cancel_turn` | `pipeline.reasoning.engine` | 4 | IMPLEMENTED | context/session/turn/optional focus → cancellation flag | scoped graph and turn state | test_reasoning_engine, test_voice_session | 91e4945 | local deterministic |
| `TurnStateStore._reserve_turn_capacity` | `pipeline.reasoning.memory` | 4 | IMPLEMENTED | turn cache → space for new entry | scoped graph and turn state | test_reasoning_memory, test_voice_session | 91e4945 | local deterministic |
| `TurnStateStore.begin_turn` | `pipeline.reasoning.memory` | 4 | IMPLEMENTED | ctx/focus/turn/text → lease or cached terminal | scoped graph and turn state | test_reasoning_memory, test_voice_session | 91e4945 | local deterministic |
| `TurnStateStore.commit_turn` | `pipeline.reasoning.memory` | 4 | IMPLEMENTED | lease/answer/bound → committed Answer | scoped graph and turn state | test_reasoning_memory, test_voice_session | 91e4945 | local deterministic |
| `TurnStateStore.cancel_turn` | `pipeline.reasoning.memory` | 4 | IMPLEMENTED | context/turn/optional focus → cancel or restore prior state | scoped graph and turn state | test_reasoning_memory, test_voice_session | 91e4945 | local deterministic |
| `VoiceReasoningPort.prepare_focus` | `pipeline.ports` | 4 | MOCK_TESTED | focus/context → ASR glossary | typed records / PCM | test_voice_session | cd06f6d | local controlled adapters; real provider pending |
| `VoiceReasoningPort.cancel_turn` | `pipeline.ports` | 4 | MOCK_TESTED | context/session/turn/focus → bool | typed records / PCM | test_voice_session | cd06f6d | local controlled adapters; real provider pending |

## Phases 5 and 6 source functions

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `_box` | `pipeline.live.pdf` | 5 | IMPLEMENTED | normalized rectangle → validated coordinate tuple | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_union` | `pipeline.live.pdf` | 5 | IMPLEMENTED | measured rectangles → union | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_area` | `pipeline.live.pdf` | 5 | IMPLEMENTED | rectangle → area | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_overlap` | `pipeline.live.pdf` | 5 | IMPLEMENTED | rectangles → intersection area | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_near` | `pipeline.live.pdf` | 5 | IMPLEMENTED | boxes and gap → geometric proximity | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_vector_regions` | `pipeline.live.pdf` | 5 | IMPLEMENTED | vector extents → bounded figure/table regions | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `Span.__post_init__` | `pipeline.live.pdf` | 5 | IMPLEMENTED | text, geometry, provenance and confidence → validated span | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `Region.__post_init__` | `pipeline.live.pdf` | 5 | IMPLEMENTED | kind, box and spans → validated region | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `CropRef.to_page_box` | `pipeline.live.pdf` | 5 | IMPLEMENTED | crop coordinates → normalized physical page rectangle | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `read_pdf` | `pipeline.live.pdf` | 5 | IMPLEMENTED | source and config → validated bytes, SHA-256 and page count | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_upright` | `pipeline.live.pdf` | 5 | IMPLEMENTED | native PDF extent/rotation/box → upright normalized geometry | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `inspect_page` | `pipeline.live.pdf` | 5 | IMPLEMENTED | document and one-based page → native counts, dimensions, rotation, object bounds | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `extract_spans` | `pipeline.live.pdf` | 5 | IMPLEMENTED | document and page metadata → original glyph/spans and offsets | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `render_region` | `pipeline.live.pdf` | 5 | IMPLEMENTED | document/page/box/scale → bounded RGB crop | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `detect_regions` | `pipeline.live.pdf` | 5 | IMPLEMENTED | native/OCR spans and objects → conservative page regions | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `route_ocr` | `pipeline.live.pdf` | 5 | IMPLEMENTED | region and spans → native, mixed or OCR | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `merge_spans` | `pipeline.live.pdf` | 5 | IMPLEMENTED | native/OCR spans → deduplicated text with conflicts | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `order_blocks` | `pipeline.live.pdf` | 5 | IMPLEMENTED | measured regions → deterministic reading order | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `parse_equation` | `pipeline.live.pdf` | 5 | IMPLEMENTED | raw expression/glyph geometry → normalized candidate, coefficients and speech | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `TableCell.__post_init__` | `pipeline.live.pdf` | 5 | IMPLEMENTED | row/column/extent/box/text/unit/flags → validated cell | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `extract_table` | `pipeline.live.pdf` | 5 | IMPLEMENTED | crop-relative cells → measured page cells with overlap checks | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `FigureCandidate.__post_init__` | `pipeline.live.pdf` | 5 | IMPLEMENTED | description/labels/axes/series/arrows/cells/units → bounded candidate | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `link_mentions` | `pipeline.live.pdf` | 5 | IMPLEMENTED | ordered regions → unique nearby caption/figure proposals | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `describe_block` | `pipeline.live.pdf` | 5 | IMPLEMENTED | region/validated candidate → accessible description or uncertain fallback | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `_figure_evidence` | `pipeline.live.pdf` | 5 | IMPLEMENTED | candidate → evidence text preserving labels/styles/units/arrows | PDFium, typed geometry, validated graph | test_live_pdf | b201b19 | local deterministic |
| `OCRPort.extract` | `pipeline.live.pdf` | 5 | MOCK_TESTED | crop and request → OCR spans | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `FigurePort.inspect` | `pipeline.live.pdf` | 5 | MOCK_TESTED | crop/caption/context/request → structured figure candidate | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `ocr_region` | `pipeline.live.pdf` | 5 | MOCK_TESTED | crop/request/port → validated transformed OCR spans | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `inspect_figure` | `pipeline.live.pdf` | 5 | MOCK_TESTED | crop/context/request/port → bounded typed visual/table candidate | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `reconcile_claims` | `pipeline.live.pdf` | 5 | MOCK_TESTED | candidate → accepted flag after consistency checks | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `LivePdfAnalysis.__init__` | `pipeline.live.pdf` | 5 | MOCK_TESTED | store and versioned adapters/retry tag → live PDF source adapter | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `LivePdfAnalysis._extract_page` | `pipeline.live.pdf` | 5 | MOCK_TESTED | document/page/request/warnings → bounded ordered block candidates | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `LivePdfAnalysis.analyze_pdf` | `pipeline.live.pdf` | 5 | MOCK_TESTED | data/request/progress → exact cached or newly published Lesson | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `assemble_document` | `pipeline.live.pdf` | 5 | MOCK_TESTED | page blocks/warnings/store/build/request/versions → scoped graph and typed manifest | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `assemble_document.node` | `pipeline.live.pdf` | 5 | MOCK_TESTED | kind, anchor, parent and attributes → stable scoped graph node | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `assemble_document.evidence` | `pipeline.live.pdf` | 5 | MOCK_TESTED | block/source text and geometry/review → scoped evidence ID | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `assemble_document.relation` | `pipeline.live.pdf` | 5 | MOCK_TESTED | subject/predicate/evidence/target → proposed or validated edge | PDFium, typed geometry, validated graph | test_live_pdf, test_live_sources | b201b19 | controlled adapters, real provider pending |
| `Pipeline._source_lesson_id` | `pipeline` | 5/6 | IMPLEMENTED | optional lesson ID and caller context → authorized or generated request identity | typed lesson and graph records | test_pipeline_live, test_live_sources | d2b5af5 | local deterministic |
| `Pipeline.pdf` | `pipeline` | 5/6 | IMPLEMENTED | source and optional authorised lesson ID → prepared or live Lesson dict | typed lesson and graph records | test_pipeline_live, test_live_sources | d2b5af5 | local deterministic |
| `Pipeline.youtube` | `pipeline` | 5/6 | IMPLEMENTED | URL and optional authorised lesson ID → prepared or live timeline dict | typed lesson and graph records | test_pipeline_live, test_live_sources | d2b5af5 | local deterministic |
| `VideoMoment.__post_init__` | `pipeline.contracts` | 5/6 | IMPLEMENTED | moment and scheduling metadata → checked timing | typed lesson and graph records | test_lesson_contracts, test_graph_publication | 47a558c | local deterministic |
| `Lesson.__post_init__` | `pipeline.contracts` | 5/6 | IMPLEMENTED | source-specific typed records and timing → validated manifest | typed lesson and graph records | test_lesson_contracts, test_graph_publication | 47a558c | local deterministic |
| `Lesson.to_dict` | `pipeline.contracts` | 5/6 | IMPLEMENTED | typed Lesson → compatible schema 2.1 JSON payload | typed lesson and graph records | test_lesson_contracts, test_graph_publication | 47a558c | local deterministic |
| `Lesson.from_record` | `pipeline.contracts` | 5/6 | IMPLEMENTED | persisted raw typed representation → restored Lesson | typed lesson and graph records | test_lesson_contracts, test_graph_publication | 47a558c | local deterministic |
| `GraphManifest.__post_init__` | `pipeline.graph.schema` | 5/6 | IMPLEMENTED | navigation/coverage/warnings/optional lesson → validated graph manifest | typed lesson and graph records | test_graph_publication, test_live_sources | 47a558c | local deterministic |
| `manifest_from_lesson` | `pipeline.graph.build` | 5/6 | IMPLEMENTED | typed lesson or prepared fixture → navigation projection and optional full lesson | typed lesson and graph records | test_graph_publication, test_live_sources | 47a558c | local deterministic |
| `SQLiteGraphStore._manifest_from_row` | `pipeline.graph.store` | 5/6 | IMPLEMENTED | revision row → typed manifest including saved lesson | typed lesson and graph records | test_graph_publication, test_live_sources | 47a558c | local deterministic |
| `SQLiteGraphStore.set_manifest` | `pipeline.graph.store` | 5/6 | IMPLEMENTED | authorised build and manifest → staged validated full lesson | typed lesson and graph records | test_graph_publication, test_live_sources | 47a558c | local deterministic |
| `validate_graph` | `pipeline.graph.integrity` | 5/6 | IMPLEMENTED | snapshot → validation report checking stored lesson evidence references | typed lesson and graph records | test_graph_publication, test_live_sources | 47a558c | local deterministic |
| `VideoPolicy.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | window, overlap and budget settings → validated policy | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `VideoMetadata.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | canonical ID, duration, source version, permission flags → validated metadata | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `VideoRef.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | metadata → validated resolved reference | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `VideoRef.url` | `pipeline.live.video_records` | 6 | IMPLEMENTED | metadata → canonical watch URL | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `Window.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | start/end → bounded interval | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `Window.duration_ms` | `pipeline.live.video_records` | 6 | IMPLEMENTED | window end minus start → duration | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `WindowObservation.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | relative interval, track/state, facts and uncertainty → candidate | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `Observation.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | absolute location and candidate fields → estimate-only observation | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `ValidatedFact.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | text/modality/review state → validated fact | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `GapDecision.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | classification/reason/missing → validated gap decision | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `SilenceInterval.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | start/end → verified interval | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `DescriptionCue.__post_init__` | `pipeline.live.video_records` | 6 | IMPLEMENTED | text/policy/start/duration/gap → safe cue | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `VideoObservationPort.resolve_video` | `pipeline.live.video_records` | 6 | MOCK_TESTED | ID and request → provider metadata | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `VideoObservationPort.observe_window` | `pipeline.live.video_records` | 6 | MOCK_TESTED | ref/window/request → relative observations | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `SilenceVerificationPort.verified_silences` | `pipeline.live.video_records` | 6 | MOCK_TESTED | ref/windows/request → independently verified intervals | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `plan_windows` | `pipeline.live.video` | 6 | IMPLEMENTED | ref/policy → bounded overlapping windows | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `_identity` | `pipeline.live.video` | 6 | IMPLEMENTED | observation → deduplication key | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `align_observations` | `pipeline.live.video` | 6 | IMPLEMENTED | windows/candidates/duration → absolute merged intervals | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `classify_gap` | `pipeline.live.video` | 6 | IMPLEMENTED | validated visible/spoken facts → classified missing information | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `schedule_description` | `pipeline.live.video` | 6 | IMPLEMENTED | decision/time/policy/silences → optional safe cue | typed YouTube records and scoped graph | test_live_video_units | 37579d4 | local deterministic |
| `resolve_video` | `pipeline.live.video` | 6 | MOCK_TESTED | ID/request/provider → authorised VideoRef | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `observe_window` | `pipeline.live.video` | 6 | MOCK_TESTED | ref/window/request/provider/policy → bounded proposals | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `validate_observation` | `pipeline.live.video` | 6 | MOCK_TESTED | aligned observation → ValidatedFact tuple | typed YouTube records and scoped graph | test_live_video_units, test_live_video | 37579d4 | controlled adapters, real provider pending |
| `_coverage` | `pipeline.live.video_graph` | 6 | IMPLEMENTED | analysis windows/duration → union fraction | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | local deterministic |
| `_context` | `pipeline.live.video_graph` | 6 | IMPLEMENTED | observation/validated items → earlier overlapping speech of same track | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | local deterministic |
| `_available_pauses` | `pipeline.live.video_graph` | 6 | IMPLEMENTED | trusted silence/state horizon/previous cue → clipped gaps | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | local deterministic |
| `build_timeline` | `pipeline.live.video_graph` | 6 | MOCK_TESTED | validated windows/source/store/build/policy → atomic Lesson/graph | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | controlled adapters, real provider pending |
| `LiveVideoAnalyzer.__init__` | `pipeline.live.video_graph` | 6 | MOCK_TESTED | store/metadata and observation provider/policy → live adapter | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | controlled adapters, real provider pending |
| `LiveVideoAnalyzer.analyze_video` | `pipeline.live.video_graph` | 6 | MOCK_TESTED | canonical ID/authorised request/progress → cached or newly published Lesson | typed YouTube records and scoped graph | test_live_video | 1bd25c2 | controlled adapters, real provider pending |
| `fetch_support` | `pipeline.reasoning.grounding` | 6 | IMPLEMENTED | bound intent/graph → interval-safe support from selected moment | validated intervals and symbolic reasoning | test_reasoning_grounding, test_live_video | f814395 | local deterministic |
| `read_source` | `pipeline.reasoning.grounding` | 6 | IMPLEMENTED | bounded bundle/focus → validated text and actual interval evidence | validated intervals and symbolic reasoning | test_reasoning_grounding, test_live_video | f814395 | local deterministic |
| `RuleIntentProvider.parse_intent` | `pipeline.reasoning.intent` | 6 | IMPLEMENTED | explicit temporal question → follow relation candidate | validated intervals and symbolic reasoning | test_reasoning_intent, test_live_video | 893ed82 | local deterministic |
| `resolve_entities` | `pipeline.reasoning.resolution` | 6 | IMPLEMENTED | candidate/focus/graph → previous/next direction for SUPERSEDES | validated intervals and symbolic reasoning | test_reasoning_grounding, test_live_video | 893ed82 | local deterministic |
| `follow_relation` | `pipeline.reasoning.grounding` | 6 | IMPLEMENTED | bundle/node/predicate/direction → readable state relationship and validated citations | validated intervals and symbolic reasoning | test_reasoning_grounding, test_live_video | 893ed82 | local deterministic |

## Phase 7 learning and retrieval functions

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Live verification |
|---|---|---|---|---|---|---|---|---|
| `SemanticScorer.score` | `pipeline.graph.search` | 7 | MOCK_TESTED | query and authorised candidate chunks → optional relevance scores | scoped graph, lexical rank, optional scorer | test_graph_search, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `_semantic_scores` | `pipeline.graph.search` | 7 | MOCK_TESTED | eligible scored chunks and adapter → bounded scores or lexical fallback | scoped graph, lexical rank, optional scorer | test_graph_search, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `GraphRetriever.__init__` | `pipeline.graph.search` | 7 | MOCK_TESTED | store and optional scorer → scoped retrieval object | scoped graph, lexical rank, optional scorer | test_graph_search, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `GraphRetriever.retrieve` | `pipeline.graph.search` | 7 | MOCK_TESTED | context, ref, query, focus, limits → ranked EvidenceBundle | scoped graph, lexical rank, optional scorer | test_graph_search, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `retrieve` | `pipeline.graph.search` | 7 | IMPLEMENTED | snapshot/query/focus/constraints/optional scorer → validated graph and complete ranked chunks | scoped graph, lexical rank, optional scorer | test_graph_search, test_learning | ec68ac1 | local deterministic |
| `LiveGraphAccess.__init__` | `pipeline.graph.access` | 7 | MOCK_TESTED | store and optional score adapter → live graph access | scoped graph, lexical rank, optional scorer | test_graph_access, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `LiveGraphAccess.retrieve` | `pipeline.graph.access` | 7 | MOCK_TESTED | focus/query/context → validated source evidence | scoped graph, lexical rank, optional scorer | test_graph_access, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `LiveGraphAccess.retrieve_bundle` | `pipeline.graph.access` | 7 | MOCK_TESTED | focus/query/context/limits → full bounded EvidenceBundle | scoped graph, lexical rank, optional scorer | test_graph_access, test_learning | 23cdc07 | local controlled adapters, live provider pending |
| `ConceptSelection.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | focus, ID, label, kind → validated concept | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `PracticeItem.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | versioned prompt, concept, evidence links → public item | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `AttemptResult.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | attempt identity/status/clarification → checked outcome | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `LearningProgress.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | concept and result counts → checked progress | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `Feedback.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | result, explanation, trace and revisit → checked feedback | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `SourcePair.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | unique ID/distinct PDF and video focuses → explicit pair | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `PairedRetrieval.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | pair and two revision-scoped bundles → validated retrieval | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `SourceReading.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | focus/text/citations → separately sourced reading | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `PairedComparison.__post_init__` | `pipeline.learning.contracts` | 7 | IMPLEMENTED | pair/readings/status/summary → validated comparison | typed focus, evidence and status | test_learning, test_learning_units | 822e1e0 | local deterministic |
| `LearningState.__init__` | `pipeline.learning.state` | 7 | IMPLEMENTED | TTL/capacity/clock → bounded session state | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState._scope` | `pipeline.learning.state` | 7 | IMPLEMENTED | context → owner/session key | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState._prune` | `pipeline.learning.state` | 7 | IMPLEMENTED | expired entries → removal | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState._save` | `pipeline.learning.state` | 7 | IMPLEMENTED | cache/key/value → capacity-bounded entry | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState._require_concept` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/concept → lesson authorization | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.save_rubric` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/private rubric → stored practice version | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.get_rubric` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/item/version → private rubric | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState._progress_key` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/concept → scoped progress identity | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.save_attempt` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/result/digest → idempotent result and one progress update | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.get_attempt` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/attempt ID → result and private rubric | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.get_progress` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/concept → bounded counts and last outcome | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.set_style` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/explicit preference → saved style | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.get_style` | `pipeline.learning.state` | 7 | IMPLEMENTED | context → explicit or auto style | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.save_pair` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/pair → session-scoped explicit pairing | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.get_pair` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/pair ID → authorised pair | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `LearningState.remove_pair` | `pipeline.learning.state` | 7 | IMPLEMENTED | context/pair ID → revoked pairing | session context, bounded private cache | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_bound` | `pipeline.learning.practice` | 7 | IMPLEMENTED | concept/operation/x → bound deterministic plan meaning | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `checked_answer` | `pipeline.learning.practice` | 7 | IMPLEMENTED | bound/snapshot/step budget/turn → checked plan, support and independently verified Answer | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `choose_x` | `pipeline.learning.practice` | 7 | IMPLEMENTED | validated quadratic/seed/prior x → bounded variant x | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_make_item` | `pipeline.learning.practice` | 7 | IMPLEMENTED | concept/prompt/answer → opaque public PracticeItem | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_quadratic_practice` | `pipeline.learning.practice` | 7 | IMPLEMENTED | concept/validated formula/seed/tolerance → numeric private rubric | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `create_practice` | `pipeline.learning.practice` | 7 | IMPLEMENTED | concept/snapshot/seed/budget/tolerance → selected rubric type | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_number` | `pipeline.learning.practice` | 7 | IMPLEMENTED | bounded numeric string → exact rational value | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_canonical_response` | `pipeline.learning.practice` | 7 | IMPLEMENTED | learner string/rubric → normalized answer and optional unit | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_transcript_variations` | `pipeline.learning.practice` | 7 | IMPLEMENTED | final transcript → alternate full utterances | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `grade_response` | `pipeline.learning.practice` | 7 | IMPLEMENTED | private rubric/typed or final spoken response → correctness or clarification | checked plans, exact arithmetic, final transcripts | test_learning_units, test_learning | 822e1e0 | local deterministic |
| `_table_practice` | `pipeline.learning.practice` | 7 | IMPLEMENTED | validated cell/headers/unit/tolerance → numeric or text private rubric | checked plans, exact arithmetic, final transcripts | test_learning, test_learning_units | 2c76bc7 | local deterministic |
| `_recall_practice` | `pipeline.learning.practice` | 7 | IMPLEMENTED | checked selected source reading/seed → one-word cloze rubric | checked plans, exact arithmetic, final transcripts | test_learning, test_learning_units | 2c76bc7 | local deterministic |
| `select_concept` | `pipeline.learning.engine` | 7 | IMPLEMENTED | snapshot/focus/optional learner choice → scoped graph concept | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.__init__` | `pipeline.learning.engine` | 7 | IMPLEMENTED | store/config/state/optional semantic scorer → learning engine | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine._snapshot` | `pipeline.learning.engine` | 7 | IMPLEMENTED | focus/context → authorised pinned graph snapshot | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.select_concept` | `pipeline.learning.engine` | 7 | IMPLEMENTED | focus/context/choice → scoped concept | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine._validate_concept` | `pipeline.learning.engine` | 7 | IMPLEMENTED | concept/context → verified source scope | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.create_practice` | `pipeline.learning.engine` | 7 | IMPLEMENTED | focus/context/seed/tolerance → public prompt and private state | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.grade_attempt` | `pipeline.learning.engine` | 7 | IMPLEMENTED | item/version/response/context/attempt ID → checked result | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.get_progress` | `pipeline.learning.engine` | 7 | IMPLEMENTED | concept/context → scoped learner progress | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.set_explanation_style` | `pipeline.learning.engine` | 7 | IMPLEMENTED | style/context → explicit preference | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.explain_feedback` | `pipeline.learning.engine` | 7 | IMPLEMENTED | attempt/context → grounded feedback and revisit link | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.pair_sources` | `pipeline.learning.engine` | 7 | IMPLEMENTED | two distinct focuses/context → explicit SourcePair | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.unpair_sources` | `pipeline.learning.engine` | 7 | IMPLEMENTED | pair ID/context → revoke pairing | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.retrieve_pair` | `pipeline.learning.engine` | 7 | IMPLEMENTED | pair ID/query/context/limits → two independently scoped evidence bundles | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine._source_reading` | `pipeline.learning.engine` | 7 | IMPLEMENTED | snapshot/focus → checked source excerpt with citations | scoped snapshots, private state and checked plans | test_learning | 65d9215 | local deterministic |
| `LearningEngine.compare_pair` | `pipeline.learning.engine` | 7 | IMPLEMENTED | pair/context/optional x → literal shared facts or checked same-unit difference | scoped snapshots, private state and checked plans | test_learning | 2c76bc7 | local deterministic |
| `Pipeline._verify_citations` | `pipeline` | 7 | MOCK_TESTED | focus/citations → independently checked evidence | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline._check_learning_focus` | `pipeline` | 7 | MOCK_TESTED | focus → source authorization | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline._check_learning_concept` | `pipeline` | 7 | MOCK_TESTED | focus/concept → verified scope and time | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.retrieve_detailed` | `pipeline` | 7 | MOCK_TESTED | focus/query/limits → verified EvidenceBundle | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline._verify_bundle` | `pipeline` | 7 | MOCK_TESTED | focus/bundle → actual evidence/provenance and complete graph references checked | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.select_concept` | `pipeline` | 7 | MOCK_TESTED | focus/choice → verified concept | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.create_practice` | `pipeline` | 7 | MOCK_TESTED | focus/choice/seed/tolerance → public practice prompt | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.grade_attempt` | `pipeline` | 7 | MOCK_TESTED | item/version/typed or transcribed response/attempt ID → result | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.explain_feedback` | `pipeline` | 7 | MOCK_TESTED | attempt ID → verified feedback | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.get_learning_progress` | `pipeline` | 7 | MOCK_TESTED | concept → scoped progress | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.set_explanation_style` | `pipeline` | 7 | MOCK_TESTED | style → explicit learner preference | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.pair_sources` | `pipeline` | 7 | MOCK_TESTED | explicit two focuses → registered pair | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.unpair_sources` | `pipeline` | 7 | MOCK_TESTED | pair ID → pair revocation | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.retrieve_pair` | `pipeline` | 7 | MOCK_TESTED | pair ID/query/limits → two verified evidence bundles | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.compare_pair` | `pipeline` | 7 | MOCK_TESTED | pair ID/optional x → verified separate-source comparison | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline.practice` | `pipeline` | 7 | MOCK_TESTED | legacy lesson/item → compatible prepared or private-rubric live prompt | typed live ports and validated evidence | test_learning, test_pipeline_live, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `Pipeline._learning_port` | `pipeline` | 7 | IMPLEMENTED | live configuration → checked learning dependency | typed live ports and validated evidence | test_learning | 2c76bc7 | local deterministic |
| `LearningPort.select_concept` | `pipeline.ports` | 7 | MOCK_TESTED | focus/context/choice → concept | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.create_practice` | `pipeline.ports` | 7 | MOCK_TESTED | focus/context/options → item | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.grade_attempt` | `pipeline.ports` | 7 | MOCK_TESTED | item/version/response/context/options → attempt | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.explain_feedback` | `pipeline.ports` | 7 | MOCK_TESTED | attempt/context → feedback | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.get_progress` | `pipeline.ports` | 7 | MOCK_TESTED | concept/context → progress | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.set_explanation_style` | `pipeline.ports` | 7 | MOCK_TESTED | style/context → stored preference | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.pair_sources` | `pipeline.ports` | 7 | MOCK_TESTED | two pinned focuses/context → pair | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.unpair_sources` | `pipeline.ports` | 7 | MOCK_TESTED | pair ID/context → revocation | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.compare_pair` | `pipeline.ports` | 7 | MOCK_TESTED | pair ID/context/x → comparison | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LearningPort.retrieve_pair` | `pipeline.ports` | 7 | MOCK_TESTED | pair ID/query/context/limits → separate bundles | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |
| `LivePorts.__post_init__` | `pipeline.ports` | 7 | MOCK_TESTED | required and optional adapter interfaces → checked dependencies | typed live ports and validated evidence | test_learning, test_ports | 65d9215 | local controlled adapters, live provider pending |

## Phase 3R — live neural intent

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Inference |
|---|---|---|---|---|---|---|---|---|
| `require_secret` | `pipeline.adapters.credentials` | 3R | IMPLEMENTED_LOCAL | name → secret or ConfigurationError | environment, ignored .env | test_gemini_intent | 3ae81ba | none |
| `read_env_file` | `pipeline.adapters.credentials` | 3R | IMPLEMENTED_LOCAL | path → key/value map | local file | test_gemini_intent, live run | aa47d2e | none |
| `build_request` | `pipeline.adapters.gemini_intent` | 3R | LIVE_VERIFIED | question/glossary/memory → minimal JSON | TurnMemory | test_gemini_intent, phase3_live_intent.json | 3ae81ba | input to Gemini |
| `sanitise_candidates` | `pipeline.adapters.gemini_intent` | 3R | LIVE_VERIFIED | model JSON → closed candidate dicts | OPERATIONS | test_gemini_intent, phase3_live_intent.json | 3ae81ba | post-processing |
| `GeminiIntentProvider.parse_intent` | `pipeline.adapters.gemini_intent` | 3R | LIVE_VERIFIED (curve ops) | text/glossary/memory → 1–4 candidates | google-genai 3.12.0, GEMINI_API_KEY, DRISHTIAI_INTENT_MODEL | test_gemini_intent (mock), tests_live.test_live_intent (10/10) | 3ae81ba | gemini-3.8-flash |
| `GeminiIntentProvider.from_config` | `pipeline.adapters.gemini_intent` | 3R | LIVE_VERIFIED | PipelineConfig → adapter or ConfigurationError | PipelineConfig.intent_model | test_gemini_intent, live run | 3ae81ba | none |
| `anchor_candidates` (deixis set) | `pipeline.graph.search` | 3R | LIVE_VERIFIED | "it", "this line/function/graph" → focused node | GraphSnapshot | test_gemini_intent regression, live case 6 | 2ebf291 | none |
| `list_gemini_models` script | `scripts/list_gemini_models.py` | 3R | LIVE_VERIFIED | key → model IDs supporting generateContent | google-genai | owner run 2026-12-19 | df43717 | metadata only |

## Phase 4R — live voice

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Inference |
|---|---|---|---|---|---|---|---|---|
| `WhisperStreamingASR.transcribe_stream` | `pipeline.adapters.whisper_asr` | 4R | LIVE_VERIFIED (final segments); partials LIVE_INTEGRATED | async PCM frames → segment dicts | faster-whisper 1.2.1, av 16.1.0, DRISHTIAI_SPEECH_MODEL | test_whisper_asr (mock), tests_live.test_live_voice 14/14 | 11a3338 | Whisper small, local CPU int8 |
| `WhisperStreamingASR.from_config` | `pipeline.adapters.whisper_asr` | 4R | LIVE_VERIFIED | PipelineConfig → adapter or ConfigurationError | PipelineConfig.speech_model | unit, live | 11a3338 | model load |
| `build_prompt` | `pipeline.adapters.whisper_asr` | 4R | LIVE_VERIFIED | glossary → bounded Whisper prompt | — | unit, live | 11a3338 | input to Whisper |
| `word_error_rate` / `normalise_words` / `number_words` | `pipeline.evaluation.metrics` | 4R | IMPLEMENTED_LOCAL | reference, hypothesis → WER | — | test_whisper_asr | ef07a26 | none |
| `normalize_math_number` (mixed decimals) | `pipeline.reasoning.intent` | 4R | LIVE_VERIFIED | "point 5", "2 point 75" → Decimal | — | test_math_speech_forms, live clip 08 | 20c58de | none |
| `extract_x` ("equal to", commas, digit-led, thousands) | `pipeline.reasoning.intent` | 4R | LIVE_VERIFIED | transcript → MathParameter | — | test_math_speech_forms, live clips 02, 03 | 20c58de, d239fdc | none |
| `GeminiIntentProvider.parse_intent` (verbatim re-quote) | `pipeline.adapters.gemini_intent` | 4R | LIVE_INTEGRATED (not triggered in run 3) | text → candidates, ≤1 corrective request | Gemini | test_gemini_intent | 9a752e5 | gemini-3.8-flash |

## Phase 5R — live PDF intelligence

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Inference |
|---|---|---|---|---|---|---|---|---|
| `GeminiPdfVision.extract` | `pipeline.adapters.gemini_vision` | 5R | LIVE_INTEGRATED (handwriting unreviewed) | crop → proposed OCR spans | Gemini, cache | test_gemini_vision, live analysis | 4eb1234 | gemini-3.8-flash |
| `GeminiPdfVision.inspect` | `pipeline.adapters.gemini_vision` | 5R | LIVE_VERIFIED | crop, caption, nearby text → FigureCandidate | Gemini, cache | test_gemini_vision, live questions 13/13 | 4eb1234 | gemini-3.8-flash |
| `GeminiPdfVision._request` (cache, versioning) | `pipeline.adapters.gemini_vision` | 5R | LIVE_VERIFIED | request → cached or fresh JSON | review_data/vision_cache | test_gemini_vision | 0168643, a59b7cf | — |
| `encode_rgb_png` | `pipeline.adapters.png` | 5R | LIVE_VERIFIED | RGB crop → PNG | zlib | test_gemini_vision | 4eb1234 | none |
| `_drop_contained_duplicate_tables`, `_bracket_unit` | `pipeline.live.pdf` | 5R | LIVE_VERIFIED | blocks → deduplicated blocks; header → unit | — | test_gemini_vision, test_pdf_graph_naming | e903fad, a54732c | none |
| `assemble_document` (aliases, row keys, footnotes) | `pipeline.live.pdf` | 5R | LIVE_VERIFIED | validated page blocks → graph | GraphStore | test_pdf_graph_naming, live | a54732c | none |
| `_row_by_key`, `_column_by_words`, curve/equation tie collapse | `pipeline.reasoning.resolution` | 5R | LIVE_VERIFIED | mention → row/column/curve | GraphSnapshot | test_pdf_graph_naming, live | b6f78d3 | none |
| `fetch_support` (exact-cell seeding), `table_lookup`, `follow_relation` wording | `pipeline.reasoning.grounding` | 5R | LIVE_VERIFIED | bound intent → evidence and statement | traverse | test_pdf_graph_naming, sweep 22/22 | b6f78d3 | none |
| plain-number equations | `pipeline.reasoning.grounding` | 5R | LIVE_VERIFIED | equation without unit → unitless | owner decision | PlainNumberEquationTests, live r(4) | df91a26 | none |
| `ReasoningEngine.ask_detailed` (binding readings) | `pipeline.reasoning.engine` | 5R | LIVE_VERIFIED | several readings → the one that binds, or specific clarification | — | test_pdf_graph_naming, live | ab56178 | none |
| `scripts/live_pdf.py analyze`, `scripts/probe_vision.py` | scripts | 5R | LIVE_VERIFIED | PDFs → evidence; one probe call | Gemini | owner runs | f3b9b92, 596d683 | gemini-3.8-flash |

## Phase 6R — live YouTube intelligence

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Inference |
|---|---|---|---|---|---|---|---|---|
| `YouTubeDataMetadata.resolve`, `metadata_from_item`, `iso_duration_ms` | `pipeline.adapters.youtube_metadata` | 6R | LIVE_VERIFIED | video ID → VideoMetadata | YouTube Data API v3, YOUTUBE_API_KEY | test_gemini_video, live runs | 5812c65 | none |
| `GeminiVideoObserver.observe_window`, `timestamp_ms` | `pipeline.adapters.gemini_video` | 6R | LIVE_VERIFIED (pipeline); accuracy open | clip window → WindowObservation tuple | Gemini, cache | test_gemini_video, 17 live clips | 5812c65 | gemini-3.8-flash |
| `scripts/live_video.py analyze` | scripts | 6R | LIVE_VERIFIED | URLs → evidence | Gemini, YouTube API | owner runs | 144f3a7 | gemini-3.8-flash |
| `GeminiIntentProvider` (FLOWS_TO / SUPERSEDES directions) | `pipeline.adapters.gemini_intent` | 6R | LIVE_VERIFIED | "what changed" → SUPERSEDES outgoing | Gemini | live video 26/26, intent 10/10, PDF 13/13 | dfa1699 | gemini-3.8-flash |

## Phase 3/4 leftovers and Phase 7R

| Function | Module | Phase | Status | Input → output | Dependencies | Tests | Commit | Inference |
|---|---|---|---|---|---|---|---|---|
| `_group_paragraphs`, sentence-bounded EXCEPT_WHEN | `pipeline.live.pdf` | 3/4 leftovers | IMPLEMENTED_LOCAL on real PDFs | text lines → paragraphs; exceptions | — | test_pdf_graph_naming, validated regression | cdf6518 | none |
| `canonical_unit` | `pipeline.reasoning.rules` | 3/4 leftovers | IMPLEMENTED_LOCAL | unit text → canonical form (no conversion) | — | offline tests | 707ef52 | none |
| explain-phrase resolution, condition collapse | `pipeline.reasoning.resolution` | 3/4 leftovers | IMPLEMENTED_LOCAL | mention → selected block / parent | — | offline tests, validated regression | 707ef52 | none |
| `DRISHTIAI_INTENT_THINKING`, `DRISHTIAI_ASR_BEAM` | adapters | 4 latency | INTERFACE_ONLY (not run live) | env → request settings | — | offline tests | 54f24fc | gemini / whisper |
| `ReviewedGraphRegression` | `tests_live.test_reviewed_graph_regression` | 8 | LIVE_VERIFIED | validated cache → 14 answers + 22 cells | review_data | itself | 8c05432 | none (cache only) |
| `fetch_support` (single chosen cell seeding) | `pipeline.reasoning.grounding` | 7R | LIVE_VERIFIED | chosen cell → cell, headers, table | — | test_reviewed_learning | 715f624 | none |
| `_table_practice` (row key prompt) | `pipeline.learning.practice` | 7R | LIVE_VERIFIED | cell → "What is the Height for Time 2 s?" | grounding | test_reviewed_learning 22/22 | 715f624 | none |
