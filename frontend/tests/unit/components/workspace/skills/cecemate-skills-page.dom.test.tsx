import { afterEach, expect, rs, test } from "@rstest/core";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";

import { SidebarProvider } from "@/components/ui/sidebar";
import { CeceMateSkillsPage } from "@/components/workspace/skills/cecemate-skills-page";
import { ArtifactDraftsProvider } from "@/core/artifacts/draft-context";

const refetch = rs.fn();
rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn() }),
  usePathname: () => "/workspace/skills",
}));
rs.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: null }),
}));
rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: [
      {
        name: "deep-research",
        catalog_category: "general_tool",
        display_name: "深度研究",
        description: "Research across sources",
        category: "public",
        license: "MIT",
        enabled: true,
        editable: false,
      },
      {
        name: "risk-report",
        catalog_category: "business_scenario",
        display_name: "风险报告",
        description: "Monitor risk",
        category: "public",
        enabled: true,
        editable: false,
      },
      {
        name: "private-analysis",
        description: "Internal analysis",
        category: "custom",
        license: "Proprietary",
        enabled: false,
        editable: false,
      },
    ],
    isLoading: false,
    error: null,
    refetch,
  }),
}));

afterEach(cleanup);

test("renders real skills as a Chinese read-only catalog", () => {
  render(
    <ArtifactDraftsProvider>
      <SidebarProvider>
        <CeceMateSkillsPage />
      </SidebarProvider>
    </ArtifactDraftsProvider>,
  );

  expect(screen.getByRole("heading", { name: "技能" })).toBeDefined();
  expect(screen.queryByText("private-analysis")).toBeNull();
  expect(screen.getByText("深度研究")).toBeDefined();
  fireEvent.click(screen.getByText("深度研究"));
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /风险报告/ }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("风险报告")).toBeDefined();

  for (const label of ["上传", "安装", "编辑", "删除", "启用", "停用"]) {
    expect(screen.queryByRole("button", { name: label })).toBeNull();
  }
});
