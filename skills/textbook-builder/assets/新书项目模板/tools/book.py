#!/usr/bin/env python3
"""一本书的主命令。在项目根目录运行。

  python3 tools/book.py status                     现在到哪一关，下一步做什么
  python3 tools/book.py chapter 2                  按模板建第 2 章（要旨、正文、教师用书）
  python3 tools/book.py check [--章 2]             查标题、台账、图表、文献、长度、过程词
  python3 tools/book.py build [--章 2] [--只要 学生用书] [--不出Word]
                                                   导出到 06_成品/预览
  python3 tools/book.py build --付印               过完前三关、检查无错才导出到 06_成品/付印
  python3 tools/book.py sign 样章 --结论 通过 --签署人 姓名 --原话 "作者说的话" [--没查 "……"]

四关依次是 需求、大纲、样章、付印。只有作者能签；模型代录时必须照抄作者原话。
"""
import argparse, ast, csv, datetime, hashlib, operator, re, shutil, subprocess, sys, tomllib
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build as B

GATES = ["需求", "大纲", "样章", "付印"]
LOG = ROOT / "05_审校/关口记录.csv"
FIELDS = ["关口", "结论", "签署人", "日期", "作者原话", "没查的部分", "文件指纹"]
HAN = re.compile(r"[\u4e00-\u9fff]")
TODO = "【待填】"


def load():
    try:
        t = (ROOT / "book.toml").read_text(encoding="utf-8")
        t = re.sub(r"^(\[\[?)([\u4e00-\u9fff]+)(\]\]?)", r'\1"\2"\3', t, flags=re.M)  # 漏写引号的中文键名也认
        cfg = tomllib.loads(re.sub(r"^([\u4e00-\u9fff]+)(\s*=)", r'"\1"\2', t, flags=re.M))
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"book.toml 写错了：{e}")
    ch = B.chapters(cfg)
    if ch != list(range(1, len(ch) + 1)): sys.exit(f"book.toml 的章号须从 1 起连续、不重不漏，现在是 {ch}")
    if cfg["书"]["样章"] not in ch: sys.exit("book.toml 的样章不在章号范围内")
    return cfg


def read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def rows(name):
    p = ROOT / "02_台账" / name
    if not p.exists(): return []
    with p.open(encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values() if isinstance(v, str))]


# ---------- 关口 ----------
def covered(cfg, gate):
    s = cfg["书"]["样章"]
    if gate == "需求": return [ROOT / "00_立项/需求说明书.md"]
    if gate == "大纲": return [ROOT / "01_大纲/理论主线.md", ROOT / "01_大纲/全书大纲.md"]
    if gate == "样章": return [ROOT / f"03_正文/ch{s:02d}/正文.md"] + sorted((ROOT / f"03_正文/ch{s:02d}/figures").glob("*.svg"))
    return sorted(p for p in (ROOT / "06_成品/付印").glob("*") if p.suffix in (".pdf", ".docx"))


def stamp(files):
    if not files or not all(p.exists() for p in files): return ""
    h = hashlib.sha256()
    for p in files: h.update(p.name.encode()); h.update(p.read_bytes())
    return h.hexdigest()[:16]


def history():
    if not LOG.exists(): return []
    with LOG.open(encoding="utf-8-sig", newline="") as f: return [r for r in csv.DictReader(f) if r.get("关口")]


def state(cfg, gate):
    """返回 未签 / 退回 / 通过 / 签后有改动。"""
    h = [r for r in history() if r["关口"] == gate]
    if not h: return "未签"
    if h[-1]["结论"] != "通过": return "退回"
    return "通过" if h[-1]["文件指纹"] == stamp(covered(cfg, gate)) else "签后有改动"


def rejects(gate):
    n = 0
    for r in reversed([r for r in history() if r["关口"] == gate]):
        if r["结论"] != "退回": break
        n += 1
    return n


def cmd_sign(cfg, x):
    i = GATES.index(x.关口)
    for g in GATES[:i]:
        s = state(cfg, g)
        if s in ("未签", "退回"): sys.exit(f"“{g}”关还没通过，不能签“{x.关口}”")
        if s == "签后有改动" and g != "样章": sys.exit(f"“{g}”关签署后文件又改过，先重新签“{g}”")
    files = covered(cfg, x.关口); mark = stamp(files)
    if not mark: sys.exit(f"“{x.关口}”关的文件还不齐：" + "、".join(str(p.relative_to(ROOT)) for p in files if not p.exists()) if files else f"“{x.关口}”关还没有可签的文件")
    if x.结论 == "通过":
        left = [p.name for p in files if p.suffix == ".md" and TODO in read(p)]
        if left: sys.exit(f"{'、'.join(left)} 里还有{TODO}，填完再签")
    if len(x.原话.strip()) < 2 or len(x.签署人.strip()) < 2: sys.exit("要写明签署人和作者原话")
    new = not LOG.exists()
    with LOG.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new: w.writeheader()
        w.writerow(dict(zip(FIELDS, [x.关口, x.结论, x.签署人, datetime.date.today().isoformat(), x.原话, x.没查 or "未说明", mark])))
    print(f"已记录：{x.关口}　{x.结论}　覆盖 {len(files)} 个文件")
    if x.关口 == "样章" and rejects("样章") >= 2: print("样章已连续退回两轮。停下修稿，回到大纲，用六问重审理论主线。")


def cmd_status(cfg, x=None):
    print(f"《{cfg['书']['书名']}》")
    st = {g: state(cfg, g) for g in GATES}
    for g in GATES: print(f"  {g}　{st[g]}")
    done = [c for c in B.chapters(cfg) if (ROOT / f"03_正文/ch{c:02d}/正文.md").exists() and TODO not in read(ROOT / f"03_正文/ch{c:02d}/正文.md")]
    print(f"  正文　已写 {len(done)} / {len(B.chapters(cfg))} 章" + (f"：{'、'.join(map(str, done))}" if done else ""))
    s = cfg["书"]["样章"]
    if rejects("样章") >= 2: n = "样章连续退回两轮，停下修稿，回大纲用六问重审理论主线"
    elif st["需求"] != "通过": n = "填 00_立项/需求说明书.md，交作者签“需求”"
    elif st["大纲"] != "通过": n = "写 01_大纲 的理论主线和全书大纲，过抽壳后交作者签“大纲”"
    elif st["样章"] in ("未签", "退回"): n = f"只写第 {s} 章，走完撰写、审校、排版，交作者读完签“样章”"
    elif len(done) < len(B.chapters(cfg)): n = "按篇写其余各章，每写完一篇停下来核术语、素材重复和前瞻承诺"
    elif st["付印"] != "通过": n = "book.py build --付印，做独立终检，交作者签“付印”"
    else: n = "全部通过，可以付印"
    print(f"下一步：{n}")
    if st["样章"] == "签后有改动": print("提醒：样章签署后又改过。改动若影响写法，请作者再看一眼。")


def cmd_chapter(cfg, x):
    c = x.章
    if c not in B.chapters(cfg): sys.exit(f"book.toml 里没有第 {c} 章")
    if state(cfg, "大纲") != "通过": sys.exit("“大纲”关没有通过（或签后又改过），先不写正文")
    if c != cfg["书"]["样章"] and state(cfg, "样章") in ("未签", "退回"): sys.exit(f"样章是第 {cfg['书']['样章']} 章。作者读完签“样章”以后，再写其他章")
    name = next((t for lv, t in outline() if lv == 1 and re.match(rf"第\s*{c}\s*章", t)), None)
    if not name: sys.exit(f"全书大纲里没有“# 第 {c} 章　题名”")
    made = []
    for src, dst in (("要旨.md", f"03_正文/ch{c:02d}/要旨.md"), ("正文.md", f"03_正文/ch{c:02d}/正文.md"), ("教师用书.md", f"04_教师用书/ch{c:02d}.md")):
        p = ROOT / dst
        if p.exists() or ("教师" in src and not cfg["教师用书"]["启用"]): continue
        t = read(ROOT / "03_正文/_章模板" / src).replace("{{章题}}", name).replace("{{章号}}", str(c))
        if "{{各节}}" in t: t = t.replace("{{各节}}", skeleton(c))
        p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t, encoding="utf-8"); made.append(dst)
    (ROOT / f"03_正文/ch{c:02d}/figures").mkdir(exist_ok=True)
    print("已建：" + ("、".join(made) if made else "无，文件都在"))


def outline():
    return [(len(m[1]), m[2].strip()) for m in re.finditer(r"^(#{1,3}) (.+)$", read(ROOT / "01_大纲/全书大纲.md"), re.M) if re.match(r"第\s*\d+\s*章|\d+\.\d+", m[2].strip())]


def of_chapter(c):
    return [(lv, t) for lv, t in outline() if re.match(rf"第\s*{c}\s*章|{c}\.\d", t)]


def skeleton(c):
    out = []
    for lv, t in of_chapter(c):
        if lv == 1: continue
        out.append(f"{'#' * lv} {t}\n\n{TODO}" + ("用两句话交代本节回答什么问题、结论是什么。" if lv == 2 else ""))
    return "\n\n".join(out)


# ---------- 检查 ----------
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}


def calc(expr, val):
    """数值总表的算式：只认四则、乘方、括号和 N-编号。"""
    def go(n):
        if isinstance(n, ast.Expression): return go(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS: return OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub): return -go(n.operand)
        if isinstance(n, ast.Name) and n.id in val: return val[n.id]
        raise ValueError("看不懂的算式或未登记的编号")
    e = expr.translate(str.maketrans("×÷（）−", "*/()-")).replace("^", "**")
    return go(ast.parse(re.sub(r"N-(\d+)", r"N_\1", e), mode="eval"))


def num(s):
    s = str(s).replace(",", "").replace("，", "").strip()
    return float(s[:-1]) / 100 if s.endswith("%") else float(s)


def check_numbers(rep):
    R = rows("数值总表.csv"); val = {}
    for r in R:
        try: val[r["编号"].strip().replace("-", "_")] = num(r["数值"])
        except ValueError: rep("错", "数值总表", f"{r['编号']} 的数值“{r['数值']}”不是数字")
    for r in R:
        e = (r.get("算式") or "").strip()
        if not e: continue
        try: got = calc(e, val)
        except (ValueError, SyntaxError, ZeroDivisionError) as err: rep("错", "数值总表", f"{r['编号']} 的算式“{e}”算不了：{err}"); continue
        want = val.get(r["编号"].strip().replace("-", "_"))
        digits = len(r["数值"].rstrip("%").split(".")[1]) if "." in r["数值"] else 0
        tol = 0.5 * 10 ** -digits * (0.01 if r["数值"].strip().endswith("%") else 1) * 1.0001
        if want is not None and abs(got - want) > tol: rep("错", "数值总表", f"{r['编号']} 写 {r['数值']}，按“{e}”算得 {got:.6g}")
    return {r["编号"].strip(): r["数值"].strip() for r in R}


def check(cfg, only=None, final=False):
    """返回 [(级, 位置, 说明)]，级为 错 或 提示。"""
    out = []
    rep = lambda lv, where, msg: out.append((lv, str(where), msg))
    c, facts, promised = cfg["检查"], {r["编号"].strip(): r for r in rows("事实台账.csv")}, rows("前瞻承诺.csv")
    nums = check_numbers(rep)
    if TODO in read(ROOT / "book.toml"): rep("错" if final else "提示", "book.toml", f"还有{TODO}")
    src = [("学生", k, p) for k, p in B.student_sources(ROOT, cfg, only)]
    if cfg["教师用书"]["启用"]: src += [("教师", k, p) for k, p in B.teacher_sources(ROOT, cfg, only)]
    for who, key, p in src:
        rel = p.relative_to(ROOT)
        if not p.exists():
            rep("错" if final or only else "提示", rel, "文件还没有"); continue
        raw = read(p); lines = raw.split("\n"); chap = key if isinstance(key, int) else None
        body = re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), raw, flags=re.S)
        L = body.split("\n")
        for i, t in enumerate(L, 1):
            at = f"{rel}:{i}"
            if TODO in t: rep("错" if final else "提示", at, f"还有{TODO}")
            if re.match(r"#{1,6} ", t) and i > 1 and L[i - 2].strip(): rep("错", at, "标题前缺空行，导出时会并入上一段")
            if who == "学生" and "`" in t: rep("错", at, "有反引号")
            for w in c.get("过程词", []): 
                if w in t: rep("错", at, f"有过程词“{w}”")
            for w in c.get("可疑词", []):
                if w in t: rep("提示", at, f"有“{w}”：若是制作用语就删，是正文内容就留")
            if who == "学生":
                for w in c.get("教师词", []) + c.get("中立词", []):
                    if w in t: rep("错", at, f"学生用书里有“{w}”")
            if who == "学生" and t and not re.match(r"[#|>!\-*\[$①-⑳]|\d+\. ", t):
                n = len(HAN.findall(t)); long = [s for s in re.split(r"[。！？]", t) if len(HAN.findall(s)) > c["句长"]]
                if n > c["段长"]: rep("提示", at, f"这一段 {n} 字，复读一遍再决定拆不拆")
                if long: rep("提示", at, f"有 {len(long)} 句超过 {c['句长']} 字：“{long[0].strip()[:18]}……”")
        for i, t in enumerate(lines, 1):
            for k in re.findall(r"<!--\s*([FN]-\d+)", t):
                if k[0] == "F":
                    if k not in facts: rep("错", f"{rel}:{i}", f"{k} 没有登记到事实台账")
                    elif (facts[k].get("核验状态") or "").strip() not in ("已核原文", "已核摘要"): rep("错" if final else "提示", f"{rel}:{i}", f"{k} 还没核实")
                elif k not in nums: rep("错", f"{rel}:{i}", f"{k} 没有登记到数值总表")
                elif nums[k].replace(",", "") not in t.replace(",", "").replace("，", ""): rep("错", f"{rel}:{i}", f"{k} 在总表里是 {nums[k]}，这一行没有这个数")
        if who == "学生" and chap: check_chapter(cfg, chap, rel, body, rep, promised, final)
    for r in promised:
        if final and not (r.get("兑现位置") or "").strip() and (r.get("处理") or "").strip() != "撤回": rep("错", "前瞻承诺.csv", f"{r['出处']}“{r['承诺内容'][:20]}”没有兑现也没有撤回")
    return out


def check_chapter(cfg, c, rel, body, rep, promised, final):
    want = [t for _, t in of_chapter(c)]
    got = [m[1].strip() for m in re.finditer(r"^#{1,3} (.+)$", body, re.M) if re.match(r"第\s*\d+\s*章|\d+\.\d+", m[1].strip())]
    key = lambda s: re.sub(r"\s+", "", s)
    if [key(a) for a in want] != [key(b) for b in got]:
        k = next((i for i, (a, b) in enumerate(zip(want, got)) if key(a) != key(b)), min(len(want), len(got)))
        rep("错", rel, f"标题与大纲不一致，从第 {k + 1} 个起：大纲“{want[k] if k < len(want) else '无'}”，正文“{got[k] if k < len(got) else '无'}”")
    for kind, pat in (("图", r"!\[图\s*(\d+)-(\d+)"), ("表", r"^\*\*表\s*(\d+)-(\d+)")):
        ids = [(int(a), int(b)) for a, b in re.findall(pat, body, re.M)]
        if ids != [(c, i + 1) for i in range(len(ids))]: rep("错", rel, f"{kind}号应为 {c}-1 起连续，现在是 {'、'.join(f'{a}-{b}' for a, b in ids)}")
        plain = re.sub(pat, "", body, flags=re.M)
        for a, b in ids:
            if not re.search(rf"{kind}\s*{a}-{b}(?!\d)", plain): rep("错", rel, f"{kind} {a}-{b} 正文没有提到")
    for m in re.finditer(r"!\[([^\]]*)\]\(([^)]+)\)", body):
        if not (ROOT / rel).parent.joinpath(m[2]).with_suffix(".svg").exists(): rep("错", rel, f"缺插图 {m[2]}")
    n_tab = len(re.findall(r"^\|[\s:|\-]+\|\s*$", body, re.M)); n_cap = len(re.findall(r"^\*\*表\s*\d+-\d+", body, re.M))
    if n_tab != n_cap: rep("提示", rel, f"有 {n_tab} 张表、{n_cap} 个表题，对一下有没有漏题名")
    main, _, tail = body.partition("## 参考文献")
    main = re.sub(r"\$[^$]*\$", "", main)  # 公式里的方括号是区间，不是文献号
    listed = set(re.findall(r"^\[(\d+)\]", tail, re.M)); cited = set()
    for g in re.findall(r"\[(\d+(?:\s*[,，、\-–]\s*\d+)*)\](?!\()", main):
        if "0" in re.split(r"\D+", g) or max(map(int, re.findall(r"\d+", g))) > 300: continue
        for part in re.split(r"[,，、]", g):
            a, *b = re.split(r"[-–]", part.strip()); cited |= {str(k) for k in range(int(a), int(b[0] if b else a) + 1)}
    if listed and not cited: rep("提示", rel, "正文没有用序号引文献，双向核对没有做，请人工核"); listed = set()
    if cited - listed and listed: rep("错", rel, f"引了但没列的文献：{'、'.join(sorted(cited - listed, key=int))}")
    if listed - cited: rep("提示", rel, f"列了但没找到引用的文献：{'、'.join(sorted(listed - cited, key=int))}。先回原文看，再决定删不删")
    made = [m for m in re.finditer(r"第\s*(\d+)\s*章[^。；\n]{0,16}(?:将|会|再)[^。；\n]{0,24}", main) if int(m[1]) > c]
    reg = sum(1 for r in promised if re.sub(r"\D", "", (r.get("出处") or "").split(".")[0]) == str(c))
    if len(made) > reg: rep("提示", rel, f"疑似有 {len(made)} 处“后面某章再讲”，台账只登记了 {reg} 处，如“{made[0][0][:26]}”")


def show(out):
    for lv in ("错", "提示"):
        sel = [x for x in out if x[0] == lv]
        for _, w, m in sel[:60]: print(f"[{lv}] {w}　{m}")
        if len(sel) > 60: print(f"[{lv}] ……另有 {len(sel) - 60} 条")
    e = sum(x[0] == "错" for x in out)
    print(f"检查结果：{e} 处错，{len(out) - e} 处提示")
    return e


# ---------- 导出 ----------
def cmd_build(cfg, x):
    only = [x.章] if x.章 else None
    if x.付印:
        if only or x.只要 or x.不出Word: sys.exit("付印必须整书、两册、两种格式一起出")
        for g in GATES[:3]:
            s = state(cfg, g)
            if s in ("未签", "退回") or (s != "通过" and g != "样章"): sys.exit(f"“{g}”关是“{s}”，不能出付印稿")
    if show(check(cfg, only, x.付印)) and x.付印: sys.exit("有错没清，不出付印稿")
    kinds = [k for k in ("学生用书", "教师用书") if (k == "学生用书" or cfg["教师用书"]["启用"]) and (not x.只要 or x.只要 == k)]
    dst = ROOT / "06_成品" / ("付印" if x.付印 else "预览"); made, bad = [], []
    for k in kinds:
        print(f"—— {k}")
        files, b = B.build(ROOT, cfg, k, ROOT / ".build", only, not x.不出Word); bad += [f"{k}　{m}" for m in b]
        made += [(k, p, n) for p, n in files.items()]
    for m in bad: print("[错] 成品核验　" + m)
    if bad and x.付印: sys.exit("成品核验没过，没有写入 付印 目录")
    dst.mkdir(parents=True, exist_ok=True)
    table = []
    for k, p, n in made:
        q = dst / f"{cfg['书']['书名']}_{k}{'_第%d章' % only[0] if only else ''}{p.suffix}"
        shutil.copy2(p, q); d = q.read_bytes()
        table.append(f"| {q.name} | {n or '未核'} | {len(d):,} | `{hashlib.sha256(d).hexdigest()}` |")
    if x.付印:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", ":!06_成品"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        ver = (r.stdout.strip() + ("（另有未提交改动）" if dirty else "")) if r.returncode == 0 else "未入库"
        (dst / "清单.md").write_text(f"# 《{cfg['书']['书名']}》付印清单\n\n- 日期：{datetime.date.today()}\n- 底稿提交：{ver}\n- 机器检查：0 处错；成品核验通过\n"
                                   "- 机器查不出的：观点是否成立、文献转述是否准确、读者是否读得懂\n\n| 文件 | 页数 | 字节 | SHA-256 |\n|---|---:|---:|---|\n" + "\n".join(table) + "\n", encoding="utf-8")
    print(f"已导出到 {dst.relative_to(ROOT)}：" + "、".join(t.split("|")[1].strip() for t in table))
    if bad: sys.exit(1)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = a.add_subparsers(dest="cmd", required=True)
    s.add_parser("status"); p = s.add_parser("chapter"); p.add_argument("章", type=int)
    p = s.add_parser("check"); p.add_argument("--章", type=int); p.add_argument("--付印", action="store_true")
    p = s.add_parser("build"); p.add_argument("--章", type=int); p.add_argument("--只要", choices=["学生用书", "教师用书"]); p.add_argument("--不出Word", action="store_true"); p.add_argument("--付印", action="store_true")
    p = s.add_parser("sign"); p.add_argument("关口", choices=GATES); p.add_argument("--结论", choices=["通过", "退回"], required=True)
    p.add_argument("--签署人", required=True); p.add_argument("--原话", required=True); p.add_argument("--没查")
    x = a.parse_args(); cfg = load()
    if x.cmd == "check": sys.exit(1 if show(check(cfg, [x.章] if x.章 else None, x.付印)) else 0)
    {"status": cmd_status, "chapter": cmd_chapter, "build": cmd_build, "sign": cmd_sign}[x.cmd](cfg, x)


if __name__ == "__main__":
    main()
