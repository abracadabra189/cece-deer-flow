"""Place Figma artwork behind editable Word cover text."""

from functools import lru_cache
from io import BytesIO
from subprocess import DEVNULL, CalledProcessError, TimeoutExpired, check_output

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from lxml import etree
from PIL import Image, ImageDraw, ImageFont

from covers import DATE_FONT_FILE, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, cover_date, fit_text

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
    add_background(paragraph.add_run(), str(path), label, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)


def add_background(run, source, label, width, height, *, line_offset=None, inset=0):
    """Anchor full-page art or a paragraph background with a browser fallback."""
    inline = run.add_picture(source, width=Pt(width), height=Pt(height))._inline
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
        relative = "page" if line_offset is None else ("margin" if axis == "H" else "line")
        position.set("relativeFrom", relative)
        coordinate = OxmlElement("wp:posOffset")
        coordinate.text = str(int(Pt(line_offset))) if axis == "V" and line_offset is not None else "0"
        position.append(coordinate)
        anchor.append(position)
    anchor.append(inline.extent)
    anchor.append(OxmlElement("wp:wrapNone"))
    for child in list(inline):
        anchor.append(child)
    drawing = inline.getparent()
    drawing.replace(inline, anchor)
    # Native readers use the drawing anchor. docx-preview needs a positioned VML image.
    style = "left:0;top:0;z-index:0"
    if line_offset is not None:
        style = (f"margin-left:-{inset}pt;margin-top:{line_offset}pt;"
                 "mix-blend-mode:multiply;pointer-events:none")
    alt = parse_xml(
        '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
        'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<mc:Choice Requires="wps"/><mc:Fallback><w:pict>'
        f'<v:shape style="position:absolute;{style};width:{width}pt;height:{height}pt">'
        '<v:imagedata/></v:shape></w:pict></mc:Fallback></mc:AlternateContent>'
    )
    image_data = alt.find(".//{urn:schemas-microsoft-com:vml}imagedata")
    image_data.set(qn("r:id"), drawing.xpath(".//a:blip")[0].get(qn("r:embed")))
    drawing.getparent().replace(drawing, alt)
    alt[0].append(drawing)


def _month_png(text, slot):
    # Measure each script independently so fallback fonts cannot shift the badge.
    scale = 4
    size = round(slot.size * scale)
    digits = ImageFont.truetype(str(DATE_FONT_FILE), size)
    for path, index in (
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
        ("msyh.ttc", 0),
        ("PingFang.ttc", 0),
        ("wqy-zenhei.ttc", 0),
    ):
        try:
            chinese = ImageFont.truetype(path, size, index=index)
            break
        except OSError:
            continue
    else:
        raise ValueError("Cover date requires a Chinese font (Noto Sans CJK SC)")
    image = Image.new("RGBA", (round(slot.width * scale), round(slot.height * scale)))
    draw = ImageDraw.Draw(image)
    x = 0
    for char in text:
        font = digits if char.isdigit() else chinese
        _, top, _, bottom = font.getbbox(char)
        draw.text((x, (image.height - top - bottom) / 2), char, font=font, fill="#" + slot.color)
        x += font.getlength(char)
    if x > image.width:
        raise ValueError("Cover date does not fit the design area")
    data = BytesIO()
    image.save(data, format="PNG")
    data.seek(0)
    return data


def _title(paragraph, text, slot):
    lines, size = fit_text(text, slot, 3)
    props = paragraph._p.get_or_add_pPr()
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
    run.font.name = _cover_font(slot.font)
    run._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), run.font.name)
    run.font.size = Pt(size)
    run.font.bold = slot.bold
    run.font.color.rgb = RGBColor.from_string(slot.color)
    for index, line in enumerate(lines):
        if index:
            run.add_break(WD_BREAK.LINE)
        run.add_text(line)


def apply_cover_fonts(doc, pair):
    """Keep the title font alias after a LibreOffice save."""
    try:
        fonts = doc.part.part_related_by(RT.FONT_TABLE)
    except KeyError:
        return
    table = parse_xml(fonts.blob)
    existing = {font.get(qn("w:name")): font for font in table}
    family = pair.title.font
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
    fonts._blob = etree.tostring(table, encoding="UTF-8", standalone=True)


def apply_front(doc, pair, meta):
    cover = []
    for paragraph in doc.paragraphs:
        if paragraph._p.xpath("./w:pPr/w:sectPr"):
            # LibreOffice moves the section break onto the last title line.
            if paragraph.text:
                cover.append(paragraph)
            break
        cover.append(paragraph)
    if len(cover) < 2:
        raise ValueError("Word template has no independent cover section")
    apply_cover_fonts(doc, pair)
    date, title, *extra = cover
    for paragraph in (date, title):
        paragraph.clear()
        paragraph.style = "Normal"
    for paragraph in extra:
        paragraph._p.getparent().remove(paragraph._p)

    section = doc.sections[0]
    # The TOC export duplicates the default background in an unused first-page header.
    section.different_first_page_header_footer = False
    section.first_page_header.is_linked_to_previous = True
    section.header.is_linked_to_previous = False
    section.header_distance = Pt(0)
    background = section.header.paragraphs[0]
    background.clear()
    _artwork(background, pair.asset("front", "png"), f"cecemate-cover:{pair.name}:front")

    dx, dy, dw, dh = pair.date.page_box()
    tx, ty, tw, _ = pair.title.page_box()
    section.top_margin = Pt(dy)
    section.left_margin = Pt(tx)
    section.right_margin = Pt(max(0, PAGE_WIDTH_PT - tx - tw - 6))
    fmt = date.paragraph_format
    fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt.left_indent = Pt(dx - tx)
    fmt.first_line_indent = Pt(0)
    fmt.space_before = Pt(0)
    fmt.line_spacing = Pt(dh + 4)
    fmt.space_after = Pt(ty - dy - dh - 4)
    month = cover_date(meta)
    run = date.add_run()
    run.font.size = Pt(1)
    badge = run.add_picture(_month_png(month, pair.date), width=Pt(dw), height=Pt(dh))
    badge._inline.docPr.set("descr", f"cecemate-date:{month}")
    _title(title, str(meta["title"]), pair.title)


def restore_covers(updated, pair, meta):
    """LibreOffice flattens AlternateContent while caching the TOC."""
    apply_front(updated, pair, meta)
    back = updated.paragraphs[-1]
    back.clear()
    _artwork(back, pair.asset("back", "png"), f"cecemate-cover:{pair.name}:back")


def append_back(doc, pair):
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    for region in (section.header, section.footer, section.first_page_header, section.first_page_footer):
        region.is_linked_to_previous = False
        for paragraph in region.paragraphs:
            paragraph.clear()
    for node in list(section._sectPr.findall(qn("w:pgNumType"))):
        section._sectPr.remove(node)
    _artwork(doc.add_paragraph(), pair.asset("back", "png"), f"cecemate-cover:{pair.name}:back")
