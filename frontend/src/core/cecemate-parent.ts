export const CECEMATE_PARENT_MESSAGE_SOURCE = "cecemate" as const;

export type CeceMateParentMessage =
  | {
      type: "cecemate:ready";
      version: 1;
    }
  | {
      type: "cecemate:ask:accepted" | "cecemate:ask:submitted";
      version: 1;
      requestId: string;
    }
  | {
      type: "cecemate:ask:failed";
      version: 1;
      requestId: string;
      code: string;
    }
  | {
      type: "cecemate:navigate";
      target: "mcp-service";
      path: string;
    };

export function getCeceMateParentOrigin() {
  if (typeof window === "undefined" || window.parent === window) return null;

  try {
    return window.parent.location.origin;
  } catch {
    if (!document.referrer) return null;
    try {
      const origin = new URL(document.referrer).origin;
      return origin === "null" ? null : origin;
    } catch {
      return null;
    }
  }
}

export function postCeceMateParentMessage(message: CeceMateParentMessage) {
  const parentOrigin = getCeceMateParentOrigin();
  if (!parentOrigin) return false;

  window.parent.postMessage(
    {
      source: CECEMATE_PARENT_MESSAGE_SOURCE,
      ...message,
    },
    parentOrigin,
  );
  return true;
}

export function notifyCeceMateParentReady() {
  return postCeceMateParentMessage({
    type: "cecemate:ready",
    version: 1,
  });
}
