import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

import { useI18n } from "@/core/i18n/hooks";
import { invalidateStoppedThreadCaches } from "@/core/threads/hooks";
import { runInputsKey } from "@/core/threads/run-inputs";

import {
  cancelBackgroundTask,
  fetchBackgroundTask,
  fetchBackgroundTasks,
} from "./api";
import {
  isActiveBackgroundTask,
  shouldPollBackgroundTaskDetail,
  type BackgroundTask,
  type BackgroundTaskStatus,
} from "./types";

export const backgroundTasksQueryKey = (threadId: string) =>
  ["background-tasks", threadId] as const;

export const backgroundTaskQueryKey = (threadId: string, taskId: string) =>
  [...backgroundTasksQueryKey(threadId), taskId] as const;

export const BACKGROUND_TASK_RUN_CHASE_WINDOW_MS = 30_000;
export const BACKGROUND_TASK_RUN_CHASE_POLL_MS = 2_000;

const IN_PROGRESS_TASK_STATUSES: ReadonlySet<BackgroundTaskStatus> = new Set([
  "submitted",
  "working",
]);
const NOTIFICATION_TRIGGER_STATUSES: ReadonlySet<BackgroundTaskStatus> =
  new Set(["completed", "input_required"]);
const TERMINAL_REFRESH_STATUSES: ReadonlySet<BackgroundTaskStatus> = new Set([
  "failed",
  "cancelled",
]);
const ACTIVE_RUN_STATUSES = new Set(["pending", "running"]);

function hasActiveRunInCache(runs: unknown): boolean {
  return (
    Array.isArray(runs) &&
    runs.some(
      (run) =>
        typeof run === "object" &&
        run !== null &&
        "status" in run &&
        ACTIVE_RUN_STATUSES.has(String((run as { status?: unknown }).status)),
    )
  );
}

/**
 * Watch background-task status transitions for an open thread. When a running
 * task reaches `completed` or `input_required`, invalidate the thread's run
 * queries over a bounded 30s chase window so `useThreadStream` detects the
 * server-launched notification run and joins its SSE stream without a reload.
 */
export function useSyncBackgroundTaskRuns(
  threadId: string,
  tasks: readonly BackgroundTask[] | undefined,
) {
  const queryClient = useQueryClient();
  const stateRef = useRef<{
    threadId: string | null;
    seeded: boolean;
    statuses: Map<string, BackgroundTaskStatus>;
    chaseTimer: ReturnType<typeof setInterval> | null;
    chaseUntil: number;
  }>({
    threadId: null,
    seeded: false,
    statuses: new Map(),
    chaseTimer: null,
    chaseUntil: 0,
  });

  useEffect(() => {
    const state = stateRef.current;
    return () => {
      if (state.chaseTimer !== null) {
        clearInterval(state.chaseTimer);
        state.chaseTimer = null;
      }
    };
  }, []);

  useEffect(() => {
    const state = stateRef.current;
    if (state.threadId !== threadId) {
      if (state.chaseTimer !== null) {
        clearInterval(state.chaseTimer);
        state.chaseTimer = null;
      }
      state.threadId = threadId || null;
      state.seeded = false;
      state.statuses = new Map();
      state.chaseUntil = 0;
    }

    if (!threadId || !tasks) {
      return;
    }

    if (!state.seeded) {
      state.seeded = true;
      for (const task of tasks) {
        state.statuses.set(task.task_id, task.status);
      }
      return;
    }

    let shouldChaseNotificationRun = false;
    let shouldRefreshOnce = false;

    for (const task of tasks) {
      const prev = state.statuses.get(task.task_id);
      state.statuses.set(task.task_id, task.status);
      // Either a tracked in-progress task transitioned, or a brand-new task
      // finished between polls after this thread's initial seed.
      if (prev === undefined || IN_PROGRESS_TASK_STATUSES.has(prev)) {
        if (NOTIFICATION_TRIGGER_STATUSES.has(task.status)) {
          shouldChaseNotificationRun = true;
        } else if (TERMINAL_REFRESH_STATUSES.has(task.status)) {
          shouldRefreshOnce = true;
        }
      }
    }

    if (!shouldChaseNotificationRun && !shouldRefreshOnce) {
      return;
    }

    const invalidateRunDiscovery = () => {
      void queryClient.invalidateQueries({ queryKey: ["thread", threadId] });
      void queryClient.invalidateQueries({ queryKey: runInputsKey(threadId) });
    };

    if (!shouldChaseNotificationRun) {
      invalidateStoppedThreadCaches(queryClient, threadId);
      return;
    }

    invalidateRunDiscovery();
    state.chaseUntil = Date.now() + BACKGROUND_TASK_RUN_CHASE_WINDOW_MS;

    state.chaseTimer ??= setInterval(() => {
      if (state.threadId !== threadId) {
        if (state.chaseTimer !== null) {
          clearInterval(state.chaseTimer);
          state.chaseTimer = null;
        }
        return;
      }

      const cachedRuns = queryClient.getQueryData(["thread", threadId]);
      if (hasActiveRunInCache(cachedRuns)) {
        if (state.chaseTimer !== null) {
          clearInterval(state.chaseTimer);
          state.chaseTimer = null;
        }
        return;
      }

      if (Date.now() >= state.chaseUntil) {
        if (state.chaseTimer !== null) {
          clearInterval(state.chaseTimer);
          state.chaseTimer = null;
        }
        // Notification run may have already finished between polls: refresh
        // history, artifacts and token usage as a final fallback.
        invalidateStoppedThreadCaches(queryClient, threadId);
        return;
      }

      invalidateRunDiscovery();
    }, BACKGROUND_TASK_RUN_CHASE_POLL_MS);
  }, [queryClient, tasks, threadId]);
}

export function useBackgroundTasks(
  threadId: string,
  options: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: backgroundTasksQueryKey(threadId),
    queryFn: ({ signal }) => fetchBackgroundTasks(threadId, signal),
    enabled: options.enabled !== false && Boolean(threadId),
    refetchInterval: (query) =>
      query.state.data?.some(isActiveBackgroundTask) ? 3000 : 15000,
    refetchIntervalInBackground: false,
  });
}

export function useBackgroundTask(
  threadId: string,
  taskId: string,
  options: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: backgroundTaskQueryKey(threadId, taskId),
    queryFn: ({ signal }) => fetchBackgroundTask(threadId, taskId, signal),
    enabled: options.enabled !== false && Boolean(threadId) && Boolean(taskId),
    refetchInterval: (query) =>
      query.state.data && shouldPollBackgroundTaskDetail(query.state.data)
        ? 3000
        : false,
    refetchIntervalInBackground: false,
  });
}

export function useCancelBackgroundTask(threadId: string) {
  const queryClient = useQueryClient();
  const { t } = useI18n();
  return useMutation({
    mutationFn: (taskId: string) => cancelBackgroundTask(threadId, taskId),
    onSuccess: async (task) => {
      // Fence older reads before seeding either cache, including queries whose
      // panels closed while cancellation was in flight.
      await Promise.all([
        queryClient.cancelQueries({
          queryKey: backgroundTasksQueryKey(threadId),
          exact: true,
        }),
        queryClient.cancelQueries({
          queryKey: backgroundTaskQueryKey(threadId, task.task_id),
          exact: true,
        }),
      ]);
      queryClient.setQueryData(
        backgroundTaskQueryKey(threadId, task.task_id),
        task,
      );
      queryClient.setQueryData(
        backgroundTasksQueryKey(threadId),
        (current: unknown) =>
          Array.isArray(current)
            ? current.map((item) =>
                typeof item === "object" &&
                item !== null &&
                "task_id" in item &&
                item.task_id === task.task_id
                  ? task
                  : item,
              )
            : current,
      );
      void queryClient.invalidateQueries({
        queryKey: backgroundTasksQueryKey(threadId),
        exact: true,
      });
    },
    onError: (error: Error) => {
      toast.error(`${t.backgroundTasks.cancelFailed}: ${error.message}`);
    },
  });
}
