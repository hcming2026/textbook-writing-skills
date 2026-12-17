#!/usr/bin/env python3
"""逐篇双向复核 Markdown 文献。按著者年份、序号、案例号、机构名和题名找线索。
书目标题为“参考文献”或“本章参考文献”。每条一行或用 [序号]、序号点号、项目符号分隔。
标出缺项、孤项和待核候选，不判断文献真伪。"""
import argparse
from dataclasses import dataclass
from pathlib import Path
import re

YEAR = r"(?:1[5-9]|20|21)\d{2}[a-z]?"
NAME = r"[a-zÀ-ÿ][a-zÀ-ÿ'’\-]+|[一-鿿]{2,32}?"
NARRATIVE = re.compile(
    rf"({NAME})(?:\s*(?:等|et al\.?|(?:和|与|、|and|&)\s*(?:{NAME})))?"
    rf"\s*[（(]\s*({YEAR})\s*[）)]", re.I)
PAREN = re.compile(rf"(?:[（(;；])\s*({NAME})(?:\s*等|\s+et al\.?)?\s*[,，]\s*({YEAR})", re.I)
CASE = re.compile(r"(?<![a-zA-Z0-9])([A-Z]{1,8}-?\d{3,7}(?:-[A-Z0-9]+)*)(?![a-zA-Z0-9])"
                  r"|(?:案例(?:编号|号)?|[Cc]ase(?:\s+[Nn]o\.?)?)\s*[:：#]?\s*(\d{3,9})")
TITLE = re.compile(r"《([^》]+)》")
MARK = re.compile(r"^(?:[-*+]\s+)?(?:[\[［](\d+)[\]］]|(\d+)[.、．)]|[-*+]\s+)\s*")
HEADING = re.compile(r"^(#{1,6})?\s*(?:本章)?参考文献[：:]?\s*$")


def clean(line):
    line = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", line)
    return re.sub(r"<[^>]*>|\*\*|https?://\S+", "", line).strip()


def split(text):
    body, entries = [], []
    depth = 0
    fence = ""
    numbered = False
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{%d,}" % len(fence), line):
                fence = ""
            continue
        mark = re.match(r"`{3,}|~{3,}", line)
        if mark:
            fence = mark[0]
            continue
        line = clean(re.sub(r"`[^`]*`", "", line))
        heading = HEADING.match(line)
        if heading:
            depth = len(heading[1] or "######")
            numbered = False
            continue
        if depth and re.match(r"^#{1,%d}\s" % depth, line):
            depth = 0
        if not line:
            numbered = False
        elif not depth:
            body.append((n, line))
        else:
            marker = MARK.match(line)
            if marker:
                entries.append([n, marker[1] or marker[2], line[marker.end():]])
                numbered = True
            elif numbered:
                entries[-1][2] += " " + line
            else:
                entries.append([n, None, line])
    return body, entries


def cases(line):
    return {(m[1] or m[2]).casefold() for m in CASE.finditer(line)}


@dataclass
class Entry:
    line: int
    number: str
    text: str

    def __post_init__(self):
        self.ids = cases(self.text)
        self.codes = {x for x in re.findall(r"(?<![\w.])\d{4,6}(?![\w.])", self.text)
                      if not re.fullmatch(YEAR, x)}
        content = self.text.casefold()
        author = re.split(r"[.．,，、（(《\[]", content)[0].strip()
        self.author = author
        self.surname = author.split()[0] if author else ""
        self.years = set(re.findall(rf"(?<!\d){YEAR}(?!\d)", content))
        titles = TITLE.findall(content)
        if not titles:
            # 常见“著者. 题名[文献类型]. …”与“著者（年）. 题名.”。
            content = re.sub(r"\b[a-z]\.\s*", "", content)
            rest = re.split(r"[.．]|[）)]", content, maxsplit=1)
            if len(rest) > 1:
                title = re.split(r"[\[［。．.]", rest[1].lstrip(".． "))[0]
                titles = [title.strip()] if title else []
        self.titles = set(titles)
        self.words = set(re.findall(r"[一-鿿]{4,}|[a-z]{5,}", " ".join(titles)))
        # 长中文题名常被正文缩称。连续四字相同仅列为候选。
        for word in list(self.words):
            if len(word) > 4 and re.fullmatch("[一-鿿]+", word):
                self.words.update(word[i:i+4] for i in range(len(word) - 3))


def name_matches(name, entry):
    if re.search("[一-鿿]", name):
        return any(name.endswith(a) or name.endswith(a + "等")
                   for a in (entry.author, entry.surname) if a)
    return name == entry.surname or name == entry.author.split(" ")[-1]


def audit(text):
    body, rows = split(text)
    entries = [Entry(*row) for row in rows]
    found, uncertain, explicit = set(), set(), set()
    messages = []

    def match(n, label, indexes):
        hits = list(indexes)
        if len(hits) == 1:
            found.add(hits[0])
        elif not hits:
            messages.append(f"{n} 正文未入表　{label}")
        else:
            uncertain.update(hits)
            where = "、".join(str(entries[i].line) for i in hits)
            messages.append(f"{n} 多条候选　{label}，查书目行 {where}")

    for n, line in body:
        for pattern in (NARRATIVE, PAREN):
            for m in pattern.finditer(line):
                name, year = m[1].casefold(), m[2].casefold()
                indexes = [i for i, e in enumerate(entries) if name_matches(name, e)]
                explicit.update(indexes)
                match(n, m[0], (i for i in indexes if year in entries[i].years))
        for num in re.findall(r"[\[［](\d+)[\]］]", line):
            match(n, f"[{num}]", (i for i, e in enumerate(entries) if num == e.number))
        for case in sorted(cases(line)):
            match(n, case, (i for i, e in enumerate(entries) if case in e.ids))
        for title in TITLE.findall(line.casefold()):
            match(n, f"《{title}》", (i for i, e in enumerate(entries) if title in e.titles))

    content = "\n".join(line.casefold() for _, line in body)
    for i, e in enumerate(entries):
        if i in found or i in uncertain:
            continue
        # 同一著者年份不同，不能凭姓名把另一篇也判成已引。
        keys = e.words | e.codes
        if i not in explicit and len(e.author) >= 2:
            keys.add(e.author)
        weak = sorted((key for key in keys if key in content), key=lambda k: (-len(k), k))[:3]
        if weak:
            messages.append(f"{e.line} 机构名、著者、编号或题名候选待核　{'、'.join(weak)}　{e.text[:65]}")
        else:
            messages.append(f"{e.line} 书目未见正文引用　{e.text[:65]}")
    if not entries:
        messages.append("1 未找到参考文献条目")
    return len(entries), messages


def selftest():
    text = """据甲组（2020），另见（乙组，2021）、案例 AB-1234 和《方法概览》。
某研究中心提供资料。详见[6]。另有流程研究报告。
丙组（2024）尚待补录。
## 本章参考文献
[1] 甲组. 复核[J]. 2020.
[2] 乙组. 样本[J]. 2021.
[3] 案例 AB-1234
[4] 《方法概览》
[5] 某研究中心. 年报.
[6] 条目甲
[7] 丁组. 流程研究报告[J].
[8] 甲组. 旧作. 2018.
## 附录
[9] 不在表内"""
    count, msgs = audit(text)
    assert count == 8 and len(msgs) == 5, msgs
    assert sum("正文未入表" in x for x in msgs) == 2
    assert sum("候选待核" in x for x in msgs) == 2
    assert any("书目未见正文引用" in x and "旧作" in x for x in msgs)
    assert not audit("甲组（2020）\n## 参考文献\n1. 甲组. 题名. 2020.")[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="Markdown 文件或目录，可多选")
    parser.add_argument("--selftest", action="store_true", help="运行内置自测")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        print("自测通过")
        return
    paths = set()
    for arg in args.paths:
        path = Path(arg)
        if path.is_dir():
            paths.update(p for p in path.rglob("*") if p.is_file()
                         and p.suffix.lower() in {".md", ".markdown"})
        elif path.is_file():
            paths.add(path)
        else:
            parser.error(f"找不到输入 {arg}")
    if not paths:
        parser.error("请指定 Markdown 文件或含稿件的目录")
    for path in sorted(paths):
        try:
            count, messages = audit(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"## {path}（书目 {count} 条，待核 {len(messages)} 处）")
        for msg in messages:
            print(f"- {path}:{msg}")


if __name__ == "__main__":
    main()
