"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  FileVideo,
  Loader2,
  RotateCcw,
  UploadCloud,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Badge, Button, Card, Input, Label, Progress, Textarea } from "@/components/ui";
import { cn, extractApiError, formatBytes } from "@/lib/utils";
import {
  abortMultipartUpload,
  completeMultipartUpload,
  completeVideoUpload,
  getMultipartPartUrl,
  getUploadUrl,
  initiateMultipartUpload,
  uploadVideoToS3WithProgress,
} from "@/services/videos";

const ACCEPTED_TYPES = ["video/mp4", "video/webm", "video/quicktime"];
const MAX_SIZE_BYTES = 500 * 1024 * 1024;
const MULTIPART_THRESHOLD_BYTES = 25 * 1024 * 1024;

type UploadPhase = "idle" | "preparing" | "uploading" | "verifying" | "success" | "error" | "cancelled";

export default function UploadPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const multipartRef = useRef<{ videoId: string; uploadId: string } | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [topic, setTopic] = useState("");
  const [language, setLanguage] = useState("en-US");
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [progress, setProgress] = useState(0);
  const [errorMessage, setErrorMessage] = useState("");
  const [uploadedVideoId, setUploadedVideoId] = useState<string | null>(null);

  function selectFile(candidate: File | null) {
    if (!candidate) return;
    if (!ACCEPTED_TYPES.includes(candidate.type)) {
      setErrorMessage("Unsupported file format. Please choose MP4, WebM or MOV.");
      return;
    }
    if (candidate.size <= 0 || candidate.size > MAX_SIZE_BYTES) {
      setErrorMessage("File must be between 1 byte and 500 MB.");
      return;
    }
    setErrorMessage("");
    setFile(candidate);
    setTitle((prev) => prev || candidate.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "));
    setPhase("idle");
    setProgress(0);
    setUploadedVideoId(null);
  }

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragging(false);
    selectFile(e.dataTransfer.files?.[0] ?? null);
  }

  async function handleUpload() {
    if (!file) return;
    setErrorMessage("");
    setProgress(0);
    const controller = new AbortController();
    abortRef.current = controller;

    const metadata = {
      title: title.trim() || file.name,
      description: description.trim() || undefined,
      topic: topic.trim() || undefined,
      language,
    };

    try {
      setPhase("preparing");
      let videoId: string;

      if (file.size >= MULTIPART_THRESHOLD_BYTES) {
        const init = await initiateMultipartUpload(file, metadata);
        videoId = init.videoId;
        multipartRef.current = { videoId, uploadId: init.uploadId };

        setPhase("uploading");
        const totalParts = Math.ceil(file.size / init.partSize);
        const uploadedParts: Array<{ partNumber: number; etag: string }> = [];

        for (let partNumber = 1; partNumber <= totalParts; partNumber++) {
          const start = (partNumber - 1) * init.partSize;
          const end = Math.min(file.size, start + init.partSize);
          const chunk = file.slice(start, end);
          const { uploadUrl } = await getMultipartPartUrl(videoId, init.uploadId, partNumber);
          const partResult = await uploadVideoToS3WithProgress(
            uploadUrl,
            chunk,
            file.type,
            (partPercent) => {
              const overall = Math.round((((partNumber - 1) + partPercent / 100) / totalParts) * 100);
              setProgress(overall);
            },
            controller.signal
          );
          if (!partResult.ok) {
            throw new Error(`Multipart upload failed on part ${partNumber}`);
          }
          uploadedParts.push({
            partNumber,
            etag: partResult.etag ?? `"part-${partNumber}"`,
          });
        }

        setPhase("verifying");
        await completeMultipartUpload(videoId, {
          uploadId: init.uploadId,
          parts: uploadedParts,
          ...metadata,
        });
        multipartRef.current = null;
      } else {
        const urlData = await getUploadUrl(file, metadata);
        videoId = urlData.videoId;

        setPhase("uploading");
        const result = await uploadVideoToS3WithProgress(
          urlData.uploadUrl,
          file,
          file.type,
          setProgress,
          controller.signal
        );
        if (!result.ok) {
          throw new Error(`Upload failed with HTTP ${result.status}`);
        }

        setPhase("verifying");
        await completeVideoUpload(videoId, metadata);
      }

      setProgress(100);
      setPhase("success");
      setUploadedVideoId(videoId);
      await queryClient.invalidateQueries({ queryKey: ["videos"] });
      toast.success("Video uploaded and queued for processing!");
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        setPhase("cancelled");
        if (multipartRef.current) {
          await abortMultipartUpload(multipartRef.current.videoId, multipartRef.current.uploadId).catch(
            () => undefined
          );
          multipartRef.current = null;
        }
        toast.info("Upload cancelled");
        return;
      }
      const msg = extractApiError(error, "Upload failed. Please try again.");
      setErrorMessage(msg);
      setPhase("error");
      toast.error(msg);
    } finally {
      abortRef.current = null;
    }
  }

  function handleCancel() {
    abortRef.current?.abort();
  }

  const isBusy = phase === "preparing" || phase === "uploading" || phase === "verifying";

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="font-display text-3xl font-bold tracking-tight">Upload a lesson</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Videos are uploaded privately to encrypted S3 storage using presigned URLs (automatic
          multipart upload for files above 25 MB).
        </p>
      </div>

      <Link className="block font-semibold underline" href="/dashboard/lessons">Upload PDF, paste a YouTube link or open your lessons</Link>
      <Card className="p-6 sm:p-8">
        {/* Drop Zone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            if (!isBusy) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
          onClick={() => !isBusy && inputRef.current?.click()}
          role="button"
          tabIndex={0}
          aria-label="Upload video file drop zone"
          onKeyDown={(e) => {
            if ((e.key === "Enter" || e.key === " ") && !isBusy) {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-10 text-center transition-all",
            dragging
              ? "border-primary bg-primary/10"
              : file
                ? "border-emerald-500/50 bg-emerald-500/5"
                : "border-border bg-muted/30 hover:border-primary/50 hover:bg-muted/60",
            isBusy && "pointer-events-none opacity-80"
          )}
        >
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED_TYPES.join(",")}
            className="sr-only"
            onChange={(e) => selectFile(e.target.files?.[0] ?? null)}
          />

          {file ? (
            <div className="flex flex-col items-center gap-2">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                <FileVideo className="h-6 w-6" aria-hidden="true" />
              </span>
              <p className="font-semibold">{file.name}</p>
              <div className="flex flex-wrap items-center justify-center gap-2 text-xs text-muted-foreground">
                <Badge variant="secondary">{formatBytes(file.size)}</Badge>
                <Badge variant="outline">{file.type}</Badge>
                {file.size >= MULTIPART_THRESHOLD_BYTES && (
                  <Badge variant="cyan">Multipart upload enabled</Badge>
                )}
              </div>
              {!isBusy && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setFile(null);
                    setTitle("");
                    setPhase("idle");
                    setProgress(0);
                  }}
                  className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-destructive"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                  Remove file
                </button>
              )}
            </div>
          ) : (
            <>
              <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                <UploadCloud className="h-7 w-7" aria-hidden="true" />
              </span>
              <p className="mt-4 text-base font-semibold">
                Drag and drop your video here, or click to browse
              </p>
              <p className="mt-1.5 text-sm text-muted-foreground">
                Supported formats: MP4, WebM, MOV &bull; Maximum size: 500 MB
              </p>
            </>
          )}
        </div>

        {/* Metadata fields */}
        <div className="mt-6 grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="video-title">Video Title</Label>
            <Input
              id="video-title"
              value={title}
              disabled={isBusy}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Introduction to Kinematics"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="video-topic">Topic / Subject</Label>
            <Input
              id="video-topic"
              value={topic}
              disabled={isBusy}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g., Physics, Calculus, Algorithms"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="video-language">Primary Language</Label>
            <select
              id="video-language"
              value={language}
              disabled={isBusy}
              onChange={(e) => setLanguage(e.target.value)}
              className="flex h-10 w-full rounded-xl border border-input bg-background px-3 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="en-US">English (US)</option>
              <option value="en-GB">English (UK)</option>
              <option value="en-IN">English (India)</option>
              <option value="hi-IN">Hindi (India)</option>
              <option value="es-US">Spanish</option>
              <option value="fr-FR">French</option>
              <option value="de-DE">German</option>
            </select>
          </div>

          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="video-description">Description (Optional)</Label>
            <Textarea
              id="video-description"
              value={description}
              disabled={isBusy}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Brief notes about what this lesson covers..."
            />
          </div>
        </div>

        {/* Status Feedback */}
        {errorMessage && (
          <div
            role="alert"
            className="mt-5 flex items-start gap-2.5 rounded-xl border border-destructive/30 bg-destructive/10 p-3.5 text-sm text-destructive"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{errorMessage}</span>
          </div>
        )}

        {(isBusy || phase === "success") && (
          <div className="mt-6 space-y-2 rounded-xl border border-border bg-muted/40 p-4" aria-live="polite">
            <div className="flex items-center justify-between text-sm font-medium">
              <span className="inline-flex items-center gap-2">
                {phase === "preparing" && (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin text-primary" />
                    Preparing secure upload...
                  </>
                )}
                {phase === "uploading" && (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin text-primary" />
                    Uploading to private S3 storage...
                  </>
                )}
                {phase === "verifying" && (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin text-violet-500" />
                    Verifying object &amp; creating processing job...
                  </>
                )}
                {phase === "success" && (
                  <>
                    <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    Upload verified &amp; processing started!
                  </>
                )}
              </span>
              <span className="font-mono text-xs">{progress}%</span>
            </div>
            <Progress value={progress} label="Video upload progress" />
          </div>
        )}

        {/* Action Buttons */}
        <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
          {isBusy && (
            <Button variant="outline" onClick={handleCancel}>
              Cancel Upload
            </Button>
          )}

          {(phase === "error" || phase === "cancelled") && file && (
            <Button variant="gradient" onClick={handleUpload}>
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Retry Upload
            </Button>
          )}

          {phase === "success" && uploadedVideoId ? (
            <>
              <Link href="/dashboard/videos">
                <Button variant="outline">Back to Library</Button>
              </Link>
              <Button variant="gradient" onClick={() => router.push(`/dashboard/videos/${uploadedVideoId}`)}>
                Open Video Workspace
              </Button>
            </>
          ) : (
            !isBusy &&
            phase !== "error" &&
            phase !== "cancelled" && (
              <Button
                variant="gradient"
                size="lg"
                disabled={!file}
                onClick={handleUpload}
              >
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                Upload &amp; Process Video
              </Button>
            )
          )}
        </div>
      </Card>
    </div>
  );
}
