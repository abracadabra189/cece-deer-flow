import { useQueries, useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";
import { fetchFeatures } from "@/core/features/api";

import { type McpBinding } from "./mcp";

const source = z.object({
  id: z.string().regex(/^ev_[a-zA-Z0-9_-]+$/),
  server: z.string(),
  tool: z.string(),
  title: z.string().nullish(),
  queried_at: z.string(),
});
const bindings = z.object({
  messages: z.array(
    z.object({
      message_id: z.string(),
      status: z.enum(["available", "pending", "unavailable"]),
      unavailable_keys: z.array(z.string().regex(/^M[1-9]\d*$/)).optional(),
      sources: z.array(source.extend({ key: z.string().regex(/^M[1-9]\d*$/) })),
    }),
  ),
});
const detail = source.extend({
  arguments: z.instanceof(Map),
  result: z.unknown(),
  content: z.array(z.unknown()),
  truncated: z.boolean(),
  redacted: z.boolean(),
  model_visibility: z.enum(["partial", "full"]),
});

export type McpScope = { viewerId: string; threadId: string };

// Ordinary objects enumerate integer-like names before other fields. Prefix
// member names before JSON.parse can reorder them, then restore them into Maps.
// Match entire string tokens, including escapes, so text values stay literal.
function parseDetail(text: string) {
  const prefixed = text.replace(
    /"(?:[^"\\]|\\.)*"(\s*:)?|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
    (token: string, colon: string | undefined) => {
      if (colon) return '"_' + token.slice(1);
      // Preserve the wire digits before JSON.parse can round large integers.
      // All original keys are prefixed, so no input object can forge this tag.
      if (/^-?\d{16,}$/.test(token) && !Number.isSafeInteger(Number(token))) {
        return '{"integer":"' + token + '"}';
      }
      return token;
    },
  );
  const record: unknown = JSON.parse(prefixed, (_key, value: unknown) => {
    if (typeof value !== "object" || value === null || Array.isArray(value))
      return value;
    if ("integer" in value && typeof value.integer === "string")
      return BigInt(value.integer);
    return new Map(
      Object.entries(value).map(([name, item]) => [name.slice(1), item]),
    );
  });
  return detail.parse(
    record instanceof Map ? Object.fromEntries(record) : null,
  );
}

async function read(
  threadId: string,
  path: string,
  signal: AbortSignal,
): Promise<Response> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/threads/${encodeURIComponent(threadId)}/${path}`,
    { signal, cache: "no-store", redirect: "error" },
  );
  if (!response.ok) throw new Error("Could not read MCP source");
  return response;
}

export function useMcpBindings(
  { viewerId, threadId }: McpScope,
  ids: string[],
  isLoading: boolean,
): McpBinding[] {
  const feature = useQuery({
    queryKey: ["features", "mcp_citations", viewerId],
    queryFn: async ({ signal }) =>
      (await fetchFeatures(signal)).mcp_citations === true,
    enabled: ids.length > 0,
    staleTime: 60_000,
    retry: false,
  });
  const batches: string[][] = [];
  if (feature.isSuccess && feature.data) {
    for (let i = 0; i < ids.length; i += 50) batches.push(ids.slice(i, i + 50));
  }
  const results = useQueries({
    queries: batches.map((batch, index) => ({
      // A final settled read also catches sources committed after the last token.
      queryKey: [
        "mcp-citations",
        viewerId,
        threadId,
        batch,
        isLoading && index === batches.length - 1,
      ],
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const params = new URLSearchParams();
        for (const id of batch) params.append("message_id", id);
        const response = await read(
          threadId,
          "citations?" + params.toString(),
          signal,
        );
        const data = bindings.parse(await response.json());
        return data.messages.filter((message) =>
          batch.includes(message.message_id),
        );
      },
      retry: false,
      refetchOnWindowFocus: false,
      refetchInterval: (query: {
        state: { data?: McpBinding[]; dataUpdateCount: number; status: string };
      }) =>
        query.state.status === "success" &&
        query.state.dataUpdateCount < 5 &&
        query.state.data?.some((m) => m.status === "pending")
          ? 1000
          : (false as const),
    })),
  });
  return results.flatMap<McpBinding>((r, index) => {
    if (r.isError) {
      return batches[index]!.map((message_id) => ({
        message_id,
        status: "unavailable" as const,
        lookupFailed: true,
        sources: [],
      }));
    }
    return r.isSuccess && r.isFetchedAfterMount ? r.data : [];
  });
}

export function useMcpDetail(
  { viewerId, threadId }: McpScope,
  messageId: string,
  evidenceId: string,
) {
  return useQuery({
    queryKey: ["mcp-citation", viewerId, threadId, messageId, evidenceId],
    queryFn: async ({ signal }) => {
      const response = await read(
        threadId,
        `messages/${encodeURIComponent(messageId)}/citations/${encodeURIComponent(evidenceId)}`,
        signal,
      );
      const data = parseDetail(await response.text());
      if (data.id !== evidenceId) throw new Error("Unexpected MCP evidence");
      return data;
    },
    retry: false,
    refetchOnMount: "always",
    staleTime: 0,
    gcTime: 0,
  });
}
