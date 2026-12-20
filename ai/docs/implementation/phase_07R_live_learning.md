> Historical evaluation of an earlier pipeline. For current operation use the [lesson deployment guide](../../../docs/LESSON_DEPLOYMENT.md).

# Phase 7R — Learning intelligence on real reviewed sources

Date 2026-12-20. Branch `pipeline`, local commits only (not pushed).

## 1. Scope

Phase 7 (practice generation, private rubrics, grading, feedback) was MOCK_TESTED on a prepared synthetic graph. This round runs it on the graphs built from the owner's real PDFs in Phase 5R, after human review. Practice and grading are deterministic (no model call), so the check is free and repeatable: `tests_live/test_reviewed_learning.py` refuses to run if any vision result is missing from the cache (`NoCallClient`).

## 2. What was checked

| Check | Source | Cases | Result |
|---|---|---|---|
| Curve practice: answer key equals the reviewed equation at the asked x; right answer, equivalent form (fraction vs decimal) and wrong answer graded | Maths worksheet, curves p(x) and q(x), seeds 0–3 | 8 items, 24 gradings | 24/24 |
| Table practice: every data cell chosen by the learner; key equals the PDF text layer; blank and footnote-qualified cells refused | Maths table (Time/Height/Horizontal), biology table (Temperature/Bright/Dim) | 22 cells: 18 practised, 4 refused | 22/22 (36/36 gradings) |
| Spoken answer ("negative two") graded through the transcript path; private key absent from the public item | Maths curve p(x) | 1 | 1/1 |

Evidence: `docs/evidence/phase7_reviewed_learning.json`.

## 3. Defects found and fixed

1. **Practice on a chosen table cell failed** with "missing or conflicting units": the retrieval budget for a single-cell lookup dropped the column header that carries the unit. Fix: a single chosen cell seeds the cell, its headers and its table, as the three-part lookup already did (`pipeline/reasoning/grounding.py`).
2. **Table prompts said "row Row 2"** because rows without a header are named by position. Fix: the prompt now names the row by its key and the column by its bare header, the same wording answers use: "What is the Height for Time 2 s? Give the numerical value in m."
3. Footnote-qualified values ("0*", "18*") are correctly refused as practice (they carry a condition). The test now expects this instead of treating it as a failure.

Not hardcoded: row keys, headers and units come from the reviewed graph; the test's expected values come from the PDF text layer.

## 4. Commands

```bash
DRISHTIAI_CACHE_TESTS=1 python -m unittest tests_live.test_reviewed_learning tests_live.test_reviewed_graph_regression -v
python -m unittest discover -s tests    # 265 passing
```

Needs the owner's `review_data/` (decisions + vision cache) and `test_pdfs/`. No API key, no network.

## 5. Acceptance

| Requirement | Status |
|---|---|
| Checked practice from reviewed real sources | LIVE_VERIFIED (PDF curves and tables) |
| Private rubric, exact grading, equivalent forms | LIVE_VERIFIED |
| Spoken answer grading | IMPLEMENTED_LOCAL on real graph (typed transcript; no audio recorded for practice) |
| Practice from video moments | NOT verified (video facts are recall-only; accuracy unmeasured) |
| Semantic scorer, paired PDF/video comparison | MOCK_TESTED (no live scorer chosen) |
| Feedback wording | Works; generic opening ("Try reviewing the source and calculation") — improvement, not a defect |

Commit: 715f624.
