"use client";

import { ArrowLeftIcon, ArrowRightIcon, CornerUpLeftIcon } from "lucide-react";
import {
  type ReactNode,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";

import { Button } from "@/components/ui/button";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  collectMcpMessages,
  resolveMcpTurns,
  type McpReference,
  type McpOccurrence,
} from "@/core/citations/mcp";
import { type McpScope, useMcpBindings } from "@/core/citations/mcp-queries";
import { useI18n } from "@/core/i18n/hooks";
import { type MessageGroup } from "@/core/messages/utils";
import { cn } from "@/lib/utils";

import { McpChatContext, McpRendererContext } from "./mcp-context";
import { McpEvidence, McpMetadata } from "./mcp-evidence";

type Props = McpScope & {
  groups: readonly MessageGroup[];
  children: ReactNode;
  isLoading: boolean;
  onJump: (groupIndex: number) => void;
};

type Selection = { messageId: string; index: number; sourceId: string };

function anchorId(prefix: string, location: McpOccurrence) {
  return prefix + "-" + location.messageId + "-" + location.index;
}

export function McpSourcesProvider(props: Props) {
  return (
    <ThreadSources
      key={JSON.stringify([props.viewerId, props.threadId])}
      {...props}
    />
  );
}

function ThreadSources({
  groups,
  children,
  viewerId,
  threadId,
  isLoading,
  onJump,
}: Props) {
  const scope = { viewerId, threadId };
  const prefix = useId();
  const cache = useMemo(() => new WeakMap<object, string[]>(), []);
  const messages = useMemo(
    () => collectMcpMessages(groups, cache),
    [groups, cache],
  );
  const bindings = useMcpBindings(
    scope,
    messages.map((m) => m.id),
    isLoading,
  );
  const turns = resolveMcpTurns(messages, bindings);
  const failed = new Set(
    bindings.filter((b) => b.lookupFailed).map((b) => b.message_id),
  );
  const unavailable = new Map(
    bindings
      .filter(
        (binding) =>
          binding.status !== "pending" && binding.unavailable_keys?.length,
      )
      .map((binding) => [
        binding.message_id,
        new Set(binding.unavailable_keys),
      ]),
  );
  const [selection, select] = useState<Selection | null>(null);
  const [target, setTarget] = useState<McpOccurrence | null>(null);
  const turn = selection ? turns.get(selection.messageId) : undefined;
  const current = turn?.find((ref) => ref.source.id === selection?.sourceId);
  const position =
    current?.occurrences.findIndex(
      (o) =>
        o.messageId === selection?.messageId && o.index === selection.index,
    ) ?? -1;

  useEffect(() => {
    if (!target) return;
    let attempts = 0;
    let frame = 0;
    // The virtual list takes up to four frames to mount and align its row.
    const focus = () => {
      attempts++;
      const button = document.getElementById(anchorId(prefix, target));
      if (button && attempts >= 5) {
        button.focus({ preventScroll: true });
        button.scrollIntoView?.({ block: "center" });
        setTarget(null);
      } else if (attempts < 30) frame = requestAnimationFrame(focus);
      else setTarget(null);
    };
    frame = requestAnimationFrame(focus);
    return () => cancelAnimationFrame(frame);
  }, [target, prefix]);

  function show(reference: McpReference, occurrence: McpOccurrence) {
    select({
      sourceId: reference.source.id,
      messageId: occurrence.messageId,
      index: occurrence.index,
    });
  }
  function renderCitation(messageId: string, index: number, key: string) {
    if (failed.has(messageId))
      return index === 0 ? <UnavailableCitation /> : null;
    for (const ref of turns.get(messageId) ?? []) {
      const occurrence = ref.occurrences.find(
        (o) => o.messageId === messageId && o.index === index && o.key === key,
      );
      if (occurrence)
        return (
          <Citation
            scope={scope}
            reference={ref}
            messageId={messageId}
            id={anchorId(prefix, occurrence)}
            onOpen={() => show(ref, occurrence)}
          />
        );
    }
    return unavailable.get(messageId)?.has(key) ? (
      <UnavailableCitation />
    ) : null;
  }

  return (
    <McpChatContext.Provider value>
      <McpRendererContext.Provider value={renderCitation}>
        {children}
      </McpRendererContext.Provider>
      {turn && current && position >= 0 && (
        <References
          scope={scope}
          turn={turn}
          current={current}
          position={position}
          onSelect={show}
          onClose={() => select(null)}
          onReturn={(occurrence) => {
            select(null);
            onJump(occurrence.groupIndex);
            setTarget(occurrence);
          }}
        />
      )}
    </McpChatContext.Provider>
  );
}

function UnavailableCitation() {
  const { t } = useI18n();
  return (
    <sup className="text-muted-foreground mx-1 text-xs">
      {t.citations.mcp.unavailable}
    </sup>
  );
}

function Citation({
  scope,
  reference,
  messageId,
  id,
  onOpen,
}: {
  scope: McpScope;
  reference: McpReference;
  messageId: string;
  id: string;
  onOpen: () => void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const { source, number } = reference;
  const show = () => {
    setOpen(false);
    onOpen();
  };
  return (
    <sup>
      <HoverCard
        open={open}
        onOpenChange={setOpen}
        openDelay={200}
        closeDelay={250}
      >
        <HoverCardTrigger asChild>
          <button
            type="button"
            id={id}
            className="mx-0.5 inline-flex min-w-4 cursor-pointer items-center justify-center rounded bg-blue-50 px-1 text-xs leading-4 font-semibold text-blue-700 tabular-nums hover:bg-blue-100 focus-visible:ring-2 dark:bg-blue-950 dark:text-blue-300"
            aria-haspopup="dialog"
            aria-label={
              t.citations.mcp.open +
              " " +
              number +
              " · " +
              (source.title ?? source.tool)
            }
            onClick={(event) => {
              event.stopPropagation();
              show();
            }}
          >
            {number}
          </button>
        </HoverCardTrigger>
        <HoverCardContent
          collisionPadding={12}
          className="max-h-[min(60vh,var(--radix-hover-card-content-available-height))] w-[400px] max-w-[calc(100vw-24px)] space-y-3 overflow-auto overscroll-contain"
        >
          <McpMetadata source={source} />
          {open && (
            <McpEvidence scope={scope} messageId={messageId} source={source} />
          )}
          <Button type="button" variant="outline" size="sm" onClick={show}>
            {t.citations.mcp.open}
          </Button>
        </HoverCardContent>
      </HoverCard>
    </sup>
  );
}

function References({
  scope,
  turn,
  current,
  position,
  onSelect,
  onClose,
  onReturn,
}: {
  scope: McpScope;
  turn: McpReference[];
  current: McpReference;
  position: number;
  onSelect: (reference: McpReference, location: McpOccurrence) => void;
  onClose: () => void;
  onReturn: (location: McpOccurrence) => void;
}) {
  const { t } = useI18n();
  const labels = t.citations.mcp;
  const active = useRef<HTMLButtonElement>(null);
  const { occurrences } = current;
  const location = occurrences[position]!;
  const count = occurrences.length;
  const move = (delta: number) =>
    onSelect(current, occurrences[(position + delta + count) % count]!);
  useEffect(() => {
    active.current?.focus({ preventScroll: true });
    active.current?.scrollIntoView?.({ block: "nearest" });
  }, [current.source.id]);
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <SheetContent
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          active.current?.focus();
        }}
        className="w-full gap-0 sm:max-w-xl"
      >
        <SheetHeader className="border-b">
          <SheetTitle>{labels.references}</SheetTitle>
        </SheetHeader>
        <div className="min-h-0 space-y-3 overflow-y-auto p-4">
          {turn.map((ref) => {
            const selected = ref === current;
            return (
              <section
                key={ref.source.id}
                className={cn(
                  "min-w-0 rounded-lg border",
                  selected && "border-blue-500",
                )}
              >
                <button
                  type="button"
                  ref={selected ? active : undefined}
                  aria-expanded={selected}
                  className={cn(
                    "flex w-full items-start gap-3 rounded-lg p-3 text-left text-sm font-medium [overflow-wrap:anywhere]",
                    selected && "bg-blue-50 dark:bg-blue-950",
                  )}
                  onClick={() => onSelect(ref, ref.occurrences[0]!)}
                >
                  <span className="font-semibold text-blue-700 dark:text-blue-300">
                    {ref.number}
                  </span>
                  {ref.source.title ?? ref.source.tool}
                </button>
                {selected && (
                  <div className="min-w-0 space-y-4 p-3">
                    <McpMetadata source={ref.source} />
                    <div className="flex flex-wrap items-center gap-1 border-y py-2 text-sm">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => onReturn(location)}
                      >
                        <CornerUpLeftIcon />
                        {labels.jump}
                      </Button>
                      {count > 1 && (
                        <>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            aria-label={labels.previous}
                            onClick={() => move(-1)}
                          >
                            <ArrowLeftIcon />
                          </Button>
                          <span aria-live="polite" className="tabular-nums">
                            {position + 1} / {count}
                          </span>
                          <Button
                            type="button"
                            size="icon-sm"
                            variant="ghost"
                            aria-label={labels.next}
                            onClick={() => move(1)}
                          >
                            <ArrowRightIcon />
                          </Button>
                        </>
                      )}
                    </div>
                    <McpEvidence
                      scope={scope}
                      source={ref.source}
                      messageId={location.messageId}
                    />
                  </div>
                )}
              </section>
            );
          })}
        </div>
      </SheetContent>
    </Sheet>
  );
}
