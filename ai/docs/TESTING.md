# Testing

From the repository root in PowerShell:

```powershell
python -m unittest discover -s tests -v
python -m pipeline pdf examples/curves.pdf --verbose
python -m pipeline youtube 'https://youtu.be/OU3XJsNX6HI' --verbose
```

Phase 3 ran 148 tests successfully, including all 112 Phase 2 regressions. SQLite is exercised both in-memory and through temporary persisted databases, with no network or external model use.

Focused Phase 1 commands:

```powershell
python -m unittest discover -s tests -p test_config.py -v
python -m unittest discover -s tests -p test_contracts.py -v
python -m unittest discover -s tests -p test_lesson_contracts.py -v
python -m unittest discover -s tests -p test_live_worker.py -v
python -m unittest discover -s tests -p test_pipeline_live.py -v
python -m compileall -q pipeline tests
```

| Planned test category | Coverage |
|---|---|
| Deterministic | Schema, round trips, negative validation, graph transactions, unit/domain checks, unseen coefficients, source scope and cancellation |
| Mock provider | Invalid responses, latency/failure, ASR partial/final events, OCR conflict, vision gaps, no fallback to Prepared |
| Live provider | Real environment credentials and provider availability; keep separately reported |
| Evaluation | Frozen unseen documents/video observations, answer/citation correctness, accessibility, latency, peak memory, costs and sample counts |

Existing tests live in `tests/test_pipeline.py`; Phase 1 adds targeted tests across the configuration, contract, worker and facade modules. See the [Phase 1 test report](implementation/phase_01_core_architecture.md#h-test-report) for per-module counts, commands, results and remaining coverage.

Phase 2 focused commands:

```powershell
python -m unittest discover -s tests -p 'test_graph_*.py' -v
python -m unittest discover -s tests -p test_graph_fixture.py -v
python -m unittest discover -s tests -p test_graph_search.py -v
python -m unittest discover -s tests -p test_graph_publication.py -v
python -m unittest discover -s tests -p test_graph_access.py -v
```

Graph tests cover identity, source and context scope, typed relationships, accepted support, conflict quarantine, table units, invalid/cyclic structures, manifest/index integrity, stale and forged reports, transaction rollback, persistent reopening, active revision safety, deletion isolation, focus ambiguity, future video evidence and bounded retrieval. The graph access tests use synthetic live-mode graph records; real AI source providers have not been exercised. The [Phase 2 report](implementation/phase_02_knowledge_graph.md#h-test-report) gives all 45 new test counts.

Phase 3 focused commands:

```powershell
python -m unittest discover -s tests -p 'test_reasoning_*.py' -v
python -m unittest discover -s tests -p test_reasoning_rules.py -v
python -m unittest discover -s tests -p test_reasoning_engine.py -v
python -m unittest discover -s tests -p test_reasoning_pipeline.py -v
```

The reasoner tests cover exact decimal arithmetic, normalizing signs and spoken decimal numbers, scoped entity and style binding, missing/ambiguous parameters, graph evidence and unit/domain validation, safe plan compilation and independently verified results, unsupported input, table zero versus missing value, directed graph relations, scoped follow-up memory, cancellation, and live citation projection. The prepared release-gate comparison and independent changes to coefficient and style mapping pass. Neural candidate outputs in synthetic live tests are mocked; real provider verification is pending. See [Phase 3 test report](implementation/phase_03_neurosymbolic_reasoning.md#h-test-report) for all 36 added cases and measurements.

## Phase 4 voice tests

```powershell
python -m unittest discover -s tests -p 'test_voice_*.py' -v
python -m unittest discover -s tests -p 'test_reasoning_*.py' -v
python -m unittest discover -s tests -v
```

Phase 4 tests verify PCM timing and shape, duplicate and missing frames, optional endpoint detection, transcript schema and budgets, ambiguous math alternatives, speech rendering, synthesis fallback, checked final-only reasoning, replay, follow-up, cross-session rejection, empty speech, deadline and provider timeout, cancellation before finalization and during reasoning, and invalid provider timings. Controlled streaming providers and a synthetic validated live graph exercise the actual asynchronous Pipeline entry points. The full suite passed 171 tests. Real provider quality and microphone/audio playback are pending integration. See the [Phase 4 test report](implementation/phase_04_voice_pipeline.md#h-test-report).

## Phases 5 and 6 source processing tests

```powershell
python -m unittest discover -s tests -p 'test_live_pdf.py' -v
python -m unittest discover -s tests -p 'test_live_video*.py' -v
python -m unittest discover -s tests -p 'test_live_sources.py' -v
python -m unittest discover -s tests -v
```

The PDF suite covers document bounds, native glyph/object geometry, rotated crop transforms, OCR validation and conflicts, reading order, table grid and cell geometry, mathematical notation, actual worksheet comparison, persisted source reuse, partial failure and retry, continued captions and conditions. The video suite covers canonical source metadata and permissions, bounded windows including overlap, estimated interval alignment, validated speech/visual facts, verified silence scheduling, atomic timeline publication, exact reuse and temporal questions. The cross-source tests run PDF and YouTube processing concurrently through a shared scoped graph and exercise the bundled PDF release question through controlled speech and visual validation. All 201 tests passed, including previous phases. Real provider accuracy and live device behavior remain pending. See [Phase 5](implementation/phase_05_live_pdf.md#h-test-report) and [Phase 6](implementation/phase_06_live_youtube.md#h-test-report).

## Phase 7 learning and retrieval tests

```powershell
python -m unittest discover -s tests -p test_graph_search.py -v
python -m unittest discover -s tests -p 'test_learning*.py' -v
python -m unittest discover -s tests -v
```

The retrieval tests cover scoped semantic candidates, disputed/future exclusion, ranking, invalid-score fallback and complete chunks under node caps. The learning tests cover explicit concept choice, checked seeded variation and private prompt fields, exact numeric and rational equivalents, tolerance and unit mismatches, final transcript alternatives, idempotent concurrent grading, scoped progress and explanation preferences, unsupported claims, revision deletion, TTL and source pairing/revocation. Integrated tests use actual native worksheet extraction and controlled video evidence, table zero and blank, video recall, compatible paired numerical quantities and incompatible units. Full regression passed 216 tests. See the [Phase 7 report](implementation/phase_07_learning_intelligence.md#h-test-report).
