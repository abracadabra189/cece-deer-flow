import { describe, expect, it } from "@rstest/core";

import type { Skill } from "@/core/skills/type";
import {
  isSkillVisible,
  skillDisplayDescription,
} from "@/core/skills/visibility";

function skill(name: string): Skill {
  return {
    name,
    description: "Description",
    category: "public",
    license: "MIT",
    enabled: true,
    editable: false,
  };
}

describe("skill catalog visibility", () => {
  it.each(["enterprise-qa", "cece-hydc-data"])(
    "hides %s from user-facing skill catalogs",
    (name) => expect(isSkillVisible(skill(name))).toBe(false),
  );

  it("keeps ordinary skills visible", () => {
    expect(isSkillVisible(skill("deep-research"))).toBe(true);
  });
});

describe("skill display description", () => {
  it("prefers the localized display description", () => {
    expect(
      skillDisplayDescription({
        description: "Original description",
        display_description: " 中文说明 ",
      }),
    ).toBe("中文说明");
  });

  it("falls back when the display description is empty", () => {
    expect(
      skillDisplayDescription({
        description: "Original description",
        display_description: "   ",
      }),
    ).toBe("Original description");
  });
});
