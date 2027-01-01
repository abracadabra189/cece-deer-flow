import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { PromptInputProvider } from "@/components/ai-elements/prompt-input";
import { InputBox } from "@/components/workspace/input-box";
import { ThreadContext } from "@/components/workspace/messages/context";
import { AuthProvider } from "@/core/auth/AuthProvider";
import { DEFAULT_LOCALE } from "@/core/i18n";
import { I18nProvider } from "@/core/i18n/context";
import {
  buildComposerDraftKey,
  writeComposerDraft,
} from "@/core/threads/composer-draft";
import { useRunTokenUsage } from "@/core/threads/use-run-token-usage";

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn(), refresh: rs.fn() }),
  usePathname: () => "/workspace",
  useSearchParams: () => new URLSearchParams(),
}));

// The composer's model selector is irrelevant to stop gating; keep the
// react-query + network machinery out of the way entirely.
rs.mock("@/core/models/hooks", () => ({
  useModels: () => ({
    models: [],
    tokenUsageEnabled: false,
    isLoading: false,
    isFetching: false,
    error: null,
    refetch: rs.fn(),
  }),
}));

// Draft hydration waits for the skill catalog even with no selected skill.
rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: [],
    isLoading: false,
    error: null,
    refetch: rs.fn(),
  }),
}));

function getSubmitButton(container: HTMLElement): HTMLButtonElement {
  const button = container.querySelector('button[type="submit"]');
  if (!(button instanceof HTMLButtonElement)) {
    throw new Error("submit button not rendered");
  }
  return button;
}

function renderComposer({
  canStopStreaming,
  onStop,
  onBusySubmit,
  canCreateRuns,
}: {
  canStopStreaming?: boolean;
  onStop: () => void;
  onBusySubmit?: (
    text: string,
    mode: "queue" | "steer",
    files: File[],
  ) => Promise<unknown>;
  canCreateRuns?: boolean;
}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const tree = (onStopProp: () => void): ReactNode => (
    <I18nProvider initialLocale={DEFAULT_LOCALE}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider
          initialUser={{
            id: "user-1",
            email: "user@example.test",
            system_role: "user",
            needs_setup: false,
            oauth_provider: null,
          }}
        >
          <ThreadContext.Provider
            value={{ thread: { messages: [] } as never, isMock: true }}
          >
            <PromptInputProvider>
              <InputBox
                threadId="thread-1"
                status="streaming"
                context={{ mode: "flash" } as never}
                onStop={onStopProp}
                canStopStreaming={canStopStreaming}
                canCreateRuns={canCreateRuns}
                onBusySubmit={onBusySubmit}
              />
            </PromptInputProvider>
          </ThreadContext.Provider>
        </AuthProvider>
      </QueryClientProvider>
    </I18nProvider>
  );
  return render(tree(onStop));
}

afterEach(() => {
  rs.restoreAllMocks();
  cleanup();
  window.sessionStorage.clear();
});

describe("InputBox stop gating (runs:cancel)", () => {
  it("blocks a saved unfinished template from being queued during a run", async () => {
    const text = "Research []";
    writeComposerDraft(
      window.sessionStorage,
      buildComposerDraftKey({ userId: "user-1", threadId: "thread-1" }),
      {
        text,
        skillName: null,
        suggestionPlaceholder: { start: 9, end: 11, text: "[]" },
      },
    );
    const warn = rs.spyOn(toast, "warning");
    const onBusySubmit = rs.fn().mockResolvedValue({});
    renderComposer({ onStop: rs.fn(), onBusySubmit });
    const input = screen.getByRole<HTMLTextAreaElement>("textbox");
    await waitFor(() => expect(input.value).toBe(text));
    const send = screen.getByRole("button", { name: "Send update" });

    fireEvent.click(send);
    await waitFor(() =>
      expect(warn).toHaveBeenCalledWith(
        "Replace the suggestion placeholder before sending.",
      ),
    );
    expect(onBusySubmit).not.toHaveBeenCalled();
    expect(input.value).toBe(text);

    const manualText = '请保留原始 JSON {"data":[]}';
    fireEvent.change(input, { target: { value: manualText } });
    fireEvent.click(send);
    await waitFor(() =>
      expect(onBusySubmit).toHaveBeenCalledWith(manualText, "queue", []),
    );
  });

  it("queues a file-only draft and keeps the file if the send fails", async () => {
    rs.spyOn(URL, "createObjectURL").mockReturnValue("blob:attachment");
    rs.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const onBusySubmit = rs
      .fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({});
    const { container } = renderComposer({ onStop: rs.fn(), onBusySubmit });
    const file = new File(["test"], "screenshot.png", { type: "image/png" });
    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: [file] },
    });

    const send = screen.getByRole("button", { name: "Send update" });
    expect(send).toHaveProperty("disabled", false);
    fireEvent.click(send);
    await waitFor(() =>
      expect(onBusySubmit).toHaveBeenNthCalledWith(1, "", "queue", [file]),
    );
    await waitFor(() => expect(send).toHaveProperty("disabled", false));
    expect(
      screen.getByRole("button", { name: "Remove attachment: screenshot.png" }),
    ).toBeTruthy();

    fireEvent.click(send);
    await waitFor(() =>
      expect(onBusySubmit).toHaveBeenNthCalledWith(2, "", "queue", [file]),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", {
          name: "Remove attachment: screenshot.png",
        }),
      ).toBeNull(),
    );
  });
  it("keeps Stop available while allowing a text-only update during streaming", async () => {
    const onStop = rs.fn();
    const onBusySubmit = rs.fn();
    renderComposer({ onStop, onBusySubmit });
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "Include 2025" } });
    fireEvent.click(screen.getByRole("button", { name: "Send update" }));
    await waitFor(() =>
      expect(onBusySubmit).toHaveBeenCalledWith("Include 2025", "queue", []),
    );
    fireEvent.click(screen.getByRole("button", { name: "Stop current task" }));
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(onBusySubmit).toHaveBeenCalledTimes(1);
    expect((input as HTMLTextAreaElement).value).toBe("");
  });

  it("does not expose input controls when creating Runs is denied", () => {
    renderComposer({
      onStop: rs.fn(),
      onBusySubmit: rs.fn(),
      canCreateRuns: false,
    });
    expect(screen.queryByRole("button", { name: "Send update" })).toBeNull();
  });

  it("does not show a queue-or-steer selector while the active run cannot accept input", () => {
    renderComposer({ onStop: rs.fn() });

    expect(
      screen.queryByRole("button", { name: "Send while working" }),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: "Send update" })).toBeNull();
  });

  it("disables the stop affordance for a denied role and never fires onStop", () => {
    const onStop = rs.fn();
    const { container } = renderComposer({ canStopStreaming: false, onStop });

    const submit = getSubmitButton(container);
    expect(submit.disabled).toBe(true);

    fireEvent.click(submit);
    expect(onStop).not.toHaveBeenCalled();
  });

  it("explains the permission boundary on the disabled affordance", () => {
    const { container } = renderComposer({
      canStopStreaming: false,
      onStop: rs.fn(),
    });

    const submit = getSubmitButton(container);
    expect(submit.getAttribute("aria-label")).toContain("not permitted");
    expect(submit.title).toContain("not permitted");
  });

  it("keeps stop enabled for an unresolved permission list (default)", () => {
    const onStop = rs.fn();
    renderComposer({ onStop });

    const stop = screen.getByRole<HTMLButtonElement>("button", {
      name: "Stop current task",
    });
    expect(stop.disabled).toBe(false);

    fireEvent.click(stop);
    expect(onStop).toHaveBeenCalledTimes(1);
  });
});

describe("composer run token usage lifecycle", () => {
  const record = (
    runId: string,
    threadId = "thread-1",
    status = "success",
    tokens = 123,
  ) => ({
    run_id: runId,
    thread_id: threadId,
    status,
    total_input_tokens: tokens,
    total_output_tokens: 0,
    total_tokens: tokens,
  });
  function setup(
    initial: {
      threadId: string;
      ownerId: string;
      running: boolean;
      enabled: boolean;
      submissionKey?: number;
    } = {
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
    },
  ) {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const hook = renderHook(
      (props: typeof initial) => useRunTokenUsage(props),
      {
        initialProps: initial,
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      },
    );
    return { ...hook, client };
  }

  it("clears the previous turn on submit and retains a new terminal run", async () => {
    let run = record("old");
    const fetchMock = rs
      .spyOn(globalThis, "fetch")
      .mockImplementation(
        async () => new Response(JSON.stringify({ data: [run] })),
      );
    const hook = setup();
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("old"));
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
      submissionKey: 1,
    });
    expect(hook.result.current.run).toBeNull();
    expect(hook.result.current.starting).toBe(true);
    run = record("new", "thread-1", "running", 345);
    await hook.client.invalidateQueries({
      queryKey: ["composer-run-token-usage"],
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(345),
    );
    run = record("new", "thread-1", "success", 456);
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
      submissionKey: 1,
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(456),
    );
    expect(fetchMock.mock.calls[0]?.[0]).toContain("/runs/page?limit=1");
    hook.unmount();
    hook.client.clear();
  });

  it("cancels obsolete thread reads and never borrows another thread or owner totals", async () => {
    let firstSignal: AbortSignal | null = null;
    let finishFirst!: (response: Response) => void;
    rs.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const path =
        typeof url === "string" ? url : url instanceof URL ? url.href : url.url;
      if (path.includes("thread-1")) {
        firstSignal = init?.signal ?? null;
        return new Promise<Response>((resolve) => {
          finishFirst = resolve;
        });
      }
      return new Response(
        JSON.stringify({ data: [record("second", "thread-2")] }),
      );
    });
    const hook = setup();
    await waitFor(() => expect(firstSignal).not.toBeNull());
    hook.rerender({
      threadId: "thread-2",
      ownerId: "user-2",
      running: false,
      enabled: true,
    });
    expect(hook.result.current.run).toBeUndefined();
    expect(firstSignal!.aborted).toBe(true);
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("second"));
    finishFirst(new Response(JSON.stringify({ data: [record("late")] })));
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("second"));
    hook.unmount();
    hook.client.clear();
  });

  it("restores an active run when stream recovery starts after the run read", async () => {
    rs.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({ data: [record("active", "thread-1", "running")] }),
        ),
    );
    const hook = setup();
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("active"));
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
    });
    expect(hook.result.current.run?.run_id).toBe("active");
    hook.unmount();
    hook.client.clear();
  });

  it("polls active runs every three seconds and stops after terminal settlement", async () => {
    let run = record("active", "thread-1", "running");
    const fetchMock = rs
      .spyOn(globalThis, "fetch")
      .mockImplementation(
        async () => new Response(JSON.stringify({ data: [run] })),
      );
    const hook = setup({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
    });
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("active"));
    const initialCalls = fetchMock.mock.calls.length;
    run = record("active", "thread-1", "running", 789);
    await waitFor(
      () => expect(hook.result.current.run?.total_tokens).toBe(789),
      { timeout: 4500 },
    );
    expect(fetchMock.mock.calls.length).toBeGreaterThan(initialCalls);
    run = record("active", "thread-1", "error", 900);
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(900),
    );
    await new Promise((resolve) => setTimeout(resolve, 3500));
    const settledCalls = fetchMock.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 3500));
    expect(fetchMock.mock.calls.length).toBe(settledCalls);
    expect(hook.result.current.run?.total_tokens).toBe(900);
    hook.unmount();
    hook.client.clear();
  }, 15000);

  it("clears even cached active usage immediately when the composer submits a new turn", async () => {
    rs.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            data: [record("stale-active", "thread-1", "running")],
          }),
        ),
    );
    const hook = setup();
    await waitFor(() =>
      expect(hook.result.current.run?.run_id).toBe("stale-active"),
    );
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
      submissionKey: 1,
    });
    expect(hook.result.current.run).toBeNull();
    expect(hook.result.current.starting).toBe(true);
    hook.unmount();
    hook.client.clear();
  });

  it("preserves terminal counts when recovering the same run", async () => {
    rs.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ data: [record("finished")] })),
    );
    const hook = setup();
    await waitFor(() =>
      expect(hook.result.current.run?.run_id).toBe("finished"),
    );
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
    });
    expect(hook.result.current.run?.run_id).toBe("finished");
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
    });
    expect(hook.result.current.run?.total_tokens).toBe(123);
    hook.unmount();
    hook.client.clear();
  });

  it("restores prior counts after a submission was rejected before admission", async () => {
    rs.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ data: [record("prior")] })),
    );
    const hook = setup();
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("prior"));
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
      submissionKey: 1,
    });
    expect(hook.result.current.run).toBeNull();
    await waitFor(
      () => expect(hook.result.current.run?.total_tokens).toBe(123),
      { timeout: 4500 },
    );
    hook.unmount();
    hook.client.clear();
  }, 8000);

  it("retries a failed settlement read to recover final counters", async () => {
    let run = record("final", "thread-1", "running");
    let fail = false;
    rs.spyOn(globalThis, "fetch").mockImplementation(async () => {
      if (fail) throw new Error("temporary offline");
      return new Response(JSON.stringify({ data: [run] }));
    });
    const hook = setup({
      threadId: "thread-1",
      ownerId: "user-1",
      running: true,
      enabled: true,
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(123),
    );
    run = record("final", "thread-1", "success", 456);
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(456),
    );
    fail = true;
    await new Promise((resolve) => setTimeout(resolve, 3500));
    fail = false;
    run = record("final", "thread-1", "success", 789);
    await waitFor(
      () => expect(hook.result.current.run?.total_tokens).toBe(789),
      { timeout: 4500 },
    );
    hook.unmount();
    hook.client.clear();
  }, 12000);

  it("restores a rejected submission after settlement first observes the prior run still active", async () => {
    let run = record("prior", "thread-1", "running");
    rs.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ data: [run] })),
    );
    const hook = setup();
    await waitFor(() => expect(hook.result.current.run?.run_id).toBe("prior"));
    hook.rerender({
      threadId: "thread-1",
      ownerId: "user-1",
      running: false,
      enabled: true,
      submissionKey: 1,
    });
    expect(hook.result.current.run).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 3500));
    expect(hook.result.current.run).toBeNull();
    run = record("prior", "thread-1", "success", 789);
    await hook.client.invalidateQueries({
      queryKey: ["composer-run-token-usage"],
    });
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(789),
    );
    hook.unmount();
    hook.client.clear();
  }, 8000);

  it("keeps the last valid counters when a refresh fails", async () => {
    const fetchMock = rs
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ data: [record("old")] })),
      );
    const hook = setup();
    await waitFor(() =>
      expect(hook.result.current.run?.total_tokens).toBe(123),
    );
    fetchMock.mockRejectedValue(new Error("offline"));
    await hook.client.invalidateQueries({
      queryKey: ["composer-run-token-usage"],
    });
    expect(hook.result.current.run?.total_tokens).toBe(123);
    expect(hook.result.current.unavailable).toBe(false);
    hook.unmount();
    hook.client.clear();
  });
});
