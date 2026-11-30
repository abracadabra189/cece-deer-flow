/**
 * Regex matching known suggestion template placeholders.
 *
 * Skill starter prompts use square-bracketed text for fields the user must
 * replace, for example `[上海半导体产业链]`. Keep the match on one line and do
 * not consume nested brackets so ordinary surrounding prompt text is intact.
 */
export const SUGGESTION_TEMPLATE_PLACEHOLDER_PATTERN = /\[[^\[\]\r\n]+\]/;

/**
 * Locates an unreplaced suggestion template placeholder in the given text.
 *
 * Returns the start/end character indices of the placeholder if found,
 * or `null` if the text contains no known placeholder tokens.
 */
export function findSuggestionTemplatePlaceholder(
  text: string,
): { start: number; end: number } | null {
  const match = SUGGESTION_TEMPLATE_PLACEHOLDER_PATTERN.exec(text);
  if (!match) {
    return null;
  }

  return {
    start: match.index,
    end: match.index + match[0].length,
  };
}
