# Phase 9 — Handoff

Date 2026-12-20. Branch `pipeline`, all work is in local commits ahead of `origin/pipeline` (146 at handoff). **Nothing has been pushed** (the owner has not authorised a push). Nothing was merged into `main` or `develop`.

## 1. What works today

| Capability | Status | Evidence |
|---|---|---|
| Typed question about a selected curve, table, diagram or video moment → checked, cited answer | LIVE_VERIFIED | Phase 3R, 5R, 6R |
| Spoken question → transcript → checked answer | LIVE_VERIFIED (recorded clips) | Phase 4R |
| PDF → reviewed graph (text, equations, curves, tables with units/blanks/footnotes, flowcharts) | LIVE_VERIFIED (typeset PDFs) | Phase 5R |
| YouTube URL → reviewed temporal graph, answers never use future facts | LIVE_VERIFIED (pipeline); fact accuracy unmeasured | Phase 6R |
| Practice questions and grading from reviewed sources | LIVE_VERIFIED (PDF) | Phase 7R |

Measured accuracy and limits: see the [Phase 8 evaluation](phase_08_evaluation.md).

## 2. Model inventory

| Role | Model / service | Where it runs | Selected by | Config | Verified by | Cost |
|---|---|---|---|---|---|---|
| Question intent (text and voice) | Google `gemini-3.8-flash`, JSON schema output, temperature 0 | Google API | Owner (Gemini stack) | `GEMINI_API_KEY`, `DRISHTIAI_INTENT_MODEL`, optional `DRISHTIAI_INTENT_THINKING` | intent 10/10, voice 14/14, PDF 13/13, video 26/26 | ~$0.001 per question |
| PDF OCR and figure/table reading | `gemini-3.8-flash` (image input) | Google API; crops only, cached | Owner | `DRISHTIAI_PDF_MODEL` | 3 PDFs, 22/22 cells, human review | ~50k tokens for 3 PDFs |
| YouTube clip observation | `gemini-3.8-flash` (YouTube URL + clip window) | Google API; video never downloaded | Owner | `DRISHTIAI_VIDEO_MODEL` | 3 videos, 173 moments, 26/26 no leakage | ~$0.20–0.30 for 3 videos |
| Video metadata (duration, embeddable, public) | YouTube Data API v3 `videos.list` | Google API (1 quota unit per call) | — | `YOUTUBE_API_KEY` | 3 videos | free quota |
| Speech recognition | `faster-whisper` 1.2.1, `small`, int8, CPU | Local (weights cached in the `drishti-models` Docker volume) | Owner (local Whisper) | `DRISHTIAI_SPEECH_MODEL`, optional `DRISHTIAI_ASR_BEAM` | WER 6.1%, x 12/12 | free |
| Speech synthesis | none (text returned for browser speech) | — | — | `DRISHTIAI_TTS_MODEL` empty | — | — |
| Semantic retrieval scorer | none configured (lexical + graph retrieval used) | — | — | — | mock only | — |

Only the question text, the glossary of visible labels and the previous turn's operation go to Gemini for intent. Raw audio never leaves the machine. PDFs are sent only as crops of the regions being read.

For every public function, its inputs and outputs, see the [API reference](../API_REFERENCE.md).

## 3. Setup

```bash
cp .env.example .env            # fill GEMINI_API_KEY and YOUTUBE_API_KEY; never commit .env
docker build -f Dockerfile.live -t drishti-live .
docker run --rm --env-file .env drishti-live python scripts/list_gemini_models.py   # key check, one free call
```

Offline development (no keys, no network): Python 3.12, `pip install -r requirements.txt`, then `python -m unittest discover -s tests` (265 passing).

## 4. Operating the pipeline (PowerShell, from the repo folder)

Analyse PDFs:
```
docker run --rm --env-file .env -e DRISHTIAI_PDF_MODEL=gemini-3.8-flash -v "${PWD}\test_pdfs:/app/test_pdfs:ro" -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live sh -c "python scripts/live_pdf.py analyze"
```
Analyse YouTube videos:
```
docker run --rm --env-file .env -e DRISHTIAI_VIDEO_MODEL=gemini-3.8-flash -v "${PWD}\review_data:/app/review_data" -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live sh -c "python scripts/live_video.py analyze <url> [<url> ...]"
```
Analysis reuses cached crops and windows.

## 5. Tests

| Suite | Command | Cost |
|---|---|---|
| Offline unit/contract tests | `python -m unittest discover -s tests` | free |
| Reviewed-graph regression and learning | `DRISHTIAI_CACHE_TESTS=1 python -m unittest tests_live.test_reviewed_graph_regression tests_live.test_reviewed_learning` | free (fails on cache miss instead of calling a model) |
| Live intent | `docker run --rm --env-file .env -e DRISHTIAI_LIVE=1 -v "${PWD}\docs\evidence:/app/docs/evidence" drishti-live python -m unittest tests_live.test_live_intent -v` | ~$0.01 |
| Live voice | add `-e DRISHTIAI_SPEECH_MODEL=small -v drishti-models:/root/.cache/huggingface -v "${PWD}\test_audio:/app/test_audio:ro"`, run `tests_live.test_live_voice` | ~$0.01 |
| Live PDF questions | mount `test_pdfs` and `review_data`, run `tests_live.test_live_pdf_questions` | ~$0.01 |
| Live video questions | mount `review_data`, run `tests_live.test_live_video_questions` | ~$0.03 |

## 6. Known limitations and open items

1. **Voice latency**: real-time median 5.0 s (target 5 s), tail up to 9.1 s. Set `DRISHTIAI_INTENT_THINKING=low` (10/10, about 1 s faster per question). `minimal` is rejected by the API; final beam 1 gave no speed-up and one misheard clip.
2. **Partial transcripts** appear in 10 of 14 clips (first after ~3.6 s); very short questions finish before a partial is due.
3. **Video fact accuracy unmeasured**: 684 facts bulk-approved without inspection. Spot-check 20 at random before relying on video answers.
4. **Handwritten PDFs**: OCR extracted, unreviewed, unused.
5. **Development-set scores**: final 100% scores are on the data used for fixing; first-run scores (81–86%) are the honest estimate.
6. **No captions**: the official API cannot download captions without edit rights; the spoken track comes from Gemini's clip observation.
7. **Process-local learning state** (30-minute TTL); persistent storage is the app's job.
8. Semantic scorer and PDF/video pairing are mock-tested only.
9. Gemini Flash prices change on 1 January 2027; re-check the cost estimates.

## 7. Data in the repository

Owner-approved: `test_audio/` (14 recordings + transcripts), `test_pdfs/` (3 PDFs; `priya.pdf` is handwritten and carries a student's name — review before any public push). `review_data/` (decisions and caches) is git-ignored and stays on the owner's machine. `.env` is git-ignored; no key is in any committed file.

## 8. Commit summary (since the live reopening)

| Phase | Main commits |
|---|---|
| R0 gap analysis, credentials, Docker | phase_R0 report, `Dockerfile.live`, `.env.example` |
| 3R intent | `GeminiIntentProvider`, deictic fix |
| 4R voice | `WhisperStreamingASR`, spoken-number parsing, PyAV pin |
| 5R PDF | `GeminiPdfVision`, cache, table/figure/footnote handling, plain-number decision |
| 6R YouTube | `YouTubeDataMetadata`, `GeminiVideoObserver`, leak checks — dfa1699 … b53968a |
| 3/4 leftovers | cdf6518, 707ef52, 54f24fc, 8c05432 |
| 7R learning | 715f624 |
| 8, 9 docs | this commit |

## 9. Next steps for the owner

1. Decide whether to push `pipeline` to origin (and whether `priya.pdf` should go with it).
2. Spot-check 20 random video facts.
3. Re-run the real-time voice test with only `DRISHTIAI_INTENT_THINKING=low` on a quiet machine to confirm the tail.
4. Do not run the free reviewed tests and a live Docker run that analyses PDFs at the same time against an older checkout: before 2026-12-20 the reviewed tests wrote to `review_data/graph.sqlite`, and two writers caused the "disk I/O error" seen once in the live PDF test. The tests now use a private copy.
