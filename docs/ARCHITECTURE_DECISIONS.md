# Architecture decisions

## ADR-1: Base the integration on `pipeline`, not only `main`

**Context.** `main` had 5 commits (the pipeline skeleton). The AI work lives on `pipeline` (152 commits, `main` plus 147). `develop` has unrelated history (no common ancestor) and already vendored `pipeline@fc73caa` under `ai/`.
**Decision.** `integration/drishtiai-full-stack` starts at `origin/main`, fast-forwards to `origin/pipeline`, moves the pipeline into `ai/` with `git mv`, then merges `develop` with `--allow-unrelated-histories`.
**Why.** Keeps every commit of all three branches; `git log --follow ai/pipeline/...` reaches the original pipeline history; the only conflicts were four add/add files in `ai/`, each resolved by inspection (develop's version was a superset). Merging into `main` later is a fast-forward.

## ADR-2: Reuse the pipeline's video algorithms for uploads instead of writing a new analyser

**Context.** The pipeline analyses public YouTube videos only (its `VideoRef` rejects anything but a YouTube ID, by design). The application's main flow is uploaded files, which went to a mock.
**Decision.** Add `ai/video_service/` that sends the uploaded file to the Gemini Files API and runs it through the pipeline's own observer and `pipeline/live/video.py` functions. The only overrides are how the clip is attached and a duck-typed reference.
**Alternatives rejected.** Frame-by-frame captioning of the worker's JPEGs (new, unevaluated algorithm; loses audio context); modifying `pipeline/` (would fork the teammate's tested code).

## ADR-3: Keep Gemini; do not add Bedrock

The pipeline's measured accuracy, latency and cost are for Gemini. Bedrock would add a provider without evidence it is better and would discard that evaluation. Gemini runs outside AWS; data sent: the uploaded video (deleted from the Files API after analysis) and tutor context. If data residency requires AWS-only processing, a Bedrock observer can implement the same `observe_window` interface.

## ADR-4: Automatic validation, labelled

Uploads and YouTube share the same uncertainty and relevance checks. Only relevant observations without an uncertainty flag can support narration. The player identifies AI descriptions and estimated timings.

## ADR-5: No invented numbers

`confidence` is nullable in contract 1.1 and always `null` for Gemini output. The UI shows processing as "Step n of 7" from real stages instead of the hardcoded percentages. Mock modes label their output (fixture banner, mock transcript `provider: "mock"`, no fake Polly audio).

## ADR-6: Worker drives the job; backend owns external calls

The worker previously stopped after extraction. It now calls the backend's internal API for transcription (start/poll) and analysis+speech. Transcribe, Polly and the AI key stay with the backend (one place for normalisation, contract validation and retries); the worker only needs S3 and the internal key.

## ADR-7: Exactly one dispatch path

The backend sent every job to both SQS and Step Functions when both were configured, which would process each video twice. Now Step Functions wins when configured (Profile A: a Fargate task per job, nothing idle); SQS is used only when it is the only path (always-on worker, Profile B).

## ADR-8: Profile A host on EC2 behind CloudFront

App Runner closed to new customers on 30 April 2026 and AWS points to ECS Express Mode, which provisions a load balancer. For a student budget, one `t3.small` running backend + AI service + nginx with Docker Compose, behind CloudFront for HTTPS, avoids ALB and NAT charges. The AI service is not internet-reachable (nginx forwards only `/lessons*` and `/health`; port 8000 is closed). The worker reaches the backend on a fixed private IP (10.0.0.10) to avoid a cross-stack cycle. Trade-offs: single instance, no autoscaling, a replacement on user-data changes, HTTP between CloudFront and the origin (mitigated by the origin-facing prefix list and a random origin header). Profile B removes these.

## ADR-9: Speech: Polly in production, browser speech as fallback

The pipeline has no TTS. Polly neural voices are already wired in the backend with per-user voice and rate. If Polly fails or is mocked, the description is marked `failed` and the player reads it with the Web Speech API, with a timeout so a silent browser never leaves the lesson paused.

## ADR-10: Description playback strategy

`pause_video` (default): the lesson pauses while a description plays and resumes when the queue is empty; a learner pressing play overrides it. `verified_silence`: plays over the video when the cue fits a gap in the transcript. Cues trigger from `HTMLVideoElement.currentTime` only (no independent timer), each cue plays once per pass, jumping to a cue plays it, tiny non-user seeks are ignored.
