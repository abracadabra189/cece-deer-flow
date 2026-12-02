"use client";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { formatTokenCount } from "@/core/messages/usage";
import {
  runTokenUsagePercentage,
  runTokenUsageToTokenUsage,
} from "@/core/threads/token-usage";
import { useRunTokenUsage } from "@/core/threads/use-run-token-usage";

export function RunTokenUsageRing(props: {
  threadId?: string;
  ownerId?: string;
  running: boolean;
  submitting?: boolean;
  submissionKey?: number;
  enabled: boolean;
}) {
  const state = useRunTokenUsage(props);
  const usage = runTokenUsageToTokenUsage(state.run);
  const percentage = runTokenUsagePercentage(usage?.totalTokens ?? 0);
  const label = state.starting
    ? "本轮 Token 消耗：0 tokens"
    : usage
      ? `本轮 Token 消耗：${formatTokenCount(usage.totalTokens)} tokens`
      : state.unavailable
        ? "本轮 Token 消耗：暂不可用"
        : state.loading && props.threadId
          ? "本轮 Token 消耗：加载中"
          : state.run
            ? "本轮 Token 消耗：暂不可用"
            : "尚未开始";

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          aria-label={label}
          className="cecemate-context-usage"
          type="button"
        >
          <span
            className="cecemate-context-usage-ring"
            style={{
              background: `conic-gradient(#528bff ${percentage}%, #d0e0ff 0)`,
            }}
          >
            <span />
          </span>
        </button>
      </TooltipTrigger>
      <TooltipContent
        align="center"
        className="cecemate-context-tooltip"
        side="top"
        sideOffset={10}
      >
        <p>本轮 Token 消耗</p>
        {usage || state.starting ? (
          <div className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1">
            <span>输入</span>
            <span className="text-right tabular-nums">
              {formatTokenCount(usage?.inputTokens ?? 0)} tokens
            </span>
            <span>输出</span>
            <span className="text-right tabular-nums">
              {formatTokenCount(usage?.outputTokens ?? 0)} tokens
            </span>
            <span>总计</span>
            <span className="text-right tabular-nums">
              {formatTokenCount(usage?.totalTokens ?? 0)} tokens
            </span>
          </div>
        ) : (
          <p>{label.replace("本轮 Token 消耗：", "")}</p>
        )}
      </TooltipContent>
    </Tooltip>
  );
}
