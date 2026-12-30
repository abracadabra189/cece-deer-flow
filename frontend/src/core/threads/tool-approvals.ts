import { useQuery } from "@tanstack/react-query";
import { useContext } from "react";

import { AuthQueryScopeContext } from "@/core/auth/query-scope";
import { fetchFeatures, type FeaturesResponse } from "@/core/features/api";
export type ApprovalMode = "ask" | "auto" | "full";
export type ToolApprovalFeature = NonNullable<
  FeaturesResponse["tool_approval"]
>;

const STRICTEST_FIRST: ApprovalMode[] = ["ask", "auto", "full"];

/**
 * The mode a run uses under the current policy. The selection is stored in the
 * browser, so the operator can remove it from the policy later. The fallback is
 * never more permissive than the selection while the policy allows such a mode.
 */
export function effectiveApprovalMode(
  selected: ApprovalMode | undefined,
  { default_mode, allowed_modes }: ToolApprovalFeature,
): ApprovalMode {
  if (!selected) return default_mode;
  if (allowed_modes.includes(selected)) return selected;
  return STRICTEST_FIRST.indexOf(default_mode) <=
    STRICTEST_FIRST.indexOf(selected)
    ? default_mode
    : (STRICTEST_FIRST.find((mode) => allowed_modes.includes(mode)) ??
        default_mode);
}

/**
 * Run settings whose stored approval mode fits the current policy. A disabled
 * gate gets a mode too: dropping the selection would hand the choice to the
 * default, which can be more permissive, if the gate runs after all.
 */
export function withEffectiveApprovalMode<
  T extends { tool_approval_mode?: ApprovalMode },
>(settings: T, feature: ToolApprovalFeature | null | undefined): T {
  // Until the policy is known, the Gateway judges the stored mode.
  if (!settings.tool_approval_mode || !feature) return settings;
  return {
    ...settings,
    tool_approval_mode: effectiveApprovalMode(
      settings.tool_approval_mode,
      feature,
    ),
  };
}

export const TOOL_APPROVAL_FEATURE_KEY = ["features", "tool_approval"] as const;

export function useToolApprovalFeature(enabled = true) {
  const account = useContext(AuthQueryScopeContext);
  return useQuery({
    queryKey: [...TOOL_APPROVAL_FEATURE_KEY, account],
    queryFn: async () => (await fetchFeatures()).tool_approval ?? null,
    enabled,
    retry: false,
    staleTime: 60_000,
  });
}
