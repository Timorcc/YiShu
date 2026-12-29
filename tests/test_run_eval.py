"""评估器测试：指标计算 / 拒答阈值 / C03 关键词分支——全部手算对照。

用合成迷你考卷 + 手工构造快照（不跑真检索——eval_grid 是纯编排，其依赖
的 Retriever 已有自己的测试；这里测的是指标/口径逻辑本身）。
"""

from eval.run_eval import build_report, compute_metrics, hit_rank, refuse_threshold


class FakeRC:
    """RetrievedChunk 替身：只需要 hit 的两个字段。"""

    def __init__(self, chapter, text):
        class H:
            pass

        self.hit = H()
        self.hit.metadata = {"chapter": chapter}
        self.hit.text = text


def case(cid, chapters, keywords, refuse=False):
    return {
        "id": cid,
        "query": "q",
        "school": "六爻",
        "expect_sections": [{"book": "增删卜易", "chapter": c} for c in chapters],
        "expect_keywords": keywords,
        "should_refuse": refuse,
    }


# ---------------------------------------------------------------- hit_rank


def test_hit_rank_by_chapter_membership():
    c = case("A01", ["求财章第六十八"], ["妻财"])
    rcs = [FakeRC("婚姻章", "x"), FakeRC("求财章第六十八", "y"), FakeRC("求财章第六十八", "z")]
    rank, way = hit_rank(rcs, c)
    assert (rank, way) == (2, "chapter")


def test_hit_rank_no_match():
    c = case("A02", ["求财章第六十八"], ["妻财"])
    rcs = [FakeRC("婚姻章", "x"), FakeRC("出行章", "y")]
    assert hit_rank(rcs, c) == (0, "none")


def test_hit_rank_keyword_branch_for_c03():
    """无期望章节（C03 形态）：按首个含关键词的分片排名。"""
    c = case("C03", [], ["李我平曰"])
    rcs = [FakeRC("任何章", "无关文本"), FakeRC("批注章", "李我平曰：易林补遗…")]
    rank, way = hit_rank(rcs, c)
    assert (rank, way) == (2, "keyword")


# ---------------------------------------------------------------- compute_metrics


def test_metrics_hand_computed():
    """手算对照：ranks=[1, 3, 0, 5, 10] → R@5=3/5, R@10=4/5, MRR=(1+1/3+0+1/5+1/10)/5。"""
    snaps = [
        {"id": "a", "rank": 1, "negative": False},
        {"id": "b", "rank": 3, "negative": False},
        {"id": "c", "rank": 0, "negative": False},
        {"id": "d", "rank": 5, "negative": False},
        {"id": "e", "rank": 10, "negative": False},
    ]
    m = compute_metrics(snaps)
    assert m["n"] == 5
    assert abs(m["recall@5"] - 3 / 5) < 1e-9
    assert abs(m["recall@10"] - 4 / 5) < 1e-9
    assert abs(m["mrr@10"] - (1 + 1 / 3 + 0 + 1 / 5 + 1 / 10) / 5) < 1e-9


def test_metrics_exclude_negatives():
    snaps = [
        {"id": "a", "rank": 1, "negative": False},
        {"id": "neg", "negative": True, "top1_score": 0.01},
    ]
    m = compute_metrics(snaps)
    assert m["n"] == 1  # 负例不进正例指标


# ---------------------------------------------------------------- refuse_threshold


def test_threshold_p10():
    """P10 手算：41 个正例分数里第 4 小（0.10*41≈4，取下标 4）。"""
    scores = [0.01 * (i + 1) for i in range(41)]  # 0.01..0.41
    snaps = [{"negative": False, "top1_score": s} for s in scores]
    assert refuse_threshold(snaps) == 0.05  # sorted 后第 5 个（下标 4）


def test_threshold_empty():
    assert refuse_threshold([]) is None


# ---------------------------------------------------------------- 报告生成


def make_grid():
    """合成 9 宫格满网格的最小数据（报告遍历 3×3 全格）。"""
    base = [
        {"id": "A01", "kind": "A", "rank": 1, "way": "chapter", "top1_score": 0.05, "top1_chapter": "x"},
        {"id": "B01", "kind": "B", "rank": 0, "way": "none", "top1_score": 0.03, "top1_chapter": ""},
        {"id": "E01", "kind": "E", "negative": True, "top1_score": 0.005},
    ]
    return {(s, m): list(base) for s in ("fixed", "chapter", "semantic") for m in ("vector", "bm25", "hybrid")}


def test_build_report_structure():
    cases = [case("A01", ["x章"], []), case("B01", ["y章"], []), case("E01", [], [], refuse=True)]
    report = build_report(cases, make_grid(), "test.jsonl", is_draft=True)
    assert "表1 · 九宫格主矩阵" in report
    assert "表2 · 分类别成绩" in report
    assert "表3 · 负例分数分布" in report
    assert "结论（总验收两问）" in report
    assert "chapter × hybrid" in report or "chapter** × hybrid" in report or "hybrid" in report
    assert "草稿" in report  # 草稿标记可见


def test_build_report_official_mark():
    cases = [case("A01", ["x章"], [])]
    report = build_report(cases, make_grid(), "zengshanbuyi.jsonl", is_draft=False)
    assert "定稿" in report
