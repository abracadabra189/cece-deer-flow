import type { TokenUsage } from "@/core/messages/usage";

import type { ThreadTokenUsageResponse } from "./types";

export interface RunTokenUsageRecord {
  run_id: string;
  thread_id: string;
  status: string;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_tokens?: number;
}

// Display scale only. The server remains authoritative for budget enforcement.
export const RUN_TOKEN_RING_SCALE = 3_000_000;

export function runTokenUsagePercentage(tokens: number): number {
  return Number.isFinite(tokens)
    ? Math.max(0, Math.min(100, (tokens / RUN_TOKEN_RING_SCALE) * 100))
    : 0;
}

export function isRunUsageActive(status?: string): boolean {
  return (
    status === "pending" ||
    status === "running" ||
    status === "waiting_for_input"
  );
}

export function runTokenUsageToTokenUsage(
  run: Partial<RunTokenUsageRecord> | null | undefined,
): TokenUsage | null {
  const counts = [
    run?.total_input_tokens,
    run?.total_output_tokens,
    run?.total_tokens,
  ];
  if (
    !counts.every(
      (count) =>
        typeof count === "number" && Number.isFinite(count) && count >= 0,
    )
  )
    return null;
  return {
    inputTokens: counts[0]!,
    outputTokens: counts[1]!,
    totalTokens: counts[2]!,
  };
}

export function threadTokenUsageQueryKey(threadId?: string | null) {
  return ["thread-token-usage", threadId] as const;
}

export function retainThreadTokenUsagePlaceholder(
  previous: ThreadTokenUsageResponse | null | undefined,
  threadId?: string | null,
): ThreadTokenUsageResponse | undefined {
  return previous && previous.thread_id === threadId ? previous : undefined;
}

export function threadTokenUsageToTokenUsage(
  usage: ThreadTokenUsageResponse | null | undefined,
): TokenUsage | null {
  if (!usage) {
    return null;
  }
  return {
    inputTokens: usage.total_input_tokens ?? 0,
    outputTokens: usage.total_output_tokens ?? 0,
    totalTokens: usage.total_tokens ?? 0,
  };
}

export interface ContextUsage {
  tokenCount: number;
  maxContextTokens: number | null;
  percentage: number | null;
}

export function selectContextUsage(
  usage: ThreadTokenUsageResponse | null | undefined,
): ContextUsage | null {
  if (!usage?.context_usage) {
    return null;
  }
  const { token_count, max_context_tokens, percentage } = usage.context_usage;
  return {
    tokenCount: token_count ?? 0,
    maxContextTokens: max_context_tokens ?? null,
    percentage: percentage ?? null,
  };
}
