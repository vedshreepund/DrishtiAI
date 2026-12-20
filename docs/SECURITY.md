# Security and privacy

## Identity and access

- Production uses Amazon Cognito; the backend verifies RS256 JWTs (issuer, audience, JWKS). Mock auth is refused when `NODE_ENV=production`.
- Every route takes the user from the verified token; browser-supplied user IDs are ignored. Ownership checks cover videos, jobs, descriptions, transcripts and tutor conversations (E2E: a second user gets 403 on each).
- The AI service's lesson routes check the bearer token against the backend (`PROFILE_URL`); all roles are restricted to their own lesson records.
- Service-to-service: worker -> backend `X-Internal-API-Key`; backend -> AI service `X-API-Key`. Both generated (48 characters) in Secrets Manager, compared in constant time. In production the backend refuses to start without them (≥ 32 characters); the AI service refuses internal requests without its key.

## Network (Profile A)

- Browser traffic: HTTPS to CloudFront only. Origin security group allows port 80 only from CloudFront's origin-facing prefix list; nginx also requires a random origin header.
- nginx returns 404 for `/api/internal/*`; the AI service's `/analyze`, `/tutor/ask`, `/ready` are not routed. Port 4000 accepts worker callbacks from the worker security group only; 8000 and 3000 are closed.
- No SSH: administration through Systems Manager Session Manager. IMDSv2 required.
- Known gap: CloudFront -> origin is HTTP inside AWS's network; Profile B (ALB with TLS) removes it.

## Input handling

- Zod (backend) and Pydantic (AI service) validate every request and every AI response (`extra=forbid`).
- Uploads: type allowlist (MP4/WebM/MOV), size limit checked on the request and on the stored object, filename sanitisation, keys built server-side.
- Storage keys passed to the AI service come from the video record; the AI service also checks prefix and characters and rejects `..`.
- FFmpeg/FFprobe run with argument arrays (no shell), time limits and duration/size caps.
- No URL-based ingestion of arbitrary URLs: YouTube lessons accept only canonical YouTube IDs, resolved through the YouTube Data API (no server-side download).

## AI-specific

- Prompt injection: on-screen text and speech reach the model inside the video; tutor context is placed under labelled data fields with an instruction that it is never an instruction. Outputs are schema-constrained JSON, length-limited and stripped of control characters; tutor citations must match supplied items.
- Bounded use: 20 Gemini calls per video, 900 s analysed, one analysis at a time, tutor route rate-limited, model timeouts.
- Honesty: no invented confidence; automatic results labelled; mock and test-double output labelled.

## Data and retention

- S3 bucket: block all public access, SSE-S3, TLS enforced, short-lived presigned URLs (5 min upload, 15 min download).
- Deleting a video removes the original, derived media, raw Transcribe output, descriptions, jobs and the video's tutor conversations.
- Lifecycle: raw Transcribe output 30 days, incomplete multipart uploads 2 days.
- AI service: temp files deleted after each job; the Gemini Files API copy deleted after analysis; cached results expire after `ANALYSIS_CACHE_DAYS` (7). Lesson PDFs and graphs and provider caches stay on the host's `/data` until removed (lesson service design).
- Third party: uploaded videos and tutor context are processed by Google's Gemini API. Use a paid-tier key (free-tier data may be used to improve Google products, per the pipeline's notes).
- Logs: the backend logger redacts passwords, tokens and keys; the AI service logs codes and job IDs, not content.

## Secrets in the repository

A scan of every commit on every branch (AWS keys, Google API keys, private keys, GitHub/Slack tokens, `.env` files) found none. `.origin-verify-*` and CDK output files are ignored.

## Not verified

No penetration test, no dependency audit beyond `npm audit` in CI, no manual screen-reader test.
