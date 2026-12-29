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
  // Run totals already include subagent usage even when a provider
  // cannot break down all reported tokens into input and output.
  const totalTokens = usage?.totalTokens ?? null;
  const percentage = runTokenUsagePercentage(totalTokens ?? 0);
  const label = state.starting
    ? "本轮 Token 消耗：尚未开始"
    : usage
      ? `本轮 Token 消耗：${formatTokenCount(totalTokens!)} tokens`
      : state.unavailable
        ? "本轮 Token 消耗：暂不可用"
        : state.loading && props.threadId
          ? "本轮 Token 消耗：加载中"
          : state.run
            ? "本轮 Token 消耗：暂不可用"
            : "尚未开始";
  const totalValue = totalTokens === null ? "-" : formatTokenCount(totalTokens);
  const inputValue = usage ? formatTokenCount(usage.inputTokens) : "-";
  const outputValue = usage ? formatTokenCount(usage.outputTokens) : "-";
  const budgetValue = usage ? "3000K" : "-";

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
              background: `radial-gradient(circle at 50% 50%, var(--cecemate-context-ring-center) 0 4px, transparent 4.25px), conic-gradient(#528bff ${percentage}%, #d0e0ff 0)`,
            }}
          />
        </button>
      </TooltipTrigger>
      <TooltipContent
        align="center"
        className="cecemate-context-tooltip"
        side="top"
        sideOffset={10}
      >
        <p className="cecemate-run-usage-title">本轮Token消耗</p>
        <div className="cecemate-run-usage-grid">
          <div className="cecemate-run-usage-summary">
            <div className="cecemate-run-usage-total">
              <span className="cecemate-run-usage-label">总计</span>
              <span className="cecemate-run-usage-value tabular-nums">
                {totalValue}
              </span>
            </div>
            <div className="cecemate-run-usage-breakdown">
              <div>
                <span>输入</span>
                <strong className="tabular-nums">{inputValue}</strong>
              </div>
              <div>
                <span>输出</span>
                <strong className="tabular-nums">{outputValue}</strong>
              </div>
            </div>
          </div>
          <div className="cecemate-run-usage-budget">
            <span className="cecemate-run-usage-label">总预算</span>
            <span className="cecemate-run-usage-value tabular-nums">
              {budgetValue}
            </span>
          </div>
        </div>
      </TooltipContent>
    </Tooltip>
  );
}
