"use client";

import type { Message } from "@langchain/langgraph-sdk";
import { ArrowUpIcon, SparklesIcon, XIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useArtifactContent } from "@/core/artifacts/hooks";
import {
  artifactReplacement,
  applyArtifactSelectionDraft,
  MAX_REPLACEMENT_LENGTH,
  type ArtifactSelectionEdit,
} from "@/core/artifacts/selection";
import { useAuth } from "@/core/auth/AuthProvider";
import { useI18n } from "@/core/i18n/hooks";
import { isIMEComposing } from "@/lib/ime";

import { useArtifacts } from "../artifacts/context";
import { useThread } from "../messages/context";

import { useSidecar } from "./context";

export function ArtifactRewriteReview({
  edit,
  messages,
  disabled,
  onCancel,
  onSubmit,
  interaction,
  running,
  failed,
}: {
  edit: ArtifactSelectionEdit;
  messages: Message[];
  disabled: boolean;
  onCancel: () => void;
  running: boolean;
  failed: boolean;
  interaction: ReactNode;
  onSubmit: (text: string) => Promise<void>;
}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const { thread } = useThread();
  const sidecar = useSidecar();
  const clearArtifactEdit = sidecar.clearArtifactEdit;
  const { drafts, setDrafts } = useArtifacts();
  const authorized =
    edit.ownerId === user?.id && edit.threadId === sidecar.parentThreadId;
  const artifact = useArtifactContent({
    filepath: edit.filepath,
    threadId: edit.threadId,
    enabled: authorized,
  });
  const canApply =
    authorized &&
    !disabled &&
    !thread.isLoading &&
    !artifact.isLoading &&
    !artifact.error &&
    artifact.sha256 === edit.revision;
  const draft = drafts[edit.filepath];
  const changed =
    !draft ||
    draft.conflict ||
    draft.draftContent !== edit.source ||
    draft.baselineSha256 !== edit.revision ||
    (artifact.sha256 !== undefined && artifact.sha256 !== edit.revision);
  const [prompt, setPrompt] = useState("");
  const [lastPrompt, setLastPrompt] = useState("");
  const [manual, setManual] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [rejected, setRejected] = useState(false);
  const submitting = useRef(false);
  const candidate = artifactReplacement(messages, edit.id);
  const replacement = manual ?? candidate ?? "";
  const blocked = disabled || pending || changed || thread.isLoading;
  useEffect(() => {
    if (!authorized) clearArtifactEdit(edit.id);
  }, [authorized, clearArtifactEdit, edit.id]);
  if (!authorized) return null;

  const submit = async (value: string) => {
    const text = value.trim();
    if (blocked || submitting.current || !text) return;
    submitting.current = true;
    setPending(true);
    setRejected(false);
    try {
      await onSubmit(text);
      setLastPrompt(text);
      setManual(null);
      setPrompt("");
    } catch {
      setRejected(true);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  };
  const apply = () => {
    if (
      !canApply ||
      blocked ||
      !replacement.trim() ||
      !applyArtifactSelectionDraft(draft, edit, replacement)
    ) {
      toast.error(t.artifactSelection.changed);
      return;
    }
    setDrafts((current) => {
      const updated = applyArtifactSelectionDraft(
        current[edit.filepath],
        edit,
        replacement,
      );
      return updated ? { ...current, [edit.filepath]: updated } : current;
    });
    onCancel();
    toast.success(t.artifactSelection.applied);
  };
  return (
    <section
      data-testid="artifact-rewrite-review"
      aria-label="AI 改写"
      className="max-h-[40%] shrink-0 space-y-2 overflow-y-auto border-t border-blue-100 bg-white px-4 py-3 text-sm text-slate-800"
    >
      <header className="flex items-center gap-2">
        <SparklesIcon className="size-4 shrink-0 text-blue-600" />
        <span className="sr-only">{edit.context.label}</span>
        <strong className="shrink-0 font-medium">AI 改写</strong>
        <span
          className="min-w-0 flex-1 truncate text-xs text-slate-500"
          title={edit.context.content}
        >
          {edit.context.content}
        </span>
        <button
          type="button"
          aria-label="关闭改写"
          className="rounded-md p-1 text-slate-500 hover:bg-slate-100"
          onClick={onCancel}
        >
          <XIcon className="size-4" />
        </button>
      </header>
      {changed && (
        <p role="alert" className="text-red-600">
          {t.artifactSelection.changed}
        </p>
      )}
      {interaction ? (
        <div className="flex h-52 flex-col">{interaction}</div>
      ) : (
        <>
          {(running || pending) && (
            <div role="status" className="text-xs text-blue-600">
              正在改写…
            </div>
          )}
          {(failed || rejected) && (
            <p role="alert" className="text-red-600">
              改写失败，请重试。
            </p>
          )}
          {candidate !== null && !failed && (
            <Textarea
              aria-label={t.artifactSelection.replacement}
              className="max-h-36 min-h-16 resize-y border-blue-100 text-sm"
              value={replacement}
              maxLength={MAX_REPLACEMENT_LENGTH}
              readOnly={blocked}
              onChange={(e) => setManual(e.target.value)}
            />
          )}
          {lastPrompt &&
            !running &&
            !pending &&
            !failed &&
            candidate === null && (
              <p role="status" className="text-xs text-slate-500">
                未获得可替换的文字，请调整要求后重试。
              </p>
            )}
          <form
            className="flex items-center gap-2 rounded-xl border border-slate-200 px-2 focus-within:border-blue-400"
            onSubmit={(e) => {
              e.preventDefault();
              void submit(prompt);
            }}
          >
            <textarea
              rows={1}
              className="max-h-24 min-h-9 min-w-0 flex-1 resize-none py-2 text-sm outline-none"
              aria-label="改写要求"
              placeholder={candidate ? "继续调整…" : "请输入改写要求…"}
              value={prompt}
              disabled={blocked}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !isIMEComposing(e)) {
                  e.preventDefault();
                  void submit(prompt);
                }
              }}
            />
            <button
              type="submit"
              aria-label="发送改写要求"
              disabled={!prompt.trim() || blocked}
              className="rounded-full bg-blue-600 p-1 text-white disabled:opacity-40"
            >
              <ArrowUpIcon className="size-4" />
            </button>
          </form>
          <div className="flex flex-wrap items-center gap-1">
            {lastPrompt ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={blocked}
                onClick={() => void submit(lastPrompt)}
              >
                重新生成
              </Button>
            ) : (
              ["润色", "精简", "扩写", "更专业"].map((item) => (
                <Button
                  type="button"
                  key={item}
                  disabled={blocked}
                  size="sm"
                  variant="ghost"
                  onClick={() => void submit(item)}
                >
                  {item}
                </Button>
              ))
            )}
            <Button
              type="button"
              className="ml-auto"
              size="sm"
              variant="ghost"
              onClick={onCancel}
            >
              取消
            </Button>
            {candidate !== null && (
              <Button
                type="button"
                className="rounded-lg bg-blue-600 text-white hover:bg-blue-700"
                size="sm"
                onClick={apply}
                disabled={
                  !canApply ||
                  blocked ||
                  failed ||
                  rejected ||
                  !replacement.trim()
                }
              >
                替换原文
              </Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
