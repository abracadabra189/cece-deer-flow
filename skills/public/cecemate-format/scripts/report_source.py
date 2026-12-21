"""Compile a local report draft into a restricted, self-contained HTML fragment."""

import base64
import json
import re
from pathlib import Path

import tinycss2
from lxml import etree, html
from PIL import Image

from check_web_required import DISCLAIMER

HTML = set(
    """article aside section nav header footer div span p h1 h2 h3 h4 h5 h6
strong b em i small mark u s sub sup br hr wbr pre code blockquote cite time abbr
ul ol li dl dt dd figure figcaption img a details summary table caption colgroup
col thead tbody tfoot tr th td address q kbd samp var bdi bdo""".split()
)
SVG = set(
    """svg g defs title desc text tspan path rect circle ellipse line polyline
polygon lineargradient radialgradient stop clippath mask marker pattern""".split()
)
SVG_CASE = {
    name.lower(): name
    for name in (
        "viewBox preserveAspectRatio linearGradient radialGradient gradientUnits gradientTransform "
        "clipPath clipPathUnits markerWidth markerHeight refX refY patternUnits patternTransform"
    ).split()
}
COMMON = set("id class style title lang dir role tabindex".split())
VECTOR = set(
    """xmlns viewbox preserveaspectratio x y x1 x2 y1 y2 dx dy cx cy r rx ry fx fy
width height fill fill-opacity fill-rule stroke stroke-width stroke-linecap stroke-linejoin
stroke-dasharray stroke-dashoffset stroke-opacity opacity color d points transform text-anchor
font-size font-weight font-family dominant-baseline alignment-baseline letter-spacing offset
stop-color stop-opacity gradientunits gradienttransform clip-path clippathunits mask marker-end
marker-start markerwidth markerheight refx refy orient patternunits patterntransform vector-effect""".split()
)
ATTRS = {
    "a": {"href"},
    "img": {"src", "alt", "width", "height"},
    "details": {"open"},
    "th": {"scope", "rowspan", "colspan"},
    "td": {"rowspan", "colspan"},
    "ol": {"start", "reversed"},
    "time": {"datetime"},
    "table": {"data-interactive"},
}


def local(base: Path, value: str, extensions: set[str]) -> Path:
    if not value or any(c in value for c in "\\:?#") or value.startswith("/"):
        raise ValueError("资源必须是工作目录内的相对路径")
    path = (base / value).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError(f"资源不存在、越界或类型不支持：{value[:100]}")
    return path


def check_tokens(tokens):
    for token in tokens:
        if token.type == "error":
            raise ValueError("CSS 语法错误")
        if token.type == "url":
            if not re.fullmatch(r"#[\w.-]+", token.value):
                raise ValueError("只允许引用本页 SVG 定义")
        if token.type == "function":
            if token.lower_name in {"url", "src", "image", "image-set", "-webkit-image-set", "expression", "paint"}:
                raise ValueError("CSS 不允许加载资源，请使用本地 img")
            check_tokens(token.arguments)
        if hasattr(token, "content"):
            check_tokens(token.content)


def declarations(tokens):
    for item in tinycss2.parse_declaration_list(tokens, skip_whitespace=True, skip_comments=True):
        if item.type != "declaration" or item.lower_name in {"behavior", "-moz-binding"}:
            raise ValueError("样式块仅支持 CSS 属性声明")
        check_tokens(item.value)


def scoped_css(source: str) -> str:
    """Scope selectors, including comma lists; allow responsive media rules only."""
    if "</" in source:
        raise ValueError("样式中不能包含结束标签")
    rules = []
    for rule in tinycss2.parse_stylesheet(source, skip_comments=True, skip_whitespace=True):
        if rule.type == "at-rule" and rule.lower_at_keyword == "media" and rule.content is not None:
            check_tokens(rule.prelude)
            rules.append("@media " + tinycss2.serialize(rule.prelude) + "{" + scoped_css(tinycss2.serialize(rule.content)) + "}")
            continue
        if rule.type != "qualified-rule":
            raise ValueError("仅支持普通 CSS 规则和 @media")
        check_tokens(rule.prelude)
        declarations(rule.content)
        groups = [[]]
        for token in rule.prelude:
            if token.type == "literal" and token.value == ",":
                groups.append([])
            else:
                groups[-1].append(token)
        selectors = []
        for group in groups:
            selector = tinycss2.serialize(group).strip()
            if not selector or selector.startswith((">", "+", "~")) or "\\" in selector:
                raise ValueError("请使用完整的 CSS 选择器")
            selectors.append(".cece-report " + selector)
        rules.append(",".join(selectors) + "{" + tinycss2.serialize(rule.content) + "}")
    result = "\n".join(rules)
    if "</" in result:
        raise ValueError("无效样式")
    return result


def data_table(node, base):
    path = local(base, node.get("data-cece-table"), {".json"})
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    columns = [s.strip() for s in node.get("data-columns", "").split(",")]
    if not all(columns) or not isinstance(rows, list) or not rows or len(node) or (node.text or "").strip():
        raise ValueError("数据表需要空容器、列名和非空 JSON 对象数组")
    node.attrib.pop("data-cece-table")
    node.attrib.pop("data-columns")
    table = etree.SubElement(node, "table", {"data-interactive": ""})
    header = etree.SubElement(etree.SubElement(table, "thead"), "tr")
    for key in columns:
        etree.SubElement(header, "th", scope="col").text = key
    body = etree.SubElement(table, "tbody")
    for i, row in enumerate(rows, 1):
        tr = etree.SubElement(body, "tr")
        for key in columns:
            if not isinstance(row, dict) or key not in row or isinstance(row[key], (list, dict)):
                raise ValueError(f"数据表第 {i} 行字段缺失或不是标量：{key}")
            etree.SubElement(tr, "td").text = "—" if row[key] is None else str(row[key])
    return len(rows)


def embed_image(node, base):
    path = local(base, node.get("src"), {".png", ".jpg", ".jpeg", ".webp", ".svg"})
    if path.suffix.lower() == ".svg":
        source = path.read_text(encoding="utf-8-sig")
        if re.search(r"<!DOCTYPE|<!ENTITY", source, re.I):
            raise ValueError("SVG 不允许文档类型或实体声明")
        svg = html.fragment_fromstring(source)
        if svg.tag != "svg":
            raise ValueError("SVG 格式错误")
        for attr in ("id", "class", "style", "width", "height"):
            if attr in node.attrib:
                svg.set(attr, node.get(attr))
        svg.set("aria-label", node.get("alt", ""))
        svg.tail = node.tail
        node.getparent().replace(node, svg)
        return
    with Image.open(path, formats=("PNG", "JPEG", "WEBP")) as image:
        mime = Image.MIME[image.format]
        image.verify()
    node.set("src", f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii"))


def validate_tree(main):
    ids, links = set(), set()
    for node in main.iterdescendants():
        in_svg = node.tag == "svg" or any(p.tag == "svg" for p in node.iterancestors())
        if node.tag not in (SVG if in_svg else HTML):
            raise ValueError(f"不支持的报告标签：{node.tag}")
        allowed = COMMON | (VECTOR if in_svg else ATTRS.get(node.tag, set()))
        for key, value in list(node.attrib.items()):
            if key not in allowed and not re.fullmatch(r"aria-[a-z-]+", key):
                raise ValueError(f"不支持的属性：{node.tag}.{key}")
            if key == "style":
                declarations(value)
            if in_svg and key in VECTOR:
                check_tokens(tinycss2.parse_component_value_list(value))
            if key in SVG_CASE:
                node.set(SVG_CASE[key], node.attrib.pop(key))
        if node.tag == "a":
            href = node.get("href", "")
            if not href.startswith("#") or len(href) == 1:
                raise ValueError("导航只允许本页锚点")
            links.add(href[1:])
        if "id" in node.attrib:
            name = node.get("id")
            if not name or name in ids or re.search(r"\s", name):
                raise ValueError(f"无效或重复的 id：{name}")
            ids.add(name)
        if node.tag in SVG_CASE:
            node.tag = SVG_CASE[node.tag]
    if links - ids:
        raise ValueError(f"章节锚点不存在：{sorted(links - ids)}")


def read_draft(path: Path):
    base = path.resolve().parent
    source = path.read_text(encoding="utf-8-sig")
    if not re.search(r"</html\s*>\s*$", source, re.I):
        raise ValueError("请提供以 </html> 结尾的完整 HTML")
    # libxml2's HTML4 parser reports valid HTML5 elements (main, nav, svg) as unknown.
    parser = html.HTMLParser(remove_comments=True, no_network=True)
    doc = html.document_fromstring(source, parser=parser)
    for error in parser.error_log:
        if error.type_name != "HTML_UNKNOWN_TAG":
            raise ValueError(f"HTML 第 {error.line} 行：{error.message}")
    titles = doc.xpath("/html/head/title")
    if len(titles) != 1 or not (title := titles[0].text_content().strip()):
        raise ValueError("需要唯一且非空的 title")
    if len(doc.xpath("/html/body/main")) != 1 or len(doc.body) != 1:
        raise ValueError("body 中请只放一个 main")
    main = doc.body[0]
    if (doc.body.text or "").strip() or (main.tail or "").strip():
        raise ValueError("正文必须全部放在 main 中")
    if main.attrib or doc.body.attrib or set(doc.attrib) - {"lang", "dir"}:
        raise ValueError("请将样式和属性放在 main 内的容器上")
    styles = []
    for node in doc.find("head"):
        if node.tag == "style":
            styles.append(scoped_css(node.text or ""))
        elif node.tag == "link" and node.get("rel") == "stylesheet":
            css = local(base, node.get("href"), {".css"})
            styles.append(scoped_css(css.read_text(encoding="utf-8-sig")))
        elif node.tag != "title" and not (node.tag == "meta" and ("charset" in node.attrib or node.get("name") == "viewport")):
            raise ValueError(f"不支持的 head 元素：{node.tag}")
    counts = [data_table(n, base) for n in main.xpath(".//div[@data-cece-table]")]
    for img in main.xpath(".//img"):
        embed_image(img, base)
    validate_tree(main)
    if DISCLAIMER in main.text_content() or "deerflow.tech" in main.text_content().lower():
        raise ValueError("请勿在草稿中添加免责声明或外部品牌署名")
    for table in main.xpath(".//table"):
        wrapper = etree.Element("div", {"class": "cece-scroll"})
        wrapper.tail, table.tail = table.tail, None
        table.getparent().replace(table, wrapper)
        wrapper.append(table)
    if re.search(r"\{\{[^{}]+\}\}", main.text_content()):
        raise ValueError("正文中存在未替换的模板变量")
    if not main.text_content().strip():
        raise ValueError("报告正文为空")
    main.tag = "div"
    main.set("class", "cece-report")
    return title, "\n".join(styles), html.tostring(main, encoding="unicode", with_tail=False), counts
