# Independent PDF and YouTube lessons

Implemented on `fix/redeployment`. The local AI and frontend services were rebuilt and restarted. The existing backend and persistent volume stayed in place. Open [PDF & YouTube Lessons](http://localhost:3000/dashboard/lessons) with the submitting account to trigger the upgrade.

## What changed

- The FastAPI lesson table previously used a signer column to gate reads. A role check let educators and admins list and preview other users’ lessons, including future video content. The same check restricted PDF downloads, tutor requests, practice and grading. The role override, candidate preview, decision payload, approval route and second analysis pass are removed. Every route selects the authenticated owner. Express still authenticates the profile and retains general account roles.
- PDF OCR and visual claims, video observations and optional gap narration previously depended on reviewer adapters. The file queue, HTML interface, CLI, decision imports and version-based rebuilds are gone. The live runners and regression fixtures use the same automatic path.
- The frontend no longer has a separate role-specific mode. The dashboard links to the lesson library. Upload, processing, ready and error announcements, keyboard selection, narration, tutoring, practice and grading use the owner’s lesson directly. Uploaded video descriptions retain their model attribution and estimated timing notice.
- The service uses LESSON_ROOT for graph and cache storage. The Docker path stays /data/review and native runs use review_data so existing volumes and build-context exclusions remain valid. Custom installations should map their previous graph directory to LESSON_ROOT. No new service or flag is needed.

## Lifecycle and validation

1. The authenticated client sends one PDF or public YouTube URL. The service checks the input and deduplicates it by owner, mode and source digest.
2. The request stays open during analysis. The browser uses the existing streamed JSON response with periodic whitespace for CloudFront. Processing is transient. A failed new submission returns an error without adding a library row.
3. PDFium supplies geometry and native text. Gemini reads OCR regions and visuals. The pipeline checks coordinates, table structure, units, series, diagram links and conflicting readings. For YouTube it validates metadata and permission, aligns observations, filters uncertainty and relevance, and limits answers to completed evidence at the playback position.
4. The graph store checks references, accepted evidence, contradictions, temporal bounds, navigation and indexing. The web service requires complete coverage, usable evidence and indexed content before activating a revision. It refuses incomplete PDF extraction and empty timelines. The library stores ready only after checking the committed graph against the manifest.
5. The owner can immediately open a lesson, listen, ask questions with citations and practise. AI-generated descriptions can be wrong. Automatic validation checks structure and support and does not certify factual accuracy.

## Existing data

The service adds a nullable status column to legacy SQLite tables. On first owner access it verifies the stored manifest, immutable revision and PDF source hash. Complete graphs are reused. Withheld evidence is rebuilt from cached source readings without Gemini inference. YouTube replay still checks current metadata. Missing caches, rejected conflicts, incomplete builds and malformed records fail closed. A failed migration leaves the original row intact for a later retry. Successful upgrades save the new manifest and status atomically. Subsequent reads skip the migration.

A network-disabled container tested the actual local two-page PDF using a temporary copy of the read-only Docker volume. The earlier parser treated separate table sections as conflicting headers. The updated parser checks section spacing, label and header alignment and keeps each section’s column relationships separate. The copy reached 100% structural coverage from 93.62%, retained both pages and all three visuals, and returned identical results on the second read. This measures coverage, not accuracy. The original record upgrades on the owner’s next library access.

Legacy signer columns, graph revisions, original documents, cache files and historical decision records remain intact. The service does not consult old decision files. The graph database retains existing evidence state and provenance column names for compatibility. New live visual states are automatic or unclear. Historical verified values and uploaded-video provenance enums remain readable. Earlier evaluation reports and archived evidence describe the historical system. CDK deployment approvals and general account roles remain unrelated to lesson access.

## Verification

| Check | Result |
| --- | --- |
| AI unit and integration discovery, including FFmpeg and FFprobe | 301 passed, 0 skipped |
| Backend | 14 passed |
| Frontend unit | 6 passed |
| Video worker | 6 passed |
| Playwright Chrome | 5 passed, including keyboard lesson submission and the accessible uploaded-video journey |
| Full-stack Node scripts | Both upload-to-descriptions and failure-scenarios passed |
| Separate tests_live discovery | 9 opt-in tests skipped with live and private cache suites disabled |
| Frontend production build, typecheck, ESLint | Passed |
| CDK TypeScript and offline synthesis | Passed, assembly manifest produced |
| Docker Compose configuration | Passed |
| Docker images | AI, backend, frontend with same-origin CloudFront arguments, video worker, local Compose AI and frontend all inspected as linux/amd64 |
| Local HTTP GET checks after restart | Frontend lesson route, AI health and backend health returned 200. Unauthenticated library returned 401. |

332 passing automated tests plus two passing integration scripts. The browser and full-stack tests used isolated ports, temporary storage, mock authentication and AWS, scripted Gemini responses and real local media processing. The lesson browser test intercepted HTTP responses. The AI tests exercised the live graph algorithms with controlled adapters. The offline PDF migration used real cached readings. No new Gemini inference, live YouTube API call, AWS deployment, live CloudFront request, ECR push or Git push was performed.

The existing EC2 AppHost, CloudFront routing, proxy keepalive, origin restrictions, systemd and SSM safeguards, backup layout, worker callbacks and S3 handling remain compatible by code inspection and offline checks. Live provider behavior and production throughput remain unverified. Full 30-minute YouTube coverage can use up to 33 overlapping clip requests within the existing 40-call provider limit. Long clips can cost more and may exceed the browser’s ten-minute request timeout. Check the library before resubmitting. A service restart clears in-memory practice and follow-up context. Saved lessons persist.

## Local PowerShell

Run from the same Compose project directory. These commands rebuild only the two services that implement the lesson change and preserve the running backend and named volume.

```powershell
Set-Location C:\Users\pundv\DrishtiAI
$env:DOCKER_DEFAULT_PLATFORM = 'linux/amd64'
docker compose config --quiet
if ($LASTEXITCODE) { throw 'Invalid Compose configuration' }
docker compose build ai frontend
if ($LASTEXITCODE) { throw 'Build failed' }
docker compose up -d --no-deps --no-build ai frontend
if ($LASTEXITCODE) { throw 'Restart failed' }
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

For a cold start use `docker compose up -d --build backend ai frontend` instead of the two-service build and restart. Keep the existing private environment file. The uploaded-video mock switch is independent of live lesson credentials. Real lesson processing needs a valid Gemini key and models, and YouTube needs its metadata key.

## File inventory

The list covers this task. Pre-existing deployment edits are excluded. Changes in shared files were preserved, including the existing untracked redeployment checklist.

### Modified (86)

- `README.md`
- `ai/.env.example`
- `ai/Dockerfile`
- `ai/README.md`
- `ai/docs/API_REFERENCE.md`
- `ai/docs/ARCHITECTURE.md`
- `ai/docs/DATA_CONTRACTS.md`
- `ai/docs/DECISIONS.md`
- `ai/docs/FUNCTION_REGISTRY.md`
- `ai/docs/IMPLEMENTATION_STATUS.md`
- `ai/docs/INTEGRATION_GUIDE.md`
- `ai/docs/TESTING.md`
- `ai/docs/implementation/phase_05R_live_pdf.md`
- `ai/docs/implementation/phase_06R_live_youtube.md`
- `ai/docs/implementation/phase_07R_live_learning.md`
- `ai/docs/implementation/phase_09_handoff.md`
- `ai/live_bridge.py`
- `ai/pipeline/__init__.py`
- `ai/pipeline/adapters/gemini_pauses.py`
- `ai/pipeline/adapters/gemini_tts.py`
- `ai/pipeline/adapters/gemini_video.py`
- `ai/pipeline/adapters/gemini_vision.py`
- `ai/pipeline/contracts.py`
- `ai/pipeline/graph/fixtures.py`
- `ai/pipeline/graph/integrity.py`
- `ai/pipeline/graph/schema.py`
- `ai/pipeline/graph/search.py`
- `ai/pipeline/graph/store.py`
- `ai/pipeline/learning/__init__.py`
- `ai/pipeline/learning/contracts.py`
- `ai/pipeline/learning/engine.py`
- `ai/pipeline/learning/practice.py`
- `ai/pipeline/live/pdf.py`
- `ai/pipeline/live/video.py`
- `ai/pipeline/live/video_graph.py`
- `ai/pipeline/live/video_records.py`
- `ai/pipeline/reasoning/grounding.py`
- `ai/pipeline/reasoning/plans.py`
- `ai/pipeline/reasoning/resolution.py`
- `ai/pipeline/reasoning/rules.py`
- `ai/scripts/live_pdf.py`
- `ai/scripts/live_video.py`
- `ai/server.py`
- `ai/tests/test_api.py`
- `ai/tests/test_gemini_video.py`
- `ai/tests/test_gemini_vision.py`
- `ai/tests/test_graph_claims.py`
- `ai/tests/test_graph_evidence.py`
- `ai/tests/test_graph_integrity.py`
- `ai/tests/test_graph_publication.py`
- `ai/tests/test_graph_reads.py`
- `ai/tests/test_learning.py`
- `ai/tests/test_live_pdf.py`
- `ai/tests/test_live_sources.py`
- `ai/tests/test_live_video.py`
- `ai/tests/test_live_video_units.py`
- `ai/tests/test_pdf_graph_naming.py`
- `ai/tests/test_reasoning_engine.py`
- `ai/tests/test_reasoning_grounding.py`
- `ai/tests/test_video_gaps.py`
- `ai/tests_live/test_live_pdf_questions.py`
- `ai/tests_live/test_live_video_questions.py`
- `ai/tests_live/test_reviewed_graph_regression.py`
- `ai/tests_live/test_reviewed_learning.py`
- `ai/video_service/uploaded_video.py`
- `backend/src/types/domain.ts`
- `contracts/schemas/video-analysis-output.schema.json`
- `docs/AI_PIPELINE.md`
- `docs/API_REFERENCE.md`
- `docs/ARCHITECTURE.md`
- `docs/ARCHITECTURE_DECISIONS.md`
- `docs/ENVIRONMENT_VARIABLES.md`
- `docs/IMPLEMENTATION_STATUS.md`
- `docs/INTEGRATION_AUDIT.md`
- `docs/LESSON_DEPLOYMENT.md`
- `docs/PIPELINE_LIBRARY_REFERENCE.md`
- `docs/REDEPLOYMENT_CHECKS.md`
- `docs/SECURITY.md`
- `docs/TEST_REPORT.md`
- `frontend/playwright.config.ts`
- `frontend/src/app/dashboard/lessons/page.tsx`
- `frontend/src/app/dashboard/upload/page.tsx`
- `frontend/src/app/dashboard/videos/[videoId]/page.tsx`
- `frontend/src/components/dashboard/dashboard-shell.tsx`
- `frontend/tests/e2e/full-journey.spec.ts`
- `frontend/tests/e2e/lessons.spec.ts`

### Removed (4)

- `ai/pipeline/review/__init__.py`
- `ai/pipeline/review/__main__.py`
- `ai/pipeline/review/html.py`
- `ai/pipeline/review/queue.py`

### Created (1)

- `docs/INDEPENDENT_LESSONS.md`

