"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";

import { isRunUsageActive, type RunTokenUsageRecord } from "./token-usage";

export const RUN_USAGE_REFRESH_MS = 3_000;

/** The paged run API filters maintenance/checkpoint operations server-side. */
export function useRunTokenUsage({
  threadId,
  ownerId,
  running,
  enabled,
  submitting = false,
  submissionKey = 0,
}: {
  threadId?: string;
  ownerId?: string;
  running: boolean;
  enabled: boolean;
  submitting?: boolean;
  submissionKey?: number;
}) {
  const scope = JSON.stringify([ownerId, threadId]);
  const [transition, setTransition] = useState({
    scope,
    running,
    submitting,
    submissionKey,
    settlementObserved: false,
    excludedRunId: null as string | null,
  });
  const query = useQuery({
    queryKey: ["composer-run-token-usage", ownerId, threadId],
    enabled: enabled && Boolean(ownerId && threadId),
    queryFn: async ({ signal }) => {
      const response = await fetch(
        `${getBackendBaseURL()}/api/threads/${encodeURIComponent(threadId!)}/runs/page?limit=1`,
        { signal },
      );
      if (!response.ok) throw new Error("Failed to load run token usage");
      const page = (await response.json()) as { data: RunTokenUsageRecord[] };
      const run = page.data[0];
      if (run && run.thread_id !== threadId)
        throw new Error("Run belongs to another thread");
      return run ?? null;
    },
    refetchInterval: (query) =>
      running || isRunUsageActive(query.state.data?.status)
        ? RUN_USAGE_REFRESH_MS
        : false,
    refetchOnWindowFocus: true,
    staleTime: 0,
    retry: false,
  });

  // A local submission can precede server admission. Hide the old run until
  // the list returns the newly admitted identity, without using wall clocks.
  if (
    transition.scope !== scope ||
    transition.running !== running ||
    transition.submitting !== submitting ||
    transition.submissionKey !== submissionKey
  ) {
    setTransition({
      scope,
      running,
      submitting,
      submissionKey,
      settlementObserved:
        transition.scope === scope &&
        transition.submissionKey === submissionKey &&
        transition.submitting === submitting
          ? transition.settlementObserved
          : false,
      excludedRunId:
        transition.scope === scope
          ? transition.submissionKey !== submissionKey ||
            (submitting && !transition.submitting)
            ? (query.data?.run_id ?? null)
            : transition.excludedRunId
          : null,
    });
  }

  const { refetch } = query;
  useEffect(() => {
    if (!enabled || !ownerId || !threadId) return;
    void refetch();
    // Stop/cancel can settle before final accounting commits. Fetch once more
    // after settlement, and keep polling if the server still reports active.
    if (!running) {
      let cancelled = false;
      let timer: ReturnType<typeof setTimeout>;
      const settle = async (attempt: number) => {
        const result = await refetch();
        if (cancelled) return;
        if (result.isError && attempt < 3) {
          timer = setTimeout(
            () => {
              void settle(attempt + 1);
            },
            RUN_USAGE_REFRESH_MS * 2 ** attempt,
          );
          return;
        }
        if (!result.isError) {
          // Restore the previous display if no replacement was admitted.
          setTransition((current) =>
            current.scope === scope && !current.running
              ? {
                  ...current,
                  settlementObserved: true,
                  excludedRunId: isRunUsageActive(result.data?.status)
                    ? current.excludedRunId
                    : null,
                }
              : current,
          );
        }
      };
      timer = setTimeout(() => {
        void settle(0);
      }, RUN_USAGE_REFRESH_MS);
      return () => {
        cancelled = true;
        clearTimeout(timer);
      };
    }
  }, [enabled, ownerId, threadId, running, submissionKey, scope, refetch]);

  const run = query.data;
  useEffect(() => {
    if (
      running ||
      !transition.settlementObserved ||
      !run ||
      isRunUsageActive(run.status)
    )
      return;
    setTransition((current) =>
      current.scope === scope && current.excludedRunId !== null
        ? { ...current, excludedRunId: null }
        : current,
    );
  }, [run, running, scope, transition.settlementObserved]);
  const waitingForNewRun =
    run?.run_id === transition.excludedRunId || (running && !run);
  return {
    run: waitingForNewRun ? null : run,
    starting: running && waitingForNewRun && !query.isError,
    unavailable: query.isError && !query.data,
    loading: query.isPending,
  };
}
