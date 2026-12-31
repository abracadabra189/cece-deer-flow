"use client";

import * as Popover from "@radix-ui/react-popover";
import { ChartNoAxesColumnIcon, ChevronDownIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { selectHeaderTokenUsage, type TokenUsage } from "@/core/messages/usage";
import { useActiveThreadTokenUsage } from "@/core/threads/hooks";
import {
  runTokenUsagePercentage,
  runTokenUsageToTokenUsage,
} from "@/core/threads/token-usage";
import { useRunTokenUsage } from "@/core/threads/use-run-token-usage";

const compactTokens = new Intl.NumberFormat("zh-CN", {
  notation: "compact",
  maximumFractionDigits: 1,
});

function formatTokenCount(count: number) {
  return compactTokens.format(count);
}

function Counts({
  usage,
  showTotal = true,
}: {
  usage: TokenUsage | null;
  showTotal?: boolean;
}) {
  return (
    <dl
      className={
        showTotal
          ? "grid grid-cols-3 gap-2 text-xs"
          : "grid grid-cols-2 gap-2 text-xs"
      }
    >
      {(
        [
          ["输入", usage?.inputTokens],
          ["输出", usage?.outputTokens],
          ["总计", usage?.totalTokens],
        ] as const
      )
        .slice(0, showTotal ? 3 : 2)
        .map(([label, value]) => (
          <div key={label} className="rounded-lg bg-slate-50 px-2.5 py-2">
            <dt className="text-slate-500">{label}</dt>
            <dd
              className="mt-1 font-medium text-slate-800 tabular-nums"
              title={value?.toLocaleString()}
            >
              {value == null ? "—" : formatTokenCount(value)}
            </dd>
          </div>
        ))}
    </dl>
  );
}

export function RunTokenUsageIndicator({
  budgetTokens,
  threadUsage,
  messages,
  pendingMessages,
  onOpen,
  ...props
}: Parameters<typeof useRunTokenUsage>[0] &
  Pick<
    Parameters<typeof selectHeaderTokenUsage>[0],
    "messages" | "pendingMessages"
  > & {
    budgetTokens?: number;
    threadUsage?: TokenUsage | null;
    onOpen?: () => void;
  }) {
  const [open, setOpen] = useState(false);
  const activeUsage = useActiveThreadTokenUsage(
    props.enabled ? props.threadId : undefined,
    props.running,
  );
  // Active snapshots already include this turn. Only the settled fallback
  // needs to count new messages, using the same rules as TokenUsageIndicator.
  const total = useMemo(
    () =>
      selectHeaderTokenUsage({
        activeUsage,
        backendUsage: threadUsage,
        messages,
        pendingMessages,
      }),
    [activeUsage, threadUsage, messages, pendingMessages],
  );
  const state = useRunTokenUsage({ ...props, enabled: props.enabled && open });
  const usage = runTokenUsageToTokenUsage(state.run);
  const budget =
    budgetTokens && Number.isFinite(budgetTokens) && budgetTokens > 0
      ? budgetTokens
      : null;
  const percentage =
    usage && budget ? runTokenUsagePercentage(usage.totalTokens, budget) : null;
  const summary = total
    ? formatTokenCount(total.totalTokens) + " Token"
    : props.running
      ? "统计中"
      : "暂无用量";
  if (!props.enabled || !props.threadId) return null;
  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next && !props.running) onOpen?.();
      }}
    >
      <Popover.Trigger asChild>
        <button
          type="button"
          className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-[#e1ebfa] bg-[#f6f9ff] px-2.5 text-xs font-medium whitespace-nowrap text-[#4a6389] tabular-nums hover:bg-[#eaf2ff] focus-visible:ring-2 focus-visible:ring-blue-300"
          aria-label={`会话累计 ${summary}，查看用量详情`}
        >
          <ChartNoAxesColumnIcon size={14} aria-hidden="true" />
          {summary}
          <ChevronDownIcon size={12} aria-hidden="true" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={8}
          collisionPadding={12}
          aria-label="Token 使用情况"
          className="z-50 max-h-[var(--radix-popover-content-available-height)] w-76 max-w-[calc(100vw-24px)] overflow-y-auto rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-800 shadow-lg"
        >
          <h3 className="font-medium">Token 使用情况</h3>
          <div className="mt-3 mb-1 text-xs text-slate-500">会话累计消耗</div>
          <div className="mb-3 flex items-baseline gap-1.5">
            <strong className="text-xl font-semibold tabular-nums">
              {total ? total.totalTokens.toLocaleString("zh-CN") : "—"}
            </strong>
            <span className="text-xs text-slate-500">Token</span>
          </div>
          <Counts usage={total} showTotal={false} />
          <div className="mt-4 mb-2 flex items-center justify-between border-t border-slate-100 pt-3 font-medium">
            {budget ? "本轮任务预算" : "本轮 Token 消耗"}
            {percentage !== null && (
              <span className="text-xs text-blue-600">
                {Number(percentage.toFixed(1))}%
              </span>
            )}
          </div>
          {usage ? (
            <>
              {percentage !== null && budget && (
                <div className="mb-3">
                  <div
                    role="progressbar"
                    aria-label="本轮任务预算"
                    aria-valuenow={percentage}
                    className="mb-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100"
                  >
                    <div
                      className={
                        percentage >= 90
                          ? "h-full rounded-full bg-amber-500"
                          : "h-full rounded-full bg-blue-500"
                      }
                      style={{ width: percentage + "%" }}
                    />
                  </div>
                  <span className="text-xs text-slate-500">
                    已使用 {formatTokenCount(usage.totalTokens)} /{" "}
                    {formatTokenCount(budget)}
                  </span>
                </div>
              )}
              <Counts usage={usage} />
            </>
          ) : (
            <p role="status" className="text-xs text-slate-500">
              {state.starting || state.loading
                ? "统计中…"
                : state.unavailable
                  ? "本轮用量暂不可用"
                  : "暂无本轮用量"}
            </p>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
