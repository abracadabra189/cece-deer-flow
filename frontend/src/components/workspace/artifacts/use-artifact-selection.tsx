"use client";

import {
  CopyIcon,
  MessageSquareTextIcon,
  PencilIcon,
  QuoteIcon,
  XIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  artifactSelectionContext,
  MAX_SELECTION_LENGTH,
  sourceSelectionOffsets,
  type SourceSelection,
} from "@/core/artifacts/selection";
import { readArtifactSelection } from "@/core/artifacts/selection-dom";
import { writeTextToClipboard } from "@/core/clipboard";
import { useI18n } from "@/core/i18n/hooks";
import { uuid } from "@/core/utils/uuid";

import { useMaybeSidecar } from "../sidecar/context";

type Selection = {
  text: string;
  range: SourceSelection | null;
  exact: SourceSelection | null;
  rect: { left: number; bottom: number };
};

export function useArtifactSelection(options: {
  filepath: string;
  threadId: string;
  ownerId?: string;
  source: string;
  revision: string | null;
  enabled: boolean;
  editable: boolean;
}) {
  const { t } = useI18n();
  const sidecar = useMaybeSidecar();
  const pending = sidecar?.artifactEdit;
  const edit =
    pending &&
    pending.filepath === options.filepath &&
    pending.threadId === options.threadId &&
    pending.ownerId === options.ownerId
      ? pending
      : null;
  const clearEdit = sidecar?.clearArtifactEdit;
  const editId = edit?.id;
  useEffect(() => {
    if (editId) return () => clearEdit?.(editId);
  }, [editId, clearEdit]);

  const [selection, setSelection] = useState<Selection | null>(null);
  useEffect(() => {
    setSelection(null);
  }, [
    options.filepath,
    options.threadId,
    options.ownerId,
    options.source,
    options.enabled,
  ]);
  useEffect(() => {
    if (!selection) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelection(null);
    };
    const dismiss = (event: Event) => {
      if (
        !(event.target instanceof Element) ||
        !event.target.closest('[data-testid="artifact-selection-toolbar"]')
      )
        setSelection(null);
    };
    document.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("scroll", dismiss, true);
    return () => {
      document.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("scroll", dismiss, true);
    };
  }, [selection]);

  const accept = (next: Selection | null) => {
    if (!options.enabled || !sidecar || !next?.text.trim()) {
      setSelection(null);
      return;
    }
    if (next.text.length > MAX_SELECTION_LENGTH) {
      setSelection(null);
      toast.error(t.artifactSelection.limit);
      return;
    }
    setSelection(next);
  };
  const dismiss = () => {
    setSelection(null);
    window.getSelection()?.removeAllRanges();
  };
  const context = selection
    ? artifactSelectionContext(
        options.filepath,
        options.source,
        selection.text,
        selection.exact ?? selection.range,
      )
    : null;
  const [markedRange, setMarkedRange] = useState<Range | null>(null);
  useEffect(() => {
    if (!editId || !markedRange) return;
    const range = markedRange;
    const marker = "cece-rewrite-selection";
    if (typeof Highlight !== "undefined" && CSS.highlights)
      CSS.highlights.set(marker, new Highlight(range));
    const frame = requestAnimationFrame(() => {
      const node = range.startContainer.parentElement;
      const viewport = node?.closest(
        '[data-testid="artifact-markdown-preview"]',
      );
      if (!viewport) return;
      const rect = range.getBoundingClientRect();
      const bounds = viewport.getBoundingClientRect();
      if (rect.bottom > bounds.bottom || rect.top < bounds.top)
        viewport.scrollTop +=
          rect.top -
          bounds.top -
          Math.max(8, (bounds.height - rect.height) / 2);
    });
    return () => {
      cancelAnimationFrame(frame);
      if (typeof CSS !== "undefined") CSS.highlights?.delete(marker);
    };
  }, [editId, markedRange]);
  const rewrite = () => {
    if (
      !selection?.exact ||
      !context ||
      !sidecar ||
      !options.editable ||
      !options.revision
    )
      return;
    const native = window.getSelection();
    setMarkedRange(
      native?.rangeCount ? native.getRangeAt(0).cloneRange() : null,
    );
    sidecar.beginArtifactEdit({
      id: uuid(),
      context,
      filepath: options.filepath,
      threadId: options.threadId,
      ownerId: options.ownerId,
      source: options.source,
      revision: options.revision,
      ...selection.exact,
    });
    dismiss();
  };

  return {
    edit,
    onTextSelection:
      options.enabled && sidecar
        ? (container: HTMLElement) =>
            accept(readArtifactSelection(container, options.source))
        : undefined,
    onSourceSelection: (
      next: (SourceSelection & { rect: Selection["rect"] }) | null,
    ) => {
      if (!next) return accept(null);
      const exact = sourceSelectionOffsets(options.source, next);
      accept({
        text: options.source.slice(exact.from, exact.to),
        range: exact,
        exact,
        rect: next.rect,
      });
    },
    toolbar:
      !edit && selection && context && sidecar && options.enabled
        ? createPortal(
            <div
              role="toolbar"
              aria-label={t.sidecar.reference}
              data-testid="artifact-selection-toolbar"
              className="cecemate-workspace-popup fixed z-50 flex max-w-[calc(100vw-16px)] flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1 text-slate-800 shadow-lg"
              style={{
                left: Math.max(
                  8,
                  Math.min(selection.rect.left, window.innerWidth - 460),
                ),
                top: Math.max(
                  8,
                  Math.min(selection.rect.bottom + 8, window.innerHeight - 90),
                ),
              }}
              onMouseDown={(event) => event.preventDefault()}
            >
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  sidecar.addContextToConversation(context);
                  dismiss();
                }}
              >
                <QuoteIcon />
                {t.sidecar.addToConversation}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  sidecar.openContext(context);
                  dismiss();
                }}
              >
                <MessageSquareTextIcon />
                {t.sidecar.askInSideChat}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={async () => {
                  try {
                    if (!(await writeTextToClipboard(selection.text))) {
                      toast.error(t.clipboard.failedToCopyToClipboard);
                      return;
                    }
                    dismiss();
                  } catch {
                    toast.error(t.clipboard.failedToCopyToClipboard);
                  }
                }}
              >
                <CopyIcon />
                复制
              </Button>
              {options.editable && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={!selection.exact}
                  title={
                    !selection.exact
                      ? t.artifactSelection.exactRequired
                      : undefined
                  }
                  onClick={rewrite}
                >
                  <PencilIcon />
                  {t.artifactSelection.rewrite}
                </Button>
              )}
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={t.common.close}
                onClick={dismiss}
              >
                <XIcon />
              </Button>
            </div>,
            document.body,
          )
        : null,
  };
}
