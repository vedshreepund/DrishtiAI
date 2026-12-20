export type VideoStatus =
  | "pending_upload"
  | "uploaded"
  | "queued"
  | "processing"
  | "transcribing"
  | "analyzing"
  | "synthesizing"
  | "completed"
  | "failed";

export type JobStage =
  | "queued"
  | "downloading"
  | "extracting_media"
  | "transcribing"
  | "awaiting_ai_analysis"
  | "validating_descriptions"
  | "synthesizing_audio"
  | "completed"
  | "failed";

export type VisualType =
  | "diagram"
  | "graph"
  | "equation"
  | "code"
  | "table"
  | "slide_text"
  | "demonstration"
  | "animation"
  | "scene"
  | "other";

export type DescriptionVerbosity = "concise" | "standard" | "detailed";

export interface UserPreferences {
  theme: "light" | "dark" | "system";
  audioDescriptionsEnabled: boolean;
  autoPlayDescriptions: boolean;
  voiceId: string;
  speechRate: number;
  descriptionVolume: number;
  verbosity: DescriptionVerbosity;
  highContrast: boolean;
  reducedMotion: boolean;
  fontSize: "normal" | "large" | "xlarge";
  emailNotifications: boolean;
  processingAlerts: boolean;
}

export interface UserRecord {
  userId: string;
  email: string;
  name: string;
  role: "learner" | "educator" | "admin";
  preferences: UserPreferences;
  createdAt: string;
  updatedAt: string;
}

export interface VideoRecord {
  videoId: string;
  userId: string;
  title: string;
  description: string;
  topic?: string;
  language: string;
  originalObjectKey: string;
  thumbnailObjectKey?: string;
  transcriptObjectKey?: string;
  manifestObjectKey?: string;
  audioObjectKey?: string;
  duration: number;
  fileSize: number;
  contentType: string;
  status: VideoStatus;
  processingJobId?: string;
  descriptionCount: number;
  /** Which AI produced the stored descriptions (fixture data is labelled, never silent). */
  analysisProvider?: { name: string; model: string; review: "automatic" | "human" | "fixture" };
  width?: number;
  height?: number;
  createdAt: string;
  updatedAt: string;
}

export interface ProcessingJobRecord {
  jobId: string;
  videoId: string;
  userId: string;
  status: VideoStatus;
  currentStage: JobStage;
  progressPercent: number;
  idempotencyKey: string;
  executionArn?: string;
  transcribeJobName?: string;
  retryCount: number;
  errorCode?: string;
  errorMessage?: string;
  startedAt?: string;
  completedAt?: string;
  createdAt: string;
  updatedAt: string;
}

export interface AudioDescriptionRecord {
  descriptionId: string;
  videoId: string;
  userId: string;
  timestamp: number;
  endTimestamp: number;
  description: string;
  visualType: VisualType;
  /** Model-reported confidence; null when the provider gives none (never invented). */
  confidence: number | null;
  importance: number;
  requiresDescription: boolean;
  reason: string;
  evidence: {
    frameObjectKey: string;
    transcriptStart: number;
    transcriptEnd: number;
    transcriptExcerpt?: string;
  };
  /** pause_video: pause the lesson while this plays; verified_silence: fits a verified narration gap. */
  playbackPolicy?: "pause_video" | "verified_silence";
  /** Provider provenance. The human value is reserved for historical video records. */
  reviewState?: "automatic" | "human" | "fixture";
  audioDurationMs?: number;
  audioObjectKey?: string;
  audioStatus: "pending" | "ready" | "skipped" | "failed";
  createdAt: string;
}

export interface TranscriptSegment {
  id: string;
  startTime: number;
  endTime: number;
  text: string;
  speaker?: string;
  confidence?: number;
}

export interface TranscriptDocument {
  schemaVersion: "1.0";
  videoId: string;
  language: string;
  /** Where the text came from; mock transcripts are labelled so they are never mistaken for ASR output. */
  provider?: "amazon-transcribe" | "mock" | "none";
  fullText: string;
  segments: TranscriptSegment[];
  generatedAt: string;
}

export interface TutorCitation {
  type: "transcript" | "description" | "frame";
  timestamp: number;
  excerpt: string;
  referenceId?: string;
}

export interface TutorMessage {
  messageId: string;
  role: "user" | "assistant";
  content: string;
  timestamp?: number;
  citations?: TutorCitation[];
  followUpQuestions?: string[];
  createdAt: string;
}

export interface TutorConversationRecord {
  conversationId: string;
  videoId: string;
  userId: string;
  title: string;
  messages: TutorMessage[];
  createdAt: string;
  updatedAt: string;
}

export interface AuthenticatedUser {
  userId: string;
  email: string;
  name: string;
  role: "learner" | "educator" | "admin";
  groups: string[];
  tokenUse?: "id" | "access" | "mock";
}

export const DEFAULT_USER_PREFERENCES: UserPreferences = {
  theme: "system",
  audioDescriptionsEnabled: true,
  autoPlayDescriptions: true,
  voiceId: "Joanna",
  speechRate: 1.0,
  descriptionVolume: 0.9,
  verbosity: "standard",
  highContrast: false,
  reducedMotion: false,
  fontSize: "normal",
  emailNotifications: true,
  processingAlerts: true,
};
