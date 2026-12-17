import { runInNewContext } from "node:vm";

import { expect, rs, test } from "@rstest/core";

import {
  appendHtmlPreviewBaseHref,
  appendHtmlPreviewScrollRestoration,
} from "@/core/artifacts/preview";

const ARTIFACT_URL = "/api/threads/thread-1/artifacts/report/index.html";
const CURRENT_HREF = "https://deerflow.example/workspace/chats/thread-1";
const BASE_ELEMENT =
  '<base href="https://deerflow.example/api/threads/thread-1/artifacts/report/">';

test.each([
  ["#report-section", true],
  ["#report%2Dsection", true],
  ["#missing-section", true],
  ["https://example.com/report#report-section", false],
])("report link %s stays local only for fragments", (href, prevented) => {
  const html = appendHtmlPreviewScrollRestoration(
    "<html><head></head><body></body></html>",
  );
  const script = /<script[^>]*>([\s\S]*?)<\/script>/.exec(html)![1]!;
  const handlers: Record<string, (event: Event) => void> = {};
  const target = document.createElement("section");
  target.id = "report-section";
  const scroll = rs.fn();
  target.scrollIntoView = scroll;
  document.body.append(target);
  const listen = rs
    .spyOn(document, "addEventListener")
    .mockImplementation((type, handler) => {
      if (typeof handler === "function")
        handlers[type] = handler as (event: Event) => void;
    });
  const windowListen = rs
    .spyOn(window, "addEventListener")
    .mockImplementation(rs.fn());
  const post = rs.spyOn(window, "postMessage").mockImplementation(rs.fn());
  try {
    runInNewContext(script, { window, document, Element });
    const anchor = document.createElement("a");
    anchor.href = href;
    const event = new MouseEvent("click", { cancelable: true });
    Object.defineProperty(event, "target", { value: anchor });
    handlers.click!(event);
    expect(event.defaultPrevented).toBe(prevented);
    expect(scroll).toHaveBeenCalledTimes(
      prevented && href !== "#missing-section" ? 1 : 0,
    );
  } finally {
    listen.mockRestore();
    windowListen.mockRestore();
    post.mockRestore();
    target.remove();
  }
});

// Textarea/title RCDATA is checked in a real browser: happy-dom misparses it here.
test("skips DOM construction when HTML contains no base text", () => {
  const html = `<!doctype html><html><head></head><body>${"<p>Report</p>".repeat(1024)}<img src="chart.png"></body></html>`;
  const createElement = rs.spyOn(document, "createElement");

  try {
    expect(appendHtmlPreviewBaseHref(html, ARTIFACT_URL, CURRENT_HREF)).toBe(
      html.replace("<head>", `<head>${BASE_ELEMENT}`),
    );
    expect(createElement).not.toHaveBeenCalled();
  } finally {
    createElement.mockRestore();
  }
});

test.each([
  ["comment", '<!-- <base href="/"> is disabled -->'],
  [
    "JSON script",
    '<script type="application/json">{"example":"<base href=\\"/\\">"}</script>',
  ],
  ["template", '<template><base href="/"></template>'],
])("ignores base-tag text in a %s", (_name, literal) => {
  const html = `<!doctype html><html><head>${literal}</head><body><img src="chart.png"></body></html>`;

  expect(appendHtmlPreviewBaseHref(html, ARTIFACT_URL, CURRENT_HREF)).toBe(
    html.replace("<head>", `<head>${BASE_ELEMENT}`),
  );
});

test("ignores a commented base in a fragment", () => {
  const html = '<!-- <base href="/"> --><img src="chart.png">';

  expect(appendHtmlPreviewBaseHref(html, ARTIFACT_URL, CURRENT_HREF)).toBe(
    `${BASE_ELEMENT}${html}`,
  );
});

test("preserves a real base element and the original HTML", () => {
  const html =
    '<!doctype html><html><head><BASE HREF="https://assets.example/"></head><body><img src="chart.png"></body></html>';

  expect(appendHtmlPreviewBaseHref(html, ARTIFACT_URL, CURRENT_HREF)).toBe(
    html,
  );
});

test("adds the artifact href when the existing base only sets a target", () => {
  const html =
    '<html><head><base target="_blank"></head><body><img src="chart.png"></body></html>';
  expect(appendHtmlPreviewBaseHref(html, ARTIFACT_URL, CURRENT_HREF)).toBe(
    html.replace("<head>", `<head>${BASE_ELEMENT}`),
  );
});

test("leaves HTML unchanged without an artifact URL", () => {
  const html = '<!-- <base href="/"> --><img src="chart.png">';

  expect(appendHtmlPreviewBaseHref(html)).toBe(html);
});

test("preserves existing head elements when injecting scroll restoration", () => {
  const html =
    '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="script-src \'none\'"></head><body><main>content</main></body></html>';
  const result = appendHtmlPreviewScrollRestoration(
    appendHtmlPreviewBaseHref(
      html,
      "/demo/threads/thread-1/user-data/outputs/report.html?download=true",
      "http://localhost/workspace/chats/thread-1",
    ),
    "/artifact-fixtures/report.html",
  );

  expect(result).toContain(
    '<base href="http://localhost/demo/threads/thread-1/user-data/outputs/">',
  );
  expect(
    result.indexOf("data-deerflow-artifact-scroll-restoration"),
  ).toBeLessThan(
    result.indexOf(
      '<base href="http://localhost/demo/threads/thread-1/user-data/outputs/">',
    ),
  );
});

test("does not mistake <header> for <head> when injecting the base href", () => {
  // Agent-generated fragments often have no <head> but open with <header>;
  // the base must then be prepended so assets before the tag resolve too.
  const html =
    '<img src="logo.png"><header class="top">Report</header><main>content</main>';

  const result = appendHtmlPreviewBaseHref(
    html,
    "/demo/threads/thread-1/user-data/outputs/report.html",
    "http://localhost/workspace/chats/thread-1",
  );

  expect(result).toBe(
    '<base href="http://localhost/demo/threads/thread-1/user-data/outputs/">' +
      html,
  );
});

test("injects the base href inside an attributed <head> tag", () => {
  const html =
    '<!doctype html><html><head lang="en"><meta charset="utf-8"></head><body>x</body></html>';

  const result = appendHtmlPreviewBaseHref(
    html,
    "/demo/threads/thread-1/user-data/outputs/report.html",
    "http://localhost/workspace/chats/thread-1",
  );

  expect(result).toContain(
    '<head lang="en"><base href="http://localhost/demo/threads/thread-1/user-data/outputs/">',
  );
});
