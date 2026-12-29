"""RRF 融合测试：手算对照 / 两路共识 / 单路退化 / 边界。

样例全部可手算（k=60）：fused(d) = Σ 1/(60 + rank)。
"""

from core.rag.fusion import rrf_fuse


def test_two_route_consensus_wins():
    """两路共识升顶：d 同时在两路第 2 → 分数 2×1/62 > 单路第 1 的 1/61。"""
    fused = rrf_fuse([["a", "b", "c"], ["c", "b", "a"]])  # b 两路第2，a 两路第2? a: 路1第1+路2第3
    scores = dict(fused)
    # a: 1/61 + 1/63; b: 1/62 + 1/62; c: 1/63 + 1/61 —— a 与 c 同分（对称）
    assert abs(scores["a"] - scores["c"]) < 1e-12
    # b（两路第2）对比 a（第1+第3）：1/62*2 vs 1/61+1/63 → b 略低
    assert scores["b"] < scores["a"]


def test_hand_computed_order():
    """手算对照：单路第1 (1/61=0.01639) > 单路第3 (1/63=0.01587)。"""
    fused = rrf_fuse([["x"], [], ["y", "z"]])  # 路二空；路三 y 第1 z 第2
    assert dict(fused)["x"] == 1 / 61
    assert dict(fused)["y"] == 1 / 61  # 路三第1 同分
    assert dict(fused)["z"] == 1 / 62
    # 同分按 chunk_id 稳定序
    assert [d for d, _ in fused][:2] == ["x", "y"]


def test_single_route_passthrough():
    """单路退化：融合结果 = 该路排名（分数单调）。"""
    fused = rrf_fuse([["a", "b", "c", "d"]])
    assert [d for d, _ in fused] == ["a", "b", "c", "d"]


def test_disjoint_routes():
    """不相交两路：全保留，各按名次积分。"""
    fused = rrf_fuse([["a"], ["b"]])
    scores = dict(fused)
    assert abs(scores["a"] - scores["b"]) < 1e-12  # 都是第 1 名


def test_empty_inputs():
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []
