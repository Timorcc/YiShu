"""RRF 融合：多路召回排名 → 单一融合排名（阶段1 · 任务#7）。

为什么用 RRF 而不是分数加权：向量路给余弦（0~1）、BM25 路给无界 BM25 分
——两种分数不同尺度，直接相加等于让分布形状决定权重（分数归一化是个
方法论深坑）。RRF 只用**排名**：跨尺度的唯一公平语言。

    fused(d) = Σ_routes  1 / (k + rank_route(d))     rank 从 1 开始

k=60（Cormack et al. 2009 论文默认）：平滑常数——让头部排名差距不被
无限放大，单路第 1 名（1/61）与第 2 名（1/62）的差距温和；
两路共识（都靠前）显著加分。未出现在某路的文档在该路贡献 0。
"""

from collections import defaultdict

RRF_K = 60


def rrf_fuse(rankings: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """多路 chunk_id 有序列表 → 融合排名 [(chunk_id, fused_score)] 降序。

    rankings：每路一个按相关性降序的 chunk_id 列表（RRF 不需要分数）。
    空路跳过；全空返回 []。并列按 chunk_id 字典序稳定。
    """
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
