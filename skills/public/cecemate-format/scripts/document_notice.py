"""Fixed Word/PDF notice. Legacy brand settings cannot override this text."""

DOCUMENT_NOTICE = "内容由 AI 生成，请核实重要信息。内容由 CeCeMate 智能体生成，可能存在遗漏、滞后或理解偏差；不构成决策依据，据此操作风险自担。"

# The Word template uses the opening sentence as its insertion marker.
NOTICE_PREFIX = DOCUMENT_NOTICE.partition("。")[0]
