import type { Message } from "@langchain/langgraph-sdk";
import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import * as inlineReferenceUtils from "@/components/workspace/mentions/inline-references";
import {
  editedSkillMetadata,
  legacySkillTitle,
  prepareSkillMessage,
} from "@/components/workspace/mentions/message-skills";
import { MessageListItem } from "@/components/workspace/messages/message-list-item";
import type { BackgroundTask } from "@/core/background-tasks";
import { I18nContext } from "@/core/i18n/context";
import { enUS } from "@/core/i18n/locales/en-US";
import { zhCN } from "@/core/i18n/locales/zh-CN";
import * as messageUtils from "@/core/messages/utils";

let mockedMcpTasksEnabled = true;
let mockedBackgroundTasks: BackgroundTask[] = [];

rs.mock("@/core/features", () => ({
  useMcpTasksEnabled: () => ({ enabled: mockedMcpTasksEnabled }),
}));

rs.mock("@/core/background-tasks", () => ({
  backgroundTasksQueryKey: (threadId: string) => ["background-tasks", threadId],
  isActiveBackgroundTask: (task: BackgroundTask) =>
    task.status === "submitted" ||
    task.status === "working" ||
    task.status === "input_required",
  useBackgroundTasks: () => ({
    data: mockedBackgroundTasks,
    isPending: false,
    isFetching: false,
  }),
}));

rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: [
      {
        name: "early-tech-weekly",
        display_name: "早期科技项目投资周报",
        enabled: true,
      },
    ],
  }),
}));

// The unit under test is the row's copy-data memo, not message rendering.
// Stubbing the markdown pipeline also removes its first-render suspension:
// when a settled body suspends, React restarts the render attempt and
// legitimately re-runs useMemo factories, which would make call counts
// depend on microtask timing instead of the memo's own deps.
rs.mock("@/components/workspace/messages/markdown-content", () => ({
  MarkdownContent: () => null,
}));

rs.mock("@/components/workspace/changes", () => ({
  WorkspaceChangeBadge: () => <div data-testid="workspace-change-badge" />,
}));

// Count calls to the copy-data derivation itself. The render path reads the
// message content for the body (markdown, reasoning, tasks), so content
// getters cannot distinguish rendering reads from copy derivation — the spy
// on the derived entry point can.
const copyDataCalls = rs.spyOn(messageUtils, "getMessageCopyData");
const richCopyCalls = rs
  .spyOn(inlineReferenceUtils, "writeReferenceTextToClipboard")
  .mockResolvedValue(true);

function makeMessage(type: "human" | "ai"): Message {
  return {
    id: `${type}-1`,
    type,
    content: "copy me",
  } as unknown as Message;
}

function withI18n(ui: React.ReactElement) {
  return (
    <I18nContext.Provider
      value={{ locale: "en-US", setLocale: () => undefined, t: enUS }}
    >
      {ui}
    </I18nContext.Provider>
  );
}

function renderRow(
  message: Message,
  {
    showCopyButton,
    isLoading = false,
  }: { showCopyButton: boolean; isLoading?: boolean },
) {
  return render(
    withI18n(
      <MessageListItem
        message={message}
        threadId="thread-1"
        showCopyButton={showCopyButton}
        isLoading={isLoading}
      />,
    ),
  );
}

afterEach(cleanup);
afterEach(() => {
  copyDataCalls.mockClear();
  richCopyCalls.mockClear();
});

describe("MessageListItem skill-reference copy", () => {
  it("copies a sent skill mention as reference-rich clipboard text", async () => {
    const message = {
      id: "human-skill-reference",
      type: "human",
      content: "@早期科技项目投资周报 帮我生成一级市场融资看板",
      additional_kwargs: {
        skill_references: ["early-tech-weekly"],
      },
    } as unknown as Message;

    const { container } = renderRow(message, { showCopyButton: true });
    expect(
      container.querySelector(".cecemate-reference-chip")?.textContent,
    ).toBe("早期科技项目投资周报");
    expect(container.textContent).not.toContain("@早期科技项目投资周报");
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: enUS.clipboard.copyToClipboard }),
      );
    });

    expect(richCopyCalls).toHaveBeenCalledExactlyOnceWith(
      `${inlineReferenceUtils.referenceToken(
        "skill",
        "early-tech-weekly",
        "早期科技项目投资周报",
      )} 帮我生成一级市场融资看板`,
    );
  });

  it("restores multiple inline chips, keeps typed @text and copies them in order", async () => {
    const first = inlineReferenceUtils.referenceToken("skill", "a", "行业报告");
    const second = inlineReferenceUtils.referenceToken(
      "skill",
      "b",
      "数据分析",
    );
    const draft = `${first} 请联系 @行业报告 并用 ${second} 分析`;
    const prepared = prepareSkillMessage(
      draft,
      inlineReferenceUtils.inlineReferences(draft),
    );
    expect(prepared.text).toBe("请联系 @行业报告 并用 分析");
    const { container } = renderRow(
      {
        ...makeMessage("human"),
        content: prepared.text,
        additional_kwargs: prepared.metadata,
      } as Message,
      { showCopyButton: true },
    );
    const chips = container.querySelectorAll(".cecemate-reference-chip");
    expect(Array.from(chips, (chip) => chip.textContent)).toEqual([
      "行业报告",
      "数据分析",
    ]);
    expect(container.textContent).toContain("请联系 @行业报告 并用 ");
    expect(
      container.querySelector(".cecemate-reference-chip button"),
    ).toBeNull();
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: enUS.clipboard.copyToClipboard }),
      );
    });
    expect(richCopyCalls).toHaveBeenCalledExactlyOnceWith(draft);
    expect(
      editedSkillMetadata(
        {
          ...makeMessage("human"),
          content: prepared.text,
          additional_kwargs: prepared.metadata,
        } as Message,
        "改写的问题",
      ),
    ).toMatchObject({
      skill_references: ["a", "b"],
      skill_mentions: [
        { id: "a", offset: 0 },
        { id: "b", offset: 0 },
      ],
    });
  });

  it("does not repeat a skill-only fallback label or convert ordinary text into a chip", () => {
    const token = inlineReferenceUtils.referenceToken("skill", "a", "行业报告");
    const prepared = prepareSkillMessage(
      token,
      inlineReferenceUtils.inlineReferences(token),
    );
    const { container } = renderRow(
      {
        ...makeMessage("human"),
        content: prepared.text,
        additional_kwargs: prepared.metadata,
      } as Message,
      { showCopyButton: false },
    );
    expect(container.textContent).toBe("行业报告");
    const plain = renderRow(
      { ...makeMessage("human"), content: "@行业报告 请分析" } as Message,
      { showCopyButton: false },
    );
    expect(
      plain.container.querySelector(".cecemate-reference-chip"),
    ).toBeNull();
    expect(plain.container.textContent).toBe("@行业报告 请分析");
  });

  it("shortens a legacy prompt title only when it matches a selected skill and the first question", () => {
    const content = "@research 分析 @同事 发来的文件";
    const message = {
      ...makeMessage("human"),
      content,
      additional_kwargs: { skill_references: ["research"] },
    } as Message;
    expect(legacySkillTitle(content, message, [])).toBe(
      "分析 @同事 发来的文件",
    );
    expect(legacySkillTitle("@research 自定义标题", message, [])).toBe(
      "@research 自定义标题",
    );
    expect(
      legacySkillTitle(
        content,
        { ...message, additional_kwargs: {} } as Message,
        [],
      ),
    ).toBe(content);
  });
});

describe("MessageListItem edit shortcuts during IME composition", () => {
  function openEditor() {
    const onEditAndRegenerate = rs.fn(async () => true);
    const view = render(
      withI18n(
        <MessageListItem
          message={makeMessage("human")}
          threadId="thread-1"
          canEdit
          onEditAndRegenerate={onEditAndRegenerate}
        />,
      ),
    );
    fireEvent.click(
      view.getByRole("button", { name: enUS.common.editAndRerun }),
    );
    const editor = view.getByRole("textbox");
    fireEvent.change(editor, { target: { value: "unfinished draft" } });
    return { view, editor, onEditAndRegenerate };
  }

  it.each([
    { key: "Escape", isComposing: true },
    { key: "Escape", keyCode: 229 },
    { key: "Enter", ctrlKey: true, isComposing: true },
    { key: "Enter", ctrlKey: true, keyCode: 229 },
    { key: "Enter", metaKey: true, isComposing: true },
    { key: "Enter", metaKey: true, keyCode: 229 },
  ])("leaves the draft and composing key untouched: %j", async (event) => {
    const { view, editor, onEditAndRegenerate } = openEditor();
    await act(async () => {
      expect(fireEvent.keyDown(editor, event)).toBe(true);
    });
    expect(view.getByRole("textbox")).toBe(editor);
    expect(view.getByDisplayValue("unfinished draft")).toBe(editor);
    expect(onEditAndRegenerate).not.toHaveBeenCalled();
  });

  it("still cancels with Escape outside composition", () => {
    const { view, editor, onEditAndRegenerate } = openEditor();
    fireEvent.keyDown(editor, { key: "Escape" });
    expect(view.queryByRole("textbox")).toBeNull();
    expect(onEditAndRegenerate).not.toHaveBeenCalled();
  });

  it.each([{ ctrlKey: true }, { metaKey: true }])(
    "still submits with modified Enter outside composition: %j",
    async (modifier) => {
      const { view, editor, onEditAndRegenerate } = openEditor();
      await act(async () => {
        fireEvent.keyDown(editor, { key: "Enter", ...modifier });
      });
      expect(onEditAndRegenerate).toHaveBeenCalledExactlyOnceWith(
        "unfinished draft",
      );
      expect(view.queryByRole("textbox")).toBeNull();
    },
  );

  it("submits only the original text of an unchanged image-bearing turn", async () => {
    const onEditAndRegenerate = rs.fn(async () => true);
    const imageUrl = "data:image/png;base64,YQ==";
    const message = {
      ...makeMessage("human"),
      content: [
        {
          type: "text-plain",
          mime_type: "text/plain",
          text: "attachment body",
        },
        {
          type: "text",
          text: "<current_uploads>example</current_uploads> compare",
        },
        { type: "image_url", image_url: { url: imageUrl } },
        { type: "input_text", text: "these images\n" },
      ],
    } as unknown as Message;
    expect(messageUtils.getMessageCopyData(message)).toBe(
      `compare\n![image](${imageUrl})`,
    );
    const view = render(
      withI18n(
        <MessageListItem
          message={message}
          threadId="thread-1"
          canEdit
          onEditAndRegenerate={onEditAndRegenerate}
        />,
      ),
    );
    fireEvent.click(
      view.getByRole("button", { name: enUS.common.editAndRerun }),
    );
    expect((view.getByRole("textbox") as HTMLTextAreaElement).value).toBe(
      "<current_uploads>example</current_uploads> compare\nthese images\n",
    );
    const submitButton = view.getByRole("button", {
      name: enUS.common.updateAndRerun,
    }) as HTMLButtonElement;
    expect(submitButton.disabled).toBe(false);
    await act(async () => {
      fireEvent.click(submitButton);
    });
    expect(onEditAndRegenerate).toHaveBeenCalledExactlyOnceWith(
      "<current_uploads>example</current_uploads> compare\nthese images",
    );
    expect(view.queryByRole("textbox")).toBeNull();
  });

  it("keeps Update and rerun disabled for a whitespace-only draft", async () => {
    const { view, editor, onEditAndRegenerate } = openEditor();
    fireEvent.change(editor, { target: { value: "  \n\t  " } });
    const submitButton = view.getByRole("button", {
      name: enUS.common.updateAndRerun,
    }) as HTMLButtonElement;
    expect(submitButton.disabled).toBe(true);
    await act(async () => {
      fireEvent.keyDown(editor, { key: "Enter", ctrlKey: true });
    });
    expect(onEditAndRegenerate).not.toHaveBeenCalled();
  });
});

describe("MessageListItem copy-data derivation guard", () => {
  it("derives no copy data for an assistant row that never renders the toolbar", () => {
    const message = makeMessage("ai");

    const view = renderRow(message, { showCopyButton: false });
    expect(copyDataCalls).toHaveBeenCalledTimes(0);

    // The sole call site passes showCopyButton only for non-assistant rows;
    // the memo must stay gated so settled assistant rows skip the derivation
    // entirely (the pre-memo call sat behind the same toolbar guard).
    view.rerender(
      withI18n(
        <MessageListItem
          message={message}
          threadId="thread-1"
          showCopyButton={false}
          isLoading={false}
        />,
      ),
    );
    expect(copyDataCalls).toHaveBeenCalledTimes(0);
  });

  it("derives a human row's copy data once and reuses it across re-renders", () => {
    const message = makeMessage("human");

    const view = renderRow(message, { showCopyButton: true });
    expect(copyDataCalls).toHaveBeenCalledTimes(1);

    view.rerender(
      withI18n(
        <MessageListItem
          message={message}
          threadId="thread-1"
          showCopyButton={true}
          isLoading={false}
        />,
      ),
    );
    expect(copyDataCalls).toHaveBeenCalledTimes(1);
  });

  it("skips copy data while the toolbar is hidden during loading", () => {
    const message = makeMessage("human");

    renderRow(message, { showCopyButton: true, isLoading: true });

    expect(copyDataCalls).toHaveBeenCalledTimes(0);
  });
});

describe("MessageListItem workspace changes", () => {
  it("does not append a workspace-change summary to an assistant response", () => {
    render(
      withI18n(
        <MessageListItem
          message={makeMessage("ai")}
          threadId="thread-1"
          runId="run-1"
          showWorkspaceChanges
        />,
      ),
    );

    expect(screen.queryByTestId("workspace-change-badge")).toBeNull();
  });
});

describe("MessageListItem conversation reference chip", () => {
  it.each([
    ["en-US", enUS, "Untitled"],
    ["zh-CN", zhCN, "未命名"],
  ] as const)(
    "names an untitled referenced chat in the UI language (%s)",
    (locale, t, expected) => {
      const message = {
        id: "human-ref",
        type: "human",
        content: "compare these",
        additional_kwargs: {
          conversation_references: [{ thread_id: "thread-2", title: "" }],
        },
      } as unknown as Message;
      const view = render(
        <I18nContext.Provider value={{ locale, setLocale: () => undefined, t }}>
          <MessageListItem
            message={message}
            threadId="thread-1"
            showCopyButton={false}
            isLoading={false}
          />
        </I18nContext.Provider>,
      );
      const chips = view.getByTestId("message-conversation-references");
      expect(chips.textContent).toBe(expected);
    },
  );
});

describe("MessageListItem edit lock while a goal is set", () => {
  function renderHumanRow(
    flags: { canEdit?: boolean; editLockedByGoal?: boolean },
    locale: "en-US" | "zh-CN" = "en-US",
  ) {
    return render(
      <I18nContext.Provider
        value={{
          locale,
          setLocale: () => undefined,
          t: locale === "en-US" ? enUS : zhCN,
        }}
      >
        <MessageListItem
          message={makeMessage("human")}
          threadId="thread-1"
          showCopyButton
          onEditAndRegenerate={async () => true}
          {...flags}
        />
      </I18nContext.Provider>,
    );
  }

  it("shows a locked pencil that explains itself and opens no editor", async () => {
    const view = renderHumanRow({ editLockedByGoal: true });
    const pencil = screen.getByRole("button", { name: "Edit and rerun" });
    expect(pencil.getAttribute("aria-disabled")).toBe("true");
    // Only the icon is dimmed, so the keyboard focus ring keeps full contrast.
    expect(pencil.className.split(" ")).not.toContain(
      "aria-disabled:opacity-50",
    );
    expect(pencil.querySelector("svg")?.getAttribute("class")).toContain(
      "opacity-50",
    );
    const description = document.getElementById(
      pencil.getAttribute("aria-describedby")!,
    );
    expect(description?.textContent).toBe(
      "Editing is off while a goal is set. Run /goal clear to edit.",
    );

    fireEvent.click(pencil);
    expect(view.container.querySelector("textarea")).toBeNull();

    // The tooltip opens on keyboard focus, and the toolbar shows while focus
    // is inside it, so the locked pencil is visible to keyboard users.
    await act(async () => {
      pencil.focus();
    });
    expect(
      (await screen.findAllByText(enUS.inputBox.goalBar.editLocked)).length,
    ).toBeGreaterThan(1);
    expect(screen.getByTestId("message-toolbar").className).toContain(
      "focus-within:opacity-100",
    );
  });

  it("explains the lock in zh-CN", () => {
    renderHumanRow({ editLockedByGoal: true }, "zh-CN");
    const pencil = screen.getByRole("button", { name: "编辑并重新运行" });
    expect(
      document.getElementById(pencil.getAttribute("aria-describedby")!)
        ?.textContent,
    ).toBe("设置了目标时不能编辑，先运行 /goal clear 清除目标。");
  });

  it("keeps the normal pencil when edit is allowed", () => {
    const view = renderHumanRow({ canEdit: true });
    const pencil = screen.getByRole("button", { name: "Edit and rerun" });
    expect(pencil.hasAttribute("aria-disabled")).toBe(false);
    fireEvent.click(pencil);
    expect(view.container.querySelector("textarea")).not.toBeNull();
  });

  it("renders no pencil when neither flag is set", () => {
    renderHumanRow({});
    expect(screen.queryByRole("button", { name: "Edit and rerun" })).toBeNull();
  });
});

describe("MessageListItem background task submission shimmer", () => {
  afterEach(() => {
    mockedMcpTasksEnabled = true;
    mockedBackgroundTasks = [];
  });

  function renderWithQueryClient(message: Message) {
    const queryClient = new QueryClient();
    return render(
      <QueryClientProvider client={queryClient}>
        {withI18n(
          <MessageListItem
            message={message}
            threadId="thread-1"
            showCopyButton={false}
          />,
        )}
      </QueryClientProvider>,
    );
  }

  it("renders shimmer while the submitted background task is active", () => {
    mockedBackgroundTasks = [
      {
        task_id: "task-123",
        task_name: "weekly-financing-collection",
        status: "working",
        created_at: "2026-12-10T08:00:00Z",
        updated_at: "2026-12-10T08:00:05Z",
        error: null,
        tracking_degraded: false,
        cancel_requested: false,
      },
    ];
    const message = {
      id: "ai-bg-1",
      type: "ai",
      content: "已提交后台取数任务。取数完成后会在当前会话继续处理。",
      additional_kwargs: {
        background_task_submission: {
          task_id: "task-123",
          task_name: "weekly-financing-collection",
        },
      },
    } as unknown as Message;

    renderWithQueryClient(message);

    const shimmer = screen.getByTestId("background-task-submission-shimmer");
    expect(shimmer.textContent).toBe(
      "已提交后台取数任务。取数完成后会在当前会话继续处理。",
    );
  });

  it("stops shimmering once the submitted background task finishes", () => {
    mockedBackgroundTasks = [
      {
        task_id: "task-123",
        task_name: "weekly-financing-collection",
        status: "completed",
        created_at: "2026-12-10T08:00:00Z",
        updated_at: "2026-12-10T08:01:00Z",
        error: null,
        tracking_degraded: false,
        cancel_requested: false,
      },
    ];
    const message = {
      id: "ai-bg-2",
      type: "ai",
      content: "已提交后台取数任务。取数完成后会在当前会话继续处理。",
      additional_kwargs: {
        background_task_submission: {
          task_id: "task-123",
          task_name: "weekly-financing-collection",
        },
      },
    } as unknown as Message;

    renderWithQueryClient(message);

    expect(
      screen.queryByTestId("background-task-submission-shimmer"),
    ).toBeNull();
  });
});
