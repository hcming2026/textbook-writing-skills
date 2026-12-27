"""装配并导出两册：读 book.toml 和各章 Markdown，生成 PDF 与 Word，目录和页码自动生成。"""
import html as H, os, re, shutil, subprocess, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import engine as E

HERE = Path(__file__).resolve().parent
CHROME = os.environ.get("CHROME_PATH", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SOFFICE = os.environ.get("SOFFICE_PATH", "/Applications/LibreOffice.app/Contents/MacOS/soffice")
W = "{%s}" % E.W_NS
_v = subprocess.run(["pandoc", "--version"], capture_output=True, text=True).stdout.split("\n")[0] if shutil.which("pandoc") else "pandoc 0"
MATHML = "--math-method=mathml" if tuple(map(int, re.findall(r"\d+", _v)[:2] + ["0"]))[:2] >= (3, 9) else "--mathml"
CJK_FONTS = ("Songti", "STSong", "Heiti", "PingFang", "Kaiti", "Noto", "SourceHan")
# 长网址不换行会撑宽页面，Chrome 会把整本书缩小来迁就它，而且不报错
TOC_CSS = """
p,li{overflow-wrap:anywhere}
.te{display:flex;align-items:last baseline;color:inherit;text-decoration:none;font-size:9.5pt;line-height:1.55;break-inside:avoid}
.te .td{flex:1 1 1em;min-width:1em;margin:0 .4em;border-bottom:1px dotted #888}
.te .tn{flex:0 0 2em;text-align:right;font-weight:400}
.te.l0{font-weight:700;margin-top:11pt;font-size:10.5pt}.te.l1{font-weight:700;margin-top:6pt}
.te.l3{padding-left:1.5em}.te.l4{padding-left:3em}
.toc-sub{font-weight:700;text-indent:0;margin:14pt 0 4pt;break-after:avoid}
"""


class BuildError(SystemExit):
    pass


def die(msg):
    raise BuildError("[停止] " + msg)


def norm(s):
    s = H.unescape(re.sub(r"<annotation.*?</annotation>|<[^>]+>", "", s, flags=re.S))
    return re.sub(r"[\s\u2060]+", "", s)


def strip_comments(s):
    """HTML 注释用来挂台账编号，不进成品。"""
    return re.sub(r"[ \t]*<!--.*?-->", "", s, flags=re.S).strip()


# ---------- 读稿 ----------
def chapters(cfg):
    return [c for p in cfg["篇"] for c in p["章"]]


def appendices(root):
    return sorted((root / "03_正文/附录").glob("*.md"))


def student_sources(root, cfg, only=None):
    """按装配次序给出学生用书的正式输入文件。检查与导出共用这一份清单。"""
    out = [("前言", root / "03_正文/前言.md")] if not only else []
    out += [(c, root / f"03_正文/ch{c:02d}/正文.md") for c in chapters(cfg) if not only or c in only]
    return out + ([("附录", p) for p in appendices(root)] if not only else [])


def teacher_sources(root, cfg, only=None):
    out = [("前言", root / "04_教师用书/总说明.md")] if not only else []
    return out + [(c, root / f"04_教师用书/ch{c:02d}.md") for c in chapters(cfg) if not only or c in only]


def svg_png(svg, png):
    """没有现成 PNG 时，用 Chrome 由 SVG 生成 Word 的后备位图。"""
    w, h = E.svg_dims(svg)
    k = 640 / w
    page = png.with_suffix(".html")
    page.write_text(f'<body style="margin:0"><img src="{svg.name}" style="width:640px;display:block">', encoding="utf-8")
    run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=3",
         f"--user-data-dir={png.parent / 'chrome_png'}", f"--window-size=640,{max(1, round(h * k))}",
         f"--screenshot={png}", page.as_uri()], 60)


def run(cmd, timeout, env=None):
    try:
        subprocess.run([str(c) for c in cmd], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, env=env)
    except FileNotFoundError:
        die(f"找不到程序 {cmd[0]}，见 README 的“环境”一节")


def assemble(root, cfg, kind, only, work):
    """返回 HTML 用稿、Word 用稿、图清单。"""
    book, student = cfg["书"], kind == "学生用书"
    esc = H.escape
    series = book["丛书"] + ("" if student else "配套")
    metas = list(book["署名"]) + list(book.get(f"{kind}封面", [])) + [book["日期"]]
    sub = book.get("副题", "")
    badge = kind if not only else f"{kind} · 样章"
    h = [f'<div class="book-cover">\n<p class="cover-series">{esc(series)}</p>\n<p class="cover-title">{esc(book["书名"])}</p>\n'
         + (f'<p class="cover-subtitle">{esc(sub)}</p>\n' if sub else "")
         + f'<hr class="cover-rule" />\n<p class="cover-badge">{badge}</p>\n<p class="cover-meta">{"<br/>".join(map(esc, metas))}</p>\n</div>\n']
    d = [f'【COVER_SERIES】{series}\n\n【COVER_TITLE】{book["书名"]}\n\n' + (f"【COVER_SUB】{sub}\n\n" if sub else "")
         + f"【COVER_BADGE】{badge}\n\n" + "\n\n".join("【COVER_META】" + m for m in metas)]
    figs, stage = [], work / "figs"
    stage.mkdir(parents=True, exist_ok=True)
    openers = {p["章"][0]: p for p in cfg["篇"]} if student and not only else {}
    toc_h = '<div class="chapter-break"></div>\n\n# 目录 {#book-toc}\n\n<div id="toc-here"></div>\n'
    toc_d = "# 目录\n\n【TOC】\n"
    src = student_sources(root, cfg, only) if student else teacher_sources(root, cfg, only)
    placed = False
    for key, path in src:
        if not path.exists(): die(f"缺文件 {path.relative_to(root)}")
        txt = strip_comments(path.read_text(encoding="utf-8"))
        if not placed and key != "前言":
            h.append(toc_h); d.append(toc_d); placed = True
        if key in openers:
            p = openers[key]
            h.append(f'<div class="part-opener"><p class="part-label">{esc(p["名"])}</p><p class="part-title">{esc(p["题"])}</p>'
                     f'<hr class="part-rule" /><p class="part-desc">{esc(p["导语"])}</p></div>\n')
            d.append(f'【PART_LABEL】{p["名"]}\n\n【PART_TITLE】{p["题"]}\n\n【PART_DESC】{p["导语"]}\n')
        seen = []

        def fig(m, ext):
            svg = path.parent / m.group(2)
            svg = svg.with_suffix(".svg")
            if not svg.exists(): die(f"缺插图 {svg.relative_to(root)}（正文引用 SVG，矢量图是正式成品）")
            name = f"{path.parent.name}_{svg.stem}"
            shutil.copy2(svg, stage / f"{name}.svg")
            if ext == "png":
                own = svg.with_suffix(".png")
                if own.exists(): shutil.copy2(own, stage / f"{name}.png")
                else: svg_png(stage / f"{name}.svg", stage / f"{name}.png")
                seen.append((f"{name}.svg", stage / f"{name}.svg"))
            return f"![{m.group(1)}](figs/{name}.{ext})"
        pat = r"!\[([^\]]+)\]\((figures/[^)]+\.(?:svg|png))\)"
        th = re.sub(pat, lambda m: fig(m, "svg"), txt)
        td = re.sub(pat, lambda m: fig(m, "png"), txt)
        figs += seen
        bib = cfg["版面"].get("总文献题")
        cls = "chapter-break master-bib" if key == "附录" and bib and norm(txt[:80]).startswith(norm("# " + bib)) else "chapter-break"
        h.append(f'<div class="{cls}">\n\n{th}\n\n</div>\n' if "master-bib" in cls else f'<div class="chapter-break"></div>\n\n{th}\n')
        d.append(td + "\n")
    return "\n\n".join(h), "\n\n".join(d), figs


# ---------- HTML ----------
def make_html(md, work, cfg, title):
    md = re.sub(r"\$\$((?:(?!\$\$).)*?)\s*\\tag\{([^}]+)\}\s*\$\$", lambda m:
                f'<div class="eq-row"><span class="eq-spacer"></span><div class="eq-body">\n\n$${m.group(1).strip()}$$\n\n</div>'
                f'<span class="eq-num">（{m.group(2).strip()}）</span></div>', md, flags=re.S)
    (work / "book.css").write_text(E.make_full_book_css(title) + TOC_CSS, encoding="utf-8")
    (work / "book_html.md").write_text(md, encoding="utf-8")
    subprocess.check_call(["pandoc", "book_html.md", "--standalone", MATHML, "--css", "book.css",
                           "--metadata", f"title={title}", "-o", "book.html"], cwd=work)
    s = (work / "book.html").read_text(encoding="utf-8")
    s = re.sub(r"<p><strong>(表\s*\d+-\d+[^<]*)</strong></p>", r'<p class="table-title">\1</p>', s)
    s = re.sub(r"<p>(单位：.*?)</p>", r'<p class="unit-right">\1</p>', s, flags=re.S)
    s = re.sub(r"<p>(<em>(?:注：|资料来源：|说明：).*?</em>)</p>", r'<p class="note-text">\1</p>', s, flags=re.S)
    s = re.sub(r'(<figure>.*?</figure>\s*(?:<p class="note-text">.*?</p>)?)', r'<div class="fig-keep">\n\1\n</div>', s, flags=re.S)

    def keep(m):
        body = re.search(r"<tbody>(.*?)</tbody>", m.group(0), re.S)
        small = body and len(re.findall(r"<tr\b", body.group(1))) <= 5
        return f'<div class="tbl-keep">\n{m.group(0)}\n</div>' if small else m.group(0)
    s = re.sub(r'<p class="table-title">.*?</p>\s*(?:<p class="unit-right">.*?</p>\s*)?<table\b.*?</table>(?:\s*<p class="note-text">.*?</p>)?', keep, s, flags=re.S)
    s = re.sub(r"(<blockquote>\s*)(<p><strong>.*?</strong></p>\s*<p>.*?</p>)", r'\1<div class="box-head">\n\2\n</div>', s, flags=re.S)
    s = re.sub(r"(<h2[^>]*>注释</h2>\s*)(.*?)(?=<h[12]\b|<div class=\"(?:chapter-break|part-opener)|</body>)", r'\1<div class="notes-section">\n\2\n</div>\n', s, flags=re.S)
    s = re.sub(r"(<h2[^>]*>参考文献</h2>\s*)(.*?)(?=<h[12]\b|<div class=\"(?:chapter-break|part-opener)|</body>)", r'\1<div class="refs-section">\n\2\n</div>\n', s, flags=re.S)
    s = E.guard_inline_math_punct(s)
    return re.sub(r"([。！？；：、）》”’])([①-⑳])", r'<span class="keep-term">\1\2</span>', s)


# ---------- 目录 ----------
def collect(s, cfg):
    """给标题、篇、图、表加锚点；返回（HTML，条目[(级, 文字, 锚点)]）。级 0 为篇，1—3 为标题，F／T 为图表。"""
    depth, skip = cfg["版面"].get("目录层级", 3), {norm(x) for x in cfg["版面"].get("目录不收", [])}
    items = []

    def mark(m):
        t, a = m.group(0), f"bk{len(items):04d}"
        if t.startswith("<h"):
            lv, txt = int(t[2]), re.sub(r"^<h\d[^>]*>|</h\d>$", "", t)
            if lv > depth or norm(txt) in skip or 'id="book-toc"' in t: return t
            items.append((lv, txt.strip(), a)); return t.replace(">", f'><span id="{a}"></span>', 1)
        if 'part-opener' in t:
            name, title = re.findall(r'<p class="part-(?:label|title)">(.*?)</p>', t, re.S)[:2]
            items.append((0, f"{name}　{title}", a)); return t.replace("<div ", f'<div id="{a}" ', 1)
        if t.startswith("<figure"):
            c = re.search(r"<figcaption[^>]*>(.*?)</figcaption>", t, re.S)
            if not c: return t
            items.append(("F", c.group(1).strip(), a)); return t.replace("<figure", f'<figure id="{a}"', 1)
        items.append(("T", re.sub(r"^<p[^>]*>|</p>$", "", t).strip(), a)); return t.replace("<p ", f'<p id="{a}" ', 1)
    s = re.sub(r'<h[1-3]\b.*?</h[1-3]>|<div class="part-opener">.*?</div>|<figure>.*?</figure>|<p class="table-title">.*?</p>', mark, s, flags=re.S)
    return s, items


def ordered(items, cfg):
    """目录里的排列：先正文条目，再图目录、表目录。返回条目下标。"""
    body = [i for i, x in enumerate(items) if x[0] in (0, 1, 2, 3)]
    if not cfg["版面"].get("目录含图表", True): return body, [], []
    return body, [i for i, x in enumerate(items) if x[0] == "F"], [i for i, x in enumerate(items) if x[0] == "T"]


def toc_html(items, cfg, pages):
    out, n = [], 0
    for title, idx in zip(("", "图目录", "表目录"), ordered(items, cfg)):
        if title and idx: out.append(f'<p class="toc-sub">{title}</p>')
        for i in idx:
            lv, txt, a = items[i]
            cls = f"l{lv + 1}" if lv in (2, 3) else f"l{lv}" if lv in (0, 1) else "l2"
            out.append(f'<a class="te {cls}" href="#{a}"><span>{txt}</span><span class="td"></span><span class="tn">{pages[n] if pages else "000"}</span></a>')
            n += 1
    return "\n".join(out), n


def pdf_tool(work):
    exe = work.parent / "pdftool"
    if not exe.exists(): subprocess.run(["swiftc", "-O", str(HERE / "pdftool.swift"), "-o", str(exe)], check=True)
    return exe


def links(exe, pdf, n):
    """目录链接的落点页，按阅读顺序。"""
    out = subprocess.run([str(exe), "links", str(pdf)], check=True, capture_output=True, text=True).stdout.split("\n")
    rows = [tuple(map(int, x.split())) for x in out if re.match(r"\d+ \d+$", x)]
    if len(rows) < n: die(f"目录有 {n} 条，成品里只找到 {len(rows)} 个链接")
    return [r[1] for r in rows[:n]], int(next(x for x in out if x.startswith("PAGES")).split()[1])


def chrome_pdf(page, pdf, work):
    run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={work / 'chrome'}",
         f"--print-to-pdf={pdf}", page.as_uri()], 240)


def make_pdf(s, items, cfg, work):
    hold = re.compile(r'<div id="toc-here">\s*</div>')
    if len(hold.findall(s)) != 1: die("正文里找不到唯一的目录位置")
    exe, pages, pdf, page = pdf_tool(work), None, work / "book.pdf", work / "book_toc.html"
    for k in range(1, 7):
        t, n = toc_html(items, cfg, pages)
        page.write_text(hold.sub(lambda _: t, s), encoding="utf-8")
        chrome_pdf(page, pdf, work)
        new, total = links(exe, pdf, n)
        if new == pages: break
        pages = new
    else: die("PDF 目录页码反复变化，没有收敛")
    subprocess.run([sys.executable, str(HERE / "pdf_text_fix.py"), str(pdf)], check=True, stdout=subprocess.DEVNULL)
    print(f"[PDF ] {total} 页，目录 {n} 条，第 {k} 遍页码稳定")
    return pdf, total, pages


# ---------- Word ----------
def make_docx(md, figs, cfg, kind, title, work):
    br = "\uE001"
    expect = md.count("<br>") + md.count("<br/>")
    md = md.replace("<br/>", f" {br} ").replace("<br>", f" {br} ")
    md = re.sub(r"([。！？；：、）》”’])([①-⑳])", "\\1\u2060\\2", md)
    md = E.sanitize_docx_math(re.sub(r"\\bar\{([^{}]+)\}", r"\\overline{\1}", md))
    tags = []

    def eq(m):
        t = re.search(r"\\tag\{([^}]+)\}", m.group(1))
        tags.append(t.group(1).strip() if t else None)
        return "$$" + re.sub(r"\s*\\tag\{[^}]+\}\s*", "", m.group(1)).strip() + "$$"
    md = re.sub(r"\$\$((?:(?!\$\$).)*?)\$\$", eq, md, flags=re.S)
    (work / "book_docx.md").write_text(md, encoding="utf-8")
    subprocess.check_call(["pandoc", "book_docx.md", "--resource-path", ".", "-o", "raw.docx"], cwd=work)
    v = cfg[kind]
    E.enhance_docx(work / "raw.docx", work / "styled.docx", figs, tags, br, expect, title, body_sz=v["字号"],
                   body_line=v["行距"], body_after=v["段后"], fig_max_h_cm=v.get("图高上限", 10.6))
    return work / "styled.docx"


def docx_toc(src, dst, items, cfg, pages):
    """把占位段换成目录：每条是右对齐制表位加 PAGEREF 域。Word 中全选后按 F9 可刷新。"""
    E.register_ooxml_namespaces()
    with zipfile.ZipFile(src) as z: parts = {n: z.read(n) for n in z.namelist()}
    root = ET.fromstring(parts["word/document.xml"]); body = root.find(W + "body")
    P = body.findall(W + "p"); txt = [norm(E.get_p_text(p)) for p in P]

    def style(p):
        s = p.find(f"{W}pPr/{W}pStyle"); return s.get(W + "val") if s is not None else ""
    skip = {norm(x) for x in cfg["版面"].get("目录不收", [])} | {"目录"}
    depth = cfg["版面"].get("目录层级", 3)
    parts_names = [norm(p["名"]) for p in cfg["篇"]]
    found = []
    for i, p in enumerate(P):
        st = style(p)
        if re.fullmatch(r"Heading[1-3]", st):
            if int(st[-1]) <= depth and txt[i] not in skip: found.append((int(st[-1]), p))
        elif txt[i] in parts_names and p.find(f"{W}pPr/{W}pageBreakBefore") is not None: found.append((0, p))
        elif "ImageCaption" in st: found.append(("F", p))
        elif re.match(r"表\d+-\d+", txt[i]) and len(txt[i]) <= 75 and E.is_all_bold_runs(p): found.append(("T", p))
    if [f[0] for f in found] != [x[0] for x in items]:
        k = next((i for i, (a, b) in enumerate(zip(found, items)) if a[0] != b[0]), min(len(found), len(items)))
        die(f"Word 与 PDF 的目录条目对不上，从第 {k + 1} 条起：{items[k][1] if k < len(items) else 'Word 多出条目'}")
    for i, (_, p) in enumerate(found):
        a = ET.Element(W + "bookmarkStart", {W + "id": str(90000 + i), W + "name": f"_TocB{i:05d}"})
        at = 1 if p.find(W + "pPr") is not None else 0
        p.insert(at, a); p.insert(at + 1, ET.Element(W + "bookmarkEnd", {W + "id": str(90000 + i)}))
    hold = next(p for p, t in zip(P, txt) if t == "【TOC】")
    at, n = list(body).index(hold), 0
    body.remove(hold)

    def para(level, bold):
        nonlocal at
        p = ET.Element(W + "p"); ppr = ET.SubElement(p, W + "pPr")
        tabs = ET.SubElement(ppr, W + "tabs")
        ET.SubElement(tabs, W + "tab", {W + "val": "right", W + "leader": "dot", W + "pos": str(E.text_width())})
        ET.SubElement(ppr, W + "spacing", {W + "before": "120" if level in (0, 1) else "0", W + "after": "20", W + "line": "252", W + "lineRule": "exact"})
        ET.SubElement(ppr, W + "ind", {W + "left": str({2: 240, 3: 480}.get(level, 0)), W + "right": "480", W + "firstLine": "0"})
        ET.SubElement(ppr, W + "jc", {W + "val": "left"})
        E.sort_children(ppr, E.PPR_RANK); body.insert(at, p); at += 1

        def r(tag, attrs=None, text=None):
            e = ET.SubElement(p, W + "r"); q = ET.SubElement(e, W + "rPr")
            ET.SubElement(q, W + "rFonts", {W + "ascii": "Georgia", W + "hAnsi": "Georgia", W + "eastAsia": "Heiti SC" if bold else "Songti SC"})
            if bold: ET.SubElement(q, W + "b")
            ET.SubElement(q, W + "sz", {W + "val": "18"})
            c = ET.SubElement(e, W + tag, attrs or {})
            if text is not None:
                c.text = text; c.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return r
    for title, idx in zip(("", "图目录", "表目录"), ordered(items, cfg)):
        if title and idx: para(1, True)("t", None, title)
        for i in idx:
            lv = items[i][0]
            r = para(lv, lv in (0, 1))
            label = re.sub(r"\s+", " ", H.unescape(re.sub(r"<annotation.*?</annotation>|<[^>]+>", "", items[i][1], flags=re.S)))
            r("t", None, label); r("tab"); r("fldChar", {W + "fldCharType": "begin"})
            r("instrText", None, f" PAGEREF _TocB{i:05d} \\h "); r("fldChar", {W + "fldCharType": "separate"})
            r("t", None, str(pages[n] if pages else 0)); r("fldChar", {W + "fldCharType": "end"}); n += 1
    parts["word/document.xml"] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in parts.items(): z.writestr(k, v)
    return n


def word_pages(src, items, cfg, work):
    dst, pages, exe = work / "book.docx", None, pdf_tool(work)
    if not Path(SOFFICE).exists():
        docx_toc(src, dst, items, cfg, None)
        print("[提示] 没有 LibreOffice：Word 目录页码为 0，须在 Word 中全选后按 F9 刷新，页数也未核对")
        return dst, None, None
    env = dict(os.environ, FONTCONFIG_FILE=str(HERE / "fc_macos.conf"))
    for k in range(1, 7):
        n = docx_toc(src, dst, items, cfg, pages)
        run([SOFFICE, f"-env:UserInstallation={(work / 'lo').as_uri()}", "--headless", "--convert-to", "pdf", "--outdir", work / "word", dst], 300, env)
        new, total = links(exe, work / "word/book.pdf", n)
        if new == pages: break
        pages = new
    else: die("Word 目录页码反复变化，没有收敛")
    print(f"[Word] {total} 页，目录 {n} 条，第 {k} 遍页码稳定")
    return dst, work / "word/book.pdf", pages


# ---------- 成品核验 ----------
def verify(pdf, items, cfg, pages, work, banned):
    """只看成品：字体、目录落点、过程词。返回问题列表。"""
    bad, raw = [], pdf.read_bytes()
    names = set(re.findall(rb"/BaseFont\s*/([A-Za-z0-9+\-,]+)", raw))
    if not any(any(f.lower() in n.decode().lower() for f in CJK_FONTS) for n in names): bad.append("没有嵌入中文字体，页数不可信")
    out = subprocess.run([str(pdf_tool(work)), "text", str(pdf)], check=True, capture_output=True, text=True).stdout
    plain = lambda t: re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", t))
    text = [re.sub(r"\s+", "", x) for x in out.split("\f")][1:]; words = [plain(t) for t in text]
    flat = [i for g in ordered(items, cfg) for i in g]
    for i, pg in zip(flat, pages):
        want = norm(items[i][1]) if items[i][0] != 0 else norm(items[i][1].split("　")[0])
        if "<math" in items[i][1]: continue
        if plain(want)[:8] not in words[pg - 1]: bad.append(f"目录“{want[:24]}”指向第 {pg} 页，该页没有这个标题")
    for w in banned:
        hit = [k + 1 for k, t in enumerate(text) if norm(w) in t]
        if hit: bad.append(f"成品里有“{w}”：第 {'、'.join(map(str, hit[:6]))} 页")
    return bad


def build(root, cfg, kind, work, only=None, word=True):
    """导出一册，返回 {成品文件: 页数} 与问题列表。"""
    work = work / kind; shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    v = cfg["版面"]
    E.configure(v.get("开本"), v.get("页边"), v.get("专栏名"), v.get("总文献题") or None)
    title = f'{cfg["书"]["书名"]}（{kind}）'
    h, d, figs = assemble(root, cfg, kind, only, work)
    s = make_html(h, work, cfg, title)
    k = s.index("</header>") + 9 if "</header>" in s else 0  # pandoc 自动加的书名标题不进目录
    rest, items = collect(s[k:], cfg); s = s[:k] + rest
    pdf, total, pages = make_pdf(s, items, cfg, work)
    c = cfg["检查"]
    banned = c.get("过程词", []) + ((c.get("教师词", []) + c.get("中立词", [])) if kind == "学生用书" else [])
    bad = [f"PDF：{x}" for x in verify(pdf, items, cfg, pages, work, banned)]
    files = {pdf: total}
    if word:
        docx, wpdf, wp = word_pages(make_docx(d, figs, cfg, kind, title, work), items, cfg, work)
        n = None
        if wpdf:
            bad += [f"Word：{x}" for x in verify(wpdf, items, cfg, wp, work, banned)]
            n = links(pdf_tool(work), wpdf, len(wp))[1]
            if abs(n - total) > max(2, total * 0.02): bad.append(f"两种格式页数相差 {abs(n - total)} 页（PDF {total}，Word {n}），调 book.toml 的行距或段后" + ("；PDF 明显偏少，多半有宽公式或宽表超出版心，整本被缩小" if total < n * 0.93 else ""))
        files[docx] = n
    return files, bad
