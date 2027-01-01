"use client";

import type { Message } from "@langchain/langgraph-sdk";
import { useQueryClient } from "@tanstack/react-query";
import type { ChatStatus } from "ai";
import {
  CheckIcon,
  ChevronDownIcon,
  CpuIcon,
  GaugeIcon,
  Loader2Icon,
  PaperclipIcon,
  SparklesIcon,
  TargetIcon,
  Undo2Icon,
  XIcon,
} from "lucide-react";
import {
  useCallback,
  useId,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ChangeEvent,
  type ComponentProps,
  type ClipboardEvent,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import { flushSync } from "react-dom";
import { toast } from "sonner";

import {
  PromptInput,
  PromptInputActionMenu,
  PromptInputActionMenuTrigger,
  PromptInputActionMenuContent,
  PromptInputActionMenuItem,
  PromptInputAttachments,
  PromptInputButton,
  PromptInputFooter,
  PromptInputHeader,
  PromptInputSubmit,
  PromptInputTextarea,
  PromptInputTools,
  usePromptInputAttachments,
  usePromptInputController,
  type PromptInputMessage,
} from "@/components/ai-elements/prompt-input";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import type { Agent } from "@/core/agents/types";
import { fetch } from "@/core/api/fetcher";
import {
  collectThreadArtifactPaths,
  urlOfArtifact,
} from "@/core/artifacts/utils";
import { useAuth } from "@/core/auth/AuthProvider";
import { getBackendBaseURL } from "@/core/config";
import {
  buildConversationReferenceMetadata,
  type ConversationReference,
} from "@/core/conversation-references";
import {
  MAX_WORKER_REFERENCES,
  type WorkerReference,
} from "@/core/coordination";
import {
  extensionMentionId,
  MAX_EXTENSION_MENTIONS,
} from "@/core/extensions/mentions";
import { useConversationReferencesCapability } from "@/core/features/hooks";
import { useI18n } from "@/core/i18n/hooks";
import { polishInputDraft } from "@/core/input-polish/api";
import {
  isHiddenFromUIMessage,
  type FileInMessage,
} from "@/core/messages/utils";
import { useModels } from "@/core/models/hooks";
import {
  getResolvedMode,
  type InputMode,
  type ReasoningEffortValue,
  reasoningEffortForMode,
  resolveReasoningEffort,
} from "@/core/models/reasoning";
import { attachProjectDocument } from "@/core/projects/api";
import {
  retireProjectAttachments,
  useStagedProjectAttachments,
} from "@/core/projects/composer-attach";
import {
  getThreadEffortOverride,
  getThreadModelSnapshot,
  getSavedContextSnapshot,
  reconcileThreadEffort,
  subscribe,
} from "@/core/settings/store";
import {
  buildReferenceMessageMetadata,
  type SidecarContext,
} from "@/core/sidecar";
import { parseSlashSkillReference } from "@/core/skills";
import { useSkills } from "@/core/skills/hooks";
import { skillDisplayName } from "@/core/skills/visibility";
import { requestSuggestion } from "@/core/suggestions/api";
import { useSuggestionsConfig } from "@/core/suggestions/hooks";
import {
  moveSuggestionTemplatePlaceholder,
  moveSuggestionTemplatePlaceholderThroughEdits,
  SuggestionTemplateEditHistory,
  type SuggestionTemplatePlaceholder,
} from "@/core/suggestions/placeholders";
import type {
  AgentThreadContext,
  ArtifactEntry,
  GoalState,
} from "@/core/threads";
import { compactThreadContext } from "@/core/threads/api";
import {
  buildComposerDraftKey,
  clearComposerDraft,
  getSessionComposerDraftStorage,
  onWorkerDraftReceipt,
  readComposerDraft,
  resolveComposerDraft,
  retireSentComposerDraft,
  type ComposerDraft,
  type ComposerDraftArtifactReference,
  writeComposerDraft,
} from "@/core/threads/composer-draft";
import type { SendMessageOptions } from "@/core/threads/hooks";
import type { RunInputMode } from "@/core/threads/run-inputs";
import { threadTokenUsageQueryKey } from "@/core/threads/token-usage";
import type { ContextUsageBreakdown } from "@/core/threads/token-usage";
import { textOfMessage } from "@/core/threads/utils";
import {
  formatUploadSize,
  splitUnsupportedUploadFiles,
  useUploadLimits,
  validateUploadLimits,
  type UploadLimits,
  type UploadLimitViolation,
} from "@/core/uploads";
import { AttachmentUploadSession } from "@/core/uploads/attachment-upload-session";
import { getFileName } from "@/core/utils/files";
import { uuid } from "@/core/utils/uuid";
import {
  appendSpeechTranscript,
  getSpeechRecognitionConstructor,
  getSpeechRecognitionLanguage,
  mapSpeechRecognitionError,
  readSpeechRecognitionTranscript,
  shouldRestartSpeechRecognition,
  type BrowserSpeechRecognition,
  type SpeechRecognitionErrorKind,
} from "@/core/voice-input/speech-recognition";
import { isCompositionConfirmEnter, isIMEComposing } from "@/lib/ime";
import { cn } from "@/lib/utils";

import {
  ARTIFACT_REFERENCE_REQUEST_EVENT,
  type ArtifactReferenceRequest,
} from "./artifacts/artifact-reference-event";
import { requestComposerAttachmentPreview } from "./artifacts/composer-attachment-preview-event";
import {
  CECE_COMPOSER_ASSET_ROOT,
  ComposerAssetIcon,
  composerFileIcon,
  composerModelIcon,
} from "./cecemate/composer-assets";
import { ContextUsageRing } from "./context-usage-ring";
import { useMaybeWorkerPanel } from "./coordination/context";
import { InputAttachment } from "./input-attachment";
import {
  abortGoalRequest,
  beginGoalRequest,
  canPolishInput,
  createGoalRequestState,
  findSuggestionTemplatePlaceholder,
  finishGoalRequest,
  filterSkillsForAgent,
  getInputSubmitAction,
  getLeadingSlashCommandQuery,
  getMatchingSlashCommands,
  type GoalCommand,
  isAbortError,
  isCurrentGoalRequest,
  isGoalObjectiveTooLong,
  MAX_GOAL_OBJECTIVE_CHARS,
  readGoalResponseError,
  startsRun,
  type SlashCommandSuggestion,
} from "./input-box-helpers";
import {
  extensionMentionMetadata,
  INLINE_REFERENCE_CLIPBOARD_TYPE,
  inlineReferences,
  moveReferenceCaretAcrossChip,
  reconcileConversationReferences,
  MAX_EXPLICIT_SKILLS,
  referenceToken,
  readableReferences,
  polishTextWithReferences,
  workerReferenceMetadata,
  readReferenceClipboard,
  restoreReferenceLabels,
  readReferenceEditor,
  referenceEditorClipboardHtml,
  referenceCaret,
  referenceSelection,
  findUniqueTextOutsideReferences,
  focusReferenceAt,
  focusReferenceAtPoint,
  renderReferenceEditor,
  selectReferenceForDeletion,
  selectedReferenceEditorText,
  textWithoutReferences,
  type InlineReference,
} from "./mentions/inline-references";
import {
  MentionPicker,
  type MentionPickerHandle,
  type MentionSelection,
} from "./mentions/mention-picker";
import { prepareSkillMessage } from "./mentions/message-skills";
import { getMentionQuery, type MentionQuery } from "./mentions/query";
import { useThread } from "./messages/context";
import {
  ModelPicker,
  ModelPickerContent,
  ModelPickerTrigger,
} from "./model-picker-content";
import { ReferenceAttachmentSummary, useMaybeSidecar } from "./sidecar";
import { textOnlyPromptEvents } from "./text-only-prompt-events";
import {
  normalizeGoalStatusRead,
  type GoalChangeKind,
} from "./use-active-goal";

const COMPOSER_DRAFT_SAVE_DELAY_MS = 300;
// Enable once the Gateway supports web_search_enabled on human messages.
const WEB_SEARCH_AVAILABLE = false;

const IMAGE_FILE_EXTENSION = /\.(?:avif|bmp|gif|jpe?g|png|svg|webp)$/i;

function isImageFile(filename: string, mediaType?: string | null) {
  return mediaType?.toLowerCase().startsWith("image/") === true
    ? true
    : IMAGE_FILE_EXTENSION.test(filename);
}

const CECE_MATE_MODE_OPTIONS: ReadonlyArray<{
  value: InputMode;
  label: string;
  description: string;
  icon: "mode-fast.svg" | "mode-thinking.svg" | "mode-research.svg";
}> = [
  {
    value: "flash",
    label: "快速响应",
    description: "适合轻量问答和快速处理",
    icon: "mode-fast.svg" as const,
  },
  {
    value: "thinking",
    label: "思考模式",
    description: "先分析再回答，兼顾速度与质量",
    icon: "mode-thinking.svg" as const,
  },
  {
    value: "pro",
    label: "深度研究",
    description: "适合需要多步推理的复杂任务",
    icon: "mode-research.svg" as const,
  },
];

/** A `/goal` request either saved, failed (toast shown), or went stale. */
type GoalCommandResult = "saved" | "failed" | "stale";

function focusContentEditableEnd(element: HTMLElement | null) {
  if (!element) {
    return;
  }

  element.focus({ preventScroll: true });
  const selection = window.getSelection();
  if (!selection) {
    return;
  }

  const range = document.createRange();
  const trailingNode = element.lastChild;
  if (trailingNode?.nodeType === Node.TEXT_NODE) {
    range.setStart(trailingNode, trailingNode.textContent?.length ?? 0);
  } else {
    range.setStart(element, element.childNodes.length);
  }
  range.collapse(true);
  selection.removeAllRanges();
  selection.addRange(range);
}

function insertPlainTextAtSelection(container: HTMLElement, text: string) {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) {
    return false;
  }

  const range = selection.getRangeAt(0);
  const ancestor = range.commonAncestorContainer;
  if (ancestor !== container && !container.contains(ancestor)) {
    return false;
  }

  range.deleteContents();
  const node = document.createTextNode(text);
  range.insertNode(node);
  range.setStartAfter(node);
  range.setEndAfter(node);
  selection.removeAllRanges();
  selection.addRange(range);
  return true;
}

function writeReferenceClipboard(data: DataTransfer, text: string) {
  data.setData(INLINE_REFERENCE_CLIPBOARD_TYPE, text);
  data.setData("text/plain", readableReferences(text));
  data.setData("text/html", referenceEditorClipboardHtml(text));
}

function escapeXmlAttribute(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

export type InputBoxSubmitOptions = {
  attachmentUploads?: AttachmentUploadSession;
  workerRequestId?: string;
  resolvedSelection?: SendMessageOptions["resolvedSelection"];
  additionalKwargs?: Record<string, unknown>;
  additionalInputMessages?: Message[];
  /** Thread IDs attached through the conversation picker; sent as run context. */
  conversationReferences?: string[];
  onSent?: () => void;
};

type VoiceRecognitionStartOptions = {
  focusAfterStart?: boolean;
};

function buildHiddenConversationQuoteMessage({
  contexts,
}: {
  contexts: SidecarContext[];
}): Message {
  return {
    type: "human",
    content: [
      {
        type: "text",
        text: [
          contexts.length === 1
            ? "The user added the following quoted context to this conversation."
            : `The user added the following ${contexts.length} quoted contexts to this conversation.`,
          "Use the referenced_message blocks as reference material for the user's next message.",
          "",
          ...contexts.flatMap((context, index) =>
            [
              `<referenced_message index="${index + 1}" label="${escapeXmlAttribute(
                context.label,
              )}">`,
              `Role: ${context.role === "user" ? "User" : "Assistant"}`,
              context.messageId ? `Message ID: ${context.messageId}` : null,
              "",
              context.content,
              "</referenced_message>",
              "",
            ].filter((line): line is string => line !== null),
          ),
        ]
          .filter((line): line is string => line !== null)
          .join("\n"),
      },
    ],
    additional_kwargs: {
      hide_from_ui: true,
      conversation_quote_context: true,
      // Keep ids/roles/count 1:1 parallel with `contexts` so consumers can zip
      // them safely; do not dedupe ids here.
      referenced_message_ids: contexts.map(
        (context) => context.messageId ?? "",
      ),
      referenced_message_roles: contexts.map((context) => context.role),
      quote_context_count: contexts.length,
    },
  } as Message;
}

export function InputBox({
  className,
  disabled,
  autoFocus,
  status = "ready",
  context,
  extraHeader,
  isWelcomeMode,
  homeLayout = false,
  threadId,
  draftThreadId = threadId,
  projectId,
  draftAgentName,
  defaultModelName,
  agentReasoning,
  inputLocked,
  managedWorkerMode = false,
  contextUsageBreakdown = null,
  contextUsageEnabled = false,
  onContextUsageOpen,
  knowledgeScopeControl,
  initialValue,
  onContextChange,
  onGoalChange,
  onPrepareThread,
  onReferenceFileAttached,
  onMouseDown,
  onSubmit,
  onBusySubmit,
  onStop,
  canStopStreaming = true,
  canCreateRuns = true,
  workerTaskId,
  agentSkillNames,
  agentSkillsLoading = false,
  draftRequest,
  ...props
}: Omit<ComponentProps<typeof PromptInput>, "onSubmit"> & {
  assistantId?: string | null;
  status?: ChatStatus;
  disabled?: boolean;
  workerTaskId?: string;
  context: Omit<
    AgentThreadContext,
    "thread_id" | "is_plan_mode" | "thinking_enabled" | "subagent_enabled"
  > & {
    mode: "flash" | "thinking" | "pro" | "ultra" | undefined;
    reasoning_effort?: ReasoningEffortValue;
  };
  extraHeader?: React.ReactNode;
  /**
   * Whether to render the input in welcome layout (vertically centered,
   * with hero + quick action suggestions).  This is purely a visual flag,
   * decoupled from "the backend has created the thread" — see issue #2746.
   */
  isWelcomeMode?: boolean;
  homeLayout?: boolean;
  threadId: string;
  draftThreadId?: string;
  projectId?: string | null;
  draftAgentName?: string | null;
  agentSkillNames?: string[] | null;
  agentSkillsLoading?: boolean;
  draftRequest?: {
    id: number;
    text: string;
  } | null;
  /**
   * The active custom agent's configured default model, if any. Used as the
   * auto-selection fallback so an agent chat honors the agent's own default
   * model instead of silently snapping to the first configured model
   * (issue #4336). ``null`` / undefined = no agent default → use models[0].
   */
  defaultModelName?: string | null;
  inputLocked?: boolean;
  managedWorkerMode?: boolean;
  contextUsageBreakdown?: ContextUsageBreakdown | null;
  contextUsageEnabled?: boolean;
  onContextUsageOpen?: () => void;
  agentReasoning?: Pick<Agent, "thinking_enabled" | "reasoning_effort"> | null;
  /** Optional knowledge-scope control rendered directly after mode. */
  knowledgeScopeControl?: React.ReactNode;
  initialValue?: string;
  onContextChange?: (
    // Explicit selections contain only the fields changed by that action,
    // never the whole thread-resolved context (which may override the account).
    context: Partial<
      Omit<
        AgentThreadContext,
        "thread_id" | "is_plan_mode" | "thinking_enabled" | "subagent_enabled"
      > & {
        mode: "flash" | "thinking" | "pro" | "ultra" | undefined;
        reasoning_effort?: ReasoningEffortValue;
      }
    >,
    options?: { automatic: boolean },
  ) => void;
  onGoalChange?: (goal: GoalState | null, kind: GoalChangeKind) => void;
  /**
   * Prepare a not-yet-materialized thread before a builtin command creates
   * it server-side. The `/goal <condition>` PUT endpoint materializes a
   * missing thread row itself, so a project-scoped new chat uses this to
   * assign membership first — the later idempotent thread create would
   * otherwise return that unassigned row without the project. Only runs for
   * goal-set: status/clear never create a thread server-side. Rejecting
   * aborts the command and keeps the composer's text for a retry.
   */
  onPrepareThread?: () => void | Promise<void>;
  /** Move a prepared new project chat to its durable URL after file ingestion. */
  onReferenceFileAttached?: () => void;
  onSubmit?: (
    message: PromptInputMessage,
    options?: InputBoxSubmitOptions,
  ) => void | Promise<void>;
  onStop?: () => void;
  onBusySubmit?: (
    text: string,
    mode: RunInputMode,
    files: File[],
  ) => Promise<unknown>;
  /**
   * Whether the caller's role holds `runs:cancel` (RFC #4063 Phase 4).
   * Defaults to true so callers that don't resolve permissions (pre-Phase-4
   * backends, storybook) keep today's behavior; the Gateway route guard
   * stays the enforcement point.
   */
  canStopStreaming?: boolean;
  /**
   * Whether the caller's role holds `runs:create` (RFC #4063 Phase 4).
   * Defaults to true so callers that don't resolve permissions (pre-Phase-4
   * backends, storybook) keep today's behavior; the Gateway route guard
   * stays the enforcement point.
   */
  canCreateRuns?: boolean;
}) {
  const { locale, t } = useI18n();
  const [selectedRunInputMode, setRunInputMode] =
    useState<RunInputMode>("queue");
  const runInputMode = managedWorkerMode ? "queue" : selectedRunInputMode;
  const [runInputSending, setRunInputSending] = useState(false);
  const runInputInFlight = useRef(false);
  const canSendBusyInput = !!onBusySubmit && canCreateRuns;
  useEffect(() => setRunInputMode("queue"), [threadId]);
  const queryClient = useQueryClient();
  const mentionListId = useId();
  const mentionPickerRef = useRef<MentionPickerHandle>(null);
  const [activeMentionOption, setActiveMentionOption] = useState<
    string | undefined
  >();
  const conversationCapability = useConversationReferencesCapability();
  const [mentionQuery, setMentionQuery] = useState<MentionQuery | null>(null);
  const [mentionButtonOpen, setMentionButtonOpen] = useState(false);
  const [mentionBusy, setMentionBusy] = useState(false);
  const [mentionPlacement, setMentionPlacement] = useState({
    above: true,
    maxHeight: 400,
  });
  const [mentionError, setMentionError] = useState<string | null>(null);
  const mentionEpoch = useRef(0);
  const mentionInFlight = useRef(false);
  const dismissedMention = useRef<string | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [welcomeModeSelection, setWelcomeModeSelection] =
    useState<InputMode | null>(null);
  const { models } = useModels();
  const { user } = useAuth();
  const { thread, isMock } = useThread();
  const [webSearchEnabled, setWebSearchEnabled] = useState(false);
  const [draftArtifactReferences, setDraftArtifactReferences] = useState<
    ComposerDraftArtifactReference[]
  >([]);
  const artifacts = useMemo<ArtifactEntry[]>(() => {
    const toolArtifacts = thread.values?.tool_artifacts ?? [];
    const artifactPaths = collectThreadArtifactPaths(
      Array.isArray(thread.values?.artifacts) ? thread.values.artifacts : [],
      thread.messages,
    );
    const knownPaths = new Set(
      toolArtifacts.map((artifact) => artifact.real_ref),
    );
    return [
      ...toolArtifacts,
      ...artifactPaths
        .filter((filepath) => !knownPaths.has(filepath))
        .map((filepath, index) => ({
          handle: `legacy:${filepath}`,
          tool_name: "present_files",
          tool_call_id: "",
          call_index: index,
          artifact_type: "file",
          display_name: getFileName(filepath),
          real_ref: filepath,
        })),
      ...draftArtifactReferences
        .filter(
          (reference) =>
            !toolArtifacts.some((artifact) => artifact.handle === reference.id),
        )
        .map((reference, index) => ({
          handle: reference.id,
          tool_name: "skill_starter",
          tool_call_id: "",
          call_index: artifactPaths.length + index,
          artifact_type: "file",
          display_name: reference.label,
          real_ref: reference.path,
        })),
    ];
  }, [
    draftArtifactReferences,
    thread.messages,
    thread.values?.artifacts,
    thread.values?.tool_artifacts,
  ]);
  const { attachments, textInput } = usePromptInputController();
  const setTextInput = textInput.setInput;
  const sidecar = useMaybeSidecar();
  const attachmentParts = attachments.files;
  // References belong to the draft and clear only when its send proceeds.
  const [conversationReferences, setConversationReferences] = useState<
    ConversationReference[]
  >([]);

  useLayoutEffect(() => {
    mentionEpoch.current += 1;
    mentionInFlight.current = false;
    setMentionBusy(false);
    setMentionQuery(null);
    setMentionButtonOpen(false);
    setMentionError(null);
    return () => {
      mentionEpoch.current += 1;
    };
  }, [threadId, projectId]);
  const removeAttachment = attachments.remove;
  // Project documents attached from the shelf arrive already ingested
  // thread-side (spec §9): the composer shows them as completed attachments
  // and includes them in the next send without a re-upload. Staged only on
  // attach success; the hook consumes the staged entry once per thread and
  // keeps it across a Strict-Mode effect replay.
  const [projectAttachments, setProjectAttachments] =
    useStagedProjectAttachments(threadId);
  const {
    skills,
    isLoading: skillsLoading,
    isFetching: skillsFetching,
    error: skillsError,
    refetch: refetchSkills,
  } = useSkills();
  const { data: uploadLimits } = useUploadLimits(threadId);
  const promptRootRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const inlineSkillTextRef = useRef<HTMLSpanElement | null>(null);
  const inlineSkillComposingRef = useRef(false);
  const focusAfterDraftHydrationRef = useRef(false);
  const composerCaretRef = useRef<number | null>(null);
  useLayoutEffect(() => {
    composerCaretRef.current = null;
  }, [threadId]);
  const inlineRefs = useMemo(
    () => inlineReferences(textInput.value),
    [textInput.value],
  );
  const workerPanel = useMaybeWorkerPanel();
  const allowWorkerReferences =
    !managedWorkerMode &&
    workerPanel?.allowWorkerReferences === true &&
    !(status === "streaming" && onBusySubmit);
  const workers = allowWorkerReferences ? workerPanel?.tasks : undefined;
  const registerReferenceTarget = workerPanel?.registerReferenceTarget;
  const selectedWorkers = useMemo(
    () => [
      ...new Set(
        inlineRefs.filter((ref) => ref.kind === "worker").map((ref) => ref.id),
      ),
    ],
    [inlineRefs],
  );

  const inlineAttachmentItems = useMemo(
    () => [
      ...attachmentParts.map((attachment) => ({
        id: `local:${attachment.id}`,
        label: attachment.filename?.length ? attachment.filename : "附件",
      })),
      ...projectAttachments
        .filter((attachment) => !attachment.source_document_id)
        .map((attachment) => ({
          id: `project:${attachment.virtual_path}`,
          label: attachment.filename,
        })),
    ],
    [attachmentParts, projectAttachments],
  );
  const inlineReferenceImagePreviews = useMemo(() => {
    const previews = new Map<string, string>();
    for (const attachment of attachmentParts) {
      if (
        attachment.url &&
        isImageFile(attachment.filename ?? "", attachment.mediaType)
      ) {
        previews.set(`attachment:local:${attachment.id}`, attachment.url);
      }
    }
    for (const attachment of projectAttachments) {
      if (!isImageFile(attachment.filename)) continue;
      const referenceKind = attachment.source_document_id
        ? "file"
        : "attachment";
      const referenceId =
        attachment.source_document_id ?? `project:${attachment.virtual_path}`;
      previews.set(`${referenceKind}:${referenceId}`, attachment.artifact_url);
    }
    for (const artifact of artifacts) {
      if (!isImageFile(artifact.display_name, artifact.mime_type)) continue;
      previews.set(
        `artifact:${artifact.handle}`,
        urlOfArtifact({
          filepath: artifact.real_ref,
          threadId,
          isMock,
        }),
      );
    }
    return previews;
  }, [artifacts, attachmentParts, isMock, projectAttachments, threadId]);
  const resolveInlineReferenceImagePreview = useCallback(
    (reference: InlineReference) =>
      inlineReferenceImagePreviews.get(`${reference.kind}:${reference.id}`) ??
      null,
    [inlineReferenceImagePreviews],
  );
  const openComposerAttachmentPreview = useCallback(
    ({
      id,
      filename,
      url,
      mediaType,
      file,
      filepath,
    }: {
      id: string;
      filename: string;
      url?: string;
      mediaType?: string;
      file?: File;
      filepath?: string;
    }) => {
      if (!url) return;
      requestComposerAttachmentPreview({
        id: `composer:${id}`,
        threadId,
        filename,
        url,
        mediaType,
        file,
        filepath,
      });
    },
    [threadId],
  );
  const openInlineReferencePreview = useCallback(
    (reference: InlineReference) => {
      if (reference.kind === "attachment") {
        const localAttachment = attachmentParts.find(
          (attachment) => `local:${attachment.id}` === reference.id,
        );
        if (localAttachment) {
          openComposerAttachmentPreview({
            id: reference.id,
            filename: localAttachment.filename ?? reference.label,
            url: localAttachment.url,
            mediaType: localAttachment.mediaType,
            file: localAttachment.file,
          });
          return;
        }

        const projectAttachment = projectAttachments.find(
          (attachment) => `project:${attachment.virtual_path}` === reference.id,
        );
        if (projectAttachment) {
          openComposerAttachmentPreview({
            id: reference.id,
            filename: projectAttachment.filename,
            url: projectAttachment.artifact_url,
            filepath: projectAttachment.virtual_path,
          });
        }
        return;
      }

      if (reference.kind === "file") {
        const projectAttachment = projectAttachments.find(
          (attachment) => attachment.source_document_id === reference.id,
        );
        if (projectAttachment) {
          openComposerAttachmentPreview({
            id: reference.id,
            filename: projectAttachment.filename,
            url: projectAttachment.artifact_url,
            filepath: projectAttachment.virtual_path,
          });
        }
      }
    },
    [attachmentParts, openComposerAttachmentPreview, projectAttachments],
  );
  const handleInlineEditorClick = useCallback(
    (event: ReactMouseEvent<HTMLDivElement>) => {
      const target = event.target as HTMLElement;
      const token = target.closest<HTMLElement>("[data-reference]");
      if (
        token &&
        event.currentTarget.contains(token) &&
        !target.closest(".cecemate-reference-chip-remove")
      ) {
        const [reference] = inlineReferences(token.dataset.reference ?? "");
        if (reference) openInlineReferencePreview(reference);
      }
    },
    [openInlineReferencePreview],
  );
  const hasInlineReferences = inlineRefs.length > 0;
  const conversationReferencesUnavailable =
    (!conversationCapability.isSuccess || conversationCapability.isLoading) &&
    inlineRefs.some((ref) => ref.kind === "conversation");
  const reconciledConversations = useMemo(
    () =>
      reconcileConversationReferences(
        textInput.value,
        conversationReferences,
        {
          enabled: conversationCapability.enabled,
          maxReferences: conversationCapability.maxReferences,
          isLoading: conversationCapability.isLoading,
          isSuccess: conversationCapability.isSuccess,
        },
        threadId,
      ),
    [
      textInput.value,
      conversationReferences,
      conversationCapability.enabled,
      conversationCapability.maxReferences,
      conversationCapability.isLoading,
      conversationCapability.isSuccess,
      threadId,
    ],
  );
  useEffect(() => {
    if (managedWorkerMode) return;
    if (reconciledConversations.text !== textInput.value)
      setTextInput(reconciledConversations.text);
  }, [
    managedWorkerMode,
    reconciledConversations.text,
    textInput.value,
    setTextInput,
  ]);
  const [inlineEditorActive, setInlineEditorActive] = useState(false);
  const projectReferenceCache = useRef(
    new Map<string, (typeof projectAttachments)[number]>(),
  );
  const conversationReferenceCache = useRef(
    new Map<string, ConversationReference>(),
  );
  useLayoutEffect(() => {
    projectReferenceCache.current.clear();
    setInlineEditorActive(false);
  }, [threadId, user?.id]);
  useLayoutEffect(() => {
    for (const attachment of projectAttachments) {
      if (attachment.source_document_id)
        projectReferenceCache.current.set(
          attachment.source_document_id,
          attachment,
        );
    }
  }, [projectAttachments]);
  useLayoutEffect(() => {
    for (const reference of conversationReferences)
      conversationReferenceCache.current.set(reference.threadId, reference);
  }, [conversationReferences]);
  const inlineCompositionEndedAt = useRef(-Infinity);
  const goalRequestStateRef = useRef(createGoalRequestState());
  const compactRequestStateRef = useRef(createGoalRequestState());
  const inputPolishRequestRef = useRef<{
    controller: AbortController | null;
    sequence: number;
  }>({
    controller: null,
    sequence: 0,
  });
  const voiceRecognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const voiceBaseTextRef = useRef("");
  const voiceLatestTextRef = useRef("");
  const voiceLastErrorKindRef = useRef<SpeechRecognitionErrorKind | null>(null);
  const voiceStopRequestedRef = useRef(false);
  const voiceRestartTimerRef = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );
  const startVoiceRecognitionRef = useRef<
    ((options?: VoiceRecognitionStartOptions) => boolean) | null
  >(null);
  const promptHistoryIndexRef = useRef<number | null>(null);
  const promptHistoryDraftRef = useRef("");
  const pendingDraftSubmissionRef = useRef<{
    key: string;
    text: string;
    skillName: string | null;
  } | null>(null);
  const acceptedDraftRef = useRef<{
    key: string;
    text: string;
    skillName: string | null;
  } | null>(null);
  const restoredWorkerDraft = useRef<{
    key: string;
    draft: ComposerDraft;
  } | null>(null);
  const latestDraftRef = useRef<{
    key: string;
    draft: ComposerDraft;
  } | null>(null);
  const draftSaveTimerRef = useRef<number | null>(null);
  const draftSaveGenerationRef = useRef(0);
  // Bumped whenever the composer stops showing a conversation (switch or
  // unmount). A send's onSent can arrive after an attachment upload, when
  // the composer that sent it shows another conversation or is gone.
  const composerLifetimeRef = useRef(0);

  const { data: suggestionsConfig } = useSuggestionsConfig();
  const suggestionsEnabled = suggestionsConfig?.enabled;
  const [polishingInput, setPolishingInput] = useState(false);
  const [voiceListening, setVoiceListening] = useState(false);
  const [inputPolishUndo, setInputPolishUndo] = useState<{
    originalText: string;
    rewrittenText: string;
    suggestionPlaceholder?: SuggestionTemplatePlaceholder;
  } | null>(null);
  const [textareaFocused, setTextareaFocused] = useState(false);
  const [commandSuggestionIndex, setCommandSuggestionIndex] = useState(0);
  const [hydratedDraftKey, setHydratedDraftKey] = useState<string | null>(null);
  const appliedDraftRequestIdRef = useRef<number | null>(null);
  const [dismissedCommandSuggestionValue, setDismissedCommandSuggestionValue] =
    useState<string | null>(null);
  const [candidate, setCandidate] = useState<string>();
  const suggestionTurn = useRef<{
    id: string;
    request?: { controller: AbortController; modelName: string | undefined };
  } | null>(null);
  const generatedTurns = useRef(new Set<string>());
  const wasStreamingRef = useRef(false);
  // Set when the user stops a streaming turn. Such a turn ends on a
  // half-finished response, so we must NOT generate follow-up suggestions for it.
  const stoppedByUserRef = useRef(false);
  const textareaComposing = useRef(false);
  const suggestionPlaceholderRef = useRef<{
    draft: string;
    placeholder: SuggestionTemplatePlaceholder;
  } | null>(null);
  const suggestionEditHistoryRef = useRef<{
    editor: HTMLElement;
    history: SuggestionTemplateEditHistory;
  } | null>(null);
  const unfinishedSuggestionSubmissions = useRef(new WeakSet<Event>());
  const beforeSuggestionEditRef = useRef<
    { start: number; end: number } | undefined
  >(undefined);
  const setSuggestionPlaceholder = useCallback(
    (draft: string, placeholder?: SuggestionTemplatePlaceholder) => {
      beforeSuggestionEditRef.current = undefined;
      suggestionEditHistoryRef.current = null;
      suggestionPlaceholderRef.current = placeholder
        ? { draft, placeholder }
        : null;
    },
    [],
  );
  const suggestionPlaceholderFor = useCallback((text: string) => {
    const tracked = suggestionPlaceholderRef.current;
    return tracked?.draft === text ? tracked.placeholder : undefined;
  }, []);
  const focusSuggestionPlaceholder = useCallback(
    (draft: string, timing: "immediate" | "next-frame" = "next-frame") => {
      const focus = () => {
        const placeholder = suggestionPlaceholderFor(draft);
        if (!placeholder) return;
        const { start, end } = placeholder;
        const textarea = textareaRef.current;
        if (textarea?.value === draft) {
          textarea.focus();
          textarea.setSelectionRange(start, end);
          return;
        }
        const inlineEditor = inlineSkillTextRef.current;
        if (inlineEditor && readReferenceEditor(inlineEditor) === draft) {
          focusReferenceAt(inlineEditor, start, end);
        }
      };
      if (timing === "immediate") focus();
      else requestAnimationFrame(focus);
    },
    [suggestionPlaceholderFor],
  );
  const rejectUnfinishedSuggestion = useCallback(
    (draft: string): never => {
      toast.warning(t.inputBox.suggestionPlaceholderRequired);
      focusSuggestionPlaceholder(draft);
      throw new Error("Suggestion template placeholder is unresolved.");
    },
    [focusSuggestionPlaceholder, t.inputBox.suggestionPlaceholderRequired],
  );
  const updateSuggestionPlaceholder = useCallback(
    (text: string, selection?: { start: number; end: number }) => {
      if (suggestionEditHistoryRef.current?.history.draft !== text) {
        suggestionEditHistoryRef.current = null;
      }
      const tracked = suggestionPlaceholderRef.current;
      if (!tracked || (tracked.draft === text && !selection)) return;
      const placeholder = moveSuggestionTemplatePlaceholder(
        tracked.placeholder,
        tracked.draft,
        text,
        selection,
      );
      suggestionPlaceholderRef.current = placeholder
        ? { draft: text, placeholder }
        : null;
    },
    [],
  );
  useLayoutEffect(() => {
    // Programmatic edits such as adding a reference also change the draft.
    updateSuggestionPlaceholder(textInput.value);
  }, [textInput.value, updateSuggestionPlaceholder]);
  const composerSelection = useCallback((target: EventTarget | null) => {
    const textarea = textareaRef.current;
    if (textarea && target === textarea) {
      return { start: textarea.selectionStart, end: textarea.selectionEnd };
    }
    const inlineEditor = inlineSkillTextRef.current;
    return inlineEditor && target === inlineEditor
      ? referenceSelection(inlineEditor)
      : undefined;
  }, []);
  useEffect(() => {
    const root = promptRootRef.current;
    if (!root) return;
    const captureSelection = (event: Event) => {
      if (
        !suggestionPlaceholderRef.current &&
        !suggestionEditHistoryRef.current
      )
        return;
      beforeSuggestionEditRef.current = composerSelection(event.target);
    };
    root.addEventListener("beforeinput", captureSelection);
    return () => root.removeEventListener("beforeinput", captureSelection);
  }, [composerSelection]);

  const clearVoiceRestartTimer = useCallback(() => {
    if (voiceRestartTimerRef.current === null) {
      return;
    }
    clearTimeout(voiceRestartTimerRef.current);
    voiceRestartTimerRef.current = null;
  }, []);

  const cleanupVoiceRecognition = useCallback(
    (
      recognition: BrowserSpeechRecognition | null,
      options: { keepListening?: boolean } = {},
    ) => {
      clearVoiceRestartTimer();
      if (!recognition) {
        if (!options.keepListening) {
          voiceLastErrorKindRef.current = null;
          voiceStopRequestedRef.current = false;
          setVoiceListening(false);
        }
        return;
      }
      recognition.onend = null;
      recognition.onerror = null;
      recognition.onresult = null;
      if (voiceRecognitionRef.current === recognition) {
        voiceRecognitionRef.current = null;
      }
      if (!options.keepListening) {
        voiceLastErrorKindRef.current = null;
        voiceStopRequestedRef.current = false;
        setVoiceListening(false);
      }
    },
    [clearVoiceRestartTimer],
  );

  const abortVoiceInput = useCallback(() => {
    const recognition = voiceRecognitionRef.current;
    voiceStopRequestedRef.current = true;
    if (!recognition) {
      cleanupVoiceRecognition(null);
      return;
    }
    cleanupVoiceRecognition(recognition);
    try {
      recognition.abort();
    } catch {
      // Browser implementations can throw when the recognizer already ended.
    }
  }, [cleanupVoiceRecognition]);

  const builtinSlashCommands = useMemo<SlashCommandSuggestion[]>(
    () => [
      {
        name: "goal",
        description: t.inputBox.goalCommandDescription,
      },
      {
        name: "compact",
        description: t.inputBox.compactCommandDescription,
      },
    ],
    [t.inputBox.compactCommandDescription, t.inputBox.goalCommandDescription],
  );

  const reportUploadLimitViolations = useCallback(
    (violations: UploadLimitViolation[]) => {
      for (const violation of violations) {
        if (violation.code === "max_file_size") {
          toast.error(
            t.uploads.filesTooLarge(
              violation.files.map((file) => file.name).join(", "),
              formatUploadSize(violation.limit),
            ),
          );
        } else if (violation.code === "max_files") {
          toast.error(
            t.uploads.tooManyFiles(violation.files.length, violation.limit),
          );
        } else {
          toast.error(
            t.uploads.totalSizeTooLarge(
              violation.files.length,
              formatUploadSize(violation.limit),
            ),
          );
        }
      }
    },
    [t.uploads],
  );

  useEffect(() => {
    if (!uploadLimits) {
      return;
    }

    const attachmentEntries = attachmentParts.flatMap((attachment) =>
      attachment.file instanceof File
        ? [{ id: attachment.id, file: attachment.file }]
        : [],
    );
    const validation = validateUploadLimits(
      [],
      attachmentEntries.map(({ file }) => file),
      uploadLimits,
    );
    if (validation.rejected.length === 0) {
      return;
    }

    const rejected = new Set(validation.rejected);
    for (const entry of attachmentEntries) {
      if (rejected.has(entry.file)) {
        removeAttachment(entry.id);
      }
    }
    reportUploadLimitViolations(validation.violations);
  }, [
    attachmentParts,
    removeAttachment,
    reportUploadLimitViolations,
    uploadLimits,
  ]);

  const threadEffort = useSyncExternalStore(
    subscribe,
    () => getThreadEffortOverride(threadId),
    () => undefined,
  );
  const threadModelName = useSyncExternalStore(
    subscribe,
    () => getThreadModelSnapshot(threadId),
    () => undefined,
  );
  const savedContext = useSyncExternalStore(
    subscribe,
    getSavedContextSnapshot,
    () => undefined,
  );
  // The resolved context can still belong to the previous agent. Start
  // from persisted choices, skipping overrides for models no longer offered.
  const selectedModel = useMemo(() => {
    const preferred =
      models.find((model) => model.name === threadModelName) ??
      models.find((model) => model.name === savedContext?.model_name);
    if (preferred || (draftAgentName && agentSkillsLoading)) return preferred;
    const ceceDefaultModel = homeLayout
      ? models.find((model) => {
          const identity =
            `${model.name} ${model.model} ${model.display_name}`.toLowerCase();
          return identity.includes("deepseek") && identity.includes("flash");
        })
      : undefined;
    return (
      models.find((model) => model.name === defaultModelName) ??
      ceceDefaultModel ??
      models[0]
    );
  }, [
    agentSkillsLoading,
    defaultModelName,
    draftAgentName,
    homeLayout,
    models,
    savedContext?.model_name,
    threadModelName,
  ]);

  const agentModelUnavailable =
    !managedWorkerMode && Boolean(draftAgentName) && !selectedModel;
  const resolvedModelName = selectedModel?.name;
  const requestedMode =
    homeLayout && isWelcomeMode
      ? (welcomeModeSelection ?? "thinking")
      : (savedContext?.mode ??
        context.mode ??
        (homeLayout ? "thinking" : undefined));
  const resolvedMode = getResolvedMode(requestedMode, selectedModel);
  const resolvedEffort = selectedModel
    ? resolveReasoningEffort(
        selectedModel,
        threadEffort ??
          savedContext?.reasoning_effort ??
          agentReasoning?.reasoning_effort ??
          undefined,
      )
    : undefined;
  const pendingSelection = useMemo(() => {
    if (
      !resolvedModelName ||
      (context.model_name === resolvedModelName &&
        context.mode === resolvedMode &&
        context.reasoning_effort === resolvedEffort)
    )
      return;
    return {
      model_name: resolvedModelName,
      mode: resolvedMode,
      reasoning_effort: resolvedEffort,
    };
  }, [
    context.model_name,
    context.mode,
    context.reasoning_effort,
    resolvedModelName,
    resolvedMode,
    resolvedEffort,
  ]);
  useEffect(() => {
    if (managedWorkerMode) return;
    if (threadEffort && selectedModel)
      reconcileThreadEffort(threadId, selectedModel);
    if (pendingSelection)
      onContextChange?.(
        { ...context, ...pendingSelection },
        { automatic: true },
      );
  }, [
    managedWorkerMode,
    context,
    onContextChange,
    pendingSelection,
    selectedModel,
    threadId,
    threadEffort,
  ]);

  const selectedModeOption = CECE_MATE_MODE_OPTIONS.find(
    (option) => option.value === resolvedMode,
  );

  const draftKey = useMemo(
    () =>
      buildComposerDraftKey({
        userId: user?.id ?? "anonymous",
        agentName:
          draftAgentName ??
          (typeof context.agent_name === "string" ? context.agent_name : null),
        threadId: draftThreadId,
      }),
    [context.agent_name, draftAgentName, draftThreadId, user?.id],
  );
  // A different draft owns a fresh cache, even when its files have the same names.
  const attachmentUploads = useMemo(
    () => new AttachmentUploadSession(),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [draftKey],
  );
  useLayoutEffect(() => {
    attachmentUploads.activate();
    return () => attachmentUploads.deactivate();
  }, [attachmentUploads]);
  const agentScopedSkills = useMemo(
    () =>
      agentSkillsLoading ? [] : filterSkillsForAgent(skills, agentSkillNames),
    [agentSkillNames, agentSkillsLoading, skills],
  );
  const mentionSkills = useMemo(
    () =>
      agentScopedSkills.filter(
        (skill) =>
          skill.category !== "legacy" &&
          skill.category !== "integrations" &&
          parseSlashSkillReference(`/${skill.name}`)?.name === skill.name,
      ),
    [agentScopedSkills],
  );
  const enabledSkillNames = useMemo(
    () =>
      new Set(
        mentionSkills
          .filter((skill) => skill.enabled)
          .map((skill) => skill.name),
      ),
    [mentionSkills],
  );
  const cancelDraftSaveTimer = useCallback(() => {
    if (draftSaveTimerRef.current === null) {
      return;
    }
    window.clearTimeout(draftSaveTimerRef.current);
    draftSaveTimerRef.current = null;
  }, []);
  const invalidateDraftSaveTimer = useCallback(() => {
    draftSaveGenerationRef.current += 1;
    cancelDraftSaveTimer();
  }, [cancelDraftSaveTimer]);
  const scheduleDraftSave = useCallback(
    (draft: ComposerDraft, key = draftKey) => {
      // An accepted attachment send keeps its text visible until its submit
      // resolves. Reference cleanup can rerun this effect meanwhile; do not
      // resurrect the accepted snapshot. Actual input edits release it, even
      // for identical text.
      const accepted = acceptedDraftRef.current;
      if (
        accepted?.key === key &&
        accepted.text === draft.text &&
        accepted.skillName === draft.skillName
      )
        return null;
      if (accepted?.key === key && !draft.text && !draft.skillName) {
        acceptedDraftRef.current = null;
      }
      if (
        !draft.text &&
        !draft.skillName &&
        pendingDraftSubmissionRef.current?.key === key
      ) {
        return null;
      }
      const pending = pendingDraftSubmissionRef.current;
      if (
        pending?.key === key &&
        (draft.text !== pending.text || draft.skillName !== pending.skillName)
      ) {
        pendingDraftSubmissionRef.current = null;
      }

      const reconciled = reconcileConversationReferences(
        draft.text,
        conversationReferences,
        conversationCapability,
        threadId,
      );
      draft = {
        ...draft,
        text: managedWorkerMode ? draft.text : reconciled.text,
        conversationReferences: managedWorkerMode
          ? conversationReferences
          : reconciled.references,
        suggestionPlaceholder: managedWorkerMode
          ? suggestionPlaceholderFor(draft.text)
          : (suggestionPlaceholderFor(reconciled.text) ??
            moveSuggestionTemplatePlaceholderThroughEdits(
              suggestionPlaceholderFor(draft.text),
              reconciled.edits,
            )),
        artifactReferences: draft.artifactReferences ?? draftArtifactReferences,
      };
      const previous = latestDraftRef.current;
      if (
        previous?.key === key &&
        previous.draft.text.trim() === draft.text.trim() &&
        previous.draft.workerInput
      ) {
        draft.workerInput = previous.draft.workerInput;
      }
      latestDraftRef.current = { key, draft };
      cancelDraftSaveTimer();
      draftSaveGenerationRef.current += 1;
      const generation = draftSaveGenerationRef.current;
      const timer = window.setTimeout(() => {
        if (
          draftSaveGenerationRef.current !== generation ||
          draftSaveTimerRef.current !== timer
        ) {
          return;
        }
        draftSaveTimerRef.current = null;
        writeComposerDraft(getSessionComposerDraftStorage(), key, draft);
      }, COMPOSER_DRAFT_SAVE_DELAY_MS);
      draftSaveTimerRef.current = timer;
      return timer;
    },
    [
      cancelDraftSaveTimer,
      suggestionPlaceholderFor,
      draftKey,
      managedWorkerMode,
      conversationReferences,
      conversationCapability,
      draftArtifactReferences,
      threadId,
    ],
  );
  const flushLatestDraft = useCallback(
    (expectedKey?: string) => {
      const latest = latestDraftRef.current;
      if (!latest || (expectedKey && latest.key !== expectedKey)) {
        return;
      }
      cancelDraftSaveTimer();
      writeComposerDraft(
        getSessionComposerDraftStorage(),
        latest.key,
        latest.draft,
      );
    },
    [cancelDraftSaveTimer],
  );

  const promptHistory = useMemo(() => {
    const history: string[] = [];
    for (const message of thread.messages) {
      if (message.type !== "human") {
        continue;
      }
      const additionalKwargs = message.additional_kwargs;
      if (
        additionalKwargs &&
        typeof additionalKwargs === "object" &&
        Reflect.get(additionalKwargs, "hide_from_ui") === true
      ) {
        continue;
      }
      const text = textOfMessage(message)?.trim();
      if (!text) {
        continue;
      }
      if (history.at(-1) !== text) {
        history.push(text);
      }
    }
    return history;
  }, [thread.messages]);

  useLayoutEffect(() => {
    composerLifetimeRef.current += 1;
    runInputInFlight.current = false;
    setRunInputSending(false);
    promptHistoryIndexRef.current = null;
    promptHistoryDraftRef.current = "";
    setTextInput("");
    conversationReferenceCache.current.clear();
    setConversationReferences([]);
    setDraftArtifactReferences([]);
    setWebSearchEnabled(false);
    setMentionQuery(null);
    setMentionButtonOpen(false);
    setMentionError(null);
    setMentionBusy(false);
    mentionInFlight.current = false;
    mentionEpoch.current += 1;
    setInputPolishUndo(null);
    setHydratedDraftKey(null);
    pendingDraftSubmissionRef.current = null;
    acceptedDraftRef.current = null;
    latestDraftRef.current = null;
    restoredWorkerDraft.current = null;
    invalidateDraftSaveTimer();
    return () => {
      composerLifetimeRef.current += 1;
      mentionEpoch.current += 1;
      flushLatestDraft(draftKey);
    };
  }, [draftKey, flushLatestDraft, invalidateDraftSaveTimer, setTextInput]);

  useLayoutEffect(() => {
    return onWorkerDraftReceipt(({ key, sentTexts, workerInput }) => {
      const latest = latestDraftRef.current;
      if (
        key !== draftKey ||
        latest?.key !== key ||
        (workerTaskId && workerTaskId !== workerInput.taskId) ||
        latest.draft.workerInput?.taskId !== workerInput.taskId ||
        latest.draft.workerInput.requestId !== workerInput.requestId ||
        !sentTexts.includes(latest.draft.text) ||
        latest.draft.text !== textInput.value
      )
        return;
      invalidateDraftSaveTimer();
      acceptedDraftRef.current = {
        key,
        text: latest.draft.text,
        skillName: null,
      };
      pendingDraftSubmissionRef.current = null;
      latestDraftRef.current = null;
      setTextInput("");
    });
  }, [
    draftKey,
    invalidateDraftSaveTimer,
    setTextInput,
    textInput.value,
    workerTaskId,
  ]);

  useLayoutEffect(() => {
    const handlePageHide = () => flushLatestDraft();
    window.addEventListener("pagehide", handlePageHide);
    return () => window.removeEventListener("pagehide", handlePageHide);
  }, [flushLatestDraft]);

  useEffect(() => {
    if (skillsLoading || agentSkillsLoading || hydratedDraftKey === draftKey) {
      return;
    }

    const savedDraft = readComposerDraft(
      getSessionComposerDraftStorage(),
      draftKey,
    );
    if (!savedDraft) {
      if (!textInput.value && initialValue) {
        setTextInput(initialValue);
      }
      setHydratedDraftKey(draftKey);
      return;
    }

    restoredWorkerDraft.current = managedWorkerMode
      ? { key: draftKey, draft: savedDraft }
      : null;
    if (savedDraft.workerInput)
      latestDraftRef.current = { key: draftKey, draft: savedDraft };
    const resolvedDraft = resolveComposerDraft(savedDraft, enabledSkillNames);
    const restoredText =
      resolvedDraft.skillName &&
      !inlineReferences(resolvedDraft.text).some(
        (ref) => ref.kind === "skill" && ref.id === resolvedDraft.skillName,
      )
        ? referenceToken(
            "skill",
            resolvedDraft.skillName,
            resolvedDraft.skillName,
          ) + (resolvedDraft.text ? ` ${resolvedDraft.text}` : "")
        : resolvedDraft.text;
    setConversationReferences(savedDraft.conversationReferences ?? []);
    setDraftArtifactReferences(savedDraft.artifactReferences ?? []);
    const existingReferences = inlineReferences(restoredText);
    const legacyReferences = (savedDraft.conversationReferences ?? []).filter(
      (ref) =>
        !existingReferences.some(
          (item) => item.kind === "conversation" && item.id === ref.threadId,
        ),
    );
    const hydratedText =
      legacyReferences
        .map(
          (ref) =>
            referenceToken("conversation", ref.threadId, ref.title) + " ",
        )
        .join("") + restoredText;
    focusAfterDraftHydrationRef.current = inlineReferences(hydratedText).some(
      (reference) => reference.kind === "skill",
    );
    setSuggestionPlaceholder(
      hydratedText,
      moveSuggestionTemplatePlaceholderThroughEdits(
        savedDraft.suggestionPlaceholder,
        [
          {
            start: 0,
            end: 0,
            delta: hydratedText.length - savedDraft.text.length,
          },
        ],
      ),
    );
    setTextInput(hydratedText);
    setHydratedDraftKey(draftKey);
  }, [
    draftKey,
    managedWorkerMode,
    enabledSkillNames,
    hydratedDraftKey,
    initialValue,
    setSuggestionPlaceholder,
    setTextInput,
    agentScopedSkills,
    agentSkillsLoading,
    skillsLoading,
    textInput.value,
  ]);

  useEffect(() => {
    if (hydratedDraftKey !== draftKey) {
      return;
    }

    const draft: ComposerDraft = {
      text: textInput.value ?? "",
      skillName: null,
      artifactReferences: draftArtifactReferences,
    };
    const timer = scheduleDraftSave(draft, draftKey);
    return () => {
      if (timer === null) {
        return;
      }
      window.clearTimeout(timer);
      if (draftSaveTimerRef.current === timer) {
        draftSaveTimerRef.current = null;
      }
    };
  }, [
    draftArtifactReferences,
    draftKey,
    hydratedDraftKey,
    scheduleDraftSave,
    textInput.value,
  ]);

  useEffect(() => {
    if (
      !draftRequest ||
      hydratedDraftKey !== draftKey ||
      appliedDraftRequestIdRef.current === draftRequest.id
    ) {
      return;
    }
    appliedDraftRequestIdRef.current = draftRequest.id;
    setConversationReferences([]);
    setDraftArtifactReferences([]);
    setInputPolishUndo(null);
    const range = findSuggestionTemplatePlaceholder(draftRequest.text);
    setSuggestionPlaceholder(
      draftRequest.text,
      range
        ? { ...range, text: draftRequest.text.slice(range.start, range.end) }
        : undefined,
    );
    setTextInput(draftRequest.text);
    if (range) focusSuggestionPlaceholder(draftRequest.text);
  }, [
    draftKey,
    draftRequest,
    hydratedDraftKey,
    setTextInput,
    focusSuggestionPlaceholder,
    setSuggestionPlaceholder,
  ]);

  useEffect(() => {
    const goalRequestState = goalRequestStateRef.current;
    const compactRequestState = compactRequestStateRef.current;
    return () => {
      abortGoalRequest(goalRequestState);
      abortGoalRequest(compactRequestState);
    };
  }, [threadId]);

  const abortInputPolishRequest = useCallback(() => {
    inputPolishRequestRef.current.controller?.abort();
    inputPolishRequestRef.current.controller = null;
    inputPolishRequestRef.current.sequence += 1;
    setPolishingInput(false);
  }, []);

  useEffect(() => {
    return () => abortInputPolishRequest();
  }, [abortInputPolishRequest, threadId]);

  useEffect(() => {
    const currentIndex = promptHistoryIndexRef.current;
    if (currentIndex !== null && currentIndex >= promptHistory.length) {
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";
    }
  }, [promptHistory.length]);

  const handleModelSelect = useCallback(
    (model_name: string) => {
      if (disabled || polishingInput) {
        return;
      }
      if (!models.some((model) => model.name === model_name)) return;
      // Keep the selected model's limits out of the user's saved preferences.
      onContextChange?.({ model_name });
      setModelDialogOpen(false);
    },
    [disabled, onContextChange, models, polishingInput],
  );

  const handleModeSelect = useCallback(
    (mode: InputMode) => {
      if (disabled || polishingInput) {
        return;
      }
      if (homeLayout && isWelcomeMode) {
        setWelcomeModeSelection(mode);
      }
      const nextMode = getResolvedMode(mode, selectedModel);
      onContextChange?.({
        mode: nextMode,
        reasoning_effort: reasoningEffortForMode(nextMode, selectedModel),
      });
    },
    [
      disabled,
      homeLayout,
      isWelcomeMode,
      onContextChange,
      polishingInput,
      selectedModel,
    ],
  );

  const handleGoalCommand = useCallback(
    async (command: GoalCommand): Promise<GoalCommandResult> => {
      const request = beginGoalRequest(goalRequestStateRef.current, threadId);
      const signal = request.controller.signal;
      // A 409 means a run this tab is not streaming is still in flight.
      const requestError = async (response: Response) =>
        new Error(
          response.status === 409
            ? t.inputBox.goalBar.busy
            : await readGoalResponseError(response),
        );
      try {
        let goal: GoalState | null = null;
        if (command.kind === "status") {
          const response = await fetch(
            `${getBackendBaseURL()}/api/threads/${encodeURIComponent(
              threadId,
            )}/goal`,
            { method: "GET", signal },
          );
          if (!response.ok) {
            throw await requestError(response);
          }
          goal = normalizeGoalStatusRead(
            ((await response.json()) as { goal?: unknown }).goal,
          );
          if (
            !isCurrentGoalRequest(
              goalRequestStateRef.current,
              request,
              threadId,
            )
          ) {
            return "stale";
          }
          const objective = goal?.objective;
          toast.info(
            objective !== undefined
              ? // Function replacer so a goal containing `$&`/`$1` isn't
                // interpreted as a replacement pattern.
                t.inputBox.goalActive.replace("{goal}", () => objective)
              : t.inputBox.goalNone,
          );
          onGoalChange?.(goal, "status");
        } else if (command.kind === "clear") {
          const response = await fetch(
            `${getBackendBaseURL()}/api/threads/${encodeURIComponent(
              threadId,
            )}/goal`,
            { method: "DELETE", signal },
          );
          if (!response.ok) {
            throw await requestError(response);
          }
          if (
            !isCurrentGoalRequest(
              goalRequestStateRef.current,
              request,
              threadId,
            )
          ) {
            return "stale";
          }
          toast.success(t.inputBox.goalCleared);
          onGoalChange?.(null, "clear");
        } else {
          const response = await fetch(
            `${getBackendBaseURL()}/api/threads/${encodeURIComponent(
              threadId,
            )}/goal`,
            {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ objective: command.objective }),
              signal,
            },
          );
          if (!response.ok) {
            throw await requestError(response);
          }
          goal =
            ((await response.json()) as { goal?: GoalState | null }).goal ??
            null;
          if (
            !isCurrentGoalRequest(
              goalRequestStateRef.current,
              request,
              threadId,
            )
          ) {
            return "stale";
          }
          toast.success(t.inputBox.goalSet);
          onGoalChange?.(goal, "set");
        }
        textInput.setInput("");
        return "saved";
      } catch (error) {
        if (
          isAbortError(error) ||
          !isCurrentGoalRequest(goalRequestStateRef.current, request, threadId)
        ) {
          return "stale";
        }
        toast.error(
          error instanceof Error ? error.message : t.inputBox.goalFailed,
        );
        return "failed";
      } finally {
        finishGoalRequest(goalRequestStateRef.current, request);
      }
    },
    [
      onGoalChange,
      t.inputBox.goalActive,
      t.inputBox.goalBar.busy,
      t.inputBox.goalCleared,
      t.inputBox.goalFailed,
      t.inputBox.goalNone,
      t.inputBox.goalSet,
      textInput,
      threadId,
    ],
  );

  const handleCompactCommand = useCallback(async (): Promise<void> => {
    if (isWelcomeMode) {
      textInput.setInput("");
      toast.info(t.inputBox.compactSkipped);
      return;
    }
    const request = beginGoalRequest(compactRequestStateRef.current, threadId);
    const signal = request.controller.signal;
    try {
      const result = await compactThreadContext(threadId, {
        signal,
        agentName:
          typeof context.agent_name === "string" ? context.agent_name : null,
        modelName:
          typeof context.model_name === "string" ? context.model_name : null,
      });
      if (
        !isCurrentGoalRequest(compactRequestStateRef.current, request, threadId)
      ) {
        return;
      }
      textInput.setInput("");
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";

      void queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      void queryClient.invalidateQueries({
        queryKey: threadTokenUsageQueryKey(threadId),
      });

      if (result.compacted) {
        toast.success(t.inputBox.compactSuccess);
      } else {
        toast.info(t.inputBox.compactSkipped);
      }
    } catch (error) {
      if (
        isAbortError(error) ||
        !isCurrentGoalRequest(compactRequestStateRef.current, request, threadId)
      ) {
        return;
      }
      toast.error(
        error instanceof Error ? error.message : t.inputBox.compactFailed,
      );
    } finally {
      finishGoalRequest(compactRequestStateRef.current, request);
    }
  }, [
    context.agent_name,
    context.model_name,
    queryClient,
    t.inputBox.compactFailed,
    t.inputBox.compactSkipped,
    t.inputBox.compactSuccess,
    isWelcomeMode,
    textInput,
    threadId,
  ]);

  const submitThreadMessage = useCallback(
    (message: PromptInputMessage) => {
      const files = message.files.flatMap((file) =>
        file.file instanceof File ? [file.file] : [],
      );
      const uploadValidation = validateUploadLimits([], files, uploadLimits);
      if (uploadValidation.violations.length > 0) {
        reportUploadLimitViolations(uploadValidation.violations);
        return Promise.reject(new Error("Attachment limits exceeded."));
      }
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";
      setInputPolishUndo(null);
      const quotes = sidecar?.conversationQuotes ?? [];
      const quoteIds = quotes.map((quote) => quote.id);
      const quoteContexts = quotes.map((quote) => quote.context);
      const currentReferences = inlineReferences(textInput.value);
      if (
        (!conversationCapability.isSuccess ||
          conversationCapability.isLoading) &&
        currentReferences.some((ref) => ref.kind === "conversation")
      ) {
        return Promise.reject(
          new Error(
            "Conversation capability is not available. Retry discovery before sending.",
          ),
        );
      }
      const reconciledDraft = reconcileConversationReferences(
        textInput.value,
        conversationReferences,
        conversationCapability,
        threadId,
      );
      const activeConversations = reconciledDraft.references;
      const referenceIds = activeConversations.map(
        (reference) => reference.threadId,
      );
      // Project-shelf attachments are already ingested thread-side (§9):
      // they join ``additional_kwargs.files`` as completed uploads without a
      // re-upload, and merge with any files uploaded in this send
      // (buildThreadSubmitMessages concatenates the two lists).
      const artifactHandles = new Set([
        ...currentReferences
          .filter((reference) => reference.kind === "artifact")
          .map((reference) => reference.id),
        ...draftArtifactReferences.map((reference) => reference.id),
      ]);
      const artifactFiles: FileInMessage[] = artifacts
        .filter((artifact) => artifactHandles.has(artifact.handle))
        .map((artifact) => ({
          filename: artifact.display_name,
          size: 0,
          path: artifact.real_ref,
          status: "uploaded" as const,
        }));
      const stagedFiles: FileInMessage[] = [
        ...projectAttachments
          .filter(
            (file) =>
              !file.source_document_id ||
              currentReferences.some(
                (ref) =>
                  ref.kind === "file" && ref.id === file.source_document_id,
              ),
          )
          .map((attachment) => ({
            filename: attachment.filename,
            size: attachment.size_bytes,
            path: attachment.virtual_path,
            status: "uploaded" as const,
          })),
        ...artifactFiles,
      ];
      const skillMessage = currentReferences.some((ref) => ref.kind === "skill")
        ? prepareSkillMessage(textInput.value, currentReferences)
        : null;
      if (
        (skillMessage?.metadata.skill_references.length ?? 0) >
        MAX_EXPLICIT_SKILLS
      ) {
        toast.warning(t.inputBox.mentionMultipleSkills);
        return Promise.reject(new Error("Too many skill references."));
      }
      const extensionMetadata = extensionMentionMetadata(textInput.value);
      if (
        (extensionMetadata.extension_mentions?.length ?? 0) >
        MAX_EXTENSION_MENTIONS
      ) {
        toast.warning(t.inputBox.mentionExtensionsLimit);
        return Promise.reject(new Error("Too many extension mentions"));
      }
      pendingDraftSubmissionRef.current = {
        key: draftKey,
        text: textInput.value,
        skillName: null,
      };
      // What this send carries, so a late onSent retires only that.
      const sendingLifetime = composerLifetimeRef.current;
      const sentDraftTexts = [textInput.value, reconciledDraft.text];
      const sentAttachmentPaths = new Set(
        projectAttachments.map((attachment) => attachment.virtual_path),
      );
      const additionalKwargs = {
        ...extensionMetadata,
        ...(allowWorkerReferences
          ? workerReferenceMetadata(textInput.value, workers, t.pages.untitled)
          : {}),
        ...(WEB_SEARCH_AVAILABLE && webSearchEnabled
          ? { web_search_enabled: true }
          : {}),
        ...skillMessage?.metadata,
        ...(quotes.length ? buildReferenceMessageMetadata(quoteContexts) : {}),
        ...(referenceIds.length
          ? buildConversationReferenceMetadata(activeConversations)
          : {}),
        ...(stagedFiles.length > 0 ? { files: stagedFiles } : {}),
      };
      const submitOptions: InputBoxSubmitOptions = {
        attachmentUploads,
        resolvedSelection: pendingSelection,
        ...(Object.keys(additionalKwargs).length ? { additionalKwargs } : {}),
        ...(quotes.length
          ? {
              additionalInputMessages: [
                buildHiddenConversationQuoteMessage({
                  contexts: quoteContexts,
                }),
              ],
            }
          : {}),
        ...(referenceIds.length
          ? { conversationReferences: referenceIds }
          : {}),
        // Clear one-time state only once the send is genuinely dispatched.
        // `onSent` never fires for a dropped send or a failed attachment
        // upload, so a retry keeps its quotes, references and staged files.
        onSent: () => {
          if (composerLifetimeRef.current !== sendingLifetime) {
            // The upload finished after the composer moved to another
            // conversation or unmounted. Leave live state alone and retire
            // only what this send persisted, keeping anything a later
            // composer saved or staged since.
            retireSentComposerDraft(
              getSessionComposerDraftStorage(),
              draftKey,
              sentDraftTexts,
            );
            retireProjectAttachments(threadId, projectAttachments);
            return;
          }
          setMentionQuery(null);
          setMentionButtonOpen(false);
          if (pendingDraftSubmissionRef.current?.key === draftKey) {
            acceptedDraftRef.current = {
              key: draftKey,
              text: textInput.value,
              skillName: null,
            };
            pendingDraftSubmissionRef.current = null;
            latestDraftRef.current = null;
            invalidateDraftSaveTimer();
            clearComposerDraft(getSessionComposerDraftStorage(), draftKey);
          }
          sidecar?.clearConversationQuotes(quoteIds);
          setConversationReferences([]);
          setDraftArtifactReferences([]);
          setProjectAttachments((previous) =>
            previous.filter(
              (attachment) => !sentAttachmentPaths.has(attachment.virtual_path),
            ),
          );
        },
      };
      const submit = () => {
        return onSubmit?.(
          skillMessage ? { ...message, text: skillMessage.text } : message,
          submitOptions,
        );
      };

      return submit();
    },
    [
      allowWorkerReferences,
      workers,
      t.pages.untitled,
      pendingSelection,
      attachmentUploads,
      artifacts,
      textInput.value,
      conversationReferences,
      draftArtifactReferences,
      draftKey,
      invalidateDraftSaveTimer,
      onSubmit,
      projectAttachments,
      setProjectAttachments,
      reportUploadLimitViolations,
      sidecar,
      t.inputBox.mentionMultipleSkills,
      t.inputBox.mentionExtensionsLimit,
      conversationCapability,
      threadId,
      uploadLimits,
      webSearchEnabled,
    ],
  );

  const handleStopStreaming = useCallback(() => {
    // Roles denied runs:cancel must not interrupt the in-progress turn —
    // the Gateway would 403 the cancel anyway. The submit-button click is
    // the only live entry point today (handleSubmit returns early with the
    // pleaseWaitStreaming toast while streaming), but gate in the handler
    // as defense-in-depth so any future stop path is covered too.
    if (!canStopStreaming) {
      return;
    }
    // Mark the in-progress turn as user-interrupted so the next
    // streaming->ready transition does not suggest follow-ups for it.
    stoppedByUserRef.current = true;
    onStop?.();
  }, [canStopStreaming, onStop]);

  const classifySubmit = useCallback(
    (text: string, uploadCount: number) =>
      getInputSubmitAction({
        text,
        // Staged project-shelf attachments count exactly like uploaded
        // files: submitThreadMessage maps them into the outgoing message's
        // ``additional_kwargs.files``, so an attachment-only submit must not
        // read as empty, and /goal or /compact must not intercept while an
        // attach chip or explicit conversation reference is present.
        fileCount:
          uploadCount +
          projectAttachments.length +
          conversationReferences.length +
          draftArtifactReferences.length +
          inlineRefs.length,
        status,
      }),
    [
      projectAttachments.length,
      conversationReferences.length,
      draftArtifactReferences.length,
      inlineRefs.length,
      status,
    ],
  );

  const submitWorkerMessage = useCallback(
    async (message: PromptInputMessage) => {
      if (!workerTaskId || !onSubmit)
        throw new Error("Worker input is unavailable");
      const sendingLifetime = composerLifetimeRef.current;
      // Save before dispatch, including when Queue is clicked before the
      // debounced draft write. Only this tab, user, thread and task may retry it.
      const previous = latestDraftRef.current;
      const saved =
        previous?.key === draftKey &&
        previous.draft.text.trim() === message.text
          ? previous.draft.workerInput
          : undefined;
      const workerInput =
        saved?.taskId === workerTaskId
          ? saved
          : { taskId: workerTaskId, requestId: uuid() };
      invalidateDraftSaveTimer();
      const draft = {
        text: textInput.value,
        skillName: null,
        workerInput,
      };
      latestDraftRef.current = { key: draftKey, draft };
      writeComposerDraft(getSessionComposerDraftStorage(), draftKey, draft);

      await onSubmit(message, {
        workerRequestId: workerInput.requestId,
        onSent: () => {
          if (composerLifetimeRef.current === sendingLifetime) {
            invalidateDraftSaveTimer();
          }
          retireSentComposerDraft(
            getSessionComposerDraftStorage(),
            draftKey,
            [draft.text],
            workerInput,
          );
        },
      });
    },
    [
      workerTaskId,
      onSubmit,
      draftKey,
      textInput.value,
      invalidateDraftSaveTimer,
    ],
  );

  const handleSubmit = useCallback(
    async (message: PromptInputMessage, event?: FormEvent<HTMLFormElement>) => {
      if (
        (event &&
          unfinishedSuggestionSubmissions.current.has(event.nativeEvent)) ||
        suggestionPlaceholderFor(message.text)
      )
        rejectUnfinishedSuggestion(message.text);
      if (managedWorkerMode) {
        if (disabled || inputLocked || !canCreateRuns || !message.text.trim()) {
          throw new Error("Worker input is unavailable");
        }
        if (
          message.files.length ||
          draftArtifactReferences.length ||
          projectAttachments.length ||
          conversationReferences.length ||
          inlineRefs.length ||
          sidecar?.conversationQuotes.length
        ) {
          toast.info(t.coordinationTasks.textOnly);
          throw new Error("Managed workers accept text only");
        }
        message = { ...message, text: message.text.trim() };
      }
      if (mentionInFlight.current)
        return Promise.reject(new Error("Reference is loading"));
      if (status === "streaming") {
        if (canSendBusyInput && onBusySubmit) {
          if (runInputInFlight.current)
            return Promise.reject(new Error("input-in-flight"));
          // CeCeMate shows local uploads as reference chips inside the editor.
          // The run input endpoint receives those files separately as multipart.
          const refs = inlineReferences(message.text);
          if (
            projectAttachments.length ||
            conversationReferences.length ||
            draftArtifactReferences.length ||
            refs.some(
              (ref) =>
                ref.kind !== "attachment" ||
                !attachmentParts.some((part) => ref.id === `local:${part.id}`),
            ) ||
            (sidecar?.conversationQuotes.length ?? 0)
          ) {
            toast.info(t.inputBox.runInputUnsupported);
            return Promise.reject(new Error("busy-input-unsupported"));
          }
          let busyText = message.text;
          for (const ref of refs.reverse()) {
            busyText =
              busyText.slice(0, ref.start) +
              busyText.slice(ref.end).replace(/^ /, "");
          }
          if (!managedWorkerMode && busyText.trimStart().startsWith("/")) {
            toast.info(t.inputBox.runInputUnsupported);
            throw new Error("busy-input-unsupported");
          }
          if (
            runInputMode === "steer" &&
            (!busyText.trim() || message.files.length)
          ) {
            toast.info(t.inputBox.runInputTextOnly);
            return Promise.reject(new Error("text-input-required"));
          }
          const files = message.files.flatMap(({ file }) =>
            file instanceof File ? [file] : [],
          );
          if (files.length !== message.files.length) {
            toast.error(t.uploads.notReady);
            return Promise.reject(new Error("Attachments not ready."));
          }
          if (!files.length && !busyText.trim()) {
            return Promise.reject(new Error("empty-input"));
          }
          const { violations } = validateUploadLimits([], files, uploadLimits);
          if (violations.length) {
            reportUploadLimitViolations(violations);
            return Promise.reject(new Error("Attachment limits exceeded."));
          }
          abortVoiceInput();
          const lifetime = composerLifetimeRef.current;
          runInputInFlight.current = true;
          setRunInputSending(true);
          try {
            if (managedWorkerMode) await submitWorkerMessage(message);
            else await onBusySubmit(busyText, runInputMode, files);
            return;
          } finally {
            if (lifetime === composerLifetimeRef.current) {
              runInputInFlight.current = false;
              setRunInputSending(false);
            }
          }
        }
        toast.info(t.inputBox.pleaseWaitStreaming);
        return Promise.reject(new Error("streaming"));
      }
      if (selectedWorkers.length > MAX_WORKER_REFERENCES) {
        toast.warning(t.inputBox.mentionWorkersLimit);
        return Promise.reject(new Error("Too many worker references."));
      }
      if (managedWorkerMode) {
        await submitWorkerMessage(message);
        return;
      }
      abortVoiceInput();
      message = { ...message, text: readableReferences(message.text) };
      const submitAction = classifySubmit(message.text, message.files.length);
      if (agentModelUnavailable && startsRun(submitAction)) {
        throw new Error("Agent model unavailable");
      }
      // Check run-starting actions before goal preparation or persistence:
      // saving a goal also clears the draft and announces success. Status,
      // clear, and compact commands do not start runs and keep their own gates.
      if (!canCreateRuns && startsRun(submitAction)) {
        toast.info(t.inputBox.startTurnUnavailable);
        return Promise.reject(new Error("runs-create-denied"));
      }
      if (submitAction.kind === "goal") {
        if (
          submitAction.command.kind === "set" &&
          isGoalObjectiveTooLong(submitAction.command.objective)
        ) {
          toast.error(
            t.inputBox.goalTooLong.replace("{max}", () =>
              String(MAX_GOAL_OBJECTIVE_CHARS),
            ),
          );
          // Reject so the composer keeps the user's text for editing instead of
          // clearing it (PromptInput only preserves input on a rejected submit).
          return Promise.reject(new Error("goal-too-long"));
        }
        if (submitAction.command.kind === "set") {
          // A goal-set PUT creates the thread server-side when missing, so a
          // project-scoped new chat must assign membership first. The prepare
          // callback toasts its own failure; reject so the composer keeps the
          // text for a retry instead of issuing an unassigned goal.
          //
          // Fence against conversation switches while preparation runs: the
          // goal PUT registers its AbortController only when it starts, so
          // the thread-change/unmount cleanup cannot cancel an in-flight
          // prepare. Capture the goal-request epoch before the await — the
          // cleanup bumps it via abortGoalRequest — and drop the stale
          // continuation before it can clear the new conversation's composer
          // or launch the abandoned submission.
          const requestEpoch = goalRequestStateRef.current.sequence;
          try {
            await onPrepareThread?.();
          } catch (error) {
            return Promise.reject(
              error instanceof Error
                ? error
                : new Error("thread preparation failed"),
            );
          }
          if (goalRequestStateRef.current.sequence !== requestEpoch) {
            // Reject (not resolve) so PromptInput keeps the current
            // conversation's composer text untouched.
            return Promise.reject(new Error("goal-preparation-stale"));
          }
        }
        promptHistoryIndexRef.current = null;
        promptHistoryDraftRef.current = "";
        const result = await handleGoalCommand(submitAction.command);
        if (result !== "saved") {
          // Reject so PromptInput leaves the composer alone: a failed command
          // keeps the /goal text for a retry, and a stale one leaves it to the
          // request or conversation that replaced it.
          return Promise.reject(new Error(`goal-command-${result}`));
        }
        // Only start a run when a goal was actually saved; status/clear never run.
        if (submitAction.command.kind === "set") {
          return submitThreadMessage({
            ...message,
            text: submitAction.command.objective,
            files: [],
          });
        }
        return;
      }
      if (submitAction.kind === "compact") {
        return handleCompactCommand();
      }
      if (submitAction.kind === "empty") {
        return;
      }
      await submitThreadMessage(message);
    },
    [
      abortVoiceInput,
      classifySubmit,
      agentModelUnavailable,
      managedWorkerMode,
      inputLocked,
      disabled,
      submitWorkerMessage,
      sidecar,
      t.coordinationTasks.textOnly,
      selectedWorkers.length,
      t.inputBox.mentionWorkersLimit,
      canCreateRuns,
      canSendBusyInput,
      attachmentParts,
      onBusySubmit,
      runInputMode,
      uploadLimits,
      reportUploadLimitViolations,
      t.uploads.notReady,
      suggestionPlaceholderFor,
      rejectUnfinishedSuggestion,
      handleCompactCommand,
      handleGoalCommand,
      onPrepareThread,
      projectAttachments.length,
      conversationReferences.length,
      draftArtifactReferences.length,
      inlineRefs.length,
      status,
      submitThreadMessage,
      t.inputBox.goalTooLong,
      t.inputBox.pleaseWaitStreaming,
      t.inputBox.runInputTextOnly,
      t.inputBox.runInputUnsupported,
      t.inputBox.startTurnUnavailable,
    ],
  );

  const slashCommandQuery = useMemo(
    () => getLeadingSlashCommandQuery(textInput.value ?? ""),
    [textInput.value],
  );
  const commandSuggestions = useMemo(
    () =>
      slashCommandQuery === null || hasInlineReferences
        ? []
        : getMatchingSlashCommands(slashCommandQuery, builtinSlashCommands),
    [builtinSlashCommands, hasInlineReferences, slashCommandQuery],
  );
  const showCommandSuggestions =
    !managedWorkerMode &&
    !disabled &&
    textareaFocused &&
    slashCommandQuery !== null &&
    commandSuggestions.length > 0 &&
    dismissedCommandSuggestionValue !== textInput.value;
  const isComposerDisabled = disabled === true;
  const isMockThread = isMock === true;
  const composerLocked =
    isComposerDisabled ||
    inputLocked === true ||
    polishingInput ||
    mentionBusy ||
    runInputSending;
  const showMentions =
    !managedWorkerMode &&
    !disabled &&
    !polishingInput &&
    (mentionButtonOpen || mentionQuery !== null);
  const showIntegratedSkillPicker = homeLayout && mentionButtonOpen;
  useLayoutEffect(() => {
    if (!showMentions || showIntegratedSkillPicker) return;
    const place = () => {
      const box = promptRootRef.current?.getBoundingClientRect();
      if (!box) return;
      const top = box.top - 12;
      const bottom = window.innerHeight - box.bottom - 12;
      const above = homeLayout ? !isWelcomeMode : top >= bottom;
      setMentionPlacement({
        above,
        maxHeight: Math.max(100, above ? top : bottom),
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [homeLayout, isWelcomeMode, showIntegratedSkillPicker, showMentions]);
  const closeMentions = useCallback(() => {
    if (mentionInFlight.current) return;
    dismissedMention.current = `${textInput.value}:${mentionQuery?.end}`;
    setMentionQuery(null);
    setMentionButtonOpen(false);
    setMentionError(null);
  }, [textInput.value, mentionQuery]);
  const openMentions = useCallback(() => {
    dismissedMention.current = null;
    const caret = inlineSkillTextRef.current
      ? referenceCaret(inlineSkillTextRef.current)
      : textareaRef.current?.selectionStart;
    if (caret != null) composerCaretRef.current = caret;
    setMentionQuery(null);
    setMentionButtonOpen(true);
    setMentionError(null);
  }, []);
  const openAttachmentDialog = useCallback(() => {
    const caret = inlineSkillTextRef.current
      ? referenceCaret(inlineSkillTextRef.current)
      : textareaRef.current?.selectionStart;
    composerCaretRef.current =
      caret ??
      Math.min(
        composerCaretRef.current ?? textInput.value.length,
        textInput.value.length,
      );
    attachments.openFileDialog();
  }, [attachments, textInput.value.length]);
  const updateMentionQuery = useCallback(
    (value: string, caret: number | null) => {
      if (caret !== null) composerCaretRef.current = caret;
      if (dismissedMention.current === `${value}:${caret}`) return;
      dismissedMention.current = null;
      setMentionButtonOpen(false);
      setMentionError(null);
      setMentionQuery(caret === null ? null : getMentionQuery(value, caret));
    },
    [],
  );
  function handleComposerMouseDown(event: ReactMouseEvent<HTMLFormElement>) {
    onMouseDown?.(event);
    const editor = inlineSkillTextRef.current;
    if (
      !editor ||
      composerLocked ||
      inlineSkillComposingRef.current ||
      event.defaultPrevented ||
      event.button !== 0 ||
      !(event.target instanceof HTMLElement) ||
      event.target === editor ||
      !event.target.contains(editor)
    )
      return;

    // Clicking outside the inline editing host would otherwise blur it.
    event.preventDefault();
    focusAfterDraftHydrationRef.current = false;
    focusReferenceAtPoint(editor, event.clientX, event.clientY);
    updateMentionQuery(textInput.value, referenceCaret(editor));
  }
  const focusComposerAt = useCallback((offset: number) => {
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.focus();
      textarea.setSelectionRange(offset, offset);
    } else if (inlineSkillTextRef.current)
      focusReferenceAt(inlineSkillTextRef.current, offset);
  }, []);
  const insertArtifactReference = useCallback(
    (artifact: (typeof artifacts)[number]) => {
      const originalText = textInput.value ?? "";
      if (
        inlineReferences(originalText).some(
          (reference) =>
            reference.kind === "artifact" && reference.id === artifact.handle,
        )
      ) {
        return;
      }
      const caret = Math.min(
        inlineSkillTextRef.current
          ? (referenceCaret(inlineSkillTextRef.current) ??
              composerCaretRef.current ??
              textInput.value.length)
          : (textareaRef.current?.selectionStart ?? originalText.length),
        originalText.length,
      );
      const inserted = `${referenceToken(
        "artifact",
        artifact.handle,
        artifact.display_name,
      )} `;
      const nextText =
        originalText.slice(0, caret) + inserted + originalText.slice(caret);
      flushSync(() => {
        textInput.setInput(nextText);
        setInlineEditorActive(true);
      });
      focusComposerAt(caret + inserted.length);
    },
    [focusComposerAt, textInput],
  );
  useEffect(() => {
    const handleArtifactReferenceRequest = (event: Event) => {
      if (composerLocked) return;
      const detail = (event as CustomEvent<ArtifactReferenceRequest>).detail;
      if (detail?.threadId !== threadId) return;
      const artifact = artifacts.find(
        (item) => item.handle === detail.artifactHandle,
      );
      if (artifact) insertArtifactReference(artifact);
    };
    window.addEventListener(
      ARTIFACT_REFERENCE_REQUEST_EVENT,
      handleArtifactReferenceRequest,
    );
    return () =>
      window.removeEventListener(
        ARTIFACT_REFERENCE_REQUEST_EVENT,
        handleArtifactReferenceRequest,
      );
  }, [artifacts, composerLocked, insertArtifactReference, threadId]);
  useEffect(() => {
    if (!homeLayout) {
      return;
    }
    const originalText = textInput.value ?? "";
    const attachmentReferences = inlineReferences(originalText).filter(
      (reference) => reference.kind === "attachment",
    );
    const availableIds = new Set(
      inlineAttachmentItems.map((attachment) => attachment.id),
    );
    let nextText = originalText;
    for (const reference of attachmentReferences.reverse()) {
      if (!availableIds.has(reference.id)) {
        nextText =
          nextText.slice(0, reference.start) + nextText.slice(reference.end);
      }
    }
    const existingIds = new Set(
      inlineReferences(nextText)
        .filter((reference) => reference.kind === "attachment")
        .map((reference) => reference.id),
    );
    const missing = inlineAttachmentItems.filter(
      (attachment) => !existingIds.has(attachment.id),
    );
    if (missing.length === 0 && nextText === originalText) {
      return;
    }
    const caret = Math.min(
      composerCaretRef.current ?? textInput.value.length,
      nextText.length,
    );
    const inserted = missing.length
      ? `${missing
          .map((attachment) =>
            referenceToken("attachment", attachment.id, attachment.label),
          )
          .join(" ")} `
      : "";
    nextText = nextText.slice(0, caret) + inserted + nextText.slice(caret);
    textInput.setInput(nextText);
    setInlineEditorActive(true);
    scheduleDraftSave({ text: nextText, skillName: null });
    requestAnimationFrame(() => focusComposerAt(caret + inserted.length));
  }, [
    focusComposerAt,
    homeLayout,
    inlineAttachmentItems,
    scheduleDraftSave,
    textInput,
  ]);
  const insertWorkerReference = useCallback(
    (
      worker: WorkerReference,
      closeForReference?: (restoreFocus: () => void) => void,
    ) => {
      if (!allowWorkerReferences || composerLocked || mentionInFlight.current)
        return;
      const value = textInput.value;
      const caret = Math.min(
        composerCaretRef.current ?? value.length,
        value.length,
      );
      let focusOffset = caret;
      let next = value;
      if (!selectedWorkers.includes(worker.taskId)) {
        if (selectedWorkers.length >= MAX_WORKER_REFERENCES) {
          toast.warning(t.inputBox.mentionWorkersLimit);
        } else {
          const prefix =
            caret > 0 && !/\s$/.test(value.slice(0, caret)) ? " " : "";
          const insertion =
            prefix +
            referenceToken("worker", worker.taskId, worker.title) +
            " ";
          next = value.slice(0, caret) + insertion + value.slice(caret);
          focusOffset = caret + insertion.length;
          composerCaretRef.current = focusOffset;
        }
      }
      flushSync(() => {
        closeForReference?.(() => focusComposerAt(focusOffset));
        closeMentions();
        if (next !== value) textInput.setInput(next);
      });
      if (next !== value) {
        scheduleDraftSave({ text: next, skillName: null }, draftKey);
        flushLatestDraft(draftKey);
      }
      focusComposerAt(focusOffset);
      if (
        document.activeElement !==
        (inlineSkillTextRef.current ?? textareaRef.current)
      ) {
        const lifetime = composerLifetimeRef.current;
        requestAnimationFrame(() => {
          if (lifetime === composerLifetimeRef.current)
            focusComposerAt(focusOffset);
        });
      }
    },
    [
      allowWorkerReferences,
      composerLocked,
      textInput,
      selectedWorkers,
      closeMentions,
      t.inputBox.mentionWorkersLimit,
      draftKey,
      scheduleDraftSave,
      flushLatestDraft,
      focusComposerAt,
    ],
  );
  const insertWorkerReferenceRef = useRef(insertWorkerReference);
  useLayoutEffect(() => {
    insertWorkerReferenceRef.current = insertWorkerReference;
  }, [insertWorkerReference]);
  useEffect(() => {
    if (!allowWorkerReferences || composerLocked || !registerReferenceTarget)
      return;
    registerReferenceTarget((worker, closeForReference) =>
      insertWorkerReferenceRef.current(worker, closeForReference),
    );
    return () => registerReferenceTarget(null);
  }, [
    allowWorkerReferences,
    composerLocked,
    registerReferenceTarget,
    threadId,
  ]);
  const selectMention = useCallback(
    async (selection: MentionSelection) => {
      if (mentionInFlight.current || disabled || polishingInput) return;
      const epoch = mentionEpoch.current;
      const originalText = textInput.value;
      const caret =
        mentionQuery?.start ??
        Math.min(
          composerCaretRef.current ?? textInput.value.length,
          originalText.length,
        );
      const selectionId =
        selection.kind === "skill"
          ? selection.skill.name
          : selection.kind === "conversation"
            ? selection.reference.threadId
            : selection.kind === "extension"
              ? extensionMentionId(selection.reference)
              : selection.kind === "worker"
                ? selection.worker.taskId
                : null;
      const selected =
        selectionId &&
        inlineReferences(originalText).some(
          (ref) => ref.kind === selection.kind && ref.id === selectionId,
        );
      if (selected) {
        let next = mentionQuery
          ? originalText.slice(0, mentionQuery.start) +
            originalText.slice(mentionQuery.end)
          : originalText;
        for (const ref of inlineReferences(next).reverse()) {
          if (ref.kind === selection.kind && ref.id === selectionId)
            next = next.slice(0, ref.start) + next.slice(ref.end);
        }
        if (selection.kind === "conversation")
          setConversationReferences((previous) =>
            previous.filter((ref) => ref.threadId !== selectionId),
          );
        flushSync(() => {
          textInput.setInput(next);
          setMentionQuery(null);
          setMentionButtonOpen(false);
        });
        focusComposerAt(Math.min(caret, next.length));
        return;
      }
      let token = "";
      if (selection.kind === "worker") {
        if (!allowWorkerReferences) return;
        if (selectedWorkers.length >= MAX_WORKER_REFERENCES) {
          toast.warning(t.inputBox.mentionWorkersLimit);
          return;
        }
        token = referenceToken(
          "worker",
          selection.worker.taskId,
          selection.worker.title,
        );
      }
      if (selection.kind === "skill")
        token = referenceToken(
          "skill",
          selection.skill.name,
          skillDisplayName(selection.skill),
        );
      if (selection.kind === "conversation")
        token = referenceToken(
          "conversation",
          selection.reference.threadId,
          selection.reference.title,
        );
      if (selection.kind === "extension")
        token = referenceToken(
          "extension",
          extensionMentionId(selection.reference),
          selection.reference.label,
        );
      if (selection.kind === "file")
        token = referenceToken(
          "file",
          selection.document.id,
          selection.document.name,
        );
      const inserted = token ? token + " " : "";
      const nextText =
        originalText.slice(0, caret) +
        inserted +
        originalText.slice(mentionQuery?.end ?? caret);
      if (selection.kind === "file") {
        if (!projectId) return;
        const duplicate = projectAttachments.some(
          (file) =>
            file.source_document_id === selection.document.id &&
            file.source_project_id === projectId,
        );
        if (!duplicate) {
          const allSizes = [
            ...projectAttachments.map((file) => file.size_bytes),
            ...attachments.files.map((file) => file.file?.size ?? 0),
            selection.document.size_bytes,
          ];
          if (
            uploadLimits &&
            (allSizes.length > uploadLimits.max_files ||
              allSizes.reduce((a, b) => a + b, 0) >
                uploadLimits.max_total_size ||
              selection.document.size_bytes > uploadLimits.max_file_size)
          ) {
            setMentionError(
              t.uploads.limitsHint(
                uploadLimits.max_files,
                formatUploadSize(uploadLimits.max_file_size),
                formatUploadSize(uploadLimits.max_total_size),
              ),
            );
            return;
          }
          mentionInFlight.current = true;
          setMentionBusy(true);
          setMentionError(null);
          try {
            await onPrepareThread?.();
            if (epoch !== mentionEpoch.current) return;
            const attached = await attachProjectDocument(
              projectId,
              selection.document.id,
              threadId,
            );
            if (epoch !== mentionEpoch.current) return;
            setProjectAttachments((previous) => [
              ...previous.filter(
                (file) => file.virtual_path !== attached.virtual_path,
              ),
              {
                ...attached,
                source_document_id: selection.document.id,
                source_project_id: projectId,
              },
            ]);
          } catch {
            if (epoch === mentionEpoch.current)
              setMentionError(t.inputBox.mentionAttachFailed);
            return;
          } finally {
            if (epoch === mentionEpoch.current) {
              mentionInFlight.current = false;
              setMentionBusy(false);
            }
          }
        }
      } else if (selection.kind === "conversation") {
        setConversationReferences((previous) =>
          previous.some(
            (item) => item.threadId === selection.reference.threadId,
          )
            ? previous
            : [...previous, selection.reference],
        );
      } else if (selection.kind === "upload") {
        // Keep the native file dialog in the user gesture for browser permission.
        attachments.openFileDialog();
      }
      if (
        selection.kind === "file" &&
        onReferenceFileAttached &&
        draftThreadId !== threadId
      ) {
        // A prepared new conversation now owns real files. Move its draft to
        // the durable identity before the page replaces /new with that ID.
        const storage = getSessionComposerDraftStorage();
        const nextKey = buildComposerDraftKey({
          userId: user?.id ?? "anonymous",
          agentName:
            draftAgentName ??
            (typeof context.agent_name === "string"
              ? context.agent_name
              : null),
          threadId,
        });
        writeComposerDraft(storage, nextKey, {
          text: nextText,
          skillName: null,
          ...(conversationReferences.length ? { conversationReferences } : {}),
        });
        invalidateDraftSaveTimer();
        latestDraftRef.current = null;
        clearComposerDraft(storage, draftKey);
      }
      // Commit the replacement editor before restoring its selection. Deferring
      // to the next frame can misplace typing or overwrite a later caret move.
      flushSync(() => {
        textInput.setInput(nextText);
        setMentionQuery(null);
        setMentionButtonOpen(false);
        setMentionError(null);
      });
      focusComposerAt(caret + inserted.length);
      if (selection.kind === "file") onReferenceFileAttached?.();
    },
    [
      attachments,
      allowWorkerReferences,
      selectedWorkers.length,
      context.agent_name,
      conversationReferences,
      draftAgentName,
      draftKey,
      draftThreadId,
      invalidateDraftSaveTimer,
      onReferenceFileAttached,
      user?.id,
      disabled,
      focusComposerAt,
      mentionQuery,
      onPrepareThread,
      polishingInput,
      projectAttachments,
      projectId,
      setProjectAttachments,
      t,
      textInput,
      threadId,
      uploadLimits,
    ],
  );
  useEffect(() => {
    if (!showMentions) return;
    const dismiss = (event: PointerEvent) => {
      if (
        event.target instanceof Node &&
        !promptRootRef.current?.contains(event.target)
      )
        closeMentions();
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [showMentions, closeMentions]);
  // A denied runs:cancel role sees a disabled stop affordance, not a removed
  // one — the composer must still show that a turn is in flight.
  const stopDenied = status === "streaming" && !canStopStreaming;
  // Mirror for runs:create on the send side. While streaming the button is
  // the stop affordance (gated above), so the send denial only applies to
  // the send state.
  const sendDenied = status !== "streaming" && !canCreateRuns;
  const modelBlocksSubmit =
    agentModelUnavailable &&
    status !== "streaming" &&
    startsRun(
      classifySubmit(
        readableReferences(textInput.value),
        attachmentParts.length,
      ),
    );
  const submitTitle = stopDenied
    ? t.inputBox.stopStreamingUnavailable
    : sendDenied
      ? t.inputBox.startTurnUnavailable
      : status === "streaming"
        ? t.inputBox.stopRun
        : undefined;
  const inputPolishUndoAvailable =
    !polishingInput &&
    inputPolishUndo !== null &&
    (textInput.value ?? "") === inputPolishUndo.rewrittenText;
  const polishableInputText = homeLayout
    ? textWithoutReferences(textInput.value ?? "")
    : (textInput.value ?? "");
  const inputPolishDisabled =
    isComposerDisabled ||
    isMockThread ||
    polishingInput ||
    (!inputPolishUndoAvailable &&
      (status === "streaming" ||
        slashCommandQuery !== null ||
        !canPolishInput(polishableInputText)));
  const speechRecognitionConstructor = useMemo(
    () =>
      typeof window === "undefined"
        ? null
        : getSpeechRecognitionConstructor(window),
    [],
  );
  const getVoiceInputErrorMessage = useCallback(
    (kind: SpeechRecognitionErrorKind) => {
      switch (kind) {
        case "permission_denied":
          return t.inputBox.voiceInputPermissionDenied;
        case "microphone_unavailable":
          return t.inputBox.voiceInputMicrophoneUnavailable;
        case "unsupported_language":
          return t.inputBox.voiceInputUnsupportedLanguage;
        case "network":
          return t.inputBox.voiceInputNetworkError;
        case "no_speech":
          return t.inputBox.voiceInputNoSpeech;
        case "cancelled":
          return null;
        default:
          return t.inputBox.voiceInputFailed;
      }
    },
    [t],
  );

  const startVoiceRecognition = useCallback(
    (options: VoiceRecognitionStartOptions = {}) => {
      if (composerLocked || !speechRecognitionConstructor) {
        return false;
      }

      const recognition = new speechRecognitionConstructor();
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = getSpeechRecognitionLanguage(locale);
      recognition.maxAlternatives = 1;
      voiceLastErrorKindRef.current = null;
      voiceLatestTextRef.current = voiceBaseTextRef.current;
      voiceRecognitionRef.current = recognition;

      recognition.onresult = (event) => {
        if (voiceRecognitionRef.current !== recognition) {
          return;
        }
        const transcript = readSpeechRecognitionTranscript(event.results).text;
        const nextValue = appendSpeechTranscript(
          voiceBaseTextRef.current,
          transcript,
        );
        voiceLatestTextRef.current = nextValue;
        textInput.setInput(nextValue);
      };
      recognition.onerror = (event) => {
        const errorKind = mapSpeechRecognitionError(event.error);
        voiceLastErrorKindRef.current = errorKind;
        if (
          !voiceStopRequestedRef.current &&
          shouldRestartSpeechRecognition(errorKind)
        ) {
          return;
        }

        const message = getVoiceInputErrorMessage(errorKind);
        if (message) {
          toast.error(message);
        }
      };
      recognition.onend = () => {
        const shouldRestart =
          voiceRecognitionRef.current === recognition &&
          !voiceStopRequestedRef.current &&
          shouldRestartSpeechRecognition(voiceLastErrorKindRef.current);
        if (shouldRestart) {
          voiceBaseTextRef.current = voiceLatestTextRef.current;
          cleanupVoiceRecognition(recognition, { keepListening: true });
          voiceRestartTimerRef.current = setTimeout(() => {
            voiceRestartTimerRef.current = null;
            if (voiceStopRequestedRef.current) {
              cleanupVoiceRecognition(null);
              return;
            }
            const restarted = startVoiceRecognitionRef.current?.() ?? false;
            if (!restarted) {
              cleanupVoiceRecognition(null);
            }
          }, 150);
          return;
        }
        cleanupVoiceRecognition(recognition);
      };

      setVoiceListening(true);
      try {
        recognition.start();
        if (options.focusAfterStart) {
          requestAnimationFrame(() => {
            if (inlineSkillTextRef.current) {
              focusContentEditableEnd(inlineSkillTextRef.current);
            } else {
              textareaRef.current?.focus();
            }
          });
        }
        return true;
      } catch {
        cleanupVoiceRecognition(recognition);
        toast.error(t.inputBox.voiceInputFailed);
        return false;
      }
    },
    [
      cleanupVoiceRecognition,
      composerLocked,
      getVoiceInputErrorMessage,
      locale,
      speechRecognitionConstructor,
      t.inputBox.voiceInputFailed,
      textInput,
    ],
  );

  useEffect(() => {
    startVoiceRecognitionRef.current = startVoiceRecognition;
  }, [startVoiceRecognition]);

  const stopVoiceInput = useCallback(() => {
    const recognition = voiceRecognitionRef.current;
    voiceStopRequestedRef.current = true;
    if (!recognition) {
      cleanupVoiceRecognition(null);
      return;
    }
    try {
      recognition.stop();
    } catch {
      cleanupVoiceRecognition(recognition);
    }
  }, [cleanupVoiceRecognition]);

  useEffect(() => {
    if (composerLocked && voiceListening) {
      stopVoiceInput();
    }
  }, [composerLocked, stopVoiceInput, voiceListening]);

  useEffect(() => {
    return () => abortVoiceInput();
  }, [abortVoiceInput, threadId]);

  useEffect(() => {
    setCommandSuggestionIndex(0);
  }, [slashCommandQuery, commandSuggestions.length]);

  const applyCommandSuggestion = useCallback(
    (suggestion: SlashCommandSuggestion) => {
      const nextValue = `/${suggestion.name} `;
      // Commit the controlled text before moving the caret so React's selection
      // restoration cannot put fast typing back inside the command name.
      flushSync(() => {
        textInput.setInput(nextValue);
        setDismissedCommandSuggestionValue(nextValue);
      });
      const editor = inlineSkillTextRef.current;
      if (editor) {
        focusReferenceAt(editor, nextValue.length);
      } else {
        focusComposerAt(nextValue.length);
      }
    },
    [focusComposerAt, textInput],
  );

  const handleCommandSuggestionKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      if (!showCommandSuggestions) {
        return;
      }

      if (event.key === "ArrowDown") {
        event.preventDefault();
        setCommandSuggestionIndex(
          (index) => (index + 1) % commandSuggestions.length,
        );
        return;
      }

      if (event.key === "ArrowUp") {
        event.preventDefault();
        setCommandSuggestionIndex(
          (index) =>
            (index - 1 + commandSuggestions.length) % commandSuggestions.length,
        );
        return;
      }

      if (event.key === "Enter" || event.key === "Tab") {
        if (event.shiftKey) {
          return;
        }
        event.preventDefault();
        const selectedCommand = commandSuggestions[commandSuggestionIndex];
        if (selectedCommand) {
          applyCommandSuggestion(selectedCommand);
        }
        return;
      }

      if (event.key === "Escape") {
        event.preventDefault();
        setDismissedCommandSuggestionValue(textInput.value);
      }
    },
    [
      applyCommandSuggestion,
      showCommandSuggestions,
      commandSuggestionIndex,
      commandSuggestions,
      textInput.value,
    ],
  );

  const setPromptHistoryValue = useCallback(
    (value: string, placeholder?: SuggestionTemplatePlaceholder) => {
      setSuggestionPlaceholder(value, placeholder);
      textInput.setInput(value);
      requestAnimationFrame(() => {
        if (inlineSkillTextRef.current)
          focusReferenceAt(inlineSkillTextRef.current, value.length);
        else {
          const textarea = textareaRef.current;
          textarea?.focus();
          textarea?.setSelectionRange(value.length, value.length);
        }
      });
    },
    [setSuggestionPlaceholder, textInput],
  );

  const handlePolishInput = useCallback(async () => {
    if (inputPolishDisabled) {
      return;
    }

    const originalText = textInput.value ?? "";
    const controller = new AbortController();
    inputPolishRequestRef.current.controller?.abort();
    const sequence = inputPolishRequestRef.current.sequence + 1;
    inputPolishRequestRef.current = {
      controller,
      sequence,
    };
    setPolishingInput(true);

    try {
      const result = await polishInputDraft(
        {
          text: polishTextWithReferences(originalText),
          locale,
          thread_id: threadId,
        },
        { signal: controller.signal },
      );

      const isCurrentRequest =
        inputPolishRequestRef.current.controller === controller &&
        inputPolishRequestRef.current.sequence === sequence &&
        !controller.signal.aborted;
      if (!isCurrentRequest || (textInput.value ?? "") !== originalText) {
        return;
      }

      const rewrittenText = restoreReferenceLabels(
        originalText,
        result.rewritten_text.trim(),
      );
      if (rewrittenText === null) {
        toast.error(t.inputBox.inputPolishReferenceMismatch);
        return;
      }
      if (!rewrittenText || !result.changed) {
        toast.info(t.inputBox.inputPolishNoChanges);
        return;
      }
      const originalPlaceholder = suggestionPlaceholderFor(originalText);
      let rewrittenPlaceholder: SuggestionTemplatePlaceholder | undefined;
      if (originalPlaceholder) {
        const { text } = originalPlaceholder;
        const start = findUniqueTextOutsideReferences(rewrittenText, text);
        // A rewrite can reorder the text. Carry the field forward only when
        // its occurrence is unambiguous in both versions.
        if (
          start === undefined ||
          findUniqueTextOutsideReferences(originalText, text) !==
            originalPlaceholder.start
        ) {
          toast.warning(t.inputBox.suggestionPlaceholderRequired);
          focusSuggestionPlaceholder(originalText);
          return;
        }
        rewrittenPlaceholder = { text, start, end: start + text.length };
      }

      // Applying the rewrite replaces the draft outside the textarea change
      // handler, so clear any in-progress history browse state; otherwise a
      // stale index would let the next ArrowDown overwrite the rewrite.
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";
      setPromptHistoryValue(rewrittenText, rewrittenPlaceholder);
      setInputPolishUndo({
        originalText,
        rewrittenText,
        suggestionPlaceholder: originalPlaceholder,
      });
    } catch (error) {
      const isCurrentRequest =
        inputPolishRequestRef.current.controller === controller &&
        inputPolishRequestRef.current.sequence === sequence;
      if (isAbortError(error) || !isCurrentRequest) {
        return;
      }
      toast.error(
        error instanceof Error ? error.message : t.inputBox.inputPolishFailed,
      );
    } finally {
      if (
        inputPolishRequestRef.current.controller === controller &&
        inputPolishRequestRef.current.sequence === sequence
      ) {
        inputPolishRequestRef.current.controller = null;
        setPolishingInput(false);
      }
    }
  }, [
    focusSuggestionPlaceholder,
    inputPolishDisabled,
    locale,
    setPromptHistoryValue,
    suggestionPlaceholderFor,
    t.inputBox.inputPolishFailed,
    t.inputBox.inputPolishNoChanges,
    t.inputBox.inputPolishReferenceMismatch,
    t.inputBox.suggestionPlaceholderRequired,
    textInput,
    threadId,
  ]);

  const handleUndoInputPolish = useCallback(() => {
    if (!inputPolishUndoAvailable || inputPolishUndo === null) {
      return;
    }
    promptHistoryIndexRef.current = null;
    promptHistoryDraftRef.current = "";
    setPromptHistoryValue(
      inputPolishUndo.originalText,
      inputPolishUndo.suggestionPlaceholder,
    );
    setInputPolishUndo(null);
  }, [inputPolishUndo, inputPolishUndoAvailable, setPromptHistoryValue]);

  const handlePromptHistoryKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      if (
        event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        event.shiftKey ||
        isIMEComposing(event) ||
        promptHistory.length === 0 ||
        (event.key !== "ArrowUp" && event.key !== "ArrowDown")
      ) {
        return;
      }

      const currentValue = textInput.value ?? "";
      const currentHistoryIndex = promptHistoryIndexRef.current;
      const isBrowsingHistory = currentHistoryIndex !== null;

      if (!isBrowsingHistory && currentValue.length > 0) {
        return;
      }

      if (event.key === "ArrowUp") {
        event.preventDefault();
        const nextIndex = isBrowsingHistory
          ? Math.max(currentHistoryIndex - 1, 0)
          : promptHistory.length - 1;
        if (!isBrowsingHistory) {
          promptHistoryDraftRef.current = currentValue;
        }
        promptHistoryIndexRef.current = nextIndex;
        setPromptHistoryValue(promptHistory[nextIndex] ?? "");
        return;
      }

      if (!isBrowsingHistory) {
        return;
      }

      event.preventDefault();
      if (currentHistoryIndex >= promptHistory.length - 1) {
        promptHistoryIndexRef.current = null;
        setPromptHistoryValue(promptHistoryDraftRef.current);
        promptHistoryDraftRef.current = "";
        return;
      }

      const nextIndex = currentHistoryIndex + 1;
      promptHistoryIndexRef.current = nextIndex;
      setPromptHistoryValue(promptHistory[nextIndex] ?? "");
    },
    [promptHistory, setPromptHistoryValue, textInput.value],
  );

  const canSuggest =
    status === "ready" &&
    !managedWorkerMode &&
    !isMockThread &&
    !isWelcomeMode &&
    canCreateRuns &&
    !composerLocked &&
    !voiceListening &&
    !showMentions &&
    textInput.value === "" &&
    !sidecar?.conversationQuotes.length &&
    attachmentParts.length === 0 &&
    projectAttachments.length === 0 &&
    conversationReferences.length === 0 &&
    draftArtifactReferences.length === 0;
  const draftReady = hydratedDraftKey === draftKey;
  const inlineSuggestion =
    canSuggest && draftReady && suggestionsEnabled ? candidate : undefined;

  const dismissInlineSuggestion = useCallback(() => {
    suggestionTurn.current?.request?.controller.abort();
    suggestionTurn.current = null;
    setCandidate(undefined);
  }, []);

  const acceptInlineSuggestion = useCallback(() => {
    if (
      !inlineSuggestion ||
      !suggestionTurn.current ||
      textareaComposing.current ||
      inlineSkillComposingRef.current ||
      textareaRef.current?.value ||
      inlineSkillTextRef.current?.textContent
    )
      return;
    const range = findSuggestionTemplatePlaceholder(inlineSuggestion);
    setSuggestionPlaceholder(
      inlineSuggestion,
      range
        ? { ...range, text: inlineSuggestion.slice(range.start, range.end) }
        : undefined,
    );
    flushSync(() => {
      dismissInlineSuggestion();
      textInput.setInput(inlineSuggestion);
    });
    if (range) focusSuggestionPlaceholder(inlineSuggestion, "immediate");
    else focusComposerAt(inlineSuggestion.length);
  }, [
    dismissInlineSuggestion,
    focusComposerAt,
    inlineSuggestion,
    textInput,
    focusSuggestionPlaceholder,
    setSuggestionPlaceholder,
  ]);

  const handleInlineSuggestionKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      if (
        !inlineSuggestion ||
        event.defaultPrevented ||
        event.shiftKey ||
        event.metaKey ||
        event.altKey ||
        event.ctrlKey ||
        (event.key !== "Tab" && event.key !== "Escape")
      )
        return;
      event.preventDefault();
      if (event.key === "Tab") acceptInlineSuggestion();
      else dismissInlineSuggestion();
    },
    [acceptInlineSuggestion, dismissInlineSuggestion, inlineSuggestion],
  );

  const handlePromptTextareaKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      // Same rule as the inline-skill editor: the catalog's navigation keys must
      // win over Enter-to-submit, but not mid-composition, where Enter belongs
      // to the IME candidate rather than the list. Safari's confirming Enter
      // carries neither composition flag; PromptInputTextarea drops it before
      // this handler runs.
      if (!isIMEComposing(event)) {
        if (showMentions) mentionPickerRef.current?.onKeyDown(event);
        if (event.defaultPrevented) return;
        handleInlineSuggestionKeyDown(event);
        if (event.defaultPrevented) return;
        handleCommandSuggestionKeyDown(event);
        if (event.defaultPrevented) {
          return;
        }
      }
      if (event.defaultPrevented) {
        return;
      }
      handlePromptHistoryKeyDown(event);
    },
    [
      handleInlineSuggestionKeyDown,
      showMentions,
      handlePromptHistoryKeyDown,
      handleCommandSuggestionKeyDown,
    ],
  );

  const handlePromptTextareaChange = useCallback(
    (event: ChangeEvent<HTMLTextAreaElement>) => {
      acceptedDraftRef.current = null;
      pendingDraftSubmissionRef.current = null;
      updateMentionQuery(
        event.currentTarget.value,
        event.currentTarget.selectionStart,
      );
      if (voiceListening) {
        abortVoiceInput();
      }
      abortInputPolishRequest();
      setInputPolishUndo(null);
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";
      scheduleDraftSave({
        text: event.currentTarget.value,
        skillName: null,
      });
    },
    [
      abortInputPolishRequest,
      abortVoiceInput,
      scheduleDraftSave,
      updateMentionQuery,
      voiceListening,
    ],
  );

  const updateInlineSkillTextInput = useCallback(
    (element: HTMLElement) => {
      acceptedDraftRef.current = null;
      pendingDraftSubmissionRef.current = null;
      if (voiceListening) {
        abortVoiceInput();
      }
      promptHistoryIndexRef.current = null;
      promptHistoryDraftRef.current = "";
      const nextText = readReferenceEditor(element);
      const refs = inlineReferences(nextText);
      const attachmentIds = new Set(
        refs.filter((ref) => ref.kind === "attachment").map((ref) => ref.id),
      );
      for (const attachment of attachmentParts) {
        if (!attachmentIds.has(`local:${attachment.id}`)) {
          attachments.remove(attachment.id);
        }
      }
      setConversationReferences((previous) => {
        const known = new Map(conversationReferenceCache.current);
        for (const reference of previous)
          known.set(reference.threadId, reference);
        return reconcileConversationReferences(
          nextText,
          [...known.values()],
          conversationCapability,
          threadId,
        ).references;
      });
      setProjectAttachments((previous) => {
        const ids = new Set(
          refs.filter((ref) => ref.kind === "file").map((ref) => ref.id),
        );
        return [
          ...previous.filter(
            (file) =>
              !file.source_document_id &&
              (managedWorkerMode ||
                attachmentIds.has(`project:${file.virtual_path}`)),
          ),
          ...[...ids].flatMap((id) => {
            const file = projectReferenceCache.current.get(id);
            return file ? [file] : [];
          }),
        ];
      });
      abortInputPolishRequest();
      setInputPolishUndo(null);
      const caret = referenceCaret(element);
      textInput.setInput(nextText);
      updateMentionQuery(nextText, caret);
      // The inline editor stays mounted after its last reference is removed.
      // Keep its native caret instead of scheduling a stale position that can
      // overwrite the caret set by a subsequently selected command.
      scheduleDraftSave({
        text: nextText,
        skillName: null,
      });
    },
    [
      conversationCapability,
      threadId,
      attachmentParts,
      attachments,
      abortVoiceInput,
      abortInputPolishRequest,
      setProjectAttachments,
      managedWorkerMode,
      scheduleDraftSave,
      textInput,
      updateMentionQuery,
      voiceListening,
    ],
  );

  useLayoutEffect(() => {
    if (hasInlineReferences) setInlineEditorActive(true);
    const element = inlineSkillTextRef.current;
    let focusFrame: number | null = null;
    if (element && !inlineSkillComposingRef.current) {
      renderReferenceEditor(
        element,
        textInput.value,
        resolveInlineReferenceImagePreview,
      );
      if (focusAfterDraftHydrationRef.current) {
        if (autoFocus && !composerLocked) {
          focusFrame = window.requestAnimationFrame(() => {
            if (
              focusAfterDraftHydrationRef.current &&
              inlineSkillTextRef.current === element &&
              element.isConnected
            ) {
              focusAfterDraftHydrationRef.current = false;
              focusContentEditableEnd(element);
            }
          });
        } else {
          focusAfterDraftHydrationRef.current = false;
        }
      }
    }
    return () => {
      if (focusFrame !== null) window.cancelAnimationFrame(focusFrame);
    };
  }, [
    autoFocus,
    composerLocked,
    hasInlineReferences,
    homeLayout,
    resolveInlineReferenceImagePreview,
    textInput.value,
  ]);

  const handleInlineSkillInput = useCallback(
    (event: FormEvent<HTMLSpanElement>) => {
      updateInlineSkillTextInput(event.currentTarget);
    },
    [updateInlineSkillTextInput],
  );

  const handleInlineSkillPaste = useCallback(
    (event: ClipboardEvent<HTMLSpanElement>) => {
      const pastedFiles = Array.from(event.clipboardData.items)
        .filter((item) => item.kind === "file")
        .flatMap((item) => {
          const file = item.getAsFile();
          return file ? [file] : [];
        });

      if (pastedFiles.length > 0) {
        event.preventDefault();
        const { accepted, message } = splitUnsupportedUploadFiles(pastedFiles);
        if (message) {
          toast.error(message);
        }
        if (accepted.length > 0) {
          attachments.add(accepted);
        }
        return;
      }

      const text =
        readReferenceClipboard(event.clipboardData) ??
        event.clipboardData.getData("text/plain");
      if (!text) {
        return;
      }

      event.preventDefault();
      if (insertPlainTextAtSelection(event.currentTarget, text)) {
        updateInlineSkillTextInput(event.currentTarget);
      }
    },
    [attachments, updateInlineSkillTextInput],
  );

  const handleInlineSkillCopy = useCallback(
    (event: ClipboardEvent<HTMLSpanElement>) => {
      const text = selectedReferenceEditorText(event.currentTarget);
      if (!text) return;
      event.preventDefault();
      writeReferenceClipboard(event.clipboardData, text);
    },
    [],
  );

  const handleInlineSkillCut = useCallback(
    (event: ClipboardEvent<HTMLSpanElement>) => {
      const root = event.currentTarget;
      const text = selectedReferenceEditorText(root);
      const selection = window.getSelection();
      if (!text || !selection?.rangeCount) return;

      event.preventDefault();
      writeReferenceClipboard(event.clipboardData, text);
      const range = selection.getRangeAt(0);
      range.deleteContents();
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
      updateInlineSkillTextInput(root);
    },
    [updateInlineSkillTextInput],
  );

  const handleInlineSkillKeyDown = useCallback(
    (event: KeyboardEvent<HTMLSpanElement>) => {
      if (isCompositionConfirmEnter(event, inlineCompositionEndedAt.current)) {
        event.preventDefault();
        return;
      }
      // The catalog can be reopened from here, so its navigation keys must win
      // over Enter-to-submit. Skip it mid-composition, where Enter belongs to
      // the IME candidate rather than the list.
      if (!isIMEComposing(event, inlineSkillComposingRef.current)) {
        if (
          !event.altKey &&
          !event.ctrlKey &&
          !event.metaKey &&
          !event.shiftKey &&
          (event.key === "ArrowLeft" || event.key === "ArrowRight") &&
          moveReferenceCaretAcrossChip(
            event.currentTarget,
            event.key === "ArrowLeft" ? "left" : "right",
          )
        ) {
          event.preventDefault();
          return;
        }
        if (
          !composerLocked &&
          !event.altKey &&
          !event.ctrlKey &&
          !event.metaKey &&
          !event.shiftKey &&
          (event.key === "Backspace" || event.key === "Delete") &&
          selectReferenceForDeletion(event.currentTarget, event.key)
        )
          return;
        if (showMentions) mentionPickerRef.current?.onKeyDown(event);
        if (event.defaultPrevented) return;
        handleInlineSuggestionKeyDown(event);
        if (event.defaultPrevented) return;
        handleCommandSuggestionKeyDown(event);
        if (event.defaultPrevented) {
          return;
        }
      }

      if (event.defaultPrevented) {
        return;
      }

      handlePromptHistoryKeyDown(event);
      if (event.defaultPrevented || event.key !== "Enter") return;

      if (isIMEComposing(event, inlineSkillComposingRef.current)) {
        return;
      }

      event.preventDefault();

      if (event.shiftKey) {
        if (insertPlainTextAtSelection(event.currentTarget, "\n")) {
          updateInlineSkillTextInput(event.currentTarget);
        }
        return;
      }

      event.currentTarget.closest("form")?.requestSubmit();
    },
    [
      composerLocked,
      showMentions,
      handlePromptHistoryKeyDown,
      handleInlineSuggestionKeyDown,
      handleCommandSuggestionKeyDown,
      updateInlineSkillTextInput,
    ],
  );

  // The display thread survives creation of the SDK thread and draft migration.
  useLayoutEffect(() => {
    wasStreamingRef.current = false;
    stoppedByUserRef.current = false;
    generatedTurns.current.clear();
    dismissInlineSuggestion();
    return () => suggestionTurn.current?.request?.controller.abort();
  }, [dismissInlineSuggestion, threadId, user?.id]);

  useLayoutEffect(() => {
    const wasStreaming = wasStreamingRef.current;
    wasStreamingRef.current = status === "streaming";
    const stopped = stoppedByUserRef.current;
    if (status !== "streaming") stoppedByUserRef.current = false;

    if (!wasStreaming && !suggestionTurn.current) return;
    if (stopped || !canSuggest || suggestionsEnabled === false) {
      dismissInlineSuggestion();
      return;
    }

    // A turn without an answer must not reuse an earlier turn's reply.
    const last = [...thread.messages]
      .reverse()
      .find(
        (m) =>
          m.type === "human" ||
          (m.type === "ai" &&
            !isHiddenFromUIMessage(m) &&
            textOfMessage(m)?.trim()),
      );
    const answerId = last?.type === "ai" ? last.id : undefined;
    if (
      !answerId ||
      (suggestionTurn.current && suggestionTurn.current.id !== answerId)
    ) {
      dismissInlineSuggestion();
      return;
    }

    // Only this completed reply may resume once config and the draft load.
    if (wasStreaming && !generatedTurns.current.has(answerId)) {
      suggestionTurn.current = { id: answerId };
    }
    const turn = suggestionTurn.current;
    if (!turn) return;
    const modelName =
      typeof context.model_name === "string" ? context.model_name : undefined;
    if (turn.request) {
      if (turn.request.modelName !== modelName) dismissInlineSuggestion();
      return;
    }
    if (!suggestionsEnabled || !draftReady) return;
    generatedTurns.current.add(answerId);
    const controller = new AbortController();
    turn.request = { controller, modelName };
    const recent = thread.messages
      .filter((m) => m.type === "human" || m.type === "ai")
      .filter((m) => !isHiddenFromUIMessage(m))
      .map((m) => ({
        role: m.type === "human" ? "user" : "assistant",
        content: textOfMessage(m) ?? "",
      }))
      .filter((m) => m.content.trim().length > 0)
      .slice(-6);

    void requestSuggestion(threadId, recent, modelName, controller.signal)
      .then((suggestion) => {
        if (
          !controller.signal.aborted &&
          suggestion &&
          !suggestion.startsWith("/") &&
          !inlineReferences(suggestion).length
        ) {
          setCandidate(suggestion);
        }
      })
      .catch(() => {
        // Suggestions are optional. Keep the ordinary placeholder on failure.
      });
  }, [
    canSuggest,
    context.model_name,
    dismissInlineSuggestion,
    draftReady,
    status,
    suggestionsEnabled,
    thread.messages,
    threadId,
    user?.id,
  ]);
  const handleSuggestionEdit = (event: FormEvent<HTMLDivElement>) => {
    const textarea = textareaRef.current;
    const inlineEditor = inlineSkillTextRef.current;
    const editor = event.target;
    if (
      !(editor instanceof HTMLElement) ||
      (editor !== textarea && editor !== inlineEditor)
    )
      return;

    dismissInlineSuggestion();
    const tracked = suggestionPlaceholderRef.current;
    let entry = suggestionEditHistoryRef.current;
    const selectionBefore = beforeSuggestionEditRef.current;
    beforeSuggestionEditRef.current = undefined;
    if (!tracked && !entry) return;

    const text =
      editor === textarea ? textarea.value : readReferenceEditor(editor);
    if (entry?.editor !== editor) {
      if (!tracked) {
        suggestionEditHistoryRef.current = null;
        return;
      }
      entry = {
        editor,
        history: new SuggestionTemplateEditHistory(tracked.draft),
      };
      suggestionEditHistoryRef.current = entry;
    }

    const inputType =
      event.nativeEvent instanceof InputEvent
        ? event.nativeEvent.inputType
        : undefined;
    const undo = inputType === "historyUndo";
    const before = entry.history.draft;
    const selectionAfter = composerSelection(editor);
    let placeholder = tracked?.placeholder;
    if (undo || inputType === "historyRedo") {
      const restored = entry.history.restore(text, undo, selectionAfter);
      if (restored) {
        placeholder = restored.placeholder;
      } else {
        // After a programmatic change the browser may still restore an older
        // edit. Move any current field through the observed text change.
        suggestionEditHistoryRef.current = null;
        if (placeholder) {
          const delta = text.length - before.length;
          const start =
            selectionAfter &&
            (delta > 0 ? selectionAfter.end - delta : selectionAfter.start);
          const selection =
            start !== undefined && start >= 0 && delta !== 0
              ? { start, end: start + Math.max(0, -delta) }
              : undefined;
          placeholder = moveSuggestionTemplatePlaceholder(
            placeholder,
            before,
            text,
            selection,
          );
        }
      }
    } else {
      placeholder = entry.history.record(text, placeholder, {
        inputType,
        selectionBefore,
        selectionAfter,
      });
    }

    suggestionPlaceholderRef.current = placeholder
      ? { draft: text, placeholder }
      : null;
    if (undo && placeholder) {
      // A restored template is a new draft even when an earlier send used
      // the same text.
      acceptedDraftRef.current = null;
      pendingDraftSubmissionRef.current = null;
    }
    if (
      (undo && placeholder) ||
      (text === before && placeholder !== tracked?.placeholder)
    ) {
      // A same-text edit can skip the normal draft save in onChange.
      scheduleDraftSave({ text, skillName: null });
    }
  };

  const modeMenu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <PromptInputButton
          aria-label="选择任务模式"
          title={homeLayout ? selectedModeOption?.label : undefined}
          className={cn(
            "h-7 gap-1 rounded-lg border border-[#e7ebf3] bg-[#fafbfe] px-2.5! text-xs text-[#5a6478] shadow-none hover:border-[#4f8bff] hover:bg-[#f2f6ff] hover:text-[#2563eb]",
            homeLayout &&
              "cecemate-mode-trigger border-0 bg-transparent text-sm text-[#282b2e]",
            resolvedMode === "pro" &&
              !homeLayout &&
              "border-[#c9dcfb] bg-[#edf3ff] text-[#2563eb]",
          )}
          disabled={composerLocked}
        >
          {!homeLayout && <GaugeIcon className="size-3.5" />}
          {selectedModeOption?.label ?? "思考模式"}
          {homeLayout && (
            <ComposerAssetIcon
              className="cecemate-mode-chevron"
              name="chevron-down.svg"
              size={12}
            />
          )}
        </PromptInputButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align={homeLayout ? "end" : "start"}
        className={cn(
          "w-60 rounded-xl border-[#dde6fa] bg-white p-1.5 shadow-[0_8px_24px_rgb(20_32_64_/_0.12)]",
          homeLayout && "cecemate-mode-menu w-[292px]",
        )}
        side={homeLayout ? (isWelcomeMode ? "bottom" : "top") : undefined}
        sideOffset={6}
      >
        {CECE_MATE_MODE_OPTIONS.map((option) => (
          <DropdownMenuItem
            key={option.value}
            className={cn(
              "flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-[#3f4a5e] focus:bg-[#f2f6ff] focus:text-[#2563eb]",
              homeLayout && "cecemate-mode-option",
            )}
            data-current-mode={
              option.value === resolvedMode ? "true" : undefined
            }
            onSelect={() => handleModeSelect(option.value)}
          >
            {homeLayout ? (
              <span
                aria-hidden="true"
                className="cecemate-mode-option-icon"
                style={{
                  WebkitMaskImage: `url(${CECE_COMPOSER_ASSET_ROOT}/${option.icon})`,
                  maskImage: `url(${CECE_COMPOSER_ASSET_ROOT}/${option.icon})`,
                }}
              />
            ) : (
              <GaugeIcon className="size-4 shrink-0" />
            )}
            <span className="cecemate-mode-option-copy min-w-0 flex-1">
              <span className="cecemate-mode-option-label block">
                {option.label}
              </span>
              <span className="cecemate-mode-option-description block">
                {option.description}
              </span>
            </span>
            {option.value === resolvedMode ? (
              homeLayout ? (
                <ComposerAssetIcon name="composer-check.svg" size={14} />
              ) : (
                <CheckIcon className="size-4 shrink-0 text-[#2563eb]" />
              )
            ) : null}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
  const placeholder = homeLayout
    ? "请描述你的需求，@调用技能，支持shift+回车换行"
    : t.inputBox.placeholder;
  const ComposerHeader = homeLayout ? "div" : PromptInputHeader;
  const ComposerFooter = homeLayout ? "div" : PromptInputFooter;
  const mentionPicker = (
    <MentionPicker
      ceceMate={homeLayout}
      selectedExtensions={inlineReferences(textInput.value)
        .filter((ref) => ref.kind === "extension")
        .map((ref) => ref.id)}
      ref={mentionPickerRef}
      listId={mentionListId}
      query={mentionQuery?.query ?? ""}
      searchInput={mentionButtonOpen}
      skillsOnly={homeLayout || (mentionButtonOpen && !workers?.length)}
      skills={mentionSkills}
      workers={workers}
      selectedWorkers={allowWorkerReferences ? selectedWorkers : undefined}
      selectedSkills={inlineRefs
        .filter((ref) => ref.kind === "skill")
        .map((ref) => ref.id)}
      references={reconciledConversations.references}
      capability={conversationCapability}
      skillsLoading={skillsLoading || skillsFetching}
      skillsError={skillsError}
      onRetrySkills={refetchSkills}
      onActiveOptionChange={setActiveMentionOption}
      threadId={threadId}
      projectId={projectId}
      busy={mentionBusy}
      error={mentionError}
      onSelect={(selection) => void selectMention(selection)}
      onClose={() => {
        closeMentions();
        focusComposerAt(mentionQuery?.end ?? textInput.value.length);
      }}
    />
  );
  return (
    <div
      ref={promptRootRef}
      onDragEndCapture={() =>
        suggestionEditHistoryRef.current?.history.endDrag()
      }
      onInputCapture={handleSuggestionEdit}
      onSubmitCapture={(event) => {
        // PromptInput captures the text before resolving attachments. Capture
        // its validation state in the same event so later edits stay separate.
        if (suggestionPlaceholderFor(textInput.value)) {
          unfinishedSuggestionSubmissions.current.add(event.nativeEvent);
        }
      }}
      {...(managedWorkerMode ? textOnlyPromptEvents : undefined)}
      className={cn(
        "relative flex min-w-0 flex-col",
        isWelcomeMode ? "gap-4" : "gap-2",
      )}
    >
      {showMentions &&
        !showIntegratedSkillPicker &&
        !(homeLayout && isWelcomeMode) && (
          <div
            className={cn(
              "absolute right-0 left-0 z-50 overflow-y-auto px-1",
              mentionPlacement.above ? "bottom-full mb-2" : "top-full mt-2",
            )}
            style={{ maxHeight: mentionPlacement.maxHeight }}
          >
            {mentionPicker}
          </div>
        )}
      {showCommandSuggestions && !showMentions && (
        <div className="absolute right-0 bottom-full left-0 z-40 mb-2 px-1">
          <div
            aria-label="Command suggestions"
            className="bg-popover/95 text-popover-foreground border-border max-h-72 overflow-y-auto rounded-xl border p-1 shadow-lg backdrop-blur-sm"
            role="listbox"
          >
            {commandSuggestions.map((suggestion, index) => {
              const selected = index === commandSuggestionIndex;
              return (
                <button
                  aria-selected={selected}
                  className={cn(
                    "flex min-h-12 w-full min-w-0 cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-left transition-colors",
                    selected
                      ? "bg-accent text-accent-foreground"
                      : "text-popover-foreground hover:bg-accent/70 hover:text-accent-foreground",
                  )}
                  key={suggestion.name}
                  onClick={() => applyCommandSuggestion(suggestion)}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => setCommandSuggestionIndex(index)}
                  role="option"
                  type="button"
                >
                  <TargetIcon className="text-muted-foreground size-4 shrink-0" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">
                      /{suggestion.name}
                    </span>
                    {suggestion.description && (
                      <span className="text-muted-foreground block truncate text-xs">
                        {suggestion.description}
                      </span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
      <PromptInput
        className={cn(
          "cecemate-composer relative z-10 rounded-[14px] border-[1.5px] border-[#dde6fa] bg-white p-[8px_12px_6px] shadow-[0_4px_18px_rgb(20_32_64_/_0.07)] transition-colors duration-200 focus-within:border-[#4f8bff] *:data-[slot='input-group']:rounded-xl",
          className,
        )}
        disabled={composerLocked}
        data-skill-picker-placement={
          homeLayout && isWelcomeMode && showMentions
            ? "bottom"
            : showIntegratedSkillPicker
              ? isWelcomeMode
                ? "bottom"
                : "top"
              : undefined
        }
        globalDrop={!managedWorkerMode}
        multiple
        onMouseDown={handleComposerMouseDown}
        onSubmit={handleSubmit}
        {...props}
        maxFiles={managedWorkerMode ? 0 : props.maxFiles}
      >
        {showIntegratedSkillPicker && !isWelcomeMode && mentionPicker}
        {extraHeader && (
          <div className="absolute top-0 right-0 left-0 z-10">
            <div className="absolute right-0 bottom-0 left-0 flex items-center justify-center">
              {extraHeader}
            </div>
          </div>
        )}
        <ComposerHeader className="cecemate-composer-header block px-0 py-0 empty:hidden">
          {!!conversationCapability.error &&
            inlineRefs.some((ref) => ref.kind === "conversation") && (
              <div role="alert" className="mb-2 w-full text-xs">
                {t.inputBox.mentionFailed}{" "}
                <button
                  type="button"
                  className="underline"
                  data-testid="retry-conversation-capability"
                  onClick={() => void conversationCapability.refetch()}
                >
                  {t.inputBox.mentionRetry}
                </button>
              </div>
            )}
          <div
            className="flex max-h-24 flex-wrap items-center gap-1.5 overflow-y-auto rounded-[10px] border border-[#e7ebf3] bg-[#fafbfe] px-2 py-1.5 empty:hidden"
            data-testid="composer-attachment-tray"
          >
            {attachmentParts.length > 0 && (
              <PromptInputAttachments className="contents p-0">
                {(attachment) => (
                  <div className="max-w-60">
                    <InputAttachment
                      uploadSession={attachmentUploads}
                      data={attachment}
                      onClick={() =>
                        openComposerAttachmentPreview({
                          id: `local:${attachment.id}`,
                          filename: attachment.filename ?? "附件",
                          url: attachment.url,
                          mediaType: attachment.mediaType,
                          file: attachment.file,
                        })
                      }
                    />
                  </div>
                )}
              </PromptInputAttachments>
            )}
            {!homeLayout &&
              projectAttachments
                .filter((attachment) => !attachment.source_document_id)
                .map((attachment) => (
                  <div
                    key={attachment.virtual_path}
                    className="flex h-7 max-w-full items-center gap-1.5 rounded-md border border-[#dfe7f6] bg-white py-0 pr-1 pl-2 text-xs font-medium text-[#4d5a70] shadow-[0_1px_1px_rgb(20_32_64_/_0.03)]"
                    data-testid="project-attachment-chip"
                  >
                    <button
                      className="flex min-w-0 cursor-pointer items-center gap-1.5"
                      onClick={() =>
                        openComposerAttachmentPreview({
                          id: `project:${attachment.virtual_path}`,
                          filename: attachment.filename,
                          url: attachment.artifact_url,
                          filepath: attachment.virtual_path,
                        })
                      }
                      type="button"
                    >
                      <PaperclipIcon className="size-3 shrink-0 text-[#4f8bff]" />
                      <span className="max-w-40 truncate">
                        {attachment.filename}
                      </span>
                    </button>
                    <button
                      aria-label={t.inputBox.removeProjectAttachment}
                      className="focus-visible:ring-primary/40 -mr-0.5 ml-0.5 flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-sm transition-colors hover:bg-[#edf3ff] focus-visible:ring-2 focus-visible:outline-none"
                      type="button"
                      onClick={() =>
                        setProjectAttachments((previous) =>
                          previous.filter(
                            (candidate) =>
                              candidate.virtual_path !==
                              attachment.virtual_path,
                          ),
                        )
                      }
                    >
                      <XIcon className="size-3" />
                    </button>
                  </div>
                ))}
            {polishingInput && !homeLayout && (
              <div
                aria-live="polite"
                className="text-primary bg-primary/10 border-primary/20 relative z-30 flex h-7 items-center gap-1.5 rounded-md border py-0 pr-1 pl-2 text-xs font-medium"
                role="status"
              >
                <Loader2Icon className="size-3 animate-spin" />
                {t.inputBox.inputPolishing}
                <button
                  aria-label={t.inputBox.inputPolishCancel}
                  className="hover:bg-primary/20 focus-visible:ring-primary/40 -mr-0.5 ml-0.5 flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
                  data-testid="cancel-polish-input-button"
                  onClick={abortInputPolishRequest}
                  type="button"
                >
                  <XIcon className="size-3" />
                </button>
              </div>
            )}
            {sidecar && sidecar.conversationQuotes.length > 0 && (
              <ReferenceAttachmentSummary
                compact
                references={sidecar.conversationQuotes}
                testId="conversation-quote-attachment"
                onClear={() => sidecar.clearConversationQuotes()}
              />
            )}
          </div>
        </ComposerHeader>
        <div className="cecemate-composer-body flex max-h-[150px] min-h-6 w-full min-w-0 items-start gap-2 px-0 py-0">
          {homeLayout || hasInlineReferences || inlineEditorActive ? (
            <div
              className="cecemate-inline-editor max-h-[150px] min-h-6 w-full min-w-0 cursor-text overflow-y-auto text-[13.5px] leading-[1.85] break-words whitespace-pre-wrap"
              onClick={handleInlineEditorClick}
            >
              <span
                aria-label={placeholder}
                aria-multiline="true"
                autoFocus={autoFocus}
                contentEditable={!composerLocked}
                data-empty={textInput.value.length === 0}
                data-placeholder={inlineSuggestion ?? placeholder}
                data-slot="input-group-control"
                onBlur={() => setTextareaFocused(false)}
                onCompositionEnd={() => {
                  inlineSkillComposingRef.current = false;
                  inlineCompositionEndedAt.current = Date.now();
                }}
                onCompositionStart={() => {
                  inlineSkillComposingRef.current = true;
                }}
                onCopy={handleInlineSkillCopy}
                onCut={handleInlineSkillCut}
                onFocus={() => setTextareaFocused(true)}
                aria-controls={showMentions ? mentionListId : undefined}
                aria-activedescendant={
                  showMentions ? activeMentionOption : undefined
                }
                onClick={(event) =>
                  updateMentionQuery(
                    readReferenceEditor(event.currentTarget),
                    referenceCaret(event.currentTarget),
                  )
                }
                onKeyUp={(event) => {
                  if (
                    ["ArrowLeft", "ArrowRight", "Home", "End"].includes(
                      event.key,
                    )
                  )
                    updateMentionQuery(
                      readReferenceEditor(event.currentTarget),
                      referenceCaret(event.currentTarget),
                    );
                }}
                onInput={handleInlineSkillInput}
                onKeyDown={handleInlineSkillKeyDown}
                onPaste={handleInlineSkillPaste}
                aria-placeholder={inlineSuggestion ?? placeholder}
                ref={inlineSkillTextRef}
                role="textbox"
                suppressContentEditableWarning
                className={cn(
                  "inline min-h-6 outline-none",
                  "before:text-muted-foreground before:pointer-events-none",
                  "data-[empty=true]:before:content-[attr(data-placeholder)]",
                  textInput.value.length === 0 && "inline-block min-w-full",
                  composerLocked && "cursor-not-allowed opacity-50",
                )}
                tabIndex={composerLocked ? -1 : 0}
              />
              {homeLayout &&
                (polishingInput ||
                  canPolishInput(polishableInputText) ||
                  inputPolishUndoAvailable) &&
                (polishingInput ? (
                  <Loader2Icon
                    aria-label="正在润色"
                    className="cecemate-inline-polish-loading animate-spin"
                  />
                ) : (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button
                        aria-label={
                          inputPolishUndoAvailable ? "撤回润色" : "AI润色"
                        }
                        className="cecemate-inline-polish"
                        data-testid="polish-input-button"
                        disabled={inputPolishDisabled}
                        onClick={
                          inputPolishUndoAvailable
                            ? handleUndoInputPolish
                            : handlePolishInput
                        }
                        onMouseDown={(event) => event.preventDefault()}
                        type="button"
                      >
                        <ComposerAssetIcon
                          name={
                            inputPolishUndoAvailable
                              ? "composer-polish-undo.svg"
                              : "composer-polish.svg"
                          }
                          size={18}
                        />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent
                      className="home-nav-tooltip"
                      side="right"
                      sideOffset={8}
                    >
                      {inputPolishUndoAvailable ? "撤回润色" : "AI润色"}
                    </TooltipContent>
                  </Tooltip>
                ))}
            </div>
          ) : (
            <PromptInputTextarea
              className="max-h-[150px] min-h-6! w-full min-w-0 p-0! text-[13.5px]! leading-[1.85]!"
              disabled={composerLocked}
              maxLength={managedWorkerMode ? 16384 : undefined}
              onCompositionStartCapture={() => {
                textareaComposing.current = true;
              }}
              onCompositionEndCapture={() => {
                textareaComposing.current = false;
              }}
              placeholder={inlineSuggestion ?? placeholder}
              autoFocus={autoFocus}
              defaultValue={initialValue}
              onBlur={(event) => {
                composerCaretRef.current = event.currentTarget.selectionStart;
                setTextareaFocused(false);
              }}
              aria-controls={showMentions ? mentionListId : undefined}
              aria-activedescendant={
                showMentions ? activeMentionOption : undefined
              }
              onSelect={(event) => {
                const input = event.currentTarget;
                composerCaretRef.current = input.selectionStart;
                if (!mentionButtonOpen && !mentionInFlight.current)
                  updateMentionQuery(
                    input.value,
                    input.selectionStart === input.selectionEnd
                      ? input.selectionStart
                      : null,
                  );
              }}
              onChange={handlePromptTextareaChange}
              onFocus={() => setTextareaFocused(true)}
              onKeyDown={handlePromptTextareaKeyDown}
              ref={textareaRef}
            />
          )}
          {inlineSuggestion && (
            <button
              type="button"
              onMouseDown={(event) => event.preventDefault()}
              onClick={acceptInlineSuggestion}
              className="flex shrink-0 items-center gap-1 rounded-md px-1 py-0.5 text-xs text-blue-600 hover:bg-blue-50"
            >
              {t.inputBox.acceptSuggestion}
              <kbd
                aria-hidden="true"
                className="rounded border border-slate-200 px-1 text-[11px] text-slate-500"
              >
                Tab
              </kbd>
            </button>
          )}
        </div>
        {homeLayout && draftArtifactReferences.length > 0 && (
          <div className="cecemate-composer-starter-references">
            <span className="cecemate-composer-reference-label">参考</span>
            {draftArtifactReferences.map((reference) => (
              <span
                className="cecemate-reference-chip inline-flex items-center"
                data-removable="true"
                key={reference.id}
              >
                <ComposerAssetIcon
                  className="cecemate-reference-chip-icon"
                  name={composerFileIcon(reference.label)}
                  size={16}
                />
                <button
                  aria-label={`移除${reference.label}`}
                  className="cecemate-reference-chip-remove"
                  onClick={() =>
                    setDraftArtifactReferences((previous) =>
                      previous.filter((item) => item.id !== reference.id),
                    )
                  }
                  type="button"
                >
                  <ComposerAssetIcon name="chip-remove.svg" size={12} />
                </button>
                <span className="cecemate-reference-chip-label">
                  {reference.label}
                </span>
              </span>
            ))}
          </div>
        )}
        <ComposerFooter className="cecemate-composer-footer mt-1 flex flex-col gap-1 border-t border-[#f0f3fa] px-0! pt-1.5 pb-0! sm:flex-row sm:flex-nowrap">
          {!managedWorkerMode && (
            <PromptInputTools className="w-full min-w-0 flex-wrap gap-1.5 sm:w-auto sm:flex-1">
              {homeLayout ? (
                <>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <PromptInputButton
                        aria-label="添加"
                        className="cecemate-add-trigger"
                        disabled={composerLocked}
                      >
                        <ComposerAssetIcon name="composer-add.svg" size={20} />
                      </PromptInputButton>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                      align="start"
                      className="cecemate-add-menu w-[220px]"
                      side={isWelcomeMode ? "bottom" : "top"}
                      sideOffset={8}
                    >
                      <p className="cecemate-add-menu-title">添加</p>
                      <DropdownMenuItem
                        className="cecemate-add-menu-item"
                        onSelect={openAttachmentDialog}
                      >
                        <ComposerAssetIcon
                          name="composer-upload.svg"
                          size={16}
                        />
                        上传文件或图片
                      </DropdownMenuItem>
                      <DropdownMenuSub>
                        <DropdownMenuSubTrigger
                          className="cecemate-add-menu-item"
                          disabled={artifacts.length === 0}
                          title={
                            artifacts.length === 0
                              ? "没有产物可以引用"
                              : undefined
                          }
                        >
                          <span
                            aria-hidden="true"
                            className="cecemate-artifact-trigger-icon"
                            style={{
                              WebkitMaskImage: `url(${CECE_COMPOSER_ASSET_ROOT}/composer-artifact.svg)`,
                              maskImage: `url(${CECE_COMPOSER_ASSET_ROOT}/composer-artifact.svg)`,
                            }}
                          />
                          引用产物
                        </DropdownMenuSubTrigger>
                        <DropdownMenuSubContent className="cecemate-artifact-menu min-w-[292px]">
                          <p className="cecemate-artifact-menu-title">
                            当前任务的产物文件
                          </p>
                          {artifacts.map((artifact) => (
                            <DropdownMenuItem
                              className="cecemate-artifact-menu-item"
                              key={artifact.handle}
                              onSelect={() => insertArtifactReference(artifact)}
                            >
                              <ComposerAssetIcon
                                name={composerFileIcon(artifact.display_name)}
                                size={18}
                              />
                              <span className="min-w-0 flex-1 truncate">
                                {artifact.display_name}
                              </span>
                            </DropdownMenuItem>
                          ))}
                        </DropdownMenuSubContent>
                      </DropdownMenuSub>
                      <DropdownMenuItem
                        className="cecemate-add-menu-item"
                        onSelect={openMentions}
                      >
                        <ComposerAssetIcon
                          name="composer-skill.svg"
                          size={16}
                        />
                        技能
                      </DropdownMenuItem>
                      {WEB_SEARCH_AVAILABLE && (
                        <DropdownMenuItem
                          aria-checked={webSearchEnabled}
                          className="cecemate-add-menu-item"
                          data-testid="web-search-toggle"
                          onSelect={(event) => {
                            event.preventDefault();
                            setWebSearchEnabled((enabled) => !enabled);
                          }}
                          role="menuitemcheckbox"
                        >
                          <ComposerAssetIcon
                            name="composer-search.svg"
                            size={16}
                          />
                          <span className="min-w-0 flex-1">
                            {t.inputBox.webSearch}
                          </span>
                          <span
                            aria-hidden="true"
                            className="cecemate-web-search-switch"
                            data-state={
                              webSearchEnabled ? "checked" : "unchecked"
                            }
                          >
                            <span className="cecemate-web-search-switch-thumb" />
                          </span>
                        </DropdownMenuItem>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </>
              ) : (
                <>
                  <AddAttachmentsButton
                    className="h-7 rounded-lg border border-[#e7ebf3] bg-[#fafbfe] px-2.5! text-xs text-[#5a6478] shadow-none hover:border-[#4f8bff] hover:bg-[#f2f6ff] hover:text-[#2563eb]"
                    disabled={composerLocked}
                    uploadLimits={uploadLimits}
                  />
                  <PromptInputButton
                    aria-label="技能"
                    className="h-7 gap-1 rounded-lg border border-[#e7ebf3] bg-[#fafbfe] px-2.5 text-xs text-[#5a6478] shadow-none hover:border-[#4f8bff] hover:bg-[#f2f6ff] hover:text-[#2563eb]"
                    data-cecemate-skill-button="true"
                    data-testid="mention-button"
                    disabled={composerLocked}
                    onClick={openMentions}
                    title={t.inputBox.mentionPicker}
                  >
                    <SparklesIcon className="size-4" />
                    <span className="text-xs">技能</span>
                  </PromptInputButton>
                  <PromptInputButton
                    aria-label={
                      inputPolishUndoAvailable
                        ? t.inputBox.inputPolishUndo
                        : t.inputBox.inputPolish
                    }
                    className="size-6 rounded-full border border-[#e7ebf3] bg-white p-0! text-[#5a6478] shadow-none hover:border-[#4f8bff] hover:bg-[#f2f6ff] hover:text-[#2563eb]"
                    data-testid="polish-input-button"
                    disabled={inputPolishDisabled}
                    onClick={
                      inputPolishUndoAvailable
                        ? handleUndoInputPolish
                        : handlePolishInput
                    }
                    title={
                      polishingInput
                        ? t.inputBox.inputPolishing
                        : inputPolishUndoAvailable
                          ? t.inputBox.inputPolishUndo
                          : t.inputBox.inputPolish
                    }
                  >
                    {polishingInput ? (
                      <Loader2Icon className="size-3 animate-spin" />
                    ) : inputPolishUndoAvailable ? (
                      <Undo2Icon className="size-3" />
                    ) : (
                      <SparklesIcon className="size-3" />
                    )}
                  </PromptInputButton>
                </>
              )}
              {!homeLayout && modeMenu}
              {knowledgeScopeControl}
            </PromptInputTools>
          )}
          <PromptInputTools className="ml-auto max-w-full min-w-0 flex-wrap justify-end gap-1.5">
            {!managedWorkerMode && (
              <>
                {contextUsageEnabled && !isWelcomeMode && (
                  <ContextUsageRing
                    breakdown={contextUsageBreakdown}
                    contextWindow={selectedModel?.context_window}
                    modelName={selectedModel?.name}
                    onOpen={onContextUsageOpen}
                  />
                )}
                <ModelPicker
                  open={modelDialogOpen}
                  onOpenChange={setModelDialogOpen}
                >
                  <ModelPickerTrigger asChild>
                    <PromptInputButton
                      className={cn(
                        "h-7 max-w-40 min-w-0 rounded-lg border px-2.5 shadow-none sm:max-w-56",
                        homeLayout
                          ? "cecemate-model-trigger max-w-[220px] border-0 shadow-none"
                          : "border-[#e7ebf3] !bg-[#fafbfe] text-[#5a6478] hover:border-[#4f8bff] hover:!bg-[#f2f6ff] hover:text-[#2563eb] data-[state=open]:!bg-[#f2f6ff]",
                        status === "streaming" &&
                          canSendBusyInput &&
                          "max-sm:max-w-28",
                      )}
                      disabled={composerLocked}
                    >
                      <div className="flex min-w-0 items-center gap-1 text-left">
                        {homeLayout ? (
                          <ComposerAssetIcon
                            name={composerModelIcon(selectedModel)}
                            size={16}
                          />
                        ) : (
                          <CpuIcon className="size-3.5 shrink-0" />
                        )}
                        <span className="cecemate-model-trigger-label flex-1 truncate text-left font-normal">
                          {selectedModel?.display_name ?? "模型"}
                        </span>
                        {homeLayout && (
                          <ComposerAssetIcon
                            className="cecemate-model-chevron"
                            name="chevron-down.svg"
                            size={12}
                          />
                        )}
                      </div>
                    </PromptInputButton>
                  </ModelPickerTrigger>
                  <ModelPickerContent
                    open={modelDialogOpen}
                    models={models}
                    selectedModelName={selectedModel?.name}
                    onModelSelect={handleModelSelect}
                    side={isWelcomeMode ? "bottom" : "top"}
                    variant={homeLayout ? "cecemate" : "default"}
                  />
                </ModelPicker>
                {homeLayout && modeMenu}
              </>
            )}

            {status === "streaming" &&
              canSendBusyInput &&
              (managedWorkerMode ||
                textInput.value.trim() ||
                attachmentParts.length > 0) && (
                <>
                  {!managedWorkerMode && (
                    <PromptInputActionMenu>
                      <PromptInputActionMenuTrigger
                        className="cecemate-run-mode rounded-lg text-xs"
                        aria-label={t.inputBox.runInputMode}
                        disabled={composerLocked}
                      >
                        {runInputMode === "queue"
                          ? t.inputBox.queueMode
                          : t.inputBox.steerMode}
                        <ChevronDownIcon className="ml-1 size-3" aria-hidden />
                      </PromptInputActionMenuTrigger>
                      <PromptInputActionMenuContent className="cecemate-workspace-popup border-slate-200 bg-white text-slate-800">
                        <PromptInputActionMenuItem
                          onSelect={() => setRunInputMode("queue")}
                        >
                          <div>
                            <div>{t.inputBox.queueMode}</div>
                            <div className="text-muted-foreground text-xs">
                              {t.inputBox.queueModeHelp}
                            </div>
                          </div>
                          {runInputMode === "queue" && (
                            <CheckIcon className="ml-auto size-4" />
                          )}
                        </PromptInputActionMenuItem>
                        <PromptInputActionMenuItem
                          onSelect={() => setRunInputMode("steer")}
                        >
                          <div>
                            <div>{t.inputBox.steerMode}</div>
                            <div className="text-muted-foreground text-xs">
                              {t.inputBox.steerModeHelp}
                            </div>
                          </div>
                          {runInputMode === "steer" && (
                            <CheckIcon className="ml-auto size-4" />
                          )}
                        </PromptInputActionMenuItem>
                      </PromptInputActionMenuContent>
                    </PromptInputActionMenu>
                  )}
                  <PromptInputSubmit
                    aria-label={
                      managedWorkerMode
                        ? t.inputBox.queueMode
                        : t.inputBox.runInputSend
                    }
                    title={
                      runInputMode === "queue"
                        ? t.inputBox.queueModeHelp
                        : t.inputBox.steerModeHelp
                    }
                    className="cecemate-submit size-8 shrink-0 rounded-full"
                    size={managedWorkerMode ? "sm" : "icon-sm"}
                    variant="outline"
                    status={runInputSending ? "submitted" : "ready"}
                    disabled={
                      composerLocked ||
                      voiceListening ||
                      (!textInput.value.trim() &&
                        (managedWorkerMode ||
                          runInputMode !== "queue" ||
                          !attachmentParts.length))
                    }
                  >
                    {managedWorkerMode && !runInputSending
                      ? t.inputBox.queueMode
                      : undefined}
                  </PromptInputSubmit>
                </>
              )}
            <PromptInputSubmit
              className={cn(
                "size-8 rounded-full border-0 bg-linear-to-br from-[#2563eb] to-[#7b5cff] text-white shadow-[0_3px_10px_rgb(57_110_255_/_0.38)] hover:from-[#1d4ed8] hover:to-[#6844ed]",
                homeLayout &&
                  "cecemate-submit bg-transparent p-0 shadow-none hover:bg-transparent",
              )}
              disabled={
                (status !== "streaming" && composerLocked) ||
                stopDenied ||
                sendDenied ||
                modelBlocksSubmit ||
                (status !== "streaming" &&
                  !(textInput.value ?? "").trim() &&
                  attachmentParts.length === 0 &&
                  projectAttachments.length === 0 &&
                  inlineRefs.length === 0) ||
                (status !== "streaming" && conversationReferencesUnavailable)
              }
              variant="outline"
              status={status}
              aria-label={submitTitle ?? t.inputBox.send}
              title={submitTitle}
              onClick={(e) => {
                if (status === "streaming") {
                  e.preventDefault();
                  handleStopStreaming();
                }
              }}
            />
          </PromptInputTools>
        </ComposerFooter>
      </PromptInput>
      {homeLayout && !isWelcomeMode && (
        <p className="cecemate-chat-disclaimer">
          内容由 AI 生成，请核实重要信息
        </p>
      )}
      {homeLayout && isWelcomeMode && showMentions && (
        <div className="cecemate-skill-picker-overlay">{mentionPicker}</div>
      )}
      {!isWelcomeMode && (
        <div className="absolute right-0 -bottom-[17px] left-0 z-0 h-4 bg-white"></div>
      )}

      {!homeLayout && (
        <p
          className={cn(
            "text-muted-foreground/67 z-10 px-4 text-center text-[11px] leading-4",
            !isWelcomeMode && "absolute top-full right-0 left-0",
          )}
        >
          {t.inputBox.disclaimer}
        </p>
      )}
    </div>
  );
}

function AddAttachmentsButton({
  className,
  disabled,
  uploadLimits,
}: {
  className?: string;
  disabled?: boolean;
  uploadLimits?: UploadLimits;
}) {
  const { t } = useI18n();
  const attachments = usePromptInputAttachments();
  const tooltipContent = uploadLimits
    ? t.uploads.limitsHint(
        uploadLimits.max_files,
        formatUploadSize(uploadLimits.max_file_size),
        formatUploadSize(uploadLimits.max_total_size),
      )
    : t.inputBox.addAttachments;
  return (
    <PromptInputButton
      aria-label={t.inputBox.addAttachments}
      className={cn("px-2!", className)}
      data-testid="add-attachments-button"
      disabled={disabled}
      onClick={() => attachments.openFileDialog()}
      title={tooltipContent}
    >
      <PaperclipIcon className="size-3" />
      <span className="text-xs">附件</span>
    </PromptInputButton>
  );
}
