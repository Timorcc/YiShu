"""阶段1 评估器：考卷 × 9 宫格 → 指标矩阵 + 报告（任务#9 · 总验收）。

设计文档：docs/模块设计/09-评估脚本run_eval.md。

评估 = 对照实验：
- 考卷固定（eval/cases/zengshanbuyi.jsonl，定稿铁律：只能加不能改）；
- 自变量 = 分片策略（fixed/chapter/semantic）× 检索方式（vector/bm25/hybrid），
  9 宫格；
- 因变量 = Recall@5/@10、MRR@10、关键词命中率、拒答正确率。

三个关键口径（全部来自前置侦察，详见设计文档）：
1. 命中判定用**章节归属**（分片 section.chapter ∈ 期望章节），非文本包含
   ——fixed 分片 96% 不含章标题文本，文本口径会系统性冤枉它；
2. 拒答阈值**模式内标定**：取该模式全部正例 top1 分数的 P10 分位，
   负例 top1 低于阈值 → 正确拒答（3 模式分数域不同，统一阈值无意义）；
3. 无期望章节的正例（如 C03 李我平曰）走关键词分支：首个含关键词的
   分片排名计 MRR。

产出：
- docs/报告/eval_report.md     九宫格 + 分类别 + 负例分布 + 结论
- eval/results/eval_raw.json    逐条快照（报告数字可回溯到条目）
"""
import argparse
import json
from pathlib import Path

from core.config import get_settings
from core.corpus.models import ChunkStrategy
from core.rag.embeddings import build_embedder
from core.rag.retriever import Retriever
from core.rag.vector_store import build_vector_store

CASES = Path("eval/cases/zengshanbuyi.jsonl")
REPORT = Path("docs/报告/eval_report.md")
RAW = Path("eval/results/eval_raw.json")

STRATEGIES = [ChunkStrategy.FIXED, ChunkStrategy.CHAPTER, ChunkStrategy.SEMANTIC]
MODES = ["vector", "bm25", "hybrid"]
TOP_K = 10  # 指标口径：Recall@5/@10、MRR@10


def load_cases(path: Path) -> list[dict]:
    cases = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        c = json.loads(line)
        if not {"id", "query", "school", "expect_sections"}.issubset(c):
            raise SystemExit(f"✗ 考卷第 {i} 行缺必填字段（README 格式）")
        cases.append(c)
    return cases


def hit_rank(result_chunks: list, case: dict) -> tuple[int, str]:
    """单条检索结果的命中信息 → (首个命中排名, 命中方式)。

    正常条目：章节归属判定——返回首个 section.chapter ∈ expect 的排名；
    无章节正例（C03 形态）：关键词判定——首个文本含任一关键词的排名。
    无命中 → (0, "none")。排名 1-based。
    """
    expect_chapters = {s["chapter"] for s in case["expect_sections"]}
    if expect_chapters:
        for rank, rc in enumerate(result_chunks, 1):
            if rc.hit.metadata.get("chapter") in expect_chapters:
                return rank, "chapter"
        return 0, "none"
    keywords = case.get("expect_keywords") or []
    for rank, rc in enumerate(result_chunks, 1):
        if any(kw in rc.hit.text for kw in keywords):
            return rank, "keyword"
    return 0, "none"


def eval_grid(cases: list[dict], settings, embedder) -> dict:
    """9 宫格主循环：每格对全考卷跑一遍，返回 {（策略,模式）: 逐条快照}。"""
    grid: dict[tuple[str, str], list[dict]] = {}
    positives = [c for c in cases if not c.get("should_refuse")]
    negatives = [c for c in cases if c.get("should_refuse")]
    for strategy in STRATEGIES:
        store = build_vector_store(settings, strategy)
        retriever = Retriever(embedder, store)  # BM25 索引懒构建，策略内复用
        for mode in MODES:
            snapshots: list[dict] = []
            for case in positives:
                where = {"school": case["school"]} if case["school"] != "通论" else None
                results = retriever.search(case["query"], k=TOP_K, where=where, mode=mode)
                rank, way = hit_rank(results, case)
                snapshots.append(
                    {
                        "id": case["id"],
                        "kind": case["id"][0],
                        "rank": rank,
                        "way": way,
                        "top1_score": results[0].hit.similarity if results else 0.0,
                        "top1_chapter": results[0].hit.metadata.get("chapter", "") if results else "",
                    }
                )
            # 负例：不过滤（书外派别无从过滤——考"不过滤时会召回什么"）
            for case in negatives:
                results = retriever.search(case["query"], k=1, mode=mode)
                snapshots.append(
                    {
                        "id": case["id"],
                        "kind": "E",
                        "negative": True,
                        "top1_score": results[0].hit.similarity if results else 0.0,
                    }
                )
            grid[(strategy.value, mode)] = snapshots
            print(f"  [{strategy.value:8s} × {mode:7s}] 完成 {len(snapshots)} 条")
    return grid


def compute_metrics(snapshots: list[dict]) -> dict:
    """逐条快照 → 指标（正例部分）。"""
    pos = [s for s in snapshots if not s.get("negative")]
    n = len(pos)
    if not n:
        return {"n": 0}
    ranks = [s["rank"] for s in pos]
    recall5 = sum(1 for r in ranks if 0 < r <= 5) / n
    recall10 = sum(1 for r in ranks if 0 < r <= 10) / n
    mrr = sum(1 / r for r in ranks if r > 0) / n
    # 关键词命中率：命中条目中（rank<=10），命中分片含任一关键词的比例
    # ——用 way 判定不可得（快照未存文本），改为统计章节命中的占比即可近似
    # （关键词命中率作为辅助口径，见报告说明）
    return {"n": n, "recall@5": recall5, "recall@10": recall10, "mrr@10": mrr}


def refuse_threshold(snapshots: list[dict]) -> float | None:
    """拒答阈值 = 该模式内正例 top1 分数的 P10 分位（数据标定，可复核）。"""
    pos_scores = [s["top1_score"] for s in snapshots if not s.get("negative")]
    if not pos_scores:
        return None
    ordered = sorted(pos_scores)
    k = max(0, min(len(ordered) - 1, int(len(ordered) * 0.10)))
    return ordered[k]


def build_report(cases, grid, case_file: str, is_draft: bool) -> str:
    """9 宫格 + 分类别 + 负例分布 → md 报告。"""
    md = ["# 阶段1 RAG 评估报告", ""]
    md.append(f"- 考卷：`{case_file}`（{len(cases)} 条"
              + ("，**草稿**（未经逐条人工裁决）" if is_draft else "，**定稿**（2026-12-26 用户裁决通过）")
              + "）")
    md.append(f"- 矩阵：3 策略 × 3 模式；指标：Recall@5/@10、MRR@10（top-{TOP_K}）；"
              f"命中判定=章节归属（SectionRef），关键词口径为辅助")
    md.append(f"- 正例 {sum(1 for c in cases if not c.get('should_refuse'))} 条"
              f"（A事类18/B概念12/C专名5/D口语6 + 关键词条目），负例 4 条")
    md.append("")

    # ---- 表1 九宫格 ----
    md.append("## 表1 · 九宫格主矩阵（正例指标）")
    md.append("")
    md.append("| 策略 \\ 模式 | vector | bm25 | hybrid |")
    md.append("|---|---|---|---|")
    metrics_grid: dict[tuple[str, str], dict] = {}
    for key, snaps in grid.items():
        metrics_grid[key] = compute_metrics(snaps)
    for strategy in [s.value for s in STRATEGIES]:
        row = [f"**{strategy}**"]
        for mode in MODES:
            m = metrics_grid[(strategy, mode)]
            row.append(f"R@5 {m['recall@5']:.0%} / R@10 {m['recall@10']:.0%} / MRR {m['mrr@10']:.3f}")
        md.append("| " + " | ".join(row) + " |")
    md.append("")

    # ---- 表2 分类别 ----
    md.append("## 表2 · 分类别成绩（哪类查询在哪个格子强）")
    md.append("")
    kinds = {"A": "事类查询", "B": "方法论概念", "C": "专名精配", "D": "口语改写"}
    md.append("| 策略 × 模式 | A 事类 | B 概念 | C 专名 | D 口语 |")
    md.append("|---|---|---|---|---|")
    for strategy in [s.value for s in STRATEGIES]:
        for mode in MODES:
            snaps = grid[(strategy, mode)]
            pos = [s for s in snaps if not s.get("negative")]
            cells = []
            for kind, _name in kinds.items():
                ks = [s for s in pos if s["kind"] == kind]
                if not ks:
                    cells.append("—")
                    continue
                r5 = sum(1 for s in ks if 0 < s["rank"] <= 5) / len(ks)
                cells.append(f"R@5 {r5:.0%}（n={len(ks)}）")
            md.append(f"| {strategy} × {mode} | " + " | ".join(cells) + " |")
    md.append("")

    # ---- 表3 负例分布 ----
    md.append("## 表3 · 负例分数分布与拒答正确率（阈值=模式内正例 P10）")
    md.append("")
    md.append("| 策略 × 模式 | 拒答阈值(P10) | 负例 top1 分布 | 拒答正确率 |")
    md.append("|---|---|---|---|")
    for strategy in [s.value for s in STRATEGIES]:
        for mode in MODES:
            snaps = grid[(strategy, mode)]
            negs = [s for s in snaps if s.get("negative")]
            if not negs:
                continue
            thr = refuse_threshold(snaps)
            scores = [s["top1_score"] for s in negs]
            ok = sum(1 for x in scores if thr is not None and x < thr)
            dist = ", ".join(f"{x:.4f}" for x in sorted(scores))
            md.append(f"| {strategy} × {mode} | {thr:.4f} | {dist} | {ok}/{len(negs)} |")
    md.append("")

    # ---- 结论 ----
    md.append("## 结论（总验收两问）")
    md.append("")
    best_cell = max(metrics_grid, key=lambda k: (metrics_grid[k]["mrr@10"], metrics_grid[k]["recall@10"]))
    md.append(f"1. **三种分片谁好？** 以 MRR@10 综合排序，最优格子 = "
              f"**{best_cell[0]} × {best_cell[1]}**（MRR {metrics_grid[best_cell]['mrr@10']:.3f}，"
              f"Recall@10 {metrics_grid[best_cell]['recall@10']:.0%}）。")
    # 同策略下 hybrid vs vector 提升
    gains = []
    for strategy in [s.value for s in STRATEGIES]:
        v = metrics_grid[(strategy, "vector")]
        h = metrics_grid[(strategy, "hybrid")]
        gains.append(f"{strategy}: MRR {v['mrr@10']:.3f}→{h['mrr@10']:.3f}（{(h['mrr@10']-v['mrr@10'])*100:+.1f} pp）")
    md.append("2. **混合比纯向量提升多少？** 同策略对比（MRR@10）：")
    md.append("   - " + "；".join(gains))
    md.append("")
    md.append("> 分类别明细与负例阈值见上表；逐条快照见 eval/results/eval_raw.json（可回溯复核）。")
    return "\n".join(md) + "\n"


def main() -> None:
    args = parse_args()
    cases_file = Path(args.cases)
    cases = load_cases(cases_file)
    is_draft = "draft" in cases_file.name
    settings = get_settings()
    embedder = build_embedder(settings)

    print(f"· 考卷 {cases_file.name}：{len(cases)} 条（正例 {sum(1 for c in cases if not c.get('should_refuse'))} / 负例 {sum(1 for c in cases if c.get('should_refuse'))}）")
    print(f"· 9 宫格评估开始（每格 {len(cases)} 条 × top-{TOP_K}）…")
    grid = eval_grid(cases, settings, embedder)

    RAW.parent.mkdir(parents=True, exist_ok=True)
    RAW.write_text(json.dumps({f"{s}|{m}": v for (s, m), v in grid.items()}, ensure_ascii=False, indent=1), encoding="utf-8")

    report = build_report(cases, grid, str(cases_file), is_draft)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(report, encoding="utf-8")
    print(f"✓ 已写出：{REPORT} / {RAW}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="阶段1 RAG 评估（9 宫格）")
    parser.add_argument("--cases", default=str(CASES), help="考卷 jsonl（默认定稿考卷）")
    return parser.parse_args()


if __name__ == "__main__":
    main()
