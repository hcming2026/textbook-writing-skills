# v1.7.0　两本 MBA 教材实战复盘

2026-12-16　10 个 skill，94 条规则。新增的 17 条均为经验规则。出处和被推翻的做法见[阶段 7 实战复盘](../docs/阶段7-两本MBA教材实战复盘.md)。

## 一、这一版改了什么

- 写作前先建事实台账、冻结数值总表。派单新算出的数也要先登记。要旨逐目写明须讲透的理论。
- 总控可选多模型协作。先做样章，作者确认后推开。Q0—Q4 分别验要旨、机检、独立审校、单章终审和全书交付。运行期间不提交。越界或中断按快照处理。
- YY-40 至 YY-48 处理章节制可读性。节首两句讲清问题和结论。补回因果，保留理论和适用条件。压缩后缺字，列有依据的补写位置。
- TY-21 至 TY-25 按读者任务选图、表或文字。逐表给处理码。先审图意，再看拼图总览和原图。表题在上，图题在下。
- SJ-X6 至 SJ-X8 明确审校只提意见。单课仍用五维加权。整章另看理论深度、案例与数据，七维各须达到 4 分。改写后查口径、逻辑和读者视角。

## 二、怎样使用

解压后将包内 `skills/` 下各 skill 目录安装到客户端扫描目录。同名目录整份更新，保留 `scripts/` 与 `references/`。旧用户也要更新规则副本。规范母本、复盘和工具分别在 `规范库/`、`docs/`、`tools/`。

在解压目录运行，输入可换成多个 Markdown 文件或目录。

```bash
python3 skills/textbook-formatter/scripts/table_audit.py 正文/ > 表格审计.md
python3 skills/textbook-formatter/scripts/caption_check.py 正文/
python3 skills/textbook-reviewer/scripts/ref_audit.py 正文/
```

三项检查均只读。表格按数据行计，跨文件累计正文引用。题注须独立成行，检查对象为 Markdown 管线表与独立成行的图片。发现题注问题时返回 1。文献按篇复核，机构名和题名相近只列候选。报告中的疑点需人工回查原文。

## 三、复验与打包

```bash
python3 skills/textbook-formatter/scripts/table_audit.py --selftest
python3 skills/textbook-formatter/scripts/caption_check.py --selftest
python3 skills/textbook-reviewer/scripts/ref_audit.py --selftest
python3 tools/consistency_check.py
python3 tools/trigger_test.py
python3 tools/pack.py 1.7.0
```

三个自测均通过。一致性检查 0 ERROR、0 WARN。10 个 skill 共 211 条关键词用例，漏触发 0，误触发风险 0。打包自检通过，密封件与版权图书均未入包。

- [textbook-skills-v1.7.0.zip](textbook-skills-v1.7.0.zip) 共 100 个文件，571,108 字节。
- skills 65，docs 24，规范库 5，tools 3，meta 3。
- SHA-256 `678af6a2039d832780572f51f58487d08f40928f942ce43f0f976090fea5288b`。
