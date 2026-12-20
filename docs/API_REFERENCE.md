# DrishtiAI — API reference

Three HTTP surfaces: the public Express API (below), the internal Express routes used by the worker, and the AI service. The pipeline's Python library is documented in [PIPELINE_LIBRARY_REFERENCE.md](PIPELINE_LIBRARY_REFERENCE.md).

Base URL: `http://localhost:4000/api` | Interactive OpenAPI spec: `/api/docs` & `/api/docs.json`

All success responses use the envelope:
```json
{ "success": true, "data": {}, "message": "Operation successful" }
```

All error responses use:
```json
{ "success": false, "error": { "code": "ERROR_CODE", "message": "Human readable message" }, "message": "..." }
```

## Endpoints

### System
- `GET /api/health` — Liveness & active runtime modes (`auth`, `aws`, `aiService`).

### Auth (`/api/auth`)
- `POST /api/auth/register` — Register account (`name`, `email`, `password`).
- `POST /api/auth/login` — Authenticate and receive `accessToken`, `idToken`, `refreshToken`, `user`.
- `POST /api/auth/refresh` — Refresh tokens.
- `POST /api/auth/logout` *(Auth)* — Sign out (global sign-out in Cognito mode).
- `POST /api/auth/verify-email` — Confirm email code.
- `POST /api/auth/resend-code` — Resend verification code.
- `POST /api/auth/forgot-password` — Trigger password reset code.
- `POST /api/auth/reset-password` — Confirm reset code and update password.

### Videos (`/api/videos`, Auth Required)
- `POST /api/videos/upload-url` — Generate presigned S3 PUT URL (`<= 500 MB`; MP4, WebM or MOV).
- `POST /api/videos/multipart/initiate` — Initiate multipart upload for large videos.
- `POST /api/videos/:videoId/multipart/part-url` — Sign multipart chunk URL.
- `POST /api/videos/:videoId/multipart/complete` — Assemble parts, verify, and queue processing.
- `POST /api/videos/:videoId/multipart/abort` — Abort multipart upload and clean up record.
- `POST /api/videos/:videoId/complete-upload` — Verify the stored object (`HeadObject`, real size checked again), create the job and dispatch it. Idempotent: a repeated call returns the existing job.
- `POST /api/videos` — Register an existing user-namespaced video object.
- `GET /api/videos` — List user's videos with `search`, `status`, `sortBy`, `sortOrder`, `limit`, `cursor`, plus real calculated `analytics`.
- `GET /api/videos/:videoId` — Video details with signed playback/thumbnail URLs and latest job.
- `DELETE /api/videos/:videoId` — Deletes the original, derived media, raw Transcribe output, descriptions, jobs, tutor conversations about the video and the record.
- `GET /api/videos/:videoId/status` — Current video status and job (`currentStage`, `errorCode`, user-safe `errorMessage`).
- `GET /api/videos/:videoId/descriptions` — Accepted audio descriptions with signed Polly MP3 URLs.
- `GET /api/videos/:videoId/transcript` — Normalized timestamped transcript JSON from S3.

### Jobs (`/api/jobs`, Auth Required)
- `GET /api/jobs/:jobId` — Retrieve full job record (ownership enforced).
- `GET /api/jobs/:jobId/status` — Stage (the stored `progressPercent` is a fixed marker per stage, not a measurement).
- `POST /api/jobs/:jobId/retry` — Re-queue a failed job (max 5 retries).

### Tutor Integration Proxy (`/api/tutor`, Auth Required)
- `POST /api/tutor/ask` — Validates question & timestamp, retrieves nearby transcript/description context, forwards to external FastAPI `/tutor/ask`, validates response, persists conversation.
- `GET /api/tutor/conversations` — List user's conversations (optional `?videoId=`).
- `GET /api/tutor/conversations/:conversationId` — Retrieve full conversation messages.
- `DELETE /api/tutor/conversations/:conversationId` — Delete conversation.

### Users (`/api/users`, Auth Required)
- `GET /api/users/me` — Fetch profile.
- `PATCH /api/users/me` — Update display name.
- `GET /api/users/me/preferences` — Fetch accessibility/AD preferences & supported Polly voices.
- `PATCH /api/users/me/preferences` — Update preferences.

### Internal routes (`/api/internal`, header `X-Internal-API-Key`; blocked by nginx on the public host)
- `POST /api/internal/pipeline/progress` — Worker stage callback.
- `POST /api/internal/pipeline/transcription` — `{jobId, audioObjectKey?}`. Starts Transcribe once, then reports `IN_PROGRESS` / `COMPLETED` (+ `transcriptObjectKey`) / `FAILED`. Without audio, stores an empty transcript. The audio key must be under the job's own `processed/` prefix.
- `POST /api/internal/pipeline/analyze-and-synthesize` — Manifest (contract 1.1). The source video key is taken from the video record, not the body. Calls the AI service, validates, saves descriptions, runs Polly. A completed job is not processed again.
- `PUT /api/internal/mock-upload/:objectKey`, `GET /api/internal/mock-object/:objectKey` — mock AWS mode only; disabled when `USE_MOCK_AWS=false` or `NODE_ENV=production`.

### Job error codes (`errorCode` on the job)
`VIDEO_UNREADABLE`, `VIDEO_NO_VIDEO_STREAM`, `VIDEO_UNSUPPORTED_FORMAT`, `VIDEO_TOO_LONG`, `VIDEO_TOO_LARGE`, `TRANSCRIPTION_FAILED`, `AI_PROVIDER_ERROR`, `AI_INVALID_OUTPUT`, `AI_NOT_CONFIGURED`, `AI_BUSY`, `AI_SERVICE_TIMEOUT`, `AI_CONTRACT_VIOLATION`, `WORKER_PROCESSING_ERROR`. Messages are safe to show to users.

## AI service (`ai/server.py`)

### Internal (header `X-API-Key: $AI_SERVICE_API_KEY`, optional `X-Contract-Version`, `X-Request-Id`)
- `GET /ready` — readiness checks (ffprobe, model configured, key configured, storage) without values.
- `POST /analyze` — `contracts/schemas/video-analysis-input.schema.json` (1.1) -> `video-analysis-output.schema.json` (1.1). Cached by `jobId`.
- `POST /tutor/ask` — `tutor-request.schema.json` (1.0) -> `tutor-response.schema.json` (1.0).
- Errors: `{"error": {"code", "message", "retryable"}, "requestId"}` with 401, 409 (contract version), 422 (bad input or unusable video), 502 (provider), 503 (not configured, busy, storage).

### Public lesson routes (header `Authorization: Bearer <Express token>`)
`GET /health`, `GET|POST /lessons`, `GET /lessons/{id}?ms=`, `GET /lessons/{id}/pdf`, `POST /lessons/{id}/tutor`. Send one multipart field, `file` or `url`. Success returns `{id,status:"ready"}`. With `?stream=true`, read the entire JSON body and check for `detail` even on HTTP 200. List entries have `id`, `title` and `status` (ready or failed). Only the owner can list, read, download or tutor. The manifest includes `provenance` (ai-generated or fixture). See `ai/README.md` and [LESSON_DEPLOYMENT.md](LESSON_DEPLOYMENT.md).
