# v1.9.0　新书项目模板

2026-12-27　10 个 skill，102 条规则，规则数不变。

## 一、有什么

一条命令生成一本书的项目目录：

```bash
python3 skills/textbook-builder/scripts/new_book.py 目标目录 --书名 书名
```

- 书名、署名、篇章、开本写在 `book.toml`，换书不改脚本。
- 带需求说明书、理论主线与六问自查、大纲、四本台账、章模板和五条提示词。
- 需求、大纲、样章、付印四关由作者签，工具核对，没签走不下去。
- `check` 查标题、台账、算式、图表、文献和制作用语。`build` 导出 PDF 与 Word，自动编目录和页码，再从成品反查。

细节与踩过的坑见 [CHANGELOG](../CHANGELOG.md)。

## 二、环境

macOS，Python 3.11 以上，pandoc，Google Chrome，`swiftc`。有 LibreOffice 才能核 Word 页码。

## 三、没有验证的

用一本已完成的书和一本两章样例跑通了导出，还没有一本新书从立项起照它写到付印。只在 macOS 上试过。

## 四、校验

一致性检查 0 ERROR、0 WARN，触发测试通过，`new_book.py --selftest` 24 项通过。

- [textbook-skills-v1.9.0.zip](textbook-skills-v1.9.0.zip) 共 130 个文件，640506 字节。
- SHA-256 `7441aabade0214e049d3c68973df80c69cfc842b3dffc721dd5d05c65f9e29ef`。
