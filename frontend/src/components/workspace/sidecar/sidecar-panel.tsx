"use client";

import type { Message } from "@langchain/langgraph-sdk";
import {
  MessageSquareTextIcon,
  PaperclipIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ConversationEmptyState } from "@/components/ai-elements/conversation";
import {
  PromptInput,
  PromptInputAttachment,
  PromptInputAttachments,
  PromptInputBody,
  PromptInputButton,
  PromptInputFooter,
  PromptInputHeader,
  PromptInputProvider,
  PromptInputSubmit,
  PromptInputTextarea,
  PromptInputTools,
  usePromptInputAttachments,
  type PromptInputMessage,
} from "@/components/ai-elements/prompt-input";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  isArtifactRewriteClarification,
  type ArtifactSelectionEdit,
} from "@/core/artifacts/selection";
import { useAuth } from "@/core/auth/AuthProvider";
import { hasPermission, PERMISSIONS } from "@/core/auth/permissions";
import { useI18n } from "@/core/i18n/hooks";
import {
  hasOpenHumanInputRequest,
  buildHumanInputResponseText,
  type HumanInputRequest,
  type HumanInputResponse,
} from "@/core/messages/human-input";
import { isHiddenFromUIMessage } from "@/core/messages/utils";
import { useModels } from "@/core/models/hooks";
import {
  getResolvedMode,
  reasoningEffortForMode,
} from "@/core/models/reasoning";
import type { Model } from "@/core/models/types";
import { useLocalSettings } from "@/core/settings";
import {
  buildParentConversationContext,
  buildReferenceMessageMetadata,
  buildSidecarContextPrompt,
} from "@/core/sidecar";
import { createSidecarThread } from "@/core/sidecar/api";
import {
  useDeleteThread,
  useThreadMetadata,
  useThreadStream,
} from "@/core/threads/hooks";
import {
  formatUploadSize,
  useUploadLimits,
  validateUploadLimits,
  type UploadLimits,
  type UploadLimitViolation,
} from "@/core/uploads";
import { env } from "@/env";
import { cn } from "@/lib/utils";

import { isAbortError } from "../input-box-helpers";
import { MessageList, MESSAGE_LIST_DEFAULT_PADDING_BOTTOM } from "../messages";
import { useThread as useParentThread } from "../messages/context";
import {
  ModelPicker,
  ModelPickerContent,
  ModelPickerTrigger,
} from "../model-picker-content";
import { Tooltip } from "../tooltip";

import { ArtifactRewriteReview } from "./artifact-rewrite-review";
import { type SidecarReference, useSidecar } from "./context";
import { ReferenceAttachmentSummary } from "./reference-attachments";

function buildHiddenSidecarContextMessage({
  prompt,
  parentThreadId,
}: {
  prompt: string;
  parentThreadId: string;
}): Message {
  return {
    type: "human",
    content: [{ type: "text", text: prompt }],
    additional_kwargs: {
      hide_from_ui: true,
      sidecar_context: true,
      parent_thread_id: parentThreadId,
    },
  } as Message;
}

function promptMessageFiles(message: PromptInputMessage) {
  return message.files.flatMap((file) =>
    file.file instanceof File ? [file.file] : [],
  );
}

export function SidecarPanel({
  className,
  edit,
}: {
  className?: string;
  edit?: ArtifactSelectionEdit;
}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const canDeleteThreads = hasPermission(user, PERMISSIONS.THREADS_DELETE);
  const sidecar = useSidecar();
  const { thread: parentThread } = useParentThread();
  const [localSettings] = useLocalSettings();
  const { models, tokenUsageEnabled } = useModels();
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [creatingThread, setCreatingThread] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const { mutateAsync: deleteThread, isPending: isDeleting } =
    useDeleteThread();
  const [queuedSubmit, setQueuedSubmit] = useState<{
    message: PromptInputMessage;
    references: SidecarReference[];
    // Settles the composer's submit with the queued send's outcome.
    resolve: () => void;
    reject: (error: unknown) => void;
  } | null>(null);
  const { data: uploadLimits } = useUploadLimits(
    sidecar.sidecarThreadId ?? sidecar.parentThreadId,
  );

  const selectedModel = useMemo(() => {
    if (models.length === 0) {
      return undefined;
    }
    return (
      models.find((model) => model.name === sidecar.context.model_name) ??
      models[0]
    );
  }, [models, sidecar.context.model_name]);

  const threadMetadata = useThreadMetadata(sidecar.sidecarThreadId, {
    enabled: !sidecar.isMock,
    isMock: sidecar.isMock,
  });

  const {
    thread,
    sendMessage,
    isUploading,
    isHistoryLoading,
    hasMoreHistory,
    loadMoreHistory,
    approvalRequests,
    hasPendingApproval,
    submitHitlApproval,
    waitingForInputRunIds,
  } = useThreadStream({
    threadId: sidecar.sidecarThreadId ?? undefined,
    displayThreadId: sidecar.sidecarThreadId ?? undefined,
    context: sidecar.context,
    isMock: sidecar.isMock,
    hiddenFromThreadLists: true,
    onStart: (createdThreadId) => {
      sidecar.setSidecarThreadId(createdThreadId);
    },
    restInterrupts: threadMetadata.data?.interrupts,
    restInterruptsLoading: threadMetadata.isLoading,
    restInterruptsError: threadMetadata.isError,
    restInterruptsUpdatedAt: threadMetadata.dataUpdatedAt,
  });

  const referenceCountLabel = useMemo(() => {
    const count = sidecar.activeReferences.length;
    const template =
      count === 1
        ? t.sidecar.selectedTextFragment
        : t.sidecar.selectedTextFragments;
    return template.replace("{count}", String(count));
  }, [
    sidecar.activeReferences.length,
    t.sidecar.selectedTextFragment,
    t.sidecar.selectedTextFragments,
  ]);

  const hasPendingReferences =
    Boolean(edit) || sidecar.activeReferences.length > 0;
  const hasSidecarThread = Boolean(sidecar.sidecarThreadId);
  const tokenUsageInlineMode = tokenUsageEnabled
    ? localSettings.tokenUsage.inlineMode
    : "off";
  const disabled =
    (!hasSidecarThread && !hasPendingReferences) ||
    thread.isLoading ||
    creatingThread ||
    Boolean(queuedSubmit) ||
    isUploading ||
    (hasSidecarThread && isHistoryLoading) ||
    (sidecar.isMock ?? false) ||
    hasPendingApproval ||
    env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true";

  useEffect(() => {
    const currentModel = models.find(
      (model) => model.name === sidecar.context.model_name,
    );
    const fallbackModel = currentModel ?? models[0];
    const nextModelName = fallbackModel?.name ?? sidecar.context.model_name;
    // Side conversations are intentionally quick follow-ups. Never inherit a
    // heavier parent-chat mode; a model that mandates thinking is normalized
    // by getResolvedMode instead.
    const nextMode = getResolvedMode("flash", fallbackModel);
    const nextEffort = reasoningEffortForMode(nextMode, fallbackModel);

    if (
      sidecar.context.model_name === nextModelName &&
      sidecar.context.mode === nextMode &&
      nextEffort === sidecar.context.reasoning_effort
    ) {
      return;
    }

    sidecar.setContext({
      ...sidecar.context,
      model_name: nextModelName,
      mode: nextMode,
      reasoning_effort: nextEffort,
    });
  }, [models, sidecar]);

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

  const handleModelSelect = useCallback(
    (modelName: string) => {
      const model = models.find((candidate) => candidate.name === modelName);
      if (!model) {
        return;
      }
      const nextMode = getResolvedMode("flash", model);
      sidecar.setContext({
        ...sidecar.context,
        model_name: modelName,
        mode: nextMode,
        reasoning_effort: reasoningEffortForMode(nextMode, model),
      });
      setModelDialogOpen(false);
    },
    [models, sidecar],
  );

  const ensureSidecarThread = useCallback(
    async (references: SidecarReference[]) => {
      if (sidecar.sidecarThreadId) {
        return sidecar.sidecarThreadId;
      }
      const restoredThreadId = await sidecar.restoreSidecarThread();
      if (restoredThreadId === undefined) {
        throw new DOMException("The parent chat was left.", "AbortError");
      }
      if (restoredThreadId) {
        return restoredThreadId;
      }
      if (references.length === 0) {
        throw new Error(t.sidecar.noContext);
      }
      setCreatingThread(true);
      try {
        const created = await createSidecarThread({
          parentThreadId: sidecar.parentThreadId,
          context: references.map((reference) => reference.context),
        });
        sidecar.setSidecarThreadId(created.thread_id);
        return created.thread_id;
      } finally {
        setCreatingThread(false);
      }
    },
    [sidecar, t.sidecar.noContext],
  );

  const submitToSidecarThread = useCallback(
    async (
      threadId: string,
      message: PromptInputMessage,
      references: SidecarReference[],
      onSent?: () => void,
      additionalKwargs?: Record<string, unknown>,
    ) => {
      const contexts = references.map((reference) => reference.context);
      const parentConversation = buildParentConversationContext(
        parentThread.messages,
      );
      let hiddenContextPrompt =
        contexts.length > 0 || parentConversation.length > 0
          ? buildSidecarContextPrompt(contexts, { parentConversation })
          : null;
      const response = additionalKwargs?.human_input_response as
        | HumanInputResponse
        | undefined;
      const artifactEdit =
        !response ||
        (edit &&
          isArtifactRewriteClarification(
            thread.messages,
            edit.id,
            response.request_id,
          ))
          ? edit
          : undefined;
      if (artifactEdit) {
        hiddenContextPrompt = `${hiddenContextPrompt ?? ""}\n\nRewrite only the first referenced passage (the artifact selection) according to the user's request. Other references provide context. Return the replacement text itself, without explanations or an enclosing code fence. Preserve surrounding Markdown structure when relevant. The user will review the replacement and apply it to the original file's draft; do not write or recreate that file in this side chat.`;
      }
      await sendMessage(threadId, message, undefined, {
        additionalInputMessages: hiddenContextPrompt
          ? [
              buildHiddenSidecarContextMessage({
                prompt: hiddenContextPrompt,
                parentThreadId: sidecar.parentThreadId,
              }),
            ]
          : [],
        additionalKwargs: {
          sidecar_visible_message: true,
          ...(artifactEdit ? { artifact_selection_edit: artifactEdit.id } : {}),
          ...(contexts.length > 0
            ? buildReferenceMessageMetadata(contexts)
            : {}),
          ...additionalKwargs,
        },
        onSent,
      });
    },
    [
      edit,
      thread.messages,
      parentThread.messages,
      sendMessage,
      sidecar.parentThreadId,
    ],
  );

  const handleSubmitHumanInput = useCallback(
    async (request: HumanInputRequest, response: HumanInputResponse) => {
      if (!sidecar.sidecarThreadId) {
        return false;
      }

      let sent = false;
      const pendingReferences = edit
        ? [{ id: 0, context: edit.context }]
        : [...sidecar.activeReferences];
      await submitToSidecarThread(
        sidecar.sidecarThreadId,
        {
          text: buildHumanInputResponseText(request, response),
          files: [],
        },
        pendingReferences,
        () => {
          sent = true;
          if (!edit && pendingReferences.length > 0) {
            sidecar.clearActiveReferences();
          }
        },
        {
          hide_from_ui: true,
          human_input_response: response,
        },
      );
      return sent;
    },
    [edit, sidecar, submitToSidecarThread],
  );

  const handleSubmitApproval = useCallback(
    (
      request: (typeof approvalRequests)[number],
      responses: Parameters<typeof submitHitlApproval>[2],
    ) =>
      sidecar.sidecarThreadId
        ? submitHitlApproval(sidecar.sidecarThreadId, request, responses)
        : false,
    [sidecar.sidecarThreadId, submitHitlApproval],
  );

  useEffect(() => {
    if (!queuedSubmit || !sidecar.sidecarThreadId || thread.isLoading) {
      return;
    }

    const nextSubmit = queuedSubmit;
    setQueuedSubmit(null);
    void submitToSidecarThread(
      sidecar.sidecarThreadId,
      nextSubmit.message,
      nextSubmit.references,
      // Clear references only once the send genuinely proceeds; a send dropped
      // by the in-flight guard leaves them attached instead of losing them.
      () => {
        if (!edit && nextSubmit.references.length > 0) {
          sidecar.clearActiveReferences();
        }
      },
    ).then(nextSubmit.resolve, nextSubmit.reject);
  }, [
    edit,
    queuedSubmit,
    sidecar,
    sidecar.sidecarThreadId,
    submitToSidecarThread,
    thread.isLoading,
  ]);

  const handleSubmit = useCallback(
    async (message: PromptInputMessage) => {
      const text = message.text.trim();
      const files = promptMessageFiles(message);
      if ((!text && message.files.length === 0) || disabled) {
        return;
      }
      const uploadValidation = validateUploadLimits([], files, uploadLimits);
      if (uploadValidation.violations.length > 0) {
        reportUploadLimitViolations(uploadValidation.violations);
        return Promise.reject(new Error("Attachment limits exceeded."));
      }

      const pendingReferences = edit
        ? [{ id: 0, context: edit.context }]
        : [...sidecar.activeReferences];
      try {
        if (!sidecar.sidecarThreadId) {
          await ensureSidecarThread(pendingReferences);
          // The first send waits for the new thread to reach the stream hook.
          // Settle with that send so the composer clears only once it is sent.
          await new Promise<void>((resolve, reject) => {
            setQueuedSubmit({
              message,
              references: pendingReferences,
              resolve,
              reject,
            });
          });
          return;
        }

        await submitToSidecarThread(
          sidecar.sidecarThreadId,
          message,
          pendingReferences,
          () => {
            if (!edit && pendingReferences.length > 0) {
              sidecar.clearActiveReferences();
            }
          },
        );
      } catch (error) {
        if (!isAbortError(error)) {
          toast.error(
            error instanceof Error ? error.message : t.sidecar.sendFailed,
          );
        }
        // Reject so PromptInput keeps the draft and attachments for a retry.
        throw error;
      }
    },
    [
      edit,
      disabled,
      ensureSidecarThread,
      reportUploadLimitViolations,
      sidecar,
      submitToSidecarThread,
      t.sidecar.sendFailed,
      uploadLimits,
    ],
  );

  const discardDraftAndClose = useCallback(() => {
    sidecar.clearActiveReferences();
    sidecar.setSidecarThreadId(null);
    sidecar.close();
  }, [sidecar]);

  const handleDelete = useCallback(async () => {
    const threadId = sidecar.sidecarThreadId;
    // Guard: the trash button only opens this dialog once a thread exists, so a
    // missing id here means the draft was cleared underneath us — just close.
    if (!threadId) {
      discardDraftAndClose();
      setDeleteDialogOpen(false);
      return;
    }
    try {
      await deleteThread({ threadId });
      discardDraftAndClose();
      setDeleteDialogOpen(false);
      toast.success(t.sidecar.deleteSuccess);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : t.sidecar.deleteFailed,
      );
    }
  }, [
    deleteThread,
    discardDraftAndClose,
    sidecar.sidecarThreadId,
    t.sidecar.deleteFailed,
    t.sidecar.deleteSuccess,
  ]);

  const conversation = (
    <div className="min-h-0 flex-1">
      {sidecar.sidecarThreadId ? (
        <MessageList
          className="size-full"
          testId="sidecar-message-list"
          threadId={sidecar.sidecarThreadId}
          thread={thread}
          paddingBottom={MESSAGE_LIST_DEFAULT_PADDING_BOTTOM / 2}
          hasMoreHistory={hasMoreHistory}
          loadMoreHistory={loadMoreHistory}
          isHistoryLoading={isHistoryLoading}
          tokenUsageInlineMode={tokenUsageInlineMode}
          sidecarSurface
          initialScroll="instant"
          resizeScroll="instant"
          approvalRequests={approvalRequests}
          approvalMetadataLoading={
            hasPendingApproval && approvalRequests.length === 0
          }
          approvalMetadataError={
            hasPendingApproval &&
            approvalRequests.length === 0 &&
            threadMetadata.isError
          }
          onReloadApprovalMetadata={() => threadMetadata.refetch()}
          waitingForInputRunIds={waitingForInputRunIds}
          onSubmitApproval={handleSubmitApproval}
          onSubmitHumanInput={
            sidecar.isMock || env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
              ? undefined
              : handleSubmitHumanInput
          }
        />
      ) : (
        <ConversationEmptyState
          icon={<MessageSquareTextIcon className="size-5" />}
          title={t.sidecar.emptyTitle}
          description={t.sidecar.emptyDescription}
        />
      )}
    </div>
  );
  if (edit) {
    const interaction =
      hasPendingApproval ||
      hasOpenHumanInputRequest(
        thread.messages,
        (message) => !isHiddenFromUIMessage(message),
      );
    return (
      <ArtifactRewriteReview
        edit={edit}
        messages={thread.messages}
        disabled={
          disabled ||
          interaction ||
          !hasPermission(user, PERMISSIONS.RUNS_CREATE)
        }
        running={thread.isLoading}
        failed={Boolean(thread.error)}
        onCancel={() => sidecar.clearArtifactEdit(edit.id)}
        onSubmit={(text) => handleSubmit({ text, files: [] })}
        interaction={interaction ? conversation : null}
      />
    );
  }

  return (
    <div
      className={cn("flex size-full min-h-0 flex-col", className)}
      data-testid="sidecar-panel"
    >
      <header className="border-border/70 flex h-12 shrink-0 items-center gap-2 border-b px-3">
        <MessageSquareTextIcon className="text-muted-foreground size-4" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{t.sidecar.title}</div>
          <div className="text-muted-foreground truncate text-xs">
            {sidecar.activeReferences.length > 0
              ? referenceCountLabel
              : sidecar.sidecarThreadId
                ? t.sidecar.continuing
                : t.sidecar.noContext}
          </div>
        </div>
        {hasSidecarThread && canDeleteThreads && (
          <Tooltip content={t.sidecar.delete}>
            <Button
              aria-label={t.sidecar.delete}
              className="text-muted-foreground hover:text-destructive"
              data-testid="sidecar-delete-button"
              size="icon-sm"
              variant="ghost"
              onClick={() => setDeleteDialogOpen(true)}
            >
              <Trash2Icon />
            </Button>
          </Tooltip>
        )}
        <Tooltip content={t.common.close}>
          <Button
            aria-label={t.common.close}
            className="text-muted-foreground hover:text-foreground"
            data-testid="sidecar-close-button"
            size="icon-sm"
            variant="ghost"
            onClick={() =>
              hasSidecarThread ? sidecar.close() : discardDraftAndClose()
            }
          >
            <XIcon />
          </Button>
        </Tooltip>
      </header>

      {conversation}
      <div className="bg-background/95 shrink-0 px-3 pt-3 pb-4 sm:px-4">
        <PromptInputProvider key={sidecar.parentThreadId}>
          <PromptInput
            className="bg-background/85 rounded-2xl backdrop-blur-sm *:data-[slot='input-group']:rounded-2xl"
            disabled={disabled}
            multiple
            onSubmit={handleSubmit}
          >
            <PromptInputHeader className="flex-wrap px-3 pt-3 pb-0 empty:hidden">
              <PromptInputAttachments className="contents p-0">
                {(attachment) => (
                  <div className="max-w-48">
                    <PromptInputAttachment data={attachment} />
                  </div>
                )}
              </PromptInputAttachments>
              {sidecar.activeReferences.length > 0 && (
                <ReferenceAttachmentSummary
                  compact
                  references={sidecar.activeReferences}
                  testId="sidecar-reference-attachment"
                  onClear={() => sidecar.clearActiveReferences()}
                />
              )}
            </PromptInputHeader>
            <PromptInputBody>
              <PromptInputTextarea
                className="max-h-36 min-h-16 text-sm"
                disabled={disabled}
                placeholder={t.sidecar.placeholder}
              />
            </PromptInputBody>
            <PromptInputFooter className="@container flex flex-nowrap gap-2">
              <PromptInputTools className="min-w-0 flex-1 flex-nowrap overflow-hidden">
                <SidecarAddAttachmentsButton uploadLimits={uploadLimits} />
              </PromptInputTools>
              <PromptInputTools className="min-w-0 justify-end">
                <SidecarModelSelector
                  className="max-w-40 min-w-0 sm:max-w-56 @max-[240px]:hidden"
                  models={models}
                  open={modelDialogOpen}
                  selectedModel={selectedModel}
                  onModelSelect={handleModelSelect}
                  onOpenChange={setModelDialogOpen}
                />
                <Tooltip content={t.sidecar.send}>
                  <PromptInputSubmit
                    aria-label={t.sidecar.send}
                    className="rounded-full"
                    disabled={disabled}
                    status={
                      thread.isLoading || creatingThread || queuedSubmit
                        ? "submitted"
                        : "ready"
                    }
                    variant="outline"
                  />
                </Tooltip>
              </PromptInputTools>
            </PromptInputFooter>
          </PromptInput>
        </PromptInputProvider>
      </div>

      <Dialog
        open={deleteDialogOpen}
        onOpenChange={(open) => {
          // While the delete is in flight the only way out is the (disabled)
          // Cancel button, so ignore overlay/Esc/close-button dismissals that
          // would otherwise hide the dialog and imply the delete was cancelled.
          if (!open && isDeleting) {
            return;
          }
          setDeleteDialogOpen(open);
        }}
      >
        <DialogContent
          showCloseButton={!isDeleting}
          onEscapeKeyDown={(event) => {
            if (isDeleting) {
              event.preventDefault();
            }
          }}
          onInteractOutside={(event) => {
            if (isDeleting) {
              event.preventDefault();
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>{t.sidecar.delete}</DialogTitle>
            <DialogDescription>{t.sidecar.deleteConfirm}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDeleteDialogOpen(false)}
              disabled={isDeleting}
            >
              {t.common.cancel}
            </Button>
            <Button
              variant="destructive"
              data-testid="sidecar-delete-confirm-button"
              onClick={() => void handleDelete()}
              disabled={isDeleting}
            >
              {isDeleting ? t.common.loading : t.common.delete}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function SidecarAddAttachmentsButton({
  uploadLimits,
}: {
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
    <Tooltip content={<span className="block max-w-80">{tooltipContent}</span>}>
      <PromptInputButton
        aria-label={t.inputBox.addAttachments}
        className="px-2!"
        data-testid="sidecar-add-attachments-button"
        onClick={() => attachments.openFileDialog()}
      >
        <PaperclipIcon className="size-3" />
      </PromptInputButton>
    </Tooltip>
  );
}

function SidecarModelSelector({
  className,
  models,
  open,
  selectedModel,
  onModelSelect,
  onOpenChange,
}: {
  className?: string;
  models: Model[];
  open: boolean;
  selectedModel?: Model;
  onModelSelect: (modelName: string) => void;
  onOpenChange: (open: boolean) => void;
}) {
  if (!selectedModel) {
    return null;
  }

  return (
    <ModelPicker open={open} onOpenChange={onOpenChange}>
      <ModelPickerTrigger asChild>
        <PromptInputButton className={cn("min-w-0 px-2!", className)}>
          <div className="flex min-w-0 flex-col text-left">
            <span className="flex-1 truncate text-left text-xs font-normal">
              {selectedModel.display_name}
            </span>
          </div>
        </PromptInputButton>
      </ModelPickerTrigger>
      <ModelPickerContent
        open={open}
        models={models}
        selectedModelName={selectedModel.name}
        onModelSelect={onModelSelect}
      />
    </ModelPicker>
  );
}
