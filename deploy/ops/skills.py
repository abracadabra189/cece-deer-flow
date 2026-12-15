"""Skill metadata read from the mounted skills tree.

The usage snapshots in PostgreSQL contain the skill body but not its YAML
frontmatter, so ``display_name`` is read from ``SKILL.md``. The tree is mounted
read-only at ``OPS_SKILLS_DIR`` (default ``/skills``); when it is absent the
console falls back to the raw skill name.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

SKILLS_DIR = Path(os.environ.get("OPS_SKILLS_DIR", "/skills"))
_CACHE_SECONDS = 60
_cache: tuple[float, dict[str, str]] | None = None

CATEGORY_LABELS = {
    "public": "公共",
    "custom": "自定义",
    "integrations": "集成",
    "legacy": "旧版",
}
ACTIVATION_LABELS = {
    "automatic": "自动",
    "slash": "手动",
}


def _field(frontmatter: str, key: str) -> str:
    match = re.search(rf"^{re.escape(key)}:\s*(.+?)\s*$", frontmatter, re.M)
    if not match:
        return ""
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def _parse(path: Path) -> tuple[str, str] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:4096].lstrip("\ufeff")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    frontmatter = text[3:end]
    name = _field(frontmatter, "name") or path.parent.name
    display = _field(frontmatter, "display_name") or name
    return name, display


def skill_names() -> dict[str, str]:
    """Return ``name -> display_name``, cached briefly."""
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < _CACHE_SECONDS:
        return _cache[1]
    result: dict[str, str] = {}
    if SKILLS_DIR.is_dir():
        for path in SKILLS_DIR.rglob("SKILL.md"):
            parsed = _parse(path)
            if parsed:
                name, display = parsed
                result.setdefault(name, display)
    _cache = (now, result)
    return result


def display_name(name: str) -> str:
    return skill_names().get(name, name)


def category_label(value: object) -> str:
    key = str(value or "").strip()
    return CATEGORY_LABELS.get(key, key or "—")


def activation_label(value: object) -> str:
    parts = [part.strip() for part in str(value or "").split(",") if part.strip()]
    return "、".join(ACTIVATION_LABELS.get(part, part) for part in parts) or "—"
