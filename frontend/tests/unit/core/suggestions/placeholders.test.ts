import { describe, expect, test } from "@rstest/core";

import { findSuggestionTemplatePlaceholder } from "@/core/suggestions/placeholders";

describe("findSuggestionTemplatePlaceholder", () => {
  test("finds an empty placeholder and returns correct range", () => {
    const result = findSuggestionTemplatePlaceholder(
      "深入浅出的研究一下[]，并总结发现。",
    );
    expect(result).toEqual({ start: 9, end: 11 });
  });

  test("finds a whitespace-only placeholder", () => {
    const result = findSuggestionTemplatePlaceholder(
      "Write a blog post about [   ]",
    );
    expect(result).toEqual({ start: 24, end: 29 });
  });

  test("returns null for normal text without brackets", () => {
    expect(
      findSuggestionTemplatePlaceholder("研究一下2025年最流行的Python框架"),
    ).toBeNull();
  });

  test("returns null for text with unrelated brackets", () => {
    expect(
      findSuggestionTemplatePlaceholder("check [this link] for details"),
    ).toBeNull();
  });

  test("returns null for editable skill template defaults", () => {
    expect(
      findSuggestionTemplatePlaceholder(
        "跟踪[全国][科技赛道]的早期项目融资",
      ),
    ).toBeNull();
  });

  test("returns null for empty text", () => {
    expect(findSuggestionTemplatePlaceholder("")).toBeNull();
  });

  test("returns null when brackets contain a default value", () => {
    expect(
      findSuggestionTemplatePlaceholder("Research [Topic] deeply"),
    ).toBeNull();
    expect(findSuggestionTemplatePlaceholder("从[来源]收集数据")).toBeNull();
  });
});
