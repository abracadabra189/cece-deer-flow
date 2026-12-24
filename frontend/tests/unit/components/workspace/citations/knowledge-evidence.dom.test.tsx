import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";

import { CitationSourcesPanel } from "@/components/workspace/citations/citation-sources-panel";
import { KnowledgeEvidence } from "@/components/workspace/citations/knowledge-citation";
import { McpSourcesProvider } from "@/components/workspace/citations/mcp-source";
import { MarkdownContent } from "@/components/workspace/messages/markdown-content";
import {
  extractCitationSources,
  readKnowledgeSources,
} from "@/core/citations/sources";
import { I18nProvider } from "@/core/i18n/context";

afterEach(() => {
  cleanup();
  rs.unstubAllGlobals();
});

describe("message-bound MCP evidence", () => {
  const source = {
    key: "M1",
    id: "ev_abc",
    server: "test",
    tool: "get_records",
    title: "Records",
    queried_at: "2026-01-01T12:00:00Z",
  };
  const marker = "[citation:M1](#mcp-source-M1)";
  const content = "Answer " + marker + marker + "[citation:M2](#mcp-source-M2)";
  function app(
    client: QueryClient,
    threadId = "thread",
    onJump: (index: number) => void = () => undefined,
    reply = content,
  ) {
    return (
      <QueryClientProvider client={client}>
        <I18nProvider initialLocale="en-US">
          <McpSourcesProvider
            viewerId="owner"
            threadId={threadId}
            isLoading={false}
            groups={[
              {
                type: "assistant",
                id: "a",
                messages: [{ type: "ai", id: "a", content: reply }],
              },
            ]}
            onJump={onJump}
          >
            <MarkdownContent
              assistantMessageId="a"
              content={reply}
              isLoading={false}
            />
            <CitationSourcesPanel sources={extractCitationSources(reply)} />
          </McpSourcesProvider>
        </I18nProvider>
      </QueryClientProvider>
    );
  }
  it("keeps web links and counts separate from two verified MCP sources", async () => {
    const client = new QueryClient();
    const second = { ...source, key: "M2", id: "ev_second" };
    rs.stubGlobal("fetch", async (url: string) =>
      Response.json(
        url.endsWith("/api/features")
          ? { mcp_citations: true }
          : {
              messages: [
                {
                  message_id: "a",
                  status: "available",
                  sources: [source, second],
                },
              ],
            },
      ),
    );
    const web = "[citation:Weather](https://example.org/weather)";
    const reply = "Revenue[citation:M1] Forecast" + web + "[citation:M2]" + web;
    const view = render(app(client, "thread", undefined, reply));
    await waitFor(() =>
      expect(view.container.querySelectorAll("sup button")).toHaveLength(2),
    );
    expect(screen.getByText("Used 1 source")).toBeTruthy();
    expect(view.container.querySelectorAll("details li")).toHaveLength(1);
    expect(
      view.container.querySelectorAll('a[href="https://example.org/weather"]'),
    ).toHaveLength(3);
  });

  it("loads only verified sources on demand and forgets the selected source when the thread changes", async () => {
    const client = new QueryClient();
    const fetch = rs.fn(async (url: string) =>
      Response.json(
        url.endsWith("/api/features")
          ? { mcp_citations: true }
          : url.endsWith("/thread/citations?message_id=a")
            ? {
                messages: [
                  { message_id: "a", status: "available", sources: [source] },
                ],
              }
            : url.endsWith("/thread/messages/a/citations/ev_abc")
              ? {
                  ...source,
                  arguments: { other: false },
                  result: [{ a: "<script>alert()</script>", b: null }],
                  content: [],
                  truncated: true,
                  redacted: true,
                  model_visibility: "partial",
                }
              : { messages: [] },
      ),
    );
    rs.stubGlobal("fetch", fetch);
    const onJump = rs.fn();
    const view = render(app(client, "thread", onJump));
    await waitFor(() =>
      expect(view.container.querySelectorAll("sup button")).toHaveLength(2),
    );
    expect(view.container.textContent).toBe("Answer 11");
    expect(fetch).toHaveBeenCalledTimes(2);
    fireEvent.click(view.container.querySelectorAll("sup button")[1]!);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() =>
      expect(dialog.textContent).toContain("<script>alert()</script>"),
    );
    expect(dialog.querySelector("script")).toBeNull();
    expect(dialog.textContent).toContain("get_records");
    expect(dialog.textContent).toContain("false");
    expect(dialog.textContent).toContain("null");
    expect(dialog.textContent).toContain("2 / 2");
    expect(dialog.textContent).toContain("Content truncated");
    expect(dialog.textContent).toContain("Sensitive data redacted");
    expect(dialog.textContent).toContain("Model received a partial result");
    fireEvent.click(screen.getByRole("button", { name: "Previous citation" }));
    expect(dialog.textContent).toContain("1 / 2");
    fireEvent.click(screen.getByRole("button", { name: "Back to citation" }));
    expect(onJump).toHaveBeenCalledWith(0);
    await waitFor(() =>
      expect(document.activeElement).toBe(
        view.container.querySelector("sup button"),
      ),
    );
    fireEvent.click(view.container.querySelector("sup button")!);
    view.rerender(app(client, "other"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(view.container.querySelector("sup")).toBeNull();
  });

  it("retries pending bindings and keeps the wire order of integer-like table columns when expanded", async () => {
    let attempts = 0;
    const fetch = rs.fn(async (url: string) => {
      if (url.endsWith("/api/features"))
        return Response.json({ mcp_citations: true });
      if (url.endsWith("/thread/citations?message_id=a")) {
        attempts++;
        return Response.json({
          messages: [
            {
              message_id: "a",
              status: attempts === 1 ? "pending" : "available",
              sources: [source],
            },
          ],
        });
      }
      const body = JSON.stringify({
        ...source,
        arguments: {},
        result: "ROWS",
        content: [],
        truncated: false,
        redacted: false,
        model_visibility: "full",
      });
      const rows = Array.from(
        { length: 12 },
        (_, index) => '{"z":true,"10":null,"1":"row-' + index + '"}',
      );
      return new Response(body.replace('"ROWS"', "[" + rows.join(",") + "]"));
    });
    rs.stubGlobal("fetch", fetch);
    const view = render(app(new QueryClient()));
    await waitFor(
      () =>
        expect(view.container.querySelectorAll("sup button")).toHaveLength(2),
      { timeout: 3000 },
    );
    expect(attempts).toBe(2);
    fireEvent.click(view.container.querySelector("sup button")!);
    const table = await screen.findByRole("table");
    expect(
      [...table.querySelectorAll("th")].map((cell) => cell.textContent),
    ).toEqual(["z", "10", "1"]);
    expect(table.querySelectorAll("tbody tr")).toHaveLength(10);
    fireEvent.click(screen.getByRole("button", { name: /Show all/ }));
    expect(table.querySelectorAll("tbody tr")).toHaveLength(12);
  });

  it("fails closed when an older Gateway omits the feature", async () => {
    const fetch = rs.fn(async () => Response.json({}));
    rs.stubGlobal("fetch", fetch);
    const client = new QueryClient();
    const view = render(app(client));
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(view.container.textContent).toBe("Answer ");
  });

  it("marks only previously bound unavailable keys, without links or detail lookups", async () => {
    const fetch = rs.fn(async (url: string) =>
      Response.json(
        url.endsWith("/api/features")
          ? { mcp_citations: true }
          : {
              messages: [
                {
                  message_id: "a",
                  status: "unavailable",
                  unavailable_keys: ["M2"],
                  sources: [],
                },
              ],
            },
      ),
    );
    rs.stubGlobal("fetch", fetch);
    const view = render(app(new QueryClient()));
    const notice = await screen.findByText("Source unavailable");
    expect(notice.closest("a,button")).toBeNull();
    expect(view.container.textContent).toBe("Answer Source unavailable");
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("keeps the reply and shows one non-clickable notice on batch failure", async () => {
    const fetch = rs.fn(async (url: string) =>
      url.endsWith("/api/features")
        ? Response.json({ mcp_citations: true })
        : new Response(null, { status: 503 }),
    );
    rs.stubGlobal("fetch", fetch);
    const view = render(app(new QueryClient()));
    await screen.findByText("Source unavailable");
    expect(view.container.textContent).toBe("Answer Source unavailable");
    expect(view.container.querySelector("sup button")).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("keeps large signed integers exact and distinguishes strings of digits", async () => {
    const fetch = rs.fn(async (url: string) => {
      if (url.endsWith("/api/features"))
        return Response.json({ mcp_citations: true });
      if (url.includes("?message_id="))
        return Response.json({
          messages: [
            { message_id: "a", status: "available", sources: [source] },
          ],
        });
      const body = JSON.stringify({
        ...source,
        arguments: {},
        result: "ROWS",
        content: [],
        truncated: false,
        redacted: false,
        model_visibility: "full",
      });
      return new Response(
        body.replace(
          '"ROWS"',
          '{"int":9007199254740993,"negative":-1234567890123456789012345,"text":"9007199254740993","decimal":1.2e-5}',
        ),
      );
    });
    rs.stubGlobal("fetch", fetch);
    const view = render(app(new QueryClient()));
    await waitFor(() =>
      expect(view.container.querySelector("sup button")).not.toBeNull(),
    );
    fireEvent.click(view.container.querySelector("sup button")!);
    await screen.findByText("9007199254740993");
    expect(screen.getByText("-1234567890123456789012345")).toBeTruthy();
    expect(screen.getByText('"9007199254740993"')).toBeTruthy();
    expect(screen.getByText("0.000012")).toBeTruthy();
  });

  function fetchResult(result: unknown) {
    let allowed = true;
    rs.stubGlobal(
      "fetch",
      rs.fn(async (url: string) => {
        if (url.endsWith("/api/features"))
          return Response.json({ mcp_citations: true });
        if (url.endsWith("/thread/citations?message_id=a"))
          return Response.json({
            messages: [
              {
                message_id: "a",
                status: "available",
                sources: [source],
                unavailable_keys: ["M2"],
              },
            ],
          });
        if (!allowed) return new Response(null, { status: 403 });
        return Response.json({
          ...source,
          arguments: {},
          result,
          content: [],
          truncated: false,
          redacted: false,
          model_visibility: "full",
        });
      }),
    );
    return () => {
      allowed = false;
    };
  }

  it("revalidates a reopened detail before revealing previously fetched data", async () => {
    const revoke = fetchResult("private snapshot");
    const view = render(app(new QueryClient()));
    await waitFor(() =>
      expect(view.container.querySelectorAll("sup button")).toHaveLength(2),
    );
    const button = view.container.querySelector("sup button")!;
    fireEvent.click(button);
    await screen.findByText(/private snapshot/);
    revoke();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.click(button);
    expect(screen.queryByText(/private snapshot/)).toBeNull();
    await screen.findByRole("button", { name: "Retry" });
  });

  it("pages large results, truncates only the text preview and exposes every row", async () => {
    fetchResult(
      Array.from({ length: 101 }, (_, i) => ({
        cell: i === 0 ? "x".repeat(1500) + "-end" : "row-" + i,
      })),
    );
    const view = render(app(new QueryClient()));
    await waitFor(() =>
      expect(view.container.querySelectorAll("sup button")).toHaveLength(2),
    );
    expect(screen.getByText("Source unavailable")).toBeDefined();
    fireEvent.click(view.container.querySelector("sup button")!);
    const table = await screen.findByRole("table");
    expect(table.textContent).not.toContain("-end");
    fireEvent.click(screen.getByRole("button", { name: "Show full text" }));
    expect(table.textContent).toContain("-end");
    const next = screen.getByRole("button", { name: "Next page" });
    for (let i = 0; i < 10 && !next.hasAttribute("disabled"); i++)
      fireEvent.click(next);
    expect(table.textContent).toContain("row-100");
    expect(table.querySelectorAll("tbody tr").length).toBeLessThanOrEqual(50);
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(table.textContent).not.toContain("row-100");
  });
});

describe("registered provider evidence replay", () => {
  it("renders persisted plugin sources without fabricating pages or URLs", () => {
    const source = {
      id: "a".repeat(32),
      provider: "catalog-test-provider",
      title: "Captured manual",
      excerpt: "Actual retrieved excerpt.",
    };
    const persisted: unknown = JSON.parse(
      JSON.stringify([
        {
          type: "tool",
          name: "ext_example_search",
          content: `[citation:Captured manual](#knowledge-source-${source.id})\n${source.excerpt}`,
          artifact: {
            knowledge_sources_version: 1,
            knowledge_sources: [source],
          },
        },
      ]),
    );
    const sources = readKnowledgeSources(persisted as unknown[]);
    expect(sources).toHaveLength(1);
    render(
      <I18nProvider initialLocale="en-US">
        <KnowledgeEvidence source={sources[0]!} />
      </I18nProvider>,
    );
    expect(screen.getByText("catalog-test-provider")).toBeDefined();
    expect(screen.getByText(source.excerpt)).toBeDefined();
    expect(screen.queryByText(/Pages/)).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    expect(
      readKnowledgeSources([
        {
          type: "tool",
          content: "unrelated",
          artifact: {
            knowledge_sources_version: 1,
            knowledge_sources: [source],
          },
        },
      ]),
    ).toEqual([]);
  });
});
