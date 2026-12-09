/**
 * Regex matching empty suggestion-template placeholders.
 *
 * Any content inside square brackets is an editable default and may be sent
 * as-is. Only an empty pair of brackets (optionally containing whitespace) is
 * considered unresolved.
 */
export const SUGGESTION_TEMPLATE_PLACEHOLDER_PATTERN =
  /\[[\t ]*\]/;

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
