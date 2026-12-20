"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  FileText,
  Headphones,
  Keyboard,
  Loader2,
  Maximize,
  MessageSquareText,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Search,
  Volume2,
  VolumeX,
} from "lucide-react";
import { toast } from "sonner";
import { Badge, Button, Card, Input, Progress, Skeleton, Switch } from "@/components/ui";
import { TutorPanel } from "@/components/video/tutor-panel";
import { useAudioDescriptionSync } from "@/hooks/use-audio-description-sync";
import { describeStage } from "@/lib/processing-stages";
import { cn, extractApiError, formatDuration, STATUS_META } from "@/lib/utils";
import {
  fetchVideoById,
  fetchVideoDescriptions,
  fetchVideoTranscript,
  retryProcessingJob,
} from "@/services/videos";
import { usePreferencesStore } from "@/stores/preferences.store";

function VideoWorkspaceContent() {
  const params = useParams<{ videoId: string }>();
  const videoId = params.videoId;
  const queryClient = useQueryClient();
  const { preferences, setPreferences } = usePreferencesStore();

  const videoRef = useRef<HTMLVideoElement>(null);
  const playerContainerRef = useRef<HTMLDivElement>(null);

  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [sideTab, setSideTab] = useState<"descriptions" | "transcript" | "tutor">("descriptions");
  const [transcriptSearch, setTranscriptSearch] = useState("");
  const [showShortcuts, setShowShortcuts] = useState(false);

  const videoQuery = useQuery({
    queryKey: ["video", videoId],
    queryFn: () => fetchVideoById(videoId),
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status && STATUS_META[status]?.isProcessing ? 3000 : false;
    },
  });

  const video = videoQuery.data;
  const isCompleted = video?.status === "completed";

  const descriptionsQuery = useQuery({
    queryKey: ["video-descriptions", videoId],
    queryFn: () => fetchVideoDescriptions(videoId),
    enabled: Boolean(videoId && (isCompleted || (video?.descriptionCount ?? 0) > 0)),
  });

  const transcriptQuery = useQuery({
    queryKey: ["video-transcript", videoId],
    queryFn: () => fetchVideoTranscript(videoId),
    enabled: Boolean(videoId && isCompleted),
  });

  const retryMutation = useMutation({
    mutationFn: (jobId: string) => retryProcessingJob(jobId),
    onSuccess: () => {
      toast.success("Processing job re-queued!");
      void queryClient.invalidateQueries({ queryKey: ["video", videoId] });
    },
    onError: (err) => toast.error(extractApiError(err, "Unable to retry job")),
  });

  const stage = describeStage(video?.latestJob?.currentStage);

  const pauseForDescription = useCallback(() => {
    videoRef.current?.pause();
  }, []);
  const resumeAfterDescription = useCallback(() => {
    videoRef.current?.play().catch(() => undefined);
  }, []);

  const adSync = useAudioDescriptionSync({
    descriptions: descriptionsQuery.data?.descriptions ?? [],
    enabled: preferences.audioDescriptionsEnabled,
    autoPlay: preferences.autoPlayDescriptions,
    volume: preferences.descriptionVolume,
    speechRate: preferences.speechRate,
    currentTime,
    isPlaying,
    pauseVideo: pauseForDescription,
    resumeVideo: resumeAfterDescription,
  });

  const togglePlay = useCallback(() => {
    const el = videoRef.current;
    if (!el) return;
    if (el.paused) {
      el.play().catch(() => undefined);
    } else {
      el.pause();
    }
  }, []);

  const seekTo = useCallback(
    (seconds: number) => {
      const el = videoRef.current;
      const max = duration || video?.duration || 0;
      const clamped = Math.max(0, max > 0 ? Math.min(max, seconds) : seconds);
      if (el) {
        el.currentTime = clamped;
      }
      setCurrentTime(clamped);
      adSync.handleSeek(clamped);
    },
    [adSync, duration, video?.duration]
  );

  const toggleFullscreen = useCallback(() => {
    const container = playerContainerRef.current;
    if (!container) return;
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => undefined);
    } else {
      container.requestFullscreen?.().catch(() => undefined);
    }
  }, []);

  // Keyboard shortcuts (ignored while typing inside inputs/textareas)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      switch (e.key.toLowerCase()) {
        case " ":
        case "k":
          e.preventDefault();
          togglePlay();
          break;
        case "arrowleft":
        case "j":
          e.preventDefault();
          seekTo(currentTime - 10);
          break;
        case "arrowright":
        case "l":
          e.preventDefault();
          seekTo(currentTime + 10);
          break;
        case "m":
          e.preventDefault();
          setMuted((m) => {
            if (videoRef.current) videoRef.current.muted = !m;
            return !m;
          });
          break;
        case "f":
          e.preventDefault();
          toggleFullscreen();
          break;
        case "d":
          e.preventDefault();
          setPreferences({ audioDescriptionsEnabled: !preferences.audioDescriptionsEnabled });
          break;
        case "?":
          e.preventDefault();
          setShowShortcuts((v) => !v);
          break;
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentTime, preferences.audioDescriptionsEnabled, seekTo, setPreferences, toggleFullscreen, togglePlay]);

  if (videoQuery.isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-64" />
        <div className="grid gap-6 lg:grid-cols-12">
          <Skeleton className="aspect-video lg:col-span-8" />
          <Skeleton className="h-[520px] lg:col-span-4" />
        </div>
      </div>
    );
  }

  if (videoQuery.isError || !video) {
    return (
      <Card className="p-10 text-center">
        <AlertCircle className="mx-auto mb-3 h-10 w-10 text-destructive" aria-hidden="true" />
        <h1 className="font-display text-xl font-bold">Video not found</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          It may have been deleted or you may not have access to this video.
        </p>
        <Link href="/dashboard/videos" className="mt-5 inline-block">
          <Button variant="outline">Back to Library</Button>
        </Link>
      </Card>
    );
  }

  const meta = STATUS_META[video.status] ?? STATUS_META.uploaded;
  const effectiveDuration = duration || video.duration || 1;
  const progressRatio = Math.min(100, (currentTime / effectiveDuration) * 100);
  const segments = (transcriptQuery.data?.transcript?.segments ?? []).filter((s) =>
    transcriptSearch.trim()
      ? s.text.toLowerCase().includes(transcriptSearch.toLowerCase())
      : true
  );

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <Link href="/dashboard/videos">
            <Button variant="ghost" size="icon" aria-label="Back to video library">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="font-display text-2xl font-bold tracking-tight">{video.title}</h1>
              <Badge className={cn("border", meta.className)}>
                {meta.isProcessing && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}
                {meta.label}
              </Badge>
            </div>
            {video.topic && (
              <p className="mt-0.5 text-xs text-muted-foreground">
                Topic: {video.topic} &bull; Language: {video.language}
              </p>
            )}
          </div>
        </div>

        <Button variant="outline" size="sm" onClick={() => setShowShortcuts((v) => !v)}>
          <Keyboard className="h-4 w-4" aria-hidden="true" />
          Shortcuts
        </Button>
      </div>

      {/* Live Processing / Failure Banner */}
      {meta.isProcessing && (
        <Card className="border-indigo-500/30 bg-indigo-500/5 p-4" role="status" aria-live="polite">
          <div className="flex items-center justify-between text-sm font-medium">
            <span className="inline-flex items-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-primary motion-reduce:animate-none" aria-hidden="true" />
              {stage.label}
            </span>
            <span className="text-xs text-muted-foreground">
              Step {stage.step} of {stage.total}
            </span>
          </div>
          <Progress
            value={(stage.step / stage.total) * 100}
            className="mt-2.5"
            aria-label={`Processing step ${stage.step} of ${stage.total}: ${stage.label}`}
          />
          <p className="mt-2 text-xs text-muted-foreground">
            Processing runs in the background. You can leave this page; it updates automatically.
          </p>
        </Card>
      )}

      {video.status === "completed" && video.analysisProvider?.review === "fixture" && (
        <Card className="border-amber-500/40 bg-amber-500/10 p-4" role="note">
          <p className="text-sm font-semibold">Test data, not real AI output</p>
          <p className="text-xs text-muted-foreground">
            This server runs with mock AI enabled. The descriptions below are fixed sample fixtures and do not
            describe this video.
          </p>
        </Card>
      )}

      {video.status === "completed" && video.analysisProvider?.review === "automatic" && (
        <p className="text-xs text-muted-foreground" role="note">
          Descriptions were generated automatically by {video.analysisProvider.model} and may contain errors. Timings are estimates.
        </p>
      )}

      {video.status === "failed" && (
        <Card className="border-destructive/30 bg-destructive/5 p-4" role="alert">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-sm">
              <p className="font-semibold text-destructive">Processing failed</p>
              <p className="text-xs text-muted-foreground">
                {video.latestJob?.errorMessage || "An error occurred during video processing."}
              </p>
            </div>
            {video.latestJob && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => retryMutation.mutate(video.latestJob!.jobId)}
                disabled={retryMutation.isPending}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry Job
              </Button>
            )}
          </div>
        </Card>
      )}

      {showShortcuts && (
        <Card className="p-4 text-xs">
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-muted-foreground">
            <span><kbd className="rounded border px-1.5 py-0.5 font-mono text-foreground">Space/K</kbd> Play/Pause</span>
            <span><kbd className="rounded border px-1.5 py-0.5 font-mono text-foreground">←/→</kbd> Seek ±10s</span>
            <span><kbd className="rounded border px-1.5 py-0.5 font-mono text-foreground">D</kbd> Toggle Audio Descriptions</span>
            <span><kbd className="rounded border px-1.5 py-0.5 font-mono text-foreground">M</kbd> Mute</span>
            <span><kbd className="rounded border px-1.5 py-0.5 font-mono text-foreground">F</kbd> Fullscreen</span>
          </div>
        </Card>
      )}

      {/* Main Workspace Grid */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Video Player + AD Control Bar */}
        <div className="space-y-4 lg:col-span-8">
          <div
            ref={playerContainerRef}
            className="overflow-hidden rounded-2xl border border-border bg-slate-950 text-white shadow-lg"
          >
            <div className="relative aspect-video bg-black">
              {video.playbackUrl ? (
                <video
                  ref={videoRef}
                  src={video.playbackUrl}
                  className="h-full w-full object-contain"
                  playsInline
                  preload="metadata"
                  onPlay={() => setIsPlaying(true)}
                  onPause={() => setIsPlaying(false)}
                  onLoadedMetadata={(e) => {
                    const el = e.currentTarget;
                    if (Number.isFinite(el.duration)) setDuration(el.duration);
                  }}
                  onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
                  onSeeked={(e) => {
                    const t = e.currentTarget.currentTime;
                    setCurrentTime(t);
                    adSync.handleSeek(t);
                  }}
                  onRateChange={(e) => setPlaybackRate(e.currentTarget.playbackRate)}
                  onClick={togglePlay}
                />
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-slate-400">
                  Video stream will appear here once upload completes.
                </div>
              )}

              {/* Active Audio Description Caption Overlay + Screen Reader Live Region */}
              <div
                aria-live="polite"
                className={cn(
                  "pointer-events-none absolute inset-x-4 bottom-4 transition-opacity",
                  preferences.audioDescriptionsEnabled && adSync.activeDescription
                    ? "opacity-100"
                    : "sr-only"
                )}
              >
                {adSync.activeDescription && (
                  <div className="mx-auto max-w-2xl rounded-xl border border-cyan-400/35 bg-slate-950/88 px-4 py-2.5 text-sm shadow-xl backdrop-blur-sm">
                    <span className="mr-2 font-mono text-[10px] uppercase tracking-wider text-cyan-300">
                      [{adSync.activeDescription.visualType}]
                    </span>
                    {adSync.activeDescription.description}
                  </div>
                )}
              </div>
            </div>

            {/* Custom Accessible Controls */}
            <div className="space-y-3 border-t border-white/10 bg-slate-950 p-4">
              {/* Timeline with Description Markers */}
              <div className="relative flex h-6 items-center">
                <input
                  type="range"
                  min={0}
                  max={effectiveDuration}
                  step={0.1}
                  value={currentTime}
                  aria-label="Seek video timeline"
                  onChange={(e) => seekTo(Number(e.target.value))}
                  className="relative z-10 h-1.5 w-full cursor-pointer accent-indigo-500"
                />
                {/* AD Marker Dots */}
                <div className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2">
                  {adSync.descriptions.map((d) => {
                    const left = Math.min(99, Math.max(0, (d.timestamp / effectiveDuration) * 100));
                    return (
                      <span
                        key={d.descriptionId}
                        title={`${formatDuration(d.timestamp)} — ${d.visualType}`}
                        style={{ left: `${left}%` }}
                        className="absolute -top-1.5 h-3 w-1.5 rounded-full bg-cyan-400/90"
                      />
                    );
                  })}
                </div>
                <span className="sr-only">Progress: {Math.round(progressRatio)}%</span>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-1.5">
                  <Button
                    variant="ghost"
                    size="icon"
                    className="text-white hover:bg-white/10"
                    onClick={togglePlay}
                    aria-label={isPlaying ? "Pause video" : "Play video"}
                  >
                    {isPlaying ? <Pause className="h-5 w-5" /> : <Play className="h-5 w-5" />}
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="text-white hover:bg-white/10"
                    onClick={() => seekTo(currentTime - 10)}
                    aria-label="Rewind 10 seconds"
                  >
                    <RotateCcw className="h-4 w-4" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="text-white hover:bg-white/10"
                    onClick={() => seekTo(currentTime + 10)}
                    aria-label="Forward 10 seconds"
                  >
                    <RotateCw className="h-4 w-4" />
                  </Button>
                  <span className="ml-2 font-mono text-xs text-slate-300">
                    {formatDuration(currentTime)} / {formatDuration(duration || video.duration)}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  {/* Volume */}
                  <div className="flex items-center gap-1.5">
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-white hover:bg-white/10"
                      aria-label={muted ? "Unmute video" : "Mute video"}
                      onClick={() => {
                        setMuted((m) => {
                          if (videoRef.current) videoRef.current.muted = !m;
                          return !m;
                        });
                      }}
                    >
                      {muted || volume === 0 ? (
                        <VolumeX className="h-4 w-4" />
                      ) : (
                        <Volume2 className="h-4 w-4" />
                      )}
                    </Button>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={muted ? 0 : volume}
                      aria-label="Video volume"
                      onChange={(e) => {
                        const v = Number(e.target.value);
                        setVolume(v);
                        setMuted(v === 0);
                        if (videoRef.current) {
                          videoRef.current.volume = v;
                          videoRef.current.muted = v === 0;
                        }
                      }}
                      className="hidden w-20 accent-indigo-400 sm:block"
                    />
                  </div>

                  {/* Playback Speed */}
                  <select
                    value={playbackRate}
                    aria-label="Playback speed"
                    onChange={(e) => {
                      const rate = Number(e.target.value);
                      setPlaybackRate(rate);
                      if (videoRef.current) videoRef.current.playbackRate = rate;
                    }}
                    className="h-8 rounded-lg border border-white/15 bg-slate-900 px-2 text-xs text-white"
                  >
                    {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((r) => (
                      <option key={r} value={r}>
                        {r}x
                      </option>
                    ))}
                  </select>

                  <Button
                    variant="ghost"
                    size="icon"
                    className="text-white hover:bg-white/10"
                    onClick={toggleFullscreen}
                    aria-label="Toggle fullscreen"
                  >
                    <Maximize className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            </div>
          </div>

          {/* Dedicated Audio Description Control Strip */}
          <Card className="p-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-cyan-500/12 text-cyan-600 dark:text-cyan-400">
                  <Headphones className="h-5 w-5" aria-hidden="true" />
                </span>
                <div>
                  <p className="text-sm font-semibold">Audio Descriptions</p>
                  <p className="text-xs text-muted-foreground">
                    {adSync.descriptions.length} synchronized visual cues available
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <div className="flex items-center gap-2 text-xs font-medium">
                  <span>{preferences.audioDescriptionsEnabled ? "ON" : "OFF"}</span>
                  <Switch
                    checked={preferences.audioDescriptionsEnabled}
                    label="Toggle audio descriptions"
                    onCheckedChange={(checked) =>
                      setPreferences({ audioDescriptionsEnabled: checked })
                    }
                  />
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  disabled={!adSync.previousDescription}
                  onClick={() =>
                    adSync.previousDescription && seekTo(adSync.previousDescription.timestamp)
                  }
                >
                  <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Prev
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!adSync.nextDescription}
                  onClick={() => adSync.nextDescription && seekTo(adSync.nextDescription.timestamp)}
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>

                <div className="hidden items-center gap-2 text-xs text-muted-foreground sm:flex">
                  <span>AD Vol</span>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={preferences.descriptionVolume}
                    aria-label="Audio description volume"
                    onChange={(e) =>
                      setPreferences({ descriptionVolume: Number(e.target.value) })
                    }
                    className="w-20 accent-cyan-500"
                  />
                </div>
              </div>
            </div>
          </Card>

          {video.description && (
            <Card className="p-5">
              <h2 className="font-display text-base font-semibold">About this lesson</h2>
              <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
                {video.description}
              </p>
            </Card>
          )}
        </div>

        {/* Right: Side Panel (Timeline / Transcript / Tutor) */}
        <Card className="flex h-[640px] flex-col p-4 lg:col-span-4">
          <div role="tablist" aria-label="Learning workspace panel" className="grid grid-cols-3 gap-1 rounded-xl bg-muted p-1">
            {(
              [
                { id: "descriptions", label: "Descriptions", icon: Headphones },
                { id: "transcript", label: "Transcript", icon: FileText },
                { id: "tutor", label: "Tutor", icon: MessageSquareText },
              ] as const
            ).map((tab) => {
              const Icon = tab.icon;
              const selected = sideTab === tab.id;
              return (
                <button
                  key={tab.id}
                  id={`workspace-tab-${tab.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls="workspace-tabpanel"
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setSideTab(tab.id)}
                  onKeyDown={(e) => {
                    const order = ["descriptions", "transcript", "tutor"] as const;
                    const index = order.indexOf(tab.id);
                    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
                    if (!step) return;
                    e.preventDefault();
                    const nextId = order[(index + step + order.length) % order.length];
                    setSideTab(nextId);
                    document.getElementById(`workspace-tab-${nextId}`)?.focus();
                  }}
                  className={cn(
                    "inline-flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs font-medium transition-colors cursor-pointer",
                    selected
                      ? "bg-card text-foreground shadow-xs"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          <div
            id="workspace-tabpanel"
            role="tabpanel"
            aria-labelledby={`workspace-tab-${sideTab}`}
            tabIndex={0}
            className="mt-4 min-h-0 flex-1 overflow-hidden"
          >
            {/* Tab 1: Audio Descriptions Timeline */}
            {sideTab === "descriptions" && (
              <div className="h-full space-y-2.5 overflow-y-auto pr-1">
                {adSync.descriptions.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center px-4 text-center text-sm text-muted-foreground">
                    <Headphones className="mb-2 h-8 w-8 opacity-40" aria-hidden="true" />
                    <p>No audio descriptions yet.</p>
                    <p className="mt-1 text-xs">
                      Descriptions appear here once processing completes.
                    </p>
                  </div>
                ) : (
                  adSync.descriptions.map((desc) => {
                    const isActive =
                      adSync.activeDescription?.descriptionId === desc.descriptionId;
                    return (
                      <div
                        key={desc.descriptionId}
                        className={cn(
                          "rounded-xl border p-3 transition-colors",
                          isActive
                            ? "border-cyan-500/50 bg-cyan-500/10"
                            : "border-border bg-card hover:border-primary/40"
                        )}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => seekTo(desc.timestamp)}
                            className="font-mono text-xs font-semibold text-primary hover:underline cursor-pointer"
                          >
                            {formatDuration(desc.timestamp)}
                          </button>
                          <div className="flex items-center gap-1.5">
                            <Badge variant="outline" className="text-[10px]">
                              {desc.visualType}
                            </Badge>
                            <Button
                              variant="ghost"
                              size="icon"
                              className="h-7 w-7"
                              aria-label={`Replay description at ${formatDuration(desc.timestamp)}`}
                              onClick={() => adSync.replayDescription(desc)}
                            >
                              <Volume2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-foreground">
                          {desc.description}
                        </p>
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {/* Tab 2: Interactive Transcript */}
            {sideTab === "transcript" && (
              <div className="flex h-full flex-col gap-3">
                <div className="relative">
                  <Search
                    className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <Input
                    value={transcriptSearch}
                    onChange={(e) => setTranscriptSearch(e.target.value)}
                    placeholder="Search transcript..."
                    aria-label="Search transcript"
                    className="h-9 pl-8 text-xs"
                  />
                </div>
                <div className="flex-1 space-y-2 overflow-y-auto pr-1">
                  {segments.length === 0 ? (
                    <div className="flex h-full flex-col items-center justify-center px-4 text-center text-sm text-muted-foreground">
                      <FileText className="mb-2 h-8 w-8 opacity-40" aria-hidden="true" />
                      <p>No transcript segments available.</p>
                    </div>
                  ) : (
                    segments.map((seg) => {
                      const active =
                        currentTime >= seg.startTime && currentTime <= seg.endTime;
                      return (
                        <button
                          key={seg.id}
                          type="button"
                          onClick={() => seekTo(seg.startTime)}
                          className={cn(
                            "w-full rounded-xl border p-3 text-left transition-colors cursor-pointer",
                            active
                              ? "border-primary/50 bg-primary/10"
                              : "border-border hover:bg-muted/50"
                          )}
                        >
                          <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                            <span className="font-mono font-semibold text-primary">
                              {formatDuration(seg.startTime)}
                            </span>
                            {seg.speaker && <span>{seg.speaker}</span>}
                          </div>
                          <p className="mt-1 text-xs leading-relaxed text-foreground">
                            {seg.text}
                          </p>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            {/* Tab 3: Tutor Integration Proxy UI */}
            {sideTab === "tutor" && (
              <TutorPanel
                videoId={videoId}
                currentTimestamp={currentTime}
                onSeekTo={seekTo}
              />
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}

export default function VideoWorkspacePage() {
  return (
    <Suspense fallback={<Skeleton className="h-[600px] w-full" />}>
      <VideoWorkspaceContent />
    </Suspense>
  );
}
