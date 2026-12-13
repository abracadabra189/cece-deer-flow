import { afterEach, expect, test, rs } from "@rstest/core";
import { cleanup, render, screen } from "@testing-library/react";

import { SidebarProvider } from "@/components/ui/sidebar";
import { WorkspaceHeader } from "@/components/workspace/workspace-container";
import { WorkspaceNavChatList } from "@/components/workspace/workspace-nav-chat-list";
import { enUS } from "@/core/i18n/locales/en-US";

rs.mock("next/navigation", () => ({
  usePathname: () => "/workspace/chats/new",
}));
rs.mock("@/core/agents", () => ({
  useAgentsApiEnabled: () => ({ enabled: false }),
}));
rs.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: { permissions: ["runs:read"] } }),
}));
rs.mock("@/core/i18n/hooks", () => ({ useI18n: () => ({ t: enUS }) }));
rs.mock("@/components/workspace/workspace-sidebar-trigger", () => ({
  WorkspaceSidebarTrigger: () => null,
}));

afterEach(cleanup);

test("disables unavailable agents and exposes the other workspace links", () => {
  render(
    <SidebarProvider>
      <WorkspaceNavChatList />
    </SidebarProvider>,
  );

  const agents = screen.getByRole("button", { name: enUS.sidebar.agents });
  expect(agents.getAttribute("aria-disabled")).toBe("true");
  expect(screen.queryByRole("link", { name: enUS.sidebar.agents })).toBeNull();

  for (const [name, href] of [
    [enUS.sidebar.scheduledTasks, "/workspace/scheduled-tasks"],
    [enUS.capabilities.title, "/workspace/capabilities"],
    [enUS.usage.title, "/workspace/usage"],
  ]) {
    expect(screen.getByRole("link", { name }).getAttribute("href")).toBe(href);
  }
});

test("does not expose the upstream GitHub link in the workspace header", () => {
  const { container } = render(<WorkspaceHeader />);

  expect(
    container.querySelector('a[href="https://github.com/bytedance/deer-flow"]'),
  ).toBeNull();
});
