import { writeTextToClipboard } from "@/core/clipboard";
import type { ConversationReference } from "@/core/conversation-references";
import {
  buildWorkerReferenceMetadata,
  WORKER_REFERENCES_KWARG,
  type WorkerReference,
  workerDisplayTitle,
} from "@/core/coordination/references";
import { type TaskSummary } from "@/core/coordination/types";
import {
  extensionMentionId,
  parseExtensionMention,
} from "@/core/extensions/mentions";

export const MAX_EXPLICIT_SKILLS = 16;
export const INLINE_REFERENCE_CLIPBOARD_TYPE =
  "application/x-cecemate-reference-text";
const inlineReferenceClipboardAttribute = "data-cecemate-reference-copy";

export type InlineReference = {
  kind:
    | "skill"
    | "file"
    | "attachment"
    | "artifact"
    | "conversation"
    | "worker"
    | "extension";
  id: string;
  label: string;
  start: number;
  end: number;
};

export type ReferenceImagePreviewResolver = (
  reference: InlineReference,
) => string | null;

const pattern =
  /@\[([^\]]*)\]\(ref:(skill|file|attachment|artifact|conversation|extension|worker):([^)]*)\)/g;
const promptPlaceholderPattern = /\[[^\[\]\r\n]+\]/g;
const referenceCaretBoundarySelector = "[data-reference-caret-boundary]";
const referenceCaretMarker = "\u200B";

function appendPromptText(parent: DocumentFragment, text: string) {
  let end = 0;
  for (const match of text.matchAll(promptPlaceholderPattern)) {
    parent.append(document.createTextNode(text.slice(end, match.index)));
    const placeholder = document.createElement("span");
    placeholder.className = "cecemate-prompt-placeholder";
    placeholder.dataset.promptPlaceholder = "true";
    placeholder.textContent = match[0];
    parent.append(placeholder);
    end = match.index + match[0].length;
  }
  parent.append(document.createTextNode(text.slice(end)));
}

export function referenceToken(
  kind: InlineReference["kind"],
  id: string,
  label: string,
) {
  const encode = (value: string) =>
    encodeURIComponent(value.replace(/[\uD800-\uDFFF]/gu, "\uFFFD")).replace(
      /[!'()*]/g,
      (char) => `%${char.charCodeAt(0).toString(16)}`,
    );
  return `@[${encode(label)}](ref:${kind}:${encode(id)})`;
}

export function inlineReferences(text: string): InlineReference[] {
  const result: InlineReference[] = [];
  for (const match of text.matchAll(pattern)) {
    try {
      result.push({
        kind: match[2] as InlineReference["kind"],
        id: decodeURIComponent(match[3]!),
        label: decodeURIComponent(match[1]!),
        start: match.index,
        end: match.index + match[0].length,
      });
    } catch {
      /* Malformed pasted text remains ordinary text. */
    }
  }
  return result;
}

export function findUniqueTextOutsideReferences(draft: string, text: string) {
  if (!text) return;
  const references = inlineReferences(draft);
  let match: number | undefined;
  let start = draft.indexOf(text);
  while (start !== -1) {
    const end = start + text.length;
    if (!references.some((ref) => start < ref.end && end > ref.start)) {
      if (match !== undefined) return;
      match = start;
    }
    start = draft.indexOf(text, start + 1);
  }
  return match;
}

function* readableReferenceSpans(text: string) {
  let offset = 0;
  for (const reference of inlineReferences(text)) {
    const readable = `@${reference.label}`;
    const start = reference.start + offset;
    const end = start + readable.length;
    yield { reference, readable, span: { start, end } };
    offset += readable.length - (reference.end - reference.start);
  }
}

export function readableReferences(text: string) {
  let value = "";
  let cursor = 0;
  for (const { reference, readable } of readableReferenceSpans(text)) {
    value += text.slice(cursor, reference.start) + readable;
    cursor = reference.end;
  }
  return value + text.slice(cursor);
}

const referenceLabelEnd = "(?![\\p{L}\\p{M}\\p{N}_-])";
const escapeRegex = (text: string) =>
  text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function polishReferenceParts(text: string) {
  const parts = [...readableReferenceSpans(text)];
  if (!parts.length) return [];
  const identities = new Map<string, string>();
  const protectedLabels = new Set<string>();
  const labelsAt = new Map<number, string>();
  for (const {
    reference: { kind, id, label },
    span,
  } of parts) {
    const identity = `${kind}:${id}`;
    const first = identities.get(label);
    labelsAt.set(span.start, label);
    if (first === undefined) identities.set(label, identity);
    if (kind === "worker" || (first !== undefined && first !== identity)) {
      protectedLabels.add(label);
    }
  }
  const readable = readableReferences(text);
  for (const label of identities.keys()) {
    if (protectedLabels.has(label)) continue;
    const matches = readable.matchAll(
      new RegExp(`(?=@${escapeRegex(label)}${referenceLabelEnd})`, "gu"),
    );
    for (const { index } of matches) {
      // A longer selected label is handled by longest-first restoration.
      if (!labelsAt.get(index)?.startsWith(label)) {
        protectedLabels.add(label);
        break;
      }
    }
  }
  let prefix = "DEERFLOW_REF_";
  while (readable.includes(prefix)) prefix += "_";
  let index = 0;
  return parts.map(({ reference }) => ({
    reference,
    placeholder: protectedLabels.has(reference.label)
      ? `[[${prefix}${++index}]]`
      : null,
  }));
}

export function polishTextWithReferences(original: string) {
  let value = "";
  let cursor = 0;
  for (const { reference, placeholder } of polishReferenceParts(original)) {
    value += original.slice(cursor, reference.start);
    value += placeholder ?? `@${reference.label}`;
    cursor = reference.end;
  }
  return value + original.slice(cursor);
}

/** Restore exact placeholders and readable labels without guessing between IDs. */
export function restoreReferenceLabels(original: string, rewritten: string) {
  if (inlineReferences(rewritten).length) return null;
  const remaining: InlineReference[] = [];
  const placeholders = new Map<string, InlineReference>();
  for (const { reference, placeholder } of polishReferenceParts(original)) {
    if (placeholder === null) remaining.push(reference);
    else {
      if (rewritten.split(placeholder).length !== 2) return null;
      placeholders.set(placeholder, reference);
    }
  }
  const labels = [...new Set(remaining.map((ref) => ref.label))]
    .sort((a, b) => b.length - a.length)
    .map(escapeRegex);
  const alternatives = [...placeholders.keys()].map(escapeRegex);
  if (labels.length)
    alternatives.push(`@(?:${labels.join("|")})${referenceLabelEnd}`);
  if (!alternatives.length) return rewritten;

  const restored = rewritten.replace(
    new RegExp(alternatives.join("|"), "gu"),
    (label) => {
      const exact = placeholders.get(label);
      if (exact) {
        placeholders.delete(label);
        return referenceToken(exact.kind, exact.id, exact.label);
      }
      const index = remaining.findIndex((ref) => `@${ref.label}` === label);
      if (index < 0) return label;
      const [ref] = remaining.splice(index, 1);
      return referenceToken(ref!.kind, ref!.id, ref!.label);
    },
  );
  if (placeholders.size) return null;
  // A rewrite may omit a label; retain that explicit selection in draft order.
  return [
    ...remaining.map((ref) => referenceToken(ref.kind, ref.id, ref.label)),
    restored,
  ].join(" ");
}

export function textWithoutReferences(text: string) {
  let value = text;
  for (const reference of inlineReferences(text).reverse()) {
    value = value.slice(0, reference.start) + value.slice(reference.end);
  }
  return value;
}

export function readReferenceEditor(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE)
    return (node.textContent ?? "").replaceAll(referenceCaretMarker, "");
  if (node instanceof HTMLElement) {
    if (node.dataset.referenceCaretBoundary !== undefined) {
      return Array.from(node.childNodes, readReferenceEditor)
        .join("")
        .replaceAll(referenceCaretMarker, "");
    }
    if (node.dataset.reference) return node.dataset.reference;
    if (node.tagName === "BR") return "\n";
  }
  return Array.from(node.childNodes, readReferenceEditor).join("");
}

export function selectedReferenceEditorText(root: HTMLElement): string | null {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (
    !root.contains(range.startContainer) ||
    !root.contains(range.endContainer)
  )
    return null;
  const text = readReferenceEditor(range.cloneContents());
  return inlineReferences(text).length ? text : null;
}

export function selectReferenceToken(token: HTMLElement) {
  const range = document.createRange();
  range.selectNode(token);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

export function referenceEditorClipboardHtml(text: string) {
  const wrapper = document.createElement("span");
  wrapper.setAttribute(
    inlineReferenceClipboardAttribute,
    encodeURIComponent(text),
  );
  wrapper.textContent = readableReferences(text);
  return wrapper.outerHTML;
}

/**
 * Copy reference-rich composer text while retaining a readable plain-text
 * representation for destinations that do not understand CeCeMate chips.
 */
export async function writeReferenceTextToClipboard(text: string) {
  const plainText = readableReferences(text);
  if (!inlineReferences(text).length) {
    return writeTextToClipboard(plainText);
  }

  if (
    typeof navigator.clipboard?.write === "function" &&
    typeof globalThis.ClipboardItem === "function"
  ) {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/plain": new Blob([plainText], { type: "text/plain" }),
          "text/html": new Blob([referenceEditorClipboardHtml(text)], {
            type: "text/html",
          }),
        }),
      ]);
      return true;
    } catch {
      // Fall back to readable text when rich clipboard writes are unavailable.
    }
  }

  return writeTextToClipboard(plainText);
}

export function readReferenceClipboard(data: DataTransfer): string | null {
  const customText = data.getData(INLINE_REFERENCE_CLIPBOARD_TYPE);
  if (inlineReferences(customText).length) return customText;

  const html = data.getData("text/html");
  if (!html) return null;
  const template = document.createElement("template");
  template.innerHTML = html;
  const encoded = template.content
    .querySelector(`[${inlineReferenceClipboardAttribute}]`)
    ?.getAttribute(inlineReferenceClipboardAttribute);
  if (!encoded) return null;
  try {
    const text = decodeURIComponent(encoded);
    return inlineReferences(text).length ? text : null;
  } catch {
    return null;
  }
}

function referenceOffset(root: HTMLElement, range: Range) {
  const before = range.cloneRange();
  before.selectNodeContents(root);
  before.setEnd(range.endContainer, range.endOffset);
  return readReferenceEditor(before.cloneContents()).length;
}

export function referenceSelection(
  root: HTMLElement,
  selection = window.getSelection(),
) {
  if (!selection?.rangeCount) return;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.commonAncestorContainer)) return;
  const before = range.cloneRange();
  before.selectNodeContents(root);
  before.setEnd(range.startContainer, range.startOffset);
  const start = readReferenceEditor(before.cloneContents()).length;
  return {
    start,
    end: range.collapsed
      ? start
      : start + readReferenceEditor(range.cloneContents()).length,
  };
}

export function referenceCaret(root: HTMLElement): number | null {
  const selection = window.getSelection();
  if (!selection?.isCollapsed || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.endContainer)) return null;
  return referenceOffset(root, range);
}

function focusReferenceBoundary(root: HTMLElement, boundary: HTMLElement) {
  root.focus({ preventScroll: true });
  const range = document.createRange();
  const marker = boundary.firstChild;
  if (marker?.nodeType === Node.TEXT_NODE)
    range.setStart(marker, marker.textContent?.length ?? 0);
  else range.selectNodeContents(boundary);
  range.collapse(true);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

function createReferenceCaretBoundary(
  root: HTMLElement,
  offset: number,
  side: "before" | "after",
) {
  const boundary = document.createElement("span");
  boundary.className = "cecemate-reference-caret-boundary";
  boundary.dataset.referenceCaretBoundary = side;
  boundary.dataset.referenceCaretOffset = String(offset);
  boundary.setAttribute("aria-hidden", "true");
  boundary.textContent = referenceCaretMarker;
  boundary.addEventListener("mousedown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    focusReferenceBoundary(root, boundary);
  });
  return boundary;
}

function referenceCaretBoundaryOffsets(
  text: string,
  references: InlineReference[],
) {
  const offsets: number[] = [];
  let previousEnd = 0;
  for (const reference of references) {
    if (reference.start === previousEnd) offsets.push(reference.start);
    previousEnd = reference.end;
  }
  if (references.length > 0 && previousEnd === text.length) {
    offsets.push(previousEnd);
  }
  return offsets;
}

/** Select the adjacent object so native deletion also retains browser undo. */
export function selectReferenceForDeletion(
  root: HTMLElement,
  key: "Backspace" | "Delete",
): boolean {
  const caret = referenceCaret(root);
  if (caret === null) return false;
  for (const token of root.querySelectorAll<HTMLElement>("[data-reference]")) {
    const before = document.createRange();
    before.selectNodeContents(root);
    before.setEndBefore(token);
    const start = readReferenceEditor(before.cloneContents()).length;
    const boundary =
      key === "Backspace" ? start + token.dataset.reference!.length : start;
    if (caret !== boundary) continue;
    const range = document.createRange();
    range.selectNode(token);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    return true;
  }
  return false;
}

export function focusReferenceAt(
  root: HTMLElement,
  offset: number,
  end = offset,
) {
  const boundaries = Array.from(
    root.querySelectorAll<HTMLElement>(referenceCaretBoundarySelector),
  ).filter(
    (boundary) => Number(boundary.dataset.referenceCaretOffset) === offset,
  );
  const boundary =
    boundaries.find(
      (candidate) =>
        candidate.dataset.referenceCaretBoundary ===
        (offset === 0 ? "before" : "after"),
    ) ?? boundaries[0];
  if (boundary && end === offset) {
    focusReferenceBoundary(root, boundary);
    return;
  }

  root.focus();
  const range = document.createRange();
  range.selectNodeContents(root);
  range.collapse(false);
  const locate = (position: number) => {
    const cursor = document.createRange();
    cursor.selectNodeContents(root);
    cursor.collapse(false);
    for (const node of root.childNodes) {
      const length = readReferenceEditor(node).length;
      if (position <= length) {
        if (node.nodeType === Node.TEXT_NODE) cursor.setStart(node, position);
        else if (position === 0) cursor.setStartBefore(node);
        else cursor.setStartAfter(node);
        break;
      }
      position -= length;
    }
    return cursor;
  };
  const start = locate(offset);
  const finish = end === offset ? start : locate(end);
  range.setStart(start.startContainer, start.startOffset);
  range.setEnd(finish.startContainer, finish.startOffset);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

function caretRangeAtPoint(x: number, y: number) {
  const point = document.caretPositionFromPoint?.(x, y);
  if (!point) return document.caretRangeFromPoint?.(x, y);
  const range = document.createRange();
  range.setStart(point.offsetNode, point.offset);
  range.collapse(true);
  return range;
}

/** Resolve blank space against the browser's actual lines, including soft wraps. */
export function focusReferenceAtPoint(root: HTMLElement, x: number, y: number) {
  const box = root.parentElement?.getBoundingClientRect();
  const range =
    box && y < box.bottom
      ? caretRangeAtPoint(
          Math.max(box.left, Math.min(x, box.right - 1)),
          Math.max(box.top, y),
        )
      : null;
  // The inline polish button follows the editor. Hits there mean end of text.
  if (!range || !root.contains(range.startContainer)) {
    focusReferenceAt(root, readReferenceEditor(root).length);
    return;
  }

  const node = range.startContainer;
  const element = node instanceof Element ? node : node.parentElement;
  const chip = element?.closest("[data-reference]");
  if (chip) {
    if (x <= chip.getBoundingClientRect().left) range.setStartBefore(chip);
    else range.setStartAfter(chip);
    range.collapse(true);
  }
  if (chip || node.nodeType !== Node.TEXT_NODE) {
    focusReferenceAt(root, referenceOffset(root, range));
    return;
  }

  // A soft wrap shares one offset across two lines. Native End keeps the
  // caret on the upper line instead of painting it at the next line's start.
  const [end, start] = range.getClientRects();
  const selection = window.getSelection();
  root.focus({ preventScroll: true });
  if (
    end &&
    start &&
    end.top < start.top &&
    y < start.top &&
    range.startOffset > 0 &&
    selection?.modify
  ) {
    selection.collapse(node, range.startOffset - 1);
    selection.modify("move", "forward", "lineboundary");
    return;
  }
  selection?.collapse(node, range.startOffset);
}

/** Treat each atomic reference chip as one keyboard navigation step. */
export function moveReferenceCaretAcrossChip(
  root: HTMLElement,
  direction: "left" | "right",
) {
  const selection = window.getSelection();
  if (!selection?.isCollapsed) return false;
  const caret = referenceCaret(root);
  if (caret === null) return false;
  const references = inlineReferences(readReferenceEditor(root));
  const reference =
    direction === "right"
      ? references.find((candidate) => candidate.start === caret)
      : [...references].reverse().find((candidate) => candidate.end === caret);
  if (!reference) return false;
  focusReferenceAt(
    root,
    direction === "right" ? reference.end : reference.start,
  );
  return true;
}

function referenceFileIcon(label: string) {
  const extension = label.split(".").pop()?.toLowerCase();
  if (["doc", "docx"].includes(extension ?? "")) return "file-word.svg";
  if (extension === "pdf") return "file-pdf.svg";
  if (["xls", "xlsx", "csv"].includes(extension ?? "")) {
    return "file-excel.svg";
  }
  if (["png", "jpg", "jpeg", "gif", "webp", "svg"].includes(extension ?? "")) {
    return "file-image.svg";
  }
  if (
    ["js", "jsx", "ts", "tsx", "html", "css", "json"].includes(extension ?? "")
  ) {
    return "file-code.svg";
  }
  return "file-generic.svg";
}

export function renderReferenceEditor(
  root: HTMLElement,
  text: string,
  resolveImagePreview?: ReferenceImagePreviewResolver,
) {
  const references = inlineReferences(text);
  const placeholderCount = [...text.matchAll(promptPlaceholderPattern)].length;
  const previewUrls = new Map(
    references.map((reference) => [
      `${reference.kind}:${reference.id}`,
      resolveImagePreview?.(reference) ?? null,
    ]),
  );
  const previewKey = JSON.stringify([...previewUrls]);
  const boundaryOffsets = referenceCaretBoundaryOffsets(text, references);
  const renderedBoundaries = Array.from(
    root.querySelectorAll<HTMLElement>(referenceCaretBoundarySelector),
  );
  if (
    readReferenceEditor(root) === text &&
    renderedBoundaries.length === boundaryOffsets.length &&
    renderedBoundaries.every(
      (boundary, index) =>
        Number(boundary.dataset.referenceCaretOffset) ===
          boundaryOffsets[index] &&
        boundary.textContent === referenceCaretMarker,
    ) &&
    root.dataset.referencePreviewKey === previewKey &&
    root.dataset.promptPlaceholderCount === String(placeholderCount)
  ) {
    return;
  }
  const caret = referenceCaret(root);
  const fragment = document.createDocumentFragment();
  let end = 0;
  for (const ref of references) {
    const precedingText = text.slice(end, ref.start);
    appendPromptText(fragment, precedingText);
    if (precedingText.length === 0) {
      fragment.append(createReferenceCaretBoundary(root, ref.start, "before"));
    }
    const token = document.createElement("span");
    token.contentEditable = "false";
    token.dataset.reference = text.slice(ref.start, ref.end);
    token.dataset.referenceKind = ref.kind;
    token.dataset.testid =
      ref.kind === "worker"
        ? "worker-reference-chip"
        : ref.kind === "file"
          ? "project-attachment-chip"
          : ref.kind === "attachment"
            ? "inline-attachment-chip"
            : ref.kind === "artifact"
              ? "artifact-reference-chip"
              : ref.kind === "conversation"
                ? "conversation-reference-chip"
                : ref.kind === "extension"
                  ? "extension-mention-chip"
                  : "inline-skill-reference";
    token.className =
      "cecemate-reference-chip inline-flex items-center gap-1 align-baseline font-medium " +
      (ref.kind === "file" || ref.kind === "attachment"
        ? "cursor-pointer select-none "
        : "select-all ") +
      (ref.kind === "skill"
        ? "text-blue-600 dark:text-blue-400"
        : ref.kind === "file"
          ? "text-rose-600 dark:text-rose-400"
          : ref.kind === "attachment"
            ? "text-slate-700 dark:text-slate-300"
            : ref.kind === "artifact"
              ? "text-rose-600 dark:text-rose-400"
              : ref.kind === "extension"
                ? "text-teal-600 dark:text-teal-400"
                : "text-violet-600 dark:text-violet-400");
    if (ref.kind === "file" || ref.kind === "attachment") {
      token.addEventListener("mousedown", (event) => event.preventDefault());
    } else if (ref.kind === "skill") {
      token.addEventListener("mousedown", (event) => {
        if (
          event.button !== 0 ||
          (event.target instanceof Element && event.target.closest("button"))
        )
          return;
        event.preventDefault();
        selectReferenceToken(token);
      });
    }
    const icon = document.createElement("img");
    icon.alt = "";
    icon.setAttribute("aria-hidden", "true");
    icon.className = "cecemate-reference-chip-icon";
    icon.src =
      ref.kind === "skill"
        ? "/images/cecemate-home/file-skill.svg"
        : `/images/cecemate-home/${
            ref.kind === "attachment" ||
            ref.kind === "artifact" ||
            ref.kind === "file"
              ? referenceFileIcon(ref.label)
              : "model-generic.svg"
          }`;
    const removable =
      ref.kind === "skill" ||
      ref.kind === "file" ||
      ref.kind === "attachment" ||
      ref.kind === "artifact";
    token.dataset.removable = removable ? "true" : "false";
    token.append(icon);
    if (removable) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "cecemate-reference-chip-remove";
      remove.setAttribute("aria-label", `移除${ref.label}`);
      const removeIcon = document.createElement("img");
      removeIcon.alt = "";
      removeIcon.src = "/images/cecemate-home/chip-remove.svg";
      remove.append(removeIcon);
      remove.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        token.remove();
        root.dispatchEvent(
          new InputEvent("input", {
            bubbles: true,
            inputType: "deleteContentBackward",
          }),
        );
        root.focus();
      });
      token.append(remove);
    }
    const label = document.createElement("span");
    label.className = "cecemate-reference-chip-label";
    label.textContent = ref.label;
    token.append(label);
    const previewUrl = previewUrls.get(`${ref.kind}:${ref.id}`);
    if (previewUrl) {
      token.dataset.imagePreview = "true";
      const preview = document.createElement("span");
      preview.className = "cecemate-reference-image-preview";
      preview.setAttribute("role", "tooltip");
      const previewImage = document.createElement("img");
      previewImage.alt = `${ref.label}预览`;
      previewImage.src = previewUrl;
      preview.append(previewImage);
      const positionImagePreview = () => {
        const tokenRect = token.getBoundingClientRect();
        const previewWidth = 280;
        const previewHeight = 261;
        const viewportPadding = 8;
        preview.style.left = `${Math.min(
          Math.max(viewportPadding, tokenRect.left),
          Math.max(
            viewportPadding,
            window.innerWidth - previewWidth - viewportPadding,
          ),
        )}px`;
        preview.style.top = `${Math.max(
          viewportPadding,
          tokenRect.top - previewHeight - 8,
        )}px`;
      };
      token.addEventListener("mouseenter", positionImagePreview);
      token.addEventListener("focusin", positionImagePreview);
      token.append(preview);
    }
    token.setAttribute("aria-label", `@${ref.label}`);
    fragment.append(token);
    end = ref.end;
  }
  const trailingText = text.slice(end);
  appendPromptText(fragment, trailingText);
  if (references.length > 0 && trailingText.length === 0) {
    fragment.append(createReferenceCaretBoundary(root, end, "after"));
  }
  root.replaceChildren(fragment);
  root.dataset.referencePreviewKey = previewKey;
  root.dataset.promptPlaceholderCount = String(placeholderCount);
  if (caret !== null) focusReferenceAt(root, Math.min(caret, text.length));
}

export function reconcileConversationReferences(
  text: string,
  known: ConversationReference[],
  capability: {
    enabled: boolean;
    maxReferences: number;
    isLoading: boolean;
    isSuccess: boolean;
  },
  threadId: string,
): {
  text: string;
  references: ConversationReference[];
  edits: Array<{ start: number; end: number; delta: number }>;
} {
  const edits: Array<{ start: number; end: number; delta: number }> = [];
  // Only a successful discovery may destructively normalize the draft.
  // Preserve known metadata while pending/failed, including across editor changes.
  if (!capability.isSuccess || capability.isLoading) {
    const ids = new Set(
      inlineReferences(text)
        .filter((ref) => ref.kind === "conversation")
        .map((ref) => ref.id),
    );
    return {
      text,
      references: known.filter((ref) => ids.has(ref.threadId)),
      edits,
    };
  }
  const references = new Map<string, ConversationReference>();
  const limit = capability.enabled ? capability.maxReferences : 0;
  const tokens = inlineReferences(text).filter(
    (ref) => ref.kind === "conversation",
  );
  for (const ref of tokens) {
    if (
      !ref.id ||
      ref.id === threadId ||
      references.has(ref.id) ||
      references.size >= limit
    )
      continue;
    references.set(
      ref.id,
      known.find((item) => item.threadId === ref.id) ?? {
        threadId: ref.id,
        title: ref.label,
      },
    );
  }
  // Disabled, self, and over-limit references become honest ordinary text.
  for (const ref of tokens.reverse()) {
    if (references.has(ref.id)) continue;
    const { start, end, label } = ref;
    const replacement = `@${label}`;
    edits.push({ start, end, delta: replacement.length - (end - start) });
    text = text.slice(0, start) + replacement + text.slice(end);
  }
  return { text, references: [...references.values()], edits };
}

/** Only references still present in the draft are submitted. */
export function extensionMentionMetadata(text: string) {
  const references = new Map<
    string,
    NonNullable<ReturnType<typeof parseExtensionMention>>
  >();
  for (const ref of inlineReferences(text)) {
    if (ref.kind !== "extension") continue;
    const mention = parseExtensionMention(ref.id, ref.label);
    if (mention) references.set(extensionMentionId(mention), mention);
  }
  return references.size
    ? { extension_mentions: [...references.values()] }
    : {};
}

export function workerReferenceMetadata(
  text: string,
  tasks?: readonly TaskSummary[],
  untitledFallback = "",
) {
  const workers = new Map<string, WorkerReference>();
  for (const { reference, span } of readableReferenceSpans(text)) {
    if (reference.kind !== "worker") continue;
    const existing = workers.get(reference.id);
    if (existing) {
      if (existing.title === reference.label && reference.label) {
        (existing.mentionSpans ??= []).push(span);
      }
      continue;
    }
    const item = tasks?.find(({ task }) => task.id === reference.id);
    const title = reference.label.trim()
      ? reference.label
      : item
        ? workerDisplayTitle(item, untitledFallback)
        : untitledFallback;
    workers.set(reference.id, {
      taskId: reference.id,
      title,
      workerThreadId: item?.assignment?.thread_id,
      ...(reference.label && title === reference.label
        ? { mentionSpans: [span] }
        : {}),
    });
  }
  const references = buildWorkerReferenceMetadata([...workers.values()]);
  return references.length ? { [WORKER_REFERENCES_KWARG]: references } : {};
}
