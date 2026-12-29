"""检索 demo CLI：查询 → 三策略并排（或单库）top-k 带出处（阶段1 · 任务#6）。

用法：
    uv run python scripts/search.py 财爻持世，求财易得否
    uv run python scripts/search.py 用神两现取何为用 --k 5 --strategy chapter
    uv run python scripts/search.py 求财章卦例 --category 求财 --is-case
    uv run python scripts/search.py 伏藏之财 --juan 卷之四

三库并查是默认视角（分片策略对比实验台）；--strategy 切单库。
"""
import argparse

from core.config import get_settings
from core.corpus.models import ChunkStrategy
from core.rag.embeddings import build_embedder
from core.rag.retriever import Retriever
from core.rag.vector_store import build_vector_store

STRATEGIES = [ChunkStrategy.FIXED, ChunkStrategy.CHAPTER, ChunkStrategy.SEMANTIC]


def build_where(args) -> dict | None:
    """CLI 过滤参数 → Chroma where（元数据是阶段1 埋的线，这里收线）。"""
    where: dict = {}
    if args.category:
        where["category"] = args.category
    if args.is_case:
        where["is_case"] = True
    if args.juan:
        where["juan"] = args.juan
    return where or None


def run_query(query: str, k: int, where: dict | None, strategy: ChunkStrategy | None, mode: str, settings, embedder) -> None:
    strategies = [strategy] if strategy else STRATEGIES
    label = f"过滤 {where}" if where else "无过滤"
    print(f"查询：{query} ── {'单库 ' + strategy.value if strategy else '三策略对比'}（k={k}，mode={mode}，{label}）")
    for s in strategies:
        store = build_vector_store(settings, s)
        retriever = Retriever(embedder, store)
        results = retriever.search(query, k=k, where=where, mode=mode)
        print(f"[{s.value:9s}] {len(results)} 条")
        for rc in results:
            print(f"  {rc}")
        if not results:
            print("  （无结果——检查过滤条件或先跑 ingest）")


def main() -> None:
    args = parse_args()
    query = " ".join(args.query)
    if not query.strip():
        print("用法：uv run python scripts/search.py <查询文本> [--k N] [--strategy S] [--category C] [--is-case] [--juan J]")
        raise SystemExit(1)
    settings = get_settings()
    embedder = build_embedder(settings)
    # argparse 给的是字符串，转枚举（同 ingest.py 的教训：CLI 边界做一次转换）
    strategy = ChunkStrategy(args.strategy) if args.strategy else None
    run_query(query, args.k, build_where(args), strategy, args.mode, settings, embedder)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="增删卜易检索 demo（top-k 带出处）")
    parser.add_argument("query", nargs="+", help="查询文本（可含空格，免引号）")
    parser.add_argument("--k", type=int, default=3, help="top-k（默认 3）")
    parser.add_argument("--strategy", choices=[s.value for s in ChunkStrategy], default=None, help="单库检索（默认三库并查）")
    parser.add_argument("--category", default=None, help="事类过滤，如：求财")
    parser.add_argument("--is-case", action="store_true", help="只搜卦例分片")
    parser.add_argument("--juan", default=None, help="卷过滤，如：卷之三")
    parser.add_argument("--mode", choices=["vector", "bm25", "hybrid"], default="hybrid", help="检索方式（默认 hybrid：向量+BM25 RRF 融合）")
    return parser.parse_args()


if __name__ == "__main__":
    main()
