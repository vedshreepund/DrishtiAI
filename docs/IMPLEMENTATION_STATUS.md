# Implementation status

Branch `integration/drishtiai-full-stack` (base `origin/main`, contains `origin/pipeline` and `origin/develop`). Last updated 20 December 2026. Use this file to resume work.

## Feature matrix

| # | Feature | Implementation | Tests | Real external services used in tests | Remaining |
|---|---|---|---|---|---|
| 1 | Website, landing, auth screens | done (develop) | Playwright public routes | no | — |
| 2 | Register / login / verify / reset | done (Cognito + mock) | backend tests, browser E2E (mock) | no | verify with Cognito |
| 3 | Upload (presigned, multipart), stored-size check, idempotent completion | done | API E2E (mock S3) | no | multipart and real S3 untested |
| 4 | Secure storage | done (private SSE bucket, presigned URLs) | — | no | deploy |
| 5 | Automatic processing trigger | done (Step Functions per job, single dispatch path) | unit | no | deploy |
| 6 | Audio, frames, metadata | done (worker) | worker unit tests | no | run in AWS |
| 7 | Timestamped transcript | done (Transcribe via backend; worker polls) | unit; mock transcript in E2E | no | run in AWS |
| 8 | Visual analysis with the existing pipeline | done (`ai/video_service`, pipeline unchanged) | 19 service tests, API + browser E2E with Gemini test double | no | **run with a real Gemini key** |
| 9 | Gaps vs narration | done (pipeline `classify_gap` + transcript) | unit + E2E | no | quality check on real lectures |
| 10 | Description generation | done | unit + E2E | no | as above |
| 11 | Speech audio | done (Polly; browser speech fallback) | unit; browser fallback in E2E | no | Polly in AWS |
| 12 | Real processing status | done (stage steps, user-safe errors) | E2E | no | — |
| 13 | Synchronised playback | done (clock-driven, pause policy, seek/replay fixes) | unit + browser E2E | no | real Polly audio |
| 14 | Transcripts and descriptions in UI | done | browser E2E | no | — |
| 15 | AI tutor (uploaded videos) | done (`/tutor/ask`, grounded, cited) | unit + E2E with test double | no | real Gemini |
| 15b | PDF / YouTube lessons with automatic validation | done (develop + pipeline) | `ai/tests/test_api.py`, lesson Playwright test | no | real Gemini + YouTube key |
| 16 | Manage videos and preferences, delete with derived data | done | API E2E | no | — |
| 17 | Keyboard and assistive tech | improved (tabs, contrast, labels) | axe 0 violations on dashboard and workspace | — | manual screen-reader test |
| — | Docker / Compose | done | config validated | — | build images (needs Docker Hub) |
| — | AWS CDK Profile A | done | synth | — | first deployment |
| — | CI/CD | done (no paid calls; manual deploy) | YAML parsed | — | first GitHub run |

## Working and verified
Merged history; all unit suites; typechecks, lint, builds, CDK synth; API, failure and browser E2E with the Gemini test double; accessibility scans.

## Implemented but externally unverified
Gemini Files-API analysis and tutor; Transcribe start/poll endpoint; Polly; Cognito; S3 presigned/multipart; Step Functions -> Fargate worker -> backend callbacks over the private network; EC2 host bootstrap, nginx routing, CloudFront; deploy and publish scripts (bash syntax only, PowerShell not run); GitHub Actions.

## Partially implemented
- Profile B (production) is documented, not coded.
- `progressPercent` still stored per stage (UI no longer shows it as a percentage).
- Lesson submissions longer than CloudFront's 60 s origin timeout fail on the hosted profile.

## Blocked (needs you)
AWS account/profile, Gemini API key (and YouTube key for lessons), approval to deploy billable resources, approval to push/merge.

## Optional future work
Gemini `media_resolution` low to cut cost after an accuracy check; educator review of automatic descriptions for uploads; Profile B; self-hosted fonts for offline builds; Polly speech marks for exact durations.

## Changes on this branch (vs `origin/main`)
See `git log --oneline origin/main..integration/drishtiai-full-stack` and `git diff --stat origin/develop...` for the integration work. Main new code: `ai/video_service/`, `ai/Dockerfile`, `scripts/e2e/`, `scripts/aws/`, `tests/integration/`, `frontend/tests/e2e/full-journey.spec.ts`, `frontend/src/lib/processing-stages.ts`, `infrastructure/cdk/lib/app-host-stack.ts`, and the docs in this folder.
