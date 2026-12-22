import type { Message } from "@langchain/langgraph-sdk";

import { getMessageCopyData } from "@/core/messages/utils";
import type { Skill } from "@/core/skills/type";
import { skillDisplayName } from "@/core/skills/visibility";

import { type InlineReference, referenceToken } from "./inline-references";

type SkillMention = { id: string; label: string; offset: number };
type MessagePart = string | Pick<SkillMention, "id" | "label">;

// Offsets address the submitted, trimmed text, not the composer's encoded tokens.
export function prepareSkillMessage(
  draft: string,
  references: InlineReference[],
) {
  const mentions: SkillMention[] = [];
  let text = "";
  let cursor = 0;
  for (const ref of references) {
    text += draft.slice(cursor, ref.start);
    cursor = ref.end;
    if (ref.kind !== "skill") {
      text += `@${ref.label}`;
      continue;
    }
    if (text.endsWith(" ")) {
      while (draft[cursor] === " ") cursor++;
      if (/^[,.!?;:，。！？；：]/u.test(draft[cursor] ?? ""))
        text = text.slice(0, -1);
    }
    mentions.push({ id: ref.id, label: ref.label, offset: text.length });
  }
  text += draft.slice(cursor);
  const leading = text.length - text.trimStart().length;
  text = text.trim();
  for (const mention of mentions) {
    mention.offset = Math.min(
      text.length,
      Math.max(0, mention.offset - leading),
    );
  }
  return {
    text: text || mentions.map(({ label }) => label).join("、"),
    metadata: {
      skill_references: [...new Set(mentions.map(({ id }) => id))],
      skill_mentions: mentions,
      ...(!text ? { skill_only: true } : {}),
    },
  };
}

export function messageSkillIds(message: Message): string[] {
  const ids: unknown = message.additional_kwargs?.skill_references;
  return Array.isArray(ids)
    ? ids.filter((id): id is string => typeof id === "string" && !!id)
    : [];
}

function isSkillMention(value: unknown): value is SkillMention {
  if (!value || typeof value !== "object") return false;
  const { id, label, offset } = value as Partial<SkillMention>;
  return (
    typeof id === "string" &&
    typeof label === "string" &&
    !!label &&
    typeof offset === "number" &&
    Number.isSafeInteger(offset) &&
    offset >= 0
  );
}

export function editedSkillMetadata(message: Message, replacement: string) {
  const stored: unknown = message.additional_kwargs?.skill_mentions;
  const ids = messageSkillIds(message);
  if (
    !ids.length ||
    !Array.isArray(stored) ||
    !stored.length ||
    !stored.every(isSkillMention)
  )
    return;
  const original = getMessageCopyData(message);
  // The plain-text editor cannot track inline anchors across a rewrite.
  // Move them to the start instead of inserting a chip in a word or emoji.
  return {
    skill_references: ids,
    skill_mentions:
      replacement === original
        ? stored
        : stored.map(({ id, label }) => ({ id, label, offset: 0 })),
    skill_only:
      replacement === original &&
      message.additional_kwargs?.skill_only === true,
  };
}

export function messageSkillParts(
  message: Message,
  content: string,
  skills: Skill[],
): MessagePart[] {
  const ids = messageSkillIds(message);
  const stored: unknown = message.additional_kwargs?.skill_mentions;
  const parts: MessagePart[] = [];
  let cursor = 0;
  if (
    Array.isArray(stored) &&
    stored.length &&
    stored.every(isSkillMention) &&
    stored.every(({ id }) => ids.includes(id)) &&
    ids.every((id) => stored.some((item) => item.id === id))
  ) {
    if (
      message.additional_kwargs?.skill_only === true &&
      content === stored.map(({ label }) => label).join("、")
    )
      return stored;
    for (const mention of stored) {
      const offset = Math.min(content.length, Math.max(cursor, mention.offset));
      parts.push(content.slice(cursor, offset), mention);
      cursor = offset;
    }
  } else {
    // Old messages embedded the readable @label. Only match explicit selections.
    const matches = ids
      .map((id) => {
        const skill = skills.find((item) => item.name === id);
        const label = skill ? skillDisplayName(skill) : id;
        for (const name of new Set([label, id])) {
          let index = content.indexOf(`@${name}`);
          while (index >= 0) {
            const before = content[index - 1] ?? "";
            const after = content[index + name.length + 1] ?? "";
            if (!/[\w.+-]/u.test(before) && !/[\w-]/u.test(after)) {
              return { id, label, match: name, index };
            }
            index = content.indexOf(`@${name}`, index + 1);
          }
        }
        return { id, label, match: "", index: -1 };
      })
      .sort((a, b) => a.index - b.index || b.match.length - a.match.length);
    for (const { id, label, match, index } of matches) {
      if (match && index >= cursor) {
        parts.push(content.slice(cursor, index), { id, label });
        cursor = index + match.length + 1;
      } else {
        parts.push({ id, label }, " ");
      }
    }
  }
  parts.push(content.slice(cursor));
  return parts;
}

export function skillClipboardText(parts: MessagePart[]) {
  return parts
    .map((part, index) => {
      if (typeof part === "string") return part;
      const next = parts[index + 1];
      const space =
        typeof next === "string" && /^[^\s,.!?;:，。！？；：]/u.test(next)
          ? " "
          : "";
      return referenceToken("skill", part.id, part.label) + space;
    })
    .join("");
}

export const LEGACY_SKILL_TITLES = ["legacy-skill-titles"] as const;
export type LegacySkillTitles = Record<
  string,
  { original: string; title: string }
>;

// A list row has no skill metadata. Only shorten a title verified against
// the original first prompt, never a custom title or an arbitrary @mention.
export function legacySkillTitle(
  original: string,
  first: Message,
  skills: Skill[],
) {
  if (first.additional_kwargs?.skill_mentions || !messageSkillIds(first).length)
    return original;
  const content = getMessageCopyData(first);
  const normalized = content.trim().replace(/\s+/gu, " ");
  // The Gateway's fallback uses up to 50 code points followed by "...".
  const chars = Array.from(normalized);
  const truncated = (limit: number) =>
    chars.slice(0, limit).join("").trimEnd() + "...";
  if (
    original !== normalized &&
    !(
      chars.length > 50 &&
      (original === truncated(50) || original === truncated(47))
    )
  )
    return original;
  const parts = messageSkillParts(first, content, skills);
  const question = parts
    .filter((part) => typeof part === "string")
    .join("")
    .trim()
    .replace(/\s+/gu, " ");
  if (question === normalized) return original;
  if (original !== normalized && Array.from(question).length > 50)
    return Array.from(question).slice(0, 50).join("").trimEnd() + "...";
  return (
    question ||
    parts
      .flatMap((part) => (typeof part === "string" ? [] : [part.label]))
      .join("、")
  );
}
