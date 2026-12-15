"""Place Figma artwork behind editable Word cover text."""

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from covers import ART_SCALE, ART_WIDTH, PAGE_HEIGHT_PT, PAGE_INSET_PT, cover_date, fit_text


def _artwork(paragraph, path, label):
    paragraph.paragraph_format.line_spacing = Pt(1)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run()
    inline = run.add_picture(str(path), width=Pt(ART_WIDTH * ART_SCALE), height=Pt(PAGE_HEIGHT_PT))._inline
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
    for axis, offset in (("H", PAGE_INSET_PT), ("V", 0)):
        position = OxmlElement(f"wp:position{axis}")
        position.set("relativeFrom", "page")
        coordinate = OxmlElement("wp:posOffset")
        coordinate.text = str(round(Pt(offset)))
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
    props = paragraph._p.get_or_add_pPr()
    frame = OxmlElement("w:framePr")
    for key, value in {
        "w": round(width * 20), "h": round(height * 20), "hRule": "atLeast",
        "x": round(x * 20), "y": round(y * 20), "hAnchor": "page", "vAnchor": "page", "wrap": "none",
    }.items():
        frame.set(qn(f"w:{key}"), str(value))
    props.insert(1, frame)
    fmt = paragraph.paragraph_format
    fmt.line_spacing = Pt(size * 1.15)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.keep_with_next = False
    fmt.keep_together = True
    fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt.first_line_indent = Pt(0)
    fmt.left_indent = Pt(0)
    fmt.right_indent = Pt(0)
    run = paragraph.add_run()
    run.font.name = slot.font
    run._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), slot.font)
    run.font.size = Pt(size)
    run.font.bold = slot.bold
    run.font.color.rgb = RGBColor.from_string(slot.color)
    for index, line in enumerate(lines):
        if index:
            run.add_break(WD_BREAK.LINE)
        run.add_text(line)


def apply_front(doc, pair, meta):
    cover = []
    for paragraph in doc.paragraphs:
        if paragraph._p.xpath("./w:pPr/w:sectPr"):
            break
        cover.append(paragraph)
    if len(cover) < 3:
        raise ValueError("Word template has no independent cover section")
    artwork, title, date, *extra = cover
    for paragraph in (artwork, title, date):
        paragraph.clear()
    for paragraph in extra:
        paragraph._p.getparent().remove(paragraph._p)
    _artwork(artwork, pair.asset("front", "png"), f"cecemate-cover:{pair.name}:front")
    _text(title, str(meta["title"]), pair.title, 3)
    _text(date, cover_date(meta), pair.date, 1)


def append_back(doc, pair):
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    for region in (section.header, section.footer, section.first_page_header, section.first_page_footer):
        region.is_linked_to_previous = False
        for paragraph in region.paragraphs:
            paragraph.clear()
    for node in list(section._sectPr.findall(qn("w:pgNumType"))):
        section._sectPr.remove(node)
    _artwork(doc.add_paragraph(), pair.asset("back", "png"), f"cecemate-cover:{pair.name}:back")
