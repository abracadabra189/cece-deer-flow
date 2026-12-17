import type { Skill } from "./type";

const HIDDEN_CATALOG_SKILL_NAMES = new Set(["enterprise-qa", "cece-hydc-data"]);

/** Whether a skill is shown in user-facing catalogs and composer pickers. */
export function isSkillVisible(skill: Pick<Skill, "name">): boolean {
  return !HIDDEN_CATALOG_SKILL_NAMES.has(skill.name);
}

/** Return the validated human-facing title, falling back to the stable ID. */
export function skillDisplayName(
  skill: Pick<Skill, "name" | "display_name">,
): string {
  const displayName = skill.display_name?.trim();
  return displayName ?? skill.name;
}

/** Return the human-facing description, falling back to the source description. */
export function skillDisplayDescription(
  skill: Pick<Skill, "description" | "display_description">,
): string {
  const displayDescription = skill.display_description?.trim();
  if (!displayDescription) return skill.description;
  return displayDescription;
}
