"""Self-contained Word (.docx) renderer for enterprise risk monitoring reports.

Renders fixed Figma-sourced covers (blue_wave / blue_silk, randomly selectable),
summary page, TOC page, uniform body header/footer (matching previous cecemate-format),
and matching fixed back cover without depending on cecemate-format.
"""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
import random
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

THEMES_DIR = Path(__file__).resolve().parents[1] / "assets" / "themes"
AVAILABLE_THEMES: tuple[str, ...] = ("blue_wave", "blue_silk")

FONT_NAME = "Microsoft YaHei"
CN_NUMS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")

# Figma design tokens extracted from skill 示例 (6652:75287 / 6690:79539 / 6721:82664 / 6721:83157 / 6721:83837)
C_COVER_TITLE = RGBColor(0x07, 0x37, 0x83)
C_COVER_SUB = RGBColor(0x28, 0x2B, 0x2E)
C_PILL_TEXT = RGBColor(0x15, 0x67, 0xDF)
C_HEADING = RGBColor(0x1F, 0x23, 0x29)
C_HEADING3 = RGBColor(0x0D, 0x3B, 0x7A)
C_BODY = RGBColor(0x33, 0x3A, 0x45)
C_MUTED = RGBColor(0x6B, 0x77, 0x85)
C_HEADER_TITLE = RGBColor(0x7B, 0x83, 0x8C)
C_FOOTER_NUM = RGBColor(0x7B, 0x83, 0x8C)
C_TOC_L2 = RGBColor(0x4E, 0x59, 0x69)
C_SOURCE_LABEL = RGBColor(0x1B, 0x66, 0xC9)

HEX_PILL_BG = "EEF5FF"
HEX_PILL_BORDER = "94C7FF"
HEX_HEADER_BORDER = "E0E6EB"
HEX_TBL_HEADER = "F2F5FA"
HEX_TBL_ZEBRA = "F9FBFD"
HEX_TBL_BORDER = "E5E9F0"
HEX_SOURCE_BG = "EEF5FF"
HEX_SOURCE_BORDER = "A9CCF7"
HEX_WARN_BG = "FFF7ED"
HEX_WARN_BORDER = "F5C28B"

A4_WIDTH_CM = 21.0
A4_HEIGHT_CM = 29.7
BODY_WIDTH_CM = 17.8  # 21.0 - 1.6*2


def resolve_theme(theme: str = "random", *, rng: random.Random | None = None) -> str:
    """Resolve requested theme ('random', 'blue_wave', 'blue_silk') to a concrete theme key."""
    key = (theme or "random").strip().lower()
    if key == "random":
        chooser = rng or random
        return chooser.choice(AVAILABLE_THEMES)
    if key in AVAILABLE_THEMES:
        return key
    raise ValueError(f"不支持的主题风格：{theme}；可选 random / {' / '.join(AVAILABLE_THEMES)}")


def _extract_year_and_month_label(period: str, fallback_date: str) -> tuple[str, str]:
    """Extract ('2026', '2026年10月') from period string like '2026-10-01 至 2026-10-31'."""
    m = re.search(r"(\d{4})[-/.年](\d{1,2})", period or "")
    if m:
        return m.group(1), f"{m.group(1)}年{int(m.group(2))}月"
    m2 = re.search(r"(\d{4})[-/.年](\d{1,2})", fallback_date or "")
    if m2:
        return m2.group(1), f"{m2.group(1)}年{int(m2.group(2))}月"
    today = date.today()
    return str(today.year), f"{today.year}年{today.month}月"


def _set_run_font(
    run: Any,
    *,
    size_pt: float | None = None,
    bold: bool | None = None,
    color: RGBColor | None = None,
    font_name: str = FONT_NAME,
) -> None:
    run.font.name = font_name
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)
    rfonts.set(qn("w:eastAsia"), font_name)
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def _add_inline_markdown_runs(
    paragraph: Any,
    text: str,
    *,
    size_pt: float = 10.0,
    color: RGBColor = C_BODY,
    base_bold: bool = False,
) -> None:
    """Render plain text with **bold** spans cleanly into runs."""
    parts = re.split(r"(\*\*[^*]+\*\*)", text or "")
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            r = paragraph.add_run(part[2:-2])
            _set_run_font(r, size_pt=size_pt, bold=True, color=C_HEADING if not base_bold else color)
        else:
            r = paragraph.add_run(part)
            _set_run_font(r, size_pt=size_pt, bold=base_bold, color=color)


def _add_behind_page_image(
    paragraph: Any,
    image_path: Path,
    *,
    width_cm: float = A4_WIDTH_CM,
    height_cm: float = A4_HEIGHT_CM,
    pos_x_cm: float = 0.0,
    pos_y_cm: float = 0.0,
) -> None:
    """Insert an image anchored behind page text at exact page coordinates.

    Uses ECMA-376 mc:AlternateContent:
    - Word / WPS / LibreOffice take mc:Choice (DrawingML wp:anchor behindDoc="1" relativeFrom="page").
    - Browser docx-preview takes mc:Fallback (VML v:shape with position:absolute;left/top;z-index:0),
      so background images never inflate header height or push body content down.
    """
    run = paragraph.add_run()
    inline_shape = run.add_picture(str(image_path), width=Cm(width_cm), height=Cm(height_cm))
    inline = inline_shape._inline
    cx = int(Cm(width_cm))
    cy = int(Cm(height_cm))
    px = int(Cm(pos_x_cm))
    py = int(Cm(pos_y_cm))

    doc_pr = inline.find(qn("wp:docPr"))
    doc_id = doc_pr.get("id", "1") if doc_pr is not None else "1"
    doc_name = doc_pr.get("name", image_path.name) if doc_pr is not None else image_path.name
    graphic = inline.find(qn("a:graphic"))
    blip = inline.find(".//" + qn("a:blip"))
    r_id = blip.get(qn("r:embed")) if blip is not None else ""

    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} distT="0" distB="0" distL="0" distR="0" '
        'simplePos="0" relativeHeight="251658240" behindDoc="1" locked="1" '
        'layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>{px}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>{py}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:wrapNone/>'
        f'<wp:docPr id="{doc_id}" name="{doc_name}"/>'
        '<wp:cNvGraphicFramePr/>'
        '</wp:anchor>'
    )
    anchor.append(graphic)
    drawing = inline.getparent()
    drawing.replace(inline, anchor)

    if r_id:
        mc_ns = (
            'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
            'xmlns:v="urn:schemas-microsoft-com:vml" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        )
        vml_style = (
            f"position:absolute;left:{pos_x_cm:.2f}cm;top:{pos_y_cm:.2f}cm;"
            f"width:{width_cm:.2f}cm;height:{height_cm:.2f}cm;z-index:0"
        )
        alt = parse_xml(
            f"<mc:AlternateContent {mc_ns}>"
            '<mc:Choice Requires="wps"/>'
            "<mc:Fallback>"
            "<w:pict>"
            f'<v:shape style="{vml_style}">'
            f'<v:imagedata r:id="{r_id}"/>'
            "</v:shape>"
            "</w:pict>"
            "</mc:Fallback>"
            "</mc:AlternateContent>"
        )
        choice = alt[0]
        run_el = drawing.getparent()
        idx = list(run_el).index(drawing)
        run_el.remove(drawing)
        choice.append(drawing)
        run_el.insert(idx, alt)


def _attach_section_background(
    section: Any,
    image_path: Path,
    *,
    width_cm: float = A4_WIDTH_CM,
    height_cm: float = A4_HEIGHT_CM,
) -> None:
    """Anchor a full-bleed background image in section.header at exact page (0, 0)."""
    if not image_path.is_file():
        return
    section.header.is_linked_to_previous = False
    bg_p = section.header.paragraphs[0] if section.header.paragraphs else section.header.add_paragraph()
    bg_p.text = ""
    bg_p.paragraph_format.space_before = Pt(0)
    bg_p.paragraph_format.space_after = Pt(0)
    bg_p.paragraph_format.line_spacing = Pt(1)
    _add_behind_page_image(bg_p, image_path, width_cm=width_cm, height_cm=height_cm, pos_x_cm=0.0, pos_y_cm=0.0)


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(existing)
    tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>'))


def _set_cell_margins(cell: Any, *, top: int = 90, bottom: int = 90, left: int = 120, right: int = 120) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(existing)
    tc_pr.append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="{top}" w:type="dxa"/>'
            f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
            f'<w:left w:w="{left}" w:type="dxa"/>'
            f'<w:right w:w="{right}" w:type="dxa"/>'
            "</w:tcMar>"
        )
    )


def _set_table_borders(
    table: Any,
    *,
    top: tuple[str, str, str] | None = None,
    bottom: tuple[str, str, str] | None = None,
    left: tuple[str, str, str] | None = None,
    right: tuple[str, str, str] | None = None,
    inside_h: tuple[str, str, str] | None = None,
    inside_v: tuple[str, str, str] | None = None,
) -> None:
    tbl_pr = table._tbl.tblPr
    for existing in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(existing)

    def _edge(tag: str, spec: tuple[str, str, str] | None) -> str:
        if spec is None:
            return f'<w:{tag} w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        val, sz, color = spec
        return f'<w:{tag} w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'

    xml = (
        f'<w:tblBorders {nsdecls("w")}>'
        + _edge("top", top)
        + _edge("left", left)
        + _edge("bottom", bottom)
        + _edge("right", right)
        + _edge("insideH", inside_h)
        + _edge("insideV", inside_v)
        + "</w:tblBorders>"
    )
    tbl_pr.append(parse_xml(xml))


def _set_table_fixed_width(table: Any, width_cm: float, col_widths_cm: list[float] | tuple[float, ...] | None = None) -> None:
    tbl_pr = table._tbl.tblPr
    for tag in ("w:tblW", "w:tblLayout"):
        for el in tbl_pr.findall(qn(tag)):
            tbl_pr.remove(el)
    w_dxa = int(round(width_cm * 566.929))
    tbl_pr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{w_dxa}" w:type="dxa"/>'))
    tbl_pr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))
    if col_widths_cm:
        tbl_grid = table._tbl.tblGrid
        if tbl_grid is not None:
            for gc in list(tbl_grid):
                tbl_grid.remove(gc)
            for cw in col_widths_cm:
                cw_dxa = max(120, int(round(cw * 566.929)))
                tbl_grid.append(parse_xml(f'<w:gridCol {nsdecls("w")} w:w="{cw_dxa}"/>'))


def _set_row_cant_split(row: Any) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))


def _set_row_header(row: Any) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))


def _add_pageref_field(
    paragraph: Any,
    bookmark_name: str,
    *,
    size_pt: float = 10.0,
    bold: bool = False,
    color: RGBColor = C_HEADING,
) -> Any:
    """Insert a dynamic Word PAGEREF field pointing to a heading bookmark and return its cached text run."""
    r1 = paragraph.add_run()
    _set_run_font(r1, size_pt=size_pt, bold=bold, color=color)
    r1._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="begin"/>'))

    r2 = paragraph.add_run()
    _set_run_font(r2, size_pt=size_pt, bold=bold, color=color)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" PAGEREF {bookmark_name} \\h "
    r2._r.append(instr)

    r3 = paragraph.add_run()
    _set_run_font(r3, size_pt=size_pt, bold=bold, color=color)
    r3._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="separate"/>'))

    r4 = paragraph.add_run("—")
    _set_run_font(r4, size_pt=size_pt, bold=bold, color=color)

    r5 = paragraph.add_run()
    _set_run_font(r5, size_pt=size_pt, bold=bold, color=color)
    r5._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="end"/>'))
    return r4


def _extract_pdf_pages_text(pdf_path: Path) -> list[str]:
    """Extract per-page plain text from a rendered PDF using whichever backend is installed."""
    try:
        import fitz  # type: ignore[import-untyped]

        with fitz.open(str(pdf_path)) as pdf:
            return [page.get_text("text") or "" for page in pdf]
    except Exception:
        pass
    try:
        import pdfplumber  # type: ignore[import-untyped]

        with pdfplumber.open(str(pdf_path)) as pdf:
            return [(page.extract_text() or "") for page in pdf.pages]
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore[import-untyped]

        reader = PdfReader(str(pdf_path))
        return [(page.extract_text() or "") for page in reader.pages]
    except Exception:
        pass
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.split("\x0c")
        except Exception:
            pass
    return []


def _parse_toc_page_numbers(pages_text: list[str], toc_items: list[tuple[int, str, str]]) -> dict[str, str]:
    """Match LibreOffice-evaluated TOC entries in PDF text back to bookmark -> page number."""
    if not pages_text or not toc_items:
        return {}
    toc_start = None
    for idx, page_txt in enumerate(pages_text):
        first_lines = [ln.strip() for ln in page_txt.splitlines() if ln.strip()][:3]
        if any(ln == "目录" for ln in first_lines):
            toc_start = idx
            break
    if toc_start is None:
        return {}

    # Collect lines from the TOC page (and a second page if TOC ever spills over, stopping before body)
    toc_lines: list[str] = []
    for page_txt in pages_text[toc_start : toc_start + 2]:
        toc_lines.extend(ln.strip() for ln in page_txt.splitlines() if ln.strip())

    def _norm(s: str) -> str:
        return re.sub(r"\s+", "", s)

    resolved: dict[str, str] = {}
    cursor = 0
    total = len(toc_lines)
    for _, label, bm_name in toc_items:
        target = _norm(label)
        if not target:
            continue
        found_idx = None
        for i in range(cursor, total):
            cur = _norm(toc_lines[i])
            if cur == target or (len(target) >= 4 and cur.startswith(target)):
                found_idx = i
                break
            if i + 1 < total and _norm(toc_lines[i] + toc_lines[i + 1]) == target:
                found_idx = i + 1
                break
        if found_idx is None:
            continue
        # Look for the page number on the same line (trailing digits) or the immediately following line
        m_same = re.search(r"(\d+)\s*$", toc_lines[found_idx])
        if m_same and _norm(toc_lines[found_idx][: m_same.start()]) == target:
            resolved[bm_name] = m_same.group(1)
            cursor = found_idx + 1
        elif found_idx + 1 < total and re.fullmatch(r"\d+", toc_lines[found_idx + 1]):
            resolved[bm_name] = toc_lines[found_idx + 1]
            cursor = found_idx + 2
        else:
            cursor = found_idx + 1
    return resolved


def _backfill_toc_page_numbers(
    doc: Document,
    output_path: Path,
    toc_items: list[tuple[int, str, str]],
    pageref_runs: dict[str, Any],
    *,
    export_pdf_path: Path | None = None,
) -> bool:
    """Evaluate real PAGEREF page numbers via headless LibreOffice PDF export and write them into the DOCX cache.

    When *export_pdf_path* is provided, the same LibreOffice PDF render is copied there directly so
    Word+PDF generation only invokes LibreOffice once.
    """
    if not toc_items or not pageref_runs:
        return False
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False
    try:
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            proc = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(output_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
            )
            pdf_path = tmp_path / f"{output_path.stem}.pdf"
            if proc.returncode != 0 or not pdf_path.is_file():
                return False
            if export_pdf_path is not None:
                export_pdf_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(pdf_path, export_pdf_path)
            pages_text = _extract_pdf_pages_text(pdf_path)
            resolved = _parse_toc_page_numbers(pages_text, toc_items)
            if not resolved:
                return False
            updated = False
            for bm_name, page_str in resolved.items():
                run = pageref_runs.get(bm_name)
                if run is not None:
                    run.text = page_str
                    updated = True
            if updated:
                doc.save(str(output_path))
            return updated
    except Exception:
        return False


def _add_bookmark(paragraph: Any, bookmark_id: int, bookmark_name: str) -> None:
    start = parse_xml(f'<w:bookmarkStart {nsdecls("w")} w:id="{bookmark_id}" w:name="{bookmark_name}"/>')
    end = parse_xml(f'<w:bookmarkEnd {nsdecls("w")} w:id="{bookmark_id}"/>')
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _add_page_number_field(
    paragraph: Any,
    *,
    size_pt: float = 9.0,
    bold: bool = False,
    color: RGBColor = C_FOOTER_NUM,
) -> None:
    """Insert a dynamic Word PAGE field."""
    r1 = paragraph.add_run()
    _set_run_font(r1, size_pt=size_pt, bold=bold, color=color)
    r1._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="begin"/>'))

    r2 = paragraph.add_run()
    _set_run_font(r2, size_pt=size_pt, bold=bold, color=color)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    r2._r.append(instr)

    r3 = paragraph.add_run()
    _set_run_font(r3, size_pt=size_pt, bold=bold, color=color)
    r3._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="separate"/>'))

    r4 = paragraph.add_run("1")
    _set_run_font(r4, size_pt=size_pt, bold=bold, color=color)

    r5 = paragraph.add_run()
    _set_run_font(r5, size_pt=size_pt, bold=bold, color=color)
    r5._r.append(parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="end"/>'))


def _enable_update_fields_on_open(doc: Document) -> None:
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        settings.append(parse_xml(f'<w:updateFields {nsdecls("w")} w:val="true"/>'))


def _configure_section_a4(
    section: Any,
    *,
    top_cm: float,
    bottom_cm: float,
    left_cm: float,
    right_cm: float,
    header_cm: float = 1.1,
    footer_cm: float = 1.1,
) -> None:
    section.page_width = Cm(A4_WIDTH_CM)
    section.page_height = Cm(A4_HEIGHT_CM)
    section.top_margin = Cm(top_cm)
    section.bottom_margin = Cm(bottom_cm)
    section.left_margin = Cm(left_cm)
    section.right_margin = Cm(right_cm)
    section.header_distance = Cm(header_cm)
    section.footer_distance = Cm(footer_cm)


def _clear_header_footer(section: Any) -> None:
    for hf in (
        section.header,
        section.footer,
        section.even_page_header,
        section.even_page_footer,
        section.first_page_header,
        section.first_page_footer,
    ):
        hf.is_linked_to_previous = False
        for p in list(hf.paragraphs):
            p.text = ""
        for t in list(hf.tables):
            t._element.getparent().remove(t._element)


def _set_paragraph_bottom_border(paragraph: Any, *, color: str = HEX_HEADER_BORDER, sz: str = "4") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    for existing in ppr.findall(qn("w:pBdr")):
        ppr.remove(existing)
    ppr.append(
        parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'<w:bottom w:val="single" w:sz="{sz}" w:space="1" w:color="{color}"/>'
            "</w:pBdr>"
        )
    )


def _build_body_header(header: Any, *, header_title: str, logo_path: Path) -> None:
    """Uniform body header matching previous cecemate-format: left logo + right title + subtle bottom rule."""
    header.is_linked_to_previous = False
    p = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
    p.text = ""
    # Use Normal style so Word/LibreOffice's built-in Header center tab stop does not intercept \t
    p.style = "Normal"
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.tab_stops.clear_all()
    p.paragraph_format.tab_stops.add_tab_stop(Cm(BODY_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT)
    _set_paragraph_bottom_border(p, color=HEX_HEADER_BORDER, sz="4")

    if logo_path.is_file():
        p.add_run().add_picture(str(logo_path), width=Cm(2.90), height=Cm(0.55))
    rt = p.add_run(f"\t{header_title}")
    _set_run_font(rt, size_pt=9.0, bold=False, color=C_HEADER_TITLE)


def _build_body_footer(footer: Any) -> None:
    """Uniform body footer matching previous cecemate-format: right-aligned 9pt PAGE number."""
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.text = ""
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    _add_page_number_field(p, size_pt=9.0, bold=False, color=C_FOOTER_NUM)


def _add_callout_box(doc: Document, text: str, *, tone: str = "info", label: str | None = None) -> None:
    fill = HEX_WARN_BG if tone == "warning" else HEX_SOURCE_BG
    border = HEX_WARN_BORDER if tone == "warning" else HEX_SOURCE_BORDER
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_fixed_width(tbl, BODY_WIDTH_CM)
    _set_table_borders(
        tbl,
        top=("dashed", "6", border),
        bottom=("dashed", "6", border),
        left=("dashed", "6", border),
        right=("dashed", "6", border),
    )
    cell = tbl.cell(0, 0)
    cell.width = Cm(BODY_WIDTH_CM)
    _set_cell_shading(cell, fill)
    _set_cell_margins(cell, top=110, bottom=110, left=160, right=160)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.45
    if label:
        rl = p.add_run(f"{label}  ")
        _set_run_font(rl, size_pt=8.5, bold=True, color=C_SOURCE_LABEL if tone != "warning" else RGBColor(0xB4, 0x53, 0x09))
        rt = p.add_run(text)
        _set_run_font(rt, size_pt=8.5, bold=False, color=C_MUTED)
    else:
        _add_inline_markdown_runs(p, text, size_pt=9.5, color=C_BODY)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(6)


C_DYNAMICS_BODY = RGBColor(0x62, 0x6A, 0x71)  # Figma #626A71
C_INDUSTRY_TAG = RGBColor(0x01, 0x6A, 0xDE)   # Figma #016ADE
HEX_JUDGMENT_BG = "F2F8FF"                    # Figma #F2F8FF
HEX_JUDGMENT_BORDER = "E0EEFF"                # Figma #E0EEFF


def _draw_asymmetric_rounded_rect(
    width: int,
    height: int,
    *,
    r_tl: int,
    r_tr: int,
    r_br: int,
    r_bl: int,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
    border_w: int,
) -> Any:
    """Draw a crisp RGBA rectangle with independent corner radii (e.g. Figma tl=16, tr=2, br=16, bl=2)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    def _mask(w: int, h: int, rtl: int, rtr: int, rbr: int, rbl: int) -> Any:
        m = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(m)
        left_cut = max(rtl, rbl)
        right_cut = max(rtr, rbr)
        top_cut = max(rtl, rtr)
        bot_cut = max(rbl, rbr)
        d.rectangle((left_cut, top_cut, w - right_cut - 1, h - bot_cut - 1), fill=255)
        d.rectangle((rtl, 0, w - rtr - 1, top_cut), fill=255)
        d.rectangle((rbl, h - bot_cut - 1, w - rbr - 1, h - 1), fill=255)
        d.rectangle((0, rtl, left_cut, h - rbl - 1), fill=255)
        d.rectangle((w - right_cut - 1, rtr, w - 1, h - rbr - 1), fill=255)
        if rtl > 0:
            d.pieslice((0, 0, rtl * 2, rtl * 2), 180, 270, fill=255)
        if rtr > 0:
            d.pieslice((w - rtr * 2 - 1, 0, w - 1, rtr * 2), 270, 360, fill=255)
        if rbr > 0:
            d.pieslice((w - rbr * 2 - 1, h - rbr * 2 - 1, w - 1, h - 1), 0, 90, fill=255)
        if rbl > 0:
            d.pieslice((0, h - rbl * 2 - 1, rbl * 2, h - 1), 90, 180, fill=255)
        return m

    outer_mask = _mask(width, height, r_tl, r_tr, r_br, r_bl)
    border_layer = Image.new("RGBA", (width, height), outline)
    img.paste(border_layer, (0, 0), outer_mask)

    iw = max(1, width - border_w * 2)
    ih = max(1, height - border_w * 2)
    inner_mask = _mask(
        iw,
        ih,
        max(0, r_tl - border_w),
        max(0, r_tr - border_w),
        max(0, r_br - border_w),
        max(0, r_bl - border_w),
    )
    fill_layer = Image.new("RGBA", (iw, ih), fill)
    img.paste(fill_layer, (border_w, border_w), inner_mask)
    return img


def _render_company_header_png(
    company: str,
    sub_ind: str,
    *,
    max_width_cm: float = BODY_WIDTH_CM,
) -> tuple[BytesIO, float, float] | None:
    """Render Company Name + 10px gap + Blue Industry Tag Pill dead-center aligned (Figma 141:427)."""
    comp_label = (company or "").strip()
    tag_label = (sub_ind or "").strip()
    if not comp_label:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    bold_font_path = _find_cjk_bold_font_path()
    reg_font_path = _find_cjk_regular_font_path() or bold_font_path
    if bold_font_path is None or reg_font_path is None:
        return None

    scale = 4
    dpi = 96.0 * scale
    max_w_px = int(round((max_width_cm / 2.54) * dpi))
    px_scale = max_w_px / 706.0  # Figma 141:228 content width = 826 - 60*2

    comp_font_px = max(14, int(round(16.5 * px_scale)))
    tag_font_px = max(12, int(round(13.0 * px_scale)))
    try:
        comp_font = ImageFont.truetype(str(bold_font_path), comp_font_px)
        tag_font = ImageFont.truetype(str(reg_font_path), tag_font_px)
    except Exception:
        return None

    probe = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    cb = probe.textbbox((0, 0), comp_label, font=comp_font)
    cw, ch = cb[2] - cb[0], cb[3] - cb[1]

    gap_px = int(round(10.0 * px_scale))
    tag_pad_x = int(round(8.0 * px_scale))
    tag_pad_y = int(round(3.0 * px_scale))
    tag_radius = int(round(4.0 * px_scale))

    if tag_label:
        tb = probe.textbbox((0, 0), tag_label, font=tag_font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pill_w = tw + tag_pad_x * 2
        pill_h = max(th + tag_pad_y * 2, int(round(23.0 * px_scale)))
    else:
        tb = (0, 0, 0, 0)
        tw, th, pill_w, pill_h = 0, 0, 0, 0

    total_w = cw + (gap_px + pill_w if tag_label else 0) + int(round(4 * px_scale))
    row_h = max(ch, pill_h) + int(round(4 * px_scale))

    if total_w <= max_w_px:
        img = Image.new("RGBA", (total_w, row_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        cy = (row_h - ch) / 2.0 - cb[1]
        draw.text((-cb[0], cy), comp_label, font=comp_font, fill=(0x28, 0x2B, 0x2E, 255))
        if tag_label:
            px0 = cw + gap_px
            py0 = int(round((row_h - pill_h) / 2.0))
            draw.rounded_rectangle(
                (px0, py0, px0 + pill_w - 1, py0 + pill_h - 1),
                radius=tag_radius,
                fill=(0xE8, 0xF3, 0xFF, 255),
            )
            tx = px0 + (pill_w - tw) / 2.0 - tb[0]
            ty = py0 + (pill_h - th) / 2.0 - tb[1]
            draw.text((tx, ty), tag_label, font=tag_font, fill=(0x01, 0x6A, 0xDE, 255))
    else:
        # Wrap long company names cleanly onto 2+ lines and place tag pill on the line below
        comp_lines: list[str] = []
        cur = ""
        for ch in comp_label:
            cand = cur + ch
            b = probe.textbbox((0, 0), cand, font=comp_font)
            if cur and (b[2] - b[0]) > max_w_px:
                comp_lines.append(cur)
                cur = ch
            else:
                cur = cand
        if cur:
            comp_lines.append(cur)
        comp_line_h = int(round(ch * 1.3))
        line_gap = int(round(6.0 * px_scale))
        max_line_w = max((probe.textbbox((0, 0), ln, font=comp_font)[2] - probe.textbbox((0, 0), ln, font=comp_font)[0]) for ln in comp_lines)
        img_w = min(max_w_px, max(max_line_w, pill_w) + int(round(4 * px_scale)))
        img_h = comp_line_h * len(comp_lines) + (line_gap + pill_h if tag_label else 0) + int(round(4 * px_scale))
        img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        y_cur = 0
        for ln in comp_lines:
            lb = draw.textbbox((0, 0), ln, font=comp_font)
            draw.text((-lb[0], y_cur - lb[1]), ln, font=comp_font, fill=(0x28, 0x2B, 0x2E, 255))
            y_cur += comp_line_h
        if tag_label:
            py0 = y_cur + line_gap
            draw.rounded_rectangle(
                (0, py0, pill_w - 1, py0 + pill_h - 1),
                radius=tag_radius,
                fill=(0xE8, 0xF3, 0xFF, 255),
            )
            tx = (pill_w - tw) / 2.0 - tb[0]
            ty = py0 + (pill_h - th) / 2.0 - tb[1]
            draw.text((tx, ty), tag_label, font=tag_font, fill=(0x01, 0x6A, 0xDE, 255))

    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf, (img.width / dpi) * 2.54, (img.height / dpi) * 2.54


def _render_industry_judgment_card_png(
    judgment: str,
    badge_path: Path,
    *,
    width_cm: float = BODY_WIDTH_CM,
) -> tuple[BytesIO, float, float] | None:
    """Render Figma 141:1709 asymmetric-corner judgment card (tl=16px, tr=2px, br=16px, bl=2px) at 4x DPI."""
    clean_text = re.sub(r"\*\*([^*]+)\*\*", r"\1", (judgment or "").strip())
    if not clean_text:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    font_path = _find_cjk_regular_font_path() or _find_cjk_bold_font_path()
    if font_path is None:
        return None

    scale = 4
    dpi = 96.0 * scale
    width_px = int(round((width_cm / 2.54) * dpi))
    px_scale = width_px / 706.0

    pad_x = int(round(16.0 * px_scale))
    pad_y = int(round(12.0 * px_scale))
    gap_y = int(round(8.0 * px_scale))
    border_w = max(2, int(round(1.0 * px_scale)))
    r_lg = int(round(16.0 * px_scale))
    r_sm = int(round(2.0 * px_scale))

    font_px = max(12, int(round(13.5 * px_scale)))
    line_h = int(round(22.0 * px_scale))
    try:
        font = ImageFont.truetype(str(font_path), font_px)
    except Exception:
        return None

    max_text_w = width_px - pad_x * 2
    probe = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    lines: list[str] = []
    for para in clean_text.splitlines():
        para = para.strip()
        if not para:
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            bbox = probe.textbbox((0, 0), cand, font=font)
            if cur and (bbox[2] - bbox[0]) > max_text_w:
                lines.append(cur)
                cur = ch
            else:
                cur = cand
        if cur:
            lines.append(cur)

    badge_h = int(round(16.0 * px_scale))
    badge_w = int(round(78.0 * px_scale))
    text_block_h = max(line_h, len(lines) * line_h)
    height_px = pad_y * 2 + badge_h + gap_y + text_block_h

    img = _draw_asymmetric_rounded_rect(
        width_px,
        height_px,
        r_tl=r_lg,
        r_tr=r_sm,
        r_br=r_lg,
        r_bl=r_sm,
        fill=(0xF2, 0xF8, 0xFF, 255),
        outline=(0xE0, 0xEE, 0xFF, 255),
        border_w=border_w,
    )

    if badge_path.is_file():
        with Image.open(badge_path) as raw_badge:
            badge_img = raw_badge.convert("RGBA").resize((badge_w, badge_h), Image.Resampling.LANCZOS)
        img.alpha_composite(badge_img, (pad_x, pad_y))

    draw = ImageDraw.Draw(img)
    y_cursor = pad_y + badge_h + gap_y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        glyph_h = bbox[3] - bbox[1]
        ty = y_cursor + (line_h - glyph_h) / 2.0 - bbox[1]
        draw.text((pad_x, ty), line, font=font, fill=(0x28, 0x2B, 0x2E, 255))
        y_cursor += line_h

    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf, width_cm, (height_px / dpi) * 2.54


def _add_industry_dynamics_block(
    doc: Document,
    *,
    title: str,
    entries: list[dict[str, Any]],
    shared_dir: Path,
) -> None:
    """Render per-industry key enterprise dynamics in Figma 141:228 card flow (no overflowing 4-col table)."""
    if not entries:
        return
    if title:
        tp = doc.add_paragraph()
        tp.paragraph_format.keep_with_next = True
        tp.paragraph_format.space_before = Pt(10)
        tp.paragraph_format.space_after = Pt(8)
        tp.paragraph_format.line_spacing = 1.35
        tr = tp.add_run(title)
        _set_run_font(tr, size_pt=12.0, bold=True, color=C_HEADING)

    badge_path = shared_dir / "industry_judgment_badge.png"

    for idx, entry in enumerate(entries):
        company = str(entry.get("company") or "").strip()
        sub_ind = str(entry.get("sub_industry") or "").strip()
        dynamics = str(entry.get("dynamics") or "").strip()
        judgment = str(entry.get("judgment") or "").strip()

        # 1. Company name + inline blue industry tag pill (dead-center aligned via 4x PNG, fallback to runs)
        hp = doc.add_paragraph()
        hp.paragraph_format.keep_with_next = True
        hp.paragraph_format.left_indent = Cm(0)
        hp.paragraph_format.first_line_indent = Cm(0)
        hp.paragraph_format.space_before = Pt(4 if idx == 0 else 10)
        hp.paragraph_format.space_after = Pt(4)
        hp.paragraph_format.line_spacing = 1.0
        hdr_png = _render_company_header_png(company, sub_ind, max_width_cm=BODY_WIDTH_CM)
        if hdr_png is not None:
            hbuf, hw_cm, hh_cm = hdr_png
            shape = hp.add_run().add_picture(hbuf, width=Cm(hw_cm), height=Cm(hh_cm))
            doc_pr = shape._inline.find(qn("wp:docPr"))
            if doc_pr is not None:
                doc_pr.set("descr", f"{company} {sub_ind}".strip())
        else:
            if company:
                rc = hp.add_run(company)
                _set_run_font(rc, size_pt=11.0, bold=True, color=C_HEADING)
            if sub_ind:
                rt = hp.add_run(f"  [{sub_ind}]")
                _set_run_font(rt, size_pt=9.0, bold=False, color=C_INDUSTRY_TAG)

        # 2. Flowing "本期动态：" paragraph (never inside a table cell, so long text paginates cleanly)
        if dynamics:
            lp = doc.add_paragraph()
            lp.paragraph_format.keep_with_next = True
            lp.paragraph_format.space_before = Pt(0)
            lp.paragraph_format.space_after = Pt(2)
            lp.paragraph_format.line_spacing = 1.45
            rl = lp.add_run("本期动态：")
            _set_run_font(rl, size_pt=9.5, bold=False, color=C_HEADING)

            dp = doc.add_paragraph()
            dp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            dp.paragraph_format.space_before = Pt(0)
            dp.paragraph_format.space_after = Pt(6)
            dp.paragraph_format.line_spacing = 1.6
            _add_inline_markdown_runs(dp, dynamics, size_pt=9.5, color=C_DYNAMICS_BODY)

        # 3. Asymmetric-corner "行业研判" card (Figma 141:1709: tl=16px, br=16px, tr=2px, bl=2px; #F2F8FF / #E0EEFF)
        if judgment:
            card_png = _render_industry_judgment_card_png(judgment, badge_path, width_cm=BODY_WIDTH_CM)
            if card_png is not None:
                cbuf, cw_cm, ch_cm = card_png
                cp = doc.add_paragraph()
                cp.paragraph_format.left_indent = Cm(0)
                cp.paragraph_format.first_line_indent = Cm(0)
                cp.paragraph_format.space_before = Pt(0)
                cp.paragraph_format.space_after = Pt(8)
                cp.paragraph_format.line_spacing = 1.0
                shape = cp.add_run().add_picture(cbuf, width=Cm(cw_cm), height=Cm(ch_cm))
                doc_pr = shape._inline.find(qn("wp:docPr"))
                if doc_pr is not None:
                    doc_pr.set("descr", f"行业研判：{judgment}")
            else:
                tbl = doc.add_table(rows=1, cols=1)
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                _set_table_fixed_width(tbl, BODY_WIDTH_CM)
                _set_table_borders(
                    tbl,
                    top=("single", "6", HEX_JUDGMENT_BORDER),
                    bottom=("single", "6", HEX_JUDGMENT_BORDER),
                    left=("single", "6", HEX_JUDGMENT_BORDER),
                    right=("single", "6", HEX_JUDGMENT_BORDER),
                )
                _set_row_cant_split(tbl.rows[0])
                cell = tbl.cell(0, 0)
                cell.width = Cm(BODY_WIDTH_CM)
                _set_cell_shading(cell, HEX_JUDGMENT_BG)
                _set_cell_margins(cell, top=140, bottom=140, left=220, right=220)

                bp = cell.paragraphs[0]
                bp.alignment = WD_ALIGN_PARAGRAPH.LEFT
                bp.paragraph_format.left_indent = Cm(0)
                bp.paragraph_format.first_line_indent = Cm(0)
                bp.paragraph_format.space_before = Pt(0)
                bp.paragraph_format.space_after = Pt(4)
                bp.paragraph_format.line_spacing = 1.0
                if badge_path.is_file():
                    bp.add_run().add_picture(str(badge_path), width=Cm(1.95), height=Cm(0.40))
                else:
                    rb = bp.add_run("行业研判")
                    _set_run_font(rb, size_pt=9.5, bold=True, color=C_INDUSTRY_TAG)

                jp = cell.add_paragraph()
                jp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                jp.paragraph_format.space_before = Pt(0)
                jp.paragraph_format.space_after = Pt(0)
                jp.paragraph_format.line_spacing = 1.45
                _add_inline_markdown_runs(jp, judgment, size_pt=9.5, color=C_HEADING)

                sp = doc.add_paragraph()
                sp.paragraph_format.space_before = Pt(0)
                sp.paragraph_format.space_after = Pt(6)
                sp.paragraph_format.line_spacing = 1.0


def _add_styled_table(
    doc: Document,
    *,
    caption: str,
    columns: list[dict[str, Any]],
    rows: list[list[str]],
    source: str | None = None,
    variant: str = "default",
) -> None:
    is_appendix = variant == "appendix"
    if caption:
        cp = doc.add_paragraph()
        cp.paragraph_format.space_before = Pt(8)
        cp.paragraph_format.space_after = Pt(4)
        cp.paragraph_format.keep_with_next = True
        rc = cp.add_run(caption)
        _set_run_font(rc, size_pt=9.5, bold=True, color=C_HEADING)

    ncols = len(columns)
    tbl = doc.add_table(rows=1 + len(rows), cols=ncols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_fixed_width(tbl, BODY_WIDTH_CM)
    if is_appendix:
        # Figma 145:1749 appendix table: completely borderless, #F5F8FB header, #FBFBFC zebra rows
        _set_table_borders(tbl)
    else:
        _set_table_borders(
            tbl,
            top=("single", "4", HEX_TBL_BORDER),
            bottom=("single", "6", HEX_TBL_BORDER),
            inside_h=("single", "4", "EDF0F5"),
        )

    def _col_align(align_str: Any) -> Any:
        if align_str == "right":
            return WD_ALIGN_PARAGRAPH.RIGHT
        if align_str == "center":
            return WD_ALIGN_PARAGRAPH.CENTER
        return WD_ALIGN_PARAGRAPH.LEFT

    raw_widths = [float(c.get("width_cm") or (BODY_WIDTH_CM / max(1, ncols))) for c in columns]
    total_raw = sum(raw_widths) or BODY_WIDTH_CM
    scaled_widths = [w * BODY_WIDTH_CM / total_raw for w in raw_widths]
    _set_table_fixed_width(tbl, BODY_WIDTH_CM, col_widths_cm=scaled_widths)

    # Header row
    hdr_row = tbl.rows[0]
    _set_row_header(hdr_row)
    _set_row_cant_split(hdr_row)
    hdr_fill = "F5F8FB" if is_appendix else HEX_TBL_HEADER
    hdr_pad_v = 125 if is_appendix else 110
    hdr_pad_h = 75 if is_appendix else 110
    for c_idx, col in enumerate(columns):
        cell = hdr_row.cells[c_idx]
        cell.width = Cm(scaled_widths[c_idx])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_shading(cell, hdr_fill)
        _set_cell_margins(cell, top=hdr_pad_v, bottom=hdr_pad_v, left=hdr_pad_h, right=hdr_pad_h)
        p = cell.paragraphs[0]
        p.alignment = _col_align(col.get("align"))
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(str(col.get("label") or ""))
        _set_run_font(
            r,
            size_pt=8.5 if is_appendix else 9.0,
            bold=not is_appendix,
            color=C_DYNAMICS_BODY if is_appendix else C_MUTED,
        )

    # Data rows
    row_pad_v = 100 if is_appendix else 95
    row_pad_h = 75 if is_appendix else 110
    zebra_fill = "FBFBFC" if is_appendix else HEX_TBL_ZEBRA
    for r_idx, row_vals in enumerate(rows):
        row_obj = tbl.rows[r_idx + 1]
        _set_row_cant_split(row_obj)
        fill = zebra_fill if r_idx % 2 == 1 else "FFFFFF"
        for c_idx in range(ncols):
            cell = row_obj.cells[c_idx]
            cell.width = Cm(scaled_widths[c_idx])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if fill != "FFFFFF":
                _set_cell_shading(cell, fill)
            _set_cell_margins(cell, top=row_pad_v, bottom=row_pad_v, left=row_pad_h, right=row_pad_h)
            p = cell.paragraphs[0]
            p.alignment = _col_align(columns[c_idx].get("align"))
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.35
            val = str(row_vals[c_idx]) if c_idx < len(row_vals) else ""
            r = p.add_run(val)
            _set_run_font(
                r,
                size_pt=8.5 if is_appendix else 8.8,
                bold=False,
                color=C_HEADING if is_appendix else C_BODY,
            )

    # Gap + dashed source box matching Figma 正文1 (6721:83826)
    if source:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        clean_src = re.sub(r"^(?:数据来源|资料来源)[:：]\s*", "", source.strip())
        _add_callout_box(doc, clean_src, tone="info", label="资料来源")
    else:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(6)


def _format_numbered_headings(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assign chapter numbering ('一、...', '1.1 ...') matching Figma 正文1 & 目录."""
    out: list[dict[str, Any]] = []
    h1_idx = 0
    h2_idx = 0
    for blk in blocks:
        if blk.get("type") != "heading":
            out.append(blk)
            continue
        lvl = int(blk.get("level") or 1)
        text = str(blk.get("text") or "").strip()
        numbered = blk.get("numbered", True)
        if lvl == 1:
            if numbered:
                h1_idx += 1
                h2_idx = 0
                cn = CN_NUMS[h1_idx - 1] if h1_idx <= len(CN_NUMS) else str(h1_idx)
                display = f"{cn}、{text}"
            else:
                display = text
            out.append({**blk, "_display_text": display})
        elif lvl == 2:
            if numbered and h1_idx > 0:
                h2_idx += 1
                display = f"{h1_idx}.{h2_idx} {text}"
            else:
                display = text
            out.append({**blk, "_display_text": display})
        else:
            out.append({**blk, "_display_text": text})
    return out


def _cover_title_size_pt(title: str) -> float:
    """Adapt cover title font size so 16-32 char titles wrap cleanly in 2 lines without wave overlap."""
    length = len((title or "").strip())
    if length <= 18:
        return 36.0
    if length <= 24:
        return 30.0
    if length <= 30:
        return 25.0
    return 22.0


def _find_cjk_regular_font_path() -> Path | None:
    """Locate a regular-weight system CJK font across Windows, macOS, and Linux Docker containers."""
    candidates = (
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc"),
        Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _find_cjk_bold_font_path() -> Path | None:
    """Locate a system CJK font across Windows, macOS, and Linux Docker containers."""
    candidates = (
        # Windows
        Path("C:/Windows/Fonts/msyhbd.ttc"),
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        # Linux (Debian/Ubuntu/Alpine containers used by DeerFlow + LibreOffice)
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
        # macOS
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _render_cover_date_pill_png(text: str) -> tuple[BytesIO, float, float] | None:
    """Render a 4x supersampled transparent PNG date badge measured from actual glyph bbox.

    Guarantees zero text clipping or border overflow across Word, WPS, LibreOffice, and docx-preview.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    font_path = _find_cjk_bold_font_path()
    if font_path is None:
        return None

    scale = 4  # 4x supersampling (~384 DPI) for razor-sharp edges
    dpi = 96.0 * scale
    font_px = int(round(14.5 * dpi / 72.0))
    try:
        font = ImageFont.truetype(str(font_path), font_px)
    except OSError:
        return None

    # Measure exact rendered glyph box so text can never clip or touch border
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    x0, y0, x1, y1 = probe.textbbox((0, 0), text, font=font)
    text_w = x1 - x0
    text_h = y1 - y0

    pad_x = int(round(0.42 * dpi / 2.54))  # ~0.42cm left/right padding
    pad_y = int(round(0.24 * dpi / 2.54))  # ~0.24cm top/bottom padding
    border_px = max(2, int(round(1.35 * dpi / 72.0)))
    # Add 2px outer safety margin so antialiased stroke never clips at PNG edge
    margin = border_px + 2
    box_w = text_w + 2 * pad_x
    box_h = text_h + 2 * pad_y
    img_w = box_w + 2 * margin
    img_h = box_h + 2 * margin

    img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Figma asymmetric rounded rectangle: top-left & bottom-right rounded, top-right & bottom-left square
    radius = int(round(box_h * 0.42))
    draw.rounded_rectangle(
        (margin, margin, margin + box_w - 1, margin + box_h - 1),
        radius=radius,
        outline=(0x94, 0xC7, 0xFF, 0xFF),
        width=border_px,
        corners=(True, False, True, False),
    )

    tx = margin + (box_w - text_w) / 2.0 - x0
    ty = margin + (box_h - text_h) / 2.0 - y0
    draw.text((tx, ty), text, font=font, fill=(0x15, 0x67, 0xDF, 0xFF))

    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    width_cm = img_w * 2.54 / dpi
    height_cm = img_h * 2.54 / dpi
    return buf, width_cm, height_cm


def _add_cover_date_pill(doc: Document, month_label: str) -> None:
    """Insert the Figma-style cover date badge (PIL bbox-measured PNG, with generous table fallback)."""
    text = (month_label or "").strip() or f"{date.today().year}年{date.today().month}月"
    rendered = _render_cover_date_pill_png(text)
    if rendered is not None:
        buf, w_cm, h_cm = rendered
        pill_p = doc.add_paragraph()
        pill_p.paragraph_format.space_before = Pt(0)
        pill_p.paragraph_format.space_after = Pt(14)
        pill_p.add_run().add_picture(buf, width=Cm(w_cm), height=Cm(h_cm))
        return

    # Fallback when Pillow or system CJK font is unavailable: generous fixed-width transparent table
    weighted_len = sum(1.0 if ord(ch) > 127 else 0.62 for ch in text)
    pill_w_cm = max(4.2, min(6.6, weighted_len * 0.56 + 1.5))
    pill_tbl = doc.add_table(rows=1, cols=1)
    pill_tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    _set_table_fixed_width(pill_tbl, pill_w_cm)
    _set_table_borders(
        pill_tbl,
        top=("single", "8", HEX_PILL_BORDER),
        bottom=("single", "8", HEX_PILL_BORDER),
        left=("single", "8", HEX_PILL_BORDER),
        right=("single", "8", HEX_PILL_BORDER),
    )
    pcell = pill_tbl.cell(0, 0)
    pcell.width = Cm(pill_w_cm)
    pcell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    _set_cell_margins(pcell, top=55, bottom=55, left=140, right=140)
    pp = pcell.paragraphs[0]
    pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pp.paragraph_format.space_before = Pt(0)
    pp.paragraph_format.space_after = Pt(0)
    pr = pp.add_run(text)
    _set_run_font(pr, size_pt=14.0, bold=True, color=C_PILL_TEXT)


def _render_cover_section(
    doc: Document,
    *,
    theme_dir: Path,
    shared_dir: Path,
    title: str,
    month_label: str,
    subtitle: str,
) -> None:
    sec = doc.sections[0]
    right_cm = 4.8 if len((title or "").strip()) <= 20 else 2.6
    _configure_section_a4(sec, top_cm=4.4, bottom_cm=2.0, left_cm=1.52, right_cm=right_cm, header_cm=1.1)
    _clear_header_footer(sec)

    # Full-bleed cover background anchored in section.header (Choice for Word/LO, absolute VML Fallback for docx-preview)
    _attach_section_background(sec, theme_dir / "cover_bg.png")

    # Date badge matching Figma 6721:84907 (bbox-measured transparent PNG for 4-viewer parity & zero clipping)
    _add_cover_date_pill(doc, month_label)

    # Main report title (adaptive size for short & long titles)
    tp = doc.add_paragraph()
    tp.paragraph_format.space_before = Pt(2)
    tp.paragraph_format.space_after = Pt(18)
    tp.paragraph_format.line_spacing = 1.12
    tr = tp.add_run(title)
    _set_run_font(tr, size_pt=_cover_title_size_pt(title), bold=True, color=C_COVER_TITLE)

    # Fixed subtitle matching Figma design
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(0)
    sr = sp.add_run(subtitle)
    _set_run_font(sr, size_pt=18.5, bold=False, color=C_COVER_SUB)


def _render_summary_section(doc: Document, *, shared_dir: Path, summary_paragraphs: list[str]) -> None:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    # Keep right margin open for the Figma light-beam while giving enough width to stay on 1 page
    _configure_section_a4(sec, top_cm=4.5, bottom_cm=2.2, left_cm=2.3, right_cm=4.8, header_cm=1.1)
    _clear_header_footer(sec)
    for el in sec._sectPr.findall(qn("w:pgNumType")):
        sec._sectPr.remove(el)

    # Anchor summary_bg.png in section.header so it repeats on overflow and aligns at (0, 0) in docx-preview
    _attach_section_background(sec, shared_dir / "summary_bg.png")

    hp = doc.add_paragraph()
    hp.paragraph_format.space_before = Pt(0)
    hp.paragraph_format.space_after = Pt(16)
    hr = hp.add_run("摘要")
    _set_run_font(hr, size_pt=24.0, bold=True, color=C_HEADING)

    for text in summary_paragraphs:
        cleaned = str(text or "").strip()
        if not cleaned:
            continue
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        p.paragraph_format.line_spacing = 1.65
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(8)
        _add_inline_markdown_runs(p, cleaned, size_pt=10.5, color=C_BODY)


def _render_toc_section(doc: Document, *, shared_dir: Path, toc_items: list[tuple[int, str, str]]) -> dict[str, Any]:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    _configure_section_a4(sec, top_cm=2.2, bottom_cm=2.0, left_cm=1.6, right_cm=1.6, header_cm=1.1)
    _clear_header_footer(sec)
    for el in sec._sectPr.findall(qn("w:pgNumType")):
        sec._sectPr.remove(el)

    # Figma 6721:84760 is 826x200 -> 21.0cm x 5.08cm top banner anchored in header for docx-preview parity
    _attach_section_background(sec, shared_dir / "toc_bg.png", width_cm=A4_WIDTH_CM, height_cm=5.08)

    compact = len(toc_items) > 24
    hp = doc.add_paragraph()
    hp.paragraph_format.space_before = Pt(4)
    hp.paragraph_format.space_after = Pt(28 if compact else 36)
    hr = hp.add_run("目录")
    _set_run_font(hr, size_pt=24.0, bold=True, color=C_HEADING)

    # 2-column table with 0.25pt solid white (#FFFFFF) borders:
    # - keeps titles & right-aligned page numbers aligned identically in Word, WPS, LibreOffice, PDF, and docx-preview
    # - suppresses Word/WPS dashed "View Gridlines" (表格虚框) that appear on w:val="none" borderless tables.
    pageref_runs: dict[str, Any] = {}
    if toc_items:
        tbl = doc.add_table(rows=len(toc_items), cols=2)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_fixed_width(tbl, BODY_WIDTH_CM)
        white_edge = ("single", "2", "FFFFFF")
        _set_table_borders(
            tbl,
            top=white_edge,
            bottom=white_edge,
            left=white_edge,
            right=white_edge,
            inside_h=white_edge,
            inside_v=white_edge,
        )
        col_widths = (BODY_WIDTH_CM - 1.6, 1.6)
        _set_table_fixed_width(tbl, BODY_WIDTH_CM, col_widths_cm=col_widths)
        for row_idx, (level, label, bm_name) in enumerate(toc_items):
            row = tbl.rows[row_idx]
            _set_row_cant_split(row)
            c_title, c_page = row.cells[0], row.cells[1]
            c_title.width = Cm(col_widths[0])
            c_page.width = Cm(col_widths[1])
            c_title.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            c_page.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

            is_l1 = level == 1
            if is_l1:
                pad_top = 0 if row_idx == 0 else (85 if compact else 125)
                pad_bottom = 45 if compact else 65
            else:
                pad_top = 30 if compact else 48
                pad_bottom = 30 if compact else 48
            pad_l = 0 if is_l1 else 480  # ~0.85cm indent for level-2 entries
            _set_cell_margins(c_title, top=pad_top, bottom=pad_bottom, left=pad_l, right=80)
            _set_cell_margins(c_page, top=pad_top, bottom=pad_bottom, left=40, right=0)

            pt = c_title.paragraphs[0]
            pt.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pt.paragraph_format.space_before = Pt(0)
            pt.paragraph_format.space_after = Pt(0)
            pt.paragraph_format.line_spacing = 1.08 if compact else 1.15
            rt = pt.add_run(label)
            _set_run_font(
                rt,
                size_pt=(10.5 if compact else 11.5) if is_l1 else (9.0 if compact else 9.8),
                bold=is_l1,
                color=C_HEADING if is_l1 else C_TOC_L2,
            )

            pp = c_page.paragraphs[0]
            pp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            pp.paragraph_format.space_before = Pt(0)
            pp.paragraph_format.space_after = Pt(0)
            pp.paragraph_format.line_spacing = 1.08 if compact else 1.15
            pageref_runs[bm_name] = _add_pageref_field(
                pp,
                bm_name,
                size_pt=(10.0 if compact else 10.5) if is_l1 else (8.8 if compact else 9.5),
                bold=is_l1,
                color=C_HEADING if is_l1 else C_TOC_L2,
            )
    return pageref_runs


def _render_body_section(
    doc: Document,
    *,
    shared_dir: Path,
    header_title: str,
    blocks: list[dict[str, Any]],
) -> None:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    _configure_section_a4(sec, top_cm=2.5, bottom_cm=2.2, left_cm=1.6, right_cm=1.6, header_cm=1.1, footer_cm=1.1)
    _clear_header_footer(sec)

    # Restart page numbering at 1 on body section (matches previous cecemate-format)
    for el in sec._sectPr.findall(qn("w:pgNumType")):
        sec._sectPr.remove(el)
    sec._sectPr.append(parse_xml(f'<w:pgNumType {nsdecls("w")} w:start="1"/>'))

    logo_path = shared_dir / "header_logo.png"
    _build_body_header(sec.header, header_title=header_title, logo_path=logo_path)
    _build_body_footer(sec.footer)

    for blk in blocks:
        btype = blk.get("type")
        if btype == "toc":
            continue
        if btype == "heading":
            lvl = int(blk.get("level") or 1)
            text = str(blk.get("_display_text") or blk.get("text") or "").strip()
            style_name = f"Heading {min(max(lvl, 1), 3)}"
            p = doc.add_paragraph(style=style_name)
            p.paragraph_format.keep_with_next = True
            if blk.get("page_break_before"):
                p.paragraph_format.page_break_before = True
            if lvl == 1:
                p.paragraph_format.space_before = Pt(0 if blk.get("page_break_before") else 16)
                p.paragraph_format.space_after = Pt(8)
                r = p.add_run(text)
                _set_run_font(r, size_pt=17.5, bold=True, color=C_HEADING)
            elif lvl == 2:
                p.paragraph_format.space_before = Pt(12)
                p.paragraph_format.space_after = Pt(6)
                r = p.add_run(text)
                _set_run_font(r, size_pt=13.0, bold=True, color=C_HEADING)
            else:
                p.paragraph_format.space_before = Pt(8)
                p.paragraph_format.space_after = Pt(4)
                r = p.add_run(text)
                _set_run_font(r, size_pt=11.0, bold=True, color=C_HEADING3)
            bm_id = blk.get("_bm_id")
            bm_name = blk.get("_bm_name")
            if bm_id and bm_name:
                _add_bookmark(p, int(bm_id), str(bm_name))
        elif btype == "paragraph":
            raw = str(blk.get("text") or "").strip()
            if not raw:
                continue
            use_indent = bool(blk.get("indent", True))
            for sub in [s.strip() for s in raw.split("\n\n") if s.strip()]:
                p = doc.add_paragraph()
                p.paragraph_format.line_spacing = 1.6
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(6)
                if use_indent and not sub.startswith("**【"):
                    p.paragraph_format.first_line_indent = Cm(0.70)
                else:
                    p.paragraph_format.left_indent = Cm(0)
                    p.paragraph_format.first_line_indent = Cm(0)
                _add_inline_markdown_runs(p, sub, size_pt=10.0, color=C_BODY)
        elif btype == "list":
            items = blk.get("items") or []
            ordered = bool(blk.get("ordered", False))
            use_indent = bool(blk.get("indent", True))
            for idx, item in enumerate(items, 1):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.6) if use_indent else Cm(0)
                p.paragraph_format.first_line_indent = Cm(0)
                p.paragraph_format.line_spacing = 1.55
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(4)
                prefix = f"{idx}. " if ordered else "• "
                rp = p.add_run(prefix)
                _set_run_font(rp, size_pt=10.0, bold=True, color=C_HEADING3)
                _add_inline_markdown_runs(p, str(item or "").strip(), size_pt=10.0, color=C_BODY)
        elif btype == "callout":
            _add_callout_box(doc, str(blk.get("text") or "").strip(), tone=str(blk.get("tone") or "info"))
        elif btype == "industry_dynamics":
            _add_industry_dynamics_block(
                doc,
                title=str(blk.get("title") or "").strip(),
                entries=blk.get("entries") or [],
                shared_dir=shared_dir,
            )
        elif btype == "table":
            _add_styled_table(
                doc,
                caption=str(blk.get("caption") or "").strip(),
                columns=blk.get("columns") or [],
                rows=blk.get("rows") or [],
                source=blk.get("source"),
                variant=str(blk.get("variant") or "default"),
            )


def _render_back_cover_section(doc: Document, *, theme_dir: Path) -> None:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    _configure_section_a4(sec, top_cm=0.0, bottom_cm=0.0, left_cm=0.0, right_cm=0.0, header_cm=0.0, footer_cm=0.0)
    _clear_header_footer(sec)
    for el in sec._sectPr.findall(qn("w:pgNumType")):
        sec._sectPr.remove(el)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    back_bg = theme_dir / "back_cover.png"
    if back_bg.is_file():
        # Page-anchored full-bleed back cover (Choice for Word/LO, absolute VML Fallback for docx-preview)
        _add_behind_page_image(p, back_bg, width_cm=A4_WIDTH_CM, height_cm=A4_HEIGHT_CM)


def render_risk_docx(
    content_doc: dict[str, Any],
    output_path: Path,
    *,
    theme: str = "random",
    summary_paragraphs: list[str] | None = None,
    include_toc: bool = True,
    themes_dir: Path | None = None,
    resolve_toc_pages: bool = True,
    pdf_output_path: Path | None = None,
) -> dict[str, Any]:
    """Render a complete A4 Word report (Cover -> Summary -> TOC -> Body -> Back Cover).

    Returns metadata dict including the resolved theme name.
    """
    chosen_theme = resolve_theme(theme)
    base_dir = themes_dir or THEMES_DIR
    theme_dir = base_dir / chosen_theme
    shared_dir = base_dir / "shared"

    meta = content_doc.get("meta") or {}
    title = str(meta.get("title") or "企业风险监测报告").strip()
    period = str(meta.get("period") or "").strip()
    header_title = str(meta.get("header_title") or title)[:40]
    subtitle = str(meta.get("cover_subtitle") or "中国经济信息社上海总部").strip()
    _, month_label = _extract_year_and_month_label(period, str(meta.get("date") or ""))

    numbered_blocks = _format_numbered_headings(content_doc.get("blocks") or [])

    doc = Document()
    doc.settings.odd_and_even_pages_header_footer = False
    _enable_update_fields_on_open(doc)

    # Set default Normal style font
    normal = doc.styles["Normal"]
    normal.font.name = FONT_NAME
    normal.font.size = Pt(10.0)
    normal.font.color.rgb = C_BODY
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rfonts.set(qn(attr), FONT_NAME)

    # 1. Fixed Cover
    _render_cover_section(
        doc,
        theme_dir=theme_dir,
        shared_dir=shared_dir,
        title=title,
        month_label=month_label,
        subtitle=subtitle,
    )

    # 2. Summary Page (matching Figma 6690:79539)
    sum_paras = [p for p in (summary_paragraphs or []) if str(p or "").strip()]
    if sum_paras:
        _render_summary_section(doc, shared_dir=shared_dir, summary_paragraphs=sum_paras)

    # Assign stable bookmarks to Level 1 & 2 headings for dynamic TOC PAGEREF fields
    bm_seq = 10
    for blk in numbered_blocks:
        if blk.get("type") == "heading" and int(blk.get("level") or 1) in (1, 2):
            bm_seq += 1
            blk["_bm_id"] = bm_seq
            blk["_bm_name"] = f"_sec_h_{bm_seq}"

    # 3. TOC Page (matching Figma 6721:82664; lists numbered body chapters & appendices)
    toc_items: list[tuple[int, str, str]] = []
    pageref_runs: dict[str, Any] = {}
    if include_toc:
        for blk in numbered_blocks:
            if blk.get("type") == "heading":
                lvl = int(blk.get("level") or 1)
                if lvl in (1, 2) and blk.get("_bm_name"):
                    toc_items.append((lvl, str(blk.get("_display_text") or blk.get("text") or ""), str(blk["_bm_name"])))
        pageref_runs = _render_toc_section(doc, shared_dir=shared_dir, toc_items=toc_items)

    # 4. Body Pages (uniform header/footer matching previous cecemate-format)
    _render_body_section(
        doc,
        shared_dir=shared_dir,
        header_title=header_title,
        blocks=numbered_blocks,
    )

    # 5. Fixed Back Cover (matching chosen theme)
    _render_back_cover_section(doc, theme_dir=theme_dir)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    toc_pages_resolved = False
    if include_toc and resolve_toc_pages and toc_items:
        toc_pages_resolved = _backfill_toc_page_numbers(
            doc,
            output_path,
            toc_items,
            pageref_runs,
            export_pdf_path=pdf_output_path,
        )
    return {
        "theme": chosen_theme,
        "output": str(output_path),
        "pdf_output": str(pdf_output_path) if (pdf_output_path and pdf_output_path.is_file()) else None,
        "has_summary": bool(sum_paras),
        "has_toc": bool(include_toc),
        "toc_pages_resolved": toc_pages_resolved,
    }
