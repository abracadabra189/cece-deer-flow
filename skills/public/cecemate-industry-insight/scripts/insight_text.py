"""数字/日期格式化与合规词工具（编辑生成、内容构建、校验共用）。

禁用词表只有一个来源：监测技能 `render_region.py` 的 `FORBIDDEN_WORDS` 与
`FORBIDDEN_PERIOD_WORDS`。本模块不复制词表，只做读取与判定。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Iterable, Sequence

from insight_paths import load_monitor_compliance_words

DASH = "—"
SENTENCE_END = "。！？；"
# 生成内容里不得出现的内部标识：技能名、工具英文名与运行环境名。
# 报告面向业务读者，正文、表格、图注与数据说明都只写中文业务口径。
INTERNAL_NAME_PATTERN = re.compile(
    r"cecemate[\w-]*"
    r"|industry-insight-report"
    r"|region-industry-monitor"
    r"|deerflow"
    r"|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"
    r"|\b(?:NER|industry|enterprise|knowledge|entity|finance)\b"
    r"|\bMCP\b"
    r"|\bweasyprint\b",
    re.IGNORECASE,
)
# 平台模型说明中的固定常量（来自监测技能的固定口径段落），不属于采集数据。
PLATFORM_MODEL_CONSTANTS: frozenset[float] = frozenset({60.0})
# 报告结构常量：图表张数上限、清单条数上限等结构性表述。
STRUCTURAL_CONSTANTS: frozenset[float] = frozenset({5.0, 10.0, 12.0, 15.0, 20.0, 30.0})


@lru_cache(maxsize=1)
def forbidden_words() -> tuple[str, ...]:
    """监测技能禁用词（正文与周期词合并）。"""
    return load_monitor_compliance_words()


def is_compliant(text: Any) -> bool:
    """文本是否不含任何禁用词。"""
    value = str(text or "")
    if not value:
        return True
    return not any(word in value for word in forbidden_words())


def find_forbidden(text: Any) -> list[str]:
    """返回文本命中的禁用词（去重，保持词表顺序）。"""
    value = str(text or "")
    return [word for word in forbidden_words() if word in value]


def find_internal_names(text: Any) -> list[str]:
    """返回文本里出现的内部标识（去重，保持出现顺序）。"""
    value = str(text or "")
    found: list[str] = []
    for match in INTERNAL_NAME_PATTERN.finditer(value):
        token = match.group(0)
        if token not in found:
            found.append(token)
    return found


def scrub_internal_names(text: Any, *, replacement: str = "接口") -> str:
    """把内部标识替换为中性中文说法，并清理替换后残留的空括号与多余空白。"""
    value = str(text or "")
    if not value:
        return value
    cleaned = INTERNAL_NAME_PATTERN.sub(replacement, value)
    cleaned = re.sub(r"[（(]\s*[）)]", "", cleaned)
    cleaned = re.sub(r"「\s*」", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"[：:]\s*(?=[，。；、）)])", "", cleaned)
    return cleaned.strip()


def to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").rstrip("%")
        if not cleaned or cleaned in (DASH, "-", "未披露", "null", "None"):
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def fmt_num(value: Any, *, digits: int = 0) -> str:
    """千分位数字；非数值返回破折号。"""
    number = to_float(value)
    if number is None:
        return DASH
    if digits == 0:
        return f"{int(round(number)):,}"
    return f"{number:,.{digits}f}"


def fmt_pct(value: Any, *, digits: int = 1) -> str:
    number = to_float(value)
    if number is None:
        return DASH
    return f"{number:.{digits}f}%"


def fmt_score_grade(score: Any, grade: Any = None) -> str:
    """评分(评级)，如 92.59(A)；无评分返回破折号。"""
    number = to_float(score)
    if number is None:
        return DASH
    label = str(grade or "").strip()
    return f"{number:.2f}({label})" if label else f"{number:.2f}"


def fmt_tags(tags: Sequence[Any] | None, *, limit: int = 3) -> str:
    """顿号连接，超过 limit 个时补「等」。"""
    cleaned = [str(tag).strip() for tag in (tags or []) if str(tag).strip()]
    if not cleaned:
        return DASH
    if len(cleaned) > limit:
        return "、".join(cleaned[:limit]) + "等"
    return "、".join(cleaned)


def fmt_investors(investors: Sequence[Any] | None) -> str:
    """投资方全称；超过 2 家时写「甲、乙等 N 家」。"""
    cleaned = [str(item).strip() for item in (investors or []) if str(item).strip()]
    if not cleaned:
        return DASH
    if len(cleaned) > 2:
        return f"{cleaned[0]}、{cleaned[1]}等 {len(cleaned)} 家"
    return "、".join(cleaned)


def fmt_amount_wan(value: Any) -> str:
    """融资金额（万元）；未披露返回「未披露」。"""
    number = to_float(value)
    if number is None or number <= 0:
        return "未披露"
    return fmt_num(number, digits=2)


def fmt_date_cn(value: Any) -> str:
    """ISO 日期转「2026 年 12 月 7 日」；仅到月时保留月粒度。"""
    text = str(value or "").strip()
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        return f"{int(match.group(1))} 年 {int(match.group(2))} 月 {int(match.group(3))} 日"
    match = re.fullmatch(r"(\d{4})-(\d{1,2})", text)
    if match:
        return f"{int(match.group(1))} 年 {int(match.group(2))} 月"
    return text or DASH


def join_names(items: Iterable[Any], *, limit: int | None = None, sep: str = "、") -> str:
    """顿号连接名称；超过 limit 时补「等」。"""
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    if not cleaned:
        return ""
    if limit is not None and len(cleaned) > limit:
        return sep.join(cleaned[:limit]) + "等"
    return sep.join(cleaned)


def split_sentences(text: Any) -> list[str]:
    """按中文句末标点切句，保留标点。"""
    value = str(text or "").strip()
    if not value:
        return []
    parts = re.findall(rf"[^{SENTENCE_END}]+[{SENTENCE_END}]?", value)
    return [part.strip() for part in parts if part.strip()]


def first_sentences(text: Any, *, max_sentences: int = 2, max_chars: int | None = None) -> str:
    """取前 N 句；必要时按句边界截断到 max_chars。"""
    sentences = split_sentences(text)
    if not sentences:
        return ""
    picked = sentences[:max_sentences]
    result = ""
    for sentence in picked:
        if max_chars is not None and result and len(result) + len(sentence) > max_chars:
            break
        result += sentence
        if max_chars is not None and len(result) >= max_chars:
            break
    return result.strip()


def clamp_text(text: Any, *, max_chars: int) -> str:
    """按句边界截断，超长时补省略号；不产生半句。"""
    value = str(text or "").strip()
    if len(value) <= max_chars:
        return value
    sentences = split_sentences(value)
    result = ""
    for sentence in sentences:
        if len(result) + len(sentence) > max_chars:
            break
        result += sentence
    if result:
        return result
    return value[: max_chars - 1] + "…"


def clean_inline(text: Any) -> str:
    """去掉行内 Markdown 标记与多余空白，避免原始语法进入正文。"""
    value = str(text or "")
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", value)
    value = re.sub(r"__(.+?)__", r"\1", value)
    value = re.sub(r"`([^`]+)`", r"\1", value)
    value = re.sub(r"^\s*#{1,6}\s+", "", value)
    value = value.replace("**", "")
    value = re.sub(r"[（(]\s*来源[:：][^）)]*[）)]", "", value)
    return value.strip(" \u3000")


def strip_source_tag(text: Any) -> str:
    """句末来源标签不进入正文。"""
    return re.sub(r"[（(]\s*来源[:：][^）)]*[）)]\s*$", "", str(text or "")).strip()
