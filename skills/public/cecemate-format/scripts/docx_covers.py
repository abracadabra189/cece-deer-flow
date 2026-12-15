"""Place Figma artwork behind editable Word cover text."""

from copy import deepcopy
from functools import lru_cache
from subprocess import DEVNULL, CalledProcessError, TimeoutExpired, check_output
from uuid import NAMESPACE_URL, uuid5

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from lxml import etree

from covers import ART_SCALE, DATE_FONT_FAMILY, DATE_FONT_FILE, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, cover_date, fit_text

FALLBACK_FONT = "Noto Sans CJK SC"


@lru_cache(maxsize=8)
def _cover_font(family: str) -> str:
    """Use a known fallback in the sandbox if the design font is unavailable."""
    try:
        installed = check_output(["fc-list", f":family={family}", "family"], text=True, stderr=DEVNULL, timeout=3)
    except (OSError, CalledProcessError, TimeoutExpired):
        return family
    return family if installed.strip() else FALLBACK_FONT


def _artwork(paragraph, path, label):
    paragraph.paragraph_format.line_spacing = Pt(1)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run()
    inline = run.add_picture(str(path), width=Pt(PAGE_WIDTH_PT), height=Pt(PAGE_HEIGHT_PT))._inline
    inline.docPr.set("descr", label)
    anchor = OxmlElement("wp:anchor")
    for key, value in {
        "distT": "0", "distB": "0", "distL": "0", "distR": "0", "simplePos": "0",
        "relativeHeight": "0", "behindDoc": "1", "locked": "0", "layoutInCell": "1", "allowOverlap": "1",
    }.items():
        anchor.set(key, value)
    point = OxmlElement("wp:simplePos")
    point.set("x", "0")
    point.set("y", "0")
    anchor.append(point)
    for axis in ("H", "V"):
        position = OxmlElement(f"wp:position{axis}")
        position.set("relativeFrom", "page")
        coordinate = OxmlElement("wp:posOffset")
        coordinate.text = "0"
        position.append(coordinate)
        anchor.append(position)
    anchor.append(inline.extent)
    anchor.append(OxmlElement("wp:wrapNone"))
    for child in list(inline):
        anchor.append(child)
    inline.getparent().replace(inline, anchor)


def _text(paragraph, text, slot, max_lines):
    x, y, width, height = slot.page_box()
    lines, size = fit_text(text, slot, max_lines)
    if max_lines == 1:
        # Keep the date frame from wrapping when Word substitutes a wider font.
        width += 40 * ART_SCALE
    props = paragraph._p.get_or_add_pPr()
    frame = OxmlElement("w:framePr")
    for key, value in {
        "w": round(width * 20), "h": round(height * 20), "hRule": "atLeast",
        "x": round(x * 20), "y": round(y * 20), "hAnchor": "page", "vAnchor": "page", "wrap": "none",
    }.items():
        frame.set(qn(f"w:{key}"), str(value))
    props.insert(1, frame)
    fmt = paragraph.paragraph_format
    fmt.line_spacing = Pt(size * slot.leading)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.keep_with_next = False
    fmt.keep_together = True
    fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt.first_line_indent = Pt(0)
    fmt.left_indent = Pt(0)
    fmt.right_indent = Pt(0)
    for name in ("autoSpaceDE", "autoSpaceDN"):
        spacing = OxmlElement(f"w:{name}")
        spacing.set(qn("w:val"), "0")
        props.insert_element_before(spacing, "w:bidi", "w:snapToGrid", "w:spacing", "w:ind", "w:jc")
    run = paragraph.add_run()
    uses_date_font = slot.font == DATE_FONT_FAMILY
    run.font.name = slot.font if uses_date_font else _cover_font(slot.font)
    east_asia = "Noto Sans CJK SC Medium" if uses_date_font else run.font.name
    run._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), east_asia)
    if uses_date_font:
        language = OxmlElement("w:lang")
        language.set(qn("w:eastAsia"), "zh-CN")
        run._r.get_or_add_rPr().append(language)
    run.font.size = Pt(round(size * 2) / 2 if uses_date_font else size)
    run.font.bold = slot.bold
    run.font.color.rgb = RGBColor.from_string(slot.color)
    for index, line in enumerate(lines):
        if index:
            run.add_break(WD_BREAK.LINE)
        run.add_text(line)


def _embed_date_font(fonts, font):
    key = uuid5(NAMESPACE_URL, "https://github.com/googlefonts/roboto-3-classic/releases/tag/v3.015#Roboto-Medium")
    data = bytearray(DATE_FONT_FILE.read_bytes())
    mask = key.bytes[::-1]
    for index in range(32):
        data[index] ^= mask[index % len(mask)]
    part = Part(
        fonts.package.next_partname("/word/fonts/font%d.odttf"),
        "application/vnd.openxmlformats-officedocument.obfuscatedFont",
        bytes(data),
        fonts.package,
    )
    embed = OxmlElement("w:embedRegular")
    embed.set(qn("r:id"), fonts.relate_to(part, RT.FONT))
    embed.set(qn("w:fontKey"), "{" + str(key).upper() + "}")
    first_embedded_style = next((i for i, child in enumerate(font) if child.tag.startswith(qn("w:embed"))), len(font))
    font.insert(first_embedded_style, embed)


def apply_cover_fonts(doc, pair):
    """Set aliases and embed the date font, including after a LibreOffice save."""
    try:
        fonts = doc.part.part_related_by(RT.FONT_TABLE)
    except KeyError:
        return
    table = parse_xml(fonts.blob)
    existing = {font.get(qn("w:name")): font for font in table}
    for family in (pair.title.font, pair.date.font):
        font = existing.get(family)
        if font is None:
            font = OxmlElement("w:font")
            font.set(qn("w:name"), family)
            table.append(font)
        if font.find(qn("w:altName")) is None:
            alternate = OxmlElement("w:altName")
            alternate.set(qn("w:val"), FALLBACK_FONT)
            font.insert(0, alternate)
        if font.find(qn("w:family")) is None:
            family_type = OxmlElement("w:family")
            family_type.set(qn("w:val"), "swiss")
            font.append(family_type)
        if family == DATE_FONT_FAMILY and font.find(qn("w:embedRegular")) is None:
            _embed_date_font(fonts, font)
    fonts._blob = etree.tostring(table, encoding="UTF-8", standalone=True)


def apply_front(doc, pair, meta):
    cover = []
    for paragraph in doc.paragraphs:
        if paragraph._p.xpath("./w:pPr/w:sectPr"):
            break
        cover.append(paragraph)
    if len(cover) < 3:
        raise ValueError("Word template has no independent cover section")
    apply_cover_fonts(doc, pair)
    artwork, title, date, *extra = cover
    for paragraph in (artwork, title, date):
        paragraph.clear()
    for paragraph in extra:
        paragraph._p.getparent().remove(paragraph._p)
    _artwork(artwork, pair.asset("front", "png"), f"cecemate-cover:{pair.name}:front")
    _text(title, str(meta["title"]), pair.title, 3)
    _text(date, cover_date(meta), pair.date, 1)


def restore_cover_date(updated, original, pair):
    """Preserve the editable date and its spacing after the TOC round trip."""
    original_date = original.paragraphs[2]
    updated_date = updated.paragraphs[2]
    if updated_date.text == original_date.text:
        updated_date._p.getparent().replace(updated_date._p, deepcopy(original_date._p))
    apply_cover_fonts(updated, pair)


def append_back(doc, pair):
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    for region in (section.header, section.footer, section.first_page_header, section.first_page_footer):
        region.is_linked_to_previous = False
        for paragraph in region.paragraphs:
            paragraph.clear()
    for node in list(section._sectPr.findall(qn("w:pgNumType"))):
        section._sectPr.remove(node)
    _artwork(doc.add_paragraph(), pair.asset("back", "png"), f"cecemate-cover:{pair.name}:back")
