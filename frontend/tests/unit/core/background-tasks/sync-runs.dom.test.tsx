import {
  afterEach,
  beforeEach,
  describe,
  expect,
  rs,
  test,
} from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";

import {
  BACKGROUND_TASK_RUN_CHASE_POLL_MS,
  BACKGROUND_TASK_RUN_CHASE_WINDOW_MS,
  useSyncBackgroundTaskRuns,
  type BackgroundTask,
  type BackgroundTaskStatus,
} from "@/core/background-tasks";
import { threadHistoryQueryKey } from "@/core/threads/hooks";
import { runInputsKey } from "@/core/threads/run-inputs";

function makeTask(
  taskId: string,
  status: BackgroundTaskStatus,
): BackgroundTask {
  return {
    task_id: taskId,
    task_name: "region-industry-collection",
    status,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:10Z",
    error: null,
    tracking_degraded: false,
    cancel_requested: false,
  };
}

function createHarness() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const invalidated: unknown[] = [];
  const original = queryClient.invalidateQueries.bind(queryClient);
  queryClient.invalidateQueries = ((filters?: { queryKey?: unknown }) => {
    invalidated.push(filters?.queryKey);
    return original(filters as Parameters<typeof original>[0]);
  }) as typeof queryClient.invalidateQueries;
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return { queryClient, invalidated, wrapper };
}

beforeEach(() => {
  rs.useFakeTimers();
});

afterEach(() => {
  rs.useRealTimers();
});

describe("useSyncBackgroundTaskRuns", () => {
  test("does not chase when mounting onto already-completed tasks", () => {
    const { invalidated, wrapper } = createHarness();
    renderHook(
      ({ threadId, tasks }) => useSyncBackgroundTaskRuns(threadId, tasks),
      {
        wrapper,
        initialProps: {
          threadId: "t-1",
          tasks: [makeTask("task-1", "completed")],
        },
      },
    );
    rs.advanceTimersByTime(BACKGROUND_TASK_RUN_CHASE_WINDOW_MS + 5_000);
    expect(invalidated).toEqual([]);
  });

  test("chases runs on working -> completed and stops once an active run appears", () => {
    const { queryClient, invalidated, wrapper } = createHarness();
    const { rerender } = renderHook(
      ({ threadId, tasks }) => useSyncBackgroundTaskRuns(threadId, tasks),
      {
        wrapper,
        initialProps: {
          threadId: "t-1",
          tasks: [makeTask("task-1", "working")],
        },
      },
    );

    rerender({
      threadId: "t-1",
      tasks: [makeTask("task-1", "completed")],
    });
    expect(invalidated).toEqual([["thread", "t-1"], runInputsKey("t-1")]);

    // First chase tick without active run yet -> invalidates again
    rs.advanceTimersByTime(BACKGROUND_TASK_RUN_CHASE_POLL_MS);
    expect(invalidated).toHaveLength(4);

    // Notification run arrives in cache -> next tick stops chasing immediately
    queryClient.setQueryData(
      ["thread", "t-1"],
      [{ run_id: "run-notify", status: "running" }],
    );
    rs.advanceTimersByTime(BACKGROUND_TASK_RUN_CHASE_POLL_MS * 5);
    expect(invalidated).toHaveLength(4);
  });

  test("falls back to full stopped-thread refresh if the 30s chase window expires", () => {
    const { invalidated, wrapper } = createHarness();
    const { rerender } = renderHook(
      ({ threadId, tasks }) => useSyncBackgroundTaskRuns(threadId, tasks),
      {
        wrapper,
        initialProps: {
          threadId: "t-2",
          tasks: [makeTask("task-2", "submitted")],
        },
      },
    );

    rerender({
      threadId: "t-2",
      tasks: [makeTask("task-2", "input_required")],
    });

    rs.advanceTimersByTime(BACKGROUND_TASK_RUN_CHASE_WINDOW_MS + 4_000);
    expect(invalidated).toContainEqual(threadHistoryQueryKey("t-2"));

    const countAfterExpiry = invalidated.length;
    rs.advanceTimersByTime(10_000);
    expect(invalidated).toHaveLength(countAfterExpiry);
  });

  test("refreshes once on failed transition and cleans up on thread switch or unmount", () => {
    const { invalidated, wrapper } = createHarness();
    const { rerender, unmount } = renderHook(
      ({ threadId, tasks }) => useSyncBackgroundTaskRuns(threadId, tasks),
      {
        wrapper,
        initialProps: {
          threadId: "t-3",
          tasks: [makeTask("task-3", "working")],
        },
      },
    );

    rerender({
      threadId: "t-3",
      tasks: [makeTask("task-3", "failed")],
    });
    expect(invalidated).toContainEqual(threadHistoryQueryKey("t-3"));
    const countAfterFail = invalidated.length;
    rs.advanceTimersByTime(10_000);
    expect(invalidated).toHaveLength(countAfterFail);

    // Switch thread while chasing cancels old timer cleanly
    rerender({
      threadId: "t-4",
      tasks: [makeTask("task-4", "working")],
    });
    rerender({
      threadId: "t-4",
      tasks: [makeTask("task-4", "completed")],
    });
    const beforeUnmount = invalidated.length;
    unmount();
    rs.advanceTimersByTime(BACKGROUND_TASK_RUN_CHASE_WINDOW_MS);
    expect(invalidated).toHaveLength(beforeUnmount);
  });
});
