import type { Run } from "@langchain/langgraph-sdk";
import { afterEach, beforeEach, expect, rs, test } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";

import { AuthQueryScopeContext } from "@/core/auth/query-scope";
import { I18nContext } from "@/core/i18n/context";
import { enUS } from "@/core/i18n/locales/en-US";
import { DEFAULT_LOCAL_SETTINGS } from "@/core/settings/local";
import { useLiveThreadIds, useThreadStream } from "@/core/threads/hooks";
import { THREAD_SEARCH_REFETCH_INTERVAL_MS } from "@/core/threads/thread-search-query";

type StreamOptions = {
  threadId?: string;
  onCreated?: (meta: { thread_id: string; run_id: string }) => void;
  onError?: (
    error: unknown,
    run?: { thread_id: string; run_id: string },
  ) => void;
  onFinish?: (
    state: {
      values: { artifacts: never[]; messages: never[]; title: string };
    },
    run?: { thread_id: string; run_id: string },
  ) => void;
};

const apiMockState = rs.hoisted(() => ({
  listRuns: rs.fn(async (_threadId?: string) => [] as Run[]),
  cancel: rs.fn(async (_threadId: string, _runId: string) => undefined),
  // GET /api/threads/thread-1/inputs reports this as the active run.
  inputsActiveRunId: null as string | null,
}));

const streamMockState = rs.hoisted(() => ({
  isLoading: false,
  joinStream: rs.fn(async (_runId: string) => undefined),
  stop: rs.fn(async (_threadId?: string) => undefined),
  options: undefined as StreamOptions | undefined,
  optionThreadIds: [] as Array<string | undefined>,
}));

const toastMockState = rs.hoisted(() => ({
  error: rs.fn(),
}));

rs.mock("@/core/api", () => ({
  getAPIClient: () => ({
    runs: { list: apiMockState.listRuns, cancel: apiMockState.cancel },
  }),
}));

rs.mock("@langchain/langgraph-sdk/react", () => ({
  useStream: (options: StreamOptions) => {
    streamMockState.options = options;
    streamMockState.optionThreadIds.push(options.threadId);
    return {
      isLoading: streamMockState.isLoading,
      joinStream: streamMockState.joinStream,
      messages: [],
      stop: () => streamMockState.stop(options.threadId),
      submit: async () => undefined,
      values: {
        artifacts: [],
        messages: [],
        title: "",
        todos: [],
      },
    };
  },
}));

rs.mock("sonner", () => ({
  toast: {
    error: toastMockState.error,
  },
}));

const ACTIVE_RUN = {
  run_id: "run-active",
  status: "running",
} as Run;
const ACTIVE_RUN_META = {
  thread_id: "thread-1",
  run_id: "run-active",
};

function createWrapper(queryClient: QueryClient, account?: string) {
  return function ActiveRunRejoinTestWrapper({
    children,
  }: {
    children: ReactNode;
  }) {
    const content = createElement(
      I18nContext.Provider,
      {
        value: {
          locale: "en-US",
          setLocale: () => undefined,
          t: enUS,
        },
      },
      children,
    );
    return createElement(
      QueryClientProvider,
      { client: queryClient },
      account
        ? createElement(
            AuthQueryScopeContext.Provider,
            { value: account },
            content,
          )
        : content,
    );
  };
}

async function flushFrames() {
  for (let index = 0; index < 6; index += 1) {
    await act(async () => {
      await rs.advanceTimersByTimeAsync(0);
    });
  }
}

function renderThread(threadId: string | null = "thread-1", account?: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const rendered = renderHook(
    ({ activeThreadId }: { activeThreadId: string | null }) =>
      useThreadStream({
        context: DEFAULT_LOCAL_SETTINGS.context,
        threadId: activeThreadId ?? undefined,
      }),
    {
      initialProps: { activeThreadId: threadId },
      wrapper: createWrapper(queryClient, account),
    },
  );
  return { queryClient, ...rendered };
}

test("the sidebar tracks concurrent chats independently after switching and unmounting", async () => {
  const active = new Set(["thread-1", "thread-2"]);
  apiMockState.listRuns.mockImplementation(async (id) =>
    id && active.has(id) ? [ACTIVE_RUN] : [],
  );
  streamMockState.isLoading = true;
  const { queryClient, rerender, unmount } = renderThread();
  const sidebar = renderHook(useLiveThreadIds, {
    wrapper: createWrapper(queryClient),
  });
  await flushFrames();
  expect(sidebar.result.current).toEqual(new Set(["thread-1"]));

  rerender({ activeThreadId: "thread-2" });
  await flushFrames();
  expect(sidebar.result.current).toEqual(active);
  unmount();
  await flushFrames();
  expect(sidebar.result.current).toEqual(active);

  async function poll() {
    await act(async () => {
      await rs.advanceTimersByTimeAsync(
        THREAD_SEARCH_REFETCH_INTERVAL_MS + 100,
      );
    });
    await flushFrames();
  }
  active.delete("thread-1");
  await poll();
  expect(sidebar.result.current).toEqual(active);
  apiMockState.listRuns.mockClear();
  apiMockState.listRuns.mockRejectedValueOnce(new Error("offline"));
  await poll();
  expect(sidebar.result.current).toEqual(active);
  expect(apiMockState.listRuns.mock.calls).toEqual([["thread-2"]]);
  active.clear();
  await poll();
  expect(sidebar.result.current.size).toBe(0);
  apiMockState.listRuns.mockClear();
  await poll();
  expect(apiMockState.listRuns).not.toHaveBeenCalled();
  sidebar.unmount();
  queryClient.clear();
});

test("switching to an idle chat and reconnecting keeps only the original ring", async () => {
  apiMockState.listRuns.mockImplementation(async (id) =>
    id === "thread-1" ? [ACTIVE_RUN] : [],
  );
  streamMockState.isLoading = true;
  const { queryClient, rerender, unmount } = renderThread();
  const sidebar = renderHook(useLiveThreadIds, {
    wrapper: createWrapper(queryClient),
  });
  await flushFrames();
  streamMockState.isLoading = false;
  rerender({ activeThreadId: "thread-2" });
  await flushFrames();
  expect(sidebar.result.current).toEqual(new Set(["thread-1"]));

  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  expect(sidebar.result.current).toEqual(new Set(["thread-1"]));
  streamMockState.isLoading = true;
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  apiMockState.listRuns.mockClear();
  await act(async () => {
    await rs.advanceTimersByTimeAsync(THREAD_SEARCH_REFETCH_INTERVAL_MS * 2);
  });
  expect(apiMockState.listRuns).not.toHaveBeenCalled();
  expect(sidebar.result.current).toEqual(new Set(["thread-1"]));
  unmount();
  sidebar.unmount();
  queryClient.clear();
});

test("a foreground finish removes its ring without starting background polling", async () => {
  apiMockState.listRuns.mockResolvedValue([]);
  streamMockState.isLoading = true;
  const { queryClient, rerender, unmount } = renderThread();
  const sidebar = renderHook(useLiveThreadIds, {
    wrapper: createWrapper(queryClient),
  });
  await flushFrames();
  apiMockState.listRuns.mockClear();
  streamMockState.isLoading = false;
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  expect(sidebar.result.current.size).toBe(0);
  expect(apiMockState.listRuns).not.toHaveBeenCalled();
  unmount();
  sidebar.unmount();
  queryClient.clear();
});

test("keeps the local stream connected when a new chat receives its thread ID", async () => {
  const { unmount } = renderThread(null);
  await flushFrames();
  streamMockState.stop.mockClear();

  act(() => {
    streamMockState.options?.onCreated?.({
      thread_id: "thread-new",
      run_id: "run-new",
    });
  });
  await flushFrames();

  expect(streamMockState.stop).not.toHaveBeenCalled();
  unmount();
});
function requestPath(input: RequestInfo | URL) {
  const url =
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.href
        : input.url;
  return new URL(url, "http://localhost").pathname;
}

function failActiveRecoveredStream() {
  streamMockState.options?.onError?.(
    new Error("disconnected"),
    ACTIVE_RUN_META,
  );
}

beforeEach(() => {
  rs.useFakeTimers({
    toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"],
  });
  window.sessionStorage.clear();
  apiMockState.listRuns.mockReset();
  apiMockState.cancel.mockReset();
  apiMockState.cancel.mockResolvedValue(undefined);
  apiMockState.listRuns.mockResolvedValue([ACTIVE_RUN]);
  apiMockState.inputsActiveRunId = null;
  streamMockState.isLoading = false;
  streamMockState.joinStream.mockReset();
  streamMockState.joinStream.mockResolvedValue(undefined);
  streamMockState.stop.mockReset();
  streamMockState.stop.mockResolvedValue(undefined);
  streamMockState.options = undefined;
  streamMockState.optionThreadIds = [];
  toastMockState.error.mockReset();
  rs.stubGlobal(
    "fetch",
    rs.fn(async (input: RequestInfo | URL) => {
      const path = requestPath(input);
      const body =
        path === "/api/features"
          ? { run_inputs: true }
          : path === "/api/threads/thread-1/inputs"
            ? { items: [], active_run_id: apiMockState.inputsActiveRunId }
            : { data: [], has_more: false, next_before_seq: null };
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
});

test("reports a terminal run error when its stream error event was missed", async () => {
  apiMockState.listRuns.mockResolvedValue([
    {
      run_id: "run-step-limit",
      status: "error",
      error:
        "The run stopped at its step limit (recursion_limit=1000) before finishing.",
    } as unknown as Run,
  ]);

  const { unmount } = renderThread();

  await flushFrames();
  expect(toastMockState.error).toHaveBeenCalledWith(
    "The run stopped at its step limit (recursion_limit=1000) before finishing.",
  );
  unmount();
});

afterEach(() => {
  rs.useRealTimers();
  rs.unstubAllGlobals();
});

test("one stop cancels a streaming run and prevents stale data from rejoining it", async () => {
  streamMockState.isLoading = true;
  const { result, rerender, unmount } = renderThread();
  await flushFrames();
  await act(async () => {
    await result.current.thread.stop();
  });
  expect(apiMockState.cancel).toHaveBeenCalledWith("thread-1", "run-active");
  streamMockState.isLoading = false;
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  expect(streamMockState.joinStream).not.toHaveBeenCalled();
  unmount();
});

test("joins the newest active run when a reopened tab has no reconnect pointer", async () => {
  const { unmount } = renderThread();
  await flushFrames();

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
    "run-active",
  );

  unmount();
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
});

test("releases the local recovered stream without cancelling the run when leaving the chat", async () => {
  streamMockState.stop.mockImplementation(async () => {
    expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
  });
  const { unmount } = renderThread();
  await flushFrames();

  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");
  expect(streamMockState.stop).not.toHaveBeenCalled();

  unmount();

  expect(streamMockState.stop).toHaveBeenCalledTimes(1);
  expect(apiMockState.cancel).not.toHaveBeenCalled();
});

test("releases the previous local stream when switching between active chats", async () => {
  apiMockState.listRuns.mockImplementation(async (threadId?: string) => [
    {
      run_id: `run-${threadId}`,
      status: "running",
      thread_id: threadId,
    } as Run,
  ]);
  const { rerender, unmount } = renderThread("thread-1");
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenLastCalledWith("run-thread-1");

  rerender({ activeThreadId: "thread-2" });
  await flushFrames();

  expect(streamMockState.stop).toHaveBeenCalledTimes(1);
  expect(streamMockState.stop).toHaveBeenCalledWith("thread-1");
  expect(streamMockState.joinStream).toHaveBeenLastCalledWith("run-thread-2");
  expect(apiMockState.cancel).not.toHaveBeenCalled();
  unmount();
});

test("switches the SDK to the routed chat without an intermediate stale thread", async () => {
  const { rerender, unmount } = renderThread("thread-1");
  await flushFrames();
  streamMockState.optionThreadIds = [];

  rerender({ activeThreadId: "thread-2" });

  expect(streamMockState.optionThreadIds).not.toContain("thread-1");
  expect(streamMockState.optionThreadIds.at(-1)).toBe("thread-2");
  unmount();
});

test("never cancels the destination run while releasing the previous chat", async () => {
  streamMockState.stop.mockImplementation(async (threadId?: string) => {
    if (!threadId) return;
    const runId = window.sessionStorage.getItem(`lg:stream:${threadId}`);
    if (runId) await apiMockState.cancel(threadId, runId);
  });
  const { rerender, unmount } = renderThread("thread-1");
  await flushFrames();
  window.sessionStorage.setItem("lg:stream:thread-2", "run-destination");

  rerender({ activeThreadId: "thread-2" });
  await flushFrames();

  expect(streamMockState.stop).toHaveBeenCalledWith("thread-1");
  expect(apiMockState.cancel).not.toHaveBeenCalled();
  unmount();
});

test("leaves a matching reconnect pointer to the SDK without joining twice", async () => {
  window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
  const { unmount } = renderThread();
  await flushFrames();

  expect(streamMockState.joinStream).not.toHaveBeenCalled();
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
    "run-active",
  );

  unmount();
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
    "run-active",
  );
  expect(streamMockState.stop).not.toHaveBeenCalled();
  expect(apiMockState.cancel).not.toHaveBeenCalled();
});

test("takes over a failed same-tab reconnect with bounded recovery", async () => {
  window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
  const { unmount } = renderThread();
  await flushFrames();
  expect(streamMockState.joinStream).not.toHaveBeenCalled();

  // The SDK keeps its pointer when its single reconnect fails.
  act(() => failActiveRecoveredStream());
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
    "run-active",
  );

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(1_000);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(2);

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(2_000);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);

  unmount();
});

test("recovers a same-tab reconnect that failed before the runs read", async () => {
  let resolveRuns!: (runs: Run[]) => void;
  apiMockState.listRuns.mockImplementation(
    () =>
      new Promise<Run[]>((resolve) => {
        resolveRuns = resolve;
      }),
  );
  window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
  const { unmount } = renderThread();
  await flushFrames();

  act(() => failActiveRecoveredStream());
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
  expect(streamMockState.joinStream).not.toHaveBeenCalled();

  act(() => resolveRuns([ACTIVE_RUN]));
  await flushFrames();

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");
  unmount();
});

test.each(["success", "error", "timeout", "interrupted"])(
  "does not rejoin a released same-tab reconnect whose run ended with %s",
  async (status) => {
    let resolveRuns!: (runs: Run[]) => void;
    apiMockState.listRuns.mockImplementation(
      () =>
        new Promise<Run[]>((resolve) => {
          resolveRuns = resolve;
        }),
    );
    window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
    const { unmount } = renderThread();
    await flushFrames();

    // This hook never streamed the run, so completedRunIdsRef cannot guard
    // it; only the server-reported status keeps recovery from rejoining.
    act(() => failActiveRecoveredStream());
    act(() => resolveRuns([{ ...ACTIVE_RUN, status } as Run]));
    await flushFrames();
    await act(async () => {
      await rs.advanceTimersByTimeAsync(10_000);
    });

    expect(streamMockState.joinStream).not.toHaveBeenCalled();
    expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
    unmount();
  },
);

test("leaves a failed submitted run to the submit flow", async () => {
  apiMockState.listRuns.mockResolvedValue([]);
  const { queryClient, unmount } = renderThread();
  await flushFrames();

  act(() => {
    window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
    streamMockState.options?.onCreated?.(ACTIVE_RUN_META);
  });
  act(() => {
    queryClient.setQueryData(["thread", "thread-1"], [ACTIVE_RUN]);
  });
  await flushFrames();
  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });

  expect(streamMockState.joinStream).not.toHaveBeenCalled();
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
    "run-active",
  );
  unmount();
});

test.each([
  ["has no run metadata", undefined],
  [
    "belongs to another thread",
    { thread_id: "thread-2", run_id: "run-active" },
  ],
  ["belongs to another run", { thread_id: "thread-1", run_id: "run-other" }],
])(
  "keeps the recovered-run pointer when an error %s",
  async (_caseName, run) => {
    const { unmount } = renderThread();
    await flushFrames();
    expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);

    act(() =>
      streamMockState.options?.onError?.(new Error("history failed"), run),
    );
    expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe(
      "run-active",
    );

    await act(async () => {
      await rs.advanceTimersByTimeAsync(10_000);
    });
    expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);

    unmount();
  },
);

test("retries a failed recovered stream twice with bounded backoff", async () => {
  const { unmount } = renderThread();
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(999);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  await act(async () => {
    await rs.advanceTimersByTimeAsync(1);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(2);

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(1_999);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(2);
  await act(async () => {
    await rs.advanceTimersByTimeAsync(1);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);

  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);

  unmount();
});

test("does not retry after the recovered run finishes", async () => {
  const { unmount } = renderThread();
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);

  act(() =>
    streamMockState.options?.onFinish?.({
      values: { artifacts: [], messages: [], title: "Done" },
    }),
  );
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  unmount();
});

test("cancels a pending retry when the recovered stream unmounts", async () => {
  const { unmount } = renderThread();
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);

  act(() => failActiveRecoveredStream());
  unmount();
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
});

test("clears the old retry when the active run changes", async () => {
  const { queryClient, unmount } = renderThread();
  await flushFrames();
  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");

  act(() => failActiveRecoveredStream());
  const nextRuns = [{ ...ACTIVE_RUN, run_id: "run-next", status: "pending" }];
  apiMockState.listRuns.mockResolvedValue(nextRuns as Run[]);
  act(() => {
    queryClient.setQueryData(["thread", "thread-1"], nextRuns);
  });
  await flushFrames();
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(2);
  expect(streamMockState.joinStream).toHaveBeenLastCalledWith("run-next");
  expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBe("run-next");
  unmount();
});

test.each(["submitted", "same-tab reconnect"])(
  "does not rejoin a finished %s run while the runs cache is stale",
  async (kind) => {
    if (kind === "same-tab reconnect") {
      window.sessionStorage.setItem("lg:stream:thread-1", "run-active");
    }
    streamMockState.isLoading = true;
    const { rerender, unmount } = renderThread();
    await flushFrames();
    expect(streamMockState.joinStream).not.toHaveBeenCalled();

    // The SDK removes its pointer before onFinish. Keep the runs refetch
    // pending so the effect still sees the previous "running" snapshot.
    apiMockState.listRuns.mockImplementation(
      () =>
        new Promise(() => {
          // Keep the cached running snapshot until the hook unmounts.
        }),
    );
    act(() => {
      window.sessionStorage.removeItem("lg:stream:thread-1");
      streamMockState.options?.onFinish?.(
        { values: { artifacts: [], messages: [], title: "Done" } },
        { thread_id: "thread-1", run_id: "run-active" },
      );
      streamMockState.isLoading = false;
    });
    rerender({ activeThreadId: "thread-1" });
    await flushFrames();

    expect(streamMockState.joinStream).not.toHaveBeenCalled();
    expect(window.sessionStorage.getItem("lg:stream:thread-1")).toBeNull();
    unmount();
  },
);

test("does not rejoin a finished run discovered by a delayed initial runs read", async () => {
  let resolveRuns!: (runs: Run[]) => void;
  apiMockState.listRuns.mockImplementation(
    () =>
      new Promise<Run[]>((resolve) => {
        resolveRuns = resolve;
      }),
  );
  streamMockState.isLoading = true;
  const { rerender, unmount } = renderThread();
  await flushFrames();

  act(() => {
    streamMockState.options?.onFinish?.(
      { values: { artifacts: [], messages: [], title: "Done" } },
      { thread_id: "thread-1", run_id: "run-active" },
    );
    streamMockState.isLoading = false;
    resolveRuns([ACTIVE_RUN]);
  });
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();

  expect(streamMockState.joinStream).not.toHaveBeenCalled();
  unmount();
});

test("still recovers a different active run after an earlier run finishes", async () => {
  streamMockState.isLoading = true;
  const { queryClient, rerender, unmount } = renderThread();
  await flushFrames();

  apiMockState.listRuns.mockImplementation(
    () =>
      new Promise(() => {
        // Keep the cached running snapshot until the hook unmounts.
      }),
  );
  act(() => {
    streamMockState.options?.onFinish?.(
      { values: { artifacts: [], messages: [], title: "Done" } },
      { thread_id: "thread-1", run_id: "run-active" },
    );
    streamMockState.isLoading = false;
  });
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  expect(streamMockState.joinStream).not.toHaveBeenCalled();

  act(() => {
    queryClient.setQueryData(
      ["thread", "thread-1"],
      [{ ...ACTIVE_RUN, run_id: "run-next", status: "pending" }],
    );
  });
  await flushFrames();

  expect(streamMockState.joinStream).toHaveBeenCalledTimes(1);
  expect(streamMockState.joinStream).toHaveBeenCalledWith("run-next");
  unmount();
});

test("exposes the active run's server start until that run finishes", async () => {
  apiMockState.listRuns.mockResolvedValue([
    { ...ACTIVE_RUN, created_at: "2026-11-04T08:00:00.250000+00:00" },
  ]);
  const { result, rerender, unmount } = renderThread();
  await flushFrames();

  expect(result.current.activeRunStartedAt).toBe(
    Date.UTC(2026, 10, 4, 8, 0, 0, 250),
  );

  // The cached runs list can still say "running" after the stream finishes.
  apiMockState.listRuns.mockImplementation(() => new Promise(() => undefined));
  act(() => {
    streamMockState.options?.onFinish?.(
      { values: { artifacts: [], messages: [], title: "Done" } },
      ACTIVE_RUN_META,
    );
  });
  rerender({ activeThreadId: "thread-1" });

  expect(result.current.activeRunStartedAt).toBeNull();
  unmount();
});

function historyReads() {
  return rs
    .mocked(fetch)
    .mock.calls.filter(([input]) =>
      requestPath(input).startsWith("/api/threads/thread-1/messages"),
    ).length;
}

async function exhaustActiveRunRecovery() {
  await flushFrames();
  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(1_000);
  });
  act(() => failActiveRecoveredStream());
  await act(async () => {
    await rs.advanceTimersByTimeAsync(2_000);
  });
  act(() => failActiveRecoveredStream());
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);
}

test("settles a run that finishes after recovery gives up", async () => {
  apiMockState.inputsActiveRunId = "run-active";
  const { result, unmount } = renderThread("thread-1", "account-1");
  await exhaustActiveRunRecovery();
  await flushFrames();
  expect(result.current.thread.isLoading).toBe(true);

  // The run keeps going on the server: keep watching it, without a 4th join.
  const runsReads = apiMockState.listRuns.mock.calls.length;
  await act(async () => {
    await rs.advanceTimersByTimeAsync(4_000);
  });
  expect(apiMockState.listRuns.mock.calls.length).toBe(runsReads + 2);
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);
  expect(result.current.thread.isLoading).toBe(true);

  apiMockState.listRuns.mockResolvedValue([
    { ...ACTIVE_RUN, status: "success" },
  ]);
  apiMockState.inputsActiveRunId = null;
  const historyBefore = historyReads();
  await act(async () => {
    await rs.advanceTimersByTimeAsync(2_000);
  });
  await flushFrames();

  expect(result.current.activeRunId).toBeUndefined();
  expect(result.current.thread.isLoading).toBe(false);
  // No onFinish arrives for this run, so the end refreshes the thread instead.
  expect(historyReads()).toBeGreaterThan(historyBefore);

  const settledReads = apiMockState.listRuns.mock.calls.length;
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(apiMockState.listRuns.mock.calls.length).toBe(settledReads);
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);
  unmount();
});

test.each([
  { inputsAfterEnd: null, case: "drops it" },
  // A lagging or failed inputs refetch: the runs read alone must end the run.
  { inputsAfterEnd: "run-active", case: "still reports it" },
])(
  "settles a run known only from the inputs read when that read $case",
  async ({ inputsAfterEnd }) => {
    // The first runs read fails, so only the inputs read knows the run.
    apiMockState.listRuns.mockRejectedValue(new Error("offline"));
    apiMockState.inputsActiveRunId = "run-active";
    const { result, unmount } = renderThread("thread-1", "account-1");
    // Recovery joins once the features and inputs reads resolve.
    await act(async () => {
      await rs.advanceTimersByTimeAsync(100);
    });
    expect(streamMockState.joinStream).toHaveBeenCalledWith("run-active");
    await exhaustActiveRunRecovery();
    await flushFrames();
    expect(result.current.thread.isLoading).toBe(true);

    // Still offline: keep watching the run, without a 4th join.
    const runsReads = apiMockState.listRuns.mock.calls.length;
    await act(async () => {
      await rs.advanceTimersByTimeAsync(4_000);
    });
    expect(apiMockState.listRuns.mock.calls.length).toBe(runsReads + 2);
    expect(result.current.thread.isLoading).toBe(true);

    // The connection recovers after the run ended. The cached inputs read still
    // reports the run, so the runs read must end it.
    apiMockState.listRuns.mockResolvedValue([
      { ...ACTIVE_RUN, status: "success" },
    ]);
    apiMockState.inputsActiveRunId = inputsAfterEnd;
    const historyBefore = historyReads();
    await act(async () => {
      await rs.advanceTimersByTimeAsync(2_000);
    });
    await flushFrames();

    expect(result.current.activeRunId).toBeUndefined();
    expect(result.current.thread.isLoading).toBe(false);
    expect(historyReads()).toBeGreaterThan(historyBefore);

    const settledReads = apiMockState.listRuns.mock.calls.length;
    await act(async () => {
      await rs.advanceTimersByTimeAsync(10_000);
    });
    expect(apiMockState.listRuns.mock.calls.length).toBe(settledReads);
    expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);
    unmount();
  },
);

test("keeps a watched run ended when a later runs read lags behind", async () => {
  const { result, unmount } = renderThread("thread-1", "account-1");
  await exhaustActiveRunRecovery();
  await flushFrames();
  expect(result.current.thread.isLoading).toBe(true);

  // The poll sees the end. The refetch that the end triggers comes from a
  // read that still says "running".
  apiMockState.listRuns
    .mockResolvedValueOnce([{ ...ACTIVE_RUN, status: "success" }])
    .mockResolvedValue([ACTIVE_RUN]);
  const runsReads = apiMockState.listRuns.mock.calls.length;
  await act(async () => {
    await rs.advanceTimersByTimeAsync(2_000);
  });
  await flushFrames();
  expect(apiMockState.listRuns.mock.calls.length).toBeGreaterThan(
    runsReads + 1,
  );

  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(streamMockState.joinStream).toHaveBeenCalledTimes(3);
  expect(result.current.thread.isLoading).toBe(false);
  unmount();
});

test("polls runs only while no stream follows the active run", async () => {
  // The SDK's own reconnect is streaming the run.
  streamMockState.isLoading = true;
  const { rerender, unmount } = renderThread();
  await flushFrames();
  const runsReads = apiMockState.listRuns.mock.calls.length;
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(apiMockState.listRuns.mock.calls.length).toBe(runsReads);

  streamMockState.isLoading = false;
  rerender({ activeThreadId: "thread-1" });
  await flushFrames();
  await act(async () => {
    await rs.advanceTimersByTimeAsync(2_000);
  });
  expect(apiMockState.listRuns.mock.calls.length).toBe(runsReads + 1);

  // A stream follows the run again: stop polling, and do not treat it as an end.
  const historyBefore = historyReads();
  streamMockState.isLoading = true;
  rerender({ activeThreadId: "thread-1" });
  await act(async () => {
    await rs.advanceTimersByTimeAsync(10_000);
  });
  expect(apiMockState.listRuns.mock.calls.length).toBe(runsReads + 1);
  expect(historyReads()).toBe(historyBefore);
  unmount();
});
