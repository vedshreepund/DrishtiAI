# Integration audit (20 December 2026)

Audited from a fresh clone of `github.com/vedshreepund/DrishtiAI` (all remote branches). Later, Kaliagargi's local clone was checked: its `pipeline` branch had 6 commits not on GitHub (Gemini TTS, narration in estimated speech pauses, gap analysis evidence, pipeline API reference, worksheet examples). They were applied to the integration branch under `ai/` with their original authorship (`git format-patch` + `git am --directory=ai`); the working tree had no uncommitted changes.

## 1. Branches

| Branch | Commits | Last commit | Contents |
|---|---|---|---|
| `main` | 5 | 19 Dec, Kaliagargi | Pipeline skeleton: contracts, prepared provider, worker, CLI, PDF example, 16 files |
| `pipeline` | 152 (`main` + 147) | 19 Dec, Kaliagargi | Live AI pipeline: Gemini intent/PDF/video adapters, knowledge graph, checked reasoning, learning, voice (faster-whisper), evaluation evidence; 200 files |
| `develop` | 4 | 20 Dec 11:27 IST, vedshreepund | Full app: Next.js, Express, worker, CDK, docs; `ai/` = vendored copy of `pipeline@fc73caa` + `server.py` + `live_bridge.py`; 314 files |

- `merge-base main pipeline` = `afdf130` (= `main`). `merge-base main develop` and `merge-base develop pipeline`: **none** (unrelated histories).
- `diff -r pipeline develop/ai`: develop lacks `docs/`, `test_audio/`, `test_pdfs/`, `.env.example`, `Dockerfile.live`, `.dockerignore`; adds `server.py`, `live_bridge.py`, `tests/test_api.py`; `requirements.txt`, `.gitignore`, `README.md` differ (develop's are supersets except README).
- No credentials found in any commit of any branch (patterns: AWS keys, Google API keys, private keys, GitHub/Slack tokens, `.env` files).

## 2. What each branch implemented and what was verified

| Feature | Branch | State found | Verified during audit |
|---|---|---|---|
| Next.js app (landing, auth, dashboard, upload, library, workspace, settings, lessons) | develop | Implemented, real API calls, no dummy dashboard data | typecheck, lint, 4 unit tests, build |
| Express API, Cognito/mock auth, ownership checks | develop | Implemented | 13 tests pass |
| Presigned + multipart S3 upload | develop | Implemented | mock-S3 tests only |
| DynamoDB single table | develop | Implemented, no scans | mock store in tests |
| Transcribe, Polly | develop | Implemented; **nothing started Transcribe outside mock mode** | unit tests (normaliser) |
| FFmpeg worker | develop | Extraction only; **stopped after writing the manifest** | 3 unit tests |
| AI analysis for uploaded videos | develop | **Mock fixtures only** (`USE_MOCK_AI`); `AI_SERVICE_URL` expected an `/analyze` service that did not exist | — |
| Tutor for uploaded videos | develop | Proxy to a non-existent `/tutor/ask`; fixture otherwise | — |
| PDF/YouTube lessons + automatic validation + practice | develop (`server.py`) on pipeline | Implemented, separate from the upload path | `ai/tests/test_api.py` |
| Gemini video/PDF/intent, graph, reasoning, learning, voice | pipeline | Implemented and live-evaluated by its author (evidence in `ai/docs/evidence`) | 268 Python tests pass (2 need `numpy` from `requirements-live.txt`) |
| CDK (network, storage, database, auth, processing) | develop | Synthesizes; **no hosting for backend or AI service**; Step Functions ends in a placeholder `Pass` state; worker task lacked backend URL and internal key | `cdk synth` |
| CI/CD | develop | CI for backend/frontend/worker/CDK; manual OIDC deploy | not run (GitHub) |

## 3. Defects found (all fixed on the integration branch unless marked)

**Integration gaps**
1. Uploaded videos never reached real AI: worker stopped after extraction; no Transcribe start; analysis only via mock.
2. No FastAPI implementation of `/analyze` or `/tutor/ask` (`docs/AI_INTEGRATION.md` described them for a teammate).
3. Worker container in CDK had no `BACKEND_CALLBACK_URL`/`INTERNAL_API_KEY`; callbacks would have failed. Its `EXTERNAL_AI_CONFIG` secret was unused.
4. Backend dispatched each job to **both** SQS and Step Functions when both were set (double processing).
5. Backend and AI service had no deployment target in CDK.

**Correctness**
6. `complete-upload` created a new job on every call (double click = two analyses).
7. Analysis retry on timeout would re-run a paid analysis.
8. Contract required a numeric `confidence`; Gemini has none, so any real output would have needed an invented number.
9. MKV accepted by browser and backend although nothing downstream supports it.
10. Mock Polly stored placeholder bytes and reported audio `ready`.
11. Retry in mock mode left the job queued forever; a retried job reused a failed Transcribe job name.
12. Job errors stored `External AI service responded with HTTP 422` instead of a user-safe reason.

**Player / accessibility** (found by the new browser E2E)
13. Description spoken twice when an audio file failed (both `error` and `play()` rejection fell back to speech).
14. After the learner paused and resumed, description audio never resumed and the queue stayed blocked.
15. Jumping to a cue's timestamp never played it.
16. Speech that never ends could leave the video paused forever (with the new pause strategy).
17. Workspace tabs had no `tabpanel`, `aria-controls` or arrow keys; tab named "AD Cues".
18. Toast text (4.25:1) and status badges (4.47:1) below WCAG AA contrast.
19. Progress bar showed hardcoded percentages.

**Security / config**
20. `INTERNAL_API_KEY` defaulted to `local-dev-internal-key` even in production; non-constant-time comparison.
21. Rate limiter keyed on the proxy IP behind a reverse proxy (no `trust proxy`).
22. Deleting a video left tutor conversations and raw Transcribe output.
23. `frontend/.env.example` could not be committed (`.env*` ignored).
24. `docker-compose.yml` mapped DynamoDB Local to 8000, the AI service's port.
25. Duplicate copies of all four JSON Schemas at `contracts/` root.

**Not fixed (reported)**
- The lesson service's `/lessons` routes call `PROFILE_URL` on every request (one extra backend hop per call) and keep practice state in memory (single worker only, as its deployment notes say).
- `ai/tests/test_whisper_asr.py` needs `numpy`, which only `requirements-live.txt` installs.
- `progressPercent` is still stored by the backend (fixed per stage); only the UI stopped presenting it as a percentage.

## 4. Final architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) and [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md). Files changed: `git diff --stat origin/main...integration/drishtiai-full-stack` (summarised in IMPLEMENTATION_STATUS.md).
