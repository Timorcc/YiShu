"""入库 CLI：jsonl 分片 → 本地 embedding → Chroma collection（阶段1 · 任务#5）。

用法：
    uv run python scripts/ingest.py                     # 三策略全入库
    uv run python scripts/ingest.py --strategy chapter  # 单策略
    uv run python scripts/ingest.py --rebuild           # 清空 collection 再入库

自验（任务表验收"Chroma 可按元数据过滤"）：
1. 每 collection 计数 == jsonl 行数（449/417/401）；
2. where={"category": "求财"} 过滤查询只返回求财章分片；
3. top-k 样例带出处（"《增删卜易》卷X·XX章 · 相似度 0.xx"）。

阶段解耦契约：本脚本只吃 #4 产出的 data/chunks_preview/*.jsonl——
缺文件即报错并提示先跑 scripts/chunk_stats.py（不偷偷重跑上游）。
"""
import argparse
import json
from pathlib import Path

from core.config import get_settings
from core.corpus.models import ChunkStrategy, CorpusChunk, School, SectionRef
from core.rag.embeddings import build_embedder
from core.rag.vector_store import build_vector_store

PREVIEW_DIR = Path("data/chunks_preview")
STRATEGIES = [ChunkStrategy.FIXED, ChunkStrategy.CHAPTER, ChunkStrategy.SEMANTIC]
EMBED_BATCH = 64  # 分批入库：一批 embedding + 一批 upsert（内存友好，进度可见）


def load_chunks(jsonl: Path) -> list[CorpusChunk]:
    """jsonl → CorpusChunk（模型即校验：字段缺失/类型错当场报错，脏数据不进库）。"""
    chunks: list[CorpusChunk] = []
    with jsonl.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"✗ {jsonl.name} 第 {i} 行 JSON 解析失败：{exc}") from exc
            section = SectionRef(**d["section"])
            span = d.get("line_span")
            chunks.append(
                CorpusChunk(
                    chunk_id=d["chunk_id"],
                    text=d["text"],
                    school=School(d["school"]),
                    strategy=ChunkStrategy(d["strategy"]),
                    section=section,
                    category=d.get("category"),
                    is_case=d.get("is_case", False),
                    is_annotation=d.get("is_annotation", False),
                    token_len=d.get("token_len", 0),
                    line_span=tuple(span) if span else None,
                )
            )
    return chunks


def ingest_strategy(strategy: ChunkStrategy, rebuild: bool, settings) -> tuple[int, int]:
    """单策略入库，返回 (collection 计数, jsonl 行数)。"""
    jsonl = PREVIEW_DIR / f"{strategy.value}.jsonl"
    if not jsonl.exists():
        raise SystemExit(f"✗ 缺 {jsonl}——先跑 `uv run python scripts/chunk_stats.py` 生成分片预览")

    chunks = load_chunks(jsonl)
    if not chunks:
        raise SystemExit(f"✗ {jsonl} 为空")

    embedder = build_embedder(settings)  # 本地 bge（文档侧）
    store = build_vector_store(settings, strategy)
    if rebuild:
        store.clear()
        print(f"  已清空 collection：yishu-zengshanbuyi-{strategy.value}")

    for i in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[i : i + EMBED_BATCH]
        # 文档侧 embedding：is_query=False（bge 指令前缀只加查询侧——
        # 这行若错，整个库语义错位，必须重建）
        vectors = embedder.embed([c.text for c in batch], is_query=False)
        store.upsert(batch, vectors)
    return store.count(), len(chunks)


def self_check(strategy: ChunkStrategy, settings, embedder) -> None:
    """验收自检：计数 + 元数据过滤 + top-k 样例。"""
    store_q = build_vector_store(settings, strategy)  # 查询侧对象（同库）

    # ① 元数据过滤：求财章分片
    q = "财爻持世，求财易得否？"
    qv = embedder.embed([q], is_query=True)[0]
    hits = store_q.query(qv, k=3, where={"category": "求财"})
    print("  过滤 [category=求财] top3：")
    for h in hits:
        print(f"    {h.similarity:.2f} {h.metadata['chapter']} | {h.text[:40]}…")
    bad = [h for h in hits if h.metadata["category"] != "求财"]
    if bad:
        raise SystemExit(f"✗ 元数据过滤失效：{len(bad)} 条非求财分片混入")

    # ② 不过滤的 top-3（展示检索能力 + 出处格式）
    hits_all = store_q.query(qv, k=3)
    print(f"  全库 top3（查询：{q}）：")
    for h in hits_all:
        juan, chapter = h.metadata.get("juan", ""), h.metadata.get("chapter", "")
        print(f"    {h.similarity:.2f} 《增删卜易》{juan}·{chapter} | {h.text[:36]}…")


def main() -> None:
    args = parse_args()
    settings = get_settings()
    # argparse 给的是字符串，单策略时要转枚举（全量路径直接遍历枚举）
    strategies = [ChunkStrategy(args.strategy)] if args.strategy else STRATEGIES

    print(f"· embedding provider = {settings.embedding_provider}（云端对称模型/本地 bge 文档侧均不加前缀）")
    ok = True
    for strategy in strategies:
        print(f"· 入库 {strategy.value} …")
        count, n_lines = ingest_strategy(strategy, args.rebuild, settings)
        status = "✓" if count == n_lines else "✗"
        print(f"  {status} {strategy.value}: collection {count} / jsonl {n_lines}")
        if count != n_lines:
            ok = False

    embedder = build_embedder(settings)
    for strategy in strategies:
        print(f"· 自检 {strategy.value} …")
        self_check(strategy, settings, embedder)

    if not ok:
        raise SystemExit(1)
    print("入库完成")


def parse_args():
    parser = argparse.ArgumentParser(description="分片入库 Chroma")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--strategy", choices=[s.value for s in ChunkStrategy], default=None)
    group.add_argument("--all", action="store_true", default=False)
    parser.add_argument("--rebuild", action="store_true", help="清空 collection 再入库")
    return parser.parse_args()


if __name__ == "__main__":
    main()
