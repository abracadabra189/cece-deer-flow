import { afterEach, describe, expect, rs, test } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";

const nav = rs.hoisted(() => ({ activeThreadId: null as string | null }));

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn(), refresh: rs.fn() }),
  usePathname: () =>
    nav.activeThreadId
      ? `/workspace/chats/${nav.activeThreadId}`
      : "/workspace/chats",
  useSearchParams: () => new URLSearchParams(),
  useParams: () =>
    nav.activeThreadId ? { thread_id: nav.activeThreadId } : {},
}));

import { SidebarProvider } from "@/components/ui/sidebar";
import { RecentChatList } from "@/components/workspace/recent-chat-list";
import { ThreadDeleteDialogProvider } from "@/components/workspace/thread-delete-dialog";
import { AuthProvider } from "@/core/auth/AuthProvider";
import type { User } from "@/core/auth/types";
import type { Locale } from "@/core/i18n";
import { I18nProvider } from "@/core/i18n/context";
import {
  INFINITE_THREADS_QUERY_KEY_PREFIX,
  type InfiniteThreadsData,
} from "@/core/threads/hooks";
import type { AgentThread } from "@/core/threads/types";

import { expectNoRawIdentifiers } from "../../helpers/readable";

const RUN_THREAD = "83d5133d-f8aa-4095-9bba-2aca03f8f61c";
const FEISHU_THREAD = "4b0f3c55-0c1e-4f0a-9d7e-5f1f8f0b6e21";
const GITHUB_THREAD = "f7f4a0c2-6a43-4c55-b6a8-1bb2b8e2d3a9";
const OWN_THREAD = "c04264b7-891e-451a-92af-8c084e1eed55";

function thread(
  id: string,
  title: string,
  metadata: Record<string, unknown>,
  unread: boolean,
): AgentThread {
  return {
    thread_id: id,
    created_at: "2026-10-05T12:00:00Z",
    updated_at: "2026-10-05T12:22:04Z",
    metadata,
    status: "idle",
    values: { title },
    unread,
  } as unknown as AgentThread;
}

const THREADS: AgentThread[] = [
  thread(
    RUN_THREAD,
    "Release checklist reminder · 10-05 20:21",
    { deerflow_origin: { kind: "schedule" }, scheduled_task_id: "task-1" },
    true,
  ),
  thread(
    FEISHU_THREAD,
    "Weekly numbers",
    { channel_source: { type: "im_channel", provider: "feishu" } },
    true,
  ),
  thread(
    GITHUB_THREAD,
    "Review the docs PR",
    {
      deerflow_origin: { kind: "github", provider: "github" },
      channel_source: { type: "im_channel", provider: "github" },
    },
    false,
  ),
  thread(OWN_THREAD, "Every weekday at 9am, check the release", {}, false),
];

const clients: QueryClient[] = [];

function renderList(
  locale: Locale,
  activeThreadId: string | null = null,
  home = false,
  threads = THREADS,
  sidebarRunStatus = true,
) {
  nav.activeThreadId = activeThreadId;
  document.cookie = `locale=${locale}; path=/`;
  // Cached thread pages never go stale, so the list renders them without a
  // backend.
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  clients.push(queryClient);
  queryClient.setQueryData(["features", "thread_activity"], {
    available: true,
    sidebarRunStatus,
  });
  queryClient.setQueryData<InfiniteThreadsData>(
    [...INFINITE_THREADS_QUERY_KEY_PREFIX, { archived: false }],
    {
      pages: [{ threads, hiddenCount: 0, hasMore: false }],
      pageParams: [0],
    },
  );
  const user = {
    id: "user-1",
    email: "user@example.test",
    system_role: "user",
  } as User;
  return render(
    <I18nProvider initialLocale={locale}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider initialUser={user}>
          <SidebarProvider>
            <ThreadDeleteDialogProvider>
              <RecentChatList home={home} />
            </ThreadDeleteDialogProvider>
          </SidebarProvider>
        </AuthProvider>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

function rowLink(threadId: string): HTMLElement {
  const link = document.querySelector<HTMLElement>(
    `a[href="/workspace/chats/${threadId}"]`,
  );
  expect(link).not.toBeNull();
  return link!;
}

afterEach(() => {
  cleanup();
  rs.unstubAllGlobals();
  nav.activeThreadId = null;
  document.cookie = "locale=; max-age=0; path=/";
  clients.splice(0).forEach((client) => client.clear());
});

describe("RecentChatList origin markers and unread state", () => {
  test("an unread scheduled run shows the clock, its title and the dot", async () => {
    renderList("en-US");
    const link = await screen.findByRole("link", {
      name: "Scheduled run, Release checklist reminder · 10-05 20:21, unread",
    });
    expect(link.getAttribute("data-unread")).toBe("true");
    expect(
      within(link).getByRole("img", { name: "Scheduled run" }),
    ).not.toBeNull();
    const dot = within(link).getByTestId("thread-unread-dot");
    expect(dot.textContent).toBe("Unread");
    expect(dot.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  test("an IM thread shows its provider icon, chip and dot; a read thread has no dot", async () => {
    renderList("en-US");
    const feishu = await screen.findByRole("link", {
      name: "From Feishu, Weekly numbers, unread",
    });
    expect(
      within(feishu).getByRole("img", { name: "From Feishu" }),
    ).not.toBeNull();
    // The provider chip: localized name, "From …" tooltip.
    expect(
      within(feishu).getByText("Feishu").parentElement?.getAttribute("title"),
    ).toBe("From Feishu");
    expect(within(feishu).queryByTestId("thread-unread-dot")).not.toBeNull();

    const github = rowLink(GITHUB_THREAD);
    expect(
      within(github).getByRole("img", { name: "From GitHub" }),
    ).not.toBeNull();
    expect(within(github).queryByTestId("thread-unread-dot")).toBeNull();
    expect(github.getAttribute("aria-label")).toBeNull();

    const own = rowLink(OWN_THREAD);
    expect(within(own).queryByTestId("thread-origin-icon")).toBeNull();
    expect(within(own).queryByTestId("thread-unread-dot")).toBeNull();
  });

  test("the open thread never shows the dot, even while it is unread", async () => {
    renderList("en-US", RUN_THREAD);
    await screen.findByRole("link", {
      name: "From Feishu, Weekly numbers, unread",
    });
    const active = rowLink(RUN_THREAD);
    expect(active.getAttribute("data-active")).toBe("true");
    expect(within(active).queryByTestId("thread-unread-dot")).toBeNull();
    expect(active.getAttribute("aria-label")).toBeNull();
    expect(active.getAttribute("data-unread")).toBeNull();
    // The marker stays: it says who created the thread, not whether it is read.
    expect(
      within(active).getByRole("img", { name: "Scheduled run" }),
    ).not.toBeNull();
  });

  test("zh-CN labels read naturally", async () => {
    renderList("zh-CN");
    const run = await screen.findByRole("link", {
      name: "定时运行，Release checklist reminder · 10-05 20:21，未读",
    });
    expect(within(run).getByRole("img", { name: "定时运行" })).not.toBeNull();
    expect(within(run).getByTestId("thread-unread-dot").textContent).toBe(
      "未读",
    );
    const feishu = screen.getByRole("link", {
      name: "来自飞书，Weekly numbers，未读",
    });
    expect(
      within(feishu).getByRole("img", { name: "来自飞书" }),
    ).not.toBeNull();
    expect(
      within(feishu).getByText("飞书").parentElement?.getAttribute("title"),
    ).toBe("来自飞书");
    expect(
      within(rowLink(GITHUB_THREAD)).getByRole("img", { name: "来自 GitHub" }),
    ).not.toBeNull();
  });

  test("the list shows no raw identifiers", async () => {
    const { container } = renderList("en-US");
    await screen.findByRole("link", {
      name: "From Feishu, Weekly numbers, unread",
    });
    expectNoRawIdentifiers(container);
    expect(container.textContent).not.toContain("feishu");
    expect(container.textContent).not.toContain("channel");
  });
});

test("the home search replaces its heading, filters recent tasks and closes on Escape", async () => {
  renderList("zh-CN", null, true);
  await screen.findByRole("button", { name: "最近任务 (4)" });
  fireEvent.click(screen.getByRole("button", { name: "搜索任务" }));
  const field = screen.getByRole("searchbox", { name: "搜索任务" });
  fireEvent.change(field, { target: { value: "weekly" } });
  expect(screen.getAllByRole("link")).toHaveLength(1);
  expect(rowLink(FEISHU_THREAD)).toBeTruthy();
  fireEvent.keyDown(field, { key: "Escape" });
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(screen.getAllByRole("link")).toHaveLength(4);
});

test("pinned and recent titles scroll at the same speed and adapt to sidebar width", () => {
  renderList("zh-CN", null, true, [
    thread("pinned", "置顶标题", { deerflow_pinned: true }, false),
    thread("recent", "最近任务标题", {}, false),
  ]);
  let measure: () => void;
  const disconnect = rs.fn();
  rs.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        measure = callback;
      }
      observe = rs.fn();
      disconnect = disconnect;
    },
  );
  for (const [id, width] of [
    ["pinned", 280],
    ["recent", 440],
  ] as const) {
    const link = rowLink(id);
    const title = link.querySelector<HTMLElement>(".home-task-title")!;
    const bounds = rs.spyOn(title, "getBoundingClientRect");
    bounds.mockReturnValue(new DOMRect(0, 0, 200, 20));
    rs.spyOn(title.firstElementChild!, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, width, 20),
    );
    fireEvent.mouseEnter(link.closest("li")!);
    measure!();
    expect(title.style.getPropertyValue("--title-scroll-duration")).toBe(
      id === "pinned" ? "2s" : "6s",
    );
    bounds.mockReturnValue(new DOMRect(0, 0, 480, 20));
    measure!();
    expect(title.style.getPropertyValue("--title-scroll-duration")).toBe("0s");
    fireEvent.mouseLeave(link.closest("li")!);
  }
  expect(disconnect).toHaveBeenCalledTimes(2);
});

test("home rows show running and error markers, leaving idle and interrupted rows clear", async () => {
  const statuses = ["busy", "interrupted", "error", "idle"] as const;
  renderList(
    "zh-CN",
    null,
    true,
    statuses.map((status, index) => ({
      ...thread(String(index), status, {}, true),
      status,
    })),
  );
  expect(
    await within(rowLink("2")).findByRole("img", { name: "出错" }),
  ).toBeTruthy();
  const spinner = within(rowLink("0")).getByRole("img", { name: "运行中" });
  expect(spinner.classList.contains("motion-safe:animate-spin")).toBe(true);
  for (const index of ["1", "3"]) {
    expect(within(rowLink(index)).queryByRole("img")).toBeNull();
  }
});

test("home pinned and recent tasks show active runs even with idle thread snapshots", () => {
  renderList("zh-CN", null, true, [
    {
      ...thread("a", "置顶", { deerflow_pinned: true }, false),
      execution_status: "running",
    },
    { ...thread("b", "最近", {}, false), execution_status: "queued" },
    { ...thread("c", "完成", {}, false), execution_status: "completed" },
  ]);
  expect(
    within(rowLink("a")).getByRole("img", { name: "运行中" }),
  ).toBeTruthy();
  expect(
    within(rowLink("b")).getByRole("img", { name: "排队中" }),
  ).toBeTruthy();
  expect(within(rowLink("c")).queryByRole("img")).toBeNull();
});

test("waiting and failed executions take precedence over coarse thread state", () => {
  renderList("zh-CN", null, true, [
    {
      ...thread("a", "paused", {}, false),
      status: "busy",
      execution_status: "waiting",
    },
    { ...thread("b", "failed", {}, true), execution_status: "failed" },
    { ...thread("c", "done", {}, true), execution_status: "completed" },
  ]);
  expect(
    within(rowLink("a")).getByRole("img", { name: "等待回复" }),
  ).toBeTruthy();
  expect(within(rowLink("b")).getByRole("img", { name: "出错" })).toBeTruthy();
  expect(
    within(rowLink("c")).getByRole("img", { name: "已完成" }),
  ).toBeTruthy();
});

test("disabled sidebar markers stay hidden for busy threads and stale execution data", () => {
  renderList(
    "zh-CN",
    null,
    true,
    [
      {
        ...thread("a", "busy", {}, false),
        status: "busy",
        execution_status: "running",
      },
    ],
    false,
  );
  expect(within(rowLink("a")).queryByRole("img")).toBeNull();
});
