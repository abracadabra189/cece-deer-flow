import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

import { PromptInputProvider } from "@/components/ai-elements/prompt-input";
import { InputBox } from "@/components/workspace/input-box";
import {
  readReferenceEditor,
  referenceToken,
} from "@/components/workspace/mentions/inline-references";
import { ThreadContext } from "@/components/workspace/messages/context";
import { AuthProvider } from "@/core/auth/AuthProvider";
import { DEFAULT_LOCALE } from "@/core/i18n";
import { I18nProvider } from "@/core/i18n/context";
import { buildComposerDraftKey } from "@/core/threads/composer-draft";

const skillState = rs.hoisted(() => ({
  skills: [
    {
      name: "research",
      description: "Research a topic",
      category: "general",
      license: "MIT",
      enabled: true,
      editable: false,
    },
  ],
}));

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn(), refresh: rs.fn() }),
  usePathname: () => "/workspace",
  useSearchParams: () => new URLSearchParams(),
}));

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

rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: skillState.skills,
    isLoading: false,
    error: null,
  }),
}));

const draftKey = buildComposerDraftKey({
  userId: "user-1",
  agentName: "researcher",
  threadId: "thread-1",
});

function renderComposer({
  agentSkillsLoading,
  agentSkillNames,
  autoFocus = false,
}: {
  agentSkillsLoading: boolean;
  agentSkillNames?: string[] | null;
  autoFocus?: boolean;
}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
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
                autoFocus={autoFocus}
                threadId="thread-1"
                draftAgentName="researcher"
                agentSkillNames={agentSkillNames}
                agentSkillsLoading={agentSkillsLoading}
                context={{ mode: "flash" } as never}
              />
            </PromptInputProvider>
          </ThreadContext.Provider>
        </AuthProvider>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

afterEach(() => {
  rs.restoreAllMocks();
  window.sessionStorage.clear();
  cleanup();
});

describe("InputBox agent skill draft hydration", () => {
  it("waits for the agent scope before restoring a legacy selection as an inline reference", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    const view = renderComposer({
      agentSkillsLoading: true,
      agentSkillNames: undefined,
    });

    expect(screen.queryByRole("button", { name: "Remove skill" })).toBeNull();
    expect(window.sessionStorage.getItem(draftKey)).toContain(
      '"skillName":"research"',
    );

    view.rerender(
      <I18nProvider initialLocale={DEFAULT_LOCALE}>
        <QueryClientProvider
          client={
            new QueryClient({
              defaultOptions: {
                queries: { retry: false },
                mutations: { retry: false },
              },
            })
          }
        >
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
                  draftAgentName="researcher"
                  agentSkillNames={["research"]}
                  agentSkillsLoading={false}
                  context={{ mode: "flash" } as never}
                />
              </PromptInputProvider>
            </ThreadContext.Provider>
          </AuthProvider>
        </QueryClientProvider>
      </I18nProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
    expect(readReferenceEditor(screen.getByRole("textbox"))).toBe(
      `${referenceToken("skill", "research", "research")} topic`,
    );
  });

  it("preserves inherit semantics when an agent fetch fails", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    renderComposer({
      agentSkillsLoading: false,
      agentSkillNames: undefined,
    });

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
  });

  it("places the caret after a skill restored into an autofocus composer", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({
        version: 1,
        text: `${referenceToken("skill", "research", "research")} `,
        skillName: null,
      }),
    );

    renderComposer({
      agentSkillsLoading: false,
      agentSkillNames: ["research"],
      autoFocus: true,
    });

    await waitFor(() => {
      const editor = screen.getByRole("textbox");
      expect(document.activeElement).toBe(editor);
      expect(window.getSelection()?.anchorNode).toBe(editor.lastChild);
      expect(window.getSelection()?.anchorOffset).toBe(1);
    });
  });
});
