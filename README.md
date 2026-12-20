<div align="center">

<img src="docs/screenshots/logo.png" alt="DrishtiAI logo: a white eye on an indigo-to-cyan rounded square" width="120">

# DrishtiAI

**Learn without limitations: educational video and worksheets that blind and low-vision learners can follow, question and practise.**

[Live app](#live-deployment) · [Demo video](#demo) · [Run it locally](#running-it)

</div>

---

<a id="demo"></a>

<p align="center">
  <a href="https://youtu.be/REPLACE_WITH_DEMO_ID">
    <img src="docs/screenshots/landing.png" alt="DrishtiAI home page: Learn without limitations" width="820">
  </a>
  <br><em>The DrishtiAI home page. Click for the demo video.</em>
</p>
</p>

## The lecture says "as you can see here"

Most of what a teacher writes on the board is never said aloud. The narration says "this term cancels", "the curve dips here" or "read the second line". The meaning is in the equation, the graph or the slide. A sighted student glances at the screen. A blind student hears only the pointer words and loses the thread.

> A screen reader can read a page. It cannot read the whiteboard inside a video.

DrishtiAI watches the video for the learner. It notices what appears on screen but is not spoken, writes a short description, speaks it in a natural pause, and lets the learner ask about the exact moment they are on.

<p align="center">
  <img src="docs/screenshots/lesson-youtube.png" alt="YouTube lesson playing a binary search tree video with a timed audio description below it" width="820">
  <br><em>Live on the deployed app: at 0:10 the binary search tree on screen (root 7, then 4 and 11, and so on) is described. The tree is never read out by the speaker.</em>
</p>
</p>

## Why existing tools fall short

| What exists | Why it isn't enough |
|---|---|
| Captions and transcripts | They repeat what is said. The missing part is what is shown. |
| Human audio description | High quality, but slow and costly. Almost no lecture video gets it. |
| Generic "describe this image" AI | It describes everything, all the time. A learner needs only what the speech leaves out, timed so it doesn't talk over the teacher. |
| Screen readers on PDFs | Equations, graphs and diagrams in a worksheet come out as nothing, or as noise. |

## What DrishtiAI does

DrishtiAI has two ways in: **uploaded videos** and **lessons** built from a PDF worksheet or a public YouTube link. Both run through the same AI pipeline in [`ai/pipeline`](ai/pipeline).

### 1. Upload a lecture, get it described

A learner or teacher uploads an MP4, MOV or WebM file, up to 500 MB and 15 minutes long. Large files go straight to S3 in parts. A worker extracts audio, frames and a thumbnail. Amazon Transcribe produces the transcript. The AI service then sends the video to Gemini in one-minute windows, aligns what it observed and keeps only what is **visible but not already said**: a fact that the transcript reads out word for word counts as explained. Each description is placed in a real silence in the speech and voiced with Amazon Polly.

The library shows each video's progress as "Step *n* of 7": queued, processing, transcribing, analysing, synthesising, done.

<p align="center">
  <img src="docs/screenshots/upload.png" alt="Upload page with drag-and-drop area, title, topic and language fields" width="820">
  <br><em>Upload an MP4, WebM or MOV lecture (up to 500 MB). Files over 25 MB are uploaded in parts, directly to encrypted S3.</em>
</p>

<p align="center">
  <img src="docs/screenshots/dashboard.png" alt="Dashboard with video counts, processing breakdown and recent videos" width="820">
  <br><em>The dashboard tracks every video: total, completed, processing, failed, and the descriptions produced.</em>
</p>
</p>

### 2. Watch with descriptions in sync

The player is driven by the video clock, so descriptions start and stop with the lesson: when you seek, they follow. Descriptions are labelled **automatic** when no teacher has checked them. Everything can be done from the keyboard and is announced to screen readers.

### 3. Ask about the moment you're on

The tutor knows where you are in the video. Ask "what's on the board?" or "why did that term disappear?" and it answers from what was on screen and said around that timestamp, not from the whole lecture at once. Answers can be read aloud.

<p align="center">
  <img src="docs/screenshots/tutor.png" alt="Tutor answering &quot;What's on screen?&quot; beside the lesson's audio description" width="820">
  <br><em>Pressing 1 asks "What's on screen?". The answer is built from the lesson's reviewed facts about the tree on screen.</em>
</p>
</p>

### 4. Turn a worksheet or YouTube lesson into something you can hear

On **Worksheet & YouTube lessons**, paste a public YouTube link or upload a PDF (up to 20 MiB).

- **PDFs:** each page is read with Gemini vision into blocks of text, formulas and diagrams. A learner can press `S` to have the worksheet read aloud, or turn on *follow* so each page is explained as they scroll to it. A page summary and a full read-aloud script are generated on request.
- **YouTube:** the pipeline estimates the natural pauses in the clip and narrates what is on screen in them. Short pauses pause the video. Long ones speak over the lowered soundtrack.

<!-- TODO screenshot: a PDF lesson with extracted text / formula / diagram blocks -->
</p>

<p align="center">
  <img src="docs/screenshots/lessons.png" alt="Worksheet and YouTube lessons page with a PDF picker, a YouTube link box and the list of lessons" width="820">
  <br><em>Submit a PDF worksheet or a YouTube link. Finished lessons are listed below.</em>
</p>
</p>

### 5. Teachers stay in charge

With `LESSON_REVIEW=teacher`, nothing reaches learners until an educator has approved it: every fact the AI proposes is listed for review. With `LESSON_REVIEW=auto` (the default), every proposed fact is accepted and the lesson is published straight away. Approved facts go into the lesson's knowledge graph, which the lesson tutor reasons over (see [Neuro-symbolic reasoning](#neuro-symbolic)).

<!-- TODO screenshot: "Review before publishing" with accept/reject controls (needs LESSON_REVIEW=teacher and an educator account) -->
</p>

### 6. Speak instead of type

Hold `M` and ask a question out loud. The answer is spoken back. Speech is transcribed by local Whisper when it is installed and by Gemini otherwise, and answers can be voiced with Gemini text-to-speech. Keys `1` to `8` ask common questions instantly ("What's on screen?", "Explain the formula", "Say it more simply", and so on).

<p align="center">
  <img src="docs/screenshots/speech-settings.png" alt="Speech and display panel with verbosity, speed, volume, voice, auto-speak and high contrast" width="320">
  <br><em>Speech and display: how much is said, how fast, in which voice, and high contrast.</em>
</p>
</p>

<a id="neuro-symbolic"></a>

## Neuro-symbolic reasoning: the model reads, the rules decide

A blind learner can't glance at the board to check an answer. If the tutor says "the solid curve is four units higher", that has to be true. So DrishtiAI never lets a language model have the final say on a fact or a number. The **neural** part (Gemini) reads video, pages and speech and proposes what it saw. The **symbolic** part checks those proposals against reviewed knowledge and works the answer out exactly. If something doesn't check out, it says so or asks a clarifying question instead of guessing.

```mermaid
flowchart LR
    subgraph Neural["Neural: Gemini proposes"]
        O[Observations<br/>from video and PDF pages]
        Q[Intent candidates<br/>from the learner's question]
    end
    subgraph Symbolic["Symbolic: rules decide"]
        KG[(Reviewed knowledge graph<br/>entities · claims · evidence)]
        R[Resolve entities<br/>against the graph]
        P[Allowlisted plan<br/>7 operations]
        X[Exact Decimal maths<br/>bounded inputs and units]
        V[Recompute and<br/>verify citations]
    end
    O -->|review: accepted only| KG
    Q -->|strict schema| R
    KG --> R --> P --> X --> V
    V -->|agrees| A[Answer with sources]
    V -->|doesn't agree| N[Insufficient evidence]
    R -->|ambiguous| C[One clarifying question]
```

<!-- TODO screenshot: a numeric checked answer on a PDF lesson (e.g. "How much higher is the solid curve at x = 3?") -->
<p align="center">
  <img src="docs/screenshots/practice.png" alt="Practice tab: a question generated from a reviewed fact, answered and marked Correct" width="820">
  <br><em>Live on the deployed app: a practice question generated from a reviewed fact of the lesson, then graded exactly. "tree-based" is marked Correct!</em>
</p>
</p>

**How a question is answered** ([`ai/pipeline/reasoning`](ai/pipeline/reasoning)):

1. **Neural interpretation, treated as untrusted.** Gemini turns the spoken or typed question into intent candidates. Each candidate must match a strict schema, and any number the learner said (for example "at x equals three") is cross-checked against the literal text.
2. **Grounding in reviewed knowledge.** Mentions such as "the dashed curve" or "the minimum" are resolved against the lesson's knowledge graph and the learner's current focus (page or video moment). If more than one meaning fits, the learner gets one clarifying question.
3. **A plan from a fixed menu.** The meaning is compiled into a plan using only allowlisted operations: `EVALUATE_QUADRATIC`, `COMPARE_VALUES`, `EXTREMUM`, `TABLE_LOOKUP`, `FOLLOW_RELATION`, `READ_SOURCE` and `EXPLAIN_CLAIMS`. Operands, domains, units and a size budget are validated before anything runs.
4. **Exact execution.** Arithmetic uses exact decimals with bounded inputs, never the model's own arithmetic. A maximum on an upward-opening parabola, for example, is reported as unbounded, not invented.
5. **Independent verification.** The result is computed a second time, and every citation is checked to point at real accepted evidence. If they disagree, the learner hears "not enough evidence", never a confident wrong answer.
6. **Conversational memory without drift.** Follow-ups such as "and at x = 1?" reuse the last verified meaning for five minutes. A failed or cancelled turn never overwrites it.

**The knowledge graph** ([`ai/pipeline/graph`](ai/pipeline/graph)) is a SQLite property graph per lesson revision. It holds entities and their aliases, claims with explicit polarity, the evidence behind each claim, and a review state for every fact (`proposed`, `accepted`, `disputed` or `rejected`). Only accepted facts can be used in an answer. A revision is published all at once, only after an integrity check passes.

**Where else the rules sit on top of the model:**

- **Deciding what to describe.** Gemini reports what is visible and what is spoken. Deterministic rules (`classify_gap`) keep only accepted visible facts that the speech doesn't already cover, and `schedule_description` places them only in verified pauses. This applies to uploaded videos and YouTube lessons alike.
- **Practice and grading** ([`ai/pipeline/learning`](ai/pipeline/learning)). Practice questions are generated deterministically from a verified concept in the graph, with a private, versioned rubric. Answers are graded as exact values, so `0.5` and `1/2` both count, as does a spoken "negative four". The unit has to match, within the rubric's tolerance. Speech that was transcribed uncertainly is handled separately rather than marked wrong. Feedback cites the source and points back to the page or moment to revisit.
- **PDF and video together.** A worksheet and a YouTube lesson can be paired. Their graphs stay separate, so statements and same-unit quantities are compared without mixing evidence. Video evidence from later than the current moment is never used.

| | Lesson tutor (PDF and YouTube) | Video tutor (uploads) |
|---|---|---|
| Interprets the question | Gemini, as untrusted candidates | Gemini |
| Source of facts | Reviewed knowledge graph | Descriptions and transcript around the current timestamp |
| Maths | Exact symbolic execution, verified twice | Model answer |
| When unsure | Clarifies, or says there isn't enough evidence | Model answer |

> Moving the uploaded-video tutor onto the same checked-reasoning path is the natural next step. The graph and the engine don't depend on where the facts came from.

The design, the test evidence and the reasoning behind each choice are in [`ai/docs/implementation`](ai/docs/implementation): phase 02 covers the knowledge graph, phase 03 the neuro-symbolic reasoning and phase 07 learning intelligence.

## Inside the AI pipeline

[`ai/pipeline`](ai/pipeline) is a plain Python library. Each model sits behind a small interface, so any model can be swapped out or replaced with a test fake.

| Stage | What it does |
|---|---|
| [PDF reading](ai/pipeline/live/pdf.py) | Uses the PDF's own text layer first and calls Gemini vision only for scans, equations, tables and figures. Keeps disagreements between the two readings for a person to decide. Links every fact to its exact crop. |
| [YouTube](ai/pipeline/live/video.py) | Checks the video is public and permitted, and never downloads it. Watches it in clips under a fixed budget, estimates pauses, and describes only what is on screen but not said. |
| [Uploaded videos](ai/video_service) | Same rules, plus the transcript: what the teacher reads out word for word isn't described again. Results are labelled `automatic`. |
| [Knowledge graph](ai/pipeline/graph) | One SQLite graph per lesson version, checked before publishing. Search uses only accepted facts, and never evidence from later in the video. |
| [Reasoning](ai/pipeline/reasoning) | Neuro-symbolic: Gemini interprets the question, rules compute and verify the answer ([details](#neuro-symbolic)). |
| [Voice](ai/pipeline/voice) | Whisper turns speech into text, and asks "Did you say … or …?" when unsure. Answers can be cancelled mid-turn, maths is spelled out aloud, and Gemini voices only checked text. |
| [Practice](ai/pipeline/learning) | Questions come from verified concepts and are graded as exact values with units. Feedback points back to the source. |
| [Review](ai/pipeline/review) | The model can't approve its own facts. A person reviews each crop with the region the model read outlined in red. |

It is also built to be safe to run: no secrets or lesson content in logs, limits on every size and model call, schema checks on every model output, and versioned caching. It has 295 offline tests that need no API keys.

**Live results** ([evaluation](ai/docs/implementation/phase_08_evaluation.md)): 51 of 63 questions right on data it had never seen (81%), and 63/63 after fixes. Speech-recognition word error rate was 6.1%, with a 5.0 s median from end of speech to answer. The samples are small, and the accuracy of individual video facts isn't measured yet.

## Try it without a key

The app runs with no AWS account and no API key: mock sign-in, in-memory storage and fixture descriptions that are clearly labelled *"Test data, not real AI output"*. Add a Gemini key when you want real analysis. See [Running it](#running-it).

## How it is built

```mermaid
flowchart LR
    B[Browser<br/>keyboard · screen reader] --> N[nginx]
    N -->|/| FE[Next.js frontend]
    N -->|/api| BE[Express API]
    N -->|/lessons| AI[AI service<br/>FastAPI]
    BE --> S3[(S3)]
    BE --> DB[(DynamoDB)]
    BE --> COG[Cognito]
    BE --> TR[Transcribe]
    BE --> PO[Polly]
    BE --> SF[Step Functions] --> W[Video worker<br/>FFmpeg on Fargate]
    W -->|internal API| BE
    BE -->|X-API-Key| AI
    AI --> P[ai/pipeline] --> G[Gemini]
```

<!-- SCREENSHOT (optional): architecture — a polished export of the diagram above for people who view the README outside GitHub -->

| Part | Folder | Does | Never does |
|---|---|---|---|
| Frontend | `frontend/` | Sign-in, upload, library, player, tutor, lessons, settings | Hold secrets or call the AI service's internal routes |
| API | `backend/` | Auth, ownership checks, presigned uploads, jobs, Transcribe, Polly, AI contract validation | Media processing or model calls inside requests |
| Video worker | `workers/video-worker/` | FFprobe, audio, frames, thumbnail, manifest; one Fargate task per video | Talk to Transcribe, Polly or the AI service directly |
| AI service | `ai/server.py`, `ai/video_service/` | Uploaded-video analysis and tutor (internal); PDF/YouTube lessons (`/lessons*`) | Write to DynamoDB |
| AI pipeline | `ai/pipeline/` | Gemini adapters, gap detection, scheduling, knowledge graph, reasoning, practice, voice | Know about HTTP, S3 or the web app |
| Contracts | `contracts/` | JSON Schemas shared by Express (Zod) and the AI service (Pydantic) | |
| Infrastructure | `infrastructure/cdk/` | Network, storage, database, auth, processing and app-host stacks | |

### Live deployment

<a id="live-deployment"></a>

| | |
|---|---|
| App | `https://REPLACE_WITH_APP_URL` |
| Hosting | One EC2 t3.small running frontend, API, AI service and nginx with Docker Compose, plus one Fargate task per uploaded video |
| Region | `ap-south-1` (Mumbai) |
| Cost | About USD 24/month idle, plus roughly USD 0.55 per 10-minute video (estimate) |

### Routes

| Path | Who | What |
|---|---|---|
| `/dashboard` | Signed-in users | Overview and recent videos |
| `/dashboard/upload` | Signed-in users | Upload a lecture |
| `/dashboard/videos`, `/dashboard/videos/[id]` | Owner | Library and the described player with tutor |
| `/dashboard/lessons` | Signed-in users; review by educators | PDF and YouTube lessons |
| `/dashboard/settings` | Signed-in users | Profile, theme, audio description and accessibility preferences |
| `/api/*` | Browser → Express | Public API ([reference](docs/API_REFERENCE.md)) |
| `/api/internal/*` | Worker only | Blocked at nginx; key-protected |
| `/lessons*` | Browser → AI service | Lesson API with the Express sign-in token |

## Accessibility

- Built for keyboard and screen-reader use first. The automated axe scan of the main journey reports 0 violations (a manual screen-reader pass is still to do).
- **Video player:** `Space`/`K` play or pause · `J`/`←` back 10 s · `L`/`→` forward 10 s · `M` mute · `F` fullscreen · `D` descriptions on or off · `?` list of shortcuts.
- **Lessons:** `S` read aloud or play · hold `M` to ask by voice · `1`–`8` quick questions · `Esc` stop reading.
- Adjustable speech (verbosity, rate, volume, voice, auto-speak) and a high-contrast mode, plus light and dark themes.
- Descriptions that no teacher has checked are always labelled as automatic.

<p align="center">
  <img src="docs/screenshots/settings.png" alt="Settings page with profile, theme and audio description preferences" width="820">
  <br><em>Settings: theme, audio descriptions on or off, auto-play, Polly voice and how much detail is described.</em>
</p>

## Running it

### Prerequisites

| Need | Check | Get it |
|---|---|---|
| Node.js 22 | `node -v` | [nodejs.org](https://nodejs.org) |
| Python 3.12 | `python --version` | [python.org](https://www.python.org) |
| FFmpeg (worker and AI service) | `ffmpeg -version` | [ffmpeg.org](https://ffmpeg.org) |
| Docker (optional; required to deploy) | `docker --version` | [docker.com](https://www.docker.com) |
| AWS CLI v2 (deploy only) | `aws --version` | [aws.amazon.com/cli](https://aws.amazon.com/cli/) |
| Gemini API key (real AI only) | | [Google AI Studio](https://aistudio.google.com) |

### Configure

```bash
cp .env.example .env                       # docker compose
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
cp ai/.env.example ai/.env                 # add GEMINI_API_KEY and DRISHTIAI_INTENT_MODEL for real AI
```

Every variable is explained in [docs/ENVIRONMENT_VARIABLES.md](docs/ENVIRONMENT_VARIABLES.md).

### Run

```bash
# Quickest: mock mode, no keys
npm ci --prefix backend && npm ci --prefix frontend
npm --prefix backend run dev          # http://localhost:4000/api/health
npm --prefix frontend run dev         # http://localhost:3000

# Or the whole stack
docker compose up --build
```

**Never commit `.env` files or keys.** Secrets on AWS live in Secrets Manager.

### Test

```bash
npm --prefix backend test && npm --prefix workers/video-worker test
npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend run test:unit
cd ai && pip install -r requirements-live.txt -r requirements-service.txt && python -m unittest discover -s tests
```

The full-stack browser journey runs the real pipeline against a clearly marked Gemini test double: [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md#end-to-end-test-no-keys-no-aws).

### Deploy to AWS

```powershell
$env:AWS_PROFILE = "drishtiai"; $env:AWS_REGION = "ap-south-1"
.\scripts\aws\publish-images.ps1            # builds and pushes 4 images, prints a tag
.\scripts\aws\deploy.ps1 -Tag <tag>         # 6 CDK stacks, asks before creating billable resources
```

Bash versions sit next to them. Step by step, costs, the Gemini secret and cleanup: [docs/AWS_DEPLOYMENT_GUIDE.md](docs/AWS_DEPLOYMENT_GUIDE.md). If something fails: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Layout

```
.
├── frontend/              Next.js 16 app: player, tutor, lessons, settings
├── backend/               Express 5 API: auth, uploads, jobs, Transcribe, Polly
├── workers/video-worker/  FFmpeg worker, one Fargate task per video
├── ai/
│   ├── pipeline/
│   │   ├── adapters/      Gemini video, vision, intent, pauses, TTS; Whisper
│   │   ├── live/          YouTube and PDF observation, gap rules, scheduling
│   │   ├── graph/         Reviewed knowledge graph (SQLite), integrity, search
│   │   ├── reasoning/     Neuro-symbolic engine: intent, resolution, plans, exact rules, grounding
│   │   ├── learning/      Practice generation and exact grading
│   │   ├── voice/         Spoken questions and answers
│   │   └── review/        Teacher review queue
│   ├── video_service/     Uploaded-video analysis and tutor (internal API)
│   ├── server.py          AI HTTP service: /health, /analyze, /tutor, /lessons*
│   ├── tests/             Offline tests (no paid calls)
│   └── docs/              Pipeline design, phase reports, live evidence
├── contracts/             JSON Schemas between Express and the AI service
├── infrastructure/cdk/    AWS CDK: Network, Storage, Database, Auth, Processing, AppHost
├── scripts/aws/           publish-images and deploy (bash + PowerShell)
├── scripts/e2e/           Test video and Gemini test double
├── tests/integration/     API end-to-end and failure scripts
└── docs/                  Architecture, API, deployment, security, test report
```

## Stack

Next.js 16, React 19, Tailwind CSS 4, TanStack Query, Zustand and Zod on the frontend. Express 5 with TypeScript for the API. Python 3.12 with FastAPI for the AI service. Google Gemini for perception: video understanding, PDF vision, question interpretation, the video tutor and speech. A neuro-symbolic core for everything that must be correct: a reviewed SQLite knowledge graph, an allowlisted plan language and exact `Decimal` arithmetic with independent verification. Whisper for local voice questions. On AWS: S3, DynamoDB, Cognito, Transcribe, Polly, Step Functions, ECS Fargate, EC2, CloudFront, Secrets Manager and Systems Manager, defined with the AWS CDK. Playwright and axe-core for browser and accessibility tests. GitHub Actions for CI.

## Status

| Component | State |
|---|---|
| Upload → describe → play | Works end to end locally; unit and E2E tests pass |
| Video tutor | Works; tested with the Gemini test double |
| Neuro-symbolic lesson tutor and practice | Works; covered by the reasoning, graph and learning test suites |
| PDF and YouTube lessons | Works with real Gemini (live evidence in `ai/docs/evidence`) |
| Teacher review | Works (`LESSON_REVIEW=teacher`) |
| Voice questions and spoken answers | Works (Whisper locally, Gemini otherwise) |
| Tests | Backend 13/13 · worker 6/6 · frontend 6/6 · AI 295/295 · axe 0 violations |
| AWS deployment | In progress on the `testing` branch |

Full details: [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) and [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Documentation

| | |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/ARCHITECTURE_DECISIONS.md) | Design, and why |
| [AI pipeline](docs/AI_PIPELINE.md) · [Video processing](docs/VIDEO_PROCESSING.md) | How a video becomes descriptions |
| [API](docs/API_REFERENCE.md) · [Pipeline library](docs/PIPELINE_LIBRARY_REFERENCE.md) · [Database](docs/DATABASE.md) | Interfaces and data |
| [Local development](docs/LOCAL_DEVELOPMENT.md) · [Environment variables](docs/ENVIRONMENT_VARIABLES.md) | Running it |
| [AWS deployment](docs/AWS_DEPLOYMENT_GUIDE.md) · [Lesson service](docs/LESSON_DEPLOYMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) | Operating it |
| [Security](docs/SECURITY.md) · [Test report](docs/TEST_REPORT.md) | Assurance |

## Acknowledgements

The learning surface (speech and display settings, numbered tutor prompts, the processing panel and the block reader) was designed after [Aster](https://github.com/AuvroIslam/Aster) and drawn in DrishtiAI's own colours. No Aster code was copied.

---

<p align="center">
  <strong>The goal: no learner has to ask a classmate what was on the board.</strong>
</p>

<!-- SCREENSHOT (optional): closing image — e.g. the team, or the app on a phone with a screen reader running -->

<!--
Screenshots in docs/screenshots/ were captured from the live deployment on 20 Dec 2026 (email blurred).
Logo: docs/screenshots/logo.svg (vector) and logo.png (1024 px), redrawn from frontend/src/components/brand/logo.tsx.
Still to capture: a PDF lesson, teacher review, a numeric checked answer, an uploaded-video player.
Then replace REPLACE_WITH_DEMO_ID and REPLACE_WITH_APP_URL above.
-->
