"""全量章节解析：清洗后正文 → 目录树 JSON + 覆盖率报告（阶段1 · 任务#2）。

用法：
    uv run python scripts/parse_structure.py

产出（默认）：
    docs/corpus/增删卜易.structure.json   目录树（#4 chunking 的直接输入）
    docs/报告/structure_report.md        覆盖率报告（人工对照原书目录核对）

验收硬指标（不满足即非零退出）：
- 行归属率 = 100%（任何行无归属即结构 bug，绝不允许带病进入下游）
- 至少识别 100 个章（原书约 130 编号，考虑缺口与变体后的下限）
- 卷数 = 4（卷之一~卷之四）
"""
import json
from pathlib import Path

from core.corpus.structure import StructureParser

SRC = Path("docs/corpus/增删卜易.clean.txt")
DST = Path("docs/corpus/增删卜易.structure.json")
REPORT = Path("docs/报告/structure_report.md")


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    result = StructureParser().parse(text)
    r = result.report

    problems = []
    if r.line_coverage != 1.0:
        problems.append(f"行归属率 {r.line_coverage:.4f} ≠ 1.0（存在无归属行！）")
    if r.n_chapters < 100:
        problems.append(f"识别章数 {r.n_chapters} < 100 下限")
    juans = [v.juan for v in result.volumes]
    if len(juans) != 4:
        problems.append(f"卷数 {len(juans)} ≠ 4：{juans}")

    # ---- 目录树 JSON（#4 直接消费的行号契约）--------------------------------
    DST.parent.mkdir(parents=True, exist_ok=True)
    tree = {
        "book": "增删卜易",
        "n_lines": len(text.split("\n")),
        "volumes": [
            {
                "juan": v.juan,
                "start_line": v.start_line,
                "end_line": v.end_line,
                "chapters": [
                    {
                        "order": c.order,
                        "title": c.title,  # 完整标题行，引用出处用它
                        "display_no": c.display_no,  # 原文编号（"又十五"/"一百二"，忠实不改写）
                        "base_no": c.base_no,
                        "start_line": c.start_line,
                        "end_line": c.end_line,
                        "case_starts": c.case_starts,
                    }
                    for c in v.chapters
                ],
            }
            for v in result.volumes
        ],
    }
    DST.write_text(json.dumps(tree, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 覆盖率报告 ---------------------------------------------------------
    rows = []
    rows.append(f"# 章节解析报告：{SRC.name}\n")
    rows.append(f"- 识别 {r.n_chapters} 章 / {len(result.volumes)} 卷 / 卦例标记 {r.n_cases} 个")
    rows.append(f"- 行归属率 **{r.line_coverage:.4f}**（构造保证=1.0）")
    base_nos = sorted({c.base_no for c in result.chapters if c.base_no > 0})
    rows.append(f"- 编号范围 1~{max(base_nos)}，识别到 {len(base_nos)} 个基准号\n")

    rows.append("## 编号缺口（目录有/正文未见，人工对照原书裁决）\n")
    if r.numbering_gaps:
        rows.append("> 注意：不假设连续性（P-004 教训）。缺口可能是标题行格式变体未覆盖、\n"
                    "> 也可能是原书目录自身与正文不同步。逐个对照原文行确认。\n")
        for g in r.numbering_gaps:
            near = [c for c in result.chapters if abs(c.base_no - g) == 1]
            rows.append(f"- **{g}**（邻章：{'; '.join(c.title for c in near) or '无'}）")
    else:
        rows.append("- 无缺口")
    rows.append("")

    rows.append("## 同号复用（原书'又N'体例属正常，列出供核对）\n")
    for no, titles in sorted(r.numbering_dups.items()):
        rows.append(f"- {no}：{'；'.join(titles)}")
    rows.append("")

    rows.append("## 变体标题（图/又/缺第/书名号/零/长逗号）\n")
    # 真变体：编号含"又"或"零"、图类、书名号、缺"第"、含逗号——
    # 标准"XX章第N"不计（此前把标准章都算进去了，统计口径修正）
    real_variants = [
        (line_no, title)
        for line_no, title in r.variants
        if "又" in title or "零" in title or "图" in title or "《" in title or "，" in title or "章第" not in title
    ]
    for line_no, title in real_variants:
        rows.append(f"- L{line_no}: {title}")
    rows.append(f"- （共 {len(real_variants)} 个真变体）")
    rows.append("")

    rows.append("## 疑似标题未识别（宁少勿多的排除项，人工确认）\n")
    if r.cross_refs:
        for line_no, text_line in r.cross_refs:
            rows.append(f"- L{line_no}: {text_line}")
    else:
        rows.append("- 无")
    rows.append("")

    rows.append("## 卦例抽样（30 个随机起点，人工核对是否为真卦例）\n")
    import random

    all_cases = [(c.title, ln) for c in result.chapters for ln in c.case_starts]
    rng = random.Random(20261226)  # 固定种子可复现
    sample = rng.sample(all_cases, min(30, len(all_cases)))
    source_lines = text.split("\n")
    for title, ln in sample:
        snippet = source_lines[ln - 1][:60]
        rows.append(f"- L{ln}（{title}）：{snippet}")
    rows.append("")

    # 每章明细（审计用：行区间+卦例数）
    rows.append("## 章明细（全 {n} 章）\n".format(n=r.n_chapters))
    rows.append("| order | 卷 | 标题 | 行区间 | 卦例数 |")
    rows.append("|---|---|---|---|---|")
    for c in result.chapters:
        rows.append(f"| {c.order} | {c.juan} | {c.title} | {c.start_line}-{c.end_line} | {len(c.case_starts)} |")
    rows.append("")

    if problems:
        rows.append("## ✗ 验收问题\n")
        rows.extend(f"- {p}" for p in problems)

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(rows) + "\n", encoding="utf-8")

    # ---- 摘要 ---------------------------------------------------------------
    print(f"识别 {r.n_chapters} 章 / {len(result.volumes)} 卷 / 卦例 {r.n_cases} 个 / 行归属率 {r.line_coverage:.4f}")
    print(f"编号缺口 {len(r.numbering_gaps)} 个 / 同号复用 {len(r.numbering_dups)} 组 / 变体 {len(r.variants)} 个 / 疑似未识别 {len(r.cross_refs)} 条")
    if problems:
        print("✗ 验收未通过：")
        for p in problems:
            print("  -", p)
        raise SystemExit(1)
    print(f"✓ 已写出：{DST} / {REPORT}")


if __name__ == "__main__":
    main()
