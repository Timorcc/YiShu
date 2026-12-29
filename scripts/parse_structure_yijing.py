"""全量结构化：《易经》clean.txt → 卦节目录树 + 审计报告。

用法：
    uv run python scripts/parse_structure_yijing.py
产出：
    docs/corpus/易经.structure.json
    docs/报告/structure_report_易经.md
"""

import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.corpus.structure_yijing import YijingStructureParser

SRC = Path("docs/corpus/易经.clean.txt")
DST_JSON = Path("docs/corpus/易经.structure.json")
DST_REPORT = Path("docs/报告/structure_report_易经.md")


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    result = YijingStructureParser().parse(text)
    r = result.report
    fails = []
    if r.line_coverage < 0.9999:
        fails.append(f"行归属率 {r.line_coverage:.4f} ≠ 100%")
    if r.n_gua != 64:
        fails.append(f"卦数 {r.n_gua} ≠ 64")
    if r.n_yao_titles != 386:
        fails.append(f"爻题 {r.n_yao_titles} ≠ 386（384 爻+用九用六）")
    if r.n_tuan != 64:
        fails.append(f"彖曰 {r.n_tuan} ≠ 64")
    if r.n_daxiang != 64:
        fails.append(f"大象（宽主语）{r.n_daxiang} ≠ 64，缺：{r.missing_daxiang}")
    if r.n_wenyan != 2:
        fails.append(f"文言曰 {r.n_wenyan} ≠ 2")
    if r.odd_gua:
        fails.append(f"爻题数异常卦：{r.odd_gua}")

    DST_JSON.write_text(
        json.dumps([asdict(s) for s in result.sections], ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    DST_REPORT.parent.mkdir(parents=True, exist_ok=True)
    with DST_REPORT.open("w", encoding="utf-8") as f:
        f.write("# 《易经》结构解析报告（2026-12-30）\n\n")
        f.write(f"- 节总数：{r.n_sections}（卦 {r.n_gua} + 序卦 + 杂卦）；行归属率 {r.line_coverage:.4f}\n")
        f.write(f"- 爻题 {r.n_yao_titles}（384+用九用六）；彖 {r.n_tuan}；大象宽主语 {r.n_daxiang}；文言 {r.n_wenyan}\n")
        wenyan_gua = [s.gua_name for s in result.sections if s.has_wenyan]
        f.write(f"- 文言归属：{wenyan_gua}（应乾坤）\n")
        f.write(f"- 爻题数异常卦：{r.odd_gua or '无'}\n\n")
        f.write("## 卦节明细\n\n")
        for s in result.sections:
            if s.kind != "gua":
                f.write(f"### {s.title}（L{s.start_line}~L{s.end_line}）\n\n")
                continue
            extra = []
            if s.n_yao not in (6, 7):  # 普通卦 6 爻；乾坤 7（六爻+用九/用六）
                extra.append(f"爻题{s.n_yao}!")
            f.write(
                f"- 第{s.display_no}卦 {s.gua_name}：L{s.start_line}~L{s.end_line}"
                f"（{s.end_line - s.start_line + 1} 行，爻{s.n_yao}"
                f"{'，彖' if s.has_tuan else '，缺彖!'}{'，大象' if s.has_daxiang else '，缺大象!'}"
                f"{'，文言' if s.has_wenyan else ''}{'，'.join(extra)}）\n"
            )

    if fails:
        print("✗ 守恒校验失败：")
        for x in fails:
            print(f"  - {x}")
        sys.exit(1)
    print(f"结构化完成：节 {r.n_sections}，归属率 {r.line_coverage:.4f}")
    print(f"卦 {r.n_gua} | 爻题 {r.n_yao_titles} | 彖 {r.n_tuan} | 大象 {r.n_daxiang} | 文言 {r.n_wenyan}（{wenyan_gua}）")
    print("守恒校验：全部通过")


if __name__ == "__main__":
    main()
