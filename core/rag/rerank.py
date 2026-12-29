"""Rerank：CrossEncoder 精排（阶段7 · 模块3，两阶段检索的精排阶段）。

设计文档：docs/模块设计/17-MCP与幻觉抑制与调优.md。
模型：BAAI/bge-reranker-v2-m3（CrossEncoder，中文检索精排强，~2GB，
首次下载缓存本地）。走 sentence-transformers 的 CrossEncoder API——
与 embedding 同库，零新依赖。

两阶段检索范式：召回（hybrid/vector，快而全）→ 精排（CrossEncoder，
慢而准）。挂进 Retriever 当第 4 种 mode="rerank"：内部先 hybrid 召回
FUSION_POOL 条 → CrossEncoder 对 (query, doc) 对打分 → 重排取 top-k。

懒加载（与 LocalEmbedder 同款纪律）：import 不拖 torch，首次使用才
加载 2GB 模型。
"""

from collections.abc import Sequence


class Reranker:
    """CrossEncoder 精排器。model 注入位供测试（FakeReranker 同款手法）。"""

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3", model=None) -> None:
        self.model_name = model_name
        self._model = model  # 测试注入；真模型懒加载

    def rerank(self, query: str, documents: Sequence[str], *, top_k: int | None = None) -> list[tuple[int, float]]:
        """(query, docs) → [(原文档下标, 精排分数)] 降序，截 top_k。

        CrossEncoder 语义：score 高 = query-doc 更相关（sigmoid 后 0~1）。
        """
        model = self._load()
        scores = self._predict(model, query, list(documents))
        ranked = sorted(enumerate(scores), key=lambda kv: -kv[1])
        return ranked[:top_k] if top_k else ranked

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder  # 懒加载（2GB 模型）

            self._model = CrossEncoder(self.model_name, max_length=512)
        return self._model

    @staticmethod
    def _predict(model, query: str, docs: list[str]) -> list[float]:
        pairs = [(query, d) for d in docs]
        raw = model.predict(pairs)
        return [float(x) for x in (raw if isinstance(raw, list) else list(raw))]


def build_reranker() -> Reranker:
    """工厂：默认本地 bge-reranker-v2-m3。"""
    return Reranker()
