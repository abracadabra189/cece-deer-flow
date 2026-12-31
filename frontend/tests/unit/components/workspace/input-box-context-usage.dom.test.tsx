import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";

import { PromptInputProvider } from "@/components/ai-elements/prompt-input";
import { InputBox } from "@/components/workspace/input-box";
import { ThreadContext } from "@/components/workspace/messages/context";
import { RunTokenUsageIndicator } from "@/components/workspace/run-token-usage-indicator";
import { AuthProvider } from "@/core/auth/AuthProvider";
import { I18nProvider } from "@/core/i18n/context";
import type { ContextUsageBreakdown } from "@/core/threads/token-usage";

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn(), refresh: rs.fn() }),
  usePathname: () => "/workspace",
  useSearchParams: () => new URLSearchParams(),
}));

rs.mock("@/core/models/hooks", () => ({
  useModels: () => ({
    models: [
      {
        name: "model-1",
        model: "model-1",
        display_name: "Model 1",
        context_window: 4000,
      },
    ],
    tokenUsageEnabled: true,
    isLoading: false,
    isFetching: false,
    error: null,
    refetch: rs.fn(),
  }),
}));

const BREAKDOWN: ContextUsageBreakdown = {
  totalTokens: 1000,
  percentage: 25,
  remainingTokens: 3000,
  systemPromptTokens: 100,
  builtinToolsTokens: 200,
  mcpToolsTokens: 50,
  skillBodyTokens: 25,
  memoryTokens: 30,
  taskStateTokens: 40,
  otherInjectionTokens: 5,
  conversationTokens: 500,
  toolResultTokens: 50,
  modelName: "model-1",
  contextWindow: 4000,
  capturedAt: "2026-11-13T00:00:00Z",
};

afterEach(() => {
  cleanup();
});

function renderComposer({
  contextUsageEnabled,
  contextUsageBreakdown = null,
  onContextUsageOpen,
}: {
  contextUsageEnabled: boolean;
  contextUsageBreakdown?: ContextUsageBreakdown | null;
  onContextUsageOpen?: () => void;
}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const tree: ReactNode = (
    <I18nProvider initialLocale="en-US">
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
                status="ready"
                context={{ mode: "flash" } as never}
                onSubmit={rs.fn()}
                contextUsageEnabled={contextUsageEnabled}
                contextUsageBreakdown={contextUsageBreakdown}
                onContextUsageOpen={onContextUsageOpen}
              />
            </PromptInputProvider>
          </ThreadContext.Provider>
        </AuthProvider>
      </QueryClientProvider>
    </I18nProvider>
  );
  return render(tree);
}

describe("InputBox context usage ring", () => {
  it("hides the ring when context usage is disabled", () => {
    renderComposer({ contextUsageEnabled: false });

    expect(screen.queryByTestId("context-usage-ring")).toBeNull();
  });

  it("renders the ring and forwards opening the popover", () => {
    const onContextUsageOpen = rs.fn();
    renderComposer({
      contextUsageEnabled: true,
      contextUsageBreakdown: BREAKDOWN,
      onContextUsageOpen,
    });

    fireEvent.click(screen.getByTestId("context-usage-ring"));

    expect(onContextUsageOpen).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("context-usage-popover")).toBeTruthy();
  });
});

describe("CeCeMate token usage header", () => {
  afterEach(() => {
    rs.unstubAllGlobals();
  });

  const message = {
    type: "ai" as const,
    id: "reply",
    content: "result",
    usage_metadata: { input_tokens: 100, output_tokens: 20, total_tokens: 120 },
  };
  const settled = {
    inputTokens: 780_000,
    outputTokens: 100_000,
    totalTokens: 880_000,
  };
  function renderUsage(
    running: boolean,
    threadUsage: typeof settled | null = settled,
  ) {
    return render(
      <QueryClientProvider client={new QueryClient()}>
        <RunTokenUsageIndicator
          budgetTokens={5_000_000}
          threadUsage={threadUsage}
          messages={[message]}
          pendingMessages={running ? [message] : []}
          ownerId="user-1"
          threadId="thread-1"
          enabled
          running={running}
        />
      </QueryClientProvider>,
    );
  }

  it("uses the live session total once and fetches the independent run budget only on demand", async () => {
    const fetchUsage = rs.fn(async (url: string) => {
      if (url.endsWith("/token-usage?include_active=true")) {
        return Response.json({
          thread_id: "thread-1",
          total_input_tokens: 1_060_000,
          total_output_tokens: 140_000,
          total_tokens: 1_200_000,
        });
      }
      return Response.json({
        data: [
          {
            run_id: "r1",
            thread_id: "thread-1",
            status: "running",
            total_input_tokens: 230_000,
            total_output_tokens: 40_000,
            total_tokens: 320_000,
            subagent_tokens: 50_000,
          },
        ],
      });
    });
    rs.stubGlobal("fetch", fetchUsage);
    renderUsage(true);
    const indicator = await screen.findByRole("button", {
      name: /会话累计 120万 Token/,
    });
    expect(indicator.textContent).not.toContain("500万");
    expect(
      fetchUsage.mock.calls.some(([url]) => url.includes("/runs/page")),
    ).toBe(false);
    fireEvent.click(indicator);
    expect(await screen.findByText("6.4%")).toBeTruthy();
    expect(screen.getByText("1,200,000")).toBeTruthy();
    expect(screen.getByText("已使用 32万 / 500万")).toBeTruthy();
    expect(screen.getByText("106万")).toBeTruthy();
  });

  it("adds pending usage only when live counters are unavailable", async () => {
    rs.stubGlobal("fetch", async () =>
      Response.json({
        thread_id: "thread-1",
        active_usage_tracked: false,
        total_tokens: 99,
      }),
    );
    renderUsage(true, { inputTokens: 200, outputTokens: 50, totalTokens: 250 });
    expect(
      await screen.findByRole("button", { name: /会话累计 370 Token/ }),
    ).toBeTruthy();
  });

  it("keeps the header accessible without run history and falls back to message usage", async () => {
    rs.stubGlobal("fetch", async () => Response.json({ data: [] }));
    renderUsage(false, null);
    const indicator = screen.getByRole("button", {
      name: /会话累计 120 Token/,
    });
    fireEvent.click(indicator);
    expect(await screen.findByText("暂无本轮用量")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });
});
