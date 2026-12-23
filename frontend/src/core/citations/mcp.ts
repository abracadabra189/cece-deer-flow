import {
  extractContentFromMessage,
  hasReasoning,
  type MessageGroup,
} from "@/core/messages/utils";

import { maskCitationCode } from "./sources";

export type McpSource = {
  id: string;
  key: string;
  server: string;
  tool: string;
  title?: string | null;
  queried_at: string;
};

export type McpBinding = {
  message_id: string;
  status: "available" | "pending" | "unavailable";
  sources: McpSource[];
  unavailable_keys?: string[];
  lookupFailed?: boolean;
};

export type McpOccurrence = {
  messageId: string;
  groupIndex: number;
  index: number;
  key: string;
};

export type McpReference = {
  number: number;
  source: McpSource;
  occurrences: McpOccurrence[];
};

// Work on the visible prefix, including during the Markdown smooth reveal.
// The ordinal distinguishes repeated mentions even across Streamdown blocks.
const marker =
  /(?<![!\\])(?:\[([^\[\]\r\n]*)\]\(#(?:user-content-)?mcp-source-([^()\s]*)\)|\[citation:M\d+\]\(#(?:user-content-)?mcp-source-[^\s()]*|\[citation:(M\d+)\](?!\())/g;
const unfinished = /(?<![!\\])\[citation:M[^\[\]\s]*(?:\](?:\([^\s()]*)?)?$/;
const VALID_MCP_KEY = /^M[1-9]\d{0,8}$/;

export function prepareMcpMarkdown(text: string, streaming = false) {
  const keys: string[] = [];
  const start = streaming ? text.lastIndexOf("[") : -1;
  const partial = start >= 0 && "[citation:M".startsWith(text.slice(start));
  if (
    !partial &&
    !text.includes("[citation:M") &&
    !text.includes("mcp-source-")
  ) {
    return { markdown: text, keys };
  }
  const searchable = maskCitationCode(text);
  let markdown = "";
  let cursor = 0;
  for (const match of searchable.matchAll(marker)) {
    const [, label, key, bareKey] = match;
    const matchEnd = match.index + match[0].length;
    markdown += text.slice(cursor, match.index);
    if (key && VALID_MCP_KEY.test(key) && label === "citation:" + key) {
      markdown +=
        "[citation:" + key + "](#mcp-source-" + key + "-" + keys.length + ")";
      keys.push(key);
    } else if (bareKey && VALID_MCP_KEY.test(bareKey)) {
      // During streaming, hold back a trailing bare marker until the next char
      // arrives (in case `(#mcp-source-Mx)` follows) or streaming finishes.
      if (!streaming || matchEnd < text.length) {
        markdown +=
          "[citation:" +
          bareKey +
          "](#mcp-source-" +
          bareKey +
          "-" +
          keys.length +
          ")";
        keys.push(bareKey);
      }
    } else if (label && !label.startsWith("citation:")) {
      markdown += label;
    }
    cursor = matchEnd;
  }
  const tail = unfinished.exec(searchable);
  const end =
    partial && searchable[start] === "["
      ? start
      : tail && tail.index >= cursor
        ? tail.index
        : text.length;
  markdown += text.slice(cursor, Math.max(cursor, end));
  return { markdown, keys };
}

type McpMessage = {
  id: string;
  groupIndex: number;
  turn: number;
  keys: string[];
};

export function collectMcpMessages(
  groups: readonly MessageGroup[],
  cache = new WeakMap<object, string[]>(),
) {
  let turn = 0;
  const messages: McpMessage[] = [];
  for (const [groupIndex, group] of groups.entries()) {
    if (group.type === "human") turn++;
    if (
      group.type !== "assistant" &&
      group.type !== "assistant:processing" &&
      group.type !== "assistant:subagent"
    )
      continue;
    for (const message of group.messages) {
      if (message.type !== "ai" || !message.id) continue;
      // Only the main assistant's reasoning-bearing rows use MessageGroup
      // here. The separate task report never borrows these bindings.
      if (group.type === "assistant:subagent" && !hasReasoning(message))
        continue;
      let keys = cache.get(message);
      if (!keys) {
        keys = prepareMcpMarkdown(extractContentFromMessage(message)).keys;
        cache.set(message, keys);
      }
      if (keys.length)
        messages.push({ id: message.id, groupIndex, turn, keys });
    }
  }
  return messages;
}

export function resolveMcpTurns(
  messages: McpMessage[],
  bindings: McpBinding[],
) {
  const byMessage = new Map(
    bindings
      .filter((b) => b.status === "available")
      .map((b) => [b.message_id, new Map(b.sources.map((s) => [s.key, s]))]),
  );
  const turns = new Map<string, McpReference[]>();
  let currentTurn = -1;
  let references: McpReference[] = [];
  const byId = new Map<string, McpReference>();
  for (const { id, turn, groupIndex, keys } of messages) {
    if (turn !== currentTurn) {
      currentTurn = turn;
      references = [];
      byId.clear();
    }
    for (const [index, key] of keys.entries()) {
      const source = byMessage.get(id)?.get(key);
      if (!source) continue;
      let reference = byId.get(source.id);
      if (!reference) {
        reference = { number: references.length + 1, source, occurrences: [] };
        byId.set(source.id, reference);
        references.push(reference);
      }
      reference.occurrences.push({ messageId: id, groupIndex, index, key });
      turns.set(id, references);
    }
  }
  return turns;
}
