import { afterEach, describe, expect, it, rs } from "@rstest/core";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import { Welcome, WelcomeExamples } from "@/components/workspace/welcome";
import { DEFAULT_LOCALE } from "@/core/i18n";
import { I18nProvider } from "@/core/i18n/context";
import { useFeaturedSkills } from "@/core/skills/hooks";

rs.mock("@/core/skills/hooks", () => ({ useFeaturedSkills: rs.fn() }));

rs.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

function mockFeaturedSkills(count: number, description = "") {
  rs.mocked(useFeaturedSkills).mockReturnValue({
    featuredSkills: Array.from({ length: count }, (_, index) => ({
      name: index === 1 ? "商机清单" : `Skill ${index}`,
      skill_name: `skill-${index}`,
      prompt:
        index === 1
          ? "上海人工智能产业有哪些重点企业？主要分布在哪些园区？"
          : `Prompt ${index}`,
      badge_icon_path: "",
      background_image_path: "",
      description,
      hover_video_path: "",
    })),
    isLoading: false,
    error: null,
  });
}

afterEach(() => {
  cleanup();
  rs.restoreAllMocks();
});

describe("Welcome", () => {
  it("starts the selected example task without navigation for three cards", async () => {
    mockFeaturedSkills(3);
    rs.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(null, { status: 404 }),
    );
    const start = rs.fn(async () => undefined);
    render(
      <I18nProvider initialLocale={DEFAULT_LOCALE}>
        <Welcome />
        <WelcomeExamples onStartTask={start} />
      </I18nProvider>,
    );

    expect(screen.getByRole("heading", { name: /CeCeMate/ })).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(3);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /商机清单/ }));
    });
    expect(start).toHaveBeenCalledWith(
      "上海人工智能产业有哪些重点企业？主要分布在哪些园区？",
    );
  });

  it("only shows a tooltip when the featured description exceeds two lines", async () => {
    const description = "监测国内科技领域早期项目，追踪融资动态。".repeat(5);
    mockFeaturedSkills(1, description);
    const start = rs.fn();
    render(<WelcomeExamples onStartTask={start} />);

    const trigger = screen.getByText(description);
    rs.spyOn(trigger, "clientHeight", "get").mockReturnValue(40);
    const height = rs.spyOn(trigger, "scrollHeight", "get").mockReturnValue(40);
    await act(async () => {
      fireEvent.pointerMove(trigger, { pointerType: "mouse" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(screen.queryByRole("tooltip")).toBeNull();

    fireEvent.pointerLeave(trigger, { pointerType: "mouse" });
    height.mockReturnValue(60);
    fireEvent.pointerMove(trigger, { pointerType: "mouse" });
    expect((await screen.findByRole("tooltip")).textContent).toBe(description);
    expect(start).not.toHaveBeenCalled();
  });

  it("moves one skill per click and disables navigation at each end", async () => {
    mockFeaturedSkills(5);
    // Happy DOM has no layout. Give Embla the same geometry as the desktop grid.
    rs.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(
      function (this: HTMLElement) {
        return this.classList.contains("home-examples-slide") ? 290 : 870;
      },
    );
    rs.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(
      function (this: HTMLElement) {
        return this.parentElement
          ? Array.from(this.parentElement.children).indexOf(this) * 290
          : 0;
      },
    );
    const start = rs.fn();
    const { container } = render(
      <>
        <style>{".home-examples-slide { margin-right: 0px; }"}</style>
        <WelcomeExamples onStartTask={start} />
      </>,
    );
    const visible = () =>
      Array.from(
        container.querySelectorAll(".home-examples-slide:not([inert]) strong"),
        (node) => node.textContent,
      );
    const next = screen.getByRole("button", { name: "下一个热门技能" });
    const prev = screen.getByRole("button", { name: "上一个热门技能" });
    expect(prev.hasAttribute("disabled")).toBe(true);
    expect(next.hasAttribute("disabled")).toBe(false);
    fireEvent.click(prev);
    expect(visible()).toEqual(["Skill 0", "商机清单", "Skill 2"]);
    fireEvent.click(next);
    expect(visible()).toEqual(["商机清单", "Skill 2", "Skill 3"]);
    expect(prev.hasAttribute("disabled")).toBe(false);
    expect(next.hasAttribute("disabled")).toBe(false);
    fireEvent.click(next);
    expect(prev.hasAttribute("disabled")).toBe(false);
    expect(next.hasAttribute("disabled")).toBe(true);
    fireEvent.click(next);
    expect(visible()).toEqual(["Skill 2", "Skill 3", "Skill 4"]);
    fireEvent.click(prev);
    expect(next.hasAttribute("disabled")).toBe(false);
    expect(visible()).toEqual(["商机清单", "Skill 2", "Skill 3"]);
    expect(start).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Skill 3" }));
    });
    expect(start).toHaveBeenCalledWith(
      "@[Skill%203](ref:skill:skill-3) Prompt 3",
    );
  });
});
