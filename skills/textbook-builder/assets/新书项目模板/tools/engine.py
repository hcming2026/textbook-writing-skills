"""教材排版引擎：由样式表生成 PDF 用的 HTML，并把 pandoc 导出的 Word 改成书籍版式。

不含任何一本书的内容。书名、开本、栏目名等由 build.py 读取 book.toml 后，经 configure() 传入。
"""
import re
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
    "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
    "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
    "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing",
    "mirrorIndents", "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange",
]
PPR_RANK = {f"{{{W_NS}}}{name}": i for i, name in enumerate(PPR_ORDER)}

TBLPR_ORDER = [
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
    "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar",
    "tblLook", "tblCaption", "tblDescription",
]
TBLPR_RANK = {f"{{{W_NS}}}{name}": i for i, name in enumerate(TBLPR_ORDER)}

TCPR_ORDER = [
    "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap",
    "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark",
]
TCPR_RANK = {f"{{{W_NS}}}{name}": i for i, name in enumerate(TCPR_ORDER)}

SECTPR_ORDER = [
    "headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
    "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign",
    "noEndnote", "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid",
    "printerSettings", "sectPrChange",
]
SECTPR_RANK = {f"{{{W_NS}}}{name}": i for i, name in enumerate(SECTPR_ORDER)}


# ---- 由 configure() 设置，默认 B5（182 × 257 mm）----
PAGE = {"w": 182.0, "h": 257.0, "top": 24.0, "right": 20.3, "bottom": 24.0, "left": 21.0}
BOX_LABELS = ("典型案例", "延伸讨论")
BIB_TITLE = None


def dxa(mm):
    return int(mm / 25.4 * 1440 + 0.5)


def text_width():
    return dxa(PAGE["w"]) - dxa(PAGE["left"]) - dxa(PAGE["right"])


def configure(size=None, margins=None, box_labels=None, bib_title=None):
    global BOX_LABELS, BIB_TITLE
    if size: PAGE["w"], PAGE["h"] = map(float, size)
    if margins: PAGE["top"], PAGE["right"], PAGE["bottom"], PAGE["left"] = map(float, margins)
    if box_labels: BOX_LABELS = tuple(box_labels)
    BIB_TITLE = bib_title



def register_ooxml_namespaces():
    for prefix, uri in [
        ("w", W_NS), ("r", R_NS), ("a", A_NS), ("wp", WP_NS), ("pic", PIC_NS),
        ("asvg", ASVG_NS), ("m", M_NS),
        ("wpc", "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas"),
        ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006"),
        ("o", "urn:schemas-microsoft-com:office:office"),
        ("v", "urn:schemas-microsoft-com:vml"),
        ("wp14", "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"),
        ("w10", "urn:schemas-microsoft-com:office:word"),
        ("w14", "http://schemas.microsoft.com/office/word/2010/wordml"),
        ("wpg", "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"),
        ("wpi", "http://schemas.microsoft.com/office/word/2010/wordprocessingInk"),
        ("wne", "http://schemas.microsoft.com/office/word/2006/wordml"),
        ("wps", "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"),
    ]:
        ET.register_namespace(prefix, uri)


def sort_children(el, rank_map):
    ch = list(el)
    ch.sort(key=lambda c: rank_map.get(c.tag, 999))
    for c in ch:
        el.remove(c)
    for c in ch:
        el.append(c)


def ensure_ppr(p):
    ppr = p.find(f"{{{W_NS}}}pPr")
    if ppr is None:
        ppr = ET.Element(f"{{{W_NS}}}pPr")
        p.insert(0, ppr)
    return ppr


def set_child(parent, tag, attribs):
    el = parent.find(tag)
    if el is None:
        el = ET.SubElement(parent, tag)
    el.attrib.clear()
    el.attrib.update(attribs)
    return el


def get_p_text(p):
    return "".join(t.text or "" for t in p.iter(f"{{{W_NS}}}t"))


def is_all_bold_runs(p):
    runs = [r for r in p.findall(f"{{{W_NS}}}r") if "".join(t.text or "" for t in r.iter(f"{{{W_NS}}}t")).strip()]
    if not runs:
        return False
    for r in runs:
        rpr = r.find(f"{{{W_NS}}}rPr")
        if rpr is None or rpr.find(f"{{{W_NS}}}b") is None:
            return False
    return True


def make_full_book_css(header_text: str) -> str:
    return f"""@page {{
  size: {PAGE["w"]}mm {PAGE["h"]}mm;
  margin: {PAGE["top"]}mm {PAGE["right"]}mm {PAGE["bottom"]}mm {PAGE["left"]}mm;
  @top-center {{
    content: "{header_text}";
    font-family: "PingFang SC", "Songti SC", serif;
    font-size: 8.5pt;
    color: #666666;
  }}
  @bottom-center {{
    content: counter(page);
    font-family: "Songti SC", Georgia, serif;
    font-size: 9pt;
    color: #333333;
  }}
}}
@page :first {{
  @top-center {{ content: none; }}
  @bottom-center {{ content: none; }}
}}
#title-block-header {{ display: none; }}
body {{
  font-family: "Songti SC", "STSong", "Noto Serif CJK SC", serif;
  font-size: 10.5pt;
  line-height: 1.68;
  color: #1A1A1A;
  max-width: 100%;
  margin: 0;
  padding: 0 2pt 0 0;
  text-align: justify;
}}
.book-cover {{
  text-align: center;
  padding-top: 46mm;
  padding-bottom: 18mm;
  break-after: page;
  page-break-after: always;
}}
.book-cover p {{
  text-indent: 0;
  text-align: center;
}}
.cover-series {{
  font-family: "PingFang SC", "Heiti SC", sans-serif;
  font-size: 10.5pt;
  letter-spacing: 2pt;
  color: #555555;
  margin-bottom: 18pt;
}}
.cover-title {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 28pt;
  font-weight: 700;
  letter-spacing: 2pt;
  color: #111111;
  margin-bottom: 10pt;
}}
.cover-subtitle {{
  font-family: "Songti SC", serif;
  font-size: 13pt;
  color: #333333;
  margin-bottom: 24pt;
}}
.cover-rule {{
  width: 48mm;
  border: none;
  border-top: 1.5pt solid #222222;
  margin: 0 auto 24pt auto;
}}
.cover-badge {{
  display: inline-block;
  border: 1pt solid #222222;
  padding: 4pt 14pt;
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 10.5pt;
  font-weight: 600;
  letter-spacing: 1pt;
  margin-bottom: 44mm;
}}
.cover-meta {{
  font-family: "Songti SC", serif;
  font-size: 9.5pt;
  line-height: 1.8;
  color: #444444;
}}
.part-opener {{
  text-align: center;
  padding-top: 64mm;
  break-before: page;
  page-break-before: always;
  break-after: page;
  page-break-after: always;
}}
.part-opener p {{
  text-indent: 0;
  text-align: center;
}}
.part-label {{
  font-family: "PingFang SC", "Heiti SC", sans-serif;
  font-size: 12pt;
  letter-spacing: 3pt;
  color: #555555;
  margin-bottom: 12pt;
}}
.part-title {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 23pt;
  font-weight: 700;
  color: #111111;
  margin-bottom: 16pt;
}}
.part-rule {{
  width: 40mm;
  border: none;
  border-top: 1.2pt solid #222222;
  margin: 0 auto 18pt auto;
}}
.part-desc {{
  width: 112mm;
  margin: 0 auto;
  font-size: 10pt;
  line-height: 1.75;
  color: #333333;
}}
.chapter-break {{
  break-before: page;
  page-break-before: always;
}}
em, i {{ padding-right: 0.1em; }}
h1 {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 19pt;
  font-weight: 700;
  text-align: left;
  border-bottom: 1.5pt solid #222222;
  padding-bottom: 7pt;
  margin-top: 0;
  margin-bottom: 13pt;
  letter-spacing: 0.4pt;
  break-after: avoid;
  page-break-after: avoid;
}}
h2 {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 13.5pt;
  font-weight: 700;
  margin-top: 16pt;
  margin-bottom: 7pt;
  break-after: avoid;
  page-break-after: avoid;
}}
h3 {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 11.2pt;
  font-weight: 700;
  margin-top: 12pt;
  margin-bottom: 5pt;
  break-after: avoid;
  page-break-after: avoid;
}}
p {{
  text-indent: 2em;
  margin-top: 0;
  margin-bottom: 5.2pt;
  orphans: 2;
  widows: 2;
}}
.fig-keep, .table-keep, .box-head {{
  break-inside: avoid;
  page-break-inside: avoid;
}}
.fig-keep {{ margin: 8pt 0; }}
.table-title {{
  text-indent: 0;
  text-align: center;
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 9.8pt;
  font-weight: 700;
  margin-top: 10pt;
  margin-bottom: 3pt;
  break-after: avoid;
  page-break-after: avoid;
}}
.unit-right {{
  text-align: right;
  text-indent: 0;
  font-size: 8.8pt;
  margin-top: 0;
  margin-bottom: 2pt;
  break-after: avoid;
  page-break-after: avoid;
}}
figure {{
  margin: 6pt 0 2pt 0;
  text-align: center;
  break-inside: avoid;
  page-break-inside: avoid;
}}
figure img {{
  display: block;
  margin: 0 auto 4pt auto;
  max-width: 139mm;
  max-height: 158mm;
  width: auto;
  height: auto;
}}
figcaption {{
  text-indent: 0;
  text-align: center;
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 9.8pt;
  font-weight: 700;
  margin-top: 4pt;
  margin-bottom: 3pt;
  break-before: avoid;
  page-break-before: avoid;
}}
.note-text {{
  text-indent: 0;
  text-align: left;
  font-family: "Kaiti SC", "STKaiti", "Songti SC", serif;
  font-style: normal;
  font-size: 9pt;
  line-height: 1.52;
  color: #333333;
  margin-top: 3pt;
  margin-bottom: 8pt;
  padding-right: 3pt;
  break-before: avoid;
  page-break-before: avoid;
}}
.note-text em {{ font-style: normal; }}
.eq-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 7pt 0;
  text-indent: 0;
  break-inside: avoid;
  page-break-inside: avoid;
}}
.eq-spacer {{ width: 4.5em; flex-shrink: 0; }}
.eq-body {{ flex: 1; text-align: center; }}
.eq-num {{
  width: 4.5em;
  text-align: right;
  white-space: nowrap;
  flex-shrink: 0;
  font-size: 9.8pt;
}}
blockquote {{
  margin: 9pt 0;
  padding: 8.5pt 11.5pt;
  background-color: #F7F7F7;
  border-left: 3pt solid #333333;
  border-top: 0.5pt solid #D0D0D0;
  border-right: 0.5pt solid #D0D0D0;
  border-bottom: 0.5pt solid #D0D0D0;
  font-size: 9.6pt;
  line-height: 1.6;
  break-inside: auto;
  page-break-inside: auto;
  -webkit-box-decoration-break: clone;
  box-decoration-break: clone;
}}
blockquote p {{ text-indent: 2em; margin-bottom: 4pt; }}
blockquote p:first-child,
blockquote .box-head p:first-child {{
  text-indent: 0;
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-size: 10.1pt;
  margin-bottom: 5pt;
  break-inside: avoid;
  break-after: avoid;
}}
table {{
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  margin: 4pt 0 6pt 0;
  font-size: 8.3pt;
  line-height: 1.42;
  border-top: 1.4pt solid #111111;
  border-bottom: 1.4pt solid #111111;
  break-inside: auto;
  page-break-inside: auto;
}}
thead {{ display: table-header-group; }}
.tbl-keep {{
  break-inside: avoid;
  page-break-inside: avoid;
}}
tr {{ break-inside: avoid; page-break-inside: avoid; }}
thead th {{
  font-family: "Heiti SC", "PingFang SC", sans-serif;
  font-weight: 600;
  border-bottom: 0.8pt solid #222222;
  padding: 4pt 3.5pt;
  background-color: #FAFAFA;
  text-align: left;
  overflow-wrap: break-word;
}}
tbody td {{
  padding: 3.8pt 3.5pt;
  border-bottom: 0.3pt solid #E0E0E0;
  vertical-align: top;
  text-align: left;
  overflow-wrap: break-word;
}}
tbody tr:last-child td {{ border-bottom: none; }}
.keep-term {{ white-space: nowrap; }}
ul, ol {{
  padding-left: 1.8em;
  margin: 4pt 0 7pt 0;
}}
li {{ margin-bottom: 3.5pt; text-indent: 0; }}
li p {{ text-indent: 0; margin-bottom: 2.5pt; }}
li p:last-child {{ margin-bottom: 0; }}
hr {{ border: none; border-top: 0.6pt solid #CCCCCC; margin: 10pt 0; }}
math[display="block"] {{ margin: 0 auto; font-size: 10.2pt; }}
.notes-section p, .refs-section p, .master-bib p {{
  padding-left: 2.2em;
  text-indent: -2.2em;
  text-align: left;
  font-size: 8.2pt;
  line-height: 1.38;
  margin-bottom: 2.2pt;
  overflow-wrap: anywhere;
  word-break: break-word;
  break-inside: avoid;
  page-break-inside: avoid;
}}
"""


def guard_inline_math_punct(html_str: str) -> str:
    pat = re.compile(
        r'(（?)(<math\b[^>]*display="inline"[^>]*>(?:(?!</math>).)*?</math>)([，。；：、）]*)',
        flags=re.S,
    )
    def _wrap(m):
        pre, math_el, post = m.group(1), m.group(2), m.group(3)
        if not pre and not post:
            return m.group(0)
        vis = re.sub(r'<annotation[^>]*>.*?</annotation>', '', math_el, flags=re.S)
        vis = re.sub(r'<[^>]+>', '', vis).strip()
        if len(vis) > 22:
            return m.group(0)
        return f'<span class="keep-term">{pre}{math_el}{post}</span>'
    out = pat.sub(_wrap, html_str)
    out = re.sub(r'<span class="keep-term"><span class="keep-term">(.*?)</span></span>', r'<span class="keep-term">\1</span>', out, flags=re.S)
    return out


def svg_dims(svg_path: Path):
    s = svg_path.read_text(encoding="utf-8")
    m = re.search(r'viewBox="0 0 (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)"', s)
    if m:
        return float(m.group(1)), float(m.group(2))
    mw = re.search(r'width="(\d+(?:\.\d+)?)', s)
    mh = re.search(r'height="(\d+(?:\.\d+)?)', s)
    return (float(mw.group(1)) if mw else 600.0, float(mh.group(1)) if mh else 500.0)


def sanitize_docx_math(md_text: str) -> str:
    """Fix LaTeX patterns that trigger LibreOffice StarMath ¿ errors in OOXML without altering Word rendering."""
    def _fix_display(inner: str) -> str:
        s = re.sub(r'\^\{\*\*}', r'^{\\text{**}}', inner)
        s = re.sub(r'\^\{\*}', r'^{\\text{*}}', s)
        return s

    def _fix_inline(m: re.Match) -> str:
        s = m.group(1)
        s = re.sub(r'\^\{\*\*}', r'^{\\text{**}}', s)
        s = re.sub(r'\^\{\*}', r'^{\\text{*}}', s)
        s = re.sub(r'\\not\s*\\Rightarrow\b', r'\\text{⇏}', s)

        # Pull leading binary comparison/relation operators OUTSIDE $...$ so StarMath never sees an empty left operand
        prefix = ""
        lead_ops = [
            (r'^\s*\\(?:ge|geq)\b\s*', '≥ '),
            (r'^\s*\\(?:le|leq)\b\s*', '≤ '),
            (r'^\s*\\(?:ne|neq)\b\s*', '≠ '),
            (r'^\s*\\approx\b\s*', '≈ '),
            (r'^\s*\\Rightarrow\b\s*', '⇒ '),
            (r'^\s*\\iff\b\s*', '⇔ '),
            (r'^\s*\\to\b\s*', '→ '),
            (r'^\s*>\s*', '> '),
            (r'^\s*<\s*', '< '),
            (r'^\s*=\s*', '= '),
        ]
        for pat, uni in lead_ops:
            if re.match(pat, s):
                s = re.sub(pat, '', s, count=1)
                prefix = uni
                break

        # Pull trailing binary comparison/relation operators OUTSIDE $...$ so StarMath never sees an empty right operand
        suffix = ""
        trail_ops = [
            (r'\s*\\Rightarrow\s*$', ' ⇒'),
            (r'\s*\\iff\s*$', ' ⇔'),
            (r'\s*\\to\s*$', ' →'),
            (r'\s*\\(?:ge|geq)\s*$', ' ≥'),
            (r'\s*\\(?:le|leq)\s*$', ' ≤'),
            (r'\s*>\s*$', ' >'),
            (r'\s*<\s*$', ' <'),
            (r'\s*=\s*$', ' ='),
        ]
        for pat, uni in trail_ops:
            if re.search(pat, s):
                s = re.sub(pat, '', s, count=1)
                suffix = uni
                break

        s = s.strip()
        if not s:
            return (prefix + suffix).strip()
        # If the remainder is just a simple number (like 0, 39.60, 5{,}000), render cleanly as plain text
        if prefix and re.fullmatch(r'[+-]?\d+(?:\{,\}\d+)*(?:\.\d+)?(?:\\%|%)?', s):
            plain = s.replace('{,}', ',').replace('\\%', '%')
            return f"{prefix}{plain}{suffix}"
        return f"{prefix}${s}${suffix}"

    md_text = re.sub(r'\$\$(.*?)\$\$', lambda m: f'$${_fix_display(m.group(1))}$$', md_text, flags=re.S)
    md_text = re.sub(r'(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)', _fix_inline, md_text)
    return md_text


def enhance_docx(
    docx_raw: Path,
    docx_out: Path,
    svg_files: list[tuple[str, Path]],
    eq_tags: list[str],
    br_token: str,
    expected_br: int,
    header_text: str,
    body_sz: int = 20,
    body_line: int = 324,
    body_after: int = 76,
    fig_max_h_cm: float = 13.6,
):
    register_ooxml_namespaces()
    with zipfile.ZipFile(docx_raw, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    # Content types
    ET.register_namespace("", CT_NS)
    ct_root = ET.fromstring(entries["[Content_Types].xml"])
    if svg_files and not any(el.tag == f"{{{CT_NS}}}Default" and el.attrib.get("Extension", "").lower() == "svg" for el in ct_root):
        ET.SubElement(ct_root, f"{{{CT_NS}}}Default", {"Extension": "svg", "ContentType": "image/svg+xml"})
    for part_name, ctype in [
        ("/word/footer1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"),
        ("/word/header1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"),
    ]:
        if not any(el.tag == f"{{{CT_NS}}}Override" and el.attrib.get("PartName") == part_name for el in ct_root):
            ET.SubElement(ct_root, f"{{{CT_NS}}}Override", {"PartName": part_name, "ContentType": ctype})
    entries["[Content_Types].xml"] = ET.tostring(ct_root, encoding="utf-8", xml_declaration=True)

    # Relationships
    ET.register_namespace("", REL_NS)
    rels_root = ET.fromstring(entries["word/_rels/document.xml.rels"])
    max_rid = max(int(m.group(1)) for el in rels_root if "Id" in el.attrib for m in [re.search(r'(\d+)$', el.attrib["Id"])] if m)

    svg_rids = []
    for fname, fpath in svg_files:
        max_rid += 1
        rid = f"rId{max_rid}"
        svg_rids.append((rid, fpath))
        entries[f"word/media/{fname}"] = fpath.read_bytes()
        ET.SubElement(rels_root, f"{{{REL_NS}}}Relationship", {
            "Id": rid,
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
            "Target": f"media/{fname}",
        })

    max_rid += 1
    footer_rid = f"rId{max_rid}"
    ET.SubElement(rels_root, f"{{{REL_NS}}}Relationship", {
        "Id": footer_rid,
        "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
        "Target": "footer1.xml",
    })
    max_rid += 1
    header_rid = f"rId{max_rid}"
    ET.SubElement(rels_root, f"{{{REL_NS}}}Relationship", {
        "Id": header_rid,
        "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
        "Target": "header1.xml",
    })
    entries["word/_rels/document.xml.rels"] = ET.tostring(rels_root, encoding="utf-8", xml_declaration=True)

    # Running Header (word/header1.xml)
    hdr_root = ET.Element(f"{{{W_NS}}}hdr")
    hdr_p = ET.SubElement(hdr_root, f"{{{W_NS}}}p")
    hdr_ppr = ET.SubElement(hdr_p, f"{{{W_NS}}}pPr")
    ET.SubElement(hdr_ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "0"})
    ET.SubElement(hdr_ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
    ET.SubElement(hdr_ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
    hr = ET.SubElement(hdr_p, f"{{{W_NS}}}r")
    hrpr = ET.SubElement(hr, f"{{{W_NS}}}rPr")
    ET.SubElement(hrpr, f"{{{W_NS}}}rFonts", {
        f"{{{W_NS}}}ascii": "Georgia", f"{{{W_NS}}}hAnsi": "Georgia",
        f"{{{W_NS}}}eastAsia": "PingFang SC", f"{{{W_NS}}}cs": "Georgia",
    })
    ET.SubElement(hrpr, f"{{{W_NS}}}color", {f"{{{W_NS}}}val": "666666"})
    ET.SubElement(hrpr, f"{{{W_NS}}}sz", {f"{{{W_NS}}}val": "17"})
    ET.SubElement(hrpr, f"{{{W_NS}}}szCs", {f"{{{W_NS}}}val": "17"})
    ht = ET.SubElement(hr, f"{{{W_NS}}}t")
    ht.text = header_text
    entries["word/header1.xml"] = ET.tostring(hdr_root, encoding="utf-8", xml_declaration=True)

    # Continuous Page-Number Footer (word/footer1.xml)
    ftr_root = ET.Element(f"{{{W_NS}}}ftr")
    ftr_p = ET.SubElement(ftr_root, f"{{{W_NS}}}p")
    ftr_ppr = ET.SubElement(ftr_p, f"{{{W_NS}}}pPr")
    ET.SubElement(ftr_ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "0"})
    ET.SubElement(ftr_ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
    ET.SubElement(ftr_ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})

    def add_ftr_rpr(run_el):
        rpr = ET.SubElement(run_el, f"{{{W_NS}}}rPr")
        ET.SubElement(rpr, f"{{{W_NS}}}rFonts", {
            f"{{{W_NS}}}ascii": "Georgia", f"{{{W_NS}}}hAnsi": "Georgia",
            f"{{{W_NS}}}eastAsia": "Songti SC", f"{{{W_NS}}}cs": "Georgia",
        })
        ET.SubElement(rpr, f"{{{W_NS}}}color", {f"{{{W_NS}}}val": "333333"})
        ET.SubElement(rpr, f"{{{W_NS}}}sz", {f"{{{W_NS}}}val": "18"})
        ET.SubElement(rpr, f"{{{W_NS}}}szCs", {f"{{{W_NS}}}val": "18"})

    for kind, val in [("begin", None), ("instr", " PAGE "), ("separate", None), ("text", "1"), ("end", None)]:
        rr = ET.SubElement(ftr_p, f"{{{W_NS}}}r")
        add_ftr_rpr(rr)
        if kind in ("begin", "separate", "end"):
            ET.SubElement(rr, f"{{{W_NS}}}fldChar", {f"{{{W_NS}}}fldCharType": kind})
        elif kind == "instr":
            it = ET.SubElement(rr, f"{{{W_NS}}}instrText", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
            it.text = val
        else:
            tt = ET.SubElement(rr, f"{{{W_NS}}}t")
            tt.text = val
    entries["word/footer1.xml"] = ET.tostring(ftr_root, encoding="utf-8", xml_declaration=True)

    def ensure_rpr(parent):
        rpr = parent.find(f"{{{W_NS}}}rPr")
        if rpr is None:
            rpr = ET.SubElement(parent, f"{{{W_NS}}}rPr")
        return rpr

    def set_font_and_size(rpr, ea_font: str, latin_font: str, sz_half_pt: int, color_hex: str = "1A1A1A", bold: bool | None = None):
        set_child(rpr, f"{{{W_NS}}}rFonts", {
            f"{{{W_NS}}}eastAsia": ea_font, f"{{{W_NS}}}ascii": latin_font,
            f"{{{W_NS}}}hAnsi": latin_font, f"{{{W_NS}}}cs": latin_font,
        })
        set_child(rpr, f"{{{W_NS}}}color", {f"{{{W_NS}}}val": color_hex})
        set_child(rpr, f"{{{W_NS}}}sz", {f"{{{W_NS}}}val": str(sz_half_pt)})
        set_child(rpr, f"{{{W_NS}}}szCs", {f"{{{W_NS}}}val": str(sz_half_pt)})
        if bold is True:
            set_child(rpr, f"{{{W_NS}}}b", {})
            set_child(rpr, f"{{{W_NS}}}bCs", {})
        elif bold is False:
            for bt in (f"{{{W_NS}}}b", f"{{{W_NS}}}bCs"):
                el = rpr.find(bt)
                if el is not None:
                    rpr.remove(el)

    # Normalize styles.xml to match PDF typography 1:1 (exact twip line height, black Heiti headings, shaded boxes)
    if "word/styles.xml" in entries:
        st_root = ET.fromstring(entries["word/styles.xml"])
        theme_attrs = [f"{{{W_NS}}}{k}" for k in ("asciiTheme", "eastAsiaTheme", "hAnsiTheme", "cstheme")]
        doc_def = st_root.find(f"{{{W_NS}}}docDefaults")
        if doc_def is not None:
            rpr_def = doc_def.find(f".//{{{W_NS}}}rPr")
            if rpr_def is not None:
                for ta in theme_attrs:
                    rf_old = rpr_def.find(f"{{{W_NS}}}rFonts")
                    if rf_old is not None:
                        rf_old.attrib.pop(ta, None)
                set_font_and_size(rpr_def, "Songti SC", "Georgia", body_sz, "1A1A1A")
            ppr_def = doc_def.find(f".//{{{W_NS}}}pPr")
            if ppr_def is not None:
                set_child(ppr_def, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": str(body_after),
                    f"{{{W_NS}}}line": str(body_line), f"{{{W_NS}}}lineRule": "exact",
                })

        indent_2em = str(body_sz * 20)  # 2em in twips (e.g., 10pt -> 400 twips)
        for style_el in st_root.findall(f"{{{W_NS}}}style"):
            sid = style_el.attrib.get(f"{{{W_NS}}}styleId", "")
            for rf in style_el.findall(f".//{{{W_NS}}}rFonts"):
                for ta in theme_attrs:
                    rf.attrib.pop(ta, None)

            if sid == "Normal":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}widowControl", {})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": str(body_after),
                    f"{{{W_NS}}}line": str(body_line), f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "both"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Songti SC", "Georgia", body_sz, "1A1A1A")

            elif sid in ("BodyText", "FirstParagraph"):
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}widowControl", {})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": str(body_after),
                    f"{{{W_NS}}}line": str(body_line), f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}firstLine": indent_2em})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "both"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Songti SC", "Georgia", body_sz, "1A1A1A")

            elif sid in ("Compact", "ListParagraph"):
                ppr_s = ensure_ppr(style_el)
                compact_after = max(24, body_after - 34) if body_sz >= 20 else max(14, body_after - 14)
                compact_line = max(220, body_line - 14) if body_sz >= 20 else max(196, body_line - 14)
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": str(compact_after),
                    f"{{{W_NS}}}line": str(compact_line), f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "both"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Songti SC", "Georgia", body_sz, "1A1A1A")

            elif sid == "Heading1":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}keepNext", {})
                set_child(ppr_s, f"{{{W_NS}}}keepLines", {})
                pbdr = ppr_s.find(f"{{{W_NS}}}pBdr")
                if pbdr is not None:
                    ppr_s.remove(pbdr)
                pbdr = ET.SubElement(ppr_s, f"{{{W_NS}}}pBdr")
                ET.SubElement(pbdr, f"{{{W_NS}}}bottom", {
                    f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "12", f"{{{W_NS}}}space": "6", f"{{{W_NS}}}color": "222222",
                })
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "180" if body_sz >= 20 else "140",
                    f"{{{W_NS}}}line": "440" if body_sz >= 20 else "390", f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Heiti SC", "PingFang SC", 36 if body_sz >= 20 else 32, "111111", bold=True)

            elif sid == "Heading2":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}keepNext", {})
                set_child(ppr_s, f"{{{W_NS}}}keepLines", {})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "190" if body_sz >= 20 else "145",
                    f"{{{W_NS}}}after": "75" if body_sz >= 20 else "50",
                    f"{{{W_NS}}}line": "340" if body_sz >= 20 else "290", f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Heiti SC", "PingFang SC", 26 if body_sz >= 20 else 23, "1A1A1A", bold=True)

            elif sid == "Heading3":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}keepNext", {})
                set_child(ppr_s, f"{{{W_NS}}}keepLines", {})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "135" if body_sz >= 20 else "100",
                    f"{{{W_NS}}}after": "50" if body_sz >= 20 else "36",
                    f"{{{W_NS}}}line": "300" if body_sz >= 20 else "250", f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Heiti SC", "PingFang SC", 22 if body_sz >= 20 else 19, "1A1A1A", bold=True)

            elif sid in ("Heading4", "Heading5"):
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}keepNext", {})
                set_child(ppr_s, f"{{{W_NS}}}keepLines", {})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "110", f"{{{W_NS}}}after": "40",
                    f"{{{W_NS}}}line": str(max(240, body_line - 10)), f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Heiti SC", "PingFang SC", max(19, body_sz), "1A1A1A", bold=True)

            elif sid == "BlockText":
                ppr_s = ensure_ppr(style_el)
                pbdr = ppr_s.find(f"{{{W_NS}}}pBdr")
                if pbdr is not None:
                    ppr_s.remove(pbdr)
                pbdr = ET.SubElement(ppr_s, f"{{{W_NS}}}pBdr")
                ET.SubElement(pbdr, f"{{{W_NS}}}left", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "24", f"{{{W_NS}}}space": "10", f"{{{W_NS}}}color": "333333"})
                for side in ("top", "right", "bottom"):
                    ET.SubElement(pbdr, f"{{{W_NS}}}{side}", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "4", f"{{{W_NS}}}space": "6", f"{{{W_NS}}}color": "D0D0D0"})
                set_child(ppr_s, f"{{{W_NS}}}shd", {f"{{{W_NS}}}val": "clear", f"{{{W_NS}}}color": "auto", f"{{{W_NS}}}fill": "F7F7F7"})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "46" if body_sz >= 20 else "36",
                    f"{{{W_NS}}}line": str(max(220, body_line - 28)), f"{{{W_NS}}}lineRule": "exact",
                })
                set_child(ppr_s, f"{{{W_NS}}}ind", {
                    f"{{{W_NS}}}left": "180", f"{{{W_NS}}}right": "160", f"{{{W_NS}}}firstLine": str(max(340, (body_sz - 2) * 20)),
                })
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "both"})
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Songti SC", "Georgia", max(18, body_sz - 2), "1A1A1A")

            elif sid == "CaptionedFigure":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
                # CRITICAL: NEVER use lineRule="exact" on figure paragraphs or inline images get clipped!
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "80", f"{{{W_NS}}}after": "40",
                    f"{{{W_NS}}}line": "240", f"{{{W_NS}}}lineRule": "auto",
                })

            elif sid == "ImageCaption":
                ppr_s = ensure_ppr(style_el)
                set_child(ppr_s, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr_s, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
                set_child(ppr_s, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "40", f"{{{W_NS}}}after": "40",
                    f"{{{W_NS}}}line": "250", f"{{{W_NS}}}lineRule": "exact",
                })
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "Heiti SC", "PingFang SC", 19, "111111", bold=True)
                set_child(rpr_s, f"{{{W_NS}}}i", {f"{{{W_NS}}}val": "0"})
                set_child(rpr_s, f"{{{W_NS}}}iCs", {f"{{{W_NS}}}val": "0"})

            elif sid == "VerbatimChar":
                rpr_s = ensure_rpr(style_el)
                set_font_and_size(rpr_s, "PingFang SC", "Menlo", max(15, body_sz - 2), "222222")

        for ppr_s in st_root.iter(f"{{{W_NS}}}pPr"):
            sort_children(ppr_s, PPR_RANK)
        defined_ids = {el.attrib.get(f"{{{W_NS}}}styleId") for el in st_root.findall(f"{{{W_NS}}}style") if el.attrib.get(f"{{{W_NS}}}styleId")}
        for style_el in st_root.findall(f"{{{W_NS}}}style"):
            for ref_tag in (f"{{{W_NS}}}basedOn", f"{{{W_NS}}}next", f"{{{W_NS}}}link"):
                ref_el = style_el.find(ref_tag)
                if ref_el is not None and ref_el.attrib.get(f"{{{W_NS}}}val") not in defined_ids:
                    style_el.remove(ref_el)
        entries["word/styles.xml"] = ET.tostring(st_root, encoding="utf-8", xml_declaration=True)

    # Tighten list indentation in word/numbering.xml to match CSS list spacing (1.6em instead of 3.6em)
    if "word/numbering.xml" in entries:
        num_root = ET.fromstring(entries["word/numbering.xml"])
        for lvl in num_root.iter(f"{{{W_NS}}}lvl"):
            try:
                ilvl = int(lvl.attrib.get(f"{{{W_NS}}}ilvl", "0"))
            except ValueError:
                ilvl = 0
            ppr_l = ensure_ppr(lvl)
            set_child(ppr_l, f"{{{W_NS}}}ind", {
                f"{{{W_NS}}}left": str(340 * (ilvl + 1)),
                f"{{{W_NS}}}hanging": "240",
            })
            sort_children(ppr_l, PPR_RANK)
        entries["word/numbering.xml"] = ET.tostring(num_root, encoding="utf-8", xml_declaration=True)

    # Process document.xml
    doc_root = ET.fromstring(entries["word/document.xml"])
    body = doc_root.find(f"{{{W_NS}}}body")

    # Embed SVG vector blips & bound image dimensions
    max_w_emu = int(round((text_width() / 1440 * 2.54 - 0.27) / 2.54 * 914400))
    max_h_emu = int(round(fig_max_h_cm / 2.54 * 914400))
    drawings = list(body.iter(f"{{{W_NS}}}drawing"))
    assert len(drawings) == len(svg_rids), f"Drawings ({len(drawings)}) != SVGs ({len(svg_rids)})"
    for idx, drw in enumerate(drawings):
        svg_rid, svg_path = svg_rids[idx]
        sw, sh = svg_dims(svg_path)
        scale = min(max_w_emu / sw, max_h_emu / sh)
        tw, th = int(round(sw * scale)), int(round(sh * scale))
        for ext_tag in (f"{{{WP_NS}}}extent", f"{{{A_NS}}}ext"):
            for el in drw.iter(ext_tag):
                if "cx" in el.attrib and "cy" in el.attrib:
                    el.attrib["cx"] = str(tw)
                    el.attrib["cy"] = str(th)
        blip = next(drw.iter(f"{{{A_NS}}}blip"), None)
        if blip is not None:
            ext_lst = blip.find(f"{{{A_NS}}}extLst")
            if ext_lst is None:
                ext_lst = ET.SubElement(blip, f"{{{A_NS}}}extLst")
            ext = ET.SubElement(ext_lst, f"{{{A_NS}}}ext", {"uri": "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"})
            ET.SubElement(ext, f"{{{ASVG_NS}}}svgBlip", {f"{{{R_NS}}}embed": svg_rid})

    # Paragraph formatting, Cover/Part Opener styling, & page breaks
    in_ref_or_note = False
    in_bib = False
    body_ps = body.findall(f"{{{W_NS}}}p")

    def style_runs(p, ea_font, latin_font, sz_hp, color_hex="1A1A1A", bold=None):
        for r in p.findall(f"{{{W_NS}}}r"):
            rpr = r.find(f"{{{W_NS}}}rPr")
            if rpr is None:
                rpr = ET.Element(f"{{{W_NS}}}rPr")
                r.insert(0, rpr)
            set_font_and_size(rpr, ea_font, latin_font, sz_hp, color_hex, bold=bold)

    for p_idx, p in enumerate(body_ps):
        txt = get_p_text(p).strip()
        ppr = p.find(f"{{{W_NS}}}pPr")
        pstyle = ""
        if ppr is not None:
            ps = ppr.find(f"{{{W_NS}}}pStyle")
            if ps is not None:
                pstyle = ps.attrib.get(f"{{{W_NS}}}val", "")

        # Cover page paragraphs
        if txt.startswith("【COVER_SERIES】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【COVER_SERIES】", "")
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "2400", f"{{{W_NS}}}after": "300", f"{{{W_NS}}}line": "320", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "PingFang SC", "Georgia", 21, "555555", bold=False)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【COVER_TITLE】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【COVER_TITLE】", "")
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "100", f"{{{W_NS}}}after": "220", f"{{{W_NS}}}line": "680", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Heiti SC", "PingFang SC", 56, "111111", bold=True)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【COVER_SUB】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【COVER_SUB】", "")
            ppr = ensure_ppr(p)
            pbdr = ET.SubElement(ppr, f"{{{W_NS}}}pBdr")
            ET.SubElement(pbdr, f"{{{W_NS}}}bottom", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "12", f"{{{W_NS}}}space": "18", f"{{{W_NS}}}color": "222222"})
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "420", f"{{{W_NS}}}line": "360", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "1200", f"{{{W_NS}}}right": "1200", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Songti SC", "Georgia", 26, "333333", bold=False)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【COVER_BADGE】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【COVER_BADGE】", "")
            ppr = ensure_ppr(p)
            pbdr = ET.SubElement(ppr, f"{{{W_NS}}}pBdr")
            for side in ("top", "left", "bottom", "right"):
                ET.SubElement(pbdr, f"{{{W_NS}}}{side}", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "8", f"{{{W_NS}}}space": "8", f"{{{W_NS}}}color": "222222"})
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "120", f"{{{W_NS}}}after": "2200", f"{{{W_NS}}}line": "340", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "1700", f"{{{W_NS}}}right": "1700", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Heiti SC", "PingFang SC", 21, "111111", bold=True)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【COVER_META】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【COVER_META】", "")
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "80", f"{{{W_NS}}}line": "320", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Songti SC", "Georgia", 19, "444444", bold=False)
            sort_children(ppr, PPR_RANK)
            continue

        # Part Opener pages (matching PDF part-opener 1:1)
        if txt.startswith("【PART_LABEL】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【PART_LABEL】", "")
            in_ref_or_note = False
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}pageBreakBefore", {})
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "3400", f"{{{W_NS}}}after": "220", f"{{{W_NS}}}line": "320", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "PingFang SC", "Georgia", 24, "555555", bold=False)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【PART_TITLE】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【PART_TITLE】", "")
            ppr = ensure_ppr(p)
            pbdr = ET.SubElement(ppr, f"{{{W_NS}}}pBdr")
            ET.SubElement(pbdr, f"{{{W_NS}}}bottom", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "10", f"{{{W_NS}}}space": "16", f"{{{W_NS}}}color": "222222"})
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "360", f"{{{W_NS}}}line": "540", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "1100", f"{{{W_NS}}}right": "1100", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Heiti SC", "PingFang SC", 46, "111111", bold=True)
            sort_children(ppr, PPR_RANK)
            continue
        if txt.startswith("【PART_DESC】"):
            for t in p.iter(f"{{{W_NS}}}t"):
                t.text = (t.text or "").replace("【PART_DESC】", "")
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}spacing", {f"{{{W_NS}}}before": "120", f"{{{W_NS}}}after": "0", f"{{{W_NS}}}line": "340", f"{{{W_NS}}}lineRule": "exact"})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "760", f"{{{W_NS}}}right": "760", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            style_runs(p, "Songti SC", "Georgia", 20, "333333", bold=False)
            sort_children(ppr, PPR_RANK)
            continue

        if pstyle == "Heading1":
            in_bib = bool(BIB_TITLE) and txt.startswith(BIB_TITLE)
            in_ref_or_note = in_bib
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}pageBreakBefore", {})
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            sort_children(ppr, PPR_RANK)
            continue

        if txt in ("注释", "参考文献"):
            in_ref_or_note = True
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "160", f"{{{W_NS}}}after": "70",
                f"{{{W_NS}}}line": "320", f"{{{W_NS}}}lineRule": "exact",
            })
            sort_children(ppr, PPR_RANK)
            continue
        if pstyle == "Heading2":
            if not in_bib:
                in_ref_or_note = False
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            sort_children(ppr, PPR_RANK)
            continue

        if txt.startswith(tuple(x + "｜" for x in BOX_LABELS)) and is_all_bold_runs(p):
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}keepLines", {})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "180", f"{{{W_NS}}}right": "160", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "40", f"{{{W_NS}}}after": "70",
                f"{{{W_NS}}}line": "290", f"{{{W_NS}}}lineRule": "exact",
            })
            style_runs(p, "Heiti SC", "PingFang SC", 20, "111111", bold=True)
            sort_children(ppr, PPR_RANK)
            continue

        if re.match(r'^表\s*\d+-\d+', txt) and len(txt) <= 75 and is_all_bold_runs(p):
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "120", f"{{{W_NS}}}after": "40",
                f"{{{W_NS}}}line": "260", f"{{{W_NS}}}lineRule": "exact",
            })
            style_runs(p, "Heiti SC", "PingFang SC", 19, "111111", bold=True)
            for r in p.findall(f"{{{W_NS}}}r"):
                rpr_c = r.find(f"{{{W_NS}}}rPr")
                if rpr_c is not None:
                    set_child(rpr_c, f"{{{W_NS}}}i", {f"{{{W_NS}}}val": "0"})
                    set_child(rpr_c, f"{{{W_NS}}}iCs", {f"{{{W_NS}}}val": "0"})
            sort_children(ppr, PPR_RANK)
            continue

        if txt.startswith("单位：") and len(txt) <= 35:
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "right"})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "30",
                f"{{{W_NS}}}line": "220", f"{{{W_NS}}}lineRule": "exact",
            })
            style_runs(p, "Songti SC", "Georgia", 17, "333333", bold=False)
            sort_children(ppr, PPR_RANK)
            continue

        if re.match(r'^图\s*\d+-\d+', txt) and len(txt) <= 75:
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "50", f"{{{W_NS}}}after": "40",
                f"{{{W_NS}}}line": "260", f"{{{W_NS}}}lineRule": "exact",
            })
            style_runs(p, "Heiti SC", "PingFang SC", 19, "111111", bold=True)
            for r in p.findall(f"{{{W_NS}}}r"):
                rpr_c = r.find(f"{{{W_NS}}}rPr")
                if rpr_c is not None:
                    set_child(rpr_c, f"{{{W_NS}}}i", {f"{{{W_NS}}}val": "0"})
                    set_child(rpr_c, f"{{{W_NS}}}iCs", {f"{{{W_NS}}}val": "0"})
            sort_children(ppr, PPR_RANK)
            continue

        if p.find(f".//{{{W_NS}}}drawing") is not None:
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepNext", {})
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
            # Explicitly override Normal/CaptionedFigure exact line spacing with auto so SVG/PNG never clips
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "80", f"{{{W_NS}}}after": "40",
                f"{{{W_NS}}}line": "240", f"{{{W_NS}}}lineRule": "auto",
            })
            sort_children(ppr, PPR_RANK)
            continue

        if txt.startswith(("注：", "资料来源：", "说明：")):
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepLines", {})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "40", f"{{{W_NS}}}after": "90",
                f"{{{W_NS}}}line": "248", f"{{{W_NS}}}lineRule": "exact",
            })
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
            style_runs(p, "Kaiti SC", "Georgia", 17, "333333", bold=False)
            for i_el in list(p.iter(f"{{{W_NS}}}i")):
                for parent_el in p.iter():
                    if i_el in list(parent_el):
                        parent_el.remove(i_el)
                        break
            sort_children(ppr, PPR_RANK)
            continue

        if in_ref_or_note and re.match(r'^([①-⑳]|\[\d+\])', txt):
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}keepLines", {})
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": "28",
                f"{{{W_NS}}}line": "214", f"{{{W_NS}}}lineRule": "exact",
            })
            set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "340", f"{{{W_NS}}}hanging": "340"})
            set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
            style_runs(p, "Songti SC", "Georgia", 16, "222222")
            sort_children(ppr, PPR_RANK)
            first_t = p.find(f".//{{{W_NS}}}t")
            if first_t is not None and first_t.text:
                first_t.text = re.sub(r'^([①-⑳]|\[\d+\])\s+', lambda m: m.group(1) + "\u00A0", first_t.text)
                first_t.attrib["{http://www.w3.org/XML/1998/namespace}space"] = "preserve"
            continue

        # Protect body paragraphs with tall inline fractions/sums from vertical clipping under exact lineRule
        if p.find(f".//{{{M_NS}}}f") is not None or p.find(f".//{{{M_NS}}}nary") is not None:
            ppr = ensure_ppr(p)
            set_child(ppr, f"{{{W_NS}}}spacing", {
                f"{{{W_NS}}}before": "0", f"{{{W_NS}}}after": str(body_after),
                f"{{{W_NS}}}line": str(body_line), f"{{{W_NS}}}lineRule": "atLeast",
            })
            sort_children(ppr, PPR_RANK)

    # Tables: three-line book tables (三线表) + smart content-weighted column widths!
    docx_tbl_total_dxa = text_width()
    tables = body.findall(f"{{{W_NS}}}tbl")
    cant_split_rows = 0

    def visual_len(s: str) -> float:
        # CJK chars weigh 2.0, ASCII weighs 1.0
        total = 0.0
        for ch in s:
            total += 2.0 if ord(ch) > 127 else 1.0
        return max(4.0, total)

    for tbl in tables:
        rows = tbl.findall(f"{{{W_NS}}}tr")
        if not rows:
            continue
        ncols = max(len(tr.findall(f"{{{W_NS}}}tc")) for tr in rows)
        # Smart content-weighted column widths (85th-percentile visual length per col, clamped cleanly)
        col_lens = [[] for _ in range(ncols)]
        for r_idx, tr in enumerate(rows):
            for c_idx, tc in enumerate(tr.findall(f"{{{W_NS}}}tc")):
                if c_idx < ncols:
                    cell_txt = "".join(t.text or "" for t in tc.iter(f"{{{W_NS}}}t")).strip()
                    # Split by BR_TOKEN so wrapped headers reflect max single-line width too
                    parts = [p_seg.strip() for p_seg in cell_txt.split(br_token) if p_seg.strip()]
                    v = max((visual_len(seg) for seg in parts), default=4.0) if r_idx == 0 else visual_len(cell_txt)
                    col_lens[c_idx].append(v)
        weights = []
        for c_idx in range(ncols):
            vals = sorted(col_lens[c_idx]) if col_lens[c_idx] else [8.0]
            p85 = vals[min(len(vals) - 1, int(len(vals) * 0.85))]
            # Dampen extreme differences with power 0.62 so short columns don't crush & wide cols get ample width
            weights.append(max(5.0, p85 ** 0.62))
        w_sum = sum(weights)
        min_col = max(560, int(docx_tbl_total_dxa * 0.08))
        raw_dxas = [max(min_col, int(round(docx_tbl_total_dxa * w / w_sum))) for w in weights]
        scale_f = docx_tbl_total_dxa / sum(raw_dxas)
        col_dxas = [int(round(x * scale_f)) for x in raw_dxas]
        col_dxas[-1] += docx_tbl_total_dxa - sum(col_dxas)

        tbl_pr = tbl.find(f"{{{W_NS}}}tblPr")
        if tbl_pr is None:
            tbl_pr = ET.Element(f"{{{W_NS}}}tblPr")
            tbl.insert(0, tbl_pr)
        set_child(tbl_pr, f"{{{W_NS}}}tblW", {f"{{{W_NS}}}w": str(docx_tbl_total_dxa), f"{{{W_NS}}}type": "dxa"})
        set_child(tbl_pr, f"{{{W_NS}}}tblLayout", {f"{{{W_NS}}}type": "fixed"})
        # three-line borders (三线表)
        old_bdr = tbl_pr.find(f"{{{W_NS}}}tblBorders")
        if old_bdr is not None:
            tbl_pr.remove(old_bdr)
        tbl_bdr = ET.SubElement(tbl_pr, f"{{{W_NS}}}tblBorders")
        ET.SubElement(tbl_bdr, f"{{{W_NS}}}top", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "12", f"{{{W_NS}}}space": "0", f"{{{W_NS}}}color": "111111"})
        ET.SubElement(tbl_bdr, f"{{{W_NS}}}bottom", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "12", f"{{{W_NS}}}space": "0", f"{{{W_NS}}}color": "111111"})
        ET.SubElement(tbl_bdr, f"{{{W_NS}}}insideH", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "2", f"{{{W_NS}}}space": "0", f"{{{W_NS}}}color": "E0E0E0"})
        for side in ("left", "right", "insideV"):
            ET.SubElement(tbl_bdr, f"{{{W_NS}}}{side}", {f"{{{W_NS}}}val": "none"})

        old_mar = tbl_pr.find(f"{{{W_NS}}}tblCellMar")
        if old_mar is not None:
            tbl_pr.remove(old_mar)
        tbl_mar = ET.SubElement(tbl_pr, f"{{{W_NS}}}tblCellMar")
        for side, val in (("top", "28"), ("left", "48"), ("bottom", "28"), ("right", "48")):
            ET.SubElement(tbl_mar, f"{{{W_NS}}}{side}", {f"{{{W_NS}}}w": val, f"{{{W_NS}}}type": "dxa"})
        sort_children(tbl_pr, TBLPR_RANK)

        old_grid = tbl.find(f"{{{W_NS}}}tblGrid")
        if old_grid is not None:
            tbl.remove(old_grid)
        new_grid = ET.Element(f"{{{W_NS}}}tblGrid")
        for w_dxa in col_dxas:
            ET.SubElement(new_grid, f"{{{W_NS}}}gridCol", {f"{{{W_NS}}}w": str(w_dxa)})
        tbl.insert(list(tbl).index(tbl_pr) + 1, new_grid)

        for r_idx, tr in enumerate(rows):
            trpr = tr.find(f"{{{W_NS}}}trPr")
            if trpr is None:
                trpr = ET.Element(f"{{{W_NS}}}trPr")
                tr.insert(0, trpr)
            if trpr.find(f"{{{W_NS}}}cantSplit") is None:
                ET.SubElement(trpr, f"{{{W_NS}}}cantSplit")
            cant_split_rows += 1
            if r_idx == 0 and trpr.find(f"{{{W_NS}}}tblHeader") is None:
                ET.SubElement(trpr, f"{{{W_NS}}}tblHeader")
            for c_idx, tc in enumerate(tr.findall(f"{{{W_NS}}}tc")):
                tc_pr = tc.find(f"{{{W_NS}}}tcPr")
                if tc_pr is None:
                    tc_pr = ET.Element(f"{{{W_NS}}}tcPr")
                    tc.insert(0, tc_pr)
                if c_idx < len(col_dxas):
                    set_child(tc_pr, f"{{{W_NS}}}tcW", {f"{{{W_NS}}}w": str(col_dxas[c_idx]), f"{{{W_NS}}}type": "dxa"})
                if r_idx == 0:
                    set_child(tc_pr, f"{{{W_NS}}}shd", {f"{{{W_NS}}}val": "clear", f"{{{W_NS}}}color": "auto", f"{{{W_NS}}}fill": "FAFAFA"})
                    tc_bdr = tc_pr.find(f"{{{W_NS}}}tcBorders")
                    if tc_bdr is not None:
                        tc_pr.remove(tc_bdr)
                    tc_bdr = ET.SubElement(tc_pr, f"{{{W_NS}}}tcBorders")
                    ET.SubElement(tc_bdr, f"{{{W_NS}}}bottom", {f"{{{W_NS}}}val": "single", f"{{{W_NS}}}sz": "6", f"{{{W_NS}}}space": "0", f"{{{W_NS}}}color": "222222"})
                sort_children(tc_pr, TCPR_RANK)
                for p in tc.findall(f"{{{W_NS}}}p"):
                    ppr = ensure_ppr(p)
                    if len(rows) <= 6 and r_idx < len(rows) - 1:
                        set_child(ppr, f"{{{W_NS}}}keepNext", {})
                    set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                    set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                    tbl_sz = 16 if body_sz >= 20 else 14
                    tbl_line = 214 if body_sz >= 20 else 178
                    tbl_pad = "14" if body_sz >= 20 else "10"
                    set_child(ppr, f"{{{W_NS}}}spacing", {
                        f"{{{W_NS}}}before": tbl_pad, f"{{{W_NS}}}after": tbl_pad,
                        f"{{{W_NS}}}line": str(tbl_line), f"{{{W_NS}}}lineRule": "exact",
                    })
                    sort_children(ppr, PPR_RANK)
                    if r_idx == 0:
                        style_runs(p, "Heiti SC", "PingFang SC", tbl_sz, "111111", bold=True)
                    else:
                        style_runs(p, "Songti SC", "Georgia", tbl_sz, "1A1A1A")

    # Expand <br> tokens into <w:br/>
    br_expanded = 0
    for r in body.iter(f"{{{W_NS}}}r"):
        for t_el in list(r):
            if t_el.tag == f"{{{W_NS}}}t" and t_el.text and br_token in t_el.text:
                parts = t_el.text.split(br_token)
                br_expanded += len(parts) - 1
                idx_in_r = list(r).index(t_el)
                r.remove(t_el)
                insert_pos = idx_in_r
                for pi, raw_seg in enumerate(parts):
                    seg = raw_seg
                    if pi < len(parts) - 1 and seg.endswith(" "):
                        seg = seg[:-1]
                    if pi > 0 and seg.startswith(" "):
                        seg = seg[1:]
                    if pi > 0:
                        r.insert(insert_pos, ET.Element(f"{{{W_NS}}}br"))
                        insert_pos += 1
                    if seg:
                        nt = ET.Element(f"{{{W_NS}}}t")
                        if seg.startswith(" ") or seg.endswith(" "):
                            nt.attrib["{http://www.w3.org/XML/1998/namespace}space"] = "preserve"
                        nt.text = seg
                        r.insert(insert_pos, nt)
                        insert_pos += 1
    assert br_expanded == expected_br, f"BR mismatch: expanded {br_expanded} != expected {expected_br}"
    assert br_token not in ET.tostring(doc_root, encoding="unicode"), "BR token leaked!"

    # Right-align equation numbers via tab stops outside <m:oMath>, matching every $$ block 1-to-1 (tagged or untagged)
    om_seen = 0
    eq_idx = 0
    expected_tagged = sum(1 for t in eq_tags if t is not None)
    for p in body.findall(f"{{{W_NS}}}p"):
        om_para = p.find(f"{{{M_NS}}}oMathPara")
        if om_para is not None:
            assert om_seen < len(eq_tags), f"Unexpected extra oMathPara #{om_seen + 1} > {len(eq_tags)}"
            tag_val = eq_tags[om_seen]
            om_seen += 1
            if tag_val is not None:
                om_el = om_para.find(f"{{{M_NS}}}oMath")
                if om_el is not None:
                    tag_str = f"（{tag_val}）"
                    eq_idx += 1
                    ppr = ensure_ppr(p)
                    set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                    set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "left"})
                    set_child(ppr, f"{{{W_NS}}}spacing", {
                        f"{{{W_NS}}}before": "75", f"{{{W_NS}}}after": "75",
                        f"{{{W_NS}}}line": "240", f"{{{W_NS}}}lineRule": "auto",
                    })
                    tabs = ppr.find(f"{{{W_NS}}}tabs")
                    if tabs is not None:
                        ppr.remove(tabs)
                    tabs = ET.SubElement(ppr, f"{{{W_NS}}}tabs")
                    ET.SubElement(tabs, f"{{{W_NS}}}tab", {f"{{{W_NS}}}val": "center", f"{{{W_NS}}}pos": str(int(text_width() * 0.474))})
                    ET.SubElement(tabs, f"{{{W_NS}}}tab", {f"{{{W_NS}}}val": "right", f"{{{W_NS}}}pos": str(text_width())})
                    sort_children(ppr, PPR_RANK)
                    p.remove(om_para)
                    r_tab1 = ET.SubElement(p, f"{{{W_NS}}}r")
                    ET.SubElement(r_tab1, f"{{{W_NS}}}tab")
                    p.append(om_el)
                    r_tab2 = ET.SubElement(p, f"{{{W_NS}}}r")
                    ET.SubElement(r_tab2, f"{{{W_NS}}}tab")
                    r_tag = ET.SubElement(p, f"{{{W_NS}}}r")
                    rpr_tag = ET.SubElement(r_tag, f"{{{W_NS}}}rPr")
                    ET.SubElement(rpr_tag, f"{{{W_NS}}}sz", {f"{{{W_NS}}}val": "19"})
                    ET.SubElement(rpr_tag, f"{{{W_NS}}}szCs", {f"{{{W_NS}}}val": "19"})
                    t_tag = ET.SubElement(r_tag, f"{{{W_NS}}}t")
                    t_tag.text = tag_str
            else:
                # Untagged display equation: keep centered and override exact line spacing with auto
                ppr = ensure_ppr(p)
                set_child(ppr, f"{{{W_NS}}}ind", {f"{{{W_NS}}}left": "0", f"{{{W_NS}}}firstLine": "0"})
                set_child(ppr, f"{{{W_NS}}}jc", {f"{{{W_NS}}}val": "center"})
                set_child(ppr, f"{{{W_NS}}}spacing", {
                    f"{{{W_NS}}}before": "70", f"{{{W_NS}}}after": "70",
                    f"{{{W_NS}}}line": "240", f"{{{W_NS}}}lineRule": "auto",
                })
                sort_children(ppr, PPR_RANK)
    assert om_seen == len(eq_tags), f"Display math block mismatch: seen {om_seen} != expected {len(eq_tags)}"
    assert eq_idx == expected_tagged, f"Equation tags mismatch: {eq_idx} != {expected_tagged}"

    # Check zero combining macron accent in math
    m_macron = [
        el for el in body.iter(f"{{{M_NS}}}acc")
        if any(c.attrib.get(f"{{{M_NS}}}val") in ("\u0304", "\u00AF") for c in el.iter(f"{{{M_NS}}}chr"))
    ]
    assert len(m_macron) == 0, f"Remaining macron accents in math: {len(m_macron)}"

    # Section properties: same page size and margins as the CSS
    sectpr = body.find(f"{{{W_NS}}}sectPr")
    if sectpr is None:
        sectpr = ET.SubElement(body, f"{{{W_NS}}}sectPr")
    set_child(sectpr, f"{{{W_NS}}}headerReference", {f"{{{W_NS}}}type": "default", f"{{{R_NS}}}id": header_rid})
    set_child(sectpr, f"{{{W_NS}}}footerReference", {f"{{{W_NS}}}type": "default", f"{{{R_NS}}}id": footer_rid})
    set_child(sectpr, f"{{{W_NS}}}pgSz", {f"{{{W_NS}}}w": str(dxa(PAGE["w"])), f"{{{W_NS}}}h": str(dxa(PAGE["h"]))})
    set_child(sectpr, f"{{{W_NS}}}pgMar", {
        f"{{{W_NS}}}top": str(dxa(PAGE["top"])), f"{{{W_NS}}}right": str(dxa(PAGE["right"])), f"{{{W_NS}}}bottom": str(dxa(PAGE["bottom"])), f"{{{W_NS}}}left": str(dxa(PAGE["left"])),
        f"{{{W_NS}}}header": "680", f"{{{W_NS}}}footer": "680", f"{{{W_NS}}}gutter": "0",
    })
    set_child(sectpr, f"{{{W_NS}}}titlePg", {})
    sort_children(sectpr, SECTPR_RANK)

    # Sort all pPr in document.xml
    for ppr in doc_root.iter(f"{{{W_NS}}}pPr"):
        sort_children(ppr, PPR_RANK)

    entries["word/document.xml"] = ET.tostring(doc_root, encoding="utf-8", xml_declaration=True)

    # Validate pPr order & style references across entire package
    ppr_errors = 0
    ppr_checked = 0
    for part in ("word/document.xml", "word/styles.xml", "word/numbering.xml"):
        if part in entries:
            rp = ET.fromstring(entries[part])
            for ppr in rp.iter(f"{{{W_NS}}}pPr"):
                ppr_checked += 1
                ranks = [PPR_RANK.get(el.tag, 999) for el in list(ppr)]
                if ranks != sorted(ranks):
                    ppr_errors += 1
    assert ppr_errors == 0, f"ECMA-376 pPr order errors: {ppr_errors}"

    st_chk = ET.fromstring(entries["word/styles.xml"])
    all_def = {el.attrib.get(f"{{{W_NS}}}styleId") for el in st_chk.findall(f"{{{W_NS}}}style")}
    for part in ("word/document.xml", "word/numbering.xml"):
        if part in entries:
            r_fix = ET.fromstring(entries[part])
            changed_part = False
            for parent in r_fix.iter():
                for child in list(parent):
                    if child.tag in (f"{{{W_NS}}}pStyle", f"{{{W_NS}}}rStyle", f"{{{W_NS}}}tblStyle"):
                        v = child.attrib.get(f"{{{W_NS}}}val")
                        if v and v not in all_def:
                            parent.remove(child)
                            changed_part = True
            if changed_part:
                entries[part] = ET.tostring(r_fix, encoding="utf-8", xml_declaration=True)
    all_ref = set()
    for part in ("word/document.xml", "word/styles.xml", "word/numbering.xml"):
        if part in entries:
            rc = ET.fromstring(entries[part])
            for tag in ("pStyle", "rStyle", "tblStyle", "basedOn", "next", "link"):
                for el in rc.iter(f"{{{W_NS}}}{tag}"):
                    v = el.attrib.get(f"{{{W_NS}}}val")
                    if v:
                        all_ref.add(v)
    missing = all_ref - all_def
    assert not missing, f"Missing styles: {missing}"

    with zipfile.ZipFile(docx_out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)

    print(
        f"[DOCX OK] {docx_out.name} ({docx_out.stat().st_size:,} bytes) | "
        f"SVGs={len(svg_rids)} | tables={len(tables)} | cantSplit={cant_split_rows} | "
        f"eqs={eq_idx} | ppr_checked={ppr_checked} | ppr_errors=0 | missing_styles=0"
    )
