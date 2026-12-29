"""分片统计（阶段1 · 任务#4 验收）：三种策略全量跑 → 预览 jsonl + 统计报告。

用法：
    uv run python scripts/chunk_stats.py

产出：
    data/chunks_preview/{fixed,semantic,chapter}.jsonl   # #5 ingest 的输入预览
    docs/报告/chunking_report.md                          # 分片统计 + 卦例完整率

验收（任务表"分片统计"）：报告能回答——
1. 每策略分片数 / 字数分布；
2. 卦例完整率：chapter vs semantic vs fixed（假设预验：chapter 显著最高）；
3. fixed 切断卦例的直接证据。
"""
import json
import statistics
from pathlib import Path

from core.config import get_settings
from core.corpus.chunking import (
    MAX_CHARS,
    MIN_CHARS,
    ChapterChunker,
    FixedChunker,
    SemanticChunker,
    load_chapters,
)
from core.rag.embeddings import build_embedder

CLEAN = Path("docs/corpus/增删卜易.clean.txt")
TREE = Path("docs/corpus/增删卜易.structure.json")
OUT_DIR = Path("data/chunks_preview")
REPORT = Path("docs/报告/chunking_report.md")

# 卦例断语标记：起点之后应出现其一，才算"卦例与断法同片"
_VERDICT_MARKS = ("断曰", "余曰", "果于")


def case_integrity(chunks, chapters_info) -> tuple[float, int]:
    """卦例完整率 = (起点与其断语落在同一分片的卦例数) / 卦例总数。

    用 CorpusChunk.line_span（分片↔原文行的审计锚）定位包含每个卦例起点的
    分片；该片内起点之后出现断语标记 → 完整。fixed 切断时断语落在邻片 →
    不完整——这就是"固定窗口必切卦例"的量化证据。

    近似说明：个别卦例原文本身无断语（极少数），会保守地计为不完整；
    对三策略口径一致，不影响横向对比。
    """
    total = kept = 0
    for ch_info in chapters_info:
        for ln in ch_info.case_starts:
            total += 1
            holder = next((c for c in chunks if c.line_span and c.line_span[0] <= ln <= c.line_span[1]), None)
            if holder is None:
                continue  # 起点行被空片吞掉（不应发生；防御）
            # 片内起点之后是否还有断语
            piece_lines = holder.text.split("\n")
            start_idx = _locate_in_chunk(piece_lines, ln, ch_info)
            if start_idx is None:
                # 起点行文本对不上（罕见格式），退而检查全片
                start_idx = 0
            rest = "\n".join(piece_lines[start_idx:])
            if any(m in rest for m in _VERDICT_MARKS):
                kept += 1
    return (kept / total if total else 0.0), total


def _locate_in_chunk(piece_lines: list[str], ln: int, ch_info) -> int | None:
    """起点行（行号 ln）在分片文本中的下标：用原文该行内容匹配片内行。"""
    source_lines = Path(CLEAN).read_text(encoding="utf-8").split("\n")
    target = source_lines[ln - 1].strip()
    for i, piece in enumerate(piece_lines):
        if piece.strip() == target:
            return i
    return None


def main() -> None:
    lines = CLEAN.read_text(encoding="utf-8").split("\n")
    tree = json.loads(TREE.read_text(encoding="utf-8"))
    chapters_info = load_chapters(tree)

    settings = get_settings()
    embedder = build_embedder(settings)  # semantic 用（本地 bge，离线）

    strategies = [
        ("fixed", FixedChunker()),
        ("chapter", ChapterChunker()),
        ("semantic", SemanticChunker(embedder)),
    ]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows_stats = {}
    for name, chunker in strategies:
        chunks = chunker.chunk(lines, chapters_info)
        # jsonl 预览（#5 ingest 的输入）
        out = OUT_DIR / f"{name}.jsonl"
        with out.open("w", encoding="utf-8") as f:
            for c in chunks:
                payload = c.model_dump()
                payload["school"] = c.school.value
                payload["strategy"] = c.strategy.value
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        # 统计
        lens = [c.token_len for c in chunks]
        integrity, n_cases_total = case_integrity(chunks, chapters_info)
        rows_stats[name] = {
            "n": len(chunks),
            "len_min": min(lens),
            "len_median": int(statistics.median(lens)),
            "len_p90": sorted(lens)[int(len(lens) * 0.9)],
            "len_max": max(lens),
            "n_case": sum(1 for c in chunks if c.is_case),
            "n_annot": sum(1 for c in chunks if c.is_annotation),
            "over_limit": sum(1 for c in chunks if c.token_len > MAX_CHARS),
            "tiny": sum(1 for c in chunks if c.token_len < MIN_CHARS),
            "integrity": integrity,
        }
        print(
            f"{name:9s} 分片 {rows_stats[name]['n']:4d} | 中位 {rows_stats[name]['len_median']:3d} 字 | "
            f"超限 {rows_stats[name]['over_limit']:3d} | 碎片 {rows_stats[name]['tiny']:3d} | "
            f"卦例完整率 {integrity:.1%}（共 {n_cases_total} 卦例）"
        )

    # ---- 报告 ---------------------------------------------------------------
    md = ["# 分片统计报告（三种策略对比）\n"]
    md.append(f"- 语料：{CLEAN}（{len(lines)} 行）+ {TREE}（{len(chapters_info)} 章）")
    md.append(f"- 参数：MAX_CHARS={MAX_CHARS} / MIN_CHARS={MIN_CHARS} / fixed 目标 400 字重叠 60 字 / semantic 断点分位 P25\n")
    md.append("| 策略 | 分片数 | 字数 min/中位/P90/max | 卦例片 | 批注片 | 超限片 | 碎片 | 卦例完整率 |")
    md.append("|---|---|---|---|---|---|---|---|")
    for name, s in rows_stats.items():
        md.append(
            f"| {name} | {s['n']} | {s['len_min']}/{s['len_median']}/{s['len_p90']}/{s['len_max']} | "
            f"{s['n_case']} | {s['n_annot']} | {s['over_limit']} | {s['tiny']} | {s['integrity']:.1%} |"
        )
    md.append("")
    md.append("## 解读要点\n")
    best = max(rows_stats, key=lambda k: rows_stats[k]["integrity"])
    worst = min(rows_stats, key=lambda k: rows_stats[k]["integrity"])
    md.append(
        f"- 卦例完整率：**{best} 最高（{rows_stats[best]['integrity']:.1%}）**，"
        f"{worst} 最低（{rows_stats[worst]['integrity']:.1%}）——差值即'分片策略对卦例完整性的影响'的"
        f"首个量化证据；检索端收益留待 #7/#9 评估矩阵验证。"
    )
    md.append("- 卦例完整率口径：卦例起点与其断语（断曰/余曰/果于）落在同一分片；")
    md.append("  被切断的卦例在检索时'只见卦象不见断法'（或反之），引用出处的价值减半。")
    md.append("- 超限片 = 超 bge 512 token 截断线的分片（尾部内容不进向量）；碎片 = <100 字。")
    md.append(f"\n预览 jsonl：`{OUT_DIR}/{{fixed,semantic,chapter}}.jsonl`（#5 ingest 直接消费）")

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"✓ 已写出：{OUT_DIR}/*.jsonl / {REPORT}")


if __name__ == "__main__":
    main()
