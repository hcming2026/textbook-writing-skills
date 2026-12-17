#!/usr/bin/env python3
"""只读检查表上图下、重复表号和半角问号。发现问题返回 1，输入错误返回 2。"""
import re
import sys

sys.dont_write_bytecode = True
from table_audit import parse, run


def issues(path, text, seen):
    lines, blocks, _ = parse(text)
    for b in blocks:
        side = "上" if b.kind == "表" else "下"
        if b.caption < 0:
            yield f"{path}:{b.start+1} 缺{b.kind}题，应在{b.kind}{side}"
            continue
        location = f"{path}:{b.caption+1}"
        if b.misplaced:
            yield f"{location} {b.kind}题在{b.kind}{'下' if side == '上' else '上'}，应在{b.kind}{side}"
        if b.kind == "表":
            key = b.number
            if key in seen:
                yield f"{location} 重复表号 表{key}，首次见 {seen[key]}"
            else:
                seen[key] = location
    for n, line in enumerate(lines, 1):
        line = re.sub(r"<[^>]*>", "", line)
        if "?" in line:
            yield f"{path}:{n} 半角问号 ×{line.count('?')}"


def report(paths):
    seen = {}
    count = 0
    for path in paths:
        for message in issues(path, path.read_text(encoding="utf-8-sig"), seen):
            print(message)
            count += 1
    print(f"共 {count} 处待核")
    return int(count > 0)


def selftest():
    tab = "|甲|乙|\n|---|---|\n|值|值|\n"
    cap = "**表 1.1.1 对照**\n"
    seen = {}
    good = cap + tab + "\n![流程](a.png?x)\n\n图 1-1 流程\n"
    assert not list(issues("甲", good, seen))
    bad = tab + "\n" + cap + "\n图 1-1 流程\n![](a.png)\n条件成立吗?"
    found = list(issues("乙", bad, seen))
    assert len(found) == 4
    for term in ("重复表号", "表题在表下", "图题在图上", "半角问号"):
        assert any(term in x for x in found)
    assert len(list(issues("丙", tab + "\n" + cap + tab, {}))) == 1


if __name__ == "__main__":
    raise SystemExit(run(__doc__, report, selftest))
