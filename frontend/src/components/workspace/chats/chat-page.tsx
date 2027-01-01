"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { type PromptInputMessage } from "@/components/ai-elements/prompt-input";
import { Button } from "@/components/ui/button";
import { ArtifactTrigger } from "@/components/workspace/artifacts";
import { BrowserTrigger } from "@/components/workspace/browser-view";
import { WorkerAuthorizationAlert } from "@/components/workspace/coordination/worker-authorization-alert";
import {
  useWorkerDrafts,
  WorkerComposer,
} from "@/components/workspace/coordination/worker-composer";
import { GoalStatus } from "@/components/workspace/goal-status";
import { HomeMatrixBackground } from "@/components/workspace/home-matrix-background";
import {
  InputBox,
  type InputBoxSubmitOptions,
} from "@/components/workspace/input-box";
import { KnowledgeScopeSelector } from "@/components/workspace/knowledge-scope-selector";
import {
  editedSkillMetadata,
  LEGACY_SKILL_TITLES,
  legacySkillTitle,
  type LegacySkillTitles,
} from "@/components/workspace/mentions/message-skills";
import { MESSAGE_LIST_DEFAULT_PADDING_BOTTOM } from "@/components/workspace/messages";
import { ThreadContext } from "@/components/workspace/messages/context";
import { HumanInputCard } from "@/components/workspace/messages/human-input-card";
import { RunTokenUsageIndicator } from "@/components/workspace/run-token-usage-indicator";
import {
  SearchableMessageList as MessageList,
  returnToLiveChat,
} from "@/components/workspace/search-message-window";
import {
  SidecarProvider,
  SidecarTrigger,
} from "@/components/workspace/sidecar";
import { ThreadBackgroundTasks } from "@/components/workspace/thread-background-tasks";
import { ThreadRunInputs } from "@/components/workspace/thread-run-inputs";
import { ThreadTitle } from "@/components/workspace/thread-title";
import { TodoList } from "@/components/workspace/todo-list";
import { useActiveGoal } from "@/components/workspace/use-active-goal";
import {
  CeceMateAvatar,
  Welcome,
  WelcomeExamples,
} from "@/components/workspace/welcome";
import { WorkspaceSidebarTrigger } from "@/components/workspace/workspace-sidebar-trigger";
import { GatewayApiError } from "@/core/api/errors";
import { useAuth } from "@/core/auth/AuthProvider";
import { hasPermission, PERMISSIONS } from "@/core/auth/permissions";
import {
  getCeceMateParentOrigin,
  notifyCeceMateParentReady,
  postCeceMateParentMessage,
} from "@/core/cecemate-parent";
import {
  authorizeCoordinationTask,
  cancelCoordinationTask,
  COORDINATION_TASKS_QUERY_KEY,
  getCoordinationTaskByThread,
  invalidateWorkerThreadQueries,
  resumeCoordinationTask,
  submitCoordinationInput,
  useCoordinationTaskByThread,
  useWorkerTaskInputs,
  workerApprovalState,
  workerPauseKey,
  workerReplyState,
} from "@/core/coordination";
import type { WorkerReferencePayload } from "@/core/coordination/references";
import {
  useBrowserControlEnabled,
  useKnowledgeBaseEnabled,
} from "@/core/features";
import { useI18n } from "@/core/i18n/hooks";
import {
  ALL_KNOWLEDGE_SCOPE,
  buildKnowledgeScopeSnapshot,
  KNOWLEDGE_SCOPE_KEY,
  type KnowledgeScopeSelection,
} from "@/core/knowledge";
import {
  buildHumanInputResponseText,
  hasOpenHumanInputRequest,
  type HumanInputRequest,
  type HumanInputResponse,
} from "@/core/messages/human-input";
import { isHiddenFromUIMessage } from "@/core/messages/utils";
import { modelTaskInput } from "@/core/models/control";
import { useModels } from "@/core/models/hooks";
import { useModelControl } from "@/core/models/use-model-control";
import { notificationBody } from "@/core/notification/body";
import { useNotification } from "@/core/notification/hooks";
import { useThreadScheduledTaskEvents } from "@/core/scheduled-tasks/events";
import { useScheduleToolResultRefresh } from "@/core/scheduled-tasks/hooks";
import { useThreadSettings } from "@/core/settings";
import { resolveThreadContext, selectThreadModel } from "@/core/settings/store";
import { useSkills } from "@/core/skills/hooks";
import { createThread } from "@/core/threads/api";
import {
  useThreadTokenUsage,
  useBranchThread,
  INFINITE_THREADS_QUERY_KEY_PREFIX,
  useThreadMetadata,
  useThreadStream,
} from "@/core/threads/hooks";
import {
  selectContextUsageBreakdown,
  threadTokenUsageToTokenUsage,
} from "@/core/threads/token-usage";
import {
  pathOfThread,
  projectIdOfThread,
  textOfMessage,
} from "@/core/threads/utils";
import { uuid } from "@/core/utils/uuid";
import { env } from "@/env";
import { cn } from "@/lib/utils";

import { ChatBox } from "./chat-box";
import { useSpecificChatMode } from "./use-chat-mode";
import { useMarkOpenThreadRead } from "./use-mark-open-thread-read";
import { useThreadChat } from "./use-thread-chat";

export default function ChatPage() {
  const { t, locale } = useI18n();
  const { user } = useAuth();
  const canStopStreaming = hasPermission(user, PERMISSIONS.RUNS_CANCEL);
  const router = useRouter();
  const searchParams = useSearchParams();
  const { threadId, setThreadId, isNewThread, setIsNewThread, isMock } =
    useThreadChat();
  const hasWorkerThreadId = threadId.startsWith("coord-worker-");
  const workerDataEnabled =
    !isNewThread && !isMock && hasPermission(user, PERMISSIONS.RUNS_READ);
  const {
    data: workerTask,
    error: workerTaskError,
    refetch: refreshSummary,
    expectInput,
  } = useCoordinationTaskByThread(
    workerDataEnabled && hasWorkerThreadId ? threadId : undefined,
  );
  const {
    data: taskInputs,
    error: taskInputsError,
    refetch: refreshInputs,
  } = useWorkerTaskInputs(workerTask);
  const workerNotFound =
    workerTaskError instanceof GatewayApiError &&
    workerTaskError.status === 404;
  const workerLookupUnresolved =
    hasWorkerThreadId &&
    (!workerDataEnabled ||
      (!workerNotFound && (workerTask === undefined || !!workerTaskError)));
  const isManagedWorkerThread =
    workerTask !== undefined || workerLookupUnresolved;
  const parentThreadId = workerTask?.task.parent_thread_id;
  const workerStatus = workerTask?.task.status;
  const workerSettled =
    workerStatus === "succeeded" || workerStatus === "failed";
  const workerAuthorizationRequired =
    workerTask?.authorization_required === true;
  const canRenewWorkerAuthorization = hasPermission(
    user,
    PERMISSIONS.RUNS_CREATE,
  );
  const canCreateRuns =
    canRenewWorkerAuthorization &&
    !workerLookupUnresolved &&
    !workerAuthorizationRequired &&
    workerStatus !== "cancelled" &&
    workerStatus !== "cancelling";
  const projectParam = isNewThread ? searchParams.get("project") : null;
  // `isNewThread` tracks whether the backend has the thread yet — gates the
  // SDK's history fetch (see issue #2746).  `isWelcomeMode` is the visual
  // welcome layout (centered input, hero, quick actions); we flip it to false
  // the moment the user submits so the UI animates immediately, even though
  // `isNewThread` stays true until the backend actually creates the thread.
  const [isWelcomeMode, setIsWelcomeMode] = useState(isNewThread);
  const queryClient = useQueryClient();
  const refreshWorkerTasks = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: COORDINATION_TASKS_QUERY_KEY,
    });
  }, [queryClient]);
  const renewWorkerAuthorization = useMutation({
    mutationFn: authorizeCoordinationTask,
    retry: false,
    onError: () => toast.error(t.coordinationTasks.actionFailed),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: COORDINATION_TASKS_QUERY_KEY }),
  });
  const [settings, setSettings] = useThreadSettings(threadId);
  const modelControl = useModelControl(
    `${user?.id ?? "anonymous"}:${threadId}`,
    locale,
  );
  const prepareModelControl = modelControl.prepare;
  const [modelChoiceSummary, setModelChoiceSummary] = useState("");
  useEffect(() => setModelChoiceSummary(""), [threadId, user?.id]);
  const { enabled: browserControlEnabled } = useBrowserControlEnabled();
  const { tokenUsageEnabled, runBudgetTokens } = useModels();
  const [submissionKey, setSubmissionKey] = useState(0);
  const threadUsage = useThreadTokenUsage(
    isNewThread || isMock ? undefined : threadId,
    { enabled: tokenUsageEnabled && !isManagedWorkerThread },
  );
  const threadMetadata = useThreadMetadata(threadId, {
    enabled: !isNewThread && !isMock,
    isMock,
  });
  // A saved thread that exists on the server is being read while open:
  // clears its unread dot (sidebar and chats list) on every device.
  const markThreadRead = useMarkOpenThreadRead(threadId, {
    enabled: !isNewThread && !isMock && threadMetadata.data != null,
  });
  // Lifecycle lines of schedules created in this chat ("Paused by agent",
  // "Finished"); they stay after the task is deleted.
  const scheduledTaskEvents = useThreadScheduledTaskEvents(threadId, {
    isNewThread,
    enabled: !isMock,
  });
  const branchThread = useBranchThread();
  const [mounted, setMounted] = useState(false);
  const parentReadyNotifiedRef = useRef(false);
  useSpecificChatMode();

  useEffect(() => {
    setMounted(true);
  }, []);

  // Keep welcome layout in sync when navigating between threads (sidebar
  // clicks, "new chat" button).  Submitting in /chats/new flips the layout
  // via onSend below — `isNewThread` stays true until onStart, so this effect
  // is harmless during the submit transition.
  useEffect(() => {
    setIsWelcomeMode(isNewThread);
  }, [isNewThread]);

  const { showNotification } = useNotification();
  const { scopeSelectionEnabled } = useKnowledgeBaseEnabled();
  const selectorVisible =
    scopeSelectionEnabled && env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true";
  const [knowledgeScope, setKnowledgeScope] =
    useState<KnowledgeScopeSelection | null>(null);
  const previousConversationRef = useRef({ threadId, isNewThread });

  useEffect(() => {
    setKnowledgeScope((current) => {
      if (!selectorVisible) return null;
      return current ?? ALL_KNOWLEDGE_SCOPE;
    });
  }, [selectorVisible]);

  useEffect(() => {
    const previous = previousConversationRef.current;
    if (
      previous.threadId !== threadId ||
      previous.isNewThread !== isNewThread
    ) {
      const isNewThreadRouteReplacement = previous.isNewThread && !isNewThread;
      if (!isNewThreadRouteReplacement) {
        setKnowledgeScope(selectorVisible ? ALL_KNOWLEDGE_SCOPE : null);
      }
    }
    previousConversationRef.current = { threadId, isNewThread };
  }, [isNewThread, selectorVisible, threadId]);

  const currentKnowledgeScopeSnapshot = useMemo(
    () =>
      selectorVisible && knowledgeScope
        ? buildKnowledgeScopeSnapshot(knowledgeScope)
        : null,
    [knowledgeScope, selectorVisible],
  );

  const {
    thread,
    isStreamActive,
    pendingUsageMessages,
    sendMessage,
    sendInput,
    runInputs,
    canSendInput,
    activeRunId,
    activeRunStartedAt,
    regenerateMessage,
    editAndRegenerateMessage,
    isUploading,
    isHistoryLoading,
    hasMoreHistory,
    loadMoreHistory,
    approvalRequests: streamApprovals,
    hasPendingApproval: streamHasPendingApproval,
    submitHitlApproval,
    waitingForInputRunIds,
  } = useThreadStream({
    threadId: isNewThread ? undefined : threadId,
    displayThreadId: threadId,
    hiddenFromThreadLists: workerTask !== undefined,
    ...(workerTask?.assignment?.assistant_id
      ? { assistantId: workerTask.assignment.assistant_id }
      : {}),
    context: settings.context,
    isMock,
    // onSend only animates the UI; do NOT flip `isNewThread` here — the
    // LangGraph SDK eagerly fetches /history the moment it receives a
    // thread id and assumes the thread exists on the backend (issue #2746).
    onSend: () => {
      setIsWelcomeMode(false);
    },
    onStart: (createdThreadId) => {
      // ! Important: Never use next.js router for navigation in this case, otherwise it will cause the thread to re-mount and lose all states. Use native history API instead.
      history.replaceState(null, "", `/workspace/chats/${createdThreadId}`);
      setThreadId(createdThreadId);
      setIsNewThread(false);
    },
    onFinish: (state) => {
      if (isManagedWorkerThread) refreshWorkerTasks();
      // A run in this thread ended (a send, or a joined scheduled run) while
      // it is open: it has been read.
      markThreadRead();
      if (document.hidden || !document.hasFocus()) {
        const lastMessage = state.messages.at(-1);
        showNotification(state.title, {
          body: notificationBody(
            lastMessage ? textOfMessage(lastMessage) : null,
          ),
        });
      }
    },
    restInterrupts: threadMetadata.data?.interrupts,
    restInterruptsLoading: threadMetadata.isLoading,
    restInterruptsError: threadMetadata.isError,
    restInterruptsUpdatedAt: threadMetadata.dataUpdatedAt,
  });

  const hasThreadMessages = thread.messages.length > 0;
  const workerExecution = workerTask?.execution;
  const workerRunId = workerExecution?.run_id;
  // The task can acknowledge an input before its next run is admitted.
  useEffect(() => {
    if (workerRunId) invalidateWorkerThreadQueries(queryClient, threadId);
  }, [queryClient, threadId, workerRunId, workerExecution?.status]);
  const pendingWorkerInput = workerExecution?.pending_input;
  const { approvalRequests, approvalExecutionId } = workerApprovalState(
    workerExecution,
    streamApprovals,
  );
  const hasPendingApproval =
    streamHasPendingApproval || approvalRequests.length > 0;
  const workerDrafts = useWorkerDrafts();
  const canReply = canCreateRuns && !hasPendingApproval;
  const viewingSearchResult = !!searchParams.get("message");
  const { activeRequestId, needsReply: workerNeedsReply } = useMemo(
    () =>
      workerReplyState(
        canReply ? workerTask : undefined,
        viewingSearchResult ? [] : thread.messages,
      ),
    [canReply, workerTask, thread.messages, viewingSearchResult],
  );
  const hasOpenHumanInputCard = useMemo(
    () =>
      isManagedWorkerThread
        ? !!activeRequestId
        : hasOpenHumanInputRequest(
            thread.messages,
            (message) => !isHiddenFromUIMessage(message),
          ),
    [activeRequestId, isManagedWorkerThread, thread.messages],
  );
  const workerExecutionError = workerTask?.waiting_for_input
    ? undefined
    : workerExecution?.error;
  const { skills } = useSkills();
  const rawTitle = threadMetadata.data?.values?.title ?? thread.values.title;
  const firstPrompt =
    rawTitle?.includes("@") && !hasMoreHistory
      ? thread.messages.find(
          (message) =>
            message.type === "human" && !isHiddenFromUIMessage(message),
        )
      : undefined;
  const displayTitle = useMemo(
    () =>
      firstPrompt && rawTitle
        ? legacySkillTitle(rawTitle, firstPrompt, skills)
        : rawTitle,
    [firstPrompt, rawTitle, skills],
  );
  useEffect(() => {
    if (!rawTitle || !displayTitle || displayTitle === rawTitle) return;
    queryClient.setQueryData<LegacySkillTitles>(
      LEGACY_SKILL_TITLES,
      (previous) => ({
        ...previous,
        [threadId]: { original: rawTitle, title: displayTitle },
      }),
    );
  }, [displayTitle, queryClient, rawTitle, threadId]);
  // A schedule_task result refreshes the header button and cards at once.
  useScheduleToolResultRefresh(isMock ? null : threadId, thread.messages);

  useEffect(() => {
    if (
      !isNewThread &&
      !isMock &&
      !isManagedWorkerThread &&
      threadMetadata.data === null &&
      !threadMetadata.isLoading &&
      !threadMetadata.isFetching &&
      !isHistoryLoading &&
      !hasMoreHistory &&
      !hasThreadMessages
    ) {
      router.replace("/workspace/chats/new");
    }
  }, [
    isManagedWorkerThread,
    hasMoreHistory,
    hasThreadMessages,
    isHistoryLoading,
    isMock,
    isNewThread,
    router,
    threadMetadata.data,
    threadMetadata.isFetching,
    threadMetadata.isLoading,
  ]);

  // A project-scoped new chat must create its thread with the project before
  // the first run; otherwise the backend creates an unassigned thread first.
  const ensureProjectThread = useCallback(async () => {
    if (!projectParam) return;
    try {
      const created = await createThread(threadId, projectParam);
      queryClient.setQueryData(
        ["thread", "metadata", threadId, false],
        created,
      );
      void queryClient.invalidateQueries({
        queryKey: INFINITE_THREADS_QUERY_KEY_PREFIX,
      });
    } catch (error) {
      toast.error(t.projects.projectUnavailable);
      throw error;
    }
  }, [projectParam, queryClient, t, threadId]);

  // Submission fence. The cleanup runs when `threadId` changes (conversation
  // switch on a persisted page — sidebar navigation keeps this component
  // mounted), when the new-chat project scope changes (the sidebar "New
  // chat" link can drop `?project=` without a pathname change), when the
  // worker task changes, or on unmount. A stale project pre-create must
  // not start a run in the abandoned conversation, and a late worker
  // receipt must not rewrite the new URL or clear the new composer.
  const submissionEpochRef = useRef(0);
  const workerFollowUp = useRef<Promise<unknown> | null>(null);
  const [workerFollowUpBusy, setWorkerFollowUpBusy] = useState(false);
  useEffect(() => {
    setWorkerFollowUpBusy(false);
    return () => {
      submissionEpochRef.current += 1;
      workerFollowUp.current = null;
    };
  }, [threadId, projectParam, workerTask?.task.id, user?.id]);

  const [workerReplyBusy, setWorkerReplyBusy] = useState(false);
  const workerReplyAttempts = useRef(
    new Map<
      string,
      {
        value: string;
        requestId: string;
        expectedInterruptId?: string;
        pending: boolean;
      }
    >(),
  );

  async function resumeWorkerReply(
    value: string,
    expectedInterruptId?: string,
  ) {
    if (!canReply || !workerTask?.waiting_for_input || !workerExecution?.id) {
      throw new Error("Worker reply is unavailable");
    }
    const pauseKey = workerPauseKey(workerTask.task.id, workerExecution);
    const previous = workerReplyAttempts.current.get(pauseKey);
    if (previous?.pending) {
      throw new Error("A worker reply is pending");
    }
    const attempt =
      previous?.value === value &&
      previous.expectedInterruptId === expectedInterruptId
        ? previous
        : {
            value,
            requestId: uuid(),
            expectedInterruptId,
            pending: false,
          };
    workerReplyAttempts.current.set(pauseKey, attempt);
    attempt.pending = true;
    setWorkerReplyBusy(true);
    try {
      await resumeCoordinationTask(workerTask.task.id, {
        value,
        requestId: attempt.requestId,
        expectedExecutionId: workerExecution.id,
        expectedInterruptId: attempt.expectedInterruptId,
      });
      workerReplyAttempts.current.delete(pauseKey);
    } catch (error) {
      toast.error(t.coordinationTasks.actionFailed);
      throw error;
    } finally {
      attempt.pending = false;
      setWorkerReplyBusy(false);
      refreshWorkerTasks();
      invalidateWorkerThreadQueries(queryClient, threadId);
    }
  }

  const handleSubmit = useCallback(
    async (message: PromptInputMessage, options?: InputBoxSubmitOptions) => {
      const submissionEpoch = submissionEpochRef.current;
      setModelChoiceSummary("");
      if (isManagedWorkerThread) {
        if (
          !canCreateRuns ||
          !workerTask ||
          workerTask.waiting_for_input ||
          workerFollowUp.current
        ) {
          throw new Error("Worker follow-up is unavailable");
        }
        const attempt = submitCoordinationInput(workerTask.task.id, {
          content: message.text,
          requestId: options?.workerRequestId ?? uuid(),
        });
        workerFollowUp.current = attempt;
        setWorkerFollowUpBusy(true);
        try {
          const receipt = await attempt;
          expectInput(workerTask.task.id, receipt.sequence);
        } catch (error) {
          if (workerFollowUp.current === attempt)
            toast.error(t.coordinationTasks.actionFailed);
          throw error;
        } finally {
          if (workerFollowUp.current === attempt) {
            workerFollowUp.current = null;
            setWorkerFollowUpBusy(false);
          }
          refreshWorkerTasks();
          invalidateWorkerThreadQueries(queryClient, threadId);
        }
        if (submissionEpochRef.current !== submissionEpoch) {
          // Retire only the old draft. PromptInput now belongs to another chat.
          options?.onSent?.();
          throw new Error("thread-submission-stale");
        }
        returnToLiveChat(threadId);
        options?.onSent?.();
        return;
      }
      const choice = await prepareModelControl(message.text);
      const modelInput = modelTaskInput(
        message.text,
        choice,
        options?.additionalKwargs,
      );
      if (submissionEpochRef.current !== submissionEpoch)
        throw new Error("thread-submission-stale");
      const runModelContext: Record<string, unknown> = {};
      if (choice?.model_name) {
        if (choice.scope === "task") {
          toast.error(
            locale.startsWith("zh")
              ? "当前页面不支持为子任务指定模型。"
              : "This page does not support choosing a model for subtasks.",
          );
          throw new Error("subtasks-disabled");
        } else {
          runModelContext.model_name = choice.model_name;
          runModelContext.model_selection_requested = choice.model_name;
        }
      }
      await ensureProjectThread();
      if (submissionEpochRef.current !== submissionEpoch) {
        throw new Error("thread-submission-stale");
      }
      if (
        choice?.scope === "conversation" &&
        !modelInput.text &&
        message.files.length === 0 &&
        isNewThread &&
        !projectParam
      ) {
        await createThread(threadId);
        if (submissionEpochRef.current !== submissionEpoch)
          throw new Error("thread-submission-stale");
      }
      if (choice?.model_name) {
        if (choice.scope === "conversation")
          try {
            selectThreadModel(threadId, choice.model_name);
          } catch (error) {
            toast.error(
              locale.startsWith("zh")
                ? "无法在浏览器保存本对话的默认模型，请检查存储权限。"
                : "Unable to save this conversation's default model. Check browser storage permissions.",
            );
            throw error;
          }
        const label =
          choice.candidates.find((item) => item.name === choice.model_name)
            ?.label ?? choice.model_name;
        const scopeLabel = locale.startsWith("zh")
          ? ({
              task: "本次子任务",
              turn: "仅本次主任务",
              conversation: "本对话默认模型",
            } as const)
          : ({
              task: "This subtask",
              turn: "This turn only",
              conversation: "Conversation default",
            } as const);
        setModelChoiceSummary(`${scopeLabel[choice.scope!]} · ${label}`);
      } else setModelChoiceSummary("");
      const scopedOptions = currentKnowledgeScopeSnapshot
        ? {
            ...options,
            additionalKwargs: {
              ...options?.additionalKwargs,
              [KNOWLEDGE_SCOPE_KEY]: currentKnowledgeScopeSnapshot,
            },
          }
        : options;
      if (
        choice?.scope === "turn" &&
        !modelInput.text &&
        message.files.length === 0
      ) {
        toast.info(
          locale.startsWith("zh")
            ? "请补充这次需要处理的任务。"
            : "Please include the task to run with this model.",
        );
        throw new Error("model-task-missing");
      }
      if (
        choice?.scope === "conversation" &&
        !modelInput.text &&
        message.files.length === 0
      ) {
        if (isNewThread) {
          history.replaceState(null, "", `/workspace/chats/${threadId}`);
          setThreadId(threadId);
          setIsNewThread(false);
        }
        options?.onSent?.();
        toast.success(
          locale.startsWith("zh")
            ? "已设置本对话的默认模型。"
            : "Conversation default model saved.",
        );
        return;
      }
      const executionOptions = {
        ...scopedOptions,
        onSent: () => {
          returnToLiveChat(threadId);
          if (isManagedWorkerThread) refreshWorkerTasks();
          options?.onSent?.();
        },
        additionalKwargs: {
          ...scopedOptions?.additionalKwargs,
          ...modelInput.additionalKwargs,
        },
      };
      setSubmissionKey((key) => key + 1);
      const sendPromise = sendMessage(
        threadId,
        { ...message, text: modelInput.text },
        runModelContext,
        executionOptions,
      );
      if (message.files.length > 0) {
        return sendPromise;
      }
      void sendPromise;
    },
    [
      currentKnowledgeScopeSnapshot,
      isManagedWorkerThread,
      expectInput,
      queryClient,
      refreshWorkerTasks,
      workerTask,
      canCreateRuns,
      sendMessage,
      threadId,
      ensureProjectThread,
      prepareModelControl,
      locale,
      isNewThread,
      projectParam,
      setThreadId,
      setIsNewThread,
      t.coordinationTasks.actionFailed,
    ],
  );
  const externalAskIdsRef = useRef(new Set<string>());
  useEffect(() => {
    const parentOrigin = getCeceMateParentOrigin();
    if (!parentOrigin) return;

    const respond = (
      type:
        | "cecemate:ask:accepted"
        | "cecemate:ask:failed"
        | "cecemate:ask:submitted",
      requestId: string,
      code?: string,
    ) => {
      if (type === "cecemate:ask:failed") {
        postCeceMateParentMessage({
          type,
          version: 1,
          requestId,
          code: code ?? "submit_failed",
        });
        return;
      }
      postCeceMateParentMessage({ type, version: 1, requestId });
    };

    const handleParentMessage = (event: MessageEvent<unknown>) => {
      if (event.source !== window.parent || event.origin !== parentOrigin)
        return;
      if (!event.data || typeof event.data !== "object") return;

      const data = event.data as Record<string, unknown>;
      if (
        data.source !== "insight-web-all" ||
        data.type !== "cecemate:ask" ||
        data.version !== 1 ||
        typeof data.requestId !== "string" ||
        typeof data.question !== "string" ||
        data.mode !== "new-task" ||
        data.autoSubmit !== true
      ) {
        return;
      }

      const requestId = data.requestId.trim();
      const question = data.question.trim();
      if (!requestId) return;
      if (!question || question.length > 20_000) {
        respond("cecemate:ask:failed", requestId, "invalid_question");
        return;
      }

      if (!isNewThread) {
        router.push("/workspace/chats/new");
        return;
      }

      if (externalAskIdsRef.current.has(requestId)) {
        respond("cecemate:ask:accepted", requestId);
        return;
      }
      externalAskIdsRef.current.add(requestId);

      if (
        isMock ||
        !canCreateRuns ||
        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
      ) {
        respond("cecemate:ask:failed", requestId, "runs_unavailable");
        return;
      }

      respond("cecemate:ask:accepted", requestId);
      void handleSubmit(
        { text: question, files: [] },
        {
          onSent: () => respond("cecemate:ask:submitted", requestId),
        },
      ).catch(() => {
        respond("cecemate:ask:failed", requestId);
      });
    };

    window.addEventListener("message", handleParentMessage);
    if (!parentReadyNotifiedRef.current) {
      parentReadyNotifiedRef.current = notifyCeceMateParentReady();
    }
    return () => window.removeEventListener("message", handleParentMessage);
  }, [canCreateRuns, handleSubmit, isMock, isNewThread, router]);
  async function handleSubmitHumanInput(
    request: HumanInputRequest,
    response: HumanInputResponse,
  ) {
    if (!canCreateRuns) return false;
    const text = buildHumanInputResponseText(request, response);
    if (isManagedWorkerThread) {
      if (request.request_id !== activeRequestId) return false;
      try {
        await resumeWorkerReply(text, request.request_id);
        return true;
      } catch {
        return false;
      }
    }
    let sent = false;
    await sendMessage(
      threadId,
      {
        text,
        files: [],
      },
      undefined,
      {
        additionalKwargs: {
          hide_from_ui: true,
          human_input_response: response,
          ...(currentKnowledgeScopeSnapshot
            ? { [KNOWLEDGE_SCOPE_KEY]: currentKnowledgeScopeSnapshot }
            : {}),
        },
        onSent: () => {
          sent = true;
        },
      },
    );
    return sent;
  }
  const handleSubmitApproval = useCallback(
    (
      request: (typeof approvalRequests)[number],
      responses: Parameters<typeof submitHitlApproval>[2],
    ) => submitHitlApproval(threadId, request, responses),
    [submitHitlApproval, threadId],
  );
  const handleStop = useCallback(async () => {
    if (!isManagedWorkerThread) {
      try {
        await thread.stop();
      } catch (error) {
        toast.error(
          error instanceof Error ? error.message : "停止失败，请重试",
        );
      }

      return;
    }
    try {
      const { task } =
        workerTask ?? (await getCoordinationTaskByThread(threadId));
      await cancelCoordinationTask(task.id, task.revision);
    } catch {
      toast.error(t.coordinationTasks.actionFailed);
    } finally {
      refreshWorkerTasks();
      invalidateWorkerThreadQueries(queryClient, threadId);
    }
  }, [
    isManagedWorkerThread,
    queryClient,
    refreshWorkerTasks,
    t.coordinationTasks.actionFailed,
    thread,
    threadId,
    workerTask,
  ]);
  const handleRegenerate = useCallback(
    (messageId: string, supersededMessageIds: string[]) =>
      regenerateMessage(threadId, messageId, supersededMessageIds),
    [regenerateMessage, threadId],
  );
  const handleEditAndRegenerate = useCallback(
    (
      messageId: string,
      replacementText: string,
      workerReferences?: WorkerReferencePayload[],
    ) => {
      const source = thread.messages.find(
        (message) => message.id === messageId,
      );
      // The edit endpoint only recognizes literal @names in edited text.
      // Keep structured skills attached when editing the question alone.
      const skillMetadata =
        source && editedSkillMetadata(source, replacementText);
      return editAndRegenerateMessage(
        threadId,
        messageId,
        replacementText,
        {
          ...(currentKnowledgeScopeSnapshot
            ? { [KNOWLEDGE_SCOPE_KEY]: currentKnowledgeScopeSnapshot }
            : {}),
          ...skillMetadata,
        },
        workerReferences,
      );
    },
    [
      currentKnowledgeScopeSnapshot,
      editAndRegenerateMessage,
      thread.messages,
      threadId,
    ],
  );
  const handleBranchTurn = useCallback(
    async (messageId: string, messageIds: string[]) => {
      if (
        isNewThread ||
        isMock ||
        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
      ) {
        return;
      }

      try {
        const response = await branchThread.mutateAsync({
          threadId,
          messageId,
          messageIds,
        });
        toast.success(t.conversation.branchCreated);
        router.push(`/workspace/chats/${response.thread_id}`);
      } catch (error) {
        toast.error(
          error instanceof Error ? error.message : t.conversation.branchFailed,
        );
      }
    },
    [branchThread, isMock, isNewThread, router, t, threadId],
  );

  const hasTodos = (thread.values.todos?.length ?? 0) > 0;
  const browserEnabled = !isNewThread && !isMock && browserControlEnabled;
  const { activeGoal, hasGoal, goalOutcome, setLocalGoal } = useActiveGoal(
    threadId,
    thread.values.goal,
    thread.values.goal_outcome,
    thread.messages,
  );
  const homeSkillDraftSequence = useRef(0);
  const [homeSkillDraftRequest, setHomeSkillDraftRequest] = useState<{
    id: number;
    text: string;
  } | null>(null);
  const handleWelcomeTask = useCallback((prompt: string) => {
    setHomeSkillDraftRequest({
      id: ++homeSkillDraftSequence.current,
      text: prompt.trim(),
    });
  }, []);
  const skillWelcome = searchParams.get("mode") === "skill";
  const showHome = isWelcomeMode && !hasGoal && !hasTodos && !skillWelcome;
  const affiliatedProjectId =
    !isNewThread && !isMock && threadMetadata.data
      ? projectIdOfThread(threadMetadata.data)
      : null;

  // A goal blocks edit-and-rerun server-side; show the pencil locked.
  const editBase =
    !isManagedWorkerThread &&
    !isNewThread &&
    !isMock &&
    env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
    !isUploading &&
    !thread.isLoading &&
    !branchThread.isPending &&
    !hasOpenHumanInputCard &&
    !hasPendingApproval;

  return (
    <ThreadContext.Provider value={{ thread, isMock }}>
      <SidecarProvider
        parentThreadId={threadId}
        context={settings.context}
        isMock={isMock}
      >
        <ChatBox
          threadId={threadId}
          browserEnabled={browserEnabled}
          allowWorkerReferences={false}
          ceceLayout={!showHome}
        >
          <div
            className={cn(
              "cece-ui relative flex size-full min-h-0 justify-between bg-white",
              showHome && "cece-home",
              !showHome && "cecemate-chat-page",
            )}
          >
            {showHome && <HomeMatrixBackground />}
            {showHome && (
              <WorkspaceSidebarTrigger
                ceceMate
                className="absolute top-[10px] left-[18px] z-40 size-7 text-[#344155] opacity-100"
              />
            )}
            {!isWelcomeMode && (
              <header className="cecemate-chat-header absolute top-0 right-0 left-0 z-30 flex h-12 shrink-0 items-center gap-2 bg-white px-6">
                {!isMock && <WorkspaceSidebarTrigger ceceMate />}
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  {parentThreadId && (
                    <Link
                      href={pathOfThread(parentThreadId)}
                      title={t.coordinationTasks.back}
                      aria-label={t.coordinationTasks.back}
                      className="hover:bg-muted flex shrink-0 items-center gap-1 rounded-full border px-2 py-1 text-xs"
                    >
                      <ArrowLeft className="size-3" />
                      <span className="hidden sm:inline">
                        {t.coordinationTasks.back}
                      </span>
                    </Link>
                  )}
                  <ThreadTitle
                    className="cecemate-chat-title"
                    threadId={threadId}
                    thread={thread}
                    canonicalTitle={displayTitle}
                  />
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {!isNewThread &&
                    !isMock &&
                    tokenUsageEnabled &&
                    !isManagedWorkerThread && (
                      <RunTokenUsageIndicator
                        threadId={threadId}
                        ownerId={user?.id}
                        running={isStreamActive}
                        messages={thread.messages}
                        pendingMessages={pendingUsageMessages}
                        submissionKey={submissionKey}
                        enabled
                        budgetTokens={runBudgetTokens}
                        threadUsage={threadTokenUsageToTokenUsage(
                          threadUsage.data,
                        )}
                        onOpen={() => void threadUsage.refetch()}
                      />
                    )}
                  {!isNewThread &&
                    !isMock &&
                    !isManagedWorkerThread &&
                    env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
                      <ThreadBackgroundTasks
                        key={threadId}
                        threadId={threadId}
                      />
                    )}
                  <SidecarTrigger />
                  {browserEnabled && <BrowserTrigger />}
                  <ArtifactTrigger ceceMate />
                </div>
              </header>
            )}
            <main
              className={cn(
                "flex min-h-0 max-w-full grow flex-col",
                showHome && "relative z-10",
              )}
            >
              <div className="flex min-h-0 flex-1 justify-center">
                {isWelcomeMode && !hasGoal && !hasTodos ? (
                  <Welcome skillMode={skillWelcome} />
                ) : (
                  <MessageList
                    mcpCitationViewer={
                      !isMock && env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true"
                        ? user?.id
                        : undefined
                    }
                    activeRunId={activeRunId}
                    activeRunStartedAt={activeRunStartedAt}
                    archiveDownloadsEnabled={
                      isNewThread || isMock || threadMetadata.data != null
                    }
                    className="size-full bg-white pt-12"
                    testId="main-message-list"
                    threadId={threadId}
                    thread={thread}
                    scheduledTaskEvents={scheduledTaskEvents.data}
                    enableConversationOutline
                    paddingBottom={MESSAGE_LIST_DEFAULT_PADDING_BOTTOM}
                    hasMoreHistory={hasMoreHistory}
                    loadMoreHistory={loadMoreHistory}
                    isHistoryLoading={isHistoryLoading}
                    enableConversationQuotes={!isManagedWorkerThread}
                    tokenUsageInlineMode="off"
                    approvalRequests={approvalRequests}
                    approvalExecutionId={approvalExecutionId}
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
                    onSubmitApproval={
                      canCreateRuns ? handleSubmitApproval : undefined
                    }
                    canRegenerate={
                      !isManagedWorkerThread &&
                      !isNewThread &&
                      !isMock &&
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
                      !isUploading &&
                      !thread.isLoading &&
                      !hasPendingApproval
                    }
                    onRegenerateMessage={
                      isManagedWorkerThread ? undefined : handleRegenerate
                    }
                    canEdit={editBase && !hasGoal}
                    editLockedByGoal={editBase && hasGoal}
                    onEditAndRegenerateMessage={
                      isManagedWorkerThread
                        ? undefined
                        : handleEditAndRegenerate
                    }
                    activeHumanInputRequestId={activeRequestId}
                    onSubmitHumanInput={
                      !canCreateRuns ||
                      (isManagedWorkerThread && !activeRequestId) ||
                      isMock ||
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
                        ? undefined
                        : handleSubmitHumanInput
                    }
                    canBranch={
                      !isManagedWorkerThread &&
                      !isNewThread &&
                      !isMock &&
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
                      !isUploading &&
                      !thread.isLoading &&
                      !branchThread.isPending &&
                      !hasPendingApproval
                    }
                    onBranchTurn={
                      isManagedWorkerThread ? undefined : handleBranchTurn
                    }
                  />
                )}
              </div>
              <div
                className={cn(
                  "relative right-0 bottom-0 left-0 z-30 flex shrink-0 justify-center px-4 pt-2 pb-5",
                  !showHome && "cecemate-chat-composer-wrap bg-white",
                  showHome && "home-input-wrap bg-transparent",
                )}
              >
                <div className={cn("relative w-full", "max-w-[920px]")}>
                  {(hasGoal || goalOutcome !== null || hasTodos) && (
                    <div className={cn("right-0 left-0 z-0", "relative")}>
                      <div
                        className={cn(
                          "right-0 bottom-0 left-0 flex flex-col",
                          "relative",
                        )}
                      >
                        <GoalStatus
                          goal={activeGoal}
                          outcome={goalOutcome}
                          isRunning={thread.isLoading}
                          hasOpenHumanInputCard={hasOpenHumanInputCard}
                          hasPendingApproval={hasPendingApproval}
                          approvalMetadataError={
                            hasPendingApproval &&
                            approvalRequests.length === 0 &&
                            threadMetadata.isError
                          }
                        />
                        {hasTodos && (
                          <TodoList
                            className="bg-white"
                            todos={thread.values.todos ?? []}
                            hidden={false}
                          />
                        )}
                      </div>
                    </div>
                  )}
                  {modelControl.request && (
                    <div className="mb-3" data-testid="model-selection-card">
                      <HumanInputCard
                        request={modelControl.request}
                        onSubmit={(response) => modelControl.choose(response)}
                      />
                    </div>
                  )}
                  {modelChoiceSummary && (
                    <p
                      className="text-muted-foreground mb-2 text-sm"
                      data-testid="model-selection-applied"
                    >
                      {modelChoiceSummary}
                    </p>
                  )}
                  {workerTask?.authorization_required && (
                    <div className="mb-2">
                      <WorkerAuthorizationAlert
                        canRenew={canRenewWorkerAuthorization}
                        busy={renewWorkerAuthorization.isPending}
                        onRenew={() =>
                          renewWorkerAuthorization.mutate(workerTask.task.id)
                        }
                      />
                    </div>
                  )}
                  {mounted ? (
                    <div className="chat-composer-shell relative w-full">
                      {workerTask && (workerTaskError ?? taskInputsError) && (
                        <div
                          role="alert"
                          className="text-muted-foreground mb-2 flex items-center gap-2 px-3 text-sm"
                        >
                          {t.coordinationTasks.loadFailed}
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() =>
                              void (workerTaskError
                                ? refreshSummary()
                                : refreshInputs())
                            }
                          >
                            {t.coordinationTasks.retry}
                          </Button>
                        </div>
                      )}
                      <ThreadRunInputs
                        inputs={runInputs}
                        taskInputs={taskInputs}
                        threadId={isNewThread || isMock ? undefined : threadId}
                        isRunning={thread.isLoading}
                        canCreate={
                          canCreateRuns && !workerTask?.waiting_for_input
                        }
                        canCancel={canStopStreaming}
                      />
                      {!isWelcomeMode && (
                        <CeceMateAvatar
                          className="cecemate-chat-composer-avatar"
                          variant="small"
                        />
                      )}
                      {workerSettled &&
                        canCreateRuns &&
                        !thread.isLoading &&
                        !hasPendingApproval && (
                          <p className="text-muted-foreground mb-2 px-3 text-xs">
                            {t.coordinationTasks.sendingReopensWorker}
                          </p>
                        )}
                      {workerExecutionError && (
                        <p
                          role="alert"
                          className="text-destructive mb-2 px-3 text-sm break-words"
                        >
                          {workerExecutionError}
                        </p>
                      )}
                      {workerNeedsReply && workerTask ? (
                        <WorkerComposer
                          item={workerTask}
                          draftState={workerDrafts}
                          busy={
                            isUploading || isHistoryLoading || workerReplyBusy
                          }
                          onSubmit={(message) =>
                            resumeWorkerReply(
                              message,
                              pendingWorkerInput?.interrupt_id ??
                                pendingWorkerInput?.request?.request_id,
                            )
                          }
                        />
                      ) : (
                        <InputBox
                          className="w-full"
                          contextUsageBreakdown={selectContextUsageBreakdown(
                            threadUsage.data,
                          )}
                          contextUsageEnabled={tokenUsageEnabled && !isMock}
                          onContextUsageOpen={() => void threadUsage.refetch()}
                          draftRequest={homeSkillDraftRequest}
                          homeLayout={!isManagedWorkerThread}
                          managedWorkerMode={isManagedWorkerThread}
                          inputLocked={
                            hasPendingApproval ||
                            workerFollowUpBusy ||
                            workerAuthorizationRequired ||
                            workerTask?.waiting_for_input
                          }
                          isWelcomeMode={isWelcomeMode}
                          threadId={threadId}
                          workerTaskId={workerTask?.task.id}
                          projectId={
                            isManagedWorkerThread
                              ? undefined
                              : (projectParam ?? affiliatedProjectId)
                          }
                          draftThreadId={isNewThread ? "new" : threadId}
                          knowledgeScopeControl={
                            selectorVisible && knowledgeScope ? (
                              <KnowledgeScopeSelector
                                agentName="lead_agent"
                                disabled={
                                  thread.isLoading ||
                                  isUploading ||
                                  hasPendingApproval
                                }
                                selection={knowledgeScope}
                                onChange={setKnowledgeScope}
                              />
                            ) : undefined
                          }
                          autoFocus={isWelcomeMode}
                          status={
                            thread.error
                              ? "error"
                              : thread.isLoading
                                ? "streaming"
                                : "ready"
                          }
                          context={settings.context}
                          disabled={
                            isMock ||
                            env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" ||
                            isUploading ||
                            modelControl.busy ||
                            (!isNewThread && isHistoryLoading) ||
                            hasPendingApproval
                          }
                          onContextChange={(context, options) => {
                            if (options?.automatic)
                              resolveThreadContext(threadId, context);
                            else setSettings("context", context);
                          }}
                          onGoalChange={setLocalGoal}
                          onPrepareThread={ensureProjectThread}
                          onReferenceFileAttached={() => {
                            if (!isNewThread) return;
                            history.replaceState(
                              null,
                              "",
                              `/workspace/chats/${threadId}`,
                            );
                            setThreadId(threadId);
                            setIsNewThread(false);
                          }}
                          onSubmit={handleSubmit}
                          onBusySubmit={
                            canSendInput && !workerTask?.waiting_for_input
                              ? sendInput
                              : undefined
                          }
                          onStop={handleStop}
                          canStopStreaming={canStopStreaming}
                          canCreateRuns={canCreateRuns}
                        />
                      )}
                    </div>
                  ) : (
                    <div
                      aria-hidden="true"
                      className={cn(
                        "h-32 w-full rounded-2xl bg-white",
                        isWelcomeMode && "-translate-y-2 sm:-translate-y-4",
                      )}
                    />
                  )}
                  {env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" && (
                    <div
                      className={cn(
                        "text-muted-foreground/67 w-full text-center text-xs",
                        showHome ? "absolute top-full mt-2" : "translate-y-12",
                      )}
                    >
                      {t.common.notAvailableInDemoMode}
                    </div>
                  )}
                </div>
              </div>
              {showHome && <WelcomeExamples onStartTask={handleWelcomeTask} />}
            </main>
          </div>
        </ChatBox>
      </SidecarProvider>
    </ThreadContext.Provider>
  );
}
