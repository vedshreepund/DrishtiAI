# Environment variables

Templates: `backend/.env.example`, `ai/.env.example`, `workers/video-worker/.env.example`, `frontend/.env.example`, and the root `.env.example` (Docker Compose). Never commit filled-in files; `.env` and `.env.*` are ignored except the examples.

Columns: **Req** = required (R), optional (O), required in production (P). **AWS** = how Profile A sets it.

## Backend (`backend/`)

| Variable | Req | Example | Purpose | AWS |
|---|---|---|---|---|
| `NODE_ENV` | R | `development` | `production` disables mock auth and enforces secrets | host-config |
| `APP_ENV` | O | `development` | Environment segment in S3 keys | host-config |
| `PORT` | O | `4000` | Listen port | host-config |
| `FRONTEND_URL`, `CORS_ORIGINS` | R | `http://localhost:3000` | CORS allowlist | CloudFront URL |
| `TRUST_PROXY_HOPS` | O | `0` | Reverse proxies in front (2 on the host) | host-config |
| `AUTH_MODE` | O | `mock` | `mock` (dev only) or `cognito` | `cognito` |
| `USE_MOCK_AWS` | O | `true` | In-memory S3/DynamoDB/Transcribe/Polly | `false` |
| `USE_MOCK_AI` | O | `true` | Fixture analysis and tutor (labelled) | `false` |
| `MOCK_AUTH_SECRET` | O | `replace-me` | JWT secret for mock auth | unused |
| `AWS_REGION` | R | `ap-south-1` | | host-config |
| `AWS_PROFILE` | O | `drishtiai` | Local credential profile (SDK chain) | not set (instance role) |
| `AWS_S3_BUCKET` | R* | `drishtiai-media-dev` | Media bucket | CDK output |
| `DYNAMODB_TABLE_NAME` | R* | `DrishtiAI-dev` | Table | CDK output |
| `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID` | R* | | Cognito | CDK output |
| `STEP_FUNCTIONS_STATE_MACHINE_ARN` | R* | | Dispatch path (preferred) | CDK output |
| `SQS_PROCESSING_QUEUE_URL`, `SQS_DLQ_URL` | O | | Dispatch path when no state machine | not set |
| `TRANSCRIBE_OUTPUT_PREFIX` | O | `transcribe-raw` | Raw Transcribe output prefix | default |
| `POLLY_DEFAULT_VOICE`, `POLLY_DEFAULT_ENGINE` | O | `Joanna`, `neural` | Speech | default |
| `AI_SERVICE_URL` | R** | `http://localhost:8000` | AI service | `http://127.0.0.1:8000` |
| `AI_SERVICE_API_KEY` | R**, secret | ≥ 32 chars in production | Sent as `X-API-Key` | Secrets Manager |
| `AI_SERVICE_TIMEOUT_MS` | O | `30000` | Tutor timeout | default |
| `AI_ANALYSIS_TIMEOUT_MS` | O | `900000` | Whole-video analysis timeout | default |
| `INTERNAL_API_KEY` | P, secret | ≥ 32 chars in production | Worker -> backend | Secrets Manager |
| `MAX_UPLOAD_SIZE_BYTES` | O | `524288000` | Upload size limit | default |
| `MAX_VIDEO_DURATION_SECONDS` | O | `900` | Duration limit | host-config |
| `PRESIGNED_URL_EXPIRES_IN`, `DOWNLOAD_URL_EXPIRES_IN` | O | `300`, `900` | Presigned URL lifetimes | default |
| `RATE_LIMIT_WINDOW_MS`, `RATE_LIMIT_MAX_REQUESTS` | O | `60000`, `120` | Rate limiting | default |
| `LOG_LEVEL` | O | `info` | | default |

\* when `USE_MOCK_AWS=false`. \** when `USE_MOCK_AI=false`. In production the backend refuses to start if `INTERNAL_API_KEY`, or (with real AI) `AI_SERVICE_URL`/`AI_SERVICE_API_KEY`, are missing or shorter than 32 characters.

## AI service (`ai/`)

| Variable | Req | Example | Purpose | AWS |
|---|---|---|---|---|
| `AI_SERVICE_API_KEY` | R, secret | | Internal routes refuse to serve without it (≥ 16 chars) | Secrets Manager |
| `GEMINI_API_KEY` | R for real AI, secret | | Gemini Developer API | Secrets Manager `gemini` |
| `DRISHTIAI_INTENT_MODEL` | R | `gemini-3.8-flash` | Default model for every role | Secrets Manager `gemini` |
| `DRISHTIAI_VIDEO_MODEL`, `DRISHTIAI_PDF_MODEL`, `DRISHTIAI_TUTOR_MODEL` | O | | Per-role override | not set |
| `YOUTUBE_API_KEY` | O, secret | | YouTube lessons only | Secrets Manager `gemini` |
| `DRISHTIAI_MODE` | O | `live` | `prepared` = offline fixtures for the lesson routes | `live` |
| `STORAGE_MODE` | O | `s3` | `backend-mock` for local mock AWS | `s3` |
| `AWS_REGION`, `AWS_S3_BUCKET` | R with `s3` | | | host-config |
| `BACKEND_INTERNAL_URL` | with `backend-mock` | `http://localhost:4000` | Where mock objects are read | not set |
| `PROFILE_URL` | R for lessons | `http://localhost:4000/api/users/me` | Token check for `/lessons` | host-config |
| `WEB_ORIGIN` | R for lessons | `http://localhost:3000` | CORS for `/lessons` | CloudFront URL |
| `LESSON_DB`, `LESSON_ROOT`, `ANALYSIS_ROOT` | O | | Persistent paths | `/data/...` (image defaults) |
| `MAX_VIDEO_DURATION_SECONDS`, `MAX_ANALYSIS_SECONDS`, `MAX_VIDEO_BYTES` | O | `900`, `900`, `524288000` | Limits | host-config / default |
| `MAX_MODEL_CALLS_PER_VIDEO`, `MAX_CONCURRENT_ANALYSES`, `ANALYSIS_QUEUE_WAIT_SECONDS` | O | `20`, `1`, `600` | Cost and load limits | default |
| `ANALYSIS_CACHE_DAYS` | O | `7` | Retention of cached results | default |

Pipeline tuning and test switches (`DRISHTIAI_MAX_*`, `DRISHTIAI_INTENT_THINKING`, `DRISHTIAI_LIVE`, …) are documented in `ai/.env.example`.

## Video worker (`workers/video-worker/`)

| Variable | Req | Example | Purpose | AWS |
|---|---|---|---|---|
| `APP_ENV`, `AWS_REGION`, `AWS_S3_BUCKET` | R | | Same values as the backend | task definition |
| `BACKEND_CALLBACK_URL` | R | `http://localhost:4000/api/internal` | Backend internal API | SSM `/drishtiai/<env>/backend-internal-url` |
| `INTERNAL_API_KEY` | R, secret | | Must equal the backend's | Secrets Manager |
| `WORKER_MODE` | O | `job` | `job` (`JOB_PAYLOAD` from Step Functions) or `sqs` | `job` |
| `SQS_PROCESSING_QUEUE_URL`, `SQS_POLL_WAIT_SECONDS` | sqs mode | | | set, unused |
| `MAX_VIDEO_DURATION_SECONDS` | O | `900` | | default |
| `WORKER_MAX_FRAMES`, `WORKER_SCENE_THRESHOLD`, `WORKER_FALLBACK_INTERVAL_SECONDS`, `WORKER_FRAME_WIDTH` | O | `60`, `0.28`, `15`, `1280` | Frame extraction | default |
| `WORKER_TRANSCRIPTION_TIMEOUT_SECONDS`, `WORKER_TRANSCRIPTION_POLL_SECONDS`, `WORKER_ANALYSIS_TIMEOUT_SECONDS` | O | `1800`, `10`, `1200` | Waiting on the backend | default |
| `FFMPEG_PATH`, `FFPROBE_PATH`, `WORKER_TEMP_DIR` | O | | | image defaults |

## Frontend (`frontend/`) — public, compiled into the browser bundle

| Variable | Example (local) | Profile A image |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:4000/api` | `/api` |
| `NEXT_PUBLIC_LESSON_API` | `http://localhost:8000` | empty (same origin) |

## Infrastructure (`infrastructure/cdk/`, CDK context or environment)

| Context | Env fallback | Default | Purpose |
|---|---|---|---|
| `env` | `APP_ENV` | `development` | Stack prefix; `production` enables retention and NAT |
| `frontendOrigin` | `FRONTEND_ORIGIN` | `http://localhost:3000` | CORS and app origin (deploy script sets it) |
| `backendImageTag`, `aiImageTag`, `frontendImageTag`, `workerImageTag` | `*_IMAGE_TAG` | `latest` | ECR tags (repositories use immutable tags, so pass the published tag) |
| `hostInstanceType` | `HOST_INSTANCE_TYPE` | `t3.small` | Use `t3.medium` if the host runs out of memory |
| `originVerify` | — | hash fallback | Random CloudFront origin header (deploy script) |
| `cloudFrontPrefixListId` | — | open to 0.0.0.0/0 + header check | CloudFront origin-facing prefix list (deploy script) |
| `CDK_DEFAULT_ACCOUNT`, `CDK_DEFAULT_REGION` | | | Target account and region |
