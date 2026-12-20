# DrishtiAI architecture

```mermaid
flowchart TB
    U[Learner / educator<br/>browser, keyboard, screen reader] -->|HTTPS| FE[Next.js frontend<br/>AWS Amplify Hosting]
    FE -->|HTTPS /api/*| CF[CloudFront]
    FE -->|presigned PUT/GET| S3[(S3 media bucket<br/>private, SSE)]
    FE -->|HTTPS /lessons*| CF
    subgraph Host[EC2 app host - Profile A]
      NG[nginx<br/>blocks /api/internal/*] --> BE[Express backend :4000]
      NG --> AI[AI service :8000<br/>FastAPI + ai/pipeline]
      BE -->|X-API-Key| AI
    end
    CF -->|origin header| NG
    BE --> DDB[(DynamoDB<br/>single table)]
    BE --> COG[Cognito]
    BE --> SFN[Step Functions]
    SFN --> W[Video worker<br/>Fargate task per job]
    W -->|X-Internal-API-Key<br/>private IP| BE
    W --> S3
    BE --> TR[Amazon Transcribe]
    BE --> PO[Amazon Polly]
    AI --> S3
    AI --> GM[Gemini API]
```

## Responsibilities

| Component | Code | Responsible for | Never does |
|---|---|---|---|
| Frontend | `frontend/` (Next.js 16, React 19) | Auth screens, upload (single and multipart PUT to S3), library, status polling, player with clock-driven description sync, transcript, tutor, preferences, lesson library | Call the AI service's internal routes; hold secrets |
| Express backend | `backend/` | Public API, Cognito/mock auth, ownership checks, presigned URLs, video/job/description/conversation records, dispatch, Transcribe, contract validation, Polly, tutor proxy | Run media processing or model calls in request handlers |
| Video worker | `workers/video-worker/` | Download, FFprobe, audio, thumbnail, frames, manifest; drives transcription and analysis through the backend's internal API | Talk to Transcribe, Polly or the AI service directly |
| AI service | `ai/server.py`, `ai/video_service/`, `ai/live_bridge.py` | Uploaded-video analysis and tutor (internal); PDF/YouTube lessons with automatic validation (public `/lessons*`, Express bearer token) | Write to DynamoDB; accept storage keys from browsers |
| AI pipeline | `ai/pipeline/` | Gemini adapters, gap detection, scheduling, knowledge graph, reasoning, learning | Know about HTTP, S3 or the web app |
| Contracts | `contracts/schemas` | JSON Schema for Express <-> AI service (analysis 1.1, tutor 1.0); mirrored in Zod and Pydantic | |

## Two content paths

1. **Uploaded video files** (main path): upload -> worker -> Transcribe -> AI service `/analyze` -> Polly -> player. Fully automated; descriptions labelled "automatic".
2. **PDF worksheets and public YouTube links** ("lessons", from `develop`): the frontend calls the AI service's `/lessons*` routes directly with the Express token; the service validates evidence, publishes a scoped graph and opens the lesson for its owner. The tutor checks its citations against that graph.

Both use the same pipeline package. The YouTube lesson path uses the pipeline's original YouTube observer; uploads use the same observer with the clip attached from the Gemini Files API.

## Processing status

Job states: `queued` -> `processing` -> `transcribing` -> `analyzing` -> `synthesizing` -> `completed` | `failed`. Stages and their meaning: [VIDEO_PROCESSING.md](VIDEO_PROCESSING.md). The UI shows the stage as "Step n of 7"; the stored `progressPercent` is a fixed per-stage marker and is no longer displayed as a percentage.

## Data

DynamoDB single table ([DATABASE.md](DATABASE.md)); media, transcripts, manifests and MP3s in S3 under `uploads/{env}/{userId}/{videoId}/` and `processed/{env}/{userId}/{videoId}/`. The AI service keeps a short-lived result cache and the lesson database on its `/data` volume.

## Deployment profiles

- **Profile A (implemented, recommended first):** one EC2 host + CloudFront + Fargate tasks on demand + Amplify. See [AWS_DEPLOYMENT_GUIDE.md](AWS_DEPLOYMENT_GUIDE.md).
- **Profile B (documented, not implemented):** ECS services for backend and AI service behind an internal/external ALB in private subnets with a NAT gateway, SQS-driven always-on workers, WAF, multi-AZ. See the guide's Profile B section.
