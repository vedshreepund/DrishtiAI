# DrishtiAI — Learn without limitations

DrishtiAI makes educational videos accessible to blind and visually impaired learners. A learner uploads a lecture; DrishtiAI transcribes it, finds what is shown on screen but not said aloud (equations, graphs, diagrams, slides), writes short timestamped audio descriptions, voices them, and plays them in sync with the video. A tutor answers questions about the moment being watched. Learners can also upload PDFs or submit public YouTube links for AI-generated descriptions, source-grounded tutoring and practice.

This repository combines the application (`develop`) with the AI pipeline (`pipeline`/`main`) on one branch with both histories intact.

## How it fits together

```
Browser ── Next.js ──► Express API ──► S3 · DynamoDB · Cognito · Transcribe · Polly
                         │   ▲
            Step Functions   │ internal API
                         ▼   │
                   video worker (FFmpeg)
                         │
Express ── X-API-Key ──► AI service (FastAPI) ──► ai/pipeline ──► Gemini
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

| Folder | What |
|---|---|
| `frontend/` | Next.js 16, React 19, Tailwind 4: upload, library, accessible player with synced descriptions, transcript, tutor, PDF and YouTube lessons |
| `backend/` | Express 5 + TypeScript: auth, ownership, uploads, jobs, Transcribe, Polly, AI contract validation |
| `workers/video-worker/` | FFmpeg/FFprobe worker run per job by Step Functions on Fargate |
| `ai/` | `pipeline/` (Gemini-based AI library with its full history), `video_service/` (uploaded-video analysis + tutor), `server.py` (all AI HTTP routes) |
| `contracts/` | JSON Schemas for Express ↔ AI service (analysis 1.1, tutor 1.0) |
| `infrastructure/cdk/` | AWS CDK: network, storage, database, auth, processing, app host |
| `scripts/` | `aws/` publish + deploy (bash and PowerShell), `e2e/` test video and AI test double |
| `tests/integration/` | API end-to-end and failure scripts |

## Quick start (no AWS account, no API key)

```bash
npm ci --prefix backend && npm ci --prefix frontend
cp backend/.env.example backend/.env && cp frontend/.env.example frontend/.env.local
npm --prefix backend run dev        # http://localhost:4000/api/health
npm --prefix frontend run dev       # http://localhost:3000
```

This mode uses mock auth, in-memory storage and labelled fixture descriptions ("Test data, not real AI output"). To run real AI analysis locally, start the AI service with a Gemini key: [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md). Or `docker compose up --build`.

## Tests

```bash
npm --prefix backend test && npm --prefix workers/video-worker test
npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend run test:unit
cd ai && pip install -r requirements-live.txt -r requirements-service.txt && python -m unittest discover -s tests
```

Full-stack end-to-end tests (real pipeline, Gemini test double): [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md#end-to-end-test-no-keys-no-aws). Latest results: [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Deploy to AWS

`scripts/aws/publish-images.ps1` then `scripts/aws/deploy.ps1 -Tag <tag>`: one EC2 host behind CloudFront plus per-video Fargate tasks, about $24 a month idle. Step by step, costs and cleanup: [docs/AWS_DEPLOYMENT_GUIDE.md](docs/AWS_DEPLOYMENT_GUIDE.md).

## Documentation

| | |
|---|---|
| [INTEGRATION_AUDIT](docs/INTEGRATION_AUDIT.md) | What each branch contained and what was fixed |
| [ARCHITECTURE](docs/ARCHITECTURE.md), [ARCHITECTURE_DECISIONS](docs/ARCHITECTURE_DECISIONS.md) | Design and why |
| [AI_PIPELINE](docs/AI_PIPELINE.md), [VIDEO_PROCESSING](docs/VIDEO_PROCESSING.md) | How a video becomes descriptions |
| [API_REFERENCE](docs/API_REFERENCE.md), [PIPELINE_LIBRARY_REFERENCE](docs/PIPELINE_LIBRARY_REFERENCE.md), [DATABASE](docs/DATABASE.md) | Interfaces and data |
| [LOCAL_DEVELOPMENT](docs/LOCAL_DEVELOPMENT.md), [ENVIRONMENT_VARIABLES](docs/ENVIRONMENT_VARIABLES.md) | Running it |
| [AWS_DEPLOYMENT_GUIDE](docs/AWS_DEPLOYMENT_GUIDE.md), [LESSON_DEPLOYMENT](docs/LESSON_DEPLOYMENT.md), [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) | Operating it |
| [SECURITY](docs/SECURITY.md), [TEST_REPORT](docs/TEST_REPORT.md), [IMPLEMENTATION_STATUS](docs/IMPLEMENTATION_STATUS.md) | Assurance and status |
| `ai/docs/` | Pipeline design, phase reports and live evaluation evidence |
