#!/usr/bin/env python3
"""列出 Markdown 管线表。行数只计数据行，引用在本次输入的正文中合计。"""
import argparse
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re

NUMBER = r"\d+(?:[.．\-－–—]\d+)*(?!\d|[.．\-－–—]\d)"
CAP = re.compile(r"^(表|图)[ \t　]*(" + NUMBER + r")(?=$|[\s:：、])")
REF = re.compile(r"表[ \t　]*(" + NUMBER + r")")
IMAGE = re.compile(r"^(?:!\[.*?\](?:\(.*\)|\[.*?\])|<img\b.*?>)$", re.I)


def files_from(args):
    paths = set()
    for arg in args:
        p = Path(arg)
        if p.is_dir():
            paths.update(x for x in p.rglob("*") if x.is_file()
                         and x.suffix.lower() in {".md", ".markdown"})
        elif p.is_file():
            paths.add(p)
        else:
            raise ValueError(f"找不到输入 {p}")
    if not paths:
        raise ValueError("请指定 Markdown 文件或含稿件的目录")
    return sorted(paths)


def visible(text):
    """保留行号，忽略代码围栏、行内代码和链接地址。"""
    fence = ""
    for line in text.splitlines():
        line = line.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{%d,}" % len(fence), line):
                fence = ""
            yield ""
            continue
        mark = re.match(r"`{3,}|~{3,}", line)
        if mark:
            fence = mark[0]
            yield ""
            continue
        line = re.sub(r"`[^`]*`", "…", line)
        line = re.sub(r"\]\([^)]*\)", "]()", line)
        yield re.sub(r"https?://[^\s，。！？]+", "", line)


def cells(line):
    if not re.search(r"(?<!\\)\|", line):
        return []
    line = re.sub(r"(?<!\\)\|$", "", line[1:] if line.startswith("|") else line)
    return [x.strip() for x in re.split(r"(?<!\\)\|", line)]


@dataclass
class Block:
    kind: str
    start: int
    end: int  # 不含
    columns: int = 0
    caption: int = -1
    number: str = ""
    misplaced: bool = False


def normalize(number):
    return re.sub("[－–—]", "-", number).replace("．", ".")


def parse(text):
    lines = list(visible(text))
    blocks = []
    occupied = set()
    i = 0
    while i < len(lines):
        header = cells(lines[i])
        if header and i + 1 < len(lines):
            sep = cells(lines[i + 1])
            if len(sep) == len(header) and all(re.fullmatch(r":?-+:?", s) for s in sep):
                end = i + 2
                while end < len(lines) and cells(lines[end]):
                    end += 1
                blocks.append(Block("表", i, end, len(header)))
                occupied.update(range(i, end))
                i = end
                continue
        if IMAGE.fullmatch(lines[i]):
            blocks.append(Block("图", i, i + 1))
            occupied.add(i)
        i += 1

    # 先认领正确一侧，再找反放的题注，避免把下一张表的题名算给上一张。
    for wrong in (False, True):
        for block in blocks:
            if block.caption >= 0:
                continue
            above = (block.kind == "表") != wrong
            j = block.start - 1 if above else block.end
            while 0 <= j < len(lines) and not lines[j]:
                j += -1 if above else 1
            if not 0 <= j < len(lines) or j in occupied:
                continue
            title = re.sub(r"[*_]", "", lines[j]).lstrip("# ")
            match = CAP.match(title)
            if match and match[1] == block.kind and not title.endswith(("。", "！", "？")):
                block.caption, block.number, block.misplaced = j, normalize(match[2]), wrong
                occupied.add(j)
    refs = Counter(normalize(num) for n, line in enumerate(lines) if n not in occupied
                   for num in REF.findall(line))
    return lines, blocks, refs


def report(paths):
    refs = Counter()
    tables = []
    for p in paths:
        _, blocks, counts = parse(p.read_text(encoding="utf-8-sig"))
        refs.update(counts)
        tables.extend((p, b) for b in blocks if b.kind == "表")
    print(f"# 表格审计清单（共 {len(tables)} 张）\n")
    print("|文件|行号|数据行|列数|表号|正文引用次数|处理码|理由|")
    print("|---|---:|---:|---:|---|---:|---|---|")
    for path, b in tables:
        name = str(path).replace("|", r"\|")
        label = "表 " + b.number if b.number else "无表号"
        print(f"|{name}|{b.start+1}|{b.end-b.start-2}|{b.columns}|{label}|{refs[b.number]}|||")


def selftest():
    text = ("见表1-1、表 1-10。再看表 1-1。\n**表 1-1　对照**\n\n"
            "|甲|乙|\n|:-|-:|\n|甲\\|乙|表1-1|\n\n"
            "甲|乙\n---|---\n值|值\n值|值\n```\n表1-1\n```")
    _, blocks, refs = parse(text)
    assert [(b.number, b.end-b.start-2, b.columns) for b in blocks] == [
        ("1-1", 1, 2), ("", 2, 2)]
    assert refs == {"1-1": 2, "1-10": 1}


def run(description, action, test):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("paths", nargs="*", help="Markdown 文件或目录，可多选，递归读取目录")
    parser.add_argument("--selftest", action="store_true", help="运行内置自测")
    args = parser.parse_args()
    if args.selftest:
        test()
        print("自测通过")
        return 0
    try:
        return action(files_from(args.paths))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(run(__doc__, report, selftest))
