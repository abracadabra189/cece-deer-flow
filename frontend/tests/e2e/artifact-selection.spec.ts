import { createHash } from "node:crypto";

import { expect, test, type Page } from "@playwright/test";

import {
  handleRunStream,
  mockLangGraphAPI,
  MOCK_THREAD_ID,
  visibleRunInputMessages,
  runStreamThreadId,
} from "./utils/mock-api";

const filepath = "/mnt/user-data/outputs/selection-report.md";
const original =
  "# Quarterly report\n\nKeep the introduction.\n\nRevenue rose by 20 percent.\n\nKeep the conclusion.\n";
const revision = createHash("sha256").update(original).digest("hex");
const selected = "Revenue rose by 20 percent.";

async function setup(page: Page, source = original) {
  const api = mockLangGraphAPI(page, {
    threads: [
      {
        thread_id: MOCK_THREAD_ID,
        title: "Quarterly report",
        artifacts: [filepath],
        messages: [
          {
            type: "human",
            id: "question",
            content: "Write a quarterly report",
          },
          {
            type: "ai",
            id: "report",
            content: "",
            tool_calls: [
              {
                id: "present",
                name: "present_files",
                args: { filepaths: [filepath] },
              },
            ],
          },
          {
            type: "ai",
            id: "report-answer",
            content: "The report is ready.",
          },
        ],
      },
    ],
  });
  const writes: unknown[] = [];
  await page.route(
    `**/api/threads/${MOCK_THREAD_ID}/artifacts/mnt/user-data/outputs/selection-report.md`,
    async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { content: string };
        writes.push(body);
        source = body.content;
        return route.fulfill({
          json: {
            path: filepath,
            sha256: createHash("sha256").update(source).digest("hex"),
            size: source.length,
          },
        });
      }
      return route.fulfill({
        contentType: "text/markdown",
        headers: { ETag: `"${revision}"` },
        body: source,
      });
    },
  );
  await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
  await page.getByText("selection-report.md", { exact: true }).first().click();
  await expect(page.getByTestId("artifact-markdown-preview")).toContainText(
    "Quarterly report",
  );
  return { writes, api };
}

async function select(page: Page, text: string, occurrence = 0) {
  await page.getByTestId("artifact-markdown-preview").evaluate(
    (root, { text, occurrence }) => {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node: Node | null;
      let count = 0;
      while ((node = walker.nextNode())) {
        const start = (node.textContent ?? "").indexOf(text);
        if (start < 0 || count++ !== occurrence) continue;
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + text.length);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        node.parentElement!.dispatchEvent(
          new MouseEvent("mouseup", { bubbles: true }),
        );
        return;
      }
      throw new Error("Selection text not found");
    },
    { text, occurrence },
  );
  await expect(page.getByTestId("artifact-selection-toolbar")).toBeVisible();
}

test("artifact quotes retain the selected source line in the conversation", async ({
  page,
}, testInfo) => {
  const { writes } = await setup(page);
  await select(page, selected);
  await page.screenshot({
    path: testInfo.outputPath("artifact-selection-entry.png"),
    fullPage: true,
  });
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Add to conversation|添加到对话)$/ })
    .click();
  const composer = page.locator('[contenteditable="true"]:visible').first();
  const form = composer.locator("xpath=ancestor::form");
  await expect(form).toContainText(/selected text fragment|已选文本片段/);
  let submitted: unknown;
  await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
    submitted = route.request().postDataJSON();
    return handleRunStream(route);
  });
  await composer.fill("Explain this figure");
  await form
    .getByRole("button", { name: /^(Send|发送)$/, exact: true })
    .click();
  await expect
    .poll(() => JSON.stringify(submitted))
    .toContain(`${filepath}:L5-L5`);
  expect(JSON.stringify(submitted)).toContain(selected);
  expect(writes).toHaveLength(0);
});

test("rewriting changes only the selection after review, then uses revision-checked Save", async ({
  page,
}, testInfo) => {
  const { writes, api } = await setup(page);
  let submitted: unknown;
  await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
    submitted = route.request().postDataJSON();
    const answer = {
      type: "ai",
      id: "rewrite-answer",
      content: "Revenue increased by one fifth.",
    };
    const id = runStreamThreadId(route);
    const inputs = visibleRunInputMessages(route);
    api.upsertThread({
      ...api.getThread(id),
      thread_id: id,
      messages: [...inputs, answer],
    });
    return handleRunStream(route, {}, inputs, { responseMessage: answer });
  });
  await select(page, selected);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  const review = page.getByTestId("artifact-rewrite-review");
  await expect(review).toContainText(`${filepath}:L5-L5`);
  await expect(page.getByTestId("artifact-markdown-preview")).toBeVisible();
  await expect(review).toContainText(selected);
  await review
    .getByRole("textbox", { name: "改写要求" })
    .fill("Make the wording simpler");
  await review.getByRole("button", { name: "发送改写要求" }).click();
  await expect(review.getByLabel(/Replacement|替换内容/)).toHaveValue(
    "Revenue increased by one fifth.",
  );
  expect(JSON.stringify(submitted)).toContain("artifact_selection_edit");
  expect(JSON.stringify(submitted)).toContain(selected);
  expect(writes).toHaveLength(0);
  await expect(page.getByTestId("artifact-markdown-preview")).toContainText(
    selected,
  );
  await page.screenshot({
    path: testInfo.outputPath("artifact-rewrite-review.png"),
    fullPage: true,
  });
  await review.getByRole("button", { name: "替换原文" }).click();
  await expect(page.getByTestId("artifact-markdown-preview")).toContainText(
    "Revenue increased by one fifth.",
  );
  expect(writes).toHaveLength(0);
  await page.getByRole("button", { name: /^(Save|保存)$/ }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0]).toEqual({
    content: original.replace(selected, "Revenue increased by one fifth."),
    expected_sha256: revision,
  });
});

test("repeated paragraphs use source offsets of the selected occurrence", async ({
  page,
}) => {
  await setup(page, original + "\n" + selected + "\n");
  await select(page, selected, 1);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  await expect(page.getByTestId("artifact-rewrite-review")).toContainText(
    `${filepath}:L9-L9`,
  );
});

test("source editor selections carry exact offsets and line ranges", async ({
  page,
}) => {
  await setup(page);
  await page.getByRole("button", { name: /View source|查看原始文件/ }).click();
  const editor = page.locator(".cm-content:visible");
  await editor.click();
  await editor.press("x");
  await expect(editor).not.toContainText("x");
  await editor.press("ControlOrMeta+a");
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  await expect(page.getByTestId("artifact-rewrite-review")).toContainText(
    `${filepath}:L1-L7`,
  );
});

test("formatted text can be quoted without guessing a replacement span", async ({
  page,
}) => {
  await setup(
    page,
    original.replace(selected, "Revenue rose by **20 percent**."),
  );
  await page
    .getByTestId("artifact-markdown-preview")
    .locator("p")
    .filter({ hasText: selected })
    .evaluate((paragraph) => {
      const range = document.createRange();
      range.selectNodeContents(paragraph);
      window.getSelection()?.removeAllRanges();
      window.getSelection()?.addRange(range);
      paragraph.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    });
  const toolbar = page.getByTestId("artifact-selection-toolbar");
  await expect(
    toolbar.getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ }),
  ).toBeDisabled();
  await toolbar
    .getByRole("button", { name: /^(Ask in side chat|在侧边聊天中提问)$/ })
    .click();
  await expect(
    page.getByPlaceholder(/deeper follow-up|继续深入追问/i),
  ).toBeVisible();
  await expect(page.getByTestId("sidecar-reference-attachment")).toContainText(
    /1 selected text fragment|1 个已选文本片段/,
  );
});

test("the source editor quotes the exact text after a CRLF", async ({
  page,
}) => {
  await setup(page, "# Quarterly report\r\n\r\nTarget paragraph\r\n");
  let submitted: unknown;
  await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
    submitted = route.request().postDataJSON();
    return handleRunStream(route);
  });
  await page.getByRole("button", { name: /View source|查看原始文件/ }).click();
  const editor = page.locator(".cm-content:visible");
  await editor.getByText("Target paragraph", { exact: true }).dblclick({
    position: { x: 12, y: 8 },
  });
  expect(await page.evaluate(() => window.getSelection()?.toString())).toBe(
    "Target",
  );
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  const review = page.getByTestId("artifact-rewrite-review");
  await expect(review).toContainText(`${filepath}:L3-L3`);
  await review
    .getByRole("textbox", { name: "改写要求" })
    .fill("Update this word");
  await review.getByRole("button", { name: "发送改写要求" }).click();
  await expect.poll(() => JSON.stringify(submitted)).toContain("Target");
});

test("a rendered link label cannot match the hidden URL for rewriting", async ({
  page,
}) => {
  await setup(page, original.replace(selected, "[Budg&#101;t](/files/Budget)"));
  await select(page, "Budget");
  const toolbar = page.getByTestId("artifact-selection-toolbar");
  await expect(
    toolbar.getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ }),
  ).toBeDisabled();
  await expect(
    toolbar.getByRole("button", {
      name: /^(Ask in side chat|在侧边聊天中提问)$/,
    }),
  ).toBeEnabled();
});

test("a regular send after closing a rewrite stays a question", async ({
  page,
}) => {
  await setup(page);
  let submitted: unknown;
  await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
    submitted = route.request().postDataJSON();
    return handleRunStream(route);
  });
  await select(page, selected);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  await page.getByRole("button", { name: "关闭改写" }).click();
  await select(page, selected);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Ask in side chat|在侧边聊天中提问)$/ })
    .click();
  const composer = page.getByPlaceholder(/deeper follow-up|继续深入追问/i);
  await composer.fill("What does this section mean?");
  await composer.press("Enter");
  await expect
    .poll(() => JSON.stringify(submitted))
    .toContain("What does this section mean?");
  expect(JSON.stringify(submitted)).toContain(selected);
  expect(JSON.stringify(submitted)).not.toContain("artifact_selection_edit");
  expect(JSON.stringify(submitted)).not.toContain(
    "Rewrite only the first referenced passage",
  );
  await expect(page.getByTestId("artifact-rewrite-review")).toBeHidden();
});

test("a rewrite can start when crypto.randomUUID is unavailable", async ({
  page,
}) => {
  await page.addInitScript(() => {
    // Match the Web Crypto API surface on non-loopback HTTP origins.
    Object.defineProperty(Crypto.prototype, "randomUUID", { value: undefined });
  });
  await setup(page);
  expect(await page.evaluate(() => typeof crypto.randomUUID)).toBe("undefined");
  await select(page, selected);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  await expect(page.getByTestId("artifact-rewrite-review")).toContainText(
    `${filepath}:L5-L5`,
  );
});

test("closing the selection dock cancels the pending rewrite", async ({
  page,
}) => {
  await setup(page);
  let submitted: unknown;
  await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
    submitted = route.request().postDataJSON();
    return handleRunStream(route);
  });
  await select(page, selected);
  await page
    .getByTestId("artifact-selection-toolbar")
    .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
    .click();
  await page.getByRole("button", { name: "关闭改写" }).click();
  await expect(page.getByTestId("artifact-rewrite-review")).toBeHidden();
  await expect(page.getByTestId("artifact-markdown-preview")).toBeVisible();
  expect(submitted).toBeUndefined();
});

for (const discard of ["close draft", "delete thread"] as const) {
  test(`ordinary side-chat questions omit a discarded rewrite after ${discard}`, async ({
    page,
  }) => {
    await setup(page);
    let submitted: unknown;
    await page.route("**/api/langgraph/threads/*/runs/stream", (route) => {
      submitted = route.request().postDataJSON();
      return handleRunStream(route);
    });
    await select(page, selected);
    await page
      .getByTestId("artifact-selection-toolbar")
      .getByRole("button", { name: /^(Rewrite selection|AI 改写)$/ })
      .click();
    await page.getByRole("button", { name: "关闭改写" }).click();
    await select(page, selected);
    await page
      .getByTestId("artifact-selection-toolbar")
      .getByRole("button", { name: /^(Ask in side chat|在侧边聊天中提问)$/ })
      .click();
    const composer = page.getByPlaceholder(/deeper follow-up|继续深入追问/i);
    const submit = async (text: string) => {
      await composer.fill(text);
      await composer
        .locator("xpath=ancestor::form")
        .getByRole("button", { name: /^(Send|发送)$/, exact: true })
        .click();
    };
    if (discard === "delete thread") {
      await submit("Explain this line");
      await expect
        .poll(() => JSON.stringify(submitted))
        .toContain("Explain this line");
      await page.getByTestId("sidecar-delete-button").click();
      await page.getByTestId("sidecar-delete-confirm-button").click();
    } else {
      await page.getByTestId("sidecar-close-button").click();
    }
    await expect(page.getByTestId("sidecar-panel")).toBeHidden();
    await page
      .getByText("The report is ready.", { exact: true })
      .evaluate((paragraph) => {
        const range = document.createRange();
        range.selectNodeContents(paragraph);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        paragraph.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      });
    await page
      .locator("[data-sidecar-selection-toolbar]")
      .getByRole("button", { name: /^(Ask in side chat|在侧边聊天中提问)$/ })
      .click();
    await submit("Explain the report");
    await expect
      .poll(() => JSON.stringify(submitted))
      .toContain("Explain the report");
    expect(JSON.stringify(submitted)).not.toContain("artifact_selection_edit");
    expect(JSON.stringify(submitted)).not.toContain(selected);
  });
}
