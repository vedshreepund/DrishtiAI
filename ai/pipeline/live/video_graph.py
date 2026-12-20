"""Publish validated video observations, timeline and graph as one immutable revision."""

from dataclasses import asdict

from ..contracts import Evidence, GapCue, Lesson, SkippedObservation, VideoLocation, VideoMoment, Visual, require_text
from ..errors import ConfigurationError, OutputValidationError
from ..graph.build import make_edge, manifest_from_lesson, mint_node
from ..graph.schema import ClaimEvidence, GraphRef, RevisionSpec, SearchChunk, stable_id
from ..graph.store import GraphStore
from ..ports import ProgressCallback, SourceRequest
from ..validation import validate_live_lesson
from .video import (align_observations, classify_gap, merge_window_gaps, observe_window, plan_windows, resolve_video,
                    validate_observation, schedule_description, schedule_gap)
from .video_records import (EstimatedGap, EstimatedGapPort, GapPolicy, Observation, ValidatedFact, SilenceInterval,
                            SilenceVerificationPort, VideoObservationPort, VideoPolicy, VideoRef, Window)


def _coverage(windows: tuple[Window, ...], duration: int) -> float:
    """Compute the covered portion of the timeline without counting overlap twice."""
    end = 0
    total = 0
    for window in sorted(windows, key=lambda item: item.start_ms):
        total += max(0, window.end_ms - max(end, window.start_ms))
        end = max(end, window.end_ms)
    return total / duration


def _context(observation: Observation, validated: tuple[tuple[Observation, tuple[ValidatedFact, ...]], ...]) -> tuple[ValidatedFact, ...]:
    """Find validated speech in overlapping, already-complete observations; never use later evidence."""
    return tuple(fact for item, facts in validated if item is not observation
                 and item.track_id == observation.track_id
                 and item.location.time_ms < observation.location.end_ms
                 and observation.location.time_ms < item.location.end_ms <= observation.location.end_ms
                 for fact in facts if fact.modality == "spoken")


def _available_pauses(pauses: tuple[SilenceInterval, ...], observed_ms: int, horizon: int,
                      previous_end: int) -> tuple[SilenceInterval, ...]:
    """Clip trusted silence to this state and avoid scheduling over an earlier narration."""
    result = []
    for pause in pauses:
        start = max(pause.start_ms, observed_ms, previous_end)
        end = min(pause.end_ms, horizon)
        if start < end:
            result.append(SilenceInterval(start, end))
    return tuple(result)


def build_timeline(ref: VideoRef, request: SourceRequest, store: GraphStore, build,
                   validated: tuple[tuple[Observation, tuple[ValidatedFact, ...]], ...], windows: tuple[Window, ...],
                   policy: VideoPolicy, model_version: str, validation_version: str,
                   pauses: tuple[SilenceInterval, ...] = (), gaps: tuple[EstimatedGap, ...] = (),
                   gap_policy: GapPolicy = GapPolicy(), gap_version: str = "no-gap-estimation") -> Lesson:
    """Populate temporal evidence, distinct visual states and validated relations before atomic publication."""
    ctx = request.context
    scope = build.scope
    duration = ref.metadata.duration_ms
    root = store.add_node(ctx, build, mint_node(scope, "document", "youtube", {"video_id": ref.metadata.video_id}, name="YouTube video"))
    moments = []
    skipped = []
    visuals = []
    chunks = []
    warnings = []
    previous = {}
    last_narration_end = 0
    # A moment is positioned at the conservative end of its evidence interval, when that evidence is available.
    ordered = sorted(validated, key=lambda pair: (pair[0].location.end_ms, pair[0].location.time_ms,
                                                pair[0].track_id, pair[0].state_id))
    for position, (observation, facts) in enumerate(ordered):
        observed = observation.location.end_ms
        identifier = stable_id(*scope.key, "observation", position, observation.track_id, observation.state_id,
                               observation.location.time_ms, observed)
        fact_ids = []
        accepted = []
        visible = []
        for index, fact in enumerate(facts):
            eid = stable_id(identifier, fact.modality, index, fact.text)
            evidence = Evidence(eid, observation.location, scope.revision, "youtube_window_observation", model_version,
                                "proposed", raw_text=fact.text, timing_basis=observation.timing_basis, modality=fact.modality)
            store.add_evidence(ctx, build, evidence)
            fact_ids.append(eid)
            if fact.review_state != "proposed":
                store.set_evidence_state(ctx, build, eid, fact.review_state, validation_version)
            if fact.review_state == "accepted":
                accepted.append((eid, fact.text))
                if fact.modality == "visible":
                    visible.append(eid)
        decision = classify_gap(observation, facts, _context(observation, validated))
        horizon = min((item.location.end_ms for item, _ in ordered if item.location.end_ms > observed), default=duration)
        cue = None if observed >= duration else schedule_description(
            decision, observed, policy, _available_pauses(pauses, observed, horizon, last_narration_end), duration_ms=duration)
        if cue is not None and cue.policy == "verified_silence":
            last_narration_end = cue.start_ms + cue.estimated_speech_ms
        # Narration may be withheld while validated evidence remains navigable on demand.
        navigable = bool(accepted) and observed < duration
        visual_id = stable_id(identifier, "visual") if navigable and visible else None
        attrs = {"track_id": observation.track_id, "state_id": observation.state_id,
                 "start_ms": observation.location.time_ms, "end_ms": observed, "timing_basis": observation.timing_basis,
                 "evidence_ids": fact_ids, "decision": decision.kind, "reason": decision.reason}
        state_name = next((fact.text[:160] for fact in facts if fact.review_state == "accepted" and fact.modality == "visible"),
                          next((fact.text[:160] for fact in facts if fact.review_state == "accepted"), "Uncertain observation"))
        state = store.add_node(ctx, build, mint_node(scope, "visual_state" if observation.visible else "observation", identifier,
                               attrs, name=state_name, parent_id=root.id,
                               item_id=identifier if navigable else None, visual_id=visual_id))
        if visible and not observation.uncertain and decision.kind != "unclear":
            prior = previous.get(observation.track_id)
            signature = (observation.state_id, tuple(fact.text for fact in facts if fact.modality == "visible"))
            if prior is not None and prior[1] <= observation.location.time_ms and prior[2] != signature:
                # Anchored states have independent temporal gating. A boundary-only state must
                # use current evidence exclusively so prior support cannot expose it early.
                support = tuple(dict.fromkeys((*visible, *prior[3]))) if navigable else tuple(visible)
                edge = make_edge(scope, state, "SUPERSEDES", object_node=prior[0], polarity=True,
                                 evidence=tuple(ClaimEvidence(item) for item in support), extraction_version="video-timeline-1")
                store.add_claim(ctx, build, edge)
                store.set_claim_state(ctx, build, edge.id, "accepted", "video-temporal-validation")
            previous[observation.track_id] = (state, observed, signature, tuple(visible))
        if cue is None:
            reason = "Evidence interval ends at the video boundary; no earlier cue is justified." if observed >= duration and decision.missing else decision.reason
            skipped.append(SkippedObservation(stable_id(identifier, "narration-withheld"), reason))
            if decision.kind == "unclear":
                warnings.append("A visual observation was withheld because it was uncertain.")
        if not navigable:
            continue
        if visual_id is not None:
            visuals.append(Visual(visual_id, "video_state", "automatic", tuple(visible)))
        description = cue.description if cue is not None else ". ".join(text.rstrip(". ") for _, text in accepted) + "."
        moments.append(VideoMoment(identifier, observed, observation.timing_basis, description,
                                  tuple(eid for eid, _ in accepted), visual_id,
                                  schedule_policy=cue.policy if cue else "on_demand",
                                  schedule_start_ms=cue.start_ms if cue and cue.policy == "verified_silence" else None,
                                  gap_end_ms=cue.gap_end_ms if cue else None,
                                  estimated_speech_ms=cue.estimated_speech_ms if cue and cue.policy == "verified_silence" else None))
        chunks.append(SearchChunk(stable_id(identifier, "chunk"), "\n".join(text for _, text in accepted), (),
                                  (identifier,), (state.id,), tuple(eid for eid, _ in accepted)))
    gap_cues = []
    for gap in gaps:
        placed = schedule_gap(gap, gap.on_screen, gap_policy)
        if placed is None or gap.end_ms > duration:
            continue
        play_at, pause_at, speech, fits = placed
        gid = stable_id(*scope.key, "gap", gap.start_ms, gap.end_ms, gap.on_screen)
        eid = stable_id(gid, "on_screen")
        store.add_evidence(ctx, build, Evidence(eid, VideoLocation(gap.start_ms, gap.end_ms), scope.revision,
                                                "youtube_gap_estimate", gap_version, "proposed", raw_text=gap.on_screen,
                                                timing_basis="estimate", modality="visible"))
        store.set_evidence_state(ctx, build, eid, "accepted", validation_version)
        gap_cues.append(GapCue(gid, gap.start_ms, gap.end_ms, play_at, pause_at, gap.on_screen, speech, fits, gap.audio, (eid,)))
    coverage = _coverage(windows, duration)
    if coverage < 1:
        warnings.append("Only a budgeted portion of this video was analysed.")
    if not moments:
        coverage = 0.0
        warnings.append("No validated navigation evidence is available.")
    if any(item.location.end_ms == duration for item, _ in ordered):
        warnings.append("An observation reaching the video end may be unavailable as a question anchor.")
    lesson = Lesson(lesson_id=request.lesson_id, owner_scope=ctx.owner_scope, revision=scope.revision, graph_revision=scope.revision,
                    analysis_version=request.config.analysis_version, language=ctx.language, source_type="youtube", visuals=tuple(visuals),
                    capabilities=("timed_observations", "validated_evidence", "video_questions", "narration_hints")
                    + (("estimated_gap_narration",) if gap_cues else ()),
                    warnings=tuple(dict.fromkeys(warnings)), coverage=coverage, video_id=ref.metadata.video_id,
                    duration_ms=duration, moments=tuple(moments), skipped=tuple(skipped),
                    notice="Observation timestamps are estimates. Narration defaults to pausing the video."
                    + (" Gap narration times are model estimates: lower the video volume while narrating and pause the"
                       " video at pause_at_ms if the narration is still running." if gap_cues else ""),
                    gap_cues=tuple(gap_cues))
    validate_live_lesson(lesson, request, "youtube", ref.metadata.video_id)
    store.set_manifest(ctx, build, manifest_from_lesson(lesson))
    store.index_chunks(ctx, build, tuple(chunks))
    report = store.validate_graph(ctx, build)
    store.publish_revision(ctx, build, report)
    return lesson


class LiveVideoAnalyzer:
    """VideoAnalysisPort implementation using explicit authorised metadata, observation adapters."""

    def __init__(self, store: GraphStore, provider: VideoObservationPort, *, model_version: str,
                 silence_verifier: SilenceVerificationPort | None = None, timing_version: str = "no-silence-verification",
                 policy: VideoPolicy = VideoPolicy(), gap_finder: EstimatedGapPort | None = None,
                 gap_version: str = "no-gap-estimation", gap_policy: GapPolicy = GapPolicy()) -> None:
        for value, name in ((model_version, "model_version"), (timing_version, "timing_version")):
            require_text(value, name)
        if not isinstance(policy, VideoPolicy):
            raise ConfigurationError("Video policy must be typed.")
        if not callable(getattr(provider, "resolve_video", None)) or not callable(getattr(provider, "observe_window", None)):
            raise ConfigurationError("Video analysis requires metadata and window observation adapters.")
        if silence_verifier is not None and (silence_verifier is provider or not callable(getattr(silence_verifier, "verified_silences", None))
                                             or timing_version == "no-silence-verification"):
            raise ConfigurationError("Automatic narration requires a separate versioned silence verifier.")
        if gap_finder is not None and (not callable(getattr(gap_finder, "estimated_gaps", None))
                                       or gap_version == "no-gap-estimation"):
            raise ConfigurationError("Gap narration requires a versioned gap finder.")
        if not isinstance(gap_policy, GapPolicy):
            raise ConfigurationError("Gap policy must be typed.")
        self.gap_finder = gap_finder
        self.gap_version = gap_version
        self.gap_policy = gap_policy
        self.store = store
        self.provider = provider
        self.model_version = model_version
        self.silence_verifier = silence_verifier
        self.timing_version = timing_version
        self.policy = policy

    def analyze_video(self, video_id: str, request: SourceRequest, progress: ProgressCallback) -> Lesson:
        """Resolve, plan, validate, and publish once per content/version and policy fingerprint."""
        ctx = request.context
        progress("resolve_video")
        ref = resolve_video(video_id, request, self.provider)
        windows = plan_windows(ref, self.policy)
        metadata = ref.metadata
        digest = stable_id(metadata.video_id, metadata.source_version, metadata.duration_ms)
        parser = stable_id("youtube-timeline-v1", asdict(self.policy), metadata.supports_clipping,
                           self.silence_verifier is not None,
                           *((self.gap_version, asdict(self.gap_policy)) if self.gap_finder is not None else ()))
        spec = RevisionSpec(digest, "youtube", "live", ctx.language, request.config.analysis_version, parser,
                            self.model_version, "window-observations-v1", stable_id("automatic-video-v1", self.timing_version),
                            duration_ms=metadata.duration_ms)
        build = self.store.begin_revision(ctx, request.lesson_id, spec)
        if build.reused:
            saved = self.store.snapshot(ctx, GraphRef(build.scope)).manifest.lesson
            if saved is None:
                raise OutputValidationError("Published video revision has no reusable lesson manifest.")
            return saved
        try:
            collected = []
            for window in windows:
                progress("observe_window")
                collected.append((window, observe_window(ref, window, request, self.provider, self.policy)))
            progress("align_observations")
            aligned = align_observations(tuple(collected), metadata.duration_ms)
            progress("validate_video_evidence")
            validated = tuple((item, validate_observation(item)) for item in aligned)
            pauses = ()
            if self.silence_verifier is not None:
                pauses = self.silence_verifier.verified_silences(ref, windows, request)
                if type(pauses) is not tuple or len(pauses) > 256 or any(not isinstance(pause, SilenceInterval) or
                        pause.end_ms > metadata.duration_ms or not any(window.start_ms <= pause.start_ms and pause.end_ms <= window.end_ms
                                                                      for window in windows) for pause in pauses):
                    raise OutputValidationError("Silence verifier returned invalid or unanalysed timing intervals.")
            accepted_gaps = ()
            if self.gap_finder is not None:
                progress("estimate_gaps")
                per_window = []
                for window in windows:
                    found = self.gap_finder.estimated_gaps(ref, window, request)
                    if type(found) is not tuple or any(not isinstance(gap, EstimatedGap) or gap.end_ms > metadata.duration_ms
                                                       for gap in found):
                        raise OutputValidationError("Gap finder returned invalid gaps.")
                    per_window.append(found)
                progress("validate_gap_narration")
                accepted_gaps = tuple(gap for gap in merge_window_gaps(tuple(per_window)) if gap.on_screen.strip())
            progress("publish_video")
            return build_timeline(ref, request, self.store, build, validated, windows, self.policy,
                                  self.model_version, "automatic-video-v1", pauses, accepted_gaps, self.gap_policy,
                                  self.gap_version)
        except BaseException as failure:
            try:
                self.store.fail_revision(ctx, build)
            except Exception as cleanup_failure:
                failure.add_note(f"Could not mark the failed video revision: {type(cleanup_failure).__name__}")
            raise
