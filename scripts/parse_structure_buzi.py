"""全量结构化：《卜筮正宗》clean.txt → 五大块目录树 + 审计报告。

用法：
    uv run python scripts/parse_structure_buzi.py
产出：
    docs/corpus/卜筮正宗.structure.json    目录树（分片/检索元数据消费）
    docs/报告/structure_report_卜筮正宗.md  覆盖率报告（人工核对）
"""

import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.corpus.structure_buzi import BuziStructureParser

SRC = Path("docs/corpus/卜筮正宗.clean.txt")
DST_JSON = Path("docs/corpus/卜筮正宗.structure.json")
DST_REPORT = Path("docs/报告/structure_report_卜筮正宗.md")


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    result = BuziStructureParser().parse(text)
    r = result.report

    if r.line_coverage < 0.9999:
        print(f"✗ 行归属率 {r.line_coverage:.4f} ≠ 100%（构造保证，偏差即 bug）")
        sys.exit(1)

    DST_JSON.write_text(
        json.dumps(
            {"blocks": [asdict(b) for b in result.blocks], "sections": [asdict(s) for s in result.sections]},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    DST_REPORT.parent.mkdir(parents=True, exist_ok=True)
    with DST_REPORT.open("w", encoding="utf-8") as f:
        f.write("# 《卜筮正宗》结构解析报告（2026-12-30）\n\n")
        f.write(f"- 节总数：{r.n_sections}；行归属率：{r.line_coverage:.4f}\n")
        f.write(f"- 分块：{r.per_block}\n")
        f.write(f"- 十八论编号缺口：{'、'.join(r.numbering_gaps) or '无'}\n")
        f.write(f"- 同号标题：{ {k: v for k, v in r.numbering_dups.items()} }\n")
        f.write(f"- 黄金策重复组：{len(r.dup_pairs)} 组\n")
        f.write(f"- 表格式卦例起点：{r.n_cases} 个\n\n")
        f.write("## 分块明细\n\n")
        for blk in result.blocks:
            f.write(f"### {blk.name}（L{blk.start_line}~L{blk.end_line}，{len(blk.sections)} 节）\n")
            for sec in blk.sections[:60]:
                dup = f" ←dup组「{sec.dup_group}」" if sec.dup_group else ""
                f.write(f"- L{sec.start_line}: {sec.title[:40]}{dup}\n")
            if len(blk.sections) > 60:
                f.write(f"- …（其余 {len(blk.sections) - 60} 节见 structure.json）\n")
            f.write("\n")
        f.write("## 重复组对照\n\n")
        for gname, a, b in r.dup_pairs:
            f.write(f"- {gname}: L{a} / L{b}\n")
        f.write("\n## 疑似未识别标题（cross_refs，人工核对）\n\n")
        for no, s in r.cross_refs[:30]:
            f.write(f"- L{no}: {s}\n")

    print(f"结构化完成：节 {r.n_sections}，归属率 {r.line_coverage:.4f}")
    print(f"分块: {r.per_block}")
    print(f"十八论缺口: {'、'.join(r.numbering_gaps)}")
    print(f"同号: { {k: v for k, v in r.numbering_dups.items()} }")
    print(f"重复组: {len(r.dup_pairs)}；卦例起点: {r.n_cases}")


if __name__ == "__main__":
    main()
