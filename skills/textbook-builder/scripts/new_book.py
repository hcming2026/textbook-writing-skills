#!/usr/bin/env python3
"""新建一本书的项目目录。

  python3 new_book.py 目标目录 --书名 书名 [--不建git]
  python3 new_book.py --selftest       在临时目录走一遍四关和检查，不导出成品
"""
import argparse, shutil, subprocess, sys, tempfile
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "assets/新书项目模板"


def create(dst, title, git=True):
    dst = Path(dst).expanduser().resolve()
    if dst.exists() and any(dst.iterdir()): sys.exit(f"{dst} 不是空目录，没有动它")
    shutil.copytree(TEMPLATE, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", ".build"))
    for name in ("book.toml", "README.md"):
        p = dst / name; t = p.read_text(encoding="utf-8")
        p.write_text(t.replace('"【待填】书名"', '"%s"' % title.replace('"', "”")).replace("《【待填】书名》", f"《{title}》"), encoding="utf-8")
    p = dst / "项目状态.md"; t = p.read_text(encoding="utf-8")
    p.write_text(t.replace("| 课程名 | 待填 |", f"| 课程名 | {title} |"), encoding="utf-8")
    (dst / "06_成品/预览").mkdir(parents=True, exist_ok=True)
    if git and shutil.which("git"): subprocess.run(["git", "init", "-q"], cwd=dst, check=True)
    return dst


def selftest():
    n = [0]
    with tempfile.TemporaryDirectory() as tmp:
        d = create(Path(tmp) / "书", "样例书", git=False)

        def go(*a, ok=True, has=""):
            r = subprocess.run([sys.executable, "tools/book.py", *a], cwd=d, capture_output=True, text=True); out = r.stdout + r.stderr
            assert (r.returncode == 0) == ok and has in out, f"book.py {' '.join(a)}\n期望{'成功' if ok else '拒绝'}，含“{has}”\n{out}"
            n[0] += 1

        def put(rel, fn): p = d / rel; p.write_text(fn(p.read_text(encoding="utf-8")), encoding="utf-8")
        sign = lambda g, c="通过", **k: go("sign", g, "--结论", c, "--签署人", "测试作者", "--原话", "测试用原话", **k)
        go("status", has="需求说明书")
        sign("需求", ok=False, has="【待填】")
        put("00_立项/需求说明书.md", lambda t: t.replace("【待填】", "")); sign("需求")
        sign("样章", ok=False, has="大纲")
        go("chapter", "2", ok=False, has="大纲")
        put("01_大纲/理论主线.md", lambda t: t.replace("【待填】", ""))
        put("01_大纲/全书大纲.md", lambda t: "# 第 1 章　信息的价值\n\n## 1.1　何时有用\n\n# 第 2 章　授权的边界\n\n## 2.1　谁来决定\n"); sign("大纲")
        go("chapter", "1", ok=False, has="样章是第 2 章")
        go("chapter", "2", has="ch02"); go("build", "--付印", ok=False, has="样章")
        body = ("# 第 2 章　授权的边界\n\n引入[1]。\n\n## 2.1　谁来决定\n\n表 2-1 比较两种办法，节省 40 元。<!-- N-002 -->\n\n**表 2-1　两种办法**\n\n| 办法 | 成本 |\n|---|---|\n| 甲 | 60 |\n\n"
                "## 本章小结\n\n完。\n\n## 参考文献\n\n[1] 某文献。\n")
        put("03_正文/ch02/正文.md", lambda t: body)
        put("02_台账/数值总表.csv", lambda t: t + "N-001,原成本,100,元,,2.1,,教学假设,\nN-002,节省,40,元,N-001*0.4,2.1,,教学假设,\n")
        put("04_教师用书/ch02.md", lambda t: t.replace("【待填】", ""))
        go("check", "--章", "2", has="0 处错")
        for a, b, w in (("节省 40", "节省 45", "没有这个数"), ("引入[1]", "引入[1，2]", "引了但没列"), ("表 2-1 比较", "下表比较", "没有提到"), ("\n\n## 2.1", "\n## 2.1", "缺空行"),
                        ("谁来决定\n", "谁决定\n", "与大纲不一致"), ("完。", "见评分细则。", "评分细则")):
            put("03_正文/ch02/正文.md", lambda t: body.replace(a, b, 1)); go("check", "--章", "2", ok=False, has=w)
        put("03_正文/ch02/正文.md", lambda t: body)
        put("02_台账/数值总表.csv", lambda t: t.replace("节省,40", "节省,41")); go("check", "--章", "2", ok=False, has="算得 40")
        put("02_台账/数值总表.csv", lambda t: t.replace("节省,41", "节省,40"))
        sign("样章", "退回"); sign("样章", "退回", has="重审理论主线"); go("status", has="停下修稿"); sign("样章"); go("chapter", "1", has="ch01")
        put("03_正文/ch02/正文.md", lambda t: t + "\n"); go("status", has="签后有改动")
        put("01_大纲/全书大纲.md", lambda t: t + "\n"); go("build", "--付印", ok=False, has="签后有改动")
    print(f"自测通过（{n[0]} 项）")


def main():
    if "--selftest" in sys.argv: return selftest()
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("目录"); a.add_argument("--书名", required=True); a.add_argument("--不建git", action="store_true")
    x = a.parse_args(); d = create(x.目录, x.书名, not x.不建git)
    print(f"已建《{x.书名}》：{d}\n下一步：填 00_立项/需求说明书.md 和 book.toml，再运行 python3 tools/book.py status")


if __name__ == "__main__":
    main()
