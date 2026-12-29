"""BM25 手写实现测试：bigram 切分 / IDF 行为 / 过滤 / 排序。

小语料手工设计，验证的是 BM25 的行为特征（低频词权重高、长度归一、
bigram 精配）——不是公式本身（公式对拍留给 rank_bm25，可选实验）。
"""

from core.rag.bm25 import BM25Index, bigram_tokens


def test_bigram_tokens_chinese():
    assert bigram_tokens("泽地萃卦") == ["泽地", "地萃", "萃卦"]
    assert bigram_tokens("未月癸亥日") == ["未月", "月癸", "癸亥", "亥日"]


def test_bigram_tokens_mixed_alnum():
    # 英文/数字连续段保留；中英混合在边界生成跨段 bigram
    toks = bigram_tokens("k1=1.5")
    assert "1.5" in toks


def test_bigram_tokens_single_char():
    assert bigram_tokens("财") == ["财"]
    assert bigram_tokens("") == []


def make_index():
    """小语料：卦名精配场景（侦察盲区的缩影）。"""
    docs = [
        ("d-cui", "如辰月占求财得泽地萃卦，妻财持世。", {"category": "求财"}),
        ("d-guai", "如午月占功名得泽天夬卦，官鬼持世。", {"category": "功名"}),
        ("d-common", "求财求名皆以用神旺相为要，泽地萃与泽天夬皆兑宫卦。", {"category": "通论"}),
    ]
    return BM25Index(docs)


def test_exact_match_beats_partial():
    """精配优势：查"泽地萃卦"，含完整 bigram 链的文档应压倒只含个别字者。"""
    index = make_index()
    ranked = index.search("泽地萃卦", k=3)
    assert ranked, "应有命中"
    assert ranked[0][0] == "d-cui"  # 完整含"泽地萃"的文档第一


def test_idf_rewards_rare_term():
    """IDF：低频专名（癸亥）比高频词（用神）对区分文档更有效。"""
    docs = [
        ("a", "用神用神用神，皆言用神。", {}),
        ("b", "用神选取之法，癸亥日占。", {}),
        ("c", "用神两现，取旺舍衰。", {}),
    ]
    index = BM25Index(docs)
    # 查"癸亥"：只 b 含 → b 第一（IDF 高 + 精配）
    assert index.search("癸亥", k=3)[0][0] == "b"
    # 查"用神"：三文档都含 → IDF 低，靠 tf/长度区分，但都该命中
    hits = index.search("用神", k=3)
    assert {d for d, _ in hits} == {"a", "b", "c"}


def test_where_filter():
    index = make_index()
    hits = index.search("求财", k=5, where={"category": "求财"})
    assert hits and all(d in ("d-cui",) for d, _ in hits)


def test_k_truncation_and_empty():
    index = make_index()
    assert len(index.search("求财", k=1)) == 1
    assert index.search("不存在的词", k=3) == []
    assert index.search("求财", k=0) == []
    assert BM25Index([]).search("求财", k=3) == []


def test_scores_sorted_desc():
    index = make_index()
    ranked = index.search("求财 泽地萃", k=3)
    scores = [s for _, s in ranked]
    assert scores == sorted(scores, reverse=True)


def test_n_docs():
    assert make_index().n_docs == 3
