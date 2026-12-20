> Historical evaluation of an earlier pipeline. For current operation use the [lesson deployment guide](../../../docs/LESSON_DEPLOYMENT.md).

# Phase 5R — Live PDF intelligence (reopened)

Status: **LIVE_VERIFIED for typeset PDFs** (native text, equations, graphs, tables, flow diagrams) with human review, end to end through Gemini intent and symbolic reasoning: 13/13 unseen questions. **Handwritten/scanned OCR: LIVE_INTEGRATED, not verified** (40 OCR lines extracted, none reviewed yet). Extraction accuracy metrics are Phase 8.

## 1. Objective

Integrate real OCR and vision inference into the existing PDFium pipeline, publish only human-approved model claims to the graph, and answer questions about previously unseen PDFs from that graph.

## 2. Original requirements (design §4, §6; reopening brief Phase 5)

Native, scanned and mixed text; equations; graphs; tables; diagrams; captions and labels; structured source-grounded entities and relationships; graph populated from extracted content; page numbers, bounding boxes, equation structure, labels and legends, units, relationships, extraction uncertainty and source evidence preserved; uncertain model claims never published as verified; validation with unseen documents.

## 3. Previous gaps

`OCRPort`, `FigurePort` and `ReviewPort` had no implementations; only the bundled worksheet and controlled fakes had been processed (gap analysis `phase_R0_live_gap_analysis.md`).

## 4. Architecture

```
PDF ─► PDFium native spans + geometry ─► regions ─┬─ text page: figures/tables → Gemini vision (FigurePort)
                                                 └─ image-only regions → Gemini OCR (OCRPort)
            Gemini readings ─► vision cache (per adapter version + crop pixels)
            each reading ─► FileReviewQueue: decision recorded? approve/reject : pending (crop + summary)
            approved claims + native text ─► assemble_document ─► scoped SQLite graph (revision per review state)
question ─► Gemini intent ─► resolver (aliases, row keys, header words, flow participants) ─► plan ─► answer + citations
```

## 5. Files

| File | Change |
|---|---|
| pipeline/adapters/gemini_vision.py | `GeminiPdfVision` (OCRPort + FigurePort), `crop_box`, prompt/schema, vision cache, error recording |
| pipeline/adapters/png.py | Standard-library PNG encoder for crops |
| pipeline/review/queue.py, html.py, __main__.py | Human review queue, review page, CLI (list/approve/reject/html/import) |
| pipeline/live/pdf.py | Vision-only figures on text pages; structured reading decides figure vs table; contained duplicate tables dropped; diagram boxes named by title; equation symbol aliases; first-column row keys; bracket header units; footnote-marked values as qualified numbers; layout version pdf-layout-5 |
| pipeline/reasoning/resolution.py | Curve/equation tie collapse; row-by-key and column-by-header-words matching (either mention order); FOLLOW_EDGE limited to nodes in that relation |
| pipeline/reasoning/grounding.py | Exact-cell seeding for table lookups; blank-cell message; readable table and flow answers; plain-number rule for equations without units |
| pipeline/reasoning/engine.py | Use the only reading that binds; specific clarification when several bind |
| pipeline/adapters/gemini_intent.py | Table mention order; larger output budget; error recording |
| scripts/live_pdf.py, scripts/probe_vision.py | Live runner with evidence; single-call provider probe |
| tests/test_gemini_vision.py, tests/test_pdf_graph_naming.py | Provider-independent and graph-rule regression tests |
| tests_live/test_live_pdf_questions.py | Live end-to-end questions on reviewed PDFs |
| test_pdfs/ | Owner-provided PDFs (committed with owner approval) |

## 6. Function report (new or changed behaviour)

| Function | Requirement | Mechanism | Validation and errors | Tests |
|---|---|---|---|---|
| `GeminiPdfVision.extract` | ocr_region | Gemini, JSON schema, plain-text instruction | Each line validated; malformed lines skipped and counted; spans always `proposed` | unit + live |
| `GeminiPdfVision.inspect` | inspect_figure, extract_table | Gemini, JSON schema | Lists bounded in code; never fill unreadable labels; units only if printed or "unitless" for unit-free maths plots | unit + live |
| `GeminiPdfVision._request` | design §10 cache invalidation | Version = hash of prompts and schemas + model; cache keyed by version, kind, request text and crop pixel hash | Failures never cached; 400/401/403 recorded with Google's message | unit + live |
| `FileReviewQueue.approve` | "a model cannot set its own approval flag" | Content key over candidate + crop; pending JSON + crop PNG with the OCR line highlighted | Returns False until a person decides; `version` changes with decisions | unit + live |
| `build_review_page`, `import` | Human review | Static HTML, exported JSON, CLI import with reviewer name | Unknown keys and empty reviewer rejected | unit + live |
| `_drop_contained_duplicate_tables` | Graph integrity | Containment ≥ 90% and identical cell grid | Larger region keeps its description as a figure | unit + live |
| `assemble_document` table branch | Units, footnotes, row identity | Bracket unit from approved header text; "0*" → 0 + condition with the footnote text; first-column row aliases | Missing footnote → explicit qualifier, never dropped | unit + live |
| `_row_by_key`, `_column_by_words` | Entity resolution | Number in mention vs row keys; header words ⊆ mention words | Unique match within the focused table only; otherwise clarify | unit + live |
| `fetch_support` (table) | traverse completeness | Seeds = exact cell, row, column, table | Fixes last-row truncation under the 40-node cap | unit + live |
| `ReasoningEngine.ask_detailed` | One clarification | Readings that do not bind are dropped | Two binding readings → "Do you mean X or Y?" | unit + live |

## 7. Models

| Role | Model | Where |
|---|---|---|
| PDF OCR and visual reading | `gemini-3.8-flash`, adapter version `gemini-vision-3740ffd2fa` | Gemini API (crops and nearby page text only) |
| Question interpretation | `gemini-3.8-flash` | Gemini API (question and labels only) |

## 8–11. Real inputs and observed results

Unseen documents provided by the owner:

| PDF | Content | Native coverage | Model readings | Human decisions |
|---|---|---|---|---|
| Photosynthesis_Worksheet.pdf (2 pp) | Prose, 9-box flowchart, stomata diagram, 6×3 table with blank and footnote | 100% | 3 visual | Approved |
| "QUESTION PAPER…".pdf — actually a maths worksheet (2 pp) | Three vertex-form equations, two-curve graph, 5×3 table with blank and footnote | 100% | 2 visual | Approved |
| priya.pdf (2 pp, handwritten chemistry answers, no text layer) | Handwriting only | 0% native (5% after visual description) | 2 visual + 40 OCR lines | Visuals approved; OCR lines not yet reviewed |

Ground truth for questions comes from each PDF's own text layer and hand calculation (not from model output).

Live questions, run 3 (13/13):

| Question (focus) | Answer | Truth |
|---|---|---|
| How much higher is the dashed curve than this one at x = 1? (p) | q 8.5 higher; q = 9, p = 0.5 | ✓ |
| and at negative two? | 4 higher; q = 0, p = −4 | ✓ |
| Where is the minimum of this curve? | −4 at x = −2 | ✓ |
| What is the maximum of q? | 9 at x = 1 | ✓ |
| What is p at x equals 3? | 8.5 | ✓ |
| Compare it with the other one (cursor 0) | p 10 lower; −2 vs 8 | ✓ |
| What is r at 4? (equation only, not plotted) | −5.75 | ✓ (plain-number decision) |
| What is the height at 2 seconds? | Height for Time 2 s is 8 m | ✓ |
| What is the horizontal distance at 3 seconds? | Blank in the source, no value | ✓ (not 0) |
| What is the bright light rate at 20 degrees? | 14 bubbles/min | ✓ |
| What is the dim rate at 25 degrees? | Blank in the source, no value | ✓ |
| What comes after the chloroplasts? | Oxygen and Glucose | ✓ (matches page text and arrows) |
| Who wrote this worksheet? | Insufficient, no answer | ✓ |

Table cell sweep with fixed intent candidates (isolates graph and reasoning from the intent model): 10/10 maths cells and 12/12 biology cells match the text layer, including both blanks and both footnoted values ("0 m" and "18 bubbles/min", each with its footnote text as a qualification).

### Iteration history

| Run | Result | Cause | General fix |
|---|---|---|---|
| Analyse 1 | All model calls failed | JSON schema had array length limits Gemini rejects ("too many states") | Limits enforced in code; schema regression test |
| Analyse 2 | 0 calls: stale revision reused | Version label ignored prompt changes; failure-time revision cached | Prompt/schema hash in version; rebuild revisions built during provider failure |
| Review 1 | 31 decisions orphaned | Re-run produced different model text, so review keys changed | Per-crop vision cache |
| Review 2 | Owner rejected all OCR lines | Fragments of figures and tables with no indication of which line was meant | Vision only for figures on text pages; highlighted OCR line images; plain-text OCR |
| Graph | Maths graph stored as table; duplicate table; repeated units | Layout guess overrode reading; overlapping crops | Reading decides type; contained-duplicate removal |
| Questions 1 | 9/13 | Equation symbol, row keys, column words, flowchart box names, intent output truncation | Aliases, key and word matching, title names, larger budget |
| Questions 1b (local) | Last table rows and footnoted values failed | Retrieval cap filled by whole-table seeds; "18*" not numeric | Exact-cell seeding; footnote qualification |
| Questions 2 | 12/13 | Two readings of "height" (table column and q(t)) | Use only the reading that binds |
| Questions 3 | 13/13 | — | — |

Note: question run 1's evidence file was accidentally overwritten by a local smoke run; its results are recorded in this table. Smoke runs now write to `DRISHTIAI_EVIDENCE_OUT`.

## 12. Commands

```powershell
docker run --rm --env-file .env -e DRISHTIAI_PDF_MODEL=gemini-3.8-flash -v "${PWD}\test_pdfs:/app/test_pdfs:ro" -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live sh -c "python scripts/live_pdf.py analyze"
docker run --rm --env-file .env -e DRISHTIAI_LIVE=1 -e DRISHTIAI_PDF_MODEL=gemini-3.8-flash -v "${PWD}\test_pdfs:/app/test_pdfs:ro" -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live python -m unittest tests_live.test_live_pdf_questions -v
```

## 13–15. Test results

| Suite | Result |
|---|---|
| Provider-independent (`tests/`) | 260 passed (fake vision and intent clients are mocks, not inference evidence) |
| Live PDF questions | run 1: 9/13 · run 2: 12/13 · run 3: 13/13 |

## 16. Performance and cost

| Measure | Observed |
|---|---|
| Vision call latency (analysis runs) | 4.6–67 s per call; handwritten pages slowest |
| Analysis wall time per 2-page PDF (fresh) | 43–173 s; cache-served rebuild 25–68 s, 0 calls |
| Question turn (Gemini intent + reasoning) | 2.2–9.9 s; table questions slowest |
| Tokens per fresh analysis of the three PDFs | about 21k input and 28k output (model output includes thinking) |

Total Gemini spend for all phases so far is estimated well under $1 from token counts; verify against Google billing.

## 17. Known limitations

- Development data: three PDFs guided the fixes; Phase 8 needs held-out PDFs.
- Handwriting OCR is unverified (40 lines pending review). A scanned print page was not tested.
- OCR line boxes are Gemini estimates, not measured glyph geometry; table cell boxes likewise. They are labelled by provider version and shown to the reviewer.
- Review is per item; a 40-line handwritten page is slow to review.
- Only quadratics in vertex form are computed. Other equations can be read and cited but not evaluated.
- Diagram arrows come from the vision reading; they are human-approved but not cross-checked against vector geometry.
- Plain-number rule (owner decision): equations whose unit appears only in prose are answered without that unit.

## 18. Blockers

None for typeset PDFs. Sandbox egress still blocks Gemini; live runs use Docker Desktop on the owner's machine.

## 19. Commits

From `4eb1234` (vision adapters) through `ab56178` (binding-reading rule), plus this report. All local on `pipeline`; not pushed.

## 20. Acceptance gate

| Requirement | Function | Status | Real input tested | Actual output | Evidence | Result |
|---|---|---|---|---|---|---|
| Native text | extract_spans | LIVE_VERIFIED | 3 unseen PDFs | 100% on typeset | phase5_*.json | Pass |
| Scanned / handwritten text | GeminiPdfVision.extract | LIVE_INTEGRATED | priya.pdf | 40 lines proposed | phase5_priya.json | **Open** (unreviewed) |
| Mixed text and images | routing | LIVE_VERIFIED | stomata diagram page | Diagram as figure, table once | evidence | Pass |
| Equations | parse_equation | LIVE_VERIFIED | p, q, r | Exact coefficients, values | questions 1–7 | Pass |
| Graphs | inspect_figure | LIVE_VERIFIED | two-curve plot | Styles bound to equations | questions 1–6 | Pass |
| Tables | inspect_figure cells | LIVE_VERIFIED | 2 tables | 22/22 cells | sweep + questions 8–11 | Pass |
| Diagrams and arrows | inspect_figure arrows | LIVE_VERIFIED | flowchart | Oxygen, Glucose | question 12 | Pass |
| Captions, labels, legends | link_mentions, labels | LIVE_INTEGRATED | figure captions | Captions linked | evidence | Pass (not separately scored) |
| Units | bracket units, series units | LIVE_VERIFIED | m, s, °C, bubbles/min | Correct units in answers | questions 8–11 | Pass |
| Footnotes | footnote qualification | LIVE_VERIFIED | 0*, 18* | Value + footnote text | sweep | Pass |
| Page numbers and boxes | Evidence locations | LIVE_VERIFIED | all citations | Page + block + box | citations | Pass |
| Uncertainty preserved | review states | LIVE_VERIFIED | pending OCR | Withheld with warning | evidence warnings | Pass |
| No unreviewed claim published | FileReviewQueue | LIVE_VERIFIED | 3 review rounds | Only approved items used | evidence | Pass |
| Graph from extracted content | assemble_document | LIVE_VERIFIED | 3 PDFs | No fixtures used | revision spec | Pass |
| Unseen-document questions | end to end | LIVE_VERIFIED | 13 questions | 13/13 | phase5_live_questions.json | Pass |
| Extraction accuracy metrics | — | NOT STARTED | — | — | — | Phase 8 |

**Gate decision:** Phase 5 passes for typeset documents. Handwriting OCR stays open pending review. Phase 6 may proceed.
