import { createContext, type ReactNode } from "react";

// Only normal workspace replies opt in. Context reaches previously memoized
// Streamdown blocks when message bindings arrive after their Markdown.
export const McpChatContext = createContext(false);
export const McpMessageContext = createContext<string | null | undefined>(
  undefined,
);
export const McpRendererContext = createContext<
  (messageId: string, index: number, key: string) => ReactNode
>(() => null);
